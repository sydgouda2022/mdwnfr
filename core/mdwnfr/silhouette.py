"""One authoritative 2D alpha-collision engine for artwork and imported images.

A rasterized 256x256 silhouette is evaluated against the ENTIRE column width,
with physical clearance applied to both axes. The browser never calculates text
sectors. All objects require the same exact 2D mask.
"""
from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from pathlib import Path
import json
from math import ceil, floor

SIZE=256


def validate_mask(mask: str) -> bool:
    """Validate bounded canonical 256x256 occupancy bitmap serialization."""
    if not isinstance(mask,str) or len(mask)!=10924:
        return False
    try:
        raw=base64.b64decode(mask,validate=True)
    except (binascii.Error,ValueError):
        return False
    return len(raw)==8192 and base64.b64encode(raw).decode('ascii')==mask and any(raw)


@lru_cache(maxsize=1)
def _profiles():
    from .document_media import artwork_catalog
    from .document_types import DocumentError
    data=json.loads((Path(__file__).parent/'data/artwork_silhouettes.json').read_text('utf-8'))
    if data.get('format')!='mdwnfr-silhouette-v2' or data.get('rows')!=SIZE or data.get('columns')!=SIZE:
        raise DocumentError('Invalid two-dimensional silhouette library')
    catalog=artwork_catalog()
    if set(data['entries'])!=set(catalog):
        raise DocumentError('Silhouette library does not match clip-art catalog')
    for k,v in data['entries'].items():
        if v['sha256']!=catalog[k]['sha256'] or not validate_mask(v.get('mask')):
            raise DocumentError('Outdated or corrupt 2D artwork silhouette: '+k)
    return data['entries']


@lru_cache(maxsize=512)
def _mask_rows(encoded:str) -> tuple[int,...]:
    if not validate_mask(encoded):
        raise ValueError('Invalid image silhouette bitmap')
    raw=base64.b64decode(encoded)
    return tuple(int.from_bytes(raw[row*32:(row+1)*32],'big') for row in range(SIZE))


@lru_cache(maxsize=512)
def occupied_body_mask(encoded: str) -> str:
    """Protect the occupied body, including every enclosed transparent hole.

    Flood only transparent cells connected to the frame, with four-connected
    exterior topology. A closed (including diagonally joined) contour is
    solid; bays and open spaces between legs remain free. This is applied to
    each source image before building a composition, not to the union of
    separate objects. The original portable alpha mask remains unchanged.
    """
    rows = _mask_rows(encoded)
    full = (1 << SIZE) - 1
    empty = [full ^ bits for bits in rows]
    exterior = [0] * SIZE
    from collections import deque
    queue = deque()
    queued = set()

    def seed(y, bits):
        new = bits & empty[y] & ~exterior[y]
        if new:
            exterior[y] |= new
            if y not in queued:
                queued.add(y)
                queue.append(y)

    for y in range(SIZE):
        seed(y, full if y in (0, SIZE-1) else ((1 << (SIZE-1)) | 1))
    while queue:
        y = queue.popleft()
        queued.remove(y)
        # Expand along the entire contiguous transparent row, then visit its
        # vertical neighbors. Monotonic propagation terminates on the fixed grid.
        reached = exterior[y]
        while True:
            expanded = reached | (((reached << 1) | (reached >> 1)) & empty[y])
            if expanded == reached:
                break
            reached = expanded
        exterior[y] = reached
        if y:
            seed(y-1, reached)
        if y+1 < SIZE:
            seed(y+1, reached)
    filled = tuple(full ^ bits for bits in exterior)
    if filled == rows:
        return encoded
    return base64.b64encode(b''.join(row.to_bytes(32,'big') for row in filled)).decode('ascii')


def _free_from_blocks(blocked,top,bottom):
    if not blocked:return [(top,bottom)]
    blocked.sort()
    merged=[]
    for a,b in blocked:
        if merged and a <= merged[-1][1]+1e-8:
            merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else: merged.append((a,b))
    free=[]; cursor=top
    for a,b in merged:
        if a>cursor+1e-8:free.append((cursor,a))
        cursor=max(cursor,b)
    if cursor<bottom-1e-8:free.append((cursor,bottom))
    return free


@lru_cache(maxsize=1)
def solid_object_mask() -> str:
    """Filled rectangular object footprint, using the same 2D obstacle format."""
    return base64.b64encode(bytes([255])*8192).decode('ascii')


@lru_cache(maxsize=256)
def cartouche_object_mask(width_mm: float, height_mm: float, orientation: str,
                         terminal_end: str, stroke_mm: float) -> str:
    """Fill the same loop and end bar as the renderer, including their strokes."""
    from .cartouches import cartouche_profile

    vertical = orientation == 'vertical'
    if width_mm <= 0 or height_mm <= 0 or orientation not in ('vertical', 'horizontal'):
        raise ValueError('Invalid cartouche mask dimensions')
    across, length = (width_mm, height_mm) if vertical else (height_mm, width_mm)
    curves, bar = cartouche_profile(across, length, stroke_mm)
    radius = stroke_mm / 2
    # Each scan across the writing axis is symmetric. Record its half-width
    # in pixels, conservatively covering stroke edges at subpixel sizes.
    spans = [0] * SIZE

    def mark(start, end, extent):
        lo = max(0, floor((start-radius)*SIZE/length))
        hi = min(SIZE, ceil((end+radius)*SIZE/length))
        half = min(SIZE//2, ceil((extent+radius)*SIZE/across))
        for i in range(lo, hi):
            spans[i] = max(spans[i], half)

    mark(curves[0][-1][1], curves[1][0][1], across/2)
    mark(bar, bar, across/2)
    for a,b,c,d in curves:
        x,y = a
        for i in range(1, 129):
            t = i / 128
            u = 1-t
            nx = u**3*a[0] + 3*u*u*t*b[0] + 3*u*t*t*c[0] + t**3*d[0]
            ny = u**3*a[1] + 3*u*u*t*b[1] + 3*u*t*t*c[1] + t**3*d[1]
            mark(y, ny, max(x, nx))
            x,y = nx,ny

    if vertical:
        rows = [((1 << (2*n))-1) << (SIZE//2-n) for n in spans]
    else:
        # Transpose the writing-axis spans and put the bar on the reading end.
        edges = [0] * (SIZE//2+1)
        for i, n in enumerate(spans):
            bit = i if terminal_end == 'left' else SIZE-1-i
            edges[n] |= 1 << bit
        half_rows = []
        bits = 0
        for n in range(SIZE//2, 0, -1):
            bits |= edges[n]
            half_rows.append(bits)
        rows = half_rows + half_rows[::-1]
    return base64.b64encode(b''.join(row.to_bytes(SIZE//8,'big') for row in rows)).decode('ascii')


@lru_cache(maxsize=8192)
def _occupied_mask_row_runs(encoded: str, x0: int, x1: int,
                            flip: str) -> tuple[tuple[int, int], ...]:
    """Project exact occupied pixels onto Y, retaining external transparent gaps.

    The same 256-bit silhouettes are authoritative. Cached intervals are
    discrete row indices; actual physical Y and clearance are applied later,
    so the cache cannot confuse paper sizes, font widths or image scaling.
    """
    rows = _mask_rows(encoded)
    mask = ((1 << (x1 - x0)) - 1) << (SIZE - x1)
    mirror = ((1 << (x1 - x0)) - 1) << x0
    if flip == 'mirror':
        mask = mirror
    elif flip == 'auto':
        mask |= mirror
    spans = []
    begin = None
    for row_number, bits in enumerate(rows):
        if bits & mask:
            if begin is None:
                begin = row_number
        elif begin is not None:
            spans.append((begin, row_number))
            begin = None
    if begin is not None:
        spans.append((begin, SIZE))
    return tuple(spans)


def free_sectors(artwork_id, *, image_width, image_height, x_offset,
                 slot_left, slot_right, top, bottom, clearance, flip='normal',
                 image_top=None, mask=None):
    """Exact raster-silhouette free vertical intervals in a word-sized column.

    Occupied pixels are not collapsed to horizontal envelopes. Each 2D row is
    queried against the real x footprint of this column (plus its clearance).
    The occupied y intervals are expanded by clearance, then unioned; no word
    sign can touch any occupied pixel in its column. Flip reflects actual bits.
    """
    if image_top is None:image_top=top
    if image_width<=0 or image_height<=0 or bottom<=top:return [(top,bottom)]
    if mask is None and artwork_id is not None:
        mask=occupied_body_mask(_profiles()[artwork_id]['mask'])
    if mask is None:raise ValueError('Exact 2D silhouette mask is required')
    blocked=[]
    epsilon=2e-5
    x0=max(0,min(SIZE,floor((slot_left-clearance-x_offset+epsilon)/image_width*SIZE)))
    x1=max(0,min(SIZE,ceil((slot_right+clearance-x_offset-epsilon)/image_width*SIZE)))
    if x1<=x0:return [(top,bottom)]
    for first,stop in _occupied_mask_row_runs(mask,x0,x1,flip):
        lo=max(top,image_top+image_height*first/SIZE-clearance)
        hi=min(bottom,image_top+image_height*stop/SIZE+clearance)
        if hi>lo:blocked.append((lo,hi))
    return _free_from_blocks(blocked,top,bottom)


def free_word_starts(quadrat, *, column_left, top, bottom, clearance,
                     obstacles, ink_expansion=0.0):
    """Allowed word origins, testing each visible glyph against 2D artwork.

    A column's empty side bearings and a word's inter-row spaces are not ink.
    They must not turn a tapered contour or the space between legs into an
    opaque word-sized rectangle. Keep glyph geometry intact and intersect
    the legal vertical origins of every glyph. Obstacles use reading-axis
    coordinates, including the already resolved mask reflection.
    """
    ink_bottom=max(g.y+g.height for g in quadrat.signs)
    starts=[(top,bottom-ink_bottom-ink_expansion)]
    if starts[0][1]<top:return []
    for glyph in quadrat.signs:
        for aid,mask,iw,ih,ix,flip,iy in obstacles:
            free=free_sectors(aid,mask=mask,
                image_width=iw,image_height=ih,x_offset=ix,
                slot_left=column_left+glyph.x,
                slot_right=column_left+glyph.x+glyph.width,
                top=top+glyph.y,bottom=bottom,
                clearance=clearance+ink_expansion,flip=flip,image_top=iy)
            allowed=[(a-glyph.y,b-glyph.y-glyph.height)
                     for a,b in free if b-a>=glyph.height-1e-8]
            starts=[(max(a,c),min(b,d)) for a,b in starts for c,d in allowed
                    if min(b,d)>=max(a,c)-1e-8]
            if not starts:return []
    return sorted(starts)


@lru_cache(maxsize=512)
def _mask_row_runs(encoded: str) -> tuple[tuple[tuple[int, int], ...], ...]:
    """Exact contiguous occupied x-pixel intervals in each 2D mask row.

    Runs, rather than a row's first/last opaque pixel, are essential: a
    wing/body gap remains transparent even when both shapes share a row.
    """
    rows = _mask_rows(encoded)
    answer = []
    for bits in rows:
        spans = []
        previous = -1
        for x in range(SIZE):
            occupied = bool(bits & (1 << (SIZE - 1 - x)))
            if occupied and previous == -1:
                previous = x
            elif not occupied and previous != -1:
                spans.append((previous, x))
                previous = -1
        if previous != -1:
            spans.append((previous, SIZE))
        answer.append(tuple(spans))
    return tuple(answer)


def silhouettes_collide(first: dict, second: dict, clearance: float) -> bool:
    """Check the *two occupied 2D silhouettes*, not their bounding boxes.

    Inputs use the same reading-axis coordinates as the compositor's collision
    planner. For each occupied pixel interval, test all occupied rows of the
    other silhouette within the prescribed clearance. Clearance is measured
    between the outer edges of occupied pixel cells; this conservative raster
    approximation uses the protected body mask, not a solid bounding rectangle.

    Both masks are mandatory. Mirroring applies to pixels, not bounding boxes.
    Collision detection does not modify either object.
    """
    if clearance < 0:
        raise ValueError('Clearance must not be negative')
    ax, ay, aw, ah = (float(first[k]) for k in ('x', 'y', 'width', 'height'))
    bx, by, bw, bh = (float(second[k]) for k in ('x', 'y', 'width', 'height'))
    if min(aw, ah, bw, bh) <= 0:
        return False
    # Fast bounding-box rejection uses the *same* clearance criterion.
    if (ax + aw + clearance <= bx or bx + bw + clearance <= ax or
            ay + ah + clearance <= by or by + bh + clearance <= ay):
        return False
    mask_a = first.get('mask')
    mask_b = second.get('mask')
    if mask_a is None and first.get('artwork_id'):
        mask_a = occupied_body_mask(_profiles()[first['artwork_id']]['mask'])
    if mask_b is None and second.get('artwork_id'):
        mask_b = occupied_body_mask(_profiles()[second['artwork_id']]['mask'])
    if not mask_a or not mask_b:
        raise ValueError('Exact masks required for collision')
    return _mask_pair_collision(mask_a, ax, ay, aw, ah, first.get('flip') == 'mirror',
                                mask_b, bx, by, bw, bh, second.get('flip') == 'mirror',
                                clearance)


@lru_cache(maxsize=512)
def _mask_pair_collision(mask_a, ax, ay, aw, ah, mirror_a,
                         mask_b, bx, by, bw, bh, mirror_b, clearance):
    # A row of equal figures retries the same blocked slots for every owner.
    # Preserve exact coordinates, both masks and flip states in the key.
    runs_a = _mask_row_runs(mask_a)
    runs_b = _mask_row_runs(mask_b)
    step_a, step_b = ah / SIZE, bh / SIZE
    for ia, horizontal_a in enumerate(runs_a):
        if not horizontal_a:
            continue
        alo = ay + ia * step_a
        ahi = alo + step_a
        # Candidate B rows whose pixel cells lie within the expanded Y band.
        start = max(0, int(floor((alo - clearance - by) / step_b)))
        stop = min(SIZE, int(ceil((ahi + clearance - by) / step_b)))
        if stop <= start:
            continue
        for ib in range(start, stop):
            if not runs_b[ib]:
                continue
            blo = by + ib * step_b
            bhi = blo + step_b
            if ahi + clearance <= blo or bhi + clearance <= alo:
                continue
            for al, ar in horizontal_a:
                if mirror_a:
                    al, ar = SIZE - ar, SIZE - al
                left_a = ax + al * aw / SIZE
                right_a = ax + ar * aw / SIZE
                for bl, br in runs_b[ib]:
                    if mirror_b:
                        bl, br = SIZE - br, SIZE - bl
                    left_b = bx + bl * bw / SIZE
                    right_b = bx + br * bw / SIZE
                    if left_a < right_b + clearance and left_b < right_a + clearance:
                        return True
    return False


def union_object_mask(width: float, height: float, parts: list[dict]) -> str:
    """Conservative union of physical component silhouettes on a shared grid.

    Each source pixel's whole area is reserved, including when downsampled.
    External gaps between independent components remain available to ordinary writing; the enclosing
    rectangle is never filled just because its members share a relationship.
    """
    if width <= 0 or height <= 0:
        raise ValueError("Invalid composition bounds")
    rows = [0] * SIZE

    def reserve(x0, y0, x1, y1):
        a = max(0, min(SIZE, floor(x0 / width * SIZE)))
        b = max(0, min(SIZE, ceil(x1 / width * SIZE)))
        c = max(0, min(SIZE, floor(y0 / height * SIZE)))
        d = max(0, min(SIZE, ceil(y1 / height * SIZE)))
        if a >= b or c >= d:
            return
        bits = ((1 << (b-a))-1) << (SIZE-b)
        for j in range(c,d):
            rows[j] |= bits

    for part in parts:
        x,y,w,h = (part[k] for k in ("x","y","width","height"))
        if w <= 0 or h <= 0:
            continue
        encoded = part.get("mask")
        if encoded is None and part.get("artwork_id"):
            encoded = occupied_body_mask(_profiles()[part["artwork_id"]]["mask"])
        if encoded is None:
            reserve(x,y,x+w,y+h)
            continue
        for j,runs in enumerate(_mask_row_runs(encoded)):
            for a,b in runs:
                if part.get("flip") == "mirror":
                    a,b = SIZE-b,SIZE-a
                reserve(x+w*a/SIZE,y+h*j/SIZE,x+w*b/SIZE,y+h*(j+1)/SIZE)
    result=base64.b64encode(b"".join(row.to_bytes(32,"big") for row in rows)).decode("ascii")
    if not validate_mask(result):
        raise ValueError("Empty composition silhouette")
    return result
