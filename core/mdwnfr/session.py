"""Persistent document session; the browser only mirrors server-authorized changes.

The Python worker owns the current document and history. The public protocol
returns *deltas* rather than full documents after each edit; this matters for
100k+ word documents, where repeatedly transferring all items is wasteful.
"""
from __future__ import annotations

from copy import deepcopy

from .commands import DOCUMENT_PROPERTIES, INSERTIONS, ITEM_UPDATES, PROPERTY_EDITS, RELOCATIONS
from .document import DocumentError, RevisionConflict, _apply_command, validated_margins
from .document_model import validated_ids
from .document_types import _locate
from .history import record_change
from .layout import validate_linked_geometry

HISTORY_LIMIT = 200

# These commands change only the splice range or item updates in _difference.
# New commands use full validation until that invariant has been established.
_LOCAL_CHANGES = frozenset({
    'insert_word', 'insert_existing', 'delete', 'splice',
    'replace_signs', 'set_word_style', 'set_styles',
    'edit_register', 'append_register_word', 'replace_register',
    'edit_table_words', 'replace_table', 'edit_cartouche_words', 'replace_cartouche',
})


class DocumentSession:
    def __init__(self):
        self.document = None
        self.undo = []
        self.redo = []

    def open(self, document, *, _from_json=False):
        # Only freshly decoded JSON can be adopted without retaining a caller's
        # mutable references. The session owns its records and history.
        ids = validated_ids(document)
        self.document = document if _from_json else deepcopy(document)
        self._from_json = _from_json
        self._ids = ids
        self._positions = {item['id']: i for i, item in enumerate(document['items'])}
        # Plain text has no artwork, stage or linked geometry to preflight.
        self._preflighted = not document.get('relations') and all(
            item['type'] == 'word' and 'stage' not in item for item in document['items']
        )
        self.undo.clear(); self.redo.clear()
        return self._receipt(None)

    def _receipt(self, change):
        d = self.document
        return {'document_id':d['id'], 'revision':d['revision'],
                'change':change if self._from_json else deepcopy(change),
                'undo_available':bool(self.undo), 'redo_available':bool(self.redo)}

    def _target(self, action):
        # Share a checked position across name matching, mutation, validation
        # and history. A mid-stream splice invalidates offsets. Rebuild only
        # on the next ID-based edit, never for each word in an insertion run.
        if action['op'] not in ('replace_signs', 'set_word_style', 'delete'):
            return action
        items = self.document['items']
        ident = action.get('id')
        if items and items[-1]['id'] == ident:
            return {**action, 'index': len(items) - 1}
        if self._positions is None:
            self._positions = {item['id']: i for i, item in enumerate(items)}
        return {**action, 'index': self._positions.get(ident)}

    def edit(self, action):
        if self.document is None:
            raise ValueError('Open a document before editing')
        base = action.get('base_revision', self.document['revision'])
        if base != self.document['revision']:
            raise RevisionConflict(f"Expected revision {base}; current {self.document['revision']}")
        before = self.document
        action = self._target(action)
        names = 0
        if "name_defaults" in action:
            from .name_rules import plan_input
            action, names = plan_input(before, action)
            if action is None:
                return {**self._receipt(None), "names_enclosed": 0}
        after = _apply_command(before, action)
        extra = {"names_enclosed": names} if names else {}
        if action['op']=='adjust_document':
            from .figures import adjustment_report
            extra['adjustment_report'] = adjustment_report(before, after)
        if after is before:
            return {**self._receipt(None), **extra}
        change, removed, added = self._validate(after, action)
        record = record_change(before, action, after)
        self._commit(after, change, removed, added)
        self.undo.append({'undo': record['undo'], 'redo': record['redo']})
        if len(self.undo) > HISTORY_LIMIT:
            self.undo.pop(0)
        self.redo.clear()
        return {**self._receipt(change), **extra}

    def history(self, direction):
        if direction not in ('undo','redo'):
            raise ValueError('Invalid history direction')
        stack = self.undo if direction=='undo' else self.redo
        if not stack:
            raise ValueError('No history operation is available')
        before = self.document
        entry = stack[-1]
        action = self._target(entry[direction])
        after = _apply_command(before, action)
        change, removed, added = self._validate(after, action)
        self._commit(after, change, removed, added)
        stack.pop()
        (self.redo if direction=='undo' else self.undo).append(entry)
        return self._receipt(change)

    def _commit(self, after, change, removed, added):
        # No index or history mutation until validation, geometry and inverse
        # generation all succeed. Never copy the full ID set for one word.
        if removed is None:
            self._ids = added
        else:
            self._ids.difference_update(removed)
            self._ids.update(added)
        if self._positions is not None:
            if change['kind'] == 'splice':
                start, count = change['index'], change['delete_count']
                inserted = change['objects']
                old = self.document['items']
                if len(inserted) != count and start + count != len(old):
                    self._positions = None
                else:
                    for item in old[start:start+count]:
                        del self._positions[item['id']]
                    for i, item in enumerate(inserted, start):
                        self._positions[item['id']] = i
            elif change['kind'] in ('move', 'relocate'):
                self._positions = None
        self.document = after
        self._preflighted = True

    def _validate(self, after, action):
        before = self.document
        op = action['op']
        if op in _LOCAL_CHANGES and before.get('relations') is after.get('relations'):
            change = self._difference(before, after, action)
            if change['kind'] == 'splice':
                start = change['index']
                old = before['items'][start:start + change['delete_count']]
                new = change['objects']
            else:
                old = [before['items'][u['index']] for u in change['updates']]
                new = [u['object'] for u in change['updates']]
            # Reuse the canonical recursive validator, including scope limits,
            # styles, cells, nested links and symbol IDs. Root links can only
            # be reused if their endpoints are untouched.
            endpoints = {r[k] for r in before.get('relations') or ()
                         for k in ('source_id', 'target_id')}
            if not any(item['id'] in endpoints for item in old):
                removed = validated_ids({**before, 'items': old, 'relations': []}) if old else set()
                added = validated_ids({**after, 'items': new, 'relations': []}) if new else set()
                if not self._ids.isdisjoint(added - removed):
                    raise DocumentError('Duplicate persistent ID outside the edited range')
                # Ordinary unlinked words cannot affect fixed artwork, frames
                # or linked groups. Check existing geometry on the first edit.
                if not self._preflighted or any(
                        item['type'] != 'word' or 'stage' in item
                        for group in (old, new) for item in group):
                    validate_linked_geometry(before, after)
                return change, removed, added

        ids = validated_ids(after)
        validate_linked_geometry(before, after)
        return self._difference(before, after, action), None, ids

    @staticmethod
    def _difference(before, after, action):
        op = action['op']
        if op in ('adjust_document','restore_adjustment'):
            return {'kind':'adjustment',
                    'updates':[{'index':i,'object':b} for i,(a,b) in enumerate(zip(before['items'],after['items'])) if a!=b],
                    'properties':{'relations':after.get('relations')} if before.get('relations')!=after.get('relations') else {}}
        if op in PROPERTY_EDITS:
            props = {key: after.get(key) for key in DOCUMENT_PROPERTIES
                     if key != 'margins_mm' and before.get(key) != after.get(key)}
            if validated_margins(before) != validated_margins(after):
                props['margins_mm'] = validated_margins(after)
            return {'kind':'properties','properties':props}
        if op in ('set_figure_group', 'restore_figure_stages'):
            return {'kind': 'update', 'updates': [
                {'index': i, 'object': b}
                for i, (a, b) in enumerate(zip(before['items'], after['items'])) if a != b]}
        if op == 'set_styles':
            by_id = {item['id']: (i,item) for i,item in enumerate(after['items'])}
            return {'kind':'update','updates':[
                {'index':by_id[ch['id']][0],'object':by_id[ch['id']][1]} for ch in action['styles']]}
        if op in ITEM_UPDATES:
            index = _locate(after['items'], action['id'], action.get('index'))
            return {'kind':'update','updates':[{'index':index,'object':after['items'][index]}]}
        if op in RELOCATIONS:
            src = next(i for i,item in enumerate(before['items']) if item['id']==action['id'])
            dest = next(i for i,item in enumerate(after['items']) if item['id']==action['id'])
            return {'kind':'relocate','from_index':src,'to_index':dest,
                    'object_id':action['id'],'object':after['items'][dest]}
        if op == 'move':
            prior = next(i for i,item in enumerate(before['items']) if item['id']==action['id'])
            dest = next(i for i,item in enumerate(after['items']) if item['id']==action['id'])
            return {'kind':'move','from_index':prior,'to_index':dest,'object_id':action['id']}
        if op in ('set_stage','adjust_scene'):
            index=action['index'] if op=='adjust_scene' else next(i for i,item in enumerate(before['items']) if item['id']==action['id'])
            count=action['count'] if op=='adjust_scene' else 1
            return {'kind':'splice','index':index,'delete_count':count,'objects':after['items'][index:index+count]}
        if op == 'wrap_register':
            index=action['index']
            return {'kind':'splice','index':index,'delete_count':action['count'],'objects':[after['items'][index]]}
        if op in INSERTIONS or op in ('splice', 'delete'):
            if op == 'splice':
                index,count = action['index'],action['delete_count']
                added = len(action.get('objects',[]))
            elif op in INSERTIONS:
                index,count,added = action.get('index',len(before['items'])),0,1
            else:
                index = _locate(before['items'], action['id'], action.get('index'))
                count,added=1,0
            return {'kind':'splice','index':index,'delete_count':count,
                    'objects':after['items'][index:index+added],
                    **({'properties':{'relations':after.get('relations')}}
                       if before.get('relations')!=after.get('relations') else {})}
        raise ValueError('No delta encoder for '+op)
