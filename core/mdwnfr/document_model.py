"""Build and validate object streams, level scopes and portable documents."""

from __future__ import annotations

import math
from copy import deepcopy

from .cartouches import MAX_CARTOUCHE_WORDS, validate_cartouche
from .document_media import (
    snapshot_artwork,
    validate_clipart,
    validate_image,
)
from .document_types import (
    DEFAULT_MARGINS_MM,
    MAX_ATOMIC_OBJECTS,
    MAX_REGISTER_DEPTH,
    SUPPORTED,
    SURFACES,
    DocumentError,
    fresh_id,
    symbol_ids_for_word,
    valid_name,
    validate_cartouche_word,
    validate_nested_position,
    validate_signs,
    validate_word_record,
    validated_margins,
    word,
)
from .geometry import (
    default_style_profile,
    validate_style_profile,
)
from .stage import validate_stage
from .figures import validate_policy
from .tables import validate_table


def portable_document(document, resources):
    """Upgrade unsnapshotted artwork in an isolated export copy, recursively."""
    assert_document(document)
    if not isinstance(resources, dict):
        raise DocumentError("Invalid artwork resources")
    copy = deepcopy(document)
    snapshots = {}

    def visit(items):
        for obj in items:
            if obj["type"] == "clipart" and "asset_snapshot" not in obj:
                ident = obj["artwork_id"]
                if ident not in snapshots:
                    snapshots[ident] = snapshot_artwork(ident, resources.get(ident))
                obj["asset_snapshot"] = deepcopy(snapshots[ident])
            elif obj["type"] in ("register", "cartouche"):
                visit(obj["items"])
            elif obj["type"] == "table":
                for row in obj["rows"]:
                    for cell in row:
                        if cell.get("mode") == "text":
                            visit(cell["items"])

    visit(copy["items"])
    assert_document(copy)
    return copy


def cartouche(orientation: str = "vertical", words: list[list[str]] | None = None) -> dict:
    if orientation not in ("vertical", "horizontal"):
        raise DocumentError("Invalid cartouche orientation")
    words = words or []
    if len(words) > MAX_CARTOUCHE_WORDS:
        raise DocumentError("Too many cartouche words")
    obj = {
        "id": fresh_id(),
        "type": "cartouche",
        "orientation": orientation,
        "items": [word(validate_signs(s)) for s in words],
        "x_align": 0.0,
        "y_align": 0.0,
        "x_offset_mm": 0.0,
    }
    validate_cartouche(obj)
    validate_nested_position(obj)
    return obj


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
        if (
            not isinstance(relation, dict)
            or not required <= set(relation)
            or set(relation) - required - {"pending", "flow"}
            or ("pending" in relation and relation["pending"] is not True)
            or ("flow" in relation and type(relation["flow"]) is not bool)
        ):
            raise DocumentError("Invalid semantic relationship record")
        source, target = relation["source_id"], relation["target_id"]
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or source == target
            or source not in by_id
            or target not in by_id
        ):
            raise DocumentError("Relationship endpoints must be distinct objects in the same scope")
        kind = relation["kind"]
        source_stage = by_id[source].get("stage")
        if source_stage and source_stage["alignment"] != "free":
            raise DocumentError(
                "Linked members use relative anchors; set independent alignment to Free first"
            )
        if kind not in ("label", "speech", "describes", "attached", "contained"):
            raise DocumentError("Invalid relationship kind")
        if (relation.get("pending") or "flow" in relation) and kind not in (
            "label",
            "speech",
            "describes",
        ):
            raise DocumentError("Only text relationships can await adjustment")
        if kind in ("label", "speech", "describes"):
            if by_id[source]["type"] != "word" or by_id[target]["type"] not in (
                "clipart",
                "image",
                "register",
            ):
                raise DocumentError("Linked text requires a word and an artistic target")
        elif by_id[source]["type"] not in ("clipart", "image", "register") or by_id[target][
            "type"
        ] not in ("clipart", "image", "register"):
            raise DocumentError("Composition links require graphical objects")
        anchor = relation["anchor"]
        if (
            not isinstance(anchor, dict)
            or set(anchor) != {"x", "y"}
            or any(
                type(v) not in (int, float)
                or not math.isfinite(v)
                or (kind in ("attached", "contained") and not -2 <= v <= 3)
                or abs(v) > MAX_ATOMIC_OBJECTS
                for v in anchor.values()
            )
        ):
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


def register(
    height_mm: float = 100.0,
    width_mm: float = 0.0,
    direction: str = "rtl",
    items: list | None = None,
    style_profile: dict | None = None,
    font_size_pt: float = 10.0,
    border: bool = False,
    fixed_width: bool = False,
) -> dict:
    """Independent writing field; new bounded fields have an explicit fixed width."""
    obj = {
        "id": fresh_id(),
        "type": "register",
        "height_mm": height_mm,
        "width_mm": width_mm,
        "direction": direction,
        "font_size_pt": font_size_pt,
        "style_profile": deepcopy(
            default_style_profile() if style_profile is None else style_profile
        ),
        "border": border,
        "items": deepcopy(items if items is not None else []),
        "relations": [],
        "x_align": 0.0,
        "y_align": 0.0,
        "x_offset_mm": 0.0,
    }
    if type(fixed_width) is not bool:
        raise DocumentError("Invalid register width policy")
    if fixed_width:
        obj["fixed_width"] = True
    validate_register(obj)
    return obj


def validate_register(obj: dict) -> None:
    for key, low, high in (
        ("height_mm", 20, 2000),
        ("width_mm", 0, 20000),
        ("font_size_pt", 6, 72),
    ):
        value = obj.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise DocumentError("Invalid register " + key)
    if obj.get("direction") not in ("rtl", "ltr") or type(obj.get("border")) is not bool:
        raise DocumentError("Invalid register direction or border")
    if "fixed_width" in obj and obj["fixed_width"] is not True:
        raise DocumentError("Invalid register width policy")
    if obj.get("fixed_width") and obj["width_mm"] < 20:
        raise DocumentError("Fixed register width must be at least 20 mm")
    validate_style_profile(obj.get("style_profile"))
    if not isinstance(obj.get("items"), list) or not isinstance(obj.get("relations"), list):
        raise DocumentError("Invalid register content")
    validate_nested_position(obj)


def register_document(obj: dict) -> dict:
    """Derive a child document using the same grid and compositor as its parent."""
    height = obj["height_mm"]
    margin = min(80.0, height / obj["style_profile"]["grid_rows"])
    # Root document minimum height remains 80 mm. Child documents may be smaller.
    return {
        "schema": 1,
        "id": obj["id"],
        "revision": 0,
        "name": "Register",
        "surface": "papyrus",
        "direction": obj["direction"],
        "font_size_pt": obj["font_size_pt"],
        "papyrus_height_mm": height,
        "margins_mm": {k: margin for k in DEFAULT_MARGINS_MM},
        "style_profile": obj["style_profile"],
        "items": obj["items"],
        "relations": obj["relations"],
        **({"_register_width_limit_mm": obj["width_mm"]} if obj.get("fixed_width") else {}),
    }


def assert_document(doc: dict, *, register_projection: bool = False) -> None:
    validated_ids(doc, register_projection=register_projection)


def validated_ids(doc: dict, *, register_projection: bool = False) -> set[str]:
    """Check the whole document and retain the identities already seen by validation."""
    if not isinstance(doc, dict):
        raise DocumentError("Invalid document payload")
    if not isinstance(doc.get("id"), str) or not doc["id"] or len(doc["id"]) > 128:
        raise DocumentError("Invalid document ID")
    if type(doc.get("revision")) is not int or doc["revision"] < 0:
        raise DocumentError("Invalid document revision")
    if doc.get("surface") not in (*SURFACES, "papyrus"):
        raise DocumentError("Invalid document surface")
    size = doc.get("font_size_pt")
    if type(size) not in (int, float) or not math.isfinite(size) or not 6 <= size <= 72:
        raise DocumentError("Invalid font size")
    height = doc.get("papyrus_height_mm")
    if (
        type(height) not in (int, float)
        or not math.isfinite(height)
        or not (20 if register_projection else 80) <= height <= 2000
    ):
        raise DocumentError("Invalid papyrus height")
    if doc.get("schema") != 1 or doc.get("direction") not in ("rtl", "ltr"):
        raise DocumentError("Invalid document schema")
    from .name_rules import validate_rules
    validate_rules(doc.get("cartouche_rules"))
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
            if not isinstance(oid, str) or not oid or len(oid) > 128 or oid in ids:
                raise DocumentError("Document objects need unique nonempty persistent IDs")
            ids.add(oid)
            if obj["type"] == "word":
                validate_word_record(obj)
                for symbol_id in symbol_ids_for_word(obj):
                    if symbol_id in ids:
                        raise DocumentError("Duplicate symbol ID")
                    ids.add(symbol_id)
            elif obj["type"] == "clipart":
                validate_clipart(obj)
                if "stage" in obj:
                    validate_stage(obj["stage"])
                    validate_policy(obj)
            elif obj["type"] == "image":
                validate_image(obj)
                if "stage" in obj:
                    validate_stage(obj["stage"])
                    validate_policy(obj)
            elif obj["type"] == "register":
                validate_register(obj)
                if available_height is not None and obj["height_mm"] > available_height + 1e-8:
                    raise DocumentError("Register exceeds its parent writing height")
                local_margin = min(80.0, obj["height_mm"] / obj["style_profile"]["grid_rows"])
                check_stream(obj["items"], depth + 1, obj["height_mm"] - 2 * local_margin)
                validate_relations(obj["items"], obj["relations"])
            elif obj["type"] == "cartouche":
                validate_cartouche(obj, validate_cartouche_word)
                validate_nested_position(obj)
                check_stream(obj["items"], depth + 1)
            elif obj["type"] == "table":
                validate_table(obj, lambda children: check_stream(children, depth + 1))
                validate_nested_position(obj)
                for row in obj["rows"]:
                    for entry in row:
                        if entry["id"] in ids:
                            raise DocumentError("Duplicate table cell identifier")
                        ids.add(entry["id"])

    margins = validated_margins(doc)
    physical_height = (
        doc["papyrus_height_mm"] if doc["surface"] == "papyrus" else SURFACES[doc["surface"]][1]
    )
    check_stream(
        doc.get("items"), available_height=physical_height - margins["top"] - margins["bottom"]
    )
    validate_relations(doc["items"], [] if doc.get("relations") is None else doc["relations"])
    return ids
