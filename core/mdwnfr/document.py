"""Persistent *logical* document model and revisioned transactions.

No pages, columns, or pixel positions are stored here. Hieroglyphic Unicode
signs are copied into the document; no word requires a live dictionary entry.
"""
from __future__ import annotations
from typing import Any
from copy import deepcopy
from uuid import uuid4
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import json, math, re, base64, hashlib
from .tables import table, validate_table, cell_at, cell, MAX_ROWS, MAX_COLS, TableError
from .cartouches import validate_cartouche, MAX_CARTOUCHE_WORDS
from .geometry import DEFAULT_PAPYRUS_HEIGHT_MM, default_style_profile, validate_style_profile, heading_types
from .stage import default_stage, validate_stage, adjust_items

SURFACES = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0)}
SUPPORTED = {"word", "table", "cartouche", "image", "clipart", "register"}
MAX_REGISTER_DEPTH = 12
# One clipboard operation may contain 100,000 complete words. The limit bounds
# accidental/untrusted payloads; it does not fragment a paste into 100k edits.
MAX_ATOMIC_OBJECTS = 150_000
DEFAULT_MARGINS_MM = {'top': 18.0, 'bottom': 18.0, 'left': 18.0, 'right': 18.0}

def validated_margins(doc: dict) -> dict[str, float]:
    """Four independent physical writing-frame borders. 

    These are document properties, not coordinates on any rendered page.
    """
    raw = doc.get('margins_mm')
    if not isinstance(raw, dict) or set(raw) != set(DEFAULT_MARGINS_MM):
        raise DocumentError('All four page margins are required')
    margins = {}
    for edge in DEFAULT_MARGINS_MM:
        val = raw[edge]
        if type(val) not in (int, float) or not math.isfinite(val) or not 0 <= val <= 80:
            raise DocumentError('Invalid page margin: ' + edge)
        margins[edge] = float(val)
    if doc.get('surface') == 'papyrus' and len(set(margins.values())) != 1:
        raise DocumentError('Papyrus margins must be symmetric')
    height = (float(doc.get('papyrus_height_mm', 300)) if doc.get('surface') == 'papyrus'
              else SURFACES.get(doc.get('surface'), (0, 0))[1])
    if height - margins['top'] - margins['bottom'] <= 0:
        raise DocumentError('Margins leave no writable page height')
    if doc.get('surface') != 'papyrus':
        width = SURFACES.get(doc.get('surface'), (0, 0))[0]
        if width - margins['left'] - margins['right'] <= 0:
            raise DocumentError('Margins leave no writable page width')
    return margins

class DocumentError(ValueError):
    pass

class RevisionConflict(DocumentError):
    pass


@lru_cache(maxsize=1)
def artwork_catalog() -> dict:
    """Installed clip-art catalogue used directly by this engine."""
    path = Path(__file__).parent / 'data' / 'artwork_catalog.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('format') != 'mdwnfr-artwork-v1' or data.get('count') != len(data.get('artworks', [])):
        raise DocumentError('Invalid installed clip-art catalog')
    return {item['id']: item for item in data['artworks']}


def clipart(artwork_id: str, width_mm: float | None = None,
            flip: str = 'auto', embedded: dict | None = None) -> dict:
    asset = artwork_catalog().get(artwork_id)
    if asset is None:
        raise DocumentError('Unknown clip-art identifier')
    if flip not in ('auto', 'normal', 'mirror'):
        raise DocumentError('Invalid clip-art flip mode')
    width = float(asset['default_width_mm'] if width_mm is None else width_mm)
    if not math.isfinite(width) or not 6 <= width <= 300:
        raise DocumentError('Clip-art width must be 6–300 mm')
    item={'id':fresh_id(), 'type':'clipart', 'artwork_id':artwork_id,
            'width_mm':width, 'flip':flip,
            'x_align':0.5, 'y_align':0.5, 'x_offset_mm':0.0, 'stage':default_stage(asset)}
    if embedded is not None: item['asset_snapshot']=snapshot_artwork(artwork_id,embedded)
    return item


def validate_clipart(item: dict) -> None:
    if "fixed_size" in item and item["fixed_size"] is not True:
        raise DocumentError("Invalid artwork size policy")
    ident=item.get('artwork_id')
    if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,120}',ident):
        raise DocumentError('Invalid artwork identifier')
    if 'asset_snapshot' in item:
        validate_asset_snapshot(ident,item['asset_snapshot'])
    elif ident not in artwork_catalog():
        raise DocumentError('Document references missing clip art')
    width = item.get('width_mm')
    if type(width) not in (int, float) or not math.isfinite(width) or not 6 <= width <= 300:
        raise DocumentError('Invalid clip-art width')
    if item.get('flip') not in ('auto', 'normal', 'mirror'):
        raise DocumentError('Invalid clip-art flip mode')
    for prop in ('x_align', 'y_align'):
        value = item.get(prop)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise DocumentError('Invalid clip-art alignment: '+prop)
    xoff = item.get('x_offset_mm')
    if type(xoff) not in (int, float) or not math.isfinite(xoff) or not -2000 <= xoff <= 2000:
        raise DocumentError('Invalid clip-art horizontal offset')



# Portable user images are stored directly inside the document. An import is
# normalized to PNG by the browser; no OS path, blob URL, or remote resource is
# retained. Bound the byte count to prevent accidental multi-gigabyte saves.
MAX_IMAGE_BYTES = 8 * 1024 * 1024

def asset_for(item: dict) -> dict:
    """Embedded resource geometry takes precedence over mutable catalogue."""
    return item["asset_snapshot"] if "asset_snapshot" in item else artwork_catalog()[item["artwork_id"]]


def asset_mask(item: dict):
    """Canonical occupied body for layout; do not mutate saved alpha masks."""
    from .silhouette import occupied_body_mask, _profiles
    if item.get("type")=="clipart":
        raw = (item["asset_snapshot"]["mask"] if "asset_snapshot" in item
               else _profiles()[item["artwork_id"]]["mask"])
    else:
        raw = item.get("mask")
    return occupied_body_mask(raw) if raw is not None else None


@lru_cache(maxsize=16)
def _validate_snapshot_png(data_url, pixel_width, pixel_height, digest, mask):
    validate_image({"name":"Embedded artwork","data_url":data_url,"pixel_width":pixel_width,
        "pixel_height":pixel_height,"mask":mask,"width_mm":20,"flip":"normal"})
    binary=base64.b64decode(data_url.split(",",1)[1],validate=True)
    if hashlib.sha256(binary).hexdigest()!=digest:
        raise DocumentError("Embedded artwork checksum mismatch")


def validate_asset_snapshot(ident, snapshot):
    fields={"id","name","default_width_mm","default_height_mm","native_facing",
            "source_sha256","sha256","data_url","pixel_width","pixel_height","mask"}
    if not isinstance(snapshot,dict) or set(snapshot)!=fields or snapshot["id"]!=ident:
        raise DocumentError("Invalid embedded artwork record")
    if not isinstance(snapshot["name"],str) or not 1<=len(snapshot["name"])<=120:
        raise DocumentError("Invalid embedded artwork name")
    for key in ("default_width_mm","default_height_mm"):
        n=snapshot[key]
        if type(n) not in (int,float) or not math.isfinite(n) or not 0<n<=2000:
            raise DocumentError("Invalid embedded artwork dimensions")
    if snapshot["native_facing"] not in ("left","right","neutral"):
        raise DocumentError("Invalid embedded artwork direction")
    for key in ("source_sha256","sha256"):
        if not isinstance(snapshot[key],str) or not re.fullmatch(r"[a-f0-9]{64}",snapshot[key]):
            raise DocumentError("Invalid embedded artwork checksum")
    if (not isinstance(snapshot["data_url"],str) or not isinstance(snapshot["mask"],str)
            or type(snapshot["pixel_width"]) is not int or type(snapshot["pixel_height"]) is not int):
        raise DocumentError("Invalid embedded artwork image")
    _validate_snapshot_png(snapshot["data_url"],snapshot["pixel_width"],
                           snapshot["pixel_height"],snapshot["sha256"],snapshot["mask"])


def snapshot_artwork(ident, embedded):
    from .silhouette import _profiles
    asset=artwork_catalog().get(ident)
    if asset is None or not isinstance(embedded,dict):
        raise DocumentError("Missing installed artwork for embedding")
    if set(embedded)!={"data_url","pixel_width","pixel_height","source_sha256","sha256"}:
        raise DocumentError("Invalid artwork embedding request")
    if embedded["source_sha256"]!=asset["sha256"]:
        raise DocumentError("Artwork source changed before embedding")
    snapshot={k:asset[k] for k in ("id","name","default_width_mm","default_height_mm","native_facing")}
    snapshot.update(embedded,mask=_profiles()[ident]["mask"])
    validate_asset_snapshot(ident,snapshot)
    return snapshot


def portable_document(document, resources):
    """Upgrade unsnapshotted artwork in an isolated export copy, recursively."""
    assert_document(document)
    if not isinstance(resources,dict):
        raise DocumentError("Invalid artwork resources")
    copy=deepcopy(document)
    snapshots={}
    def visit(items):
        for obj in items:
            if obj["type"]=="clipart" and "asset_snapshot" not in obj:
                ident=obj["artwork_id"]
                if ident not in snapshots:
                    snapshots[ident]=snapshot_artwork(ident,resources.get(ident))
                obj["asset_snapshot"]=deepcopy(snapshots[ident])
            elif obj["type"] in ("register","cartouche"):
                visit(obj["items"])
            elif obj["type"]=="table":
                for row in obj["rows"]:
                    for cell in row:
                        if cell.get("mode")=="text":visit(cell["items"])
    visit(copy["items"])
    assert_document(copy)
    return copy


def image(data_url: str, pixel_width: int, pixel_height: int,
          width_mm: float = 65.0, name: str = 'Imported image', mask: str | None = None) -> dict:
    obj = {'id':fresh_id(), 'type':'image', 'data_url':data_url,
           'pixel_width':pixel_width, 'pixel_height':pixel_height,
           'mask':mask, 'name':name,
           'width_mm':width_mm, 'flip':'auto',
           'x_align':0.5,'y_align':0.5,'x_offset_mm':0.0}
    validate_image(obj)
    return obj

def validate_image(obj: dict) -> None:
    if "fixed_size" in obj and obj["fixed_size"] is not True:
        raise DocumentError("Invalid artwork size policy")
    name=obj.get('name')
    if not isinstance(name,str) or not (1 <= len(name) <= 120) or any(ord(c)<32 for c in name):
        raise DocumentError('Invalid imported-image label')
    w,h=obj.get('pixel_width'),obj.get('pixel_height')
    if type(w) is not int or type(h) is not int or not (1<=w<=4096 and 1<=h<=4096 and w*h<=5_000_000):
        raise DocumentError('Invalid imported-image dimensions')
    data=obj.get('data_url')
    if not isinstance(data,str) or not data.startswith('data:image/png;base64,') or len(data)>11_200_000:
        raise DocumentError('User images must contain bounded embedded PNG data')
    encoded=data[len('data:image/png;base64,'):]
    try:
        binary=base64.b64decode(encoded,validate=True)
    except (ValueError,base64.binascii.Error):
        raise DocumentError('Invalid image encoding') from None
    if len(binary)>MAX_IMAGE_BYTES or len(binary)<24 or binary[:8]!=b'\x89PNG\r\n\x1a\n':
        raise DocumentError('Invalid image PNG data')
    if (int.from_bytes(binary[16:20],'big'),int.from_bytes(binary[20:24],'big'))!=(w,h):
        raise DocumentError('Image PNG dimensions disagree with object')
    # One canonical image format: 2D alpha mask is required.
    from .silhouette import validate_mask
    if not validate_mask(obj.get('mask')):
        raise DocumentError('Invalid imported image 2D silhouette mask')
    # All page placement values share the same semantics as existing artwork.
    width=obj.get('width_mm')
    if type(width) not in (int,float) or not math.isfinite(width) or not 6<=width<=300:
        raise DocumentError('Invalid image width')
    if obj.get('flip') not in ('auto','normal','mirror'):
        raise DocumentError('Invalid image orientation')
    for prop in ('x_align','y_align'):
        value=obj.get(prop,0.5)
        if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:
            raise DocumentError('Invalid image alignment')
    offset=obj.get('x_offset_mm',0.0)
    if type(offset) not in (int,float) or not math.isfinite(offset) or not -2000<=offset<=2000:
        raise DocumentError('Invalid image horizontal float')


def fresh_id() -> str:
    return uuid4().hex


def validate_signs(signs: Any) -> list[str]:
    if not isinstance(signs, list) or not signs:
        raise DocumentError("A complete word requires one or more signs")
    if len(signs) > 256:
        raise DocumentError("Word exceeds the 256-sign safety limit")
    for sign in signs:
        if not isinstance(sign, str) or len(sign) != 1:
            raise DocumentError("Every sign must be exactly one Unicode codepoint")
        cp = ord(sign)
        if not (0x13000 <= cp <= 0x1342F):
            raise DocumentError("Use Egyptian hieroglyph Unicode signs, not transliteration")
    return signs.copy()


def valid_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise DocumentError("Document name cannot be empty")
    clean = name.strip()
    if len(clean) > 120 or any(ord(c) < 32 for c in clean):
        raise DocumentError("Document name exceeds limits or contains control characters")
    return clean


def new_document(name: str = "Untitled", direction: str = "rtl",
                 surface: str = "A4", font_size_pt: float = 10.0) -> dict:
    if direction not in ("ltr", "rtl") or surface not in (*SURFACES, "papyrus"):
        raise DocumentError("Unsupported writing direction or writing surface")
    if not 6 <= float(font_size_pt) <= 72:
        raise DocumentError("Font size must be 6–72 pt")
    return {
        "schema": 1, "id": fresh_id(), "revision": 0, "name": valid_name(name),
        "direction": direction, "surface": surface, "font_size_pt": float(font_size_pt),
        "papyrus_height_mm": DEFAULT_PAPYRUS_HEIGHT_MM, "margins_mm": DEFAULT_MARGINS_MM.copy(), "items": []
    }


def word(signs: list[str], color: str = "#192433", bold: bool = False,
         lexicon_ref: str | None = None) -> dict:
    glyphs=validate_signs(signs)
    return {
        "id": fresh_id(), "type": "word", "signs":glyphs,
        "symbol_ids":[fresh_id() for _ in glyphs],
        "color": color, "bold": bool(bold), "lexicon_ref": lexicon_ref
    }


def symbol_ids_for_word(obj: dict) -> list[str]:
    """Every word owns persistent IDs for all its glyphs."""
    return list(obj['symbol_ids'])


def reconcile_symbol_ids(existing: dict, signs: list[str]) -> list[str]:
    """Preserve unchanged glyphs across word edits; identify new glyphs."""
    glyphs=validate_signs(signs)
    results=[fresh_id() for _ in glyphs]
    identities=symbol_ids_for_word(existing)
    for a,b,length in SequenceMatcher(a=existing['signs'],b=glyphs,
                                       autojunk=False).get_matching_blocks():
        results[b:b+length]=identities[a:a+length]
    return results


def validate_nested_position(obj: dict) -> None:
    """Layout preferences only; document objects never contain page coordinates.

    Relative alignment is stable when
    the paper size or global typography changes.
    """
    offset = obj.get('x_offset_mm', 0.0)
    if type(offset) not in (int, float) or not math.isfinite(offset) or not -2000 <= offset <= 2000:
        raise DocumentError('Nested-object horizontal float must be −2000–2000 mm')
    for name in ('x_align', 'y_align'):
        value = obj.get(name, 0.0)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise DocumentError('Invalid nested-object alignment: ' + name)


def cartouche(orientation: str = 'vertical', words: list[list[str]] | None = None) -> dict:
    if orientation not in ('vertical','horizontal'):
        raise DocumentError('Invalid cartouche orientation')
    words=words or []
    if len(words)>MAX_CARTOUCHE_WORDS:
        raise DocumentError('Too many cartouche words')
    obj={'id':fresh_id(),'type':'cartouche','orientation':orientation,
         'items':[word(validate_signs(s)) for s in words],
         'x_align':0.0,'y_align':0.0,'x_offset_mm':0.0}
    validate_cartouche(obj)
    validate_nested_position(obj)
    return obj


def validate_cartouche_word(item: dict) -> None:
    if item.get('type')!='word':raise DocumentError('Cartouches accept whole words only')
    validate_word_record(item)


def replace_nested_word(existing: dict | None, signs: list[str]) -> dict:
    """Keep stable IDs and visual styles, never stale lexical identity."""
    glyphs=validate_signs(signs)
    if existing is None:
        return word(glyphs)
    new_ids=reconcile_symbol_ids(existing,glyphs)
    return {**existing, 'signs':glyphs,
            'symbol_ids':new_ids,
            'lexicon_ref':existing.get('lexicon_ref') if existing['signs']==glyphs else None}


def validate_word_record(obj: dict) -> None:
    """Validate imported word styles as rigorously as native Unicode."""
    validate_signs(obj.get('signs'))
    color=obj.get('color')
    if not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?',color):
        raise DocumentError('Invalid word color')
    if type(obj.get('bold')) is not bool:
        raise DocumentError('Word bold must be a boolean')
    if 'heading' in obj and obj['heading'] != 'rubric':
        raise DocumentError('Invalid historical heading role')
    ref=obj.get('lexicon_ref')
    if ref is not None and (not isinstance(ref,str) or len(ref)>512):
        raise DocumentError('Invalid word reference')
    atoms=obj.get('symbol_ids')
    if not isinstance(atoms,list) or len(atoms)!=len(obj['signs']):
        raise DocumentError('Every symbol must have one persistent ID')
    if len(set(atoms))!=len(atoms) or any(
            not isinstance(uid,str) or not uid or len(uid)>128 for uid in atoms):
        raise DocumentError('Invalid symbol identity')


def validate_relations(items: list[dict], relations: list) -> None:
    """Scope-local stable links. Source depends on target, not vice versa."""
    if not isinstance(relations, list) or len(relations) > MAX_ATOMIC_OBJECTS:
        raise DocumentError("Invalid semantic relationships")
    if not relations:
        return
    by_id = {item["id"]: item for item in items}
    edges = {}
    seen = set()
    for relation in relations:
        required = {"source_id", "target_id", "kind", "anchor"}
        if (not isinstance(relation, dict) or not required <= set(relation)
                or set(relation)-required-{"pending","flow"}
                or ("pending" in relation and relation["pending"] is not True)
                or ("flow" in relation and type(relation["flow"]) is not bool)):
            raise DocumentError("Invalid semantic relationship record")
        source, target = relation["source_id"], relation["target_id"]
        if not isinstance(source, str) or not isinstance(target, str) or source == target or source not in by_id or target not in by_id:
            raise DocumentError("Relationship endpoints must be distinct objects in the same scope")
        kind = relation["kind"]
        source_stage=by_id[source].get("stage")
        if source_stage and source_stage["alignment"]!="free":
            raise DocumentError("Linked members use relative anchors; set independent alignment to Free first")
        if kind not in ("label", "speech", "describes", "attached", "contained"):
            raise DocumentError("Invalid relationship kind")
        if (relation.get("pending") or "flow" in relation) and kind not in ("label", "speech", "describes"):
            raise DocumentError("Only text relationships can await adjustment")
        if kind in ("label", "speech", "describes"):
            if by_id[source]["type"] != "word" or by_id[target]["type"] not in ("clipart", "image", "register"):
                raise DocumentError("Linked text requires a word and an artistic target")
        elif by_id[source]["type"] not in ("clipart", "image", "register") or by_id[target]["type"] not in ("clipart", "image", "register"):
            raise DocumentError("Composition links require graphical objects")
        anchor = relation["anchor"]
        if (not isinstance(anchor, dict) or set(anchor) != {"x", "y"}
                or any(type(v) not in (int, float) or not math.isfinite(v)
                       or (kind in ("attached", "contained") and not -2 <= v <= 3)
                       or abs(v) > MAX_ATOMIC_OBJECTS
                       for v in anchor.values())):
            raise DocumentError("Invalid relative relationship anchor")
        key = (source, target, kind)
        if key in seen:
            raise DocumentError("Duplicate semantic relationship")
        seen.add(key)
        # One geometric owner per object: no ambiguous competing transforms.
        if source in edges:
            raise DocumentError("An object may have only one geometric owner")
        edges[source] = target
    # Linear-time iterative cycle detection, including very long chains.
    done = set()
    for start in edges:
        chain = set()
        current = start
        while current in edges and current not in done:
            if current in chain:
                raise DocumentError("Cyclic semantic relationship")
            chain.add(current)
            current = edges[current]
        done.update(chain)


def register(height_mm: float = 100.0, width_mm: float = 0.0,
             direction: str = "rtl", items: list | None = None,
             style_profile: dict | None = None, font_size_pt: float = 10.0,
             border: bool = False, fixed_width: bool = False) -> dict:
    """Independent writing field; new bounded fields have an explicit fixed width."""
    obj = {"id":fresh_id(), "type":"register", "height_mm":height_mm,
           "width_mm":width_mm, "direction":direction, "font_size_pt":font_size_pt,
           "style_profile":deepcopy(default_style_profile() if style_profile is None else style_profile),
           "border":border, "items":deepcopy(items if items is not None else []),
           "relations":[], "x_align":0.0, "y_align":0.0, "x_offset_mm":0.0}
    if type(fixed_width) is not bool:
        raise DocumentError("Invalid register width policy")
    if fixed_width:
        obj["fixed_width"] = True
    validate_register(obj)
    return obj


def validate_register(obj: dict) -> None:
    for key, low, high in (("height_mm",20,2000), ("width_mm",0,20000), ("font_size_pt",6,72)):
        value = obj.get(key)
        if type(value) not in (int,float) or not math.isfinite(value) or not low <= value <= high:
            raise DocumentError("Invalid register " + key)
    if obj.get("direction") not in ("rtl","ltr") or type(obj.get("border")) is not bool:
        raise DocumentError("Invalid register direction or border")
    if "fixed_width" in obj and obj["fixed_width"] is not True:
        raise DocumentError("Invalid register width policy")
    if obj.get("fixed_width") and obj["width_mm"] < 20:
        raise DocumentError("Fixed register width must be at least 20 mm")
    validate_style_profile(obj.get("style_profile"))
    if not isinstance(obj.get("items"),list) or not isinstance(obj.get("relations"),list):
        raise DocumentError("Invalid register content")
    validate_nested_position(obj)


def register_document(obj: dict) -> dict:
    """Derive a child document using the same grid and compositor as its parent."""
    height = obj["height_mm"]
    margin = min(80.0, height / obj["style_profile"]["grid_rows"])
    # Root document minimum height remains 80 mm. Child documents may be smaller.
    return {"schema":1,"id":obj["id"],"revision":0,"name":"Register",
            "surface":"papyrus","direction":obj["direction"],"font_size_pt":obj["font_size_pt"],
            "papyrus_height_mm":height,"margins_mm":{k:margin for k in DEFAULT_MARGINS_MM},
            "style_profile":obj["style_profile"],"items":obj["items"],
            "relations":obj["relations"],
            **({"_register_width_limit_mm":obj["width_mm"]} if obj.get("fixed_width") else {})}


def assert_document(doc: dict, *, register_projection: bool = False) -> None:
    if not isinstance(doc,dict):raise DocumentError('Invalid document payload')
    if not isinstance(doc.get('id'),str) or not doc['id'] or len(doc['id'])>128:
        raise DocumentError('Invalid document ID')
    if type(doc.get('revision')) is not int or doc['revision']<0:
        raise DocumentError('Invalid document revision')
    if doc.get('surface') not in (*SURFACES,'papyrus'):
        raise DocumentError('Invalid document surface')
    size=doc.get('font_size_pt')
    if type(size) not in (int,float) or not math.isfinite(size) or not 6<=size<=72:
        raise DocumentError('Invalid font size')
    height=doc.get('papyrus_height_mm')
    if type(height) not in (int,float) or not math.isfinite(height) or not (20 if register_projection else 80)<=height<=2000:
        raise DocumentError('Invalid papyrus height')
    if doc.get("schema") != 1 or doc.get("direction") not in ("rtl", "ltr"):
        raise DocumentError("Invalid document schema")
    valid_name(doc.get("name"))
    validated_margins(doc)
    if doc.get("style_profile") is not None:
        try:
            validate_style_profile(doc["style_profile"])
        except ValueError as exc:
            raise DocumentError(str(exc)) from exc
    ids: set[str] = set()
    def check_stream(items: list, depth: int = 0, available_height: float | None = None) -> None:
        if depth > MAX_REGISTER_DEPTH:
            raise DocumentError("Register nesting limit exceeded")
        if not isinstance(items, list):
            raise DocumentError("Document stream must be an array")
        for obj in items:
            if not isinstance(obj, dict) or obj.get("type") not in SUPPORTED:
                raise DocumentError("Unknown document object")
            oid = obj.get("id")
            if not isinstance(oid, str) or not oid or len(oid)>128 or oid in ids:
                raise DocumentError("Document objects need unique nonempty persistent IDs")
            ids.add(oid)
            if obj["type"] == "word":
                validate_word_record(obj)
                for symbol_id in symbol_ids_for_word(obj):
                    if symbol_id in ids:raise DocumentError('Duplicate symbol ID')
                    ids.add(symbol_id)
            elif obj["type"] == "clipart":
                validate_clipart(obj)
                if "stage" in obj: validate_stage(obj["stage"])
            elif obj["type"] == "image":
                validate_image(obj)
                if "stage" in obj: validate_stage(obj["stage"])
            elif obj["type"] == "register":
                validate_register(obj)
                if available_height is not None and obj["height_mm"] > available_height + 1e-8:
                    raise DocumentError("Register exceeds its parent writing height")
                local_margin=min(80.0,obj["height_mm"]/obj["style_profile"]["grid_rows"])
                check_stream(obj["items"], depth+1, obj["height_mm"]-2*local_margin)
                validate_relations(obj["items"], obj["relations"])
            elif obj["type"] == "cartouche":
                validate_cartouche(obj, validate_cartouche_word)
                validate_nested_position(obj)
                check_stream(obj['items'], depth+1)
            elif obj["type"] == "table":
                validate_table(obj, lambda children: check_stream(children, depth+1))
                validate_nested_position(obj)
                for row in obj['rows']:
                    for entry in row:
                        if entry['id'] in ids:
                            raise DocumentError('Duplicate table cell identifier')
                        ids.add(entry['id'])
    margins=validated_margins(doc)
    physical_height=doc["papyrus_height_mm"] if doc["surface"]=="papyrus" else SURFACES[doc["surface"]][1]
    check_stream(doc.get("items"),available_height=physical_height-margins["top"]-margins["bottom"])
    validate_relations(doc["items"], [] if doc.get("relations") is None else doc["relations"])


def _locate(items: list[dict], obj_id: str) -> int:
    return next((i for i, item in enumerate(items) if item["id"] == obj_id), -1)


def _copy_object_with_new_ids(obj: dict) -> dict:
    """Duplicate a clipboard object and any nested content without reusing identities."""
    item = deepcopy(obj)
    id_map = {}
    def replace_ids(value: Any) -> None:
        if isinstance(value, list):
            for child in value: replace_ids(child)
        elif isinstance(value, dict):
            if value.get("type") in SUPPORTED or value.get('mode') in ('text','formula'):
                old_id = value.get("id")
                value["id"] = fresh_id()
                if isinstance(old_id,str): id_map[old_id] = value["id"]
            if value.get('type')=='word':
                value['symbol_ids']=[fresh_id() for _ in value['signs']]
            for child in value.values(): replace_ids(child)
    replace_ids(item)
    def remap_links(value):
        if isinstance(value,list):
            for child in value: remap_links(child)
        elif isinstance(value,dict):
            if value.get("type") == "register":
                for relation in value["relations"]:
                    relation["source_id"] = id_map[relation["source_id"]]
                    relation["target_id"] = id_map[relation["target_id"]]
            for child in value.values(): remap_links(child)
    remap_links(item)
    return item


def transaction(document: dict, action: dict, *, register_projection: bool = False) -> dict:
    """Apply one atomic edit to an isolated copy; never mutate the input.

    The caller provides base_revision to prevent stale UI transactions. Items
    retain stable IDs when edited/moved; their numeric indices may change.
    """
    assert_document(document, register_projection=register_projection)
    base = action.get("base_revision", document["revision"])
    if base != document["revision"]:
        raise RevisionConflict(f"Expected revision {base}; current {document['revision']}")
    op = action.get("op")
    result = document.copy()
    items = document["items"].copy()
    result["items"] = items
    if op == 'edit_register':
        path=action.get('path')
        command=action.get('command')
        if (not isinstance(path,list) or not 1<=len(path)<=MAX_REGISTER_DEPTH
                or any(not isinstance(i,str) for i in path) or path[0]!=action.get('id')
                or not isinstance(command,dict)):
            raise DocumentError('Invalid register edit path')
        allowed={'insert_word','replace_signs','set_word_style','set_styles','delete','move',
                 'insert_register','replace_register','wrap_register','insert_existing','splice',
                 'insert_clipart','insert_image','set_clipart','set_image','set_nested_position',
                 'set_stage','adjust_scene','set_document','resolve_linked_text','adjust_pending_links',
                 'insert_table','replace_table','set_table_spec','set_table_cell','set_table_width',
                 'table_insert_row','table_delete_row','table_insert_column','table_delete_column',
                 'insert_cartouche','replace_cartouche','set_cartouche_words','set_cartouche_orientation'}
        if command.get('op') not in allowed or 'base_revision' in command:
            raise DocumentError('Unsupported local register command')
        if command['op']=='set_document' and set(command)-{'op','relations','direction','style_profile','font_size_pt'}:
            raise DocumentError('Edit register geometry through its parent')
        def edit_branch(stream, depth):
            index=_locate(stream,path[depth])
            if index<0 or stream[index]['type']!='register':
                raise DocumentError('Register path no longer exists')
            node=stream[index].copy()
            if depth+1<len(path):
                node['items']=stream[index]['items'].copy()
                edit_branch(node['items'],depth+1)
            else:
                changed=transaction(register_document(node),command,register_projection=True)
                for key in ('items','relations','direction','font_size_pt','style_profile'):
                    node[key]=changed[key]
            stream[index]=node
        edit_branch(items,0)
    elif op == "splice":
        # A single atomic replacement of a contiguous logical selection.
        # Clipboard imports get fresh IDs; history replay restores exact IDs.
        index = action.get("index")
        delete_count = action.get("delete_count")
        replacements = action.get("objects", [])
        if (not isinstance(index, int) or not isinstance(delete_count, int)
                or index < 0 or delete_count < 0 or index + delete_count > len(items)
                or not isinstance(replacements, list) or len(replacements) > MAX_ATOMIC_OBJECTS):
            raise DocumentError("Invalid range replacement")
        prepared = [_copy_object_with_new_ids(obj) if action.get("fresh_ids", True)
                    else deepcopy(obj) for obj in replacements]
        removed_ids = {obj["id"] for obj in items[index:index + delete_count]}
        removed_ids.difference_update(obj["id"] for obj in prepared)
        items[index:index + delete_count] = prepared
        # A link is not ownership. Removing an endpoint detaches surviving
        # objects, while a removed register takes its own contents with it.
        if "relations" in action:
            # History replays the exact relation snapshot atomically.
            result["relations"] = deepcopy(action["relations"])
        elif removed_ids and document.get("relations"):
            result["relations"] = [r for r in document["relations"]
                                   if r["source_id"] not in removed_ids
                                   and r["target_id"] not in removed_ids]
    elif op == "set_stage":
        idx=_locate(items,action.get("id",""))
        if idx<0 or items[idx]["type"] not in ("clipart","image"):
            raise DocumentError("Select artwork to edit stage properties")
        updated=items[idx].copy()
        stage=deepcopy(action.get("stage"))
        validate_stage(stage)
        updated["stage"]=stage
        items[idx]=updated
        if "reference_units" in action:
            items[idx:idx+1]=adjust_items(result,idx,1,action["reference_units"])
    elif op == "adjust_scene":
        index,count=action.get("index"),action.get("count")
        if type(index) is not int or type(count) is not int or count<1 or index<0 or index+count>len(items):
            raise DocumentError("Invalid scene selection")
        if count==1 and items[index]["type"]=="register":
            obj=deepcopy(items[index])
            local=register_document(obj)
            obj["items"]=adjust_items(local,0,len(local["items"]),action.get("reference_units"))
            items[index]=obj
        else:
            items[index:index+count]=adjust_items(document,index,count,action.get("reference_units"))
    elif op == "insert_register":
        index=action.get("index",len(items))
        if type(index) is not int or not 0<=index<=len(items):
            raise DocumentError("Invalid register insertion index")
        items.insert(index,register(action.get("height_mm",100),action.get("width_mm",0),
                      action.get("direction",document["direction"]),[],
                      action.get("style_profile",document.get("style_profile")),
                      action.get("font_size_pt",document["font_size_pt"]),action.get("border",False),
                      action.get("fixed_width",False)))
    elif op == "append_register_word":
        idx=_locate(items,action.get("id",""))
        if idx<0 or items[idx]["type"]!="register":
            raise DocumentError("Selected register not found")
        obj=deepcopy(items[idx])
        obj["items"].append(word(action["signs"],lexicon_ref=action.get("lexicon_ref")))
        items[idx]=obj
    elif op == "wrap_register":
        index, count = action.get("index"), action.get("count")
        if (type(index) is not int or type(count) is not int or count < 1
                or index < 0 or index+count > len(items)):
            raise DocumentError("Invalid register selection")
        selected = items[index:index+count]
        chosen = {item["id"] for item in selected}
        if any(r["source_id"] in chosen or r["target_id"] in chosen
               for r in document.get("relations") or []):
            raise DocumentError("Remove or transfer existing scope links before wrapping")
        height = action.get("height_mm",100)
        if type(height) not in (int,float) or not math.isfinite(height) or not 20 <= height <= 2000:
            raise DocumentError("Invalid register height_mm")
        # A wrapped register must contain its child registers including its own
        # two grid margins. The stream validator still checks the parent's room.
        profile = action.get("style_profile",document.get("style_profile"))
        profile = default_style_profile() if profile is None else profile
        validate_style_profile(profile)
        rows = profile["grid_rows"]
        child_height = max((item["height_mm"] for item in selected
                            if item["type"] == "register"), default=0)
        if child_height:
            height = max(height, child_height / (1 - 2 / rows))
        obj = register(height,action.get("width_mm",0),
                       action.get("direction",document["direction"]),selected,
                       action.get("style_profile",document.get("style_profile")),
                       action.get("font_size_pt",document["font_size_pt"]),
                       action.get("border",False))
        items[index:index+count] = [obj]
    elif op == "replace_register":
        idx = _locate(items,action.get("id",""))
        obj = deepcopy(action.get("object"))
        if (idx < 0 or items[idx]["type"] != "register" or not isinstance(obj,dict)
                or obj.get("id") != action.get("id") or obj.get("type") != "register"):
            raise DocumentError("Invalid register replacement")
        validate_register(obj)
        items[idx] = obj
    elif op == "set_styles":
        changes = action.get("styles")
        if not isinstance(changes, list) or not changes:
            raise DocumentError("Expected nonempty style changes")
        by_id = {}
        for change in changes:
            if not isinstance(change, dict) or change.get("id") in by_id:
                raise DocumentError("Invalid style change")
            by_id[change.get("id")] = change
        existing = {item["id"]: i for i, item in enumerate(items) if item["type"] == "word"}
        if any(ident not in existing for ident in by_id):
            raise DocumentError("Style selection contains a missing word")
        for ident, change in by_id.items():
            idx = existing[ident]
            updated = items[idx].copy()
            if "color" in change:
                value = change["color"]
                if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?',value):
                    raise DocumentError("Invalid color")
                updated["color"] = value
            if "bold" in change:
                updated["bold"] = bool(change["bold"])
            if "heading" in change:
                role = change["heading"]
                if role is None:
                    updated.pop("heading", None)
                elif role in heading_types(document.get("style_profile")):
                    updated["heading"] = role
                else:
                    raise DocumentError("Heading is not supported by this document style")
            items[idx] = updated
    elif op == "insert_existing":
        index = action.get("index", len(items))
        if not isinstance(index, int) or not 0 <= index <= len(items):
            raise DocumentError("Invalid insertion index")
        obj = deepcopy(action.get("object"))
        if not isinstance(obj, dict) or obj.get("type") not in SUPPORTED:
            raise DocumentError("Invalid existing document object")
        if any(item.get("id") == obj.get("id") for item in items):
            raise DocumentError("Duplicate document object ID")
        items.insert(index, obj)
    elif op == 'insert_image':
        index = action.get('index', len(items))
        if type(index) is not int or not 0<=index<=len(items):
            raise DocumentError('Invalid imported-image insertion index')
        obj=image(action['data_url'],action['pixel_width'],
                  action['pixel_height'],action.get('width_mm',65.0),
                  action.get('name','Imported image'),action.get('mask'))
        if action.get('fixed_size') is True:
            from .layout import fit_initial_artwork
            obj=fit_initial_artwork(obj,document,register_projection=register_projection)
        items.insert(index,obj)
    elif op == 'replace_table':
        idx=_locate(items,action.get('id',''))
        obj=deepcopy(action.get('object'))
        if idx<0 or items[idx]['type']!='table' or not isinstance(obj,dict) or obj.get('id')!=action.get('id') or obj.get('type')!='table':
            raise DocumentError('Invalid table replacement')
        validate_table(obj)
        items[idx]=obj
    elif op == 'insert_cartouche':
        index=action.get('index',len(items))
        if type(index) is not int or not 0<=index<=len(items):
            raise DocumentError('Invalid cartouche insertion index')
        items.insert(index,cartouche(action.get('orientation','vertical'),action.get('words',[])))
    elif op == 'replace_cartouche':
        idx=_locate(items,action.get('id',''))
        obj=deepcopy(action.get('object'))
        if idx<0 or items[idx]['type']!='cartouche' or not isinstance(obj,dict) or obj.get('id')!=action.get('id'):
            raise DocumentError('Invalid cartouche replacement')
        validate_cartouche(obj,validate_cartouche_word)
        items[idx]=obj
    elif op in ('set_cartouche_orientation','set_cartouche_words'):
        idx=_locate(items,action.get('id',''))
        if idx<0 or items[idx]['type']!='cartouche':
            raise DocumentError('Selected cartouche not found')
        obj=deepcopy(items[idx])
        if op=='set_cartouche_orientation':
            obj['orientation']=action.get('orientation')
        else:
            requested=action.get('words')
            if not isinstance(requested,list) or len(requested)>MAX_CARTOUCHE_WORDS:
                raise DocumentError('Invalid cartouche word list')
            previous=obj['items']
            obj['items']=[replace_nested_word(previous[j] if j<len(previous) else None,signs)
                for j,signs in enumerate(requested)]
        validate_cartouche(obj,validate_cartouche_word)
        items[idx]=obj
    elif op == 'insert_table':
        index = action.get('index',len(items))
        if type(index) is not int or not 0<=index<=len(items):
            raise DocumentError('Invalid table insertion index')
        items.insert(index,table(action.get('rows',2),action.get('columns',2),action.get('width_mm')))
    elif op == 'set_table_spec':
        # One atomic structure/style edit instead of N asynchronous row and
        # column transactions. Reuse every cell in the overlapping rectangle
        # to preserve nested content and stable cell/word IDs.
        idx=_locate(items,action.get('id',''))
        if idx<0 or items[idx]['type']!='table':
            raise DocumentError('Selected table not found')
        rows_count=action.get('rows')
        columns_count=action.get('columns')
        if (type(rows_count) is not int or type(columns_count) is not int
                or not 1<=rows_count<=MAX_ROWS or not 1<=columns_count<=MAX_COLS):
            raise DocumentError('Table must have 1–24 rows and 1–12 columns')
        obj=deepcopy(items[idx])
        previous=obj['rows']
        obj['rows']=[
            [previous[r][c] if r<len(previous) and c<len(previous[0]) else cell()
             for c in range(columns_count)]
            for r in range(rows_count)]
        if 'style' in action:obj['style']=deepcopy(action['style'])
        if 'width_mm' in action:obj['width_mm']=action['width_mm']
        validate_table(obj)
        items[idx]=obj
    elif op in ('set_table_cell','table_insert_row','table_delete_row',
                'table_insert_column','table_delete_column','set_table_width'):
        idx=_locate(items,action.get('id',''))
        if idx<0 or items[idx]['type']!='table':
            raise DocumentError('Selected table not found')
        obj=deepcopy(items[idx])
        rows=obj['rows']
        if op=='set_table_cell':
            r,c=action.get('row'),action.get('column')
            previous=cell_at(obj,r,c)
            mode=action.get('mode','text')
            if mode=='text':
                signs=action.get('words',[])
                if not isinstance(signs,list) or len(signs)>128:
                    raise DocumentError('Invalid table cell words')
                prepared=[]
                for i,entry in enumerate(signs):
                    # Keep the visual style and ID, not a mismatched lexicon ref.
                    before=previous.get('items',[])
                    prepared.append(replace_nested_word(before[i] if i<len(before) else None,entry))
                rows[r][c]={'id':previous['id'],'mode':'text','items':prepared}
            elif mode=='formula':
                rows[r][c]={'id':previous['id'],'mode':'formula','formula':action.get('formula')}
            else:raise DocumentError('Unsupported table cell mode')
        elif op=='set_table_width':
            obj['width_mm']=action.get('width_mm')
        elif op in ('table_insert_row','table_delete_row'):
            pos=action.get('index')
            if type(pos) is not int or pos<0 or pos>len(rows):raise DocumentError('Invalid table row')
            if op=='table_insert_row':
                if len(rows)>=MAX_ROWS:raise DocumentError('Table row limit reached')
                rows.insert(pos,[cell() for _ in rows[0]])
            else:
                if len(rows)<=1 or pos>=len(rows):raise DocumentError('Cannot remove final table row')
                rows.pop(pos)
        else:
            pos=action.get('index');columns=len(rows[0])
            if type(pos) is not int or pos<0 or pos>columns:raise DocumentError('Invalid table column')
            if op=='table_insert_column':
                if columns>=MAX_COLS:raise DocumentError('Table column limit reached')
                for row in rows:row.insert(pos,cell())
            else:
                if columns<=1 or pos>=columns:raise DocumentError('Cannot remove final table column')
                for row in rows:row.pop(pos)
        validate_table(obj)
        items[idx]=obj
    elif op in ('set_nested_position', 'relocate_nested'):
        idx=_locate(items, action.get('id',''))
        if idx<0 or items[idx]['type'] not in ('table','cartouche','register'):
            raise DocumentError('Only tables, cartouches and registers have nested positioning')
        changed=items[idx].copy()
        for name in ('x_align','y_align','x_offset_mm'):
            if name in action:changed[name]=action[name]
        validate_nested_position(changed)
        if op=='relocate_nested':
            target=action.get('index',idx)
            if type(target) is not int or not 0<=target<len(items):
                raise DocumentError('Invalid nested-object destination')
            items.pop(idx);items.insert(target,changed)
        else:
            items[idx]=changed
    elif op == 'insert_clipart':
        index = action.get('index', len(items))
        if type(index) is not int or not 0 <= index <= len(items):
            raise DocumentError('Invalid insertion index')
        obj=clipart(action['artwork_id'], action.get('width_mm'), action.get('flip','auto'),action.get('embedded'))
        if action.get('fixed_size') is True:
            from .layout import fit_initial_artwork
            obj=fit_initial_artwork(obj,document,register_projection=register_projection)
        items.insert(index,obj)
    elif op in ('set_clipart','set_image'):
        idx = _locate(items, action.get('id', ''))
        if idx < 0 or items[idx]['type'] != ('image' if op=='set_image' else 'clipart'):
            raise DocumentError('Selected artwork type mismatch')
        updated = items[idx].copy()
        if 'width_mm' in action:
            updated['width_mm'] = action['width_mm']
            if updated.get('stage') and action['width_mm']!=items[idx]['width_mm']:
                updated['stage']={**updated['stage'],'reference_units':None}
        if 'stage' in action:
            if action['stage'] is None: updated.pop('stage',None)
            else:
                validate_stage(action['stage'])
                updated['stage']=deepcopy(action['stage'])
        if 'flip' in action:
            updated['flip'] = action['flip']
        for prop in ('x_align','y_align','x_offset_mm'):
            if prop in action:
                updated[prop] = action[prop]
        (validate_image if op=='set_image' else validate_clipart)(updated)
        items[idx] = updated
    elif op in ('relocate_clipart','relocate_image'):
        idx = _locate(items, action.get('id', ''))
        if idx < 0 or items[idx]['type'] != ('image' if op=='relocate_image' else 'clipart'):
            raise DocumentError('Selected artwork type mismatch')
        target = action.get('index', idx)
        if type(target) is not int or not 0 <= target < len(items):
            raise DocumentError('Invalid destination index')
        updated = items[idx].copy()
        for prop in ('x_align','y_align','x_offset_mm'):
            if prop in action:
                updated[prop] = action[prop]
        (validate_image if op=='relocate_image' else validate_clipart)(updated)
        items.pop(idx)
        items.insert(target, updated)
    elif op == "insert_word":
        index = action.get("index", len(items))
        if not isinstance(index, int) or not 0 <= index <= len(items):
            raise DocumentError("Invalid insertion index")
        items.insert(index, word(action["signs"], action.get("color", "#192433"),
                                 action.get("bold", False), action.get("lexicon_ref")))
    elif op in ("replace_signs", "set_word_style", "delete", "move"):
        idx = _locate(items, action.get("id", ""))
        if idx < 0:
            raise DocumentError("Document object not found")
        if op in ("replace_signs", "set_word_style"):
            items[idx] = items[idx].copy()
        if op == "replace_signs":
            if items[idx]["type"] != "word":
                raise DocumentError("Only word spellings can be replaced")
            glyphs=validate_signs(action["signs"])
            if 'symbol_ids' in action:
                atom_ids=action['symbol_ids']
                if (not isinstance(atom_ids,list) or len(atom_ids)!=len(glyphs)
                        or len(set(atom_ids))!=len(atom_ids) or any(
                            not isinstance(uid,str) or not uid or len(uid)>128 for uid in atom_ids)):
                    raise DocumentError('Invalid replacement symbol identities')
                atom_ids=atom_ids.copy()
            else:
                atom_ids=reconcile_symbol_ids(items[idx],glyphs)
            items[idx]["signs"]=glyphs
            items[idx]["symbol_ids"]=atom_ids
            items[idx]["lexicon_ref"] = action.get("lexicon_ref")
        elif op == "set_word_style":
            if items[idx]["type"] != "word":
                raise DocumentError("Selected object is not a word")
            if "color" in action:
                value = action["color"]
                if not isinstance(value, str) or not (value.startswith("#") and len(value) in (4, 7)):
                    raise DocumentError("Invalid color")
                items[idx]["color"] = value
            if "bold" in action:
                items[idx]["bold"] = bool(action["bold"])
        elif op == "delete":
            removed_id=items[idx]["id"]
            del items[idx]
            if document.get("relations"):
                result["relations"]=[r for r in document["relations"]
                                     if removed_id not in (r["source_id"],r["target_id"])]
        else:
            index = action.get("index")
            if not isinstance(index, int) or not 0 <= index < len(items):
                raise DocumentError("Invalid move target")
            obj = items.pop(idx)
            items.insert(index, obj)
    elif op == "resolve_linked_text":
        from .layout import resolve_linked_text
        result['relations']=resolve_linked_text(document,action.get('id'),register_projection=register_projection)
    elif op == "adjust_pending_links":
        from .layout import adjust_pending_links
        result['relations']=adjust_pending_links(document,register_projection=register_projection)
    elif op == "adjust_document":
        from .layout import adjust_document
        result=adjust_document(document,register_projection=register_projection,
                               flow_ranges=action.get("flow_ranges") is True)
        if result==document:
            return document
    elif op == "restore_adjustment":
        # History replays only changed register records and the root relation
        # list. Stable top-level identities and order are mandatory.
        updates=action.get('updates')
        if not isinstance(updates,list):
            raise DocumentError('Invalid adjustment history patch')
        seen=set()
        for update in updates:
            if not isinstance(update,dict):
                raise DocumentError('Invalid adjustment history entry')
            idx=update.get('index')
            obj=update.get('object')
            if (type(idx) is not int or not 0<=idx<len(items) or idx in seen
                    or not isinstance(obj,dict) or obj.get('type')!='register'
                    or items[idx]['type']!='register' or obj.get('id')!=items[idx]['id']):
                raise DocumentError('Invalid adjustment register identity')
            seen.add(idx)
            items[idx]=deepcopy(obj)
        if 'relations' in action:
            result['relations']=deepcopy(action['relations'])
    elif op == "set_document":
        allowed = ("name", "direction", "font_size_pt", "surface", "papyrus_height_mm", "margins_mm", "style_profile", "relations")
        for key in allowed:
            if key in action:
                result[key] = deepcopy(action[key]) if key in ("style_profile","relations") else action[key]
        result["name"] = valid_name(result["name"])
        if result["direction"] not in ("ltr", "rtl"):
            raise DocumentError("Invalid direction")
        if result["surface"] not in (*SURFACES, "papyrus"):
            raise DocumentError("Invalid surface")
        if not 6 <= float(result["font_size_pt"]) <= 72:
            raise DocumentError("Font size must be 6–72 pt")
        if not (20 if register_projection else 80) <= float(result["papyrus_height_mm"]) <= 2000:
            raise DocumentError("Papyrus height outside allowed range")
        if result['surface'] == 'papyrus':
            # A papyrus has one margin on every side. Convert the current
            # editing choice explicitly before validating the new document.
            raw = result['margins_mm']
            if not isinstance(raw, dict) or set(raw) != set(DEFAULT_MARGINS_MM):
                raise DocumentError('All four page margins are required')
            edge = raw['left']
            # A new height for a profiled papyrus derives its symmetric
            # margin from the baseline writing frame (18 mm at 300 mm).
            # Explicit snapshots are retained for import, undo and redo.
            if (not register_projection and result.get('style_profile') is not None
                    and 'papyrus_height_mm' in action and 'margins_mm' not in action):
                edge = min(80.0, round(float(result['papyrus_height_mm']) * 0.06, 6))
            result['margins_mm'] = {name: edge for name in DEFAULT_MARGINS_MM}
    else:
        raise DocumentError(f"Unknown command: {op}")
    result["revision"] += 1
    assert_document(result, register_projection=register_projection)
    # Geometry preflight is deliberately delegated to the same compositor,
    # never approximated with a competing document-side layout algorithm.
    from .layout import validate_linked_geometry
    validate_linked_geometry(document,result,register_projection=register_projection)
    return result
