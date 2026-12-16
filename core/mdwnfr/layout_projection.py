"""Expand compact worker records into visible pages using the original physical measurements."""
from __future__ import annotations

from copy import deepcopy

from .cartouches import typeset_cartouche
from .document import (
    DocumentError,
)
from .geometry import word_ink_color
from .layout_flow import (
    typeset_register,
)
from .layout_geometry import (
    MARGIN_MM,
    _art_x,
    _cached_quadrat,
    _physical_auto_flip,
    _quadrat_object_payload,
    _table_width,
)
from .quadrat import (
    _shape_ratio,
    expand_internal,
    expand_to_ink_bottom,
)
from .tables import paginate_table, typeset_table


def expand_compact_page(page: dict, document_by_id: dict[str, dict],
                        glyph_metrics: dict | None = None,
                        width: float | None = None, direction: str = 'rtl',
                        margins_mm: dict | None = None, surface: str | None = None) -> dict:
    """Materialize an exact visible page from compact, read-only column records.

    This is a projection, NOT a second typesetting algorithm: quadrat
    positioning and obstacle clearance were already solved by _layout.
    Only visible page requests call this function. It never mutates the cache.
    """
    glyph_metrics = glyph_metrics or {}
    margins_mm = margins_mm or {'top': MARGIN_MM, 'bottom': MARGIN_MM}
    detailed_columns = []
    for column in page['columns']:
        if column['kind']=='composition':
            detailed_columns.append(deepcopy(column))
            continue
        column_width = column['width'] if width is None else width
        placements = []
        for entry_index,(ident,y,height,extra) in enumerate(column['placements']):
            obj = document_by_id[ident]
            if obj['type']=='register':
                geo=typeset_register(obj,glyph_metrics)
                placements.append({'id':ident,'type':'register','x':_art_x(column['x'],column['width'],extra,obj,direction,column.get('float_offset')),
                    'y':y,'height':height,'width_mm':extra,'register':geo})
                continue
            if obj['type']=='cartouche':
                geo=typeset_cartouche(obj, width if width is not None else column['width']/max(1,column['span']),
                    column['width'],page['height']-margins_mm['top']-margins_mm['bottom'],
                    glyph_metrics,direction)
                placements.append({'id':ident,'type':'cartouche','x':_art_x(column['x'],column['width'],extra,obj,direction,column.get('float_offset')),
                    'y':y,'height':height,'width_mm':extra,'cartouche':geo})
                continue
            if obj['type']=='table':
                sign_width=width if width is not None else column['width']/max(1,column['span'])
                if surface == "papyrus":
                    table_width = _table_width(obj, sign_width, None)
                else:
                    # On fixed sheets the stored width covers whole lanes.
                    table_width = max(1, round(extra / sign_width)) * sign_width
                geometry=typeset_table(obj,sign_width,table_width,None,glyph_metrics,direction)
                fragments=paginate_table(geometry,page['height']-margins_mm['top']-margins_mm['bottom'])
                fi=column.get('table_fragment_index',0)
                if fi>=len(fragments):raise DocumentError('Outdated table fragment revision')
                placements.append({'id':ident,'type':'table','x':_art_x(column['x'],column['width'],extra,obj,direction,column.get('float_offset')),
                    'y':y,'height':height,'width_mm':extra,'table':fragments[fi]})
                continue
            if obj['type'] in ('clipart','image'):
                image_w = extra  # exact width saved by the authoritative compositor
                px=_art_x(column['x'], column['width'],image_w,
                             obj, direction, column.get('float_offset'))
                placements.append({'id':ident, 'type':obj['type'],
                                   'artwork_id':obj.get('artwork_id'), 'flip':obj['flip'],
                                   'resolved_flip':_physical_auto_flip(obj,px,page['width'],direction,
                                      surface=='papyrus'),
                                   'width_mm':round(image_w,5),
                                   'y':y, 'height':height,'x':px})
                continue
            signs = obj['signs']
            spelling = tuple(signs)
            ratios = tuple(_shape_ratio(sign, glyph_metrics) for sign in spelling)
            plan=column.get('adaptive_variants',{}).get(ident)
            source=_cached_quadrat(spelling,column_width,ratios,regroup=tuple(plan) if plan is not None else None)
            last_ink=(ident in column.get('sector_terminal_ids',())
                      or (column.get('terminal_gap_removed')
                          and entry_index==len(column['placements'])-1))
            quadrat=(expand_to_ink_bottom(source,extra) if last_ink
                     else expand_internal(source,extra))
            placements.append({'id': ident, 'type': 'word', 'signs': signs,
                               'color': word_ink_color(obj),
                               **({'heading':obj['heading']} if 'heading' in obj else {}),
                               'bold': obj.get('bold', False),
                               'y': y, 'height': height,
                                'quadrat': _quadrat_object_payload(obj,quadrat),
                               'x': column['x'],
                               **({'linked_to':column['flow_links'][ident]}
                                  if ident in column.get('flow_links',{}) else {})})
        detailed_columns.append({**column, 'placements': placements})
    return {**page, 'columns': detailed_columns}


def expand_compact_layout(snapshot: dict, document_by_id: dict[str, dict],
                          glyph_metrics: dict | None = None) -> dict:
    """For testing / explicit full-geometry callers only; never retain in worker."""
    return {**snapshot, 'pages': [expand_compact_page(page, document_by_id, glyph_metrics,
                                      width=snapshot['column_width_mm'],
                                      direction=snapshot['direction'],
                                      margins_mm=snapshot.get('margins_mm'),surface=snapshot.get('surface'))
                                  for page in snapshot['pages']]}
