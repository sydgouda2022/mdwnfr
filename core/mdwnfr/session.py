"""Persistent document session; the browser only mirrors server-authorized changes.

The Python worker owns the current document and history. The public protocol
returns *deltas* rather than full documents after each edit; this matters for
100k+ word documents, where repeatedly transferring all items is wasteful.
"""
from __future__ import annotations

from .commands import DOCUMENT_PROPERTIES, INSERTIONS, ITEM_UPDATES, PROPERTY_EDITS, RELOCATIONS
from .document import RevisionConflict, assert_document, transaction, validated_margins
from .history import recorded_transaction

HISTORY_LIMIT = 200

class DocumentSession:
    def __init__(self):
        self.document = None
        self.undo = []
        self.redo = []

    def open(self, document):
        assert_document(document)
        self.document = document
        self.undo.clear(); self.redo.clear()
        return self._receipt(None)

    def _receipt(self, change):
        d = self.document
        return {'document_id':d['id'], 'revision':d['revision'], 'change':change,
                'undo_available':bool(self.undo), 'redo_available':bool(self.redo)}

    def edit(self, action):
        if self.document is None:
            raise ValueError('Open a document before editing')
        base = action.get('base_revision', self.document['revision'])
        if base != self.document['revision']:
            raise RevisionConflict(f"Expected revision {base}; current {self.document['revision']}")
        before = self.document
        names = 0
        if "name_defaults" in action:
            from .name_rules import plan_input
            action, names = plan_input(before, action)
            if action is None:
                return {**self._receipt(None), "names_enclosed": 0}
        record = recorded_transaction(before, action)
        after = record['document']
        extra = {"names_enclosed": names} if names else {}
        if action['op']=='adjust_document':
            from .figures import adjustment_report
            extra['adjustment_report'] = adjustment_report(before, after)
        if after is before:
            return {**self._receipt(None), **extra}
        # Commit only after the entire transaction has passed validation.
        change = self._difference(before, after, action)
        self.document = after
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
        after = transaction(before,entry[direction])
        change = self._difference(before,after,entry[direction])
        stack.pop()
        (self.redo if direction=='undo' else self.undo).append(entry)
        self.document = after
        return self._receipt(change)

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
            index = next(i for i,item in enumerate(after['items']) if item['id']==action['id'])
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
                index=next(i for i,item in enumerate(before['items']) if item['id']==action['id'])
                count,added=1,0
            return {'kind':'splice','index':index,'delete_count':count,
                    'objects':after['items'][index:index+added],
                    **({'properties':{'relations':after.get('relations')}}
                       if before.get('relations')!=after.get('relations') else {})}
        raise ValueError('No delta encoder for '+op)
