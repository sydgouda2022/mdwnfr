"""Reuse completed pages, unchanged text prefixes and style-only layout results."""
from __future__ import annotations

from copy import deepcopy

from .document import (
    assert_document,
)
from .geometry import word_ink_color
from .layout_flow import (
    _layout,
)
from .layout_geometry import (
    LAYOUT_PARAMETERS,
)


def _recompose_after_complete_pages(doc: dict, old_doc: dict,
                                    old_layout: dict, metrics: dict,
                                    old_metrics: dict, compact: bool):
    """Reuse a proven finished-page prefix; run the SAME compositor on the rest.

    A page is an independent restart only when recomposing the original
    remaining stream reproduces its old page geometry exactly. A strict
    source-order boundary and unchanged prefix are mandatory. This verifies
    early breaks around floating artwork and never speculates about an
    incomplete lane or a still-pending silhouette.
    """
    if (doc['surface'] == 'papyrus' or doc.get('relations')
            or doc['id'] != old_doc.get('id')
            or old_layout.get('document_id') != doc['id']
            or old_layout.get('revision') != old_doc.get('revision')
            or old_layout.get('surface') != doc['surface']
            or old_layout.get('direction') != doc['direction']
            or metrics != old_metrics
            or any(doc.get(k) != old_doc.get(k) for k in LAYOUT_PARAMETERS)):
        return None
    old_items = old_doc['items']
    items = doc['items']
    pages = old_layout['pages']
    if len(pages) < 2:
        return None
    changed = next((i for i, (before, after) in
                    enumerate(zip(old_items, items)) if before != after),
                   min(len(old_items), len(items)))
    if (changed <= 1 or
            (changed == len(old_items) and len(items) == len(old_items))):
        return None
    # Compact and detailed snapshots have different placement structures.
    # A table can appear as fragments on several pages; never split it.
    last_page = {}
    page_ids = []
    old_index = {item['id']: i for i, item in enumerate(old_items)}
    for page_number, page in enumerate(pages):
        names = []
        for col in page['columns']:
            for p in col['placements']:
                if isinstance(p, dict) != (not compact):
                    return None
                ident = p['id'] if isinstance(p, dict) else p[0]
                if ident not in old_index:
                    return None
                names.append(ident)
                last_page[ident] = page_number
        page_ids.append(names)
    prefix = set()
    boundaries = []
    for boundary in range(1, len(pages)):
        prefix.update(page_ids[boundary - 1])
        split = len(prefix)
        if split >= changed:
            break
        if (split == 0 or split >= len(old_items)
                or any(last_page[ident] >= boundary for ident in prefix)
                or prefix != {item['id'] for item in old_items[:split]}):
            continue
        boundaries.append((boundary, split))
    if not boundaries:
        return None
    # A partly filled page may end early to make room for artwork. Rather
    # than infer why it ended, *prove* that the old tail starts at an
    # independent compositor boundary by recomposing the unchanged old
    # suffix and comparing all of its exact page geometry.
    chosen = None
    for boundary, split in reversed(boundaries):
        reference_doc = {**old_doc, 'items': old_items[split:]}
        reference, _ = _layout(reference_doc, metrics, None, compact=compact)
        expected_pages = [{**page, 'index': i}
                          for i, page in enumerate(pages[boundary:])]
        if reference['pages'] == expected_pages:
            chosen = boundary, split
            break
    if chosen is None:
        return None
    boundary, split = chosen
    # Cached prefix or not, the public API validates the entire new source.
    assert_document(doc)
    # No alternate wrapping algorithm: restart the existing _layout on only
    # the changed suffix after its independent boundary has been verified.
    suffix_doc = {**doc, 'items': items[split:]}
    tail, stats = _layout(suffix_doc, metrics, None, compact=compact)
    tail['pages'] = [*deepcopy(pages[:boundary]), *(
        {**page, 'index': boundary + i}
        for i, page in enumerate(tail['pages'])
    )]
    tail['revision'] = doc['revision']
    stats.update(mode='complete_page_prefix',
                 reused_prefix_columns=sum(len(page['columns'])
                                           for page in pages[:boundary]),
                 start_index=split)
    return tail, stats


def _recompose_papyrus_text_prefix(doc, old_doc, old_layout, metrics, old_metrics, compact):
    """Reuse complete, unchanged text lanes before the changed boundary.

    This restart is legal only for an obstacle-free continuous stream, with
    unchanged geometry and font metrics. A completed lane depends on the next
    word (including adaptive regrouping), so the next word must be inside the
    unchanged prefix as well. Re-run the sole compositor from that word.
    Decoration and physical x coordinates are regenerated by _pack_pages.
    """
    if (doc['surface']!='papyrus' or old_layout.get('surface')!='papyrus'
            or old_layout.get('document_id')!=doc['id']
            or old_layout.get('revision')!=old_doc.get('revision')
            or metrics!=old_metrics or doc.get('relations') or old_doc.get('relations')
            or any(doc.get(k)!=old_doc.get(k) for k in LAYOUT_PARAMETERS)
            or any(i['type']!='word' for i in doc['items'])
            or any(i['type']!='word' for i in old_doc['items'])
            or len(old_layout['pages'])!=1):
        return None
    items,prior=doc['items'],old_doc['items']
    first_change=next((i for i,(a,b) in enumerate(zip(items,prior)) if a!=b),min(len(items),len(prior)))
    if first_change<2 or (first_change==len(items)==len(prior)):
        return None
    seeds=[];start=0
    for col in old_layout['pages'][0]['columns']:
        placements=col['placements']
        if col['kind']!='words' or col.get('span')!=1 or not placements:
            return None
        end=start+len(placements)
        # Strict inequality deliberately retains the next word as lookahead.
        # Never reuse the last lane, which might be incomplete.
        if end>=first_change or end>=len(prior):break
        if any(isinstance(p,dict)==compact for p in placements):return None
        ids=[p[0] if compact else p['id'] for p in placements]
        if ids!=[obj['id'] for obj in prior[start:end]]:return None
        seeds.append({k:v for k,v in col.items() if k not in ('x','index','width')})
        start=end
    if not seeds:return None
    return _layout(doc,metrics,None,compact=compact,text_prefix=seeds,start_index=start)


def _reuse_style_only_layout(doc: dict, old_doc: dict, old_layout: dict,
                             metrics: dict, old_metrics: dict,
                             compact: bool):
    """Retain exact geometry when only top-level word ink colors have changed.

    The canonical compositor alone owns geometry. A color does not affect
    quadrat packing, glyph sizing or silhouette clearance. In compact mode
    the layout contains no ink colors; detailed projections carry colors on
    word placements, which can be refreshed without typesetting again.
    Bold is deliberately excluded because it expands obstacle clearance.
    """
    if (doc.get('relations') or doc['id'] != old_doc.get('id')
            or old_layout.get('document_id') != doc['id']
            or old_layout.get('revision') != old_doc.get('revision')
            or metrics != old_metrics
            or any(doc.get(key) != old_doc.get(key) for key in LAYOUT_PARAMETERS)):
        return None
    items, prior = doc['items'], old_doc['items']
    if len(items) != len(prior):
        return None
    changed_colors = {}
    for now, before in zip(items, prior):
        if now == before:
            continue
        if (now.get('type') != 'word' or before.get('type') != 'word'
                or now.get('id') != before.get('id')
                or {k: v for k, v in now.items() if k != 'color'}
                   != {k: v for k, v in before.items() if k != 'color'}):
            return None
        changed_colors[now['id']] = word_ink_color(now)
    if not changed_colors:
        return None
    # The unchanged document can still have acquired an invalid duplicated
    # identity through a caller bug; never skip canonical input validation.
    assert_document(doc)
    layout = deepcopy(old_layout)
    for page in layout['pages']:
        for column in page['columns']:
            if column.get('kind') != 'words':
                continue
            for placement in column['placements']:
                if compact:
                    if not isinstance(placement, tuple):
                        return None
                    continue
                if not isinstance(placement, dict):
                    return None
                color = changed_colors.get(placement['id'])
                if color is not None:
                    placement['color'] = color
    layout['revision'] = doc['revision']
    stats = dict(mode='style_only',
                 reused_prefix_columns=sum(len(p['columns']) for p in layout['pages']),
                 reused_suffix_columns=0, computed_columns=0,
                 composed_quadrats=0, start_index=len(items))
    return layout, stats


def incremental_layout_document(doc: dict, previous_document: dict | None = None,
                                previous_layout: dict | None = None,
                                glyph_metrics: dict | None = None,
                                previous_metrics: dict | None = None,
                                compact: bool = False) -> tuple[dict, dict]:
    """Recompose object positions from IDs and sequence, never page anchors.

    A revisioned snapshot can reuse independently verified complete pages
    before the first changed object. The remaining stream is recomposed by
    the same compositor. Compact mode remains a projection, not a second
    typesetting algorithm.
    """
    if previous_document is not None and previous_layout is not None:
        styled = _reuse_style_only_layout(
            doc, previous_document, previous_layout,
            glyph_metrics or {}, previous_metrics or {}, compact)
        if styled is not None:
            return styled
        reused = _recompose_papyrus_text_prefix(
            doc, previous_document, previous_layout,
            glyph_metrics or {}, previous_metrics or {}, compact)
        if reused is not None:
            return reused
        reused = _recompose_after_complete_pages(
            doc, previous_document, previous_layout,
            glyph_metrics or {}, previous_metrics or {}, compact)
        if reused is not None:
            return reused
    previous = ((previous_document, previous_layout, previous_metrics)
                if previous_document is not None and previous_layout is not None else None)
    return _layout(doc, glyph_metrics, previous, compact)


class LayoutSession:
    """Bounded, per-worker snapshot owner, not a second layout engine.

    The sole active document is retained in the layout worker; switching files
    invalidates it. Caller-supplied revision/ticket ensures stale views cannot
    be committed on screen. Only accepted latest revisions update this cache.
    """
    def __init__(self, compact: bool = False):
        self._lanes = {}
        self.compact = compact
        self._document = None
        self._layout = None
        self._metrics = None

    def calculate(self, document: dict, metrics: dict | None = None) -> tuple[dict, dict]:
        self._lanes = {}
        metrics = metrics or {}
        prior = (self._document, self._layout, self._metrics) if self._document else (None, None, None)
        if self._document is not None and document['revision'] < self._document['revision']:
            # Old job: generate a correct result, but never poison newer state.
            return incremental_layout_document(document, *prior[:2], metrics, prior[2], compact=self.compact)
        result, stats = incremental_layout_document(document, *prior[:2], metrics, prior[2], compact=self.compact)
        self._document, self._layout, self._metrics = document, result, metrics
        return result, stats

    def calculate_worker_snapshot(self, document, metrics=None):
        """Cache only validated, copy-on-write records owned by the worker."""
        assert_document(document)
        if not self.compact or document['surface'] != 'papyrus' or document.get('relations'):
            return self.calculate(document, metrics)
        metrics = metrics or {}
        previous = {}
        if (self._document is not None and metrics == self._metrics and
                all(document.get(k) == self._document.get(k) for k in LAYOUT_PARAMETERS)):
            previous = self._lanes
        styled = (_reuse_style_only_layout(document, self._document, self._layout,
                                           metrics, self._metrics, True)
                  if previous else None)
        if styled is not None:
            result, stats = styled
        else:
            # Publish both passes together, only after successful layout.
            fresh = {}
            result, stats = _layout(document, metrics, None, compact=True,
                                    lane_cache=(previous, fresh), validated=True)
            self._lanes = fresh
        self._document, self._layout, self._metrics = document, result, metrics
        return result, stats
