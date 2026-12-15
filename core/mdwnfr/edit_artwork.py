"""Apply artwork and stage edits to the transaction’s private stream."""

from __future__ import annotations

from copy import deepcopy

from .document_media import (
    clipart,
    image,
    validate_clipart,
    validate_image,
)
from .document_model import (
    register_document,
)
from .document_types import (
    DocumentError,
    _locate,
)
from .figures import configure
from .stage import adjust_items, validate_stage


def set_stage(result: dict, action: dict) -> None:
    items = result["items"]
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] not in ("clipart", "image"):
        raise DocumentError("Select artwork to edit stage properties")
    updated = items[idx].copy()
    stage = deepcopy(action.get("stage"))
    validate_stage(stage)
    updated["stage"] = stage
    items[idx] = updated
    if "reference_units" in action:
        items[idx : idx + 1] = adjust_items(result, idx, 1, action["reference_units"])


def adjust_scene(document: dict, items: list[dict], action: dict) -> None:
    index, count = action.get("index"), action.get("count")
    if (
        type(index) is not int
        or type(count) is not int
        or count < 1
        or index < 0
        or index + count > len(items)
    ):
        raise DocumentError("Invalid scene selection")
    if count == 1 and items[index]["type"] == "register":
        obj = deepcopy(items[index])
        local = register_document(obj)
        obj["items"] = adjust_items(local, 0, len(local["items"]), action.get("reference_units"))
        items[index] = obj
    else:
        items[index : index + count] = adjust_items(
            document, index, count, action.get("reference_units")
        )


def insert_image(
    document: dict, items: list[dict], action: dict, register_projection: bool
) -> None:
    index = action.get("index", len(items))
    if type(index) is not int or not 0 <= index <= len(items):
        raise DocumentError("Invalid imported-image insertion index")
    obj = image(
        action["data_url"],
        action["pixel_width"],
        action["pixel_height"],
        action.get("width_mm", 65.0),
        action.get("name", "Imported image"),
        action.get("mask"),
    )
    if action.get("fixed_size") is True:
        from .layout import fit_initial_artwork

        obj = fit_initial_artwork(obj, document, register_projection=register_projection)
    items.insert(index, obj)


def insert_clipart(
    document: dict, items: list[dict], action: dict, register_projection: bool
) -> None:
    index = action.get("index", len(items))
    if type(index) is not int or not 0 <= index <= len(items):
        raise DocumentError("Invalid insertion index")
    obj = clipart(
        action["artwork_id"],
        action.get("width_mm"),
        action.get("flip", "auto"),
        action.get("embedded"),
    )
    if action.get("fixed_size") is True:
        from .layout import fit_initial_artwork

        obj = fit_initial_artwork(obj, document, register_projection=register_projection)
    items.insert(index, obj)


def _manual_placement(updated: dict, action: dict) -> None:
    stage = updated.get("stage", {})
    if "y_align" in action and "adjust" in stage:
        updated["stage"] = {**stage, "alignment": "free", "line": 1, "elevation_units": 0,
                            "adjust": {**stage["adjust"], "placement": "free"}}


def set_artwork(items: list[dict], action: dict) -> None:
    op = action["op"]
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] != ("image" if op == "set_image" else "clipart"):
        raise DocumentError("Selected artwork type mismatch")
    updated = items[idx].copy()
    _manual_placement(updated, action)
    if "figure_units" in action:
        configure(updated, action["figure_units"], action.get("placement", "free"))
    if "width_mm" in action:
        updated["width_mm"] = action["width_mm"]
        if updated.get("stage") and action["width_mm"] != items[idx]["width_mm"]:
            configure(updated, None, "free")
            updated["stage"] = {**updated["stage"], "reference_units": None}
    if "stage" in action:
        if action["stage"] is None:
            updated.pop("stage", None)
        else:
            validate_stage(action["stage"])
            updated["stage"] = deepcopy(action["stage"])
    if "flip" in action:
        updated["flip"] = action["flip"]
    for prop in ("x_align", "y_align", "x_offset_mm"):
        if prop in action:
            updated[prop] = action[prop]
    (validate_image if op == "set_image" else validate_clipart)(updated)
    items[idx] = updated


def relocate_artwork(items: list[dict], action: dict) -> None:
    op = action["op"]
    idx = _locate(items, action.get("id", ""))
    if idx < 0 or items[idx]["type"] != ("image" if op == "relocate_image" else "clipart"):
        raise DocumentError("Selected artwork type mismatch")
    target = action.get("index", idx)
    if type(target) is not int or not 0 <= target < len(items):
        raise DocumentError("Invalid destination index")
    updated = items[idx].copy()
    _manual_placement(updated, action)
    if "stage" in action:
        updated["stage"] = deepcopy(action["stage"])
    for prop in ("x_align", "y_align", "x_offset_mm"):
        if prop in action:
            updated[prop] = action[prop]
    (validate_image if op == "relocate_image" else validate_clipart)(updated)
    items.pop(idx)
    items.insert(target, updated)
