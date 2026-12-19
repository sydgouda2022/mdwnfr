"""Local square-grid geometry for the continuous-papyrus compositor.

Grid units are engineering coordinates, not claims about historical anatomy.
A register can use the same Grid class with its own physical height and rows.
No rendering, pagination or document mutation belongs here.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

DEFAULT_PAPYRUS_HEIGHT_MM = 300.0
# Provisional engineering default; a historical profile will supply this value.
DEFAULT_GRID_ROWS = 20


def _finite_number(value: float, name: str) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"Invalid {name}")
    return float(value)


@dataclass(frozen=True, slots=True)
class Grid:
    height_mm: float
    rows: int = DEFAULT_GRID_ROWS

    def __post_init__(self) -> None:
        height = _finite_number(self.height_mm, "grid height")
        if height <= 0:
            raise ValueError("Grid height must be positive")
        if type(self.rows) is not int or self.rows <= 0:
            raise ValueError("Grid rows must be a positive integer")
        if not isfinite(height / self.rows) or height / self.rows <= 0:
            raise ValueError("Invalid grid unit")
        object.__setattr__(self, "height_mm", height)

    @property
    def unit_mm(self) -> float:
        return self.height_mm / self.rows

    def to_mm(self, units: float) -> float:
        return _finite_number(_finite_number(units, "grid coordinate") * self.unit_mm,
                              "physical coordinate")

    def to_units(self, mm: float) -> float:
        return _finite_number(_finite_number(mm, "physical coordinate") / self.unit_mm,
                              "grid coordinate")

    def child(self, height_units: float, rows: int | None = None) -> Grid:
        """Create a local grid from a height measured in the parent's units."""
        units = _finite_number(height_units, "child height")
        if not 0 < units <= self.rows:
            raise ValueError("Child grid height must fit the parent")
        return Grid(self.to_mm(units), self.rows if rows is None else rows)


# A snapshot belongs to the document, not to a mutable global catalogue.
# This draft uses the agreed Middle Kingdom reference, but its numerical
# defaults are engineering parameters pending verification against sources.
def default_style_profile() -> dict:
    return {"id": "middle-kingdom-draft-v1", "name": "Middle Kingdom (draft)",
            "period": "middle-kingdom", "status": "provisional",
            "grid_rows": DEFAULT_GRID_ROWS, "reference_unit_mm": 15.0,
            "divider_policy": "occupied-columns"}


def draft_styles() -> list[dict]:
    """Writing grids are authoring choices independent of anatomical endpoints."""
    ruled = default_style_profile()
    styles = [ruled, {**ruled, "id": "middle-kingdom-unruled-draft-v1",
                    "name": "Middle Kingdom (draft, unruled)", "divider_policy": "none"}]
    for rows in (18, 20, 21):
        for policy in ("occupied-columns", "none"):
            title = "ruled" if policy != "none" else "unruled"
            styles.append({**ruled, "id": f"writing-{rows}-{title}-v1", "period": "custom",
                           "status": "custom", "grid_rows": rows, "divider_policy": policy,
                           "name": f"{rows} squares · {title}"})
    styles.append({**ruled, "id": "book-of-dead-rubrics-v1", "period": "book-of-dead",
                   "status": "custom", "name": "Book of the Dead · rubric roles (custom grid)"})
    return styles


def validate_style_profile(profile: dict) -> None:
    required = set(default_style_profile()) - {"divider_policy"}
    if not isinstance(profile, dict) or set(profile) not in (required, required | {"divider_policy"}):
        raise ValueError("Invalid style profile snapshot")
    if divider_policy(profile) not in ("occupied-columns", "none"):
        raise ValueError("Invalid style divider policy")
    for key in ("id", "name", "period"):
        value = profile[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 120:
            raise ValueError("Invalid style profile " + key)
    if profile["status"] not in ("provisional", "custom"):
        raise ValueError("Invalid style profile status")
    rows = profile["grid_rows"]
    if type(rows) is not int or not 8 <= rows <= 80:
        raise ValueError("Profile grid must have 8–80 rows")
    reference = _finite_number(profile["reference_unit_mm"], "profile reference unit")
    if not 5 <= reference <= 40:
        raise ValueError("Profile reference unit must be 5–40 mm")


def document_grid(document: dict) -> Grid:
    if document.get("surface") != "papyrus":
        raise ValueError("Grid requires a papyrus document")
    profile = document.get("style_profile")
    if profile is not None:
        validate_style_profile(profile)
    return Grid(document["papyrus_height_mm"],
                DEFAULT_GRID_ROWS if profile is None else profile["grid_rows"])


def writing_scale(document: dict) -> float:
    """Ratio between the current grid and the stored reference grid.

    The font-size control remains a relative multiplier; unprofiled saved
    documents and physical paper fixtures retain their original geometry.
    """
    profile = document.get("style_profile")
    if document.get("surface") != "papyrus" or profile is None:
        return 1.0
    return document_grid(document).unit_mm / profile["reference_unit_mm"]


# The roles describe the function of the marked words. All retain the
# original glyph size and underlying ink when a role is removed.
RUBRICS = ("rubric", "spell-heading", "opening-formula")


def heading_types(profile: dict | None) -> tuple[str, ...]:
    if not profile:
        return ()
    if profile.get("period") == "book-of-dead":
        return RUBRICS
    if profile.get("period") in ("middle-kingdom", "custom"):
        return ("rubric",)
    return ()


def word_ink_color(item: dict) -> str:
    return "#ac2533" if item.get("heading") in RUBRICS else item.get("color", "#192433")


def divider_policy(profile: dict | None) -> str:
    """Rules belong to the saved style, not independent drawing commands.

    Occupied columns retain the established provisional geometry. Older
    snapshots and unprofiled paper preserve their existing appearance.
    No automatic horizontal rule is inferred merely from a red rubric or
    an independent register. Those require an evidenced profile convention.
    """
    return (profile or {}).get("divider_policy", "occupied-columns")
