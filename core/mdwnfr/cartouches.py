"""One indivisible nested stream for vertical/horizontal royal cartouches.

The Python engine owns word composition, dimensions and enclosure geometry.
The page renderer is intentionally passive: it draws the supplied SVG path.
"""
from __future__ import annotations

from math import isfinite
from .quadrat import compose_cached, gap_for_column

MAX_CARTOUCHE_WORDS = 48
_BAR_OFFSET = 7 / 13.5

class CartoucheError(ValueError):
    pass


def validate_cartouche(obj: dict, check_word=None) -> None:
    if obj.get('type') != 'cartouche' or obj.get('orientation') not in ('vertical','horizontal'):
        raise CartoucheError('Invalid cartouche orientation')
    padding=obj.get('enclosure_padding_mm',0.0)
    if type(padding) not in (int,float) or not isfinite(padding) or padding<0 or padding>30:
        raise CartoucheError('Invalid cartouche enclosure padding')
    items = obj.get('items')
    if not isinstance(items, list) or len(items)>MAX_CARTOUCHE_WORDS:
        raise CartoucheError('Cartouche must contain no more than 48 words')
    for item in items:
        if not isinstance(item,dict) or item.get('type')!='word':
            raise CartoucheError('Cartouches contain only whole hieroglyphic words')
        if check_word: check_word(item)


def _tag_quadrat(q,item):
    from .document_types import symbol_ids_for_word
    payload=q.payload()
    for glyph,uid in zip(payload['signs'],symbol_ids_for_word(item)):
        glyph['id']=uid
    return payload


def cartouche_profile(across, length, stroke):
    """Right half of the loop in writing coordinates, from crown to base.

    The two caps follow the approved 250-unit drawing. Only the straight
    sides grow with the name. Points describe stroke centers, so the whole
    drawing, including round bar ends, lies within the measured box.
    """
    unit = (across - stroke) / 250
    top = stroke / 2
    bar = length - top
    # The strokes overlap at the center. No connector or gap below the loop.
    foot = bar - stroke * _BAR_OFFSET
    crown = ((0, top), (77*unit, top), (125*unit, top+34*unit), (125*unit, top+102*unit))
    shoulder = ((125*unit, foot-105*unit), (125*unit, foot-65*unit),
                (110*unit, foot-39*unit), (78*unit, foot-22*unit))
    base = (shoulder[-1], (56*unit, foot-11*unit), (26*unit, foot-unit), (0, foot))
    return (crown, shoulder, base), bar


def _outline(across, length, stroke, ending):
    curves, bar = cartouche_profile(across, length, stroke)

    def point(x, y):
        x += across / 2
        if ending == 'right':
            x, y = y, x
        elif ending == 'left':
            x, y = length-y, x
        return f'{x:.5f} {y:.5f}'

    # Trace the loop and the touching bar as two strokes in one SVG path.
    previous = curves[0][0]
    path = ['M', point(*previous)]
    for side in (1, -1):
        for curve in (curves if side == 1 else reversed(curves)):
            a, b, c, d = curve[::side]
            if a != previous:
                path.extend(('L', point(side*a[0], a[1])))
            previous = d
            path.append('C')
            path.extend(point(side*x, y) for x, y in (b, c, d))
    radius = (across - stroke) / 2
    path.extend(('Z', 'M', point(-radius, bar), 'L', point(radius, bar)))
    return ' '.join(path)


def typeset_cartouche(obj: dict, sign_width: float, available_width: float,
                      available_height: float, metrics: dict | None = None,
                      direction: str = 'rtl') -> dict:
    """Compose once, auto-fit as one object, never stretch or split signs.

    A cartouche larger than the page's usable region is rejected explicitly.
    The enclosure has an outline and end-bar, derived from the final size;
    its geometry is expressed in millimetres relative to the object origin.
    """
    validate_cartouche(obj)
    if min(sign_width,available_width,available_height)<=0 or not all(map(isfinite,[sign_width,available_width,available_height])):
        raise CartoucheError('Invalid cartouche writing frame')
    horizontal=obj['orientation']=='horizontal'
    words=obj['items']
    # The normal quadrat already reserves 10% of the lane on each side.
    # Keep its exact glyph geometry and use that clearance for the outline.
    # Existing horizontal records remain readable, but new cartouches are
    # vertical. Never reduce the font to solve enclosure overflow.
    scale=1.0
    stroke=round(.034*sign_width,5)
    quadrats=[compose_cached(w['signs'],sign_width,metrics) for w in words]
    gap=gap_for_column(sign_width)
    if horizontal:
        inner_w=sum(q.width for q in quadrats)+gap*max(0,len(quadrats)-1)
        inner_h=max((q.height for q in quadrats),default=sign_width*.75)
        across=round(inner_h+.24*sign_width,5)
        content=inner_w
        ending='left' if direction=='rtl' else 'right'
    else:
        inner_h=sum(q.height for q in quadrats)+gap*max(0,len(quadrats)-1)
        if not words:inner_h=sign_width*.75
        # Leave room for both column dividers and the full-size glyphs.
        across=round(.89*sign_width,5)
        content=inner_h
        ending='bottom'
    unit=(across-stroke)/250
    inset=stroke/2+.06*sign_width
    start_pad=102*unit+inset
    end_pad=105*unit+inset+stroke*_BAR_OFFSET
    length=round(start_pad+content+end_pad,5)
    cw,ch=(length,across) if horizontal else (across,length)
    if cw>available_width+1e-7 or ch>available_height+1e-7:
        raise CartoucheError('Cartouche exceeds the writing frame at the current text size')
    placements=[]
    if horizontal:
        cursor=end_pad if ending=='left' else start_pad
        arranged=list(reversed(list(zip(words,quadrats)))) if direction=='rtl' else list(zip(words,quadrats))
        for item,q in arranged:
            placements.append({'id':item['id'],'signs':item['signs'],'color':item.get('color','#192433'),
               'bold':item.get('bold',False),'x':round(cursor,5),
               'y':round((across-q.height)/2,5),'height':round(q.height,5),
               'quadrat':_tag_quadrat(q,item)})
            cursor+=q.width+gap
    else:
        cursor=start_pad
        for item,q in zip(words,quadrats):
            placements.append({'id':item['id'],'signs':item['signs'],'color':item.get('color','#192433'),
               'bold':item.get('bold',False),'x':round((across-q.width)/2,5),
               'y':round(cursor,5),'height':round(q.height,5),'quadrat':_tag_quadrat(q,item)})
            cursor+=q.height+gap
    d=_outline(across,length,stroke,ending)
    return {'orientation':obj['orientation'],'width_mm':cw,'height':ch,
        'view_box':f'0 0 {cw} {ch}','outline_path':d,
        'stroke_mm':stroke,'terminal_end':ending,
        'words':placements,'scale':round(scale,8)}
