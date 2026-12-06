"""MdwNfr object-sequence compositor.

Documents retain stable ordered IDs; pages and columns are ephemeral layout.
Every object contributes measured geometry and silhouette clearance. The
renderer consumes only projected layout data and never decides text wrapping.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from math import ceil, floor
import json
from .document import SURFACES, assert_document, DocumentError, artwork_catalog, validated_margins, symbol_ids_for_word, register_document, asset_for, asset_mask
from .quadrat import compose, expand_internal, expand_to_ink_bottom, _shape_ratio, gap_for_column, regrouping_cost
from .silhouette import free_sectors, free_word_starts, solid_object_mask, cartouche_object_mask, silhouettes_collide, union_object_mask
from .tables import typeset_table, paginate_table, TableError
from .cartouches import typeset_cartouche, CartoucheError
from .typography import divider_stroke_mm
from .geometry import writing_scale, document_grid, word_ink_color, divider_policy
from .stage import stage_active, aligned_top

MARGIN_MM = 18.0
PT_TO_MM = 25.4 / 72.0
LAYOUT_PARAMETERS = ('id', 'direction', 'surface', 'font_size_pt', 'papyrus_height_mm', 'margins_mm', 'style_profile', 'relations')


def _artwork_dimensions(item: dict, available_height: float, available_width: float) -> tuple[float,float]:
    """One physical size policy for layout and canonical edit preflight."""
    asset=asset_for(item) if item['type']=='clipart' else None
    iw=float(item['width_mm'])
    ih=iw*(asset['default_height_mm']/asset['default_width_mm']
           if asset else item['pixel_height']/item['pixel_width'])
    scale=min(1.,available_width/iw,available_height/ih)
    if scale<1-1e-8:
        if item.get('fixed_size'):
            raise DocumentError('Fixed-size artwork exceeds its writing frame; resize the artwork or enlarge the frame')
        if stage_active(item):
            raise DocumentError('Calibrated or aligned artwork exceeds its local writing frame')
    return iw*scale,ih*scale


def _artwork_frame(doc: dict, register_projection: bool) -> tuple[float,float]:
    margins=validated_margins(doc)
    if doc['surface']=='papyrus':
        height=doc['papyrus_height_mm']
        limit=doc.get('_register_width_limit_mm') if register_projection else None
        maximum=float('inf') if limit is None else limit-margins['left']-margins['right']
    else:
        page_width,height=SURFACES[doc['surface']]
        nominal=column_width_mm(doc['font_size_pt'])*writing_scale(doc)
        capacity,width=fixed_page_column_grid(page_width-margins['left']-margins['right'],nominal)
        maximum=capacity*width
    return height-margins['top']-margins['bottom'],maximum


def fit_initial_artwork(item: dict, doc: dict, *, register_projection: bool = False) -> dict:
    """Fit only at explicit insertion; freeze the resulting authored size."""
    height,width=_artwork_frame(doc,register_projection)
    fitted,_=_artwork_dimensions(item,height,width)
    if fitted<6-1e-8:
        raise DocumentError('Artwork cannot fit at its minimum permitted size')
    return {**item,'width_mm':max(6.,fitted),'fixed_size':True}


def artwork_ink_conflict(rectangles, artworks, clearance):
    """Check glyph rectangles against protected, physically oriented artwork bodies."""
    for x,y,w,h in rectangles:
        for art in artworks:
            ax,ay,aw,ah=(art[k] for k in ('x','y','width','height'))
            if x>=ax+aw+clearance or x+w<=ax-clearance or y>=ay+ah+clearance or y+h<=ay-clearance:
                continue
            free=free_sectors(art.get('artwork_id'),mask=art.get('mask'),
                image_width=aw,image_height=ah,x_offset=ax,image_top=ay,
                slot_left=x,slot_right=x+w,top=y,bottom=y+h,
                clearance=clearance,flip=art.get('flip','normal'))
            if not any(a<=y+1e-6 and b>=y+h-1e-6 for a,b in free):
                return True
    return False


def linked_text_conflict(ink: list[dict], cell: float) -> tuple[str, str] | None:
    """First positive intersection of glyph rectangles belonging to distinct linked words.

    Exact rectangle tests follow a spatial broad phase in physical coordinates.
    Figure bodies also exclude linked glyphs; graphical containment remains
    intentional. No anchor is moved until Adjust is requested.
    """
    artworks = [part for part in ink if part.get('artwork_body')]
    glyphs=[]
    bins = {}
    for part in ink:
        owner = part.get('word_id')
        if owner is None:
            continue
        x, y, w, h = (part[k] for k in ('x','y','width','height'))
        if w <= 0 or h <= 0:
            continue
        glyphs.append((owner,x,y,w,h))
        keys = [(i,j) for i in range(floor(x/cell),ceil((x+w)/cell))
                     for j in range(floor(y/cell),ceil((y+h)/cell))]
        for key in keys:
            for other, ox, oy, ow, oh in bins.get(key, ()):
                if owner != other and min(x+w,ox+ow)-max(x,ox)>1e-8 and min(y+h,oy+oh)-max(y,oy)>1e-8:
                    return other, owner
        for key in keys:
            bins.setdefault(key,[]).append((owner,x,y,w,h))
    for owner,x,y,w,h in glyphs:
        if artwork_ink_conflict([(x,y,w,h)],artworks,gap_for_column(cell)):
            return owner, owner
    return None


def object_clearance_mm(column_width: float) -> float:
    """The shared 10%-of-column gap between objects and visible ink.

    The same physical distance applies to normal text, floated text, tables,
    cartouches, raster images, and decorative dividers. It is derived from the
    active writing-column width, never from object bounds or screen pixels.
    """
    return gap_for_column(column_width)


def divider_ink_runs(runs, bridge_mm: float) -> list[tuple[float, float]]:
    """Merge measured text-ink spans only across ordinary short word gaps.

    A divider is a derived decoration, not a second layout system. No line
    may be invented across a gap wider than half a writing column; this leaves
    object/empty lanes unruled without changing the text compositor.
    """
    merged = []
    for top, bottom in sorted(runs):
        if bottom <= top:
            continue
        if merged and top <= merged[-1][1] + bridge_mm + 1e-8:
            merged[-1] = (merged[-1][0], max(merged[-1][1], bottom))
        else:
            merged.append((top, bottom))
    return merged


def _intersect_ink_runs(left: list[tuple[float, float]],
                       right: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Intersect sorted, nonoverlapping ink runs in O(left + right).

    Caller supplies divider_ink_runs output. A pairwise Cartesian product
    scaled quadratically with the number of disjoint decorated text sectors.
    The sweep retains the exact same overlap and bridging semantics.
    """
    overlaps = []
    i = j = 0
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        if min(b, d) > max(a, c) + 1e-8:
            overlaps.append((max(a, c), min(b, d)))
        if b <= d:
            i += 1
        if d <= b:
            j += 1
    # Overlaps are already in ascending origin order. Merge inline to avoid
    # the original helper's unnecessary second O(k log k) sorting pass.
    merged = []
    for top, bottom in overlaps:
        if merged and top <= merged[-1][1] + 1e-8:
            merged[-1] = (merged[-1][0], max(merged[-1][1], bottom))
        else:
            merged.append((top, bottom))
    return merged


def _anchor_word_ink(index: dict[int, list[tuple[float, float, float, float]]],
                     x: float, artwork_width: float, clearance: float,
                     column_width: float) -> list[tuple[float, float, float, float]]:
    """Fetch a conservative candidate set; the caller tests exact glyph ink.

    Glyphs belong to one nominal reading slot. Include an extra neighboring
    slot on both sides to remain conservative at floating-point boundaries.
    Scanning indexed slots rather than all preceding glyphs matters for long
    illustrated documents and does not approximate the collision geometry.
    """
    first=max(0,int((x-clearance)//column_width)-1)
    stop=int((x+artwork_width+clearance)//column_width)+2
    return [glyph for i in range(first,stop) for glyph in index.get(i, ())]


def fixed_page_column_grid(usable_width:float,nominal_width:float)->tuple[int,float]:
    """Share the sub-column horizontal remainder equally across fixed-paper slots.

    Do not apply this to papyrus, whose page width grows with its contents.
    """
    if usable_width<nominal_width or nominal_width<=0:
        raise DocumentError('Font too large for selected paper width')
    count=max(1,int((usable_width+1e-9)//nominal_width))
    return count,usable_width/count


def column_width_mm(font_size_pt: float) -> float:
    return float(font_size_pt) * PT_TO_MM * 2.0


def _art_x(column_x: float, column_width: float, image_width: float,
           owner: dict, direction: str, offset_override: float | None = None) -> float:
    """Page-local position, derived from the logical anchor and facing direction.

    A positive offset lets the object float *forward* in reading order across
    arbitrarily many adjacent slots. It does not store a page coordinate.
    """
    column_x = round(column_x, 5)
    requested = (owner.get('x_offset_mm', 0.0) if offset_override is None
                 else offset_override)
    if requested < 0:
        # Artwork floats backwards from the beginning of its normal band.
        # The compositor has already cleared all affected predecessor slots.
        return round(column_x - abs(requested) if direction == 'ltr'
                     else column_x + column_width - image_width + abs(requested), 5)
    lead = min(requested, max(0.0,column_width-image_width))
    if lead > 0:
        return round(column_x + (column_width - image_width - lead
                       if direction == 'rtl' else lead), 5)
    return round(column_x + (column_width-image_width)*owner.get('x_align',0.0 if owner.get('type') in ('table','cartouche','register') else 0.5), 5)


def _physical_auto_flip(owner: dict, physical_x: float, page_w: float,
                        direction: str, papyrus: bool = False) -> str:
    """Resolve visual facing ONCE in the Python layout, not in the renderer.

    This same result is used for 2D mask intersection and painted artwork.
    Papyrus has no fixed right edge; its center follows document direction.
    """
    if owner['flip']!='auto':return owner['flip']
    if owner['type']=='image':natural='left'
    else:natural=asset_for(owner)['native_facing']
    if natural=='neutral':return 'normal'
    if papyrus:inward='left' if direction=='rtl' else 'right'
    else:
        inward=('right' if physical_x<page_w/3 else
                'left' if physical_x>page_w*2/3 else
                ('left' if direction=='rtl' else 'right'))
    return 'normal' if natural==inward else 'mirror'


def _linked_word_direction(owner: dict, resolved_flip: str, scope_direction: str) -> str:
    """Caption direction follows known physical facing, not the page direction.

    Only catalogued art has authoritative facing metadata. Imported images and
    neutral artwork fall back to their scope; never infer a person's orientation
    from the fact that an arbitrary image is horizontally reflected.
    """
    if owner['type'] != 'clipart':
        return scope_direction
    facing = asset_for(owner)['native_facing']
    if facing == 'neutral':
        return scope_direction
    if resolved_flip == 'mirror':
        facing = 'right' if facing == 'left' else 'left'
    return 'ltr' if facing == 'left' else 'rtl'


def _logical_auto_flip(owner:dict, logical_x:float, image_w:float,
                       page_w:float, margins:dict, direction:str, papyrus:bool) -> str:
    physical_x=(margins['left']+logical_x if direction=='ltr' else
                page_w-margins['right']-logical_x-image_w)
    return _physical_auto_flip(owner,physical_x,page_w,direction,papyrus)


@lru_cache(maxsize=32768)
def _cached_quadrat(spelling: tuple[str, ...], width: float,
                    ratios: tuple[float, ...],
                    gap: float | None = None, regroup: tuple[int,int] | None = None):
    # Using normalized outline ratios and the shared gap in the key prevents
    # stale geometry after either font metrics or column spacing changes.
    return compose(list(spelling), width, dict(zip(spelling, ratios)),
                   gap=gap,regroup=regroup)


@lru_cache(maxsize=2048)
def _adaptive_candidates(spelling, width, ratios):
    """Bounded local alternatives using only the canonical row constructors."""
    natural=_cached_quadrat(spelling,width,ratios)
    if len(spelling)<2:return ()
    # Inspect the beginning/end and nearby natural group boundaries. A long
    # word must not turn one line break into an unbounded combinatorial search.
    starts=sorted({j for row in natural.rows for j in (row[0],row[-1])})
    if len(starts)>10:starts=starts[:5]+starts[-5:]
    seen={natural};options=[]
    for i in starts:
        for mode in range(6):
            try:shape=_cached_quadrat(spelling,width,ratios,regroup=(i,mode))
            except ValueError:continue
            if shape in seen:continue
            seen.add(shape)
            cost=regrouping_cost(natural,shape)
            if cost:options.append((cost,(i,mode),shape))
    return tuple(sorted(options,key=lambda v:(v[0],abs(v[2].height-natural.height),v[1])))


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
                if isinstance(pos,dict):
                    artworks.append({'id':pos['id'],'mask':nested_masks.get(pos['id']),
                      'width_mm':pos['width_mm'],'height':pos['height'],
                      'x':pos['x'],'y':pos['y'],'flip':'normal'})
                else:
                    ident,oy,oh,ow=pos
                    owner=nested_by_id[ident]
                    artworks.append({'id':ident,'mask':nested_masks.get(ident),
                      'width_mm':ow,'height':oh,
                      'x':_art_x(col['x'],col['width'],ow,owner,doc['direction'],col.get('float_offset')),
                      'y':oy,'flip':'normal'})
        dividers=[]
        # Dividers decorate ACTUAL shared writing, not empty columns.
        # Each word's measured ink is already represented by text_runs.
        # Bridge only short normal inter-quadrat gaps, never a long
        # illustration-caused gap or unused lower part of a column.
        word_slots = {}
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


def _quadrat_object_payload(item: dict, quad) -> dict:
    """Project persistent symbol IDs into a quadrat without moving its glyphs."""
    payload=quad.payload()
    for atom, uid in zip(payload['signs'],symbol_ids_for_word(item)):
        atom['id']=uid
    return payload


def _layout(doc: dict, glyph_metrics: dict | None,
            previous: tuple[dict, dict, dict | None] | None,
            compact: bool = False, *, register_projection: bool = False,
            text_prefix: list[dict] | None = None, start_index: int = 0,
            reserved_objects: dict | None = None, protect_objects: bool = True) -> tuple[dict, dict]:
    """Object-sequence compositor.

    Persistent document objects know nothing about pages or columns. A single
    placement cursor traverses the ordered stream. Every non-word object adds
    one silhouette to the current page; every quadrat is fitted against the
    same silhouette set. Column and page membership are derived projections,
    never properties of document objects.
    """
    assert_document(doc, register_projection=register_projection)
    metrics = glyph_metrics or {}
    surface = doc['surface']
    papyrus = surface == 'papyrus'
    margins = validated_margins(doc)
    width = column_width_mm(doc['font_size_pt']) * writing_scale(doc)
    if papyrus:
        page_width, page_height, capacity = 0.0, float(doc['papyrus_height_mm']), None
        # A fixed register has a real horizontal boundary even though its
        # internal stream is papyrus. Fit its grid to that boundary using
        # the same remainder-sharing rule as a fixed sheet. Keep the
        # continuous stream (no pagination or silently discarded columns).
        limit = doc.get('_register_width_limit_mm') if register_projection else None
        if limit is not None:
            available = limit - margins['left'] - margins['right']
            if available >= width:
                _, width = fixed_page_column_grid(available, width)
    else:
        page_width, page_height = SURFACES[surface]
        usable_width = page_width - margins['left'] - margins['right']
        capacity, width = fixed_page_column_grid(usable_width, width)
    gap = gap_for_column(width)
    top = margins['top']
    bottom = page_height - margins['bottom']
    usable_height = bottom - top
    if usable_height <= 0:
        raise DocumentError('No writing region remains inside the margins')

    stats = dict(mode='object_stream', reused_prefix_columns=0,
                 reused_suffix_columns=0, computed_columns=0,
                 composed_quadrats=0, start_index=0)
    if previous is not None:
        before, old, old_metrics = previous
        if (doc['id'] == before.get('id')
                and all(doc.get(key) == before.get(key) for key in LAYOUT_PARAMETERS)
                and doc['items'] == before.get('items')
                and metrics == (old_metrics or {})
                and old.get('document_id') == doc['id']):
            result = deepcopy(old)
            result['revision'] = doc['revision']
            stats['mode'] = 'unchanged'
            stats['reused_prefix_columns'] = sum(len(p['columns']) for p in old['pages'])
            stats['start_index'] = len(doc['items'])
            return result, stats

    # One object stream, one spatial cursor, one obstacle registry.
    columns = deepcopy(text_prefix) if text_prefix else []
    if columns:
        stats.update(mode='papyrus_text_prefix',reused_prefix_columns=len(columns),start_index=start_index)
    # First pass chooses object anchors against other protected objects.
    # Only if preceding ink blocks a chosen anchor, repeat the SAME text
    # compositor with every protected silhouette already reserved.
    priority = (protect_objects and papyrus and doc.get('style_profile') is not None
                and text_prefix is None and reserved_objects is None)
    reserved = {} if priority else None
    needs_protected_reflow = False
    nested_masks = {} if reserved_objects is None else dict(reserved_objects['masks'])
    obstacles = [] if reserved_objects is None else list(reserved_objects['obstacles'])
    relations = [r for r in doc.get('relations') or [] if not r.get('pending')]
    objects = {obj['id']:obj for obj in doc['items']}
    # Flow links preserve semantic ownership without allocating a second
    # writing system. Only explicitly positioned labels are geometric children.
    flow_links = {r['source_id']:r['target_id'] for r in relations if r.get('flow')}
    anchored = [r for r in relations if not r.get('flow')]
    linked_sources = {r['source_id'] for r in anchored}
    children = {}
    for relation in anchored:
        children.setdefault(relation['target_id'], []).append(relation)
    stream = doc['items']
    if flow_links:
        # Schedule a linked figure no later than the first word of its range.
        # Keep every word in its original reading order. A nested graphical
        # owner travels with its root, rather than being drawn twice.
        parents = {r['source_id']:r['target_id'] for r in anchored}
        def root_of(ident):
            while ident in parents:
                ident = parents[ident]
            return ident
        index = {item['id']:i for i,item in enumerate(stream)}
        first = {}
        for source,target in flow_links.items():
            root = root_of(target)
            first[root] = min(first.get(root,index[root]),index[source],index[root])
        scheduled = {}
        for root,at in first.items():
            if at < index[root]:
                scheduled.setdefault(at,[]).append(root)
        moved = {ident for roots in scheduled.values() for ident in roots}
        stream = [item for i,obj in enumerate(stream)
                  for item in ([objects[ident] for ident in sorted(scheduled.get(i,()),key=index.get)]
                               + ([] if obj['id'] in moved else [obj]))]
    # Completed word ink is indexed by reading slot. Artwork anchor trials
    # consult only slots touching its horizontal footprint, without changing
    # any silhouette/collision checks or persisted geometry.
    word_ink_by_slot = {}
    # Legal ink origins depend on the current obstacle set, slot and spelling,
    # not the advancing word cursor. Reuse them across repeated words.
    origin_cache = {}
    slot = len(columns)  # restart only at certified complete text-only lanes
    pending = []             # (object, quadrat, y) in one reading-order lane
    adaptive=papyrus and doc.get('style_profile') is not None
    variants={}              # chosen row plans for this lane only
    lane_start = top
    lane_cursor = top
    overlay = None            # [base_slot, object_span, current_slot_index]
    warnings = []

    def quadrat_for(item):
        signs=tuple(item['signs'])
        ratios = tuple(_shape_ratio(sign, metrics) for sign in signs)
        before = _cached_quadrat.cache_info().misses
        shape = _cached_quadrat(signs, width, ratios,gap=gap)
        stats['composed_quadrats'] += _cached_quadrat.cache_info().misses - before
        return shape

    def clear_page():
        nonlocal slot, obstacles, word_ink_by_slot
        slot = 0
        obstacles = []
        word_ink_by_slot = {}
        origin_cache.clear()

    def finish_lane(overflow=False):
        """Justify each uninterrupted text sector without crossing artwork.

        An illustration may divide a single reading column into distinct
        upper/lower sectors. Justifying the whole column with one shared
        adjustment leaves those sectors loose whenever a glyph in any one
        sector reaches the illustration. Each run instead uses its own legal
        whitespace budget, preserving sign size and document order.
        """
        nonlocal pending, slot, lane_cursor
        if not pending:
            return
        left = slot * width
        clearance = gap
        nearby = [ob for ob in obstacles
                  if ob[4] - clearance < left + width
                  and ob[4] + ob[2] + clearance > left]

        # A genuine jump in word origin represents artwork-separated sectors.
        # Tiny (five-decimal) serialization differences do not create sectors.
        sectors = []
        for entry in pending:
            if (not sectors or entry[0].get('heading') != sectors[-1][-1][0].get('heading')
                    or entry[2] > sectors[-1][-1][2] + sectors[-1][-1][1].height + .001):
                sectors.append([entry])
            else:
                sectors[-1].append(entry)

        def project_sector(entries, share):
            positioned = []
            cursor = entries[0][2]
            final_gap = entries[-1][1].flexible_gaps[-1]
            for index, (item, quadrat, original_y) in enumerate(entries):
                terminal = index == len(entries) - 1
                eligible = len(quadrat.signs) - (
                    len(quadrat.rows[-1]) if terminal else 0)
                correction = round(share * eligible -
                                   (final_gap if terminal else 0.0), 10)
                shape = (expand_to_ink_bottom(quadrat, correction)
                         if terminal else expand_internal(quadrat, correction))
                origin = max(original_y, cursor) if nearby else cursor
                positioned.append((item, shape, origin, correction))
                cursor = origin + shape.height
            return positioned

        def sector_safe(positioned, upper_bound):
            for item, shape, origin, _ in positioned:
                ink_bottom = origin + max(g.y + g.height for g in shape.signs)
                if ink_bottom > upper_bound + 1e-5:
                    return False
                if nearby:
                    allowed = free_word_starts(shape, column_left=left,
                        top=top, bottom=bottom, clearance=clearance,
                        obstacles=nearby, ink_expansion=(
                            max(g.font_size for g in shape.signs) * .006
                            if item.get('bold', False) else 0.0))
                    if not any(a - 1e-5 <= origin <= b + 1e-5
                               for a, b in allowed):
                        return False
            return True

        projected = []
        expanded = False
        for index, entries in enumerate(sectors):
            # No glyph in one sector may consume the next sector's origin.
            bound = (sectors[index + 1][0][2] if index + 1 < len(sectors)
                     else bottom)
            final_quadrat = entries[-1][1]
            final_ink = (entries[-1][2] + final_quadrat.height -
                         final_quadrat.flexible_gaps[-1])
            eligible = (sum(len(quadrat.signs) for _, quadrat, _ in entries) -
                        len(final_quadrat.rows[-1]))
            target = (max(0.0, bound - final_ink) / eligible
                      if overflow and eligible > 0 else 0.0)
            # A completed column is justified to its legal lower boundary.
            # Preserve glyph sizes and constrain expansion by the same
            # silhouette checks; the final incomplete lane stays natural.
            share = target
            if share > 0 and not sector_safe(project_sector(entries, share), bound):
                # Artwork collision can be nonuniform by height. Find the
                # first legal limit without making the whole column rigid.
                lo, hi = 0.0, share
                for _ in range(24):
                    mid = (lo + hi) / 2
                    if sector_safe(project_sector(entries, mid), bound):
                        lo = mid
                    else:
                        hi = mid
                share = lo
            if share > 1e-7:
                expanded = True
            projected.extend(project_sector(entries, share))

        aligned = (expanded and abs(
            projected[-1][2] +
            max(g.y + g.height for g in projected[-1][1].signs) - bottom) < 1e-3)
        if aligned:
            # Source and compact views both serialize origins to five places.
            # Align the last visible ink exactly instead of leaving a 0.00005
            # millimetre round-off at the rigid paper boundary.
            item, shape, _, correction = projected[-1]
            projected[-1] = (item, shape, round(bottom - shape.height, 5),
                             correction)
        sector_terminal_ids = [entries[-1][0]['id'] for entries in sectors]
        placements = []
        runs = []
        previous_end = None
        for item, shape, origin, correction in projected:
            if compact:
                placements.append((item['id'], round(origin, 5),
                                   round(shape.height, 5), round(correction, 10)))
            else:
                placements.append({'id': item['id'], 'type': 'word',
                    'signs': item['signs'], 'color': word_ink_color(item),
                    **({'heading':item['heading']} if 'heading' in item else {}),
                    'bold': item.get('bold', False), 'y': round(origin, 5),
                    'height': round(shape.height, 5),
                    'quadrat': _quadrat_object_payload(item, shape)})
            ink_top = origin + min(g.y for g in shape.signs)
            ink_bottom = origin + max(g.y + g.height for g in shape.signs)
            if previous_end is None or ink_top > previous_end + 1e-4:
                runs.append([ink_top, ink_bottom])
            else:
                runs[-1][1] = max(runs[-1][1], ink_bottom)
            previous_end = origin + shape.height
            for glyph in shape.signs:
                word_ink_by_slot.setdefault(slot, []).append(
                    (left + glyph.x, origin + glyph.y,
                     glyph.width, glyph.height))
        columns.append({'placements': placements, 'kind': 'words', 'span': 1,
            'text_top': round(projected[0][2], 5),
            'text_bottom': round(runs[-1][1], 5),
            'text_runs': [(round(a, 5), round(b, 5)) for a, b in runs],
            'terminal_gap_removed': True,
            'sector_terminal_ids': sector_terminal_ids,
            **({'adaptive_variants':{item['id']:variants[item['id']] for item,_,_,_ in projected if item['id'] in variants}} if variants else {}),
            **({'symbol_gap_justify': True} if expanded else {}),
            **({'ink_bottom_aligned': True} if aligned else {})})
        stats['computed_columns'] += 1
        pending = []
        variants.clear()
        lane_cursor = top
        slot += 1

    def advance_lane(overflow=False):
        nonlocal lane_start,lane_cursor
        finish_lane(overflow)
        if capacity is not None and slot>=capacity:
            clear_page()
        lane_start=top
        lane_cursor=top

    def word_origins(shape,item):
        """Legal ink origins reused until the obstacle field changes."""
        bold=bool(item.get('bold',False))
        key=(slot,shape,bold)
        cached=origin_cache.get(key)
        if cached is not None:
            return cached
        lane_x=slot*width
        clearance=gap
        nearby=[ob for ob in obstacles
                if ob[4]-clearance<lane_x+width and ob[4]+ob[2]+clearance>lane_x]
        allowed=free_word_starts(shape,column_left=lane_x,
            top=top,bottom=bottom,clearance=clearance,obstacles=nearby,
            ink_expansion=max((g.font_size for g in shape.signs),default=0)*.006
                          if bold else 0)
        if len(origin_cache)>=1024:
            origin_cache.clear()
        origin_cache[key]=allowed
        return allowed

    def alternatives(item):
        signs=tuple(item['signs'])
        ratios=tuple(_shape_ratio(sign,metrics) for sign in signs)
        return _adaptive_candidates(signs,width,ratios)

    def first_origin(shape,item,start):
        return next((max(a,start) for a,b in word_origins(shape,item)
                     if max(a,start)<=b+1e-7),None)

    def legal_at(shape,item,origin):
        return any(a-1e-6<=origin<=b+1e-6 for a,b in word_origins(shape,item))

    def insert_word(item):
        nonlocal lane_cursor,slot
        shape=quadrat_for(item)
        if shape.height>usable_height+1e-8 and not adaptive:
            raise DocumentError('Quadrat exceeds writing height; reduce font size')
        if adaptive and shape.height>usable_height+1e-8 and not any(
                candidate.height<=usable_height+1e-8 for _,_,candidate in alternatives(item)):
            raise DocumentError('No legal whole-word grouping fits the writing height; reduce font size')
        while True:
            if capacity is not None and slot>=capacity:
                clear_page()
            # Natural grouping wins unless a nearby boundary would force a
            # jump. Try one changed word, not a global reshuffle of the lane.
            chosen=first_origin(shape,item,lane_cursor)
            chosen_shape=shape
            plan=None
            if adaptive and (chosen is None or chosen>lane_cursor+gap+1e-6):
                choices=[]
                for cost,code,candidate in alternatives(item):
                    if candidate.height>=shape.height-1e-8:continue
                    origin=first_origin(candidate,item,lane_cursor)
                    if origin is not None and (chosen is None or origin<chosen-gap+1e-6):
                        choices.append((cost,origin,abs(candidate.height-shape.height),0,code,candidate,None))
                if pending and pending[-1][0]['id'] not in variants:
                    previous,old,old_y=pending[-1]
                    # Only the immediately preceding word in this same lane
                    # may be regrouped; preserve its origin and all prior words.
                    for cost,code,candidate in alternatives(previous):
                        if candidate.height>=old.height-1e-8 or not legal_at(candidate,previous,old_y):continue
                        start=round(old_y+candidate.height,5)
                        origin=first_origin(shape,item,start)
                        if origin is None or origin>start+1e-5:continue
                        if chosen is None or origin<chosen-gap+1e-6:
                            choices.append((cost,origin,abs(candidate.height-old.height),1,code,shape,candidate))
                if choices:
                    _,chosen,_,kind,code,chosen_shape,previous_shape=min(choices,key=lambda v:v[:5])
                    if kind==0:plan=code
                    else:
                        previous,_,old_y=pending[-1]
                        pending[-1]=(previous,previous_shape,old_y)
                        variants[previous['id']]=list(code)
            if chosen is not None:
                if plan is not None:variants[item['id']]=list(plan)
                pending.append((item,chosen_shape,round(chosen,5)))
                lane_cursor=round(chosen+chosen_shape.height,5)
                return
            if pending:
                # If the incoming whole word cannot fit, prefer a legitimate
                # expansion of the last word over arbitrary whitespace. Keep
                # its origin and never cross the actual obstacle boundary.
                if adaptive:
                    previous,old,old_y=pending[-1]
                    if previous['id'] not in variants:
                        choices=[(cost,candidate.height-old.height,code,candidate)
                                 for cost,code,candidate in alternatives(previous)
                                 if candidate.height>old.height+gap-1e-8 and legal_at(candidate,previous,old_y)]
                        if choices:
                            _,_,code,candidate=min(choices,key=lambda v:v[:3])
                            pending[-1]=(previous,candidate,old_y)
                            variants[previous['id']]=list(code)
                advance_lane(overflow=True)
            else:
                # A genuinely unavailable complete column: scan the next one.
                columns.append({'placements':[],'kind':'words','span':1,
                                'text_top':top,'text_bottom':top})
                stats['computed_columns']+=1
                slot+=1
                if capacity is not None and slot>=capacity:
                    clear_page()

    def measure(item):
        kind = item['type']
        if kind in ('clipart','image'):
            limit=doc.get('_register_width_limit_mm') if register_projection and item.get('fixed_size') else None
            maximum=(capacity*width if capacity is not None else
                     limit-margins['left']-margins['right'] if limit is not None else float('inf'))
            iw,ih=_artwork_dimensions(item,usable_height,maximum)
            return [(iw,ih,{'mask':asset_mask(item)},None)]
        if kind=='register':
            geometry=typeset_register(item,metrics)
            iw,ih=geometry['width'],geometry['height']
            if ih>usable_height+1e-8:
                raise DocumentError('Register exceeds its parent writing height')
            return [(iw,ih,{'mask':solid_object_mask()},geometry)]
        if kind=='cartouche':
            try:
                geometry = typeset_cartouche(item,width,
                    capacity*width if capacity is not None else max(width*48,1000),
                    usable_height,metrics,doc['direction'])
            except CartoucheError as error:
                raise DocumentError(str(error)) from error
            iw,ih = geometry['width_mm'],geometry['height']
            mask = cartouche_object_mask(iw,ih,geometry['orientation'],
                                         geometry['terminal_end'],geometry['stroke_mm'])
            return [(iw,ih,{'mask':mask},geometry)]
        if kind=='table':
            ncols = len(item['rows'][0])
            # A table must occupy a usable portion of the writing frame.
            # Continuous papyrus has no fixed horizontal capacity, but its
            # default table must still provide the established ten-lane
            # readable minimum. Explicit user widths remain unchanged.
            if item.get('width_mm') is None:
                minimum = ncols * max(width*3.5, 14.0)
                target = (min(capacity*width*.40, 14*width)
                          if capacity is not None else 10*width)
                desired = max(minimum, target)
            else:
                desired = item['width_mm']
            maximum = capacity*width if capacity is not None else desired
            if ncols*6 > maximum+1e-8:
                raise TableError('Too many table columns for this writing frame')
            iw = min(max(ncols*6, min(desired, maximum)), maximum)
            iw = min(maximum, ceil((iw-1e-8)/width)*width)
            try:
                geo = typeset_table(item,width,iw,None,metrics,doc['direction'])
                fragments = paginate_table(geo,usable_height)
                if register_projection and len(fragments)>1:
                    raise TableError('Table cannot split across a local register; enlarge the register or reduce the table')
            except TableError as error:
                raise DocumentError(str(error)) from error
            return [(frag['width_mm'],frag['height'],
                     {'mask':solid_object_mask()},frag) for frag in fragments]
        raise DocumentError('Unsupported object: '+kind)

    def measure_composition(root):
        """Place a relationship tree in physical local coordinates.

        The root is the independent stream anchor. Each source's upper-left
        point is relative to its direct owner's actual measured bounds.
        All members are editable canonical objects, not a rasterized group.
        """
        members, ink = [], []
        caption_directions = {}
        pending_members = [(root,0.0,0.0,None)]
        cursor = 0
        while cursor < len(pending_members):
            item,x,y,parent = pending_members[cursor]
            cursor += 1
            kind = item['type']
            if kind == 'word':
                quad=quadrat_for(item)
                iw,ih=quad.width,quad.height
                # A caption follows the local writing direction; individual
                # glyphs are reserved rather than the full caption rectangle.
                direction=caption_directions.get(parent,doc['direction'])
                placement={'type':'word','id':item['id'],'signs':item['signs'],
                    'color':word_ink_color(item),'bold':item.get('bold',False),
                    **({'heading':item['heading']} if 'heading' in item else {}),
                    'direction':direction,'quadrat':_quadrat_object_payload(item,quad)}
                for glyph in quad.signs:
                    gx=iw-glyph.x-glyph.width if direction=='rtl' else glyph.x
                    ink.append({'x':x+gx,'y':y+glyph.y,'width':glyph.width,'height':glyph.height,
                                'word_id':item['id']})
            else:
                fragments=measure(item)
                if len(fragments)!=1:
                    raise DocumentError('A composition member cannot be fragmented')
                iw,ih,profile,geometry=fragments[0]
                placement={'id':item['id'],'type':kind}
                part={'x':x,'y':y,'width':iw,'height':ih,'mask':profile.get('mask')}
                if kind in ('clipart','image'):
                    # Resolve relative facing once, using the scope's direction.
                    # Never reflect the anchor positions along with image pixels.
                    face=_physical_auto_flip(item,0,0,doc['direction'],True)
                    placement.update(artwork_id=item.get('artwork_id'),flip=item['flip'],resolved_flip=face)
                    caption_directions[item['id']]=_linked_word_direction(item,face,doc['direction'])
                    part.update(artwork_id=item.get('artwork_id'),flip=face,artwork_body=True)
                else:
                    placement[kind]=geometry
                ink.append(part)
            placement.update(x=x,y=y,width_mm=iw,height=ih,composition_root_id=root['id'])
            if parent is not None:
                placement['linked_to']=parent
            members.append(placement)
            for relation in children.get(item['id'],()):
                anchor=relation['anchor']
                pending_members.append((objects[relation['source_id']],x+anchor['x']*iw,
                                        y+anchor['y']*ih,item['id']))
        conflict=linked_text_conflict(ink,width)
        if conflict:
            for placement in members:
                if placement['id'] in (*conflict,root['id']):
                    placement['linked_text_conflict']=True
        left=min(p['x'] for p in members)
        upper=min(p['y'] for p in members)
        iw=max(p['x']+p['width_mm'] for p in members)-left
        ih=max(p['y']+p['height'] for p in members)-upper
        if ih>usable_height+1e-8:
            raise DocumentError('Linked composition exceeds its local writing height; adjust member dimensions or anchors')
        for part in ink:
            part['x']-=left
            part['y']-=upper
        for placement in members:
            placement['x']-=left
            placement['y']-=upper
        return [(iw,ih,{'mask':union_object_mask(iw,ih,ink)},members)]

    def place_object(item):
        """Place one obstacle without consuming a single reading column.

        The object is anchored at/after the current reading slot. Its visible
        silhouette, never an enclosing group of reserved columns, restricts
        subsequent quadrat origins. Already placed glyphs constrain the anchor.
        """
        nonlocal slot,lane_cursor,lane_start,needs_protected_reflow
        if reserved_objects is not None:
            # Reinsert the exact zero-span object seed at its logical stream
            # event. Offset is relative to the *new* text cursor; its absolute
            # reading-axis anchor remains the one chosen in the first pass.
            for absolute,seed in reserved_objects['seeds'][item['id']]:
                columns.append({**seed,'slot_offset':absolute-slot})
                stats['computed_columns']+=1
            return
        composite=item['id'] in children
        fragments=measure_composition(item) if composite else measure(item)
        art_id=None if composite else item.get('artwork_id')
        for fragment_index,(iw,ih,profile,geometry) in enumerate(fragments):
            page_break=bool(fragment_index)
            if fragment_index:
                # A table continuation starts on a genuinely new page.
                finish_lane()
                if capacity is not None and slot<capacity:
                    columns.append({'placements':[],'kind':'words','span':capacity-slot,
                                    'text_top':top,'text_bottom':top})
                clear_page()
                lane_start=top
                lane_cursor=top

            wanted_y=top+(usable_height-ih)*(item.get('y_align',.5)
                                               if len(fragments)==1 else 0.)
            # A fixed-size graphical owner keeps its own placement reference;
            # the envelope of newly attached captions must not recenter it.
            fixed_owner=composite and item.get('fixed_size') and item['type'] in ('clipart','image')
            owner_geometry=geometry[0] if fixed_owner else None
            if fixed_owner:
                owner_y=top+(usable_height-owner_geometry['height'])*item.get('y_align',.5)
                wanted_y=max(top,min(bottom-ih,owner_y-owner_geometry['y']))
            stage=item.get('stage')
            if stage and stage['alignment']!='free':
                if not papyrus:
                    raise DocumentError('Stage alignment requires a papyrus scope')
                root_geometry=geometry[0] if composite else {'y':0.0,'height':ih}
                wanted_y=aligned_top(stage,anchor_offset=root_geometry['y'],
                    anchor_height=root_geometry['height'],group_height=ih,top=top,bottom=bottom,
                    unit=document_grid(doc).unit_mm)
            requested=float(item.get('x_offset_mm',0.)) if len(fragments)==1 else 0.
            if requested>0 and capacity is not None:
                requested=min(requested,max(0.,capacity*width-iw))
            span=max(1,ceil((iw+max(0.,requested)-1e-8)/width))
            owner_delta=None
            if fixed_owner:
                root_width=owner_geometry['width_mm']
                owner_span=max(1,ceil((root_width+max(0.,requested)-1e-8)/width))
                band=owner_span*width-root_width
                align=item.get('x_align',.5)
                lead=(-abs(requested) if requested<0 else
                      min(requested,max(0.,band)) if requested>0 else
                      band*((1-align) if doc['direction']=='rtl' else align))
                offset=(owner_geometry['x'] if doc['direction']=='ltr'
                        else iw-owner_geometry['x']-root_width)
                owner_delta=lead-offset
                span=max(1,ceil((iw+max(0.,owner_delta)-1e-8)/width))
            if capacity is not None and span>capacity:
                raise DocumentError('Object exceeds the selected writing width')

            def choose_anchor():
                # Skip only ANCHOR CANDIDATES, not readable text columns.
                # Moving an object in x does not force word flow to skip x.
                clearance=gap
                if capacity is not None:
                    stop=capacity-span+1
                else:
                    # A continuous papyrus cannot run out of horizontal
                    # space merely because an earlier obstacle is wider
                    # than a fixed number of slots. Include the full actual
                    # occupied extent plus the incoming anchor displacement.
                    # Completed and pending glyphs cannot extend beyond the
                    # current reading slot; obstacle extents can.
                    occupied_end=max((px+pw for _,_,pw,_,px,_,_ in obstacles),
                                     default=0.)
                    occupied_end=max(occupied_end,(slot+1)*width)
                    negative_shift=max(0.,-requested,
                                       -owner_delta if owner_delta is not None else 0.)
                    safe_slot=ceil((occupied_end+clearance+negative_shift)/width)+1
                    stop=max(slot+max(span,32)+ceil(abs(requested)/width)+2,
                             safe_slot+1)
                scan=range(slot,stop)
                pending_ink=[(slot*width+glyph.x, _y+glyph.y,
                              glyph.width,glyph.height)
                             for _,quadr,_y in pending for glyph in quadr.signs]
                for candidate in scan:
                    free_band=span*width-iw
                    align=item.get('x_align',0. if item['type'] in ('table','cartouche','register') else .5)
                    delta=(-abs(requested) if requested<0
                           else min(requested,max(0.,free_band)) if requested>0
                           else free_band*((1-align) if doc['direction']=='rtl' else align))
                    if owner_delta is not None:
                        delta=owner_delta
                    x=candidate*width+delta
                    if x < -1e-7 or (capacity is not None and x+iw>capacity*width+1e-7):
                        continue
                    # The helper selects candidate slots only. The following
                    # free_sectors call still checks every actual ink rectangle.
                    preceding=_anchor_word_ink(word_ink_by_slot,x,iw,clearance,width)
                    preceding.extend(pending_ink)
                    facing=(_logical_auto_flip(item,x,iw,page_width,margins,
                                               doc['direction'],papyrus)
                            if not composite and item['type'] in ('clipart','image') else
                            ('mirror' if doc['direction']=='rtl' else 'normal'))
                    if not composite and doc['direction']=='rtl' and item['type'] in ('clipart','image'):
                        facing='normal' if facing=='mirror' else 'mirror'
                    new=(art_id,profile.get('mask'),
                         iw,ih,x,facing,wanted_y)
                    clashes_word=any(not any(a<=y+1e-6 and b>=y+h-1e-6
                        for a,b in free_sectors(art_id,
                            mask=profile.get('mask'),
                            image_width=iw,image_height=ih,x_offset=x,
                            slot_left=px,slot_right=px+pw,top=y,bottom=y+h,
                            clearance=clearance,flip=facing,image_top=wanted_y))
                        for px,y,pw,h in preceding if px<x+iw+clearance and px+pw>x-clearance)
                    if clashes_word and not priority:continue
                    if any(silhouettes_collide(
                            {'x':px,'y':py,'width':pw,'height':ph,'mask':mask,
                             'flip':flip,'artwork_id':aid},
                            {'x':x,'y':wanted_y,'width':iw,'height':ih,
                             'mask':profile.get('mask'),'flip':facing,
                             'artwork_id':art_id},
                            clearance)
                            for aid,mask,pw,ph,px,flip,py in obstacles):
                        continue
                    return candidate,x,new,clashes_word
                return None

            placement_plan=choose_anchor()
            if placement_plan is None and capacity is not None:
                page_break=True
                # The image cannot legally fit on this page. Only in this
                # genuine overflow case is the remaining page terminated.
                finish_lane()
                if slot<capacity:
                    columns.append({'placements':[],'kind':'words','span':capacity-slot,
                                    'text_top':top,'text_bottom':top})
                clear_page()
                lane_start=top
                lane_cursor=top
                placement_plan=choose_anchor()
            if placement_plan is None:
                raise DocumentError('Object has no collision-free anchor')
            anchor,x,new_obstacle,clashes_word=placement_plan
            if priority and clashes_word:
                needs_protected_reflow=True
            if composite:
                placement=None  # full member geometry is retained in this small linked column
            elif compact:
                placement=(item['id'],round(wanted_y,5),round(ih,5),round(iw,5))
            else:
                placement={'id':item['id'],'type':item['type'],
                           'y':round(wanted_y,5),'height':round(ih,5),
                           'width_mm':round(iw,5)}
                if item['type'] in ('clipart','image'):
                    px=(margins['left']+x if doc['direction']=='ltr'
                        else page_width-margins['right']-x-iw if not papyrus else x)
                    placement.update(artwork_id=item.get('artwork_id'),flip=item['flip'],
                        resolved_flip=_physical_auto_flip(item,px,page_width,
                                                           doc['direction'],papyrus))
                else:placement[item['type']]=geometry
            if composite or item['type'] in ('table','cartouche','register'):
                nested_masks[item['id']]=profile['mask']
            # span=0 is intentional: an obstacle is painted on top of the
            # available-space map, never inserted as N empty text columns.
            seed={'placements':[placement],'text_top':round(wanted_y,5),
                  'text_bottom':round(wanted_y+ih,5),'span':0,
                  'slot_offset':anchor-slot,'slot_width':span,
                  'kind':'clipart' if item['type'] in ('clipart','image') else item['type'],
                  'float_offset':requested}
            if composite:
                seed.update(kind='composition',placements=geometry,
                            composition_root_id=item['id'],composition_width=iw)
                if owner_delta is not None:
                    seed['composition_logical_delta']=owner_delta
            if page_break:seed['break_before']=True
            if fragment_index:
                seed['table_fragment_index']=fragment_index
            elif item['type']=='table':seed['table_fragment_index']=0
            columns.append(seed)
            if priority:
                reserved.setdefault(item['id'],[]).append((anchor,seed))
            stats['computed_columns']+=1
            obstacles.append(new_obstacle)
            origin_cache.clear()
            # Keep pending quadrats, current slot and their natural y cursor.
            # Their column can continue once the object occupies its contour.

    for item in stream[start_index:]:
        if item['id'] in linked_sources:
            continue
        if item['type']=='word':
            insert_word(item)
        else:
            place_object(item)
    finish_lane()
    if priority and needs_protected_reflow:
        # Multi-fragment tables currently use page-continuation mechanics;
        # do not freeze their overlapping local slot counters. Keep their
        # established layout until continuation anchors are unified.
        if any(len(seeds)>1 for seeds in reserved.values()):
            return _layout(doc,metrics,None,compact,register_projection=register_projection,
                           protect_objects=False)
        result, final_stats = _layout(doc,metrics,None,compact,
            register_projection=register_projection,protect_objects=False,
            reserved_objects={'seeds':reserved,'masks':nested_masks,'obstacles':obstacles})
        final_stats['mode']='protected_object_reflow'
        return result, final_stats
    pages = _pack_pages(doc,columns,width,page_width,page_height,capacity,compact,nested_masks)
    # The same column records are used by editing, compact rendering and print.
    for page in pages:
        for column in page['columns']:
            if column['kind']!='words' or not flow_links:
                continue
            links = {}
            for p in column['placements']:
                ident = p[0] if compact else p['id']
                if ident in flow_links:
                    links[ident] = flow_links[ident]
                    if not compact:
                        p['linked_to'] = flow_links[ident]
            if links:
                column['flow_links'] = links
    result = {'document_id':doc['id'],'revision':doc['revision'],
              'font_size_pt':doc['font_size_pt'],'direction':doc['direction'],
              'column_width_mm':width,'surface':surface,
              'margins_mm':margins,'pages':pages,'warnings':warnings,
              'relations':deepcopy(relations)}
    return result,stats


def typeset_register(item: dict, glyph_metrics: dict | None = None) -> dict:
    """Cache independent local geometry, never a parent's physical position.

    Small immutable content keys prevent an unchanged register from being
    typeset again when surrounding text grows. Large fields bypass the cache
    rather than retaining unbounded copies of their source and projection.
    """
    if len(item['items'])>512:
        return _typeset_register(item,glyph_metrics)
    # The parent placement fields have no effect on the local document.
    local={k:v for k,v in item.items() if k not in ('x_align','y_align','x_offset_mm')}
    key=json.dumps(local,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    if len(key)>65536:
        return _typeset_register(item,glyph_metrics)
    metrics_key=json.dumps(glyph_metrics or {},sort_keys=True,separators=(',',':'))
    if len(metrics_key)>262144:
        return _typeset_register(item,glyph_metrics)
    return deepcopy(_register_geometry_cached(key,metrics_key))


@lru_cache(maxsize=16)
def _register_geometry_cached(content,metrics):
    return _typeset_register(json.loads(content),json.loads(metrics))


def _typeset_register(item: dict, glyph_metrics: dict | None = None) -> dict:
    """Reuse the sole compositor inside a local grid, not a second text engine.

    A fixed-width register rejects a composition that exceeds its rectangle.
    Older expandable fields retain their minimum-width semantics. Children
    use local coordinates; root text treats the field as a protected rectangle.
    """
    child=register_document(item)
    layout,_=_layout(child,glyph_metrics,None,register_projection=True)
    page=layout['pages'][0]
    if item.get('fixed_width') and page['width'] > item['width_mm']+1e-7:
        raise DocumentError('Register content exceeds its fixed width; resize the register or reduce its contents')
    requested=item['width_mm'] if item.get('fixed_width') else max(page['width'],item['width_mm'])
    delta=requested-page['width'] if item['direction']=='rtl' else 0
    if delta:
        for column in page['columns']:
            column['x']+=delta
            if 'composition_x' in column: column['composition_x']+=delta
            for placement in column['placements']:
                placement['x']+=delta
        for line in page['dividers']:
            line['x']+=delta
    page['width']=requested
    page['direction']=item['direction']
    page['border']=item['border']
    page['relations']=layout['relations']
    return page


def validate_linked_geometry(before: dict | None, after: dict, *,
                             register_projection: bool = False) -> None:
    """Reject an unplaceable changed relationship scope before committing it.

    Reuse the authoritative compositor on the affected linked members only.
    An ordinary text edit outside the relationship graph does not recompose
    the linked groups here; unrelated text remains the layout worker's job.
    """
    relations=[r for r in after.get('relations') or [] if not r.get('pending')]
    prior=before or {}
    fixed_art=[obj for obj in after['items'] if obj['type'] in ('clipart','image') and obj.get('fixed_size')]
    if fixed_art:
        height,width=_artwork_frame(after,register_projection)
        for obj in fixed_art:
            _artwork_dimensions(obj,height,width)
    endpoints={r[k] for r in relations for k in ('source_id','target_id')}
    endpoints.update(obj['id'] for obj in after['items'] if stage_active(obj))
    if endpoints:
        relevant=[obj for obj in after['items'] if obj['id'] in endpoints]
        previous=[obj for obj in prior.get('items',[]) if obj['id'] in endpoints]
        if (relations != prior.get('relations') or relevant != previous
                or any(after.get(k)!=prior.get(k) for k in LAYOUT_PARAMETERS)):
            # Pending links are deliberately outside this reduced geometry
            # scope. The complete document was structurally validated before
            # preflight; retaining deferred edges here creates dangling IDs.
            candidate={**after,'items':relevant,'relations':relations}
            _layout(candidate,None,None,register_projection=register_projection)
    # Changed register streams own separate geometry; inspect only altered
    # branches. A relationship nested two or more levels is equally protected.
    previous_registers={obj['id']:obj for obj in prior.get('items',[])
                        if obj['type']=='register'}
    for obj in after['items']:
        if obj['type']!='register':
            continue
        old=previous_registers.get(obj['id'])
        if obj!=old:
            # A bounded field must fit before the edit/history/import commits,
            # including when a nested edit changes the extent of its parent.
            if obj.get('fixed_width') or any(child['type'] in ('table','cartouche') for child in obj['items']):
                typeset_register(obj)
            validate_linked_geometry(register_document(old) if old is not None else None,
                                     register_document(obj),register_projection=True)


def _register_width_limit(doc: dict, register_projection: bool) -> float | None:
    """Only a derived local register projection carries this author constraint."""
    return doc.get('_register_width_limit_mm') if register_projection else None


def _fits_register_width(layout: dict, limit: float | None) -> bool:
    return limit is None or all(p['width'] <= limit+1e-7 for p in layout['pages'])


def resolve_linked_text(doc: dict, selected_id: str, *, register_projection: bool = False,
                        preserve_ids: frozenset[str] | None = None) -> list:
    """Repair one selected relationship tree; return only revised relations.

    The same compositor measures every word and graphical owner. During
    activation, already active captions are immutable and are accepted first.
    Remaining words use stream order, preferring a downward exit from another
    word of the same caption when activating new links. Existing conflict
    repair otherwise keeps the earlier-word priority and nearest-axis search.
    The bounded search backtracks within a tree, preserving shared-anchor
    caption order. It is not a global optimizer.
    Failure is atomic; the caller commits only after canonical validation.
    """
    activation=preserve_ids is not None
    preserve_ids=preserve_ids or frozenset()
    all_relations=doc.get('relations') or []
    relations=[r for r in all_relations if not r.get('pending') and not r.get('flow')]
    parents={r['source_id']:r for r in relations}
    children={}
    for relation in relations:
        children.setdefault(relation['target_id'],[]).append(relation['source_id'])
    root=selected_id
    while root in parents:
        root=parents[root]['target_id']
    if root not in children:
        raise DocumentError('Select a linked composition first')
    ids={root}
    pending=[root]
    while pending:
        for child in children.get(pending.pop(),()):
            ids.add(child)
            pending.append(child)
    scoped={**doc,'items':[i for i in doc['items'] if i['id'] in ids],
            'relations':[r for r in relations if r['source_id'] in ids]}
    initial=_layout(scoped,None,None,register_projection=register_projection)[0]
    pos={p['id']:p for page in initial['pages'] for col in page['columns'] for p in col['placements']}
    width=initial['column_width_mm']
    gap=gap_for_column(width)
    labels=[i for i in scoped['items'] if i['type']=='word']
    def rects(ident):
        p=pos[ident]
        rtl=p.get('direction',doc['direction'])=='rtl'
        return [(p['x']+(p['width_mm']-g['x']-g['width'] if rtl else g['x']),
                 p['y']+g['y'],g['width'],g['height']) for g in p['quadrat']['signs']]
    source_by_id={item['id']:item for item in scoped['items']}
    artworks=[{'x':p['x'],'y':p['y'],'width':p['width_mm'],'height':p['height'],
              'mask':asset_mask(source_by_id[p['id']]),'artwork_id':p.get('artwork_id'),
              'flip':p['resolved_flip']} for p in pos.values() if p['type'] in ('clipart','image')]
    # Valid authored captions stay fixed. A legacy caption violating the new
    # body protection must be repairable, not permanently frozen.
    preserve_ids=frozenset(i for i in preserve_ids if i in pos and
        not artwork_ink_conflict(rects(i),artworks,gap))
    labels.sort(key=lambda item:item['id'] not in preserve_ids)
    def bounds(rectangles):
        return (min(x for x,y,w,h in rectangles),min(y for x,y,w,h in rectangles),
                max(x+w for x,y,w,h in rectangles),max(y+h for x,y,w,h in rectangles))
    def collides(a,b):
        return any(min(x+w,X+W)-max(x,X)>1e-8 and min(y+h,Y+H)-max(y,Y)>1e-8
                   for x,y,w,h in a for X,Y,W,H in b)
    def intersects(a,b):
        return min(a[2],b[2])-max(a[0],b[0])>1e-8 and min(a[3],b[3])-max(a[1],b[1])>1e-8
    accepted=[]
    accepted_ids=[]
    changed={}
    limit=_register_width_limit(doc,register_projection)
    trials=0
    attempts=0
    graph_bounds=[(p['x'],p['y'],p['x']+p['width_mm'],p['y']+p['height'])
                  for p in pos.values() if p['type']!='word']
    label_ids={label['id'] for label in labels}
    margins=validated_margins(doc)
    height=doc['papyrus_height_mm'] if doc['surface']=='papyrus' else SURFACES[doc['surface']][1]
    usable_height=height-margins['top']-margins['bottom']
    usable_width=None if limit is None else limit-margins['left']-margins['right']

    def fits_trial(ident=None, anchor=None):
        """Validate a partial or complete solution using the canonical compositor."""
        nonlocal trials
        if limit is None and ident is not None:
            return True
        if trials>=max(256,len(labels)*16+1):
            raise DocumentError('Register adjustment reached its bounded search limit')
        trials+=1
        omit=label_ids-set(accepted_ids)-({ident} if ident else set())
        anchors={**changed,**({ident:anchor} if ident else {})}
        trial={**doc,'items':[i for i in doc['items'] if i['id'] not in omit],
               'relations':[{**r,'anchor':anchors[r['source_id']]} if r['source_id'] in anchors else r
                            for r in all_relations if r['source_id'] not in omit and r['target_id'] not in omit]}
        try:
            projection=_layout(trial,None,None,register_projection=register_projection)[0]
        except DocumentError:
            return False
        if not _fits_register_width(projection,limit):
            return False
        return ident is not None or not any(
            p['id']==root and p.get('linked_text_conflict')
            for page in projection['pages'] for col in page['columns'] for p in col['placements'])

    def full_rect(ident,dx=0.,dy=0.):
        p=pos[ident]
        return (p['x']+dx,p['y']+dy,p['x']+dx+p['width_mm'],p['y']+dy+p['height'])

    def range_key(ident):
        r=parents[ident]
        return (r['target_id'],r['anchor']['x'],r['anchor']['y'])

    def previous_in_range(ident):
        if not activation or ident in preserve_ids:
            return None
        return next((entry[2] for other,entry in reversed(list(zip(accepted_ids,accepted)))
                     if other not in preserve_ids and range_key(other)==range_key(ident)),None)

    def ordered(box,previous,rtl):
        if previous is None:
            return True
        left,top,right,bottom=box
        pl,pt,pr,pb=previous
        # Right-aligned RTL columns and left-aligned LTR columns. The next
        # column may start at the top, but cannot move against reading order.
        same=abs((right-pr) if rtl else (left-pl))<=1e-4
        forward=right<=pl+1e-4 if rtl else left>=pr-1e-4
        return (same and top>=pb-1e-4) or forward

    def options(index):
        nonlocal attempts
        ident=labels[index]['id']
        ink=rects(ident)
        envelope=bounds(ink)
        relation=parents[ident]
        owner=pos[relation['target_id']]
        anchor=relation['anchor']
        p=pos[ident]
        rtl=p.get('direction',doc['direction'])=='rtl'
        previous=previous_in_range(ident)
        overlap=any(intersects(envelope,b) and collides(ink,other) for other,b,_ in accepted)
        if ident in preserve_ids and overlap:
            raise DocumentError('Existing linked captions conflict; resolve their overlap before activating new links')

        candidates={(0.,0.)}
        if ident not in preserve_ids:
            for _,b,_ in accepted:
                candidates.update(((b[0]-envelope[2]-gap,0.),
                                   (b[2]-envelope[0]+gap,0.),
                                   (0.,b[1]-envelope[3]-gap),
                                   (0.,b[3]-envelope[1]+gap)))
            # Candidate exits around each actual body, not just other words.
            for art in artworks:
                ax,ay,aw,ah=(art[k] for k in ('x','y','width','height'))
                candidates.update(((ax-envelope[2]-gap,0.),(ax+aw-envelope[0]+gap,0.),
                                   (0.,ay-envelope[3]-gap),(0.,ay+ah-envelope[1]+gap)))
                candidates.update(((ax-p['width_mm']-gap-p['x'],0.),
                                   (ax+aw+gap-p['x'],0.),
                                   (0.,ay-p['height']-gap-p['y']),
                                   (0.,ay+ah+gap-p['y'])))
            placed=graph_bounds+[r for _,_,r in accepted]
            left=min(b[0] for b in placed)
            right=max(b[2] for b in placed)
            upper=min(b[1] for b in placed)
            lower=max(b[3] for b in placed)
            if usable_width is not None:
                xs={left-p['x'],right-p['width_mm']-p['x'],
                    right-usable_width-p['x'],left+usable_width-p['width_mm']-p['x']}
                ys={0.,*(dy for dx,dy in candidates if dx==0.)}
                candidates.update((dx,dy) for dx in xs for dy in ys)
            # Height exits also work when the initial position has no ink
            # collision; consider the full word rectangle, not just its ink.
            candidates.update(((0.,upper-p['y']),
                               (0.,lower-p['height']-p['y']),
                               (0.,upper+usable_height-p['height']-p['y']),
                               (0.,lower-usable_height-p['y'])))
            if previous is not None:
                pl,pt,pr,pb=previous
                align=(pr-p['width_mm'] if rtl else pl)-p['x']
                advance=(pl-p['width_mm']-gap if rtl else pr+gap)-p['x']
                start=min(p['y'],pt,*(r[1] for other,(_,_,r) in zip(accepted_ids,accepted)
                                        if range_key(other)==range_key(ident) and other not in preserve_ids))
                candidates.update(((align,pb+gap-p['y']),
                                   (advance,start-p['y']),(advance,0.)))
        same_owner=any(parents[other]['target_id']==relation['target_id'] for other in accepted_ids)

        def priority(d):
            dx,dy=d
            if abs(dx)+abs(dy)<1e-10:
                return (0,0.,False,0.,0.)
            rect=full_rect(ident,dx,dy)
            aligned=previous is not None and abs(
                (rect[2]-previous[2]) if rtl else (rect[0]-previous[0]))<=1e-4
            downward=activation and (aligned or (same_owner and dx==0 and dy>0))
            return (1 if downward else 2,abs(dx)+abs(dy),bool(dx),dx,dy)

        seen=set()
        for dx,dy in sorted(candidates,key=priority):
            attempts+=1
            if attempts>max(4096,len(labels)*512):
                raise DocumentError('Linked-text adjustment reached its bounded search limit')
            ax=round(anchor['x']+dx/owner['width_mm'],8)
            ay=round(anchor['y']+dy/owner['height'],8)
            if (ax,ay) in seen:
                continue
            seen.add((ax,ay))
            # Do not round a previously authored anchor when leaving it alone.
            proposed=anchor if dx==0. and dy==0. else {'x':ax,'y':ay}
            dx=(proposed['x']-anchor['x'])*owner['width_mm']
            dy=(proposed['y']-anchor['y'])*owner['height']
            shifted=[(x+dx,y+dy,w,h) for x,y,w,h in ink]
            box=bounds(shifted)
            rect=full_rect(ident,dx,dy)
            if not ordered(rect,previous,rtl):
                continue
            if any(intersects(box,b) and collides(shifted,other) for other,b,_ in accepted):
                continue
            if artwork_ink_conflict(shifted,artworks,gap):
                continue
            combined=graph_bounds+[r for _,_,r in accepted]+[rect]
            if max(b[3] for b in combined)-min(b[1] for b in combined)>usable_height+1e-7:
                continue
            if usable_width is not None and max(b[2] for b in combined)-min(b[0] for b in combined)>usable_width+1e-7:
                continue
            if not fits_trial(ident,proposed):
                continue
            yield ident, proposed, anchor, (shifted,box,rect)

    # Iterative search: no implicit Python recursion/word-count limit.
    # Search effort scales with input size, not a fixed caption size.
    stack=[]
    solved=False
    while True:
        depth=len(accepted_ids)
        if depth==len(labels):
            if fits_trial():
                solved=True
                break
            if not accepted_ids:
                break
            ident=accepted_ids.pop();accepted.pop();changed.pop(ident,None)
            continue
        if len(stack)==depth:
            stack.append(iter(options(depth)))
        try:
            ident,proposed,original,entry=next(stack[depth])
        except StopIteration:
            stack.pop()
            if not accepted_ids:
                break
            ident=accepted_ids.pop();accepted.pop();changed.pop(ident,None)
            continue
        if proposed!=original:
            changed[ident]=proposed
        accepted.append(entry)
        accepted_ids.append(ident)
    if not solved:
        raise DocumentError('No legal automatic linked-text adjustment; move or resize the composition manually')
    if not changed:
        if limit is not None and activation:
            return all_relations
        raise DocumentError('No linked text overlaps in the selected composition')
    revised=[{**r,'anchor':changed[r['source_id']]} if r['source_id'] in changed else r for r in all_relations]
    repaired={**scoped,'relations':[r for r in revised if r['source_id'] in ids and not r.get('pending')]}
    verified=_layout(repaired,None,None,register_projection=register_projection)[0]
    if any(p.get('linked_text_conflict') for page in verified['pages'] for c in page['columns'] for p in c['placements']):
        raise DocumentError('Automatic adjustment did not resolve every linked-text overlap')
    return revised


def adjust_pending_links(doc: dict, *, register_projection: bool = False) -> list:
    """Activate deferred text links atomically, then resolve word overlaps.

    This is the first constraint-solving step, not the final historical
    composition solver. A neutral anchor is an initial placement candidate;
    the existing bounded resolver handles overlaps. Never change object sizes.
    """
    relations=doc.get('relations') or []
    pending=[r for r in relations if r.get('pending')]
    if not pending:
        raise DocumentError('No text links awaiting adjustment')
    # Previously active caption anchors are constraints, not new suggestions.
    preserve_ids=frozenset(r['source_id'] for r in relations if not r.get('pending') and not r.get('flow'))
    revised=[{k:v for k,v in r.items() if k!='pending'} if r.get('pending') else deepcopy(r) for r in relations]
    parents={r['source_id']:r['target_id'] for r in revised if not r.get('flow')}
    pending_by_root={}
    for r in pending:
        if r.get('flow'):
            continue
        root=r['target_id']
        while root in parents:
            root=parents[root]
        pending_by_root.setdefault(root,set()).add(r['source_id'])
    # Process independent composition trees in document order, not random
    # UUID order. Unsolved pending words in later trees cannot veto a trial
    # for the current tree: their provisional anchors are not constraints.
    # They remain in the original document until the atomic final commit.
    roots=[item['id'] for item in doc['items'] if item['id'] in pending_by_root]
    remaining={r['source_id'] for r in pending if not r.get('flow')}
    by_source={r['source_id']:r for r in revised}
    for root in roots:
        remaining.difference_update(pending_by_root[root])
        candidate={**doc,
                   'items':[i for i in doc['items'] if i['id'] not in remaining],
                   'relations':[by_source[r['source_id']] for r in revised
                                if r['source_id'] not in remaining]}
        snapshot=_layout(candidate,None,None,register_projection=register_projection)[0]
        if (not _fits_register_width(snapshot,_register_width_limit(candidate,register_projection))
                or any(p['id']==root and p.get('linked_text_conflict')
                       for page in snapshot['pages'] for col in page['columns'] for p in col['placements'])):
            resolved=resolve_linked_text(candidate,root,register_projection=register_projection,
                                         preserve_ids=preserve_ids)
            by_source.update((r['source_id'],r) for r in resolved)
    # Restore the exact original item and relation order and validate the
    # complete scope. No partial solution can escape this transaction.
    candidate={**doc,'relations':[by_source[r['source_id']] for r in revised]}
    verified=_layout(candidate,None,None,register_projection=register_projection)[0]
    if not _fits_register_width(verified,_register_width_limit(candidate,register_projection)):
        raise DocumentError('Linked text cannot fit within the fixed register width')
    if any(p['id'] in roots and p.get('linked_text_conflict')
           for page in verified['pages'] for col in page['columns'] for p in col['placements']):
        raise DocumentError('Linked text cannot be adjusted within the current constraints')
    return candidate['relations']


def adjust_document(doc: dict, *, register_projection: bool = False,
                    flow_ranges: bool = False) -> dict:
    """One bottom-up constraint pass; no mutation of the input document.

    Each register owns its geometry and relation graph. Activate deferred
    links, repair active text conflicts and validate each affected scope
    using the same compositor. Unchanged objects retain their identity.
    This does not perform stage calibration or alter author-defined sizes.
    """
    items=[]
    for obj in doc['items']:
        if obj['type']=='register':
            child=adjust_document(register_document(obj),register_projection=True,
                                  flow_ranges=flow_ranges)
            if child['items']!=obj['items'] or child['relations']!=obj['relations']:
                obj={**obj,'items':child['items'],'relations':child['relations']}
        items.append(obj)
    candidate={**doc,'items':items}
    relations=doc.get('relations') or []
    if flow_ranges:
        # Adjust converts contiguous legacy multiword ranges, not isolated
        # captions or words explicitly positioned by the author (flow=False).
        by_source={r['source_id']:r for r in relations}
        runs=[]; run=[]; target=None
        for obj in items:
            rel=by_source.get(obj['id'])
            eligible=(obj['type']=='word' and rel is not None
                      and rel.get('flow') is not False)
            key=(rel['target_id'],rel['kind']) if eligible else None
            if key!=target or key is None:
                if len(run)>1:
                    runs.extend(run)
                run=[]
            if eligible:
                run.append(obj['id'])
            target=key
        if len(run)>1:
            runs.extend(run)
        selected=set(runs)
        if selected:
            relations=[{**r,'flow':True} if r['source_id'] in selected else r
                       for r in relations]
            candidate['relations']=relations
    if any(r.get('pending') for r in relations):
        candidate['relations']=adjust_pending_links(candidate,register_projection=register_projection)
    if candidate.get('relations'):
        snapshot=_layout(candidate,None,None,register_projection=register_projection)[0]
        roots=sorted({p['id'] for page in snapshot['pages'] for col in page['columns']
                      for p in col['placements'] if p.get('linked_text_conflict')
                      and p.get('composition_root_id')==p['id']})
        for root in roots:
            candidate['relations']=resolve_linked_text(candidate,root,register_projection=register_projection)
    # Ordinary text-only scopes already have canonical layout. Do not create
    # a revision, run aesthetic redesign or resize objects just to Adjust.
    if candidate['items']!=doc['items'] or candidate.get('relations')!=doc.get('relations'):
        verified=_layout(candidate,None,None,register_projection=register_projection)[0]
        if any(p.get('linked_text_conflict') for page in verified['pages']
               for col in page['columns'] for p in col['placements']):
            raise DocumentError('Unresolved linked text constraint')
    return candidate


def layout_document(doc: dict, glyph_metrics: dict | None = None) -> dict:
    """Full deterministic layout, also used as the parity oracle for tests."""
    return _layout(doc, glyph_metrics, None)[0]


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
        self.compact = compact
        self._document = None
        self._layout = None
        self._metrics = None

    def calculate(self, document: dict, metrics: dict | None = None) -> tuple[dict, dict]:
        metrics = metrics or {}
        prior = (self._document, self._layout, self._metrics) if self._document else (None, None, None)
        if self._document is not None and document['revision'] < self._document['revision']:
            # Old job: generate a correct result, but never poison newer state.
            return incremental_layout_document(document, *prior[:2], metrics, prior[2], compact=self.compact)
        result, stats = incremental_layout_document(document, *prior[:2], metrics, prior[2], compact=self.compact)
        self._document, self._layout, self._metrics = document, result, metrics
        return result, stats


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
                geometry=typeset_table(obj,sign_width,
                    max(1,round(extra/sign_width))*sign_width,None,glyph_metrics,direction)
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
