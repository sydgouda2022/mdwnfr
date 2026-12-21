"""Deterministic quadrat packing from glyph dimensions and ink geometry.

Each sign is classified by its measured width and height relative to a virtual
quadrat. Composition preserves logical sign order, visible aspect ratios and
actual silhouette clearance. Every separation and column-side inset uses
one shared gap derived as 10% of the active column width.
"""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Mapping
import json, math

DATA_PATH=Path(__file__).resolve().parent/'data'/'glyph_geometry.json'
CATEGORIES_PATH=Path(__file__).resolve().parent/'data'/'glyph_categories_unicode18.json'
TALL_BELOW_ASPECT=.70
WIDE_ABOVE_ASPECT=1.40
COMPACT_BELOW_EXTENT_EM=.70
QUADRAT_MIN_DIMENSION_EM=.70
QUADRAT_REVIEW_MARGIN_EM=.07
GROUP_HEIGHT_RATIO=.75


def gap_for_column(column_width:float)->float:
    """Return the shared default separation: exactly 10% of column width."""
    if (type(column_width) not in (int,float) or
            not math.isfinite(column_width) or column_width<=0):
        raise ValueError('Column width must be a positive finite number')
    return float(column_width)/10.0


@dataclass(frozen=True)
class SignBox:
    sign:str
    x:float
    y:float
    width:float
    height:float
    font_size:float
    text_x:float
    text_y:float
    paint_order:int=0


@dataclass(frozen=True)
class Quadrat:
    width:float
    height:float
    signs:tuple[SignBox,...]
    rows:tuple[tuple[int,...],...]
    flexible_gaps:tuple[float,...]

    def payload(self)->dict:
        return {'width':self.width,'height':self.height,
                # SignBox fields are all scalars. Make a fresh mapping for
                # each projected symbol without a recursive dataclass walk.
                'signs':[vars(s).copy() for s in self.signs],
                'rows':[list(row) for row in self.rows],
                'flexible_gaps':list(self.flexible_gaps)}


@lru_cache(maxsize=1)
def _catalogue()->tuple[dict,dict,dict]:
    source=json.loads(DATA_PATH.read_text(encoding='utf-8'))
    glyphs=source.get('glyphs',{})
    scans=source.get('scanlines',{})
    optics=source.get('optics',{})
    resolution=source.get('resolution')
    if (source.get('format')!='mdwnfr-glyph-ink-v2' or
        len(glyphs)!=1072 or set(scans)!=set(glyphs) or
        set(optics)!=set(glyphs) or resolution!=64):
        raise ValueError('Verified two-dimensional Egyptian glyph silhouettes are missing')
    for sign,bounds in glyphs.items():
        if (len(sign)!=1 or len(bounds)!=4 or
            not all(isinstance(v,(int,float)) and math.isfinite(v) for v in bounds) or
            bounds[2]<=bounds[0] or bounds[3]<=bounds[1]):
            raise ValueError('Invalid Egyptian glyph outline')
        rows=scans[sign]
        if not isinstance(rows,list) or len(rows)!=resolution:
            raise ValueError('Invalid glyph ink scan length')
        valid_rows=0
        for row in rows:
            if row is None:continue
            if (not isinstance(row,list) or len(row)!=2 or
                any(type(v) is not int for v in row) or
                not 0<=row[0]<row[1]<=resolution):
                raise ValueError('Invalid glyph silhouette scan')
            valid_rows+=1
        if not valid_rows:raise ValueError('Empty glyph silhouette')
        factor=optics[sign]
        if (type(factor) not in (int,float) or
            not math.isfinite(factor) or not 1.0<=factor<=1.18):
            raise ValueError('Invalid optical factor for glyph')
    return glyphs,scans,optics


def glyph_geometry()->dict:
    return _catalogue()[0]


def glyph_scanlines()->dict:
    return _catalogue()[1]


def glyph_optical_factors()->dict:
    return _catalogue()[2]


@lru_cache(maxsize=1)
def glyph_categories()->dict:
    """Pinned Unicode 18 kEH_Cat metadata for the installed glyph set."""
    source=json.loads(CATEGORIES_PATH.read_text(encoding='utf-8'))
    categories=source.get('categories',{})
    if (source.get('format')!='mdwnfr-unicode-hieroglyph-categories-v1' or
        source.get('unicode_version')!='18.0.0' or
        source.get('property')!='kEH_Cat' or
        len(categories)!=1072 or set(categories)!=set(glyph_geometry()) or
        any(not isinstance(value,str) or not value for value in categories.values())):
        raise ValueError('Pinned Unicode 18 hieroglyph category metadata is incomplete')
    return categories


def classify_sign_bounds(bounds:tuple[float,...]|list[float])->dict:
    """Classify actual ink bounds at the installed font's common em scale.

    All runtime metadata comes from the already-loaded glyph geometry. The
    generated JSON inventory is for audit, not a second browser dependency.
    """
    left,bottom,right,top=bounds
    width,height=right-left,top-bottom
    if width<=0 or height<=0 or not all(math.isfinite(v) for v in bounds):
        raise ValueError('Invalid hieroglyph ink outline')
    aspect=width/height
    extent=max(width,height)
    shape=('tall' if aspect<TALL_BELOW_ASPECT else
           'wide' if aspect>WIDE_ABOVE_ASPECT else 'squareish')
    size='compact' if extent<COMPACT_BELOW_EXTENT_EM else 'normal'
    # The historical four-way typology is based on both dimensions of a
    # virtual quadrat, not aspect ratio plus the longest side alone.
    broad=width>=QUADRAT_MIN_DIMENSION_EM
    tall=height>=QUADRAT_MIN_DIMENSION_EM
    quadrat_class=('square' if broad and tall else
                   'tall' if tall else
                   'wide' if broad else 'small')
    # Flag signs close to either independent dimension boundary for visual
    # review. Aspect/longest-extent labels remain useful diagnostics only.
    review=(abs(width-QUADRAT_MIN_DIMENSION_EM)<=QUADRAT_REVIEW_MARGIN_EM or
            abs(height-QUADRAT_MIN_DIMENSION_EM)<=QUADRAT_REVIEW_MARGIN_EM)
    return {'width_em':round(width,6),'height_em':round(height,6),
            'shape':shape,'size':size,'quadrat_class':quadrat_class,
            'needs_review':review}


@lru_cache(maxsize=1)
def glyph_profiles()->dict:
    """Classify all 1,072 signs from the same validated geometry as rendering."""
    return {sign:classify_sign_bounds(bounds)
            for sign,bounds in glyph_geometry().items()}


def _silhouette_advance(left:list,right:list,w_left:float,h_left:float,
                        w_right:float,h_right:float,clearance:float)->float:
    """Minimum horizontal advance for visible ink, sampled at matching heights.

    Interlocking transparent glyph contours may reduce rectangular whitespace,
    but the required physical ink clearance is never reduced.
    """
    high=max(h_left,h_right)
    most=None
    for step in range(256):
        y=(step+.5)*high/256
        l_y=y-(high-h_left)/2
        r_y=y-(high-h_right)/2
        if not (0<=l_y<h_left and 0<=r_y<h_right):
            continue
        l=left[min(63,int(l_y/h_left*64))]
        r=right[min(63,int(r_y/h_right*64))]
        if l is None or r is None:
            continue
        facing=l[1]*w_left/64-r[0]*w_right/64
        most=facing if most is None else max(most,facing)
    if most is None:
        return w_left+clearance
    # Raster precision allowance is not a second spacing percentage.
    return max(0.0,min(w_left+clearance,
                       most+clearance+max(w_left,w_right)/64))


def _shape_ratio(sign:str,glyph_metrics:Mapping[str,object]|None=None)->float:
    bounds=glyph_geometry().get(sign)
    if bounds is None:
        raise ValueError('This sign has no outline in the installed hieroglyphic font')
    if glyph_metrics and sign in glyph_metrics:
        source=glyph_metrics[sign]
        if isinstance(source,dict):
            ratio=float(source['width'])/float(source['height'])
        else:
            ratio=float(source)
        if not math.isfinite(ratio) or ratio<=0:
            raise ValueError('Invalid requested glyph ratio')
        return ratio
    return (bounds[2]-bounds[0])/(bounds[3]-bounds[1])


@lru_cache(maxsize=32768)
def _cached_quadrat(spelling: tuple[str, ...], width: float,
                    ratios: tuple[float, ...],
                    gap: float | None = None, regroup: tuple[int,int] | None = None):
    # Using normalized outline ratios and the shared gap in the key prevents
    # stale geometry after either font metrics or column spacing changes.
    return compose(list(spelling), width, dict(zip(spelling, ratios)),
                   gap=gap,regroup=regroup)


def compose_cached(signs, width, metrics=None):
    """Share immutable shapes across cells, names and ordinary writing."""
    return _cached_quadrat(tuple(signs), width, tuple(_shape_ratio(s, metrics) for s in signs))


def compose(signs:list[str],column_width:float,
            glyph_metrics:Mapping[str,object]|None=None,
            gap:float|None=None, *, regroup:tuple[int,int]|None=None)->Quadrat:
    if (not signs or not isinstance(column_width,(int,float)) or
        not math.isfinite(column_width) or column_width<=0):
        raise ValueError('Nonempty signs and positive finite column width required')
    width=float(column_width)
    ratios=tuple(_shape_ratio(s,glyph_metrics) for s in signs)
    expected_gap=gap_for_column(width)
    gap=expected_gap if gap is None else float(gap)
    if not math.isclose(gap,expected_gap,rel_tol=1e-10,abs_tol=1e-10):
        raise ValueError('Layout gap must equal 10% of the active column width')

    return _select_rows(tuple(signs),width,ratios,gap,regroup)


@lru_cache(maxsize=8192)
def _pair_advance(first, second, w1, h1, w2, h2, gap):
    # Glyphs use the pinned ink catalogue. Equal pairs can recur in many
    # spellings, but even a small change in dimensions requires a new scan.
    scans=glyph_scanlines()
    return _silhouette_advance(scans[first],scans[second],w1,h1,w2,h2,gap)


@lru_cache(maxsize=1024)
def _row_options(signs, width, ratios, gap):
    """Measure each legal row once, independently of the requested break."""
    bounds=glyph_geometry()
    ink_scans=glyph_scanlines()
    optics=glyph_optical_factors()
    profiles=glyph_profiles()
    natural_heights=[bounds[s][3]-bounds[s][1] for s in signs]
    natural_extents=[max(bounds[s][2]-bounds[s][0],
                         bounds[s][3]-bounds[s][1]) for s in signs]
    boosts=[optics[s] for s in signs]
    # Keep the existing optically corrected standalone presentation.
    # Small signs are permitted to stand alone and grow proportionally.
    def single_dimensions(i:int)->tuple[float,float]:
        ratio=ratios[i]
        target=min(3*width/4,max(width/2,ratio*width/4))
        target=min(3*width/4,target*boosts[i])
        h=min(width,target/ratio)
        return ratio*h,h

    # (height, ((sign-index, x, y, width, height), ...)).
    # All returned coordinates are local to the row and preserve glyph ratios.
    def horizontal(i:int):
        if i+1>=len(signs):
            return None
        first,second=profiles[signs[i]],profiles[signs[i+1]]
        compatible=(first['quadrat_class']=='small' or
                    second['quadrat_class']=='small' or
                    (first['quadrat_class']=='tall' and
                     second['quadrat_class']=='tall'))
        if not compatible:
            return None
        indices=(i,i+1)
        # Set a common font scale using the dominant sign's natural dimensions.
        # The partner retains its relative size rather than being promoted to
        # full reference height merely because it shares the row.
        anchor=max(indices,key=lambda j:(profiles[signs[j]]['size']=='normal',
                                         natural_extents[j]))
        baseline_h=single_dimensions(anchor)[1]
        scale=min(baseline_h/natural_heights[anchor],
                  GROUP_HEIGHT_RATIO*width/max(natural_heights[j] for j in indices))
        original_scale=scale

        def fit(factor:float):
            h1,h2=(natural_heights[j]*factor for j in indices)
            w1,w2=(ratios[j]*h for j,h in zip(indices,(h1,h2)))
            advance=_pair_advance(signs[i],signs[i+1],w1,h1,w2,h2,gap)
            left=min(0.0,advance)
            right=max(w1,advance+w2)
            occupied=right-left
            height=max(h1,h2)
            placements=((i,-left,(height-h1)/2,w1,h1),
                        (i+1,advance-left,(height-h2)/2,w2,h2))
            return occupied,height,placements

        occupied,height,placements=fit(scale)
        usable_width=width-2*gap
        if occupied>usable_width+1e-8:
            # Keep a full shared gap at both column edges while shrinking
            # every glyph uniformly; the internal gap itself never scales.
            scale*=max(0.0,(usable_width-gap)/(occupied-gap))
            if scale<original_scale*.70:
                return None
            occupied,height,placements=fit(scale)
        if occupied>usable_width+1e-7:
            return None
        shift=gap+(usable_width-occupied)/2
        return height,tuple((j,x+shift,y,w,h) for j,x,y,w,h in placements)

    def vertical_pair(i:int):
        """Stack two low/compact signs in one quadrat, preserving their ratios."""
        if i+1>=len(signs):
            return None
        classes={profiles[signs[j]]['quadrat_class'] for j in (i,i+1)}
        if not classes.issubset({'wide','small'}):
            return None

        def fit(target_height:float):
            available=target_height-gap
            if available<=0:
                return None
            total=natural_heights[i]+natural_heights[i+1]
            heights=(available*natural_heights[i]/total,
                     available*natural_heights[i+1]/total)
            widths=(ratios[i]*heights[0],ratios[i+1]*heights[1])
            widest=max(widths)
            if widest>width-2*gap:
                return None
            boxes=[]
            for j,h,w,y0 in ((i,heights[0],widths[0],0.0),
                             (i+1,heights[1],widths[1],heights[0]+gap)):
                boxes.append((j,(width-w)/2,y0,w,h))
            return target_height,tuple(boxes)

        target=width*GROUP_HEIGHT_RATIO
        result=fit(target)
        if result is None:
            available=target-gap
            total=natural_heights[i]+natural_heights[i+1]
            widest=max(ratios[i]*available*natural_heights[i]/total,
                       ratios[i+1]*available*natural_heights[i+1]/total)
            target=gap+available*(width-2*gap)/widest
            if target<width*.5:
                return None
            result=fit(target)
        return result


    def overlay_pair(i:int):
        # V71 has the attested alternate D36 overlaid with V28. Do not
        # infer superimposition from shape alone for arbitrary spellings.
        if i+1 >= len(signs) or frozenset(signs[i:i+2]) != {'𓂝','𓎛'}:
            return None
        pair = (i,i+1)
        dimensions = [single_dimensions(j) for j in pair]
        height = max(h for _,h in dimensions)
        return height,tuple((j,(width-w)/2,(height-h)/2,w,h)
                            for j,(w,h) in zip(pair,dimensions))

    def corner_insertion(i:int):
        # Unicode chapter 11 examples, coordinates in the unmirrored font.
        # Reserve the guest's whole rectangle and one standard gap on both
        # axes. Scan every nearby host band to reject unsafe configurations.
        if i+1 >= len(signs):
            return None
        corners = {"𓄂𓏏": "top-start", "𓆓𓀀": "bottom-start",
                   "𓂇𓏏": "top-end", "𓅜𓏏": "bottom-end"}
        corner = corners.get(signs[i]+signs[i+1])
        if not corner:
            return None
        host_h = min(width,(width-2*gap)/ratios[i])
        host_w = ratios[i]*host_h
        x0 = (width-host_w)/2
        guest_w,guest_h = single_dimensions(i+1)
        start,top = corner.endswith("start"),corner.startswith("top")
        for percent in range(80,19,-2):
            w,h = guest_w*percent/100,guest_h*percent/100
            if min(w,h)<width*.09 or w>host_w or h>host_h:
                continue
            x = 0 if start else host_w-w
            y = 0 if top else host_h-h
            for band, span in enumerate(ink_scans[signs[i]]):
                if not span or (band+1)*host_h/64<=y-gap or band*host_h/64>=y+h+gap:
                    continue
                if span[1]*host_w/64>x-gap and span[0]*host_w/64<x+w+gap:
                    break
            else:
                return host_h,((i,x0,0,host_w,host_h),(i+1,x0+x,y,w,h))
        return None

    def small_grid(i:int,count:int):
        """Place three or four compact signs in deterministic 2x2 tabulation."""
        if count not in (3,4) or i+count>len(signs):
            return None
        if any(profiles[signs[j]]['quadrat_class']!='small'
               for j in range(i,i+count)):
            return None
        target=width*GROUP_HEIGHT_RATIO
        # Reserve the shared gap between cells and at both column edges.
        cell_w=(width-3*gap)/2
        cell_h=(target-gap)/2
        cells=([(0,0),(1,0),(0.5,1)] if count==3 else
               [(0,0),(1,0),(0,1),(1,1)])
        boxes=[]
        for offset,(column,row) in enumerate(cells):
            j=i+offset
            h=min(cell_h,cell_w/ratios[j])
            w=ratios[j]*h
            cell_x=gap+column*(cell_w+gap) if column in (0,1) else (width-cell_w)/2
            cell_y=row*(cell_h+gap)
            x=cell_x+(cell_w-w)/2
            y=cell_y+(cell_h-h)/2
            boxes.append((j,x,y,w,h))
        return target,tuple(boxes)

    def tall_stack(i:int):
        if i+2>=len(signs):
            return None
        indices=(i,i+1,i+2)
        # Both reading orders are allowed: tall host first or tall host last.
        first,last=profiles[signs[i]],profiles[signs[i+2]]
        if first['quadrat_class']=='tall':
            host=i
            companions=(i+1,i+2)
        elif last['quadrat_class']=='tall':
            host=i+2
            companions=(i,i+1)
        else:
            return None
        if not all(profiles[signs[j]]['quadrat_class'] in ('small','wide')
                   for j in companions):
            return None
        b,c=companions

        def fit(host_height:float):
            # Exact top/bottom alignment: H_b + G + H_c == H_host.
            available=host_height-gap
            if available<=0:
                return None
            total=natural_heights[b]+natural_heights[c]
            hb=available*natural_heights[b]/total
            hc=available*natural_heights[c]/total
            wh=ratios[host]*host_height
            wb,wc=ratios[b]*hb,ratios[c]*hc
            group_width=max(wb,wc)
            offsets={b:(group_width-wb)/2,c:(group_width-wc)/2}
            comp_y={b:0.0,c:hb+gap}

            # Find the smallest valid group advance using facing silhouettes
            # at *the same y*. The companion glyphs are optically centered
            # inside their shared width; the host stays aligned top-to-bottom.
            most=None
            host_scan=ink_scans[signs[host]]
            for j,(w,h) in ((b,(wb,hb)),(c,(wc,hc))):
                scan=ink_scans[signs[j]]
                y0=comp_y[j]
                for step in range(256):
                    y=(step+.5)*host_height/256
                    if not y0<=y<y0+h:
                        continue
                    host_row=host_scan[min(63,int(y/host_height*64))]
                    comp_row=scan[min(63,int((y-y0)/h*64))]
                    if host_row is None or comp_row is None:
                        continue
                    if host==i:
                        facing=(host_row[1]*wh/64 -
                                (offsets[j]+comp_row[0]*w/64))
                    else:
                        facing=(offsets[j]+comp_row[1]*w/64 -
                                host_row[0]*wh/64)
                    most=facing if most is None else max(most,facing)
            left_group_width=wh if host==i else group_width
            advance=(left_group_width+gap if most is None else
                     max(0.0,min(left_group_width+gap,
                         most+gap+max(wh,group_width)/64)))
            xhost=0.0 if host==i else advance
            xgroup=advance if host==i else 0.0
            boxes=((host,xhost,0.0,wh,host_height),
                   (b,xgroup+offsets[b],0.0,wb,hb),
                   (c,xgroup+offsets[c],comp_y[c],wc,hc))
            occupied=max(x+w for _,x,_,w,_ in boxes)-min(x for _,x,_,_,_ in boxes)
            return occupied,boxes

        desired=width*GROUP_HEIGHT_RATIO
        output=fit(desired)
        if output is None:
            return None
        occupied,boxes=output
        usable_width=width-2*gap
        if occupied>usable_width+1e-8:
            # A bounded proportional reduction keeps the whole group intact
            # and preserves the same gap at both column edges.
            desired*=max(0.0,(usable_width-gap)/(occupied-gap))
            if desired<width*.5:
                return None
            output=fit(desired)
            if output is None:
                return None
            occupied,boxes=output
        if occupied>usable_width+1e-7:
            return None
        shift=gap+(usable_width-occupied)/2-min(x for _,x,_,_,_ in boxes)
        # Keep results in logical input order, not the physical drawing order.
        ordered=tuple(sorted(((j,x+shift,y,w,h) for j,x,y,w,h in boxes),
                             key=lambda box:box[0]))
        return desired,ordered

    def visible_ink_area(placed):
        area=0.0
        for j,_,_,w,h in placed:
            coverage=sum(row[1]-row[0] for row in ink_scans[signs[j]]
                         if row is not None)/(64*64)
            area+=w*h*coverage
        return area

    choices=[]
    for i in range(len(signs)):
        w,h=single_dimensions(i)
        rows=((1,(h,((i,(width-w)/2,0.0,w,h),))),
              (2,horizontal(i)), (2,vertical_pair(i)),
              (3,small_grid(i,3)), (4,small_grid(i,4)),
              (3,tall_stack(i)), (2,overlay_pair(i)), (2,corner_insertion(i)))
        choices.append(tuple((mode,length,layout,visible_ink_area(layout[1]))
                             for mode,(length,layout) in enumerate(rows)
                             if layout is not None))
    return tuple(choices)


def _select_rows(signs,width,ratios,gap,regroup):
    bounds=glyph_geometry()
    options=_row_options(signs,width,ratios,gap)

    @lru_cache(maxsize=None)
    def choose(index:int):
        if index==len(signs):
            return (0,0.0,0.0,(),())
        possibilities=[]
        for mode,length,layout,ink_area in options[index]:
            # An attested corner insertion takes priority over a horizontal
            # pair in the natural layout. Regrouping can request either.
            if mode==1 and regroup is None and any(row[0]==7 for row in options[index]):
                continue
            if regroup is not None:
                at,selected=regroup
                if index<at<index+length or (index==at and mode!=selected):
                    continue
            row_height,placed=layout
            tail=choose(index+length)
            if tail is None:continue
            nrows,remaining,area,rows,placements=tail
            total_area=ink_area+area
            total_height=row_height+gap+remaining
            possibilities.append((nrows+1,total_height,total_area,
                                  ((tuple(range(index,index+length))),)+rows,
                                  ((row_height,placed),)+placements))
        # Prefer a valid shared quadrat over splitting the same ordered signs
        # into separate rows; then minimize column height, then maximize the
        # measured visible ink area. No subjective balance weights are used.
        if not possibilities:return None
        return min(possibilities,
                   key=lambda result:(result[0],round(result[1],9),
                                      -round(result[2],9),
                                      -len(result[3][0])))

    selected=choose(0)
    if selected is None:raise ValueError('Unavailable legal regrouping')
    _,_,_,rows,layouts=selected
    heights=[h for h,_ in layouts]
    gaps=[gap for _ in heights]
    placed=[None]*len(signs)
    y=0.0
    for row_indices,(row_height,positions),row_gap in zip(rows,layouts,gaps):
        front = None
        if len(row_indices)==2 and any(mode==6 and row==(row_height,positions)
                                       for mode,_,row,_ in options[row_indices[0]]):
            front = max(row_indices,key=lambda j:glyph_categories()[signs[j]])
        for index,x,dy,w,h in positions:
            ink_y=y+dy
            left,bottom,right,top=bounds[signs[index]]
            em=h/(top-bottom)
            placed[index]=SignBox(signs[index],x,ink_y,w,h,em,
                                   x-left*em,ink_y+top*em,int(index==front))
        y+=row_height+row_gap
    return Quadrat(width,y,tuple(placed),tuple(rows),tuple(gaps))


def _adjust_row_gaps(quadrat:Quadrat,changes:list[float])->Quadrat:
    """Move ink only by changing inter-row whitespace, never glyph size."""
    gaps=quadrat.flexible_gaps
    if len(changes)!=len(gaps):
        raise ValueError('One spacing correction required per composed row')
    updated=[g+d for g,d in zip(gaps,changes)]
    if any(not math.isfinite(g) or g < -1e-9 for g in updated):
        raise ValueError("A row's whitespace cannot be negative")
    corrected=tuple(max(0.0,g) for g in updated)
    # The first row never moves. Single-row words only change their
    # trailing space, so their immutable glyph boxes can be shared.
    if len(quadrat.rows)==1:
        return Quadrat(quadrat.width,quadrat.height+corrected[0]-gaps[0],
                       quadrat.signs,quadrat.rows,corrected)
    revised=[None]*len(quadrat.signs)
    shift=0.0
    for row_number,indices in enumerate(quadrat.rows):
        for index in indices:
            sign=quadrat.signs[index]
            revised[index]=SignBox(sign.sign,sign.x,sign.y+shift,
                                   sign.width,sign.height,sign.font_size,
                                   sign.text_x,sign.text_y+shift,sign.paint_order)
        shift+=corrected[row_number]-gaps[row_number]
    return Quadrat(quadrat.width,
                   quadrat.height+sum(corrected)-sum(gaps),
                   tuple(revised),quadrat.rows,corrected)


def expand_internal(quadrat:Quadrat,additional_height:float)->Quadrat:
    """Share extra whitespace equally per glyph, after its row."""
    if additional_height<=0:return quadrat
    total=sum(len(row) for row in quadrat.rows)
    if not total:return quadrat
    share=additional_height/total
    return _adjust_row_gaps(quadrat,[share*len(row) for row in quadrat.rows])


def expand_to_ink_bottom(quadrat:Quadrat,extra:float)->Quadrat:
    """Complete a rigid-paper column with its LAST ink touching the frame edge.

    The final row's natural trailing gap is redistributed among earlier row
    gaps. Paired signs contribute two equal shares to their common gap. This
    is used ONLY for a completed column; an unfinished column keeps normal
    symbol-then-space rhythm. For a single-row final word there is nothing
    internal to expand, but its trailing gap can still be removed while
    previous words receive the extra space.
    """
    if not quadrat.rows:return quadrat
    last_gap=quadrat.flexible_gaps[-1]
    eligible=sum(len(row) for row in quadrat.rows[:-1])
    if not eligible:
        if not math.isclose(extra,-last_gap,rel_tol=0,abs_tol=1e-7):
            raise ValueError('A one-row final word can only remove its trailing gap')
        return _adjust_row_gaps(quadrat,[0.0]*(len(quadrat.rows)-1)+[-last_gap])
    share=(extra+last_gap)/eligible
    if share < -1e-8:raise ValueError('Cannot shrink inner row gaps')
    changes=[max(0.0,share)*len(row) for row in quadrat.rows[:-1]]+[-last_gap]
    return _adjust_row_gaps(quadrat,changes)


def regrouping_cost(before: Quadrat, after: Quadrat) -> int:
    """Count affected signs, ignoring translation of otherwise unchanged rows."""
    def signature(shape):
        result={}
        for row in shape.rows:
            top=min(shape.signs[j].y for j in row)
            for j in row:
                g=shape.signs[j]
                result[j]=(row,round(g.x,8),round(g.y-top,8),round(g.width,8),round(g.height,8))
        return result
    a,b=signature(before),signature(after)
    return sum(a[j]!=b[j] for j in a)
