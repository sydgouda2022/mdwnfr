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
