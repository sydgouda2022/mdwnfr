"""Revisioned document mirror owned by the Python layout worker.

The editing worker alone creates document transactions. This module *replays*
its canonical deltas into a shadow stream for layout; it cannot make user edits
or generate object identities. A full document is transferred only at open or
when recovering a missing revision. One batch produces one coherent snapshot.
"""
from __future__ import annotations

from .commands import DOCUMENT_PROPERTIES
from .figures import valid_adjustment
from .document import MAX_ATOMIC_OBJECTS, DocumentError, assert_document, fresh_id
from .layout import LayoutSession, _art_x, expand_compact_layout, expand_compact_page


def summarize_layout(snapshot: dict) -> dict:
    """Small, read-only navigation projection; never copies sign/word geometry."""
    pages = []
    next_index = 0
    for page in snapshot["pages"]:
        # Continuation fragments share their original table ID; they are one
        # logical document object even though multiple pages display them.
        count = sum(len(column["placements"]) for column in page["columns"]
                    if not (column.get('kind')=='table' and
                            column.get('table_fragment_index',0)>0))
        word_count = sum(len(column["placements"]) for column in page["columns"]
                         if column.get('kind','words') == 'words')
        word_count += sum(p['type']=='word' for column in page['columns']
                          if column.get('kind')=='composition' for p in column['placements'])
        summary = {"index": page["index"], "width": page["width"],
                   "height": page["height"], "column_count": len(page["columns"]),
                   "word_count": word_count, "object_count": count-word_count,
                   "start_index": next_index, "end_index": next_index + count}
        # Bounded navigation preview from the canonical positioned columns.
        step=max(1,(len(page['columns'])+63)//64)
        summary['preview_columns']=[
            {'x':round(max(0,min(1,col['x']/page['width'])),4),
             'y':round(max(0,min(1,col['text_top']/page['height'])),4),
             'w':round(max(.008,min(1,col['width']/page['width'])),4),
             'h':round(max(.008,min(1,(col['text_bottom']-col['text_top'])/page['height'])),4),
             'kind':col.get('kind','words')}
            for col in page['columns'][::step][:64]]
        if snapshot['surface'] == 'papyrus':
            spans = [column.get('span', 1) for column in page['columns']]
            if any(span != 1 for span in spans):
                # This is only compact slot metadata, not detailed geometry.
                # The browser uses it to choose bounded viewport column ranges.
                summary['column_spans'] = spans
        pages.append(summary)
        next_index += count
    return {"document_id": snapshot["document_id"],
            "revision": snapshot["revision"], "surface": snapshot["surface"],
            "direction": snapshot["direction"],
            "column_width_mm": snapshot["column_width_mm"],
            "warnings": snapshot["warnings"], "pages": pages}


PROPERTY_KEYS = frozenset(DOCUMENT_PROPERTIES)


class LayoutRevisionConflict(DocumentError):
    """The caller must reopen layout from a current authoritative snapshot."""


def _int(value):
    return type(value) is int


def _apply_delta_in_place(document: dict, change: dict, revision: int) -> None:
    """Validate and replay one canonical patch into an isolated working copy."""
    if not _int(revision) or revision != document['revision'] + 1:
        raise LayoutRevisionConflict('Noncontiguous layout revision')
    if not isinstance(change, dict):
        raise DocumentError('Missing canonical layout delta')
    kind = change.get('kind')
    if kind == 'properties':
        props = change.get('properties')
        if not isinstance(props, dict) or not set(props).issubset(PROPERTY_KEYS):
            raise DocumentError('Invalid layout property delta')
        document.update(props)
    else:
        items = document['items']
        if kind == 'splice':
            index, count, objects = change.get('index'), change.get('delete_count'), change.get('objects')
            if (not _int(index) or not _int(count) or index < 0 or count < 0
                    or index + count > len(items) or not isinstance(objects, list)
                    or len(objects) > MAX_ATOMIC_OBJECTS):
                raise DocumentError('Invalid layout splice delta')
            items[index:index+count] = objects
            props=change.get('properties',{})
            if not isinstance(props,dict) or not set(props).issubset({'relations'}):
                raise DocumentError('Invalid layout splice properties')
            document.update(props)
        elif kind in ('update','adjustment'):
            edits = change.get('updates')
            if not isinstance(edits, list) or (not edits and kind=='update'):
                raise DocumentError('Invalid layout update delta')
            seen = set()
            for edit in edits:
                if not isinstance(edit, dict):
                    raise DocumentError('Invalid layout update')
                index, obj = edit.get('index'), edit.get('object')
                if (not _int(index) or not 0 <= index < len(items)
                        or not isinstance(obj, dict) or items[index]['id'] != obj.get('id')
                        or index in seen):
                    raise DocumentError('Layout word identity mismatch')
                seen.add(index)
                if kind=='adjustment' and not valid_adjustment(items[index],obj):
                    raise DocumentError('Invalid adjustment register update')
                items[index] = obj
            if kind=='adjustment':
                props=change.get('properties')
                if not isinstance(props,dict) or not set(props).issubset({'relations'}):
                    raise DocumentError('Invalid adjustment properties')
                document.update(props)
        elif kind == 'relocate':
            src, dest, ident = change.get('from_index'), change.get('to_index'), change.get('object_id')
            obj = change.get('object')
            if (not _int(src) or not _int(dest) or not 0 <= src < len(items)
                    or not 0 <= dest < len(items) or items[src]['id'] != ident
                    or not isinstance(obj, dict) or obj.get('id') != ident or obj.get('type') not in ('clipart','image','table','cartouche','register')):
                raise DocumentError('Invalid graphical-object relocation delta')
            items.pop(src)
            items.insert(dest,obj)
        elif kind == 'move':
            src, dest, ident = change.get('from_index'), change.get('to_index'), change.get('object_id')
            if (not _int(src) or not _int(dest) or not 0 <= src < len(items)
                    or not 0 <= dest < len(items) or items[src]['id'] != ident):
                raise DocumentError('Layout move identity mismatch')
            obj = items.pop(src)
            items.insert(dest, obj)
        else:
            raise DocumentError('Unsupported canonical layout delta')
    document['revision'] = revision


class LayoutDocumentSession:
    """One document/layout snapshot per worker; strict revision-gap recovery."""
    def __init__(self):
        self.document = None
        self.layout_session = LayoutSession(compact=True)
        self._items_by_id = {}
        self._window = None

    def open(self, document: dict, metrics: dict | None = None,
             summary_only: bool = False) -> dict:
        # A new layout cache prevents another document's geometry being reused.
        next_session = LayoutSession(compact=True)
        snapshot, stats = next_session.calculate_worker_snapshot(document, metrics)
        self.document = document
        self._window = None
        self.layout_session = next_session
        self._items_by_id = {obj["id"]: obj for obj in document["items"]}
        return {'document_id': document['id'], 'revision':document['revision'],
                'layout': summarize_layout(snapshot) if summary_only else
                expand_compact_layout(snapshot, self._items_by_id, metrics),
                'layout_stats':stats, 'sync_mode':'full_open'}

    def checkpoint(self, document_id, revision):
        """Return only compact placements. Never persist history or worker tokens."""
        if (self.document is None or self.document['id'] != document_id
                or self.document['revision'] != revision or self.layout_session._metrics):
            raise LayoutRevisionConflict('No matching standard layout')
        return self.layout_session._layout

    def resume(self, document, snapshot):
        """Adopt a local, build- and save-matched JSON projection after validation."""
        assert_document(document)
        if (snapshot['document_id'] != document['id']
                or any(snapshot[k] != document[k] for k in ('revision','surface','direction'))
                or not snapshot['pages']):
            raise LayoutRevisionConflict('Saved layout does not match the document')
        items = {obj['id']: obj for obj in document['items']}
        placed = set()
        for index, page in enumerate(snapshot['pages']):
            if page['index'] != index:
                raise DocumentError('Invalid saved page index')
            for i, column in enumerate(page['columns']):
                if column['index'] != i:
                    raise DocumentError('Invalid saved column index')
                if column['kind'] == 'composition':
                    placed.update(member['id'] for member in column['placements'])
                    continue
                # JSON arrays must return to compact tuples for later edits.
                column['placements'] = [tuple(record) for record in column['placements']]
                for ident, _, _, _ in column['placements']:
                    placed.add(ident)
                if 'text_runs' in column:
                    column['text_runs'] = [tuple(run) for run in column['text_runs']]
        if placed != items.keys():
            raise DocumentError('Saved layout has stale object identities')
        summary = summarize_layout(snapshot)
        session = LayoutSession(compact=True)
        session._document, session._layout, session._metrics = document, snapshot, {}
        self.document, self.layout_session = document, session
        self._items_by_id, self._window = items, None
        return {'document_id': document['id'], 'revision': document['revision'],
                'layout': summary, 'layout_stats': {'mode':'saved_layout', 'computed_columns':0},
                'sync_mode':'saved_layout'}

    def sync(self, document_id: str, base_revision: int, changes: list,
             metrics: dict | None = None, summary_only: bool = False) -> dict:
        current = self.document
        if current is None or current['id'] != document_id:
            raise LayoutRevisionConflict('Layout document mismatch; full reopen required')
        if not _int(base_revision) or base_revision != current['revision']:
            raise LayoutRevisionConflict('Layout revision gap; full reopen required')
        if not isinstance(changes, list) or len(changes) > 10000:
            raise DocumentError('Invalid layout delta batch')
        # Copy the stream only ONCE per batch, even if hundreds of edits are
        # coalesced while an expensive background layout is still running.
        candidate = current.copy()
        candidate['items'] = current['items'].copy()
        for patch in changes:
            if not isinstance(patch, dict) or patch.get('document_id') != document_id:
                raise LayoutRevisionConflict('Foreign document delta')
            if patch.get('base_revision') != candidate['revision']:
                raise LayoutRevisionConflict('Layout delta chain is not contiguous')
            _apply_delta_in_place(candidate, patch.get('change'), patch.get('revision'))
        # Layout failure must not advance the mirrored session or revision.
        layout, stats = self.layout_session.calculate_worker_snapshot(candidate, metrics)
        self.document = candidate
        self._items_by_id = {obj["id"]: obj for obj in candidate["items"]}
        return {'document_id':document_id, 'revision':candidate['revision'],
                'layout':summarize_layout(layout) if summary_only else
                expand_compact_layout(layout, self._items_by_id, metrics),
                'layout_stats':stats,
                'sync_mode':'deltas' if changes else 'refresh', 'applied_deltas':len(changes)}

    def columns(self, document_id: str, revision: int, index: int,
                start: int, limit: int, window_token: str | None = None) -> dict:
        """Bounded page-column window for long papyrus and other large pages.

        This materializes ONLY the requested subset of retained column seeds.
        The invisible columns remain compact; no hidden full-page expansion.
        """
        doc = self.document
        snapshot = self.layout_session._layout
        if (doc is None or snapshot is None or doc['id'] != document_id
                or doc['revision'] != revision or snapshot['revision'] != revision):
            raise LayoutRevisionConflict('Column detail revision mismatch; refresh layout')
        if type(index) is not int or not 0 <= index < len(snapshot['pages']):
            raise DocumentError('Invalid page index')
        page = snapshot['pages'][index]
        count = len(page['columns'])
        if (type(start) is not int or type(limit) is not int or start < 0
                or start > count or not 1 <= limit <= 256):
            raise DocumentError('Invalid bounded column window')
        stop = min(count, start + limit)
        cols = page['columns'][start:stop]
        if cols:
            lo=min(c['x'] for c in cols)
            hi=max(c['x']+c['width'] for c in cols)
            selected={c['index'] for c in cols}
            def overlaps_window(c):
                if c['index'] in selected or not c['placements']:
                    return False
                if c.get('kind')=='composition':
                    x,w=c['composition_x'],c['composition_width']
                elif c.get('span',1)==0 and c.get('kind') in ('clipart','table','cartouche','register'):
                    ident,_,_,w=c['placements'][0]
                    x=_art_x(c['x'],c['width'],w,self._items_by_id[ident],
                             doc['direction'],c.get('float_offset'))
                else:
                    return False
                return x<hi and x+w>lo
            cols=sorted([*cols,*(c for c in page['columns'] if overlaps_window(c))],
                        key=lambda c:c['index'])
        # Divider boundaries belong to the *completed* layout; never infer
        # them from the requested subset or reflow missing columns.
        if cols:
            left = min(c['x'] for c in cols)
            right = max(c['x'] + c['width'] for c in cols)
            dividers = [d for d in page['dividers'] if left-1e-8 <= d['x'] <= right+1e-8]
        else:
            dividers = []
        # Optional delta against exactly one acknowledged viewport. A missed
        # response, worker restart or new document simply sends full details.
        # Compact word seeds omit ink, signs and symbol IDs, so compare their
        # source records too. Objects always receive current nested content.
        receipt = {}
        next_window = None
        if isinstance(window_token, str) and doc['surface'] == 'papyrus':
            token = fresh_id()
            old = self._window
            context = (self.layout_session._metrics, doc['direction'], snapshot['column_width_mm'])
            prior = old[2] if old and old[:2] == (window_token, context) else {}
            current = {}
            reused = []
            for col in cols:
                if col['kind'] != 'words':
                    continue
                key = col['index']
                current[key] = (col, [self._items_by_id[p[0]] for p in col['placements']])
                if prior.get(key) == current[key]:
                    reused.append(key)
            skip = set(reused)
            cols = [c for c in cols if c['index'] not in skip]
            receipt = {'window_token': token, 'reused_columns': reused}
            next_window = (token, context, current)
        subpage = {'index': page['index'], 'width': page['width'],
                   'height': page['height'], 'columns': cols,
                   'dividers': dividers}
        response = {**receipt, 'document_id': document_id, 'revision': revision, 'start': start,
                'end': stop, 'total_columns': count,
                'page': expand_compact_page(subpage, self._items_by_id,
                                            self.layout_session._metrics, width=snapshot['column_width_mm'],
                                            direction=doc['direction'],
                                            margins_mm=snapshot.get('margins_mm'),surface=snapshot.get('surface'))}

        if next_window is not None:
            self._window = next_window
        return response

    def page(self, document_id: str, revision: int, index: int) -> dict:
        """Page geometry from the SAME committed snapshot; never retypeset."""
        doc = self.document
        snapshot = self.layout_session._layout
        if (doc is None or snapshot is None or doc["id"] != document_id
                or doc["revision"] != revision or snapshot["revision"] != revision):
            raise LayoutRevisionConflict("Page detail revision mismatch; refresh layout")
        if type(index) is not int or not 0 <= index < len(snapshot["pages"]):
            raise DocumentError("Invalid page index")
        return {"document_id": document_id, "revision": revision,
                "page": expand_compact_page(snapshot["pages"][index], self._items_by_id,
                                            self.layout_session._metrics, width=snapshot['column_width_mm'],
                                            direction=doc['direction'],
                                            margins_mm=snapshot.get('margins_mm'),surface=snapshot.get('surface'))}
