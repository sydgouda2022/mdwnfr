"""Nested table contents and bounded light spreadsheet calculations.

Tables and cells are logical records. Placement is computed from shared word
quadrat composition, never stored in the document. Formula evaluation uses a
small AST whitelist and cannot execute Python code or read external sources.
"""
from __future__ import annotations
import ast
import re
from fractions import Fraction
from math import isfinite
from uuid import uuid4

class TableError(ValueError):
    pass

MAX_ROWS = 24
MAX_COLS = 12
MAX_CELL_WORDS = 128
MAX_REFERENCE_DEPTH = 32
MAX_FRACTION_BITS = 256
MAX_RANGE_CELLS = 4096


def bounded_fraction(value):
    # Magnitude alone does not bound the cost of repeated fractional products.
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > MAX_FRACTION_BITS:
        raise TableError('Formula exceeds arithmetic precision limit')
    if abs(value) > 9999999:
        raise TableError('Formula result exceeds display limit')
    return value


def aggregate(name, values):
    if name == 'MIN':
        return min(values)
    if name == 'MAX':
        return max(values)
    total = Fraction(0)
    for value in values:
        total += value
        if max(total.numerator.bit_length(), total.denominator.bit_length()) > MAX_FRACTION_BITS:
            raise TableError('Formula exceeds arithmetic precision limit')
    return bounded_fraction(total / len(values) if name == 'AVERAGE' else total)


NUMERAL_SIGNS = (
    (1000000,'𓁨'),(100000,'𓆐'),(10000,'𓂭'),(1000,'𓆼'),
    (100,'𓍢'),(10,'𓎆'),(1,'𓏺'))

# Keyboard number keys include precomposed groups of two through nine strokes.
NUMERAL_VALUES = {symbol: magnitude for magnitude, symbol in NUMERAL_SIGNS}
NUMERAL_VALUES.update({symbol: value for value, symbol in enumerate('𓏺𓏻𓏼𓏽𓏾𓏿𓐀𓐁𓐂', 1)})


def text_cell_number(entry: dict) -> Fraction:
    """Read exclusively numeral signs; ordinary text retains its zero value."""
    signs = [sign for item in entry['items'] for sign in item['signs']]
    if not signs or any(sign not in NUMERAL_VALUES for sign in signs):
        return Fraction(0)
    return Fraction(sum(NUMERAL_VALUES[sign] for sign in signs))


def egyptian_number(value) -> str:
    """Standard additive Egyptian numeral notation; no Western digits."""
    if isinstance(value, Fraction) and value.denominator != 1:
        raise TableError('Non-integral result needs a fraction notation')
    if type(value) is not int and not isinstance(value, Fraction):
        raise TableError('Expected an integer numeral')
    n = int(value)
    if not 1 <= n <= 9999999:
        raise TableError('Egyptian display supports positive integers 1–9,999,999')
    result = []
    for magnitude, symbol in NUMERAL_SIGNS:
        count, n = divmod(n, magnitude)
        result.append(symbol * count)
    return ''.join(result)


def cell():
    return {'id':uuid4().hex,'mode':'text','items':[]}


def table(rows:int=2, columns:int=2, width_mm:float|None=None, orientation='horizontal'):
    if type(rows) is not int or type(columns) is not int or not (1<=rows<=MAX_ROWS and 1<=columns<=MAX_COLS):
        raise TableError('Table size is outside allowed bounds')
    result={'id':uuid4().hex,'type':'table','orientation':orientation,'rows':[[cell() for _ in range(columns)] for _ in range(rows)],
            'x_align':0.0,'y_align':0.0,'x_offset_mm':0.0}
    if width_mm is not None:result['width_mm']=width_mm
    validate_table(result)
    return result


def validate_table(obj:dict, check_stream=None):
    rows=obj.get('rows')
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_ROWS:
        raise TableError('Table needs 1–24 rows')
    count=len(rows[0]) if isinstance(rows[0],list) else 0
    if not 1<=count<=MAX_COLS:
        raise TableError('Table needs 1–12 columns')
    # A missing direction belongs to a document written by the vertical-only editor.
    if obj.get('orientation', 'vertical') not in ('horizontal', 'vertical'):
        raise TableError('Invalid table writing orientation')
    for field, length in (('column_widths_mm', count), ('row_heights_mm', len(rows))):
        if field not in obj:
            continue
        sizes = obj[field]
        if not isinstance(sizes, list) or len(sizes) != length or any(
            v is not None and (type(v) not in (float, int) or not isfinite(v) or not 0 < v <= 2000)
            for v in sizes
        ):
            raise TableError('Invalid table dimensions')
    width=obj.get('width_mm')
    if width is not None and (type(width) not in (int,float) or not isfinite(width) or not 15<=width<=500):
        raise TableError('Invalid table width')
    style=obj.get('style',{})
    if not isinstance(style,dict) or set(style)-{'border_style','border_color','border_width_mm','cell_padding_mm'}:
        raise TableError('Invalid table style')
    if style.get('border_style','solid') not in ('solid','dashed','none'):
        raise TableError('Invalid table border style')
    if not isinstance(style.get('border_color','#bba477'),str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',style.get('border_color','#bba477')):
        raise TableError('Invalid table border color')
    for field,limit in (('border_width_mm',2.5),('cell_padding_mm',12.0)):
        value=style.get(field)
        if value is not None and (type(value) not in (int,float) or not isfinite(value) or value<0 or value>limit):
            raise TableError('Invalid '+field)
    for row in rows:
        if not isinstance(row,list) or len(row)!=count:
            raise TableError('Table rows must have equal column counts')
        for entry in row:
            if not isinstance(entry,dict) or not isinstance(entry.get('id'),str) or not entry['id']:
                raise TableError('Table cells need stable IDs')
            if entry.get('mode')=='text':
                items=entry.get('items')
                if not isinstance(items,list) or len(items)>MAX_CELL_WORDS:
                    raise TableError('Too many words in a table cell')
                if any(not isinstance(o,dict) or o.get('type')!='word' for o in items):
                    raise TableError('Table text cells contain only word objects')
                if check_stream:check_stream(items)
            elif entry.get('mode')=='formula':
                expr=entry.get('formula')
                if not isinstance(expr,str) or not expr.startswith('=') or len(expr)>160 or not expr[1:]:
                    raise TableError('Formula must begin with = and have at most 160 characters')
            else:raise TableError('Unsupported table cell mode')


def cell_at(obj, row:int, col:int):
    if type(row) is not int or type(col) is not int or not (0<=row<len(obj['rows']) and 0<=col<len(obj['rows'][0])):
        raise TableError('Table cell index outside bounds')
    return obj['rows'][row][col]


def ref_location(ref:str):
    match=re.fullmatch(r'([A-L])([1-9]|1[0-9]|2[0-4])',ref.upper())
    if match is None:raise TableError('Invalid cell reference: '+ref)
    return int(match.group(2))-1,ord(match.group(1))-65


_CELL = r'[A-L](?:2[0-4]|1[0-9]|[1-9])'
_REFERENCE = re.compile(rf'\b({_CELL})\b(?:\s*:\s*\b({_CELL})\b)?', re.I)


def shift_references(rows, axis, index, inserting):
    """Follow moved cells and resize ranges. Deleted targets stay broken."""
    def encode(coords):
        return chr(65 + coords[1]) + str(coords[0] + 1)

    def adjust(match):
        start = list(ref_location(match[1]))
        end = list(ref_location(match[2] or match[1]))
        lo, hi = start[axis], end[axis]
        if lo > hi or index > hi:
            return match[0]
        if inserting:
            if index <= lo:
                start[axis] += 1
            end[axis] += 1
        else:
            if index == lo == hi:
                return '#REF!'
            if index < lo:
                start[axis] -= 1
            end[axis] -= 1
        return encode(start) + (':' + encode(end) if match[2] else '')

    for row in rows:
        for entry in row:
            if entry['mode'] == 'formula':
                entry['formula'] = _REFERENCE.sub(adjust, entry['formula'])


def evaluate_table(obj:dict) -> dict[tuple[int,int],int|Fraction|str]:
    """Safe formulas with arithmetic, references, and aggregate cell ranges."""
    cache={}; active=set(); rows=obj['rows']; nrows=len(rows); ncols=len(rows[0])
    def eval_cell(r,c):
        if not (0<=r<nrows and 0<=c<ncols):raise TableError('Cell reference outside table')
        key=(r,c)
        if key in active:raise TableError('Circular formula reference')
        if key in cache:
            if isinstance(cache[key], str):
                raise TableError(cache[key].removeprefix('#ERR: '))
            return cache[key]
        if len(active)>=MAX_REFERENCE_DEPTH:
            raise TableError('Formula reference depth exceeds 32 cells')
        active.add(key)
        try:
            entry=rows[r][c]
            if entry['mode']=='text':
                value=text_cell_number(entry)
            else:
                formula=entry['formula'][1:].strip().upper()
                if '#REF!' in formula:
                    raise TableError('Deleted cell reference (#REF!)')
                # Spreadsheet-style A1:B3 only allowed inside aggregate functions.
                formula=re.sub(r'\b([A-L](?:[1-9]|1[0-9]|2[0-4]))\s*:\s*([A-L](?:[1-9]|1[0-9]|2[0-4]))\b',
                               lambda m: f'RANGE("{m.group(1)}","{m.group(2)}")',formula)
                try:tree=ast.parse(formula,mode='eval')
                except SyntaxError as exc:raise TableError('Invalid formula syntax') from exc
                remaining=MAX_RANGE_CELLS
                def compute(node):
                    nonlocal remaining
                    if isinstance(node,ast.Expression):return compute(node.body)
                    if isinstance(node,ast.Constant) and type(node.value) is int and abs(node.value)<=9999999:
                        return Fraction(node.value)
                    if isinstance(node,ast.Name):
                        rr,cc=ref_location(node.id);return eval_cell(rr,cc)
                    if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
                        v=scalar(compute(node.operand));return v if isinstance(node.op,ast.UAdd) else -v
                    if isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
                        a,b=scalar(compute(node.left)),scalar(compute(node.right))
                        if isinstance(node.op,ast.Add):ans=a+b
                        elif isinstance(node.op,ast.Sub):ans=a-b
                        elif isinstance(node.op,ast.Mult):ans=a*b
                        else:
                            if b==0:raise TableError('Division by zero')
                            ans=a/b
                        return bounded_fraction(ans)
                    if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords:
                        name=node.func.id
                        if name=='RANGE' and len(node.args)==2 and all(isinstance(a,ast.Constant) and isinstance(a.value,str) for a in node.args):
                            r1,c1=ref_location(node.args[0].value);r2,c2=ref_location(node.args[1].value)
                            if r1>r2 or c1>c2 or r2>=nrows or c2>=ncols:raise TableError('Invalid formula range')
                            remaining-=(r2-r1+1)*(c2-c1+1)
                            if remaining<0:raise TableError('Formula exceeds range work limit')
                            return [eval_cell(y,x) for y in range(r1,r2+1) for x in range(c1,c2+1)]
                        if name in ('SUM','AVERAGE','MIN','MAX'):
                            values=[]
                            for arg in node.args:
                                val=compute(arg)
                                values.extend(val if isinstance(val,list) else [val])
                            values=[scalar(v) for v in values]
                            if not values:raise TableError('Empty aggregate')
                            return aggregate(name,values)
                    raise TableError('Unsupported formula expression')
                def scalar(v):
                    if not isinstance(v,Fraction):raise TableError('Expected numeric scalar')
                    return v
                try:value=compute(tree)
                except RecursionError as exc:raise TableError('Formula expression too deep') from exc
                if not isinstance(value,Fraction):raise TableError('Formula result is not a number')
            cache[key]=value
            return value
        finally:active.remove(key)
    for r in range(nrows):
        for c in range(ncols):
            try:eval_cell(r,c)
            except TableError as exc:cache[(r,c)]='#ERR: '+str(exc)
    return cache


def _table_runs(quad, horizontal, direction):
    """Flow complete sign groups across a line without rotating or scaling the ink."""
    signs = quad['signs']
    if horizontal and len(quad['rows']) > 1:
        for group in quad['rows']:
            glyphs = [dict(signs[i]) for i in group]
            top = min(g['y'] for g in glyphs)
            for g in glyphs:
                g['y'] -= top
                g['text_y'] -= top
            yield from _table_runs(dict(quad, signs=glyphs, rows=[list(range(len(group)))],
                                        flexible_gaps=[], height=max(g['y'] + g['height'] for g in glyphs)),
                                   False, direction)
        return
    left = min(g['x'] for g in signs)
    right = max(g['x'] + g['width'] for g in signs)
    yield quad, (quad['width'] - right if direction == 'rtl' else left), right - left


def _cell_lines(words, available, horizontal, gap, direction):
    """Center each line, keeping a logical word together whenever it fits."""
    lines = []
    used = 0
    for word in words:
        size = word['ink_width']
        keep = word.pop('keep_width')
        if not lines or not horizontal or used + gap + keep > available + 1e-5:
            lines.append([])
            used = 0
        if lines[-1]:
            used += gap
        lines[-1].append(word)
        used += size
    y = 0
    for line in lines:
        height = max(w['height'] for w in line)
        used = sum(w['ink_width'] for w in line) + gap * (len(line) - 1)
        x = (available - used) / 2
        for w in line:
            size = w['ink_width']
            w['x'] = (available - x - size if direction == 'rtl' else x) - w['ink_left']
            w['y'] = y + (height - w['height']) / 2
            x += size + gap
        y += height + gap
    return max(0, y - gap)


def typeset_table(obj:dict, sign_width:float, width_mm:float|None, usable_height:float|None,
                  metrics:dict|None=None, direction:str='rtl') -> dict:
    """Fit rows and columns to unchanged normal-size quadrats.

    width_mm is the available frame width, never a requested table size.
    The formula evaluator and visible text share the same geometry.
    """
    from .quadrat import compose_cached, gap_for_column
    from .document_types import symbol_ids_for_word
    values=evaluate_table(obj)
    ncols=len(obj['rows'][0]); nrows=len(obj['rows'])
    style=obj.get('style',{})
    padding=style.get('cell_padding_mm',max(.2,sign_width*.12))
    border_style=style.get('border_style','solid')
    border_color=style.get('border_color','#bba477')
    border_width=style.get('border_width_mm',.3)
    gap=gap_for_column(sign_width)
    horizontal = obj.get('orientation', 'vertical') == 'horizontal'
    requested = obj.get('column_widths_mm', [None] * ncols)
    minimum_heights = obj.get('row_heights_mm', [None] * nrows)
    calculated=[];heights=[]
    natural=[0.0]*ncols
    widths=[sign_width*.7+2*padding]*ncols
    for ri,row in enumerate(obj['rows']):
        cells=[]
        for ci,entry in enumerate(row):
            words=[];formula_error=None
            if entry['mode']=='text':
                words=[(it['id'],it['signs'],it.get('color','#192433'),it.get('bold',False),
                        symbol_ids_for_word(it)) for it in entry['items']]
            else:
                value=values[(ri,ci)]
                if isinstance(value,str):
                    signs=[];formula_error=value.removeprefix('#ERR: ')
                else:
                    try: signs=list(egyptian_number(value))
                    except (TableError,TypeError) as exc:
                        signs=[];formula_error=str(exc)
                if signs:
                    import hashlib
                    atoms=[hashlib.sha256((entry['id']+':formula:'+str(i)).encode()).hexdigest()
                           for i in range(len(signs))]
                    words=[(entry['id'], signs, '#192433',False,atoms)]
            glyphs=[]
            for oid, signs, color, bold, atom_ids in words:
                quad=compose_cached(signs,sign_width,metrics).payload()
                for glyph,uid in zip(quad['signs'],atom_ids):
                    glyph['id']=uid
                runs = list(_table_runs(quad, horizontal, direction))
                keep = sum(run[2] for run in runs) + gap * (len(runs) - 1)
                for k, (part, left, span) in enumerate(runs):
                    widths[ci] = max(widths[ci], span + 2 * padding)
                    glyphs.append({'id':oid,'ink_left':left,'ink_width':span,
                                   'keep_width':span if k else keep,
                                   'height':part['height'],'quadrat':part,
                                   'color':color,'bold':bold})
            if horizontal:
                extent = sum(w['ink_width'] for w in glyphs) + gap * max(0, len(glyphs)-1)
                natural[ci] = max(natural[ci], extent + 2 * padding)
            cells.append({'cell_id':entry['id'],'mode':entry['mode'],'words':glyphs,
                          'error':(formula_error or values[(ri,ci)]) if entry['mode']=='formula' and
                     (formula_error or isinstance(values[(ri,ci)],str)) else None})
        calculated.append(cells)
    # Manual tracks survive edits. Narrow columns wrap, rows grow to protect ink.
    # On fixed pages distribute available space above the per-column ink floors.
    extra = [max(0, (requested[i] or min(natural[i], 8 * sign_width)) - w)
             for i, w in enumerate(widths)]
    scale = 1
    if width_mm is not None and sum(extra):
        scale = min(1, max(0, width_mm - sum(widths)) / sum(extra))
    widths = [round(w + e * scale, 5) for w, e in zip(widths, extra)]
    for ri, row in enumerate(calculated):
        height = max(sign_width * .75 + 2 * padding, minimum_heights[ri] or 0)
        for ci, entry in enumerate(row):
            content = _cell_lines(entry['words'], widths[ci] - 2 * padding, horizontal, gap, direction)
            entry['content_height'] = content
            height = max(height, content + 2 * padding)
        heights.append(round(height, 5))
    total=sum(heights);total_width=sum(widths)
    if width_mm is not None and total_width>width_mm+1e-4:
        raise TableError('Table exceeds the writing width at the current text size')
    if usable_height is not None and total>usable_height+1e-7:
        raise TableError('Table exceeds the writing height at the current text size')
    result=[];offset=0.0
    for ri,row in enumerate(calculated):
        for ci,entry in enumerate(row):
            each=widths[ci]
            top = (heights[ri] - entry.pop('content_height')) / 2
            for w in entry['words']:
                if 'orientation' not in obj:
                    # Keep the original top and leading-edge alignments on old paper.
                    top = padding
                    w['x'] = (each - 2 * padding - w['ink_width'] if direction == 'rtl' else 0) - w['ink_left']
                w['x'] = round(w['x'] + padding, 5)
                w['y'] = round(w['y'] + top, 5)
            result.append({**entry,'row':ri,'column':ci,
                           'x':round(sum(widths[ci+1:]) if direction=='rtl' else sum(widths[:ci]),5),
                           'y':round(offset,5),'width':each,'height':heights[ri]})
        offset+=heights[ri]
    return {'orientation':obj.get('orientation','vertical'),'width_mm':round(total_width,5),'height':round(total,5),
            'column_widths':widths,'row_heights':heights,'columns':ncols,'rows':nrows,'cells':result,
            'border_style':border_style,'border_color':border_color,
            'border_width_mm':border_width,'cell_padding_mm':padding}


# Geometry-only page segmentation: never changes the persistent table or cell IDs.
def paginate_table(geometry: dict, page_height: float) -> list[dict]:
    """Split a typeset table at common, glyph-free horizontal cutlines.

    Rows stay intact when they fit. Oversized rows can split between complete
    quadrats, provided there is a common empty horizontal line through every
    cell; otherwise the compositor raises an explicit error instead of clipping.
    """
    if page_height <= 0:
        raise TableError('Invalid table fragment height')
    total = geometry['height']
    if total <= page_height + 1e-8:
        return [dict(geometry, fragment_index=0, fragment_count=1,
                     source_top=0.0, source_bottom=total)]
    row_edges = [0.0]
    for height in geometry['row_heights']:
        row_edges.append(row_edges[-1]+height)
    # Prefer row boundaries; only split rows when a complete row cannot fit.
    glyph_intervals = sorted((cell['y']+word['y'], cell['y']+word['y']+word['height'])
        for cell in geometry['cells'] for word in cell['words'])
    limits = sorted(set(round(e,7) for e in row_edges))
    cursor=0.0
    fragments=[]
    eps=0.00001
    while cursor < total-1e-7:
        remaining=min(total,cursor+page_height)
        rows=[e for e in limits if cursor+eps<e<=remaining+eps]
        # Even if a shorter row fits, prefer full rows to avoid splitting them.
        # If no row boundary fits, find the last safe cut between quadrats.
        if rows:
            end=max(rows)
        else:
            candidates=[remaining]
            for start,finish in glyph_intervals:
                if cursor+eps < finish < remaining:
                    candidates.append(finish)
            end=None
            for candidate in sorted(set(candidates), reverse=True):
                # A cut at the exact bottom of a glyph is legal (no ink crosses).
                if candidate>cursor+eps and not any(a+eps<candidate<b-eps
                                           for a,b in glyph_intervals):
                    end=candidate
                    break
            if end is None:
                raise TableError('Table quadrat cannot fit within one page writing height')
        end=min(total,end)
        visible=[]
        heights=[]
        for ri in range(geometry['rows']):
            top,bottom=row_edges[ri],row_edges[ri+1]
            a,b=max(cursor,top),min(end,bottom)
            if b <= a+eps:continue
            heights.append(round(b-a,5))
            for cell in (c for c in geometry['cells'] if c['row']==ri):
                words=[]
                for word in cell['words']:
                    wt=cell['y']+word['y']
                    wb=wt+word['height']
                    if wt>=a-eps and wb<=b+eps:
                        words.append({**word,'y':round(wt-a,5)})
                    elif wt<b-eps and wb>a+eps:
                        raise TableError('Table pagination would split a quadrat')
                visible.append({**cell, 'y':round(a-cursor,5),
                    'height':round(b-a,5), 'words':words,
                    'continued_from_above':a>top+eps,
                    'continues_below':b<bottom-eps})
        fragments.append({'orientation':geometry.get('orientation','vertical'),'width_mm':geometry['width_mm'],
            'height':round(end-cursor,5), 'columns':geometry['columns'],
            'rows':len(heights), 'row_heights':heights, 'column_widths':geometry.get('column_widths'),'cells':visible,
            'all_heights':geometry['row_heights'],'total_height':total,
            'source_top':round(cursor,5),'source_bottom':round(end,5),
            'border_style':geometry.get('border_style','solid'),
            'border_color':geometry.get('border_color','#bba477'),
            'border_width_mm':geometry.get('border_width_mm',.3),
            'cell_padding_mm':geometry.get('cell_padding_mm',1.)})
        cursor=end
    for j,fragment in enumerate(fragments):
        fragment['fragment_index']=j
        fragment['fragment_count']=len(fragments)
    return fragments
