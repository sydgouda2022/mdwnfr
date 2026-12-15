"""Shared physical measurements, ink intervals, alignment and quadrat caches."""
from __future__ import annotations

from functools import lru_cache
from math import ceil, floor

from .document import (
    SURFACES,
    DocumentError,
    asset_for,
    symbol_ids_for_word,
    validated_margins,
)
from .geometry import writing_scale
from .quadrat import (
    compose,
    gap_for_column,
    regrouping_cost,
)
from .silhouette import (
    free_sectors,
)
from .stage import stage_active
from .tables import TableError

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


def _table_width(item: dict, width: float, capacity: int | None) -> float:
    """Resolve the same physical table width for layout and visible detail.

    Paper is bounded by whole lanes. A continuous papyrus can have a table
    that ends between lanes, including the default three-column width.
    """
    ncols = len(item["rows"][0])
    desired = item.get("width_mm")
    if desired is None:
        target = 10 * width if capacity is None else min(capacity * width * .40, 14 * width)
        desired = max(ncols * max(width * 3.5, 14.0), target)
    maximum = desired if capacity is None else capacity * width
    if ncols * 6 > maximum + 1e-8:
        raise TableError("Too many table columns for this writing frame")
    if capacity is None:
        return desired
    lanes = ceil((min(max(ncols * 6, desired), maximum) - 1e-8) / width)
    return min(maximum, lanes * width)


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

def _quadrat_object_payload(item: dict, quad) -> dict:
    """Project persistent symbol IDs into a quadrat without moving its glyphs."""
    payload=quad.payload()
    for atom, uid in zip(payload['signs'],symbol_ids_for_word(item)):
        atom['id']=uid
    return payload
