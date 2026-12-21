"""Public document API and atomic edit boundary. Only commit after validation and layout preflight."""

from __future__ import annotations

from copy import deepcopy

from . import edit_artwork, edit_nested, edit_stream
from .commands import DOCUMENT_PROPERTIES, TABLE_CHANGES
from .document_media import MAX_IMAGE_BYTES as MAX_IMAGE_BYTES
from .document_media import artwork_catalog as artwork_catalog
from .document_media import asset_for as asset_for
from .document_media import asset_mask as asset_mask
from .document_media import clipart as clipart
from .document_media import image as image
from .document_media import snapshot_artwork as snapshot_artwork
from .document_media import validate_asset_snapshot as validate_asset_snapshot
from .document_media import validate_clipart as validate_clipart
from .document_media import validate_image as validate_image
from .document_model import assert_document as assert_document
from .document_model import cartouche as cartouche
from .document_model import portable_document as portable_document
from .document_model import register as register
from .document_model import register_document as register_document
from .document_model import validate_register as validate_register
from .document_model import validate_relations as validate_relations
from .document_types import DEFAULT_MARGINS_MM as DEFAULT_MARGINS_MM
from .document_types import MAX_ATOMIC_OBJECTS as MAX_ATOMIC_OBJECTS
from .document_types import MAX_REGISTER_DEPTH as MAX_REGISTER_DEPTH
from .document_types import SUPPORTED as SUPPORTED
from .document_types import SURFACES as SURFACES
from .document_types import DocumentError as DocumentError
from .document_types import RevisionConflict as RevisionConflict
from .document_types import _locate
from .document_types import fresh_id as fresh_id
from .document_types import new_document as new_document
from .document_types import reconcile_symbol_ids as reconcile_symbol_ids
from .document_types import replace_nested_word as replace_nested_word
from .document_types import symbol_ids_for_word as symbol_ids_for_word
from .document_types import valid_name as valid_name
from .document_types import validate_cartouche_word as validate_cartouche_word
from .document_types import validate_nested_position as validate_nested_position
from .document_types import validate_signs as validate_signs
from .document_types import validate_word_record as validate_word_record
from .document_types import validated_margins as validated_margins
from .document_types import word as word
from .tables import table as table


def _edit_register(items: list[dict], action: dict) -> None:
    path = action.get("path")
    command = action.get("command")
    if (
        not isinstance(path, list)
        or not 1 <= len(path) <= MAX_REGISTER_DEPTH
        or any(not isinstance(i, str) for i in path)
        or path[0] != action.get("id")
        or not isinstance(command, dict)
    ):
        raise DocumentError("Invalid register edit path")
    allowed = {
        "insert_word",
        "replace_signs",
        "set_word_style",
        "set_styles",
        "delete",
        "move",
        "insert_register",
        "replace_register",
        "wrap_register",
        "insert_existing",
        "splice",
        "insert_clipart",
        "insert_image",
        "set_clipart",
        "set_image",
        "set_nested_position",
        "set_stage",
        "adjust_scene",
        "set_figure_group",
        "set_document",
        "resolve_linked_text",
        "adjust_pending_links",
        "insert_table",
        "replace_table",
        "set_table_spec",
        "set_table_cell",
        "set_table_width",
        "table_insert_row",
        "table_delete_row",
        "table_insert_column",
        "table_delete_column",
        "insert_cartouche",
        "replace_cartouche",
        "set_cartouche_words",
        "edit_cartouche_words",
        "edit_table_words",
        "set_cartouche_orientation",
    }
    if command.get("op") not in allowed or "base_revision" in command:
        raise DocumentError("Unsupported local register command")
    if command["op"] == "set_document" and set(command) - {
        "op",
        "relations",
        "direction",
        "style_profile",
        "font_size_pt",
    }:
        raise DocumentError("Edit register geometry through its parent")

    def edit_branch(stream, depth):
        index = _locate(stream, path[depth])
        if index < 0 or stream[index]["type"] != "register":
            raise DocumentError("Register path no longer exists")
        node = stream[index].copy()
        if depth + 1 < len(path):
            node["items"] = stream[index]["items"].copy()
            edit_branch(node["items"], depth + 1)
        else:
            changed = transaction(register_document(node), command, register_projection=True)
            for key in ("items", "relations", "direction", "font_size_pt", "style_profile"):
                node[key] = changed[key]
        stream[index] = node

    edit_branch(items, 0)


def _restore_adjustment(result: dict, action: dict) -> None:
    items = result["items"]
    from .figures import valid_adjustment
    # History replays only changed artwork and register records and the root relation
    # list. Stable top-level identities and order are mandatory.
    updates = action.get("updates")
    if not isinstance(updates, list):
        raise DocumentError("Invalid adjustment history patch")
    seen = set()
    for update in updates:
        if not isinstance(update, dict):
            raise DocumentError("Invalid adjustment history entry")
        idx = update.get("index")
        obj = update.get("object")
        if (
            type(idx) is not int
            or not 0 <= idx < len(items)
            or idx in seen
            or not isinstance(obj, dict)
            or not valid_adjustment(items[idx], obj)
            or obj.get("id") != items[idx]["id"]
        ):
            raise DocumentError("Invalid adjustment register identity")
        seen.add(idx)
        items[idx] = deepcopy(obj)
    if "relations" in action:
        result["relations"] = deepcopy(action["relations"])


def _set_document(result: dict, action: dict, register_projection: bool) -> None:
    for key in DOCUMENT_PROPERTIES:
        if key in action:
            result[key] = (
                deepcopy(action[key]) if key in ("style_profile", "relations", "cartouche_rules") else action[key]
            )
    result["name"] = valid_name(result["name"])
    if result["direction"] not in ("ltr", "rtl"):
        raise DocumentError("Invalid direction")
    if result["surface"] not in (*SURFACES, "papyrus"):
        raise DocumentError("Invalid surface")
    if not 6 <= float(result["font_size_pt"]) <= 72:
        raise DocumentError("Font size must be 6–72 pt")
    if not (20 if register_projection else 80) <= float(result["papyrus_height_mm"]) <= 2000:
        raise DocumentError("Papyrus height outside allowed range")
    if result["surface"] == "papyrus":
        # A papyrus has one margin on every side. Convert the current
        # editing choice explicitly before validating the new document.
        raw = result["margins_mm"]
        if not isinstance(raw, dict) or set(raw) != set(DEFAULT_MARGINS_MM):
            raise DocumentError("All four page margins are required")
        edge = raw["left"]
        # A new height for a profiled papyrus derives its symmetric
        # margin from the baseline writing frame (18 mm at 300 mm).
        # Explicit snapshots are retained for import, undo and redo.
        if (
            not register_projection
            and result.get("style_profile") is not None
            and "papyrus_height_mm" in action
            and "margins_mm" not in action
        ):
            edge = min(80.0, round(float(result["papyrus_height_mm"]) * 0.06, 6))
        result["margins_mm"] = {name: edge for name in DEFAULT_MARGINS_MM}


def transaction(document: dict, action: dict, *, register_projection: bool = False) -> dict:
    """Apply one atomic edit to an isolated copy; never mutate the input.

    The caller provides base_revision to prevent stale UI transactions. Items
    retain stable IDs when edited/moved; their numeric indices may change.
    """
    assert_document(document, register_projection=register_projection)
    result = _apply_command(document, action, register_projection=register_projection)
    if result is not document:
        assert_document(result, register_projection=register_projection)
        from .layout import validate_linked_geometry

        validate_linked_geometry(document, result, register_projection=register_projection)
    return result


def _apply_command(document: dict, action: dict, *, register_projection: bool = False) -> dict:
    """Build a private candidate. The caller must validate it before publication."""
    base = action.get("base_revision", document["revision"])
    if base != document["revision"]:
        raise RevisionConflict(f"Expected revision {base}; current {document['revision']}")
    op = action.get("op")
    result = document.copy()
    items = document["items"].copy()
    result["items"] = items
    if op == "edit_register":
        _edit_register(items, action)
        if action["command"]["op"] == "set_figure_group" and items == document["items"]:
            return document
    elif op == "set_figure_group":
        from .figures import configure_group

        configure_group(result, action)
        if items == document["items"]:
            return document
    elif op == "restore_figure_stages":
        from .figures import restore_stages

        restore_stages(items, action.get("stages"))
        if items == document["items"]:
            return document
    elif op == "splice":
        edit_stream.splice(document, result, action)
    elif op == "set_stage":
        edit_artwork.set_stage(result, action)
    elif op == "adjust_scene":
        edit_artwork.adjust_scene(document, items, action)
    elif op == "insert_register":
        edit_nested.insert_register(document, items, action)
    elif op == "append_register_word":
        edit_nested.append_register_word(items, action)
    elif op == "wrap_register":
        edit_nested.wrap_register(document, items, action)
    elif op == "replace_register":
        edit_nested.replace_register(items, action)
    elif op == "set_styles":
        edit_stream.set_styles(document, items, action)
    elif op == "insert_existing":
        edit_stream.insert_existing(items, action)
    elif op == "insert_image":
        edit_artwork.insert_image(document, items, action, register_projection)
    elif op == "replace_table":
        edit_nested.replace_table(items, action)
    elif op == "insert_cartouche":
        edit_nested.insert_cartouche(items, action)
    elif op == "replace_cartouche":
        edit_nested.replace_cartouche(items, action)
    elif op in ("set_cartouche_orientation", "set_cartouche_words"):
        edit_nested.edit_cartouche(items, action)
    elif op in ("edit_cartouche_words", "edit_table_words"):
        edit_nested.edit_nested_words(items, action)
    elif op == "insert_table":
        edit_nested.insert_table(items, action)
    elif op == "set_table_spec":
        edit_nested.set_table_spec(items, action)
    elif op in TABLE_CHANGES:
        edit_nested.edit_table(items, action)
    elif op in ("set_nested_position", "relocate_nested"):
        edit_nested.position_nested(items, action)
    elif op == "insert_clipart":
        edit_artwork.insert_clipart(document, items, action, register_projection)
    elif op in ("set_clipart", "set_image"):
        edit_artwork.set_artwork(items, action)
    elif op in ("relocate_clipart", "relocate_image"):
        edit_artwork.relocate_artwork(items, action)
    elif op == "insert_word":
        edit_stream.insert_word(items, action)
    elif op in ("replace_signs", "set_word_style", "delete", "move"):
        edit_stream.edit_item(document, result, action)
    elif op == "resolve_linked_text":
        from .layout import resolve_linked_text

        result["relations"] = resolve_linked_text(
            document, action.get("id"), register_projection=register_projection
        )
    elif op == "adjust_pending_links":
        from .layout import adjust_pending_links

        result["relations"] = adjust_pending_links(
            document, register_projection=register_projection
        )
    elif op == "adjust_document":
        from .layout import adjust_document

        result = adjust_document(
            document,
            register_projection=register_projection,
            flow_ranges=action.get("flow_ranges") is True,
        )
        if result == document:
            return document
    elif op == "restore_adjustment":
        _restore_adjustment(result, action)
    elif op == "set_document":
        _set_document(result, action, register_projection)
    else:
        raise DocumentError(f"Unknown command: {op}")
    result["revision"] += 1
    return result
