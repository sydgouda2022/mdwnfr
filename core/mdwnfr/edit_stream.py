"""Edit words, styles and selection ranges on a transaction’s private stream."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from .document_types import (
    MAX_ATOMIC_OBJECTS,
    SUPPORTED,
    DocumentError,
    _locate,
    fresh_id,
    reconcile_symbol_ids,
    validate_signs,
    word,
)
from .geometry import (
    heading_types,
)


def _copy_object_with_new_ids(obj: dict) -> dict:
    """Duplicate a clipboard object and any nested content without reusing identities."""
    item = deepcopy(obj)
    id_map = {}

    def replace_ids(value: Any) -> None:
        if isinstance(value, list):
            for child in value:
                replace_ids(child)
        elif isinstance(value, dict):
            if value.get("type") in SUPPORTED or value.get("mode") in ("text", "formula"):
                old_id = value.get("id")
                value["id"] = fresh_id()
                if isinstance(old_id, str):
                    id_map[old_id] = value["id"]
            if value.get("type") == "word":
                value["symbol_ids"] = [fresh_id() for _ in value["signs"]]
            for child in value.values():
                replace_ids(child)

    replace_ids(item)

    def remap_links(value):
        if isinstance(value, list):
            for child in value:
                remap_links(child)
        elif isinstance(value, dict):
            if value.get("type") == "register":
                for relation in value["relations"]:
                    relation["source_id"] = id_map[relation["source_id"]]
                    relation["target_id"] = id_map[relation["target_id"]]
            for child in value.values():
                remap_links(child)

    remap_links(item)
    return item


def splice(document: dict, result: dict, action: dict) -> None:
    items = result["items"]
    # A single atomic replacement of a contiguous logical selection.
    # Clipboard imports get fresh IDs; history replay restores exact IDs.
    index = action.get("index")
    delete_count = action.get("delete_count")
    replacements = action.get("objects", [])
    if (
        not isinstance(index, int)
        or not isinstance(delete_count, int)
        or index < 0
        or delete_count < 0
        or index + delete_count > len(items)
        or not isinstance(replacements, list)
        or len(replacements) > MAX_ATOMIC_OBJECTS
    ):
        raise DocumentError("Invalid range replacement")
    prepared = [
        _copy_object_with_new_ids(obj) if action.get("fresh_ids", True) else deepcopy(obj)
        for obj in replacements
    ]
    removed_ids = {obj["id"] for obj in items[index : index + delete_count]}
    removed_ids.difference_update(obj["id"] for obj in prepared)
    items[index : index + delete_count] = prepared
    # A link is not ownership. Removing an endpoint detaches surviving
    # objects, while a removed register takes its own contents with it.
    if "relations" in action:
        # History replays the exact relation snapshot atomically.
        result["relations"] = deepcopy(action["relations"])
    elif removed_ids:
        _detach_removed(document, result, removed_ids)


def _detach_removed(document: dict, result: dict, removed_ids: set[str]) -> None:
    if document.get("relations"):
        result["relations"] = [
            link
            for link in document["relations"]
            if link["source_id"] not in removed_ids and link["target_id"] not in removed_ids
        ]


def _styled_word(item: dict, change: dict) -> dict:
    updated = item.copy()
    if "color" in change:
        value = change["color"]
        if not isinstance(value, str) or not re.fullmatch(
            r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?", value
        ):
            raise DocumentError("Invalid color")
        updated["color"] = value
    if "bold" in change:
        updated["bold"] = bool(change["bold"])
    return updated


def set_styles(document: dict, items: list[dict], action: dict) -> None:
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
        updated = _styled_word(items[idx], change)
        if "heading" in change:
            role = change["heading"]
            if role is None:
                updated.pop("heading", None)
            elif role in heading_types(document.get("style_profile")):
                updated["heading"] = role
            else:
                raise DocumentError("Heading is not supported by this document style")
        items[idx] = updated


def insert_existing(items: list[dict], action: dict) -> None:
    index = action.get("index", len(items))
    if not isinstance(index, int) or not 0 <= index <= len(items):
        raise DocumentError("Invalid insertion index")
    obj = deepcopy(action.get("object"))
    if not isinstance(obj, dict) or obj.get("type") not in SUPPORTED:
        raise DocumentError("Invalid existing document object")
    # The transaction checks all incoming IDs, including nested symbols and
    # cells, before publication. A separate root-only scan duplicates that work.
    items.insert(index, obj)


def insert_word(items: list[dict], action: dict) -> None:
    index = action.get("index", len(items))
    if not isinstance(index, int) or not 0 <= index <= len(items):
        raise DocumentError("Invalid insertion index")
    items.insert(
        index,
        word(
            action["signs"],
            action.get("color", "#192433"),
            action.get("bold", False),
            action.get("lexicon_ref"),
        ),
    )


def edit_item(document: dict, result: dict, action: dict) -> None:
    op = action["op"]
    items = result["items"]
    idx = _locate(items, action.get("id", ""), action.get("index"))
    if idx < 0:
        raise DocumentError("Document object not found")
    if op == "replace_signs":
        items[idx] = items[idx].copy()
        if items[idx]["type"] != "word":
            raise DocumentError("Only word spellings can be replaced")
        glyphs = validate_signs(action["signs"])
        if "symbol_ids" in action:
            atom_ids = action["symbol_ids"]
            if (
                not isinstance(atom_ids, list)
                or len(atom_ids) != len(glyphs)
                or len(set(atom_ids)) != len(atom_ids)
                or any(not isinstance(uid, str) or not uid or len(uid) > 128 for uid in atom_ids)
            ):
                raise DocumentError("Invalid replacement symbol identities")
            atom_ids = atom_ids.copy()
        else:
            atom_ids = reconcile_symbol_ids(items[idx], glyphs)
        items[idx]["signs"] = glyphs
        items[idx]["symbol_ids"] = atom_ids
        items[idx]["lexicon_ref"] = action.get("lexicon_ref")
    elif op == "set_word_style":
        if items[idx]["type"] != "word":
            raise DocumentError("Selected object is not a word")
        items[idx] = _styled_word(items[idx], action)
    elif op == "delete":
        removed_id = items[idx]["id"]
        del items[idx]
        _detach_removed(document, result, {removed_id})
    else:
        index = action.get("index")
        if not isinstance(index, int) or not 0 <= index < len(items):
            raise DocumentError("Invalid move target")
        obj = items.pop(idx)
        items.insert(index, obj)
