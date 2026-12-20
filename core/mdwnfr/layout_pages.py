"""Project completed writing lanes onto pages and derive dividers from visible ink."""
from __future__ import annotations

from .document import (
    asset_mask,
    validated_margins,
)
from .geometry import divider_policy, writing_scale
from .layout_geometry import (
    _art_x,
    _intersect_ink_runs,
    _physical_auto_flip,
    divider_ink_runs,
)
from .quadrat import (
    gap_for_column,
)
from .silhouette import (
    free_sectors,
    solid_object_mask,
)
from .typography import divider_stroke_mm


def _pack_pages(doc: dict, columns: list[dict], width: float, page_width: float,
                page_height: float, page_capacity: int | None,
                compact: bool = False, nested_masks: dict | None = None) -> list[dict]:
    margins = validated_margins(doc)
    gap = gap_for_column(width)
    ruled_columns = divider_policy(doc.get('style_profile')) == 'occupied-columns'
    # Text columns alone consume writing slots. Floating objects are
    # zero-span overlays with independent silhouettes and clearance. Their
    # anchors may extend across several slots without reserving any of them.
    page_chunks: list[list[dict]] = []
    if page_capacity is None:
        page_chunks = [columns]
    else:
        chunk: list[dict] = []
        occupied = 0
        for seed in columns:
            span = seed.get('span', 1)
            if chunk and (seed.get('break_before') or
                          occupied >= page_capacity or occupied + span > page_capacity):
                # Floating objects consume zero slots. Even so, an object
                # that follows a completely filled page belongs to the next
                # page, never beyond the physical right/left paper edge.
                page_chunks.append(chunk)
                chunk, occupied = [], 0
            chunk.append(seed)
            occupied += span
        if chunk:
            page_chunks.append(chunk)
    if not page_chunks:
        page_chunks = [[]]
    pages: list[dict] = []
    clipart_by_id={o['id']:o for o in doc['items'] if o['type'] in ('clipart','image')}
    nested_by_id={o['id']:o for o in doc['items'] if o['type'] in ('table','cartouche','register')}
    owners={o['id']:o for o in doc['items']}
    nested_masks=nested_masks or {}
    for chunk in page_chunks:
        occupied = sum(seed.get('span', 1) for seed in chunk)
        # Nontext overlays have zero flow span, but can extend the papyrus
        # writing surface even when the document contains no text columns.
        cursor = 0
        page_extent = occupied
        for seed in chunk:
            page_extent = max(page_extent,
                cursor+seed.get('slot_offset',0)+seed.get('slot_width',seed.get('span',1)))
            cursor += seed.get('span',1)
        page_w = (margins['left']+margins['right']+page_extent*width
                  if page_capacity is None else page_width)
        positioned: list[dict] = []
        slot = 0
        for ci, seed in enumerate(chunk):
            span = seed.get('span', 1)
            used_slots = seed.get('slot_width', span)
            effective_slot = slot + seed.get('slot_offset', 0)
            col_width = used_slots * width
            x = (page_w-margins['right']-(effective_slot+used_slots)*width if doc['direction'] == 'rtl'
                 else margins['left']+effective_slot*width)
            placements = seed['placements'] if compact else []
            composite=seed.get('kind')=='composition'
            if composite:
                root=seed['composition_root_id']
                if 'composition_logical_delta' in seed:
                    delta=seed['composition_logical_delta']
                    gx=round(x+delta if doc['direction']=='ltr'
                             else x+col_width-seed['composition_width']-delta,5)
                else:
                    gx=_art_x(x,col_width,seed['composition_width'],owners[root],doc['direction'],seed.get('float_offset'))
                placements=[{**member,'x':round(gx+member['x'],5),
                             'y':round(seed['text_top']+member['y'],5)} for member in seed['placements']]
            elif not compact:
                for placement in seed['placements']:
                    if placement['type'] in ('table','cartouche','register'):
                        owner=nested_by_id[placement['id']]
                        ox=_art_x(x,col_width,placement['width_mm'],owner,
                                  doc['direction'],seed.get('float_offset'))
                        placements.append({**placement,'x':ox})
                    elif placement['type'] in ('clipart','image'):
                        owner=clipart_by_id[placement['id']]
                        px=_art_x(x,col_width,placement['width_mm'],owner,
                                  doc['direction'],seed.get('float_offset'))
                        placements.append({**placement,'x':px,
                           'resolved_flip':_physical_auto_flip(owner,px,page_w,
                              doc['direction'],page_capacity is None)})
                    else:
                        placements.append({**placement,'x':round(x,5)})
            positioned.append({'placements':placements,
                               'text_top':seed['text_top'], 'text_bottom':seed['text_bottom'],
                               **({'text_runs':seed['text_runs']} if 'text_runs' in seed else {}),
                               'kind':seed.get('kind','words'), 'span':span,
                               **({'composition_root_id':root,'composition_x':gx,
                                   'composition_width':seed['composition_width']} if composite else {}),
                               **({'ink_bottom_aligned':True} if seed.get('ink_bottom_aligned') else {}),
                               **({'terminal_gap_removed':True} if seed.get('terminal_gap_removed') else {}),
                               **({'sector_terminal_ids':seed['sector_terminal_ids']} if 'sector_terminal_ids' in seed else {}),
                               **({'adaptive_variants':seed['adaptive_variants']} if 'adaptive_variants' in seed else {}),
                               **({'symbol_gap_justify':True} if seed.get('symbol_gap_justify') else {}),
                               **({'table_fragment_index':seed['table_fragment_index']} if 'table_fragment_index' in seed else {}),
                               'x':round(x,5), 'width':col_width,'index':ci,
                               **({'slot_offset':seed['slot_offset'],'slot_width':used_slots}
                                  if 'slot_offset' in seed else {}),
                               **({'float_offset':seed['float_offset']}
                                  if 'float_offset' in seed else {})})
            slot += span
        # Lines are derived decoration, never inputs to text geometry.
        # They stop near actual silhouette ink (not its rectangular frame)
        # and resume in unobstructed sectors after the shared column gap.
        artworks=[]
        word_slots = {}
        for col in positioned if ruled_columns else ():
            if col['kind']=='composition':
                root=col['composition_root_id']
                artworks.append({'id':root,'mask':nested_masks[root],
                    'x':col['composition_x'],'y':col['text_top'],'width_mm':col['composition_width'],
                    'height':col['text_bottom']-col['text_top'],'flip':'normal'})
            elif col['kind']=='clipart' and col['placements']:
                art=col['placements'][0]
                if isinstance(art,dict): artworks.append({**art, 'flip':art['resolved_flip'], 'mask':asset_mask(clipart_by_id[art['id']])})
                else:
                    ident, ay, ah, aw=art
                    obj=clipart_by_id[ident]
                    artworks.append({'id':ident,'artwork_id':obj.get('artwork_id'), 'mask':asset_mask(obj),
                      'flip':_physical_auto_flip(obj,_art_x(col['x'],col['width'],aw,obj,doc['direction'],col.get('float_offset')),page_w,doc['direction'],page_capacity is None),'y':ay,'height':ah,
                      'width_mm':aw,'x':_art_x(col['x'],col['width'],aw,obj,doc['direction'],
                                               col.get('float_offset'))})
            elif col['kind'] in ('table','cartouche','register') and col['placements']:
                pos=col['placements'][0]
                ident=pos['id'] if isinstance(pos,dict) else pos[0]
                owner=nested_by_id[ident]
                if col['kind']=='cartouche' and owner['orientation']=='vertical':
                    # A name counts as writing for the entire height of its frame.
                    x=pos['x'] if isinstance(pos,dict) else _art_x(
                        col['x'],col['width'],pos[3],owner,doc['direction'],col.get('float_offset'))
                    index=int((x-margins['left'])/width)
                    word_slots.setdefault(index,[]).append((col['text_top'],col['text_bottom']))
                    continue
                if isinstance(pos,dict):
                    artworks.append({'id':pos['id'],'mask':nested_masks.get(pos['id']),
                      'width_mm':pos['width_mm'],'height':pos['height'],
                      'x':pos['x'],'y':pos['y'],'flip':'normal'})
                else:
                    ident,oy,oh,ow=pos
                    artworks.append({'id':ident,'mask':nested_masks.get(ident),
                      'width_mm':ow,'height':oh,
                      'x':_art_x(col['x'],col['width'],ow,owner,doc['direction'],col.get('float_offset')),
                      'y':oy,'flip':'normal'})
        dividers=[]
        # Dividers decorate ACTUAL shared writing, not empty columns.
        # Each word's measured ink is already represented by text_runs.
        # Bridge only short normal inter-quadrat gaps, never a long
        # illustration-caused gap or unused lower part of a column.
        for col in positioned if ruled_columns else ():
            if col['kind'] != 'words' or not col['placements']:
                continue
            index = round((col['x']-margins['left'])/width)
            word_slots.setdefault(index, []).extend(col.get('text_runs', ()))
        divider_thickness = divider_stroke_mm(doc['font_size_pt']) * writing_scale(doc)
        clearance = gap
        for index in sorted(word_slots):
            if index+1 not in word_slots:
                continue
            x = margins['left']+(index+1)*width
            left_ink = divider_ink_runs(word_slots[index], width/2)
            right_ink = divider_ink_runs(word_slots[index+1], width/2)
            spans = _intersect_ink_runs(left_ink, right_ink)
            for art in artworks:
                if (x + divider_thickness/2 + clearance <= art['x'] or
                        x - divider_thickness/2 - clearance >= art['x'] + art['width_mm']):
                    continue
                # The obstacle's actual 2D painted contour, not its square
                # image frame, interrupts the decorative line. Apply the same
                # same 10%-of-column gap as the text collision engine.
                # Transparent areas may contain a divider if both word
                # columns carry ink there; no page-layout decisions change.
                remaining = []
                for segment_top,segment_bottom in spans:
                    remaining.extend(free_sectors(
                        art.get('artwork_id'),
                        mask=art.get('mask'),
                        image_width=art['width_mm'], image_height=art['height'],
                        x_offset=art['x'],
                        slot_left=x-divider_thickness/2,
                        slot_right=x+divider_thickness/2,
                        top=segment_top,bottom=segment_bottom,
                        clearance=clearance,flip=art.get('flip','normal'),
                        image_top=art['y']))
                spans = remaining
                if not spans:
                    break
            for top,bottom in spans:
                if bottom>top+1e-6:
                    dividers.append({'x':round(x,5),'y1':round(top,5),
                                     'y2':round(bottom,5),
                                     'thickness_mm':divider_thickness})
        # Anchored text is still text. It can form columns at physical
        # origins that do not coincide with the document's global grid.
        # Derive rules from those origins rather than the composition's
        # bounding rectangle (which includes both writing and artwork).
        if ruled_columns:
            linked_lanes = {}
            linked_ink = []
            figure_parts = [a for a in artworks
                            if a['id'] not in {p['composition_root_id']
                                for p in positioned if p['kind']=='composition'}]
            for col in positioned:
                if col['kind'] != 'composition':
                    continue
                for p in col['placements']:
                    if p['type'] != 'word':
                        owner = owners[p['id']]
                        figure_parts.append({
                            'id':p['id'], 'x':p['x'], 'y':p['y'],
                            'width_mm':p['width_mm'], 'height':p['height'],
                            'mask':asset_mask(owner) if p['type'] in ('clipart','image') else solid_object_mask(),
                            'flip':p.get('resolved_flip','normal'),
                            'artwork_id':p.get('artwork_id')})
                        continue
                    # The physical lane origin is the left edge in both
                    # reading directions; ink rectangles account for RTL.
                    x = round(p['x'], 4)
                    glyphs = p['quadrat']['signs']
                    rtl = p.get('direction',doc['direction']) == 'rtl'
                    linked_lanes.setdefault(x, []).extend(
                        (p['y']+g['y'],p['y']+g['y']+g['height']) for g in glyphs)
                    linked_ink.extend((
                        p['x']+(p['width_mm']-g['x']-g['width'] if rtl else g['x']),
                        p['y']+g['y'],g['width'],g['height']) for g in glyphs)
            if linked_lanes:
                all_lanes = {round(margins['left']+i*width,4): list(runs)
                             for i,runs in word_slots.items()}
                for x,runs in linked_lanes.items():
                    all_lanes.setdefault(x, []).extend(runs)
                xs = sorted(all_lanes)
                for lx,rx in zip(xs,xs[1:]):
                    if lx not in linked_lanes and rx not in linked_lanes:
                        continue
                    # Only neighboring, non-overlapping column frames.
                    if not width-0.0002 <= rx-lx <= 1.5*width:
                        continue
                    x = (lx+width+rx)/2
                    spans = _intersect_ink_runs(
                        divider_ink_runs(all_lanes[lx],width/2),
                        divider_ink_runs(all_lanes[rx],width/2))
                    for art in figure_parts:
                        if not spans:
                            break
                        if x < art['x']-clearance or x > art['x']+art['width_mm']+clearance:
                            continue
                        spans = [sector for a,b in spans for sector in free_sectors(
                            art.get('artwork_id'),mask=art.get('mask'),
                            image_width=art['width_mm'],image_height=art['height'],
                            x_offset=art['x'],image_top=art['y'],
                            slot_left=x-divider_thickness/2,
                            slot_right=x+divider_thickness/2,
                            top=a,bottom=b,clearance=clearance,flip=art.get('flip','normal'))]
                    # Unusual manually anchored labels may cross the rule.
                    # Subtract only their actual ink, not the whole composition.
                    for gx,gy,gw,gh in linked_ink:
                        if gx < x+divider_thickness/2 and gx+gw > x-divider_thickness/2:
                            spans = [(a,b) for lo,hi in spans
                                     for a,b in ((lo,min(hi,gy)),(max(lo,gy+gh),hi))
                                     if b>a+1e-6]
                    for a,b in spans:
                        if b>a+1e-6:
                            dividers.append({'x':round(x,5),'y1':round(a,5),
                                             'y2':round(b,5),'thickness_mm':divider_thickness})
                # Coalesce shared rules from the ordinary grid and anchored
                # lanes so their intersections are never painted twice.
                by_x = {}
                for line in dividers:
                    key = round(line['x'],4)
                    by_x.setdefault(key,[]).append((line['y1'],line['y2']))
                dividers = [{'x':round(x,5),'y1':round(a,5),'y2':round(b,5),
                             'thickness_mm':divider_thickness}
                            for x,runs in sorted(by_x.items())
                            for a,b in divider_ink_runs(runs,0)]
        pages.append({'index':len(pages),'width':page_w,
                      'height':page_height,'columns':positioned,'dividers':dividers})
    return pages
