"""Document limits, word identities, constructors and field validation."""

from __future__ import annotations

import math
import re
from difflib import SequenceMatcher
from typing import Any
from uuid import uuid4

from .geometry import (
    DEFAULT_PAPYRUS_HEIGHT_MM, RUBRICS,
)

SURFACES = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0)}
SUPPORTED = {"word", "table", "cartouche", "image", "clipart", "register"}
MAX_REGISTER_DEPTH = 12
# One clipboard operation may contain 100,000 complete words. The limit bounds
# accidental/untrusted payloads; it does not fragment a paste into 100k edits.
MAX_ATOMIC_OBJECTS = 150_000
DEFAULT_MARGINS_MM = {"top": 18.0, "bottom": 18.0, "left": 18.0, "right": 18.0}


def validated_margins(doc: dict) -> dict[str, float]:
    """Four independent physical writing-frame borders.

    These are document properties, not coordinates on any rendered page.
    """
    raw = doc.get("margins_mm")
    if not isinstance(raw, dict) or set(raw) != set(DEFAULT_MARGINS_MM):
        raise DocumentError("All four page margins are required")
    margins = {}
    for edge in DEFAULT_MARGINS_MM:
        val = raw[edge]
        if type(val) not in (int, float) or not math.isfinite(val) or not 0 <= val <= 80:
            raise DocumentError("Invalid page margin: " + edge)
        margins[edge] = float(val)
    if doc.get("surface") == "papyrus" and len(set(margins.values())) != 1:
        raise DocumentError("Papyrus margins must be symmetric")
    height = (
        float(doc.get("papyrus_height_mm", 300))
        if doc.get("surface") == "papyrus"
        else SURFACES.get(doc.get("surface"), (0, 0))[1]
    )
    if height - margins["top"] - margins["bottom"] <= 0:
        raise DocumentError("Margins leave no writable page height")
    if doc.get("surface") != "papyrus":
        width = SURFACES.get(doc.get("surface"), (0, 0))[0]
        if width - margins["left"] - margins["right"] <= 0:
            raise DocumentError("Margins leave no writable page width")
    return margins


class DocumentError(ValueError):
    pass


class RevisionConflict(DocumentError):
    pass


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


def new_document(
    name: str = "Untitled", direction: str = "rtl", surface: str = "A4", font_size_pt: float = 10.0
) -> dict:
    if direction not in ("ltr", "rtl") or surface not in (*SURFACES, "papyrus"):
        raise DocumentError("Unsupported writing direction or writing surface")
    if not 6 <= float(font_size_pt) <= 72:
        raise DocumentError("Font size must be 6–72 pt")
    return {
        "schema": 1,
        "id": fresh_id(),
        "revision": 0,
        "name": valid_name(name),
        "direction": direction,
        "surface": surface,
        "font_size_pt": float(font_size_pt),
        "papyrus_height_mm": DEFAULT_PAPYRUS_HEIGHT_MM,
        "margins_mm": DEFAULT_MARGINS_MM.copy(),
        "items": [],
    }


def word(
    signs: list[str], color: str = "#192433", bold: bool = False, lexicon_ref: str | None = None
) -> dict:
    glyphs = validate_signs(signs)
    return {
        "id": fresh_id(),
        "type": "word",
        "signs": glyphs,
        "symbol_ids": [fresh_id() for _ in glyphs],
        "color": color,
        "bold": bool(bold),
        "lexicon_ref": lexicon_ref,
    }


def symbol_ids_for_word(obj: dict) -> list[str]:
    """Every word owns persistent IDs for all its glyphs."""
    return list(obj["symbol_ids"])


def reconcile_symbol_ids(existing: dict, signs: list[str]) -> list[str]:
    """Preserve unchanged glyphs across word edits; identify new glyphs."""
    glyphs = validate_signs(signs)
    results = [fresh_id() for _ in glyphs]
    identities = symbol_ids_for_word(existing)
    for a, b, length in SequenceMatcher(
        a=existing["signs"], b=glyphs, autojunk=False
    ).get_matching_blocks():
        results[b : b + length] = identities[a : a + length]
    return results


def validate_nested_position(obj: dict) -> None:
    """Layout preferences only; document objects never contain page coordinates.

    Relative alignment is stable when
    the paper size or global typography changes.
    """
    offset = obj.get("x_offset_mm", 0.0)
    if type(offset) not in (int, float) or not math.isfinite(offset) or not -2000 <= offset <= 2000:
        raise DocumentError("Nested-object horizontal float must be −2000–2000 mm")
    for name in ("x_align", "y_align"):
        value = obj.get(name, 0.0)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise DocumentError("Invalid nested-object alignment: " + name)


def validate_cartouche_word(item: dict) -> None:
    if item.get("type") != "word":
        raise DocumentError("Cartouches accept whole words only")
    validate_word_record(item)


def replace_nested_word(existing: dict | None, signs: list[str]) -> dict:
    """Keep stable IDs and visual styles, never stale lexical identity."""
    glyphs = validate_signs(signs)
    if existing is None:
        return word(glyphs)
    new_ids = reconcile_symbol_ids(existing, glyphs)
    return {
        **existing,
        "signs": glyphs,
        "symbol_ids": new_ids,
        "lexicon_ref": existing.get("lexicon_ref") if existing["signs"] == glyphs else None,
    }


_WORD_COLOR = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?")


def validate_word_record(obj: dict) -> None:
    """Validate imported word styles as rigorously as native Unicode."""
    validate_signs(obj.get("signs"))
    color = obj.get("color")
    if not isinstance(color, str) or not _WORD_COLOR.fullmatch(color):
        raise DocumentError("Invalid word color")
    if type(obj.get("bold")) is not bool:
        raise DocumentError("Word bold must be a boolean")
    if "heading" in obj and obj["heading"] not in RUBRICS:
        raise DocumentError("Invalid historical heading role")
    ref = obj.get("lexicon_ref")
    if ref is not None and (not isinstance(ref, str) or len(ref) > 512):
        raise DocumentError("Invalid word reference")
    atoms = obj.get("symbol_ids")
    if not isinstance(atoms, list) or len(atoms) != len(obj["signs"]):
        raise DocumentError("Every symbol must have one persistent ID")
    for uid in atoms:
        if not isinstance(uid, str) or not uid or len(uid) > 128:
            raise DocumentError("Invalid symbol identity")
    if len(atoms) > 1 and len(set(atoms)) != len(atoms):
        raise DocumentError("Invalid symbol identity")


def _locate(items: list[dict], obj_id: str, hint: int | None = None) -> int:
    # A numeric position is only a hint. Identity remains authoritative even
    # for stale callers and the single-word projection used in name matching.
    if type(hint) is int and 0 <= hint < len(items) and items[hint]["id"] == obj_id:
        return hint
    # IDs are unique in a validated stream. Undo after typing and edits of
    # the last word need no linear search through earlier columns.
    if items and items[-1]["id"] == obj_id:
        return len(items) - 1
    return next((i for i, item in enumerate(items) if item["id"] == obj_id), -1)
