"""Physical print projection: never reflow, mutate, or individually scale artwork.

The input is the complete expanded canonical layout, not a viewport window.
A horizontal cut cannot intersect a text column or a graphical object.
Overlapping horizontal extents become inseparable runs. Future semantic
relationships can extend the same protected runs across multiple objects.
"""
from __future__ import annotations
from copy import deepcopy
from math import isfinite
from .document import SURFACES, DocumentError

EPS = 0.0001
MAX_SHEETS = 500


def _column_bounds(col: dict) -> tuple[float, float]:
    left, right = col["x"], col["x"] + col["width"]
    for item in col["placements"]:
        x = item["x"]
        w = item.get("width_mm",col["width"])
        left, right = min(left, x), max(right, x+w)
    return left, right


def _runs(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    runs = []
    for a, b in sorted(intervals):
        if b-a <= EPS:
            continue
        if runs and a < runs[-1][1]-EPS:
            runs[-1] = (runs[-1][0], max(b, runs[-1][1]))
        else:
            runs.append((a,b))
    return runs


def _slices(width: float, capacity: float, runs: list[tuple[float,float]]) -> list[tuple[float,float]]:
    result = []
    start, index = 0.0, 0
    while start < width-EPS:
        cut = min(width, start+capacity)
        while index < len(runs) and runs[index][1] <= cut+EPS:
            index += 1
        if index < len(runs):
            a, b = runs[index]
            if a+EPS < cut < b-EPS:
                cut = a
        if cut <= start+EPS:
            raise DocumentError("No safe print cut at the selected scale")
        result.append((start,cut))
        if len(result) > MAX_SHEETS:
            raise DocumentError("Print exceeds 500 sheets; choose a larger paper size")
        start = cut
    return result or [(0.0,width)]


def print_plan(layout: dict, paper: str = "A4", orientation: str = "landscape",
               margin_mm: float = 10.0) -> dict:
    if paper not in SURFACES or orientation not in ("portrait","landscape"):
        raise DocumentError("Unsupported print paper or orientation")
    if type(margin_mm) not in (int,float) or not isfinite(margin_mm) or not 0 <= margin_mm <= 40:
        raise DocumentError("Invalid print margin")
    sheet_w,sheet_h = SURFACES[paper]
    if orientation == "portrait":
        sheet_w,sheet_h = sheet_h,sheet_w
    usable_w,usable_h = sheet_w-2*margin_mm,sheet_h-2*margin_mm
    pages = layout["pages"]
    rtl = layout["direction"] == "rtl"
    papyrus = layout["surface"] == "papyrus"
    prepared = []
    positions = {}
    for page in pages:
        for col in page["columns"]:
            for item in col["placements"]:
                w = item.get("width_mm",col["width"])
                positions.setdefault(item["id"], []).append((page["index"],item["x"],item["x"]+w))
    linked_bounds = {}
    for relation in layout.get("relations", []):
        endpoints=positions.get(relation["source_id"], [])+positions.get(relation["target_id"], [])
        if len(endpoints)<2 or len({p for p,_,_ in endpoints})!=1:
            raise DocumentError("Linked objects are not on one source surface")
        linked_bounds.setdefault(endpoints[0][0], []).append((min(a for _,a,_ in endpoints),max(b for _,_,b in endpoints)))
    for page in pages:
        width,height = page["width"],page["height"]
        bounds = [_column_bounds(c) for c in page["columns"]]
        if any(a < -EPS or b > width+EPS for a,b in bounds):
            raise DocumentError("A positioned object extends outside the printable source")
        runs = _runs([(max(0,width-b),min(width,width-a)) if rtl else
                      (max(0,a),min(width,b)) for a,b in bounds+linked_bounds.get(page["index"],[])])
        protected_width = max((b-a for a,b in runs), default=0.0) if papyrus else width
        prepared.append((page,bounds,runs,protected_width))
    scale = min([1.0]+[usable_h/p["height"] for p,_,_,_ in prepared]+
                [usable_w/w for _,_,_,w in prepared if w>0])
    if scale <= 0 or not isfinite(scale):
        raise DocumentError("Invalid print scale")
    sheets = []
    for page,bounds,runs,_ in prepared:
        width=page["width"]
        ranges = _slices(width, usable_w/scale, runs) if papyrus else [(0.0,width)]
        # A protected run may fill the printable width by itself. In that
        # case a cut can isolate a leading or trailing source margin.
        has_content = any(c["placements"] for c in page["columns"]) or bool(page["dividers"])
        # Assign every whole column to exactly one sheet, using its extent.
        for start,end in ranges:
            left,right = (width-end,width-start) if rtl else (start,end)
            cols=[]
            for col,(a,b) in zip(page["columns"],bounds):
                center=(a+b)/2
                logical=width-center if rtl else center
                if not (start-EPS <= logical < end-EPS or
                        end >= width-EPS and start-EPS <= logical <= end+EPS):
                    continue
                if a < left-EPS or b > right+EPS:
                    raise DocumentError("Unsafe print cut through a column")
                out=deepcopy(col)
                out["x"]-=left
                if "composition_x" in out: out["composition_x"]-=left
                for item in out["placements"]:
                    item["x"]-=left
                cols.append(out)
            dividers=[{**d,"x":d["x"]-left} for d in page["dividers"]
                      if left+EPS < d["x"] < right-EPS]
            if papyrus and has_content and not dividers and not any(c["placements"] for c in cols):
                continue
            geometry={"index":len(sheets),"width":right-left,"height":page["height"],
                      "columns":cols,"dividers":dividers}
            sheets.append({"page":geometry,
                           "offset_x_mm":(sheet_w-geometry["width"]*scale)/2,
                           "offset_y_mm":(sheet_h-geometry["height"]*scale)/2})
            if len(sheets)>MAX_SHEETS:
                raise DocumentError("Print exceeds 500 sheets; choose a larger paper size")
    return {"paper":paper,"orientation":orientation,"sheet_width_mm":sheet_w,
            "sheet_height_mm":sheet_h,"scale":scale,"sheets":sheets}
