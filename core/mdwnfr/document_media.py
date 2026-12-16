"""Validate imported images and resolve portable or catalog artwork."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from .document_types import (
    DocumentError,
    fresh_id,
)
from .stage import default_stage


@lru_cache(maxsize=1)
def artwork_catalog() -> dict:
    """Installed clip-art catalogue used directly by this engine."""
    path = Path(__file__).parent / "data" / "artwork_catalog.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != "mdwnfr-artwork-v1" or data.get("count") != len(
        data.get("artworks", [])
    ):
        raise DocumentError("Invalid installed clip-art catalog")
    return {item["id"]: item for item in data["artworks"]}


def clipart(
    artwork_id: str, width_mm: float | None = None, flip: str = "auto", embedded: dict | None = None
) -> dict:
    asset = artwork_catalog().get(artwork_id)
    if asset is None:
        raise DocumentError("Unknown clip-art identifier")
    if flip not in ("auto", "normal", "mirror"):
        raise DocumentError("Invalid clip-art flip mode")
    width = float(asset["default_width_mm"] if width_mm is None else width_mm)
    if not math.isfinite(width) or not 6 <= width <= 300:
        raise DocumentError("Clip-art width must be 6–300 mm")
    item = {
        "id": fresh_id(),
        "type": "clipart",
        "artwork_id": artwork_id,
        "width_mm": width,
        "flip": flip,
        "x_align": 0.5,
        "y_align": 0.5,
        "x_offset_mm": 0.0,
        "stage": default_stage(asset),
    }
    if embedded is not None:
        item["asset_snapshot"] = snapshot_artwork(artwork_id, embedded)
    return item


def validate_clipart(item: dict) -> None:
    if "fixed_size" in item and item["fixed_size"] is not True:
        raise DocumentError("Invalid artwork size policy")
    ident = item.get("artwork_id")
    if not isinstance(ident, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", ident):
        raise DocumentError("Invalid artwork identifier")
    if "asset_snapshot" in item:
        validate_asset_snapshot(ident, item["asset_snapshot"])
    elif ident not in artwork_catalog():
        raise DocumentError("Document references missing clip art")
    width = item.get("width_mm")
    if type(width) not in (int, float) or not math.isfinite(width) or not 6 <= width <= 300:
        raise DocumentError("Invalid clip-art width")
    if item.get("flip") not in ("auto", "normal", "mirror"):
        raise DocumentError("Invalid clip-art flip mode")
    for prop in ("x_align", "y_align"):
        value = item.get(prop)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise DocumentError("Invalid clip-art alignment: " + prop)
    xoff = item.get("x_offset_mm")
    if type(xoff) not in (int, float) or not math.isfinite(xoff) or not -2000 <= xoff <= 2000:
        raise DocumentError("Invalid clip-art horizontal offset")


# Portable user images are stored directly inside the document. An import is
# normalized to PNG by the browser; no OS path, blob URL, or remote resource is
# retained. Bound the byte count to prevent accidental multi-gigabyte saves.
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def asset_for(item: dict) -> dict:
    """Embedded resource geometry takes precedence over mutable catalogue."""
    return (
        item["asset_snapshot"]
        if "asset_snapshot" in item
        else artwork_catalog()[item["artwork_id"]]
    )


def asset_mask(item: dict):
    """Canonical occupied body for layout; do not mutate saved alpha masks."""
    from .silhouette import _profiles, occupied_body_mask

    if item.get("type") == "clipart":
        raw = (
            item["asset_snapshot"]["mask"]
            if "asset_snapshot" in item
            else _profiles()[item["artwork_id"]]["mask"]
        )
    else:
        raw = item.get("mask")
    return occupied_body_mask(raw) if raw is not None else None


@lru_cache(maxsize=16)
def _validate_snapshot_png(data_url, pixel_width, pixel_height, digest, mask):
    validate_image(
        {
            "name": "Embedded artwork",
            "data_url": data_url,
            "pixel_width": pixel_width,
            "pixel_height": pixel_height,
            "mask": mask,
            "width_mm": 20,
            "flip": "normal",
        }
    )
    binary = base64.b64decode(data_url.split(",", 1)[1], validate=True)
    if hashlib.sha256(binary).hexdigest() != digest:
        raise DocumentError("Embedded artwork checksum mismatch")


def validate_asset_snapshot(ident, snapshot):
    fields = {
        "id",
        "name",
        "default_width_mm",
        "default_height_mm",
        "native_facing",
        "source_sha256",
        "sha256",
        "data_url",
        "pixel_width",
        "pixel_height",
        "mask",
    }
    if not isinstance(snapshot, dict) or set(snapshot) != fields or snapshot["id"] != ident:
        raise DocumentError("Invalid embedded artwork record")
    if not isinstance(snapshot["name"], str) or not 1 <= len(snapshot["name"]) <= 120:
        raise DocumentError("Invalid embedded artwork name")
    for key in ("default_width_mm", "default_height_mm"):
        n = snapshot[key]
        if type(n) not in (int, float) or not math.isfinite(n) or not 0 < n <= 2000:
            raise DocumentError("Invalid embedded artwork dimensions")
    if snapshot["native_facing"] not in ("left", "right", "neutral"):
        raise DocumentError("Invalid embedded artwork direction")
    for key in ("source_sha256", "sha256"):
        if not isinstance(snapshot[key], str) or not re.fullmatch(r"[a-f0-9]{64}", snapshot[key]):
            raise DocumentError("Invalid embedded artwork checksum")
    if (
        not isinstance(snapshot["data_url"], str)
        or not isinstance(snapshot["mask"], str)
        or type(snapshot["pixel_width"]) is not int
        or type(snapshot["pixel_height"]) is not int
    ):
        raise DocumentError("Invalid embedded artwork image")
    _validate_snapshot_png(
        snapshot["data_url"],
        snapshot["pixel_width"],
        snapshot["pixel_height"],
        snapshot["sha256"],
        snapshot["mask"],
    )


def snapshot_artwork(ident, embedded):
    from .silhouette import _profiles

    asset = artwork_catalog().get(ident)
    if asset is None or not isinstance(embedded, dict):
        raise DocumentError("Missing installed artwork for embedding")
    if set(embedded) != {"data_url", "pixel_width", "pixel_height", "source_sha256", "sha256"}:
        raise DocumentError("Invalid artwork embedding request")
    if embedded["source_sha256"] != asset["sha256"]:
        raise DocumentError("Artwork source changed before embedding")
    snapshot = {
        k: asset[k]
        for k in ("id", "name", "default_width_mm", "default_height_mm", "native_facing")
    }
    snapshot.update(embedded, mask=_profiles()[ident]["mask"])
    validate_asset_snapshot(ident, snapshot)
    return snapshot


def image(
    data_url: str,
    pixel_width: int,
    pixel_height: int,
    width_mm: float = 65.0,
    name: str = "Imported image",
    mask: str | None = None,
) -> dict:
    obj = {
        "id": fresh_id(),
        "type": "image",
        "data_url": data_url,
        "pixel_width": pixel_width,
        "pixel_height": pixel_height,
        "mask": mask,
        "name": name,
        "width_mm": width_mm,
        "flip": "auto",
        "x_align": 0.5,
        "y_align": 0.5,
        "x_offset_mm": 0.0,
    }
    validate_image(obj)
    return obj


def validate_image(obj: dict) -> None:
    if "fixed_size" in obj and obj["fixed_size"] is not True:
        raise DocumentError("Invalid artwork size policy")
    name = obj.get("name")
    if not isinstance(name, str) or not (1 <= len(name) <= 120) or any(ord(c) < 32 for c in name):
        raise DocumentError("Invalid imported-image label")
    w, h = obj.get("pixel_width"), obj.get("pixel_height")
    if (
        type(w) is not int
        or type(h) is not int
        or not (1 <= w <= 4096 and 1 <= h <= 4096 and w * h <= 5_000_000)
    ):
        raise DocumentError("Invalid imported-image dimensions")
    data = obj.get("data_url")
    if (
        not isinstance(data, str)
        or not data.startswith("data:image/png;base64,")
        or len(data) > 11_200_000
    ):
        raise DocumentError("User images must contain bounded embedded PNG data")
    encoded = data[len("data:image/png;base64,") :]
    try:
        binary = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error):
        raise DocumentError("Invalid image encoding") from None
    if len(binary) > MAX_IMAGE_BYTES or len(binary) < 24 or binary[:8] != b"\x89PNG\r\n\x1a\n":
        raise DocumentError("Invalid image PNG data")
    if (int.from_bytes(binary[16:20], "big"), int.from_bytes(binary[20:24], "big")) != (w, h):
        raise DocumentError("Image PNG dimensions disagree with object")
    # One canonical image format: 2D alpha mask is required.
    from .silhouette import validate_mask

    if not validate_mask(obj.get("mask")):
        raise DocumentError("Invalid imported image 2D silhouette mask")
    # All page placement values share the same semantics as existing artwork.
    width = obj.get("width_mm")
    if type(width) not in (int, float) or not math.isfinite(width) or not 6 <= width <= 300:
        raise DocumentError("Invalid image width")
    if obj.get("flip") not in ("auto", "normal", "mirror"):
        raise DocumentError("Invalid image orientation")
    for prop in ("x_align", "y_align"):
        value = obj.get(prop, 0.5)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise DocumentError("Invalid image alignment")
    offset = obj.get("x_offset_mm", 0.0)
    if type(offset) not in (int, float) or not math.isfinite(offset) or not -2000 <= offset <= 2000:
        raise DocumentError("Invalid image horizontal float")
