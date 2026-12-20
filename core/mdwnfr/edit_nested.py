"""Apply level, cartouche and table edits to the transaction’s private stream."""

from __future__ import annotations

import math
from copy import deepcopy

from .cartouches import MAX_CARTOUCHE_WORDS, validate_cartouche
from .document_model import (
    cartouche,
    register,
    validate_register,
)
from .document_types import (
    DocumentError,
    _locate,
    replace_nested_word,
    validate_cartouche_word,
    validate_nested_position,
    word,
)
from .geometry import (
    default_style_profile,
    validate_style_profile,
)
from .tables import MAX_COLS, MAX_ROWS, cell, cell_at, shift_references, table, validate_table


def insert_register(document: dict, items: list[dict], action: dict) -> None:
    index = action.get("index", len(items))
    if type(index) is not int or not 0 <= index <= len(items):
        raise DocumentError("Invalid register insertion index")
    items.insert(
        index,
        register(
            action.get("height_mm", 100),
            action.get("width_mm", 0),
            action.get("direction", document["direction"]),
            [],
            action.get("style_profile", document.get("style_profile")),
            action.get("font_size_pt", document["font_size_pt"]),
            action.get("border", False),
            action.get("fixed_width", False),
        ),
    )


def append_register_word(items: list[dict], action: dict) -> None:
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] != "register":
        raise DocumentError("Selected register not found")
    obj = deepcopy(items[idx])
    obj["items"].append(word(action["signs"], lexicon_ref=action.get("lexicon_ref")))
    items[idx] = obj


def wrap_register(document: dict, items: list[dict], action: dict) -> None:
    index, count = action.get("index"), action.get("count")
    if (
        type(index) is not int
        or type(count) is not int
        or count < 1
        or index < 0
        or index + count > len(items)
    ):
        raise DocumentError("Invalid register selection")
    selected = items[index : index + count]
    chosen = {item["id"] for item in selected}
    if any(
        r["source_id"] in chosen or r["target_id"] in chosen
        for r in document.get("relations") or []
    ):
        raise DocumentError("Remove or transfer existing scope links before wrapping")
    height = action.get("height_mm", 100)
    if type(height) not in (int, float) or not math.isfinite(height) or not 20 <= height <= 2000:
        raise DocumentError("Invalid register height_mm")
    # A wrapped register must contain its child registers including its own
    # two grid margins. The stream validator still checks the parent's room.
    profile = action.get("style_profile", document.get("style_profile"))
    profile = default_style_profile() if profile is None else profile
    validate_style_profile(profile)
    rows = profile["grid_rows"]
    child_height = max(
        (item["height_mm"] for item in selected if item["type"] == "register"), default=0
    )
    if child_height:
        height = max(height, child_height / (1 - 2 / rows))
    obj = register(
        height,
        action.get("width_mm", 0),
        action.get("direction", document["direction"]),
        selected,
        action.get("style_profile", document.get("style_profile")),
        action.get("font_size_pt", document["font_size_pt"]),
        action.get("border", False),
    )
    items[index : index + count] = [obj]


def replace_register(items: list[dict], action: dict) -> None:
    idx = _locate(items, action.get("id", ""))
    obj = deepcopy(action.get("object"))
    if (
        idx < 0
        or items[idx]["type"] != "register"
        or not isinstance(obj, dict)
        or obj.get("id") != action.get("id")
        or obj.get("type") != "register"
    ):
        raise DocumentError("Invalid register replacement")
    validate_register(obj)
    items[idx] = obj


def replace_table(items: list[dict], action: dict) -> None:
    idx = _locate(items, action.get("id", ""))
    obj = deepcopy(action.get("object"))
    if (
        idx < 0
        or items[idx]["type"] != "table"
        or not isinstance(obj, dict)
        or obj.get("id") != action.get("id")
        or obj.get("type") != "table"
    ):
        raise DocumentError("Invalid table replacement")
    validate_table(obj)
    items[idx] = obj


def insert_cartouche(items: list[dict], action: dict) -> None:
    index = action.get("index", len(items))
    if type(index) is not int or not 0 <= index <= len(items):
        raise DocumentError("Invalid cartouche insertion index")
    items.insert(index, cartouche(action.get("orientation", "vertical"), action.get("words", [])))


def replace_cartouche(items: list[dict], action: dict) -> None:
    idx = _locate(items, action.get("id", ""))
    obj = deepcopy(action.get("object"))
    if (
        idx < 0
        or items[idx]["type"] != "cartouche"
        or not isinstance(obj, dict)
        or obj.get("id") != action.get("id")
    ):
        raise DocumentError("Invalid cartouche replacement")
    validate_cartouche(obj, validate_cartouche_word)
    items[idx] = obj


def edit_cartouche(items: list[dict], action: dict) -> None:
    op = action["op"]
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] != "cartouche":
        raise DocumentError("Selected cartouche not found")
    obj = deepcopy(items[idx])
    obj.pop("auto_name", None)
    if op == "set_cartouche_orientation":
        obj["orientation"] = action.get("orientation")
    else:
        requested = action.get("words")
        if not isinstance(requested, list) or len(requested) > MAX_CARTOUCHE_WORDS:
            raise DocumentError("Invalid cartouche word list")
        previous = obj["items"]
        obj["items"] = [
            replace_nested_word(previous[j] if j < len(previous) else None, signs)
            for j, signs in enumerate(requested)
        ]
    validate_cartouche(obj, validate_cartouche_word)
    items[idx] = obj


def insert_table(items: list[dict], action: dict) -> None:
    index = action.get("index", len(items))
    if type(index) is not int or not 0 <= index <= len(items):
        raise DocumentError("Invalid table insertion index")
    items.insert(
        index, table(action.get("rows", 2), action.get("columns", 2), action.get("width_mm"),
                     action.get("orientation", "horizontal"))
    )


def set_table_spec(items: list[dict], action: dict) -> None:
    # One atomic structure/style edit instead of N asynchronous row and
    # column transactions. Reuse every cell in the overlapping rectangle
    # to preserve nested content and stable cell/word IDs.
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] != "table":
        raise DocumentError("Selected table not found")
    rows_count = action.get("rows")
    columns_count = action.get("columns")
    if (
        type(rows_count) is not int
        or type(columns_count) is not int
        or not 1 <= rows_count <= MAX_ROWS
        or not 1 <= columns_count <= MAX_COLS
    ):
        raise DocumentError("Table must have 1–24 rows and 1–12 columns")
    obj = deepcopy(items[idx])
    previous = obj["rows"]
    obj["rows"] = [
        [
            previous[r][c] if r < len(previous) and c < len(previous[0]) else cell()
            for c in range(columns_count)
        ]
        for r in range(rows_count)
    ]
    for key, length in (("column_widths_mm", columns_count), ("row_heights_mm", rows_count)):
        if key in obj:
            obj[key] = (obj[key] + [None] * length)[:length]
    if "orientation" in action:
        obj["orientation"] = action["orientation"]
    if "style" in action:
        obj["style"] = deepcopy(action["style"])
    if "width_mm" in action:
        obj["width_mm"] = action["width_mm"]
    validate_table(obj)
    items[idx] = obj


def edit_table(items: list[dict], action: dict) -> None:
    op = action["op"]
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] != "table":
        raise DocumentError("Selected table not found")
    obj = deepcopy(items[idx])
    rows = obj["rows"]
    if op == "set_table_cell":
        r, c = action.get("row"), action.get("column")
        previous = cell_at(obj, r, c)
        mode = action.get("mode", "text")
        if mode == "text":
            signs = action.get("words", [])
            if not isinstance(signs, list) or len(signs) > 128:
                raise DocumentError("Invalid table cell words")
            prepared = []
            for i, entry in enumerate(signs):
                # Keep the visual style and ID, not a mismatched lexicon ref.
                before = previous.get("items", [])
                prepared.append(replace_nested_word(before[i] if i < len(before) else None, entry))
            rows[r][c] = {"id": previous["id"], "mode": "text", "items": prepared}
        elif mode == "formula":
            rows[r][c] = {"id": previous["id"], "mode": "formula", "formula": action.get("formula")}
        else:
            raise DocumentError("Unsupported table cell mode")
    elif op == "set_table_width":
        obj["width_mm"] = action.get("width_mm")
    elif op in ("table_insert_row", "table_delete_row"):
        pos = action.get("index")
        if type(pos) is not int or pos < 0 or pos > len(rows):
            raise DocumentError("Invalid table row")
        if op == "table_insert_row":
            if len(rows) >= MAX_ROWS:
                raise DocumentError("Table row limit reached")
            rows.insert(pos, [cell() for _ in rows[0]])
        else:
            if len(rows) <= 1 or pos >= len(rows):
                raise DocumentError("Cannot remove final table row")
            rows.pop(pos)
    else:
        pos = action.get("index")
        columns = len(rows[0])
        if type(pos) is not int or pos < 0 or pos > columns:
            raise DocumentError("Invalid table column")
        if op == "table_insert_column":
            if columns >= MAX_COLS:
                raise DocumentError("Table column limit reached")
            for row in rows:
                row.insert(pos, cell())
        else:
            if columns <= 1 or pos >= columns:
                raise DocumentError("Cannot remove final table column")
            for row in rows:
                row.pop(pos)
    if op in ('table_insert_row','table_delete_row','table_insert_column','table_delete_column'):
        sizes = obj.get('row_heights_mm' if op.endswith('_row') else 'column_widths_mm')
        if sizes is not None:
            if op.startswith('table_insert_'):
                sizes.insert(pos, None)
            else:
                sizes.pop(pos)
        shift_references(rows, 0 if op.endswith('_row') else 1, pos, op.startswith('table_insert_'))
    validate_table(obj)
    items[idx] = obj


def position_nested(items: list[dict], action: dict) -> None:
    op = action["op"]
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] not in ("table", "cartouche", "register"):
        raise DocumentError("Only tables, cartouches and registers have nested positioning")
    changed = items[idx].copy()
    for name in ("x_align", "y_align", "x_offset_mm"):
        if name in action:
            changed[name] = action[name]
    validate_nested_position(changed)
    if op == "relocate_nested":
        target = action.get("index", idx)
        if type(target) is not int or not 0 <= target < len(items):
            raise DocumentError("Invalid nested-object destination")
        items.pop(idx)
        items.insert(target, changed)
    else:
        items[idx] = changed


def edit_nested_words(items: list[dict], action: dict) -> None:
    idx = _locate(items, action.get("id", ""))
    kind = "table" if action["op"] == "edit_table_words" else "cartouche"
    if idx < 0 or items[idx]["type"] != kind:
        raise DocumentError("Selected writing container not found")
    obj = deepcopy(items[idx])
    if kind == "table":
        target = cell_at(obj, action.get("row"), action.get("column"))
        if target["id"] != action.get("cell_id") or target["mode"] != "text":
            raise DocumentError("Select a text cell")
        words = target["items"]
    else:
        obj.pop("auto_name", None)
        words = obj["items"]
    target_id = action.get("word_id")
    index = len(words) if target_id is None else _locate(words, target_id)
    if index < 0:
        raise DocumentError("Selected nested word no longer exists")
    count = int(target_id is not None)
    if "index" in action:
        index = action["index"]
        selected = action.get("selected_ids")
        if (type(index) is not int or not 0 <= index <= len(words)
                or not isinstance(selected, list) or len(selected) > len(words)
                or [w["id"] for w in words[index:index+len(selected)]] != selected
                or target_id != (selected[0] if selected else None)):
            raise DocumentError("The selected word range has changed")
        count = len(selected)
    entries = action.get("words")
    if not isinstance(entries, list) or len(entries) > 128:
        raise DocumentError("Invalid nested word edit")
    replacement = []
    for j, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise DocumentError("Invalid nested word")
        existing = words[index+j] if count == len(entries) else None
        w = replace_nested_word(existing, entry.get("signs"))
        for key in ("color", "bold", "lexicon_ref"):
            if key in entry:
                w[key] = entry[key]
        validate_cartouche_word(w)
        replacement.append(w)
    words[index:index + count] = replacement
    if kind == "table":
        validate_table(obj)
    else:
        validate_cartouche(obj, validate_cartouche_word)
    items[idx] = obj
