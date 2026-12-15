"""Explicit stage composition decisions; no inference from raster bounding boxes.

Anatomical calibration is a standing-equivalent body span expressed in asset
height units. It may exceed one for a seated pose, or be below one for tall
headdresses. A reference body height is specified in local square-grid units.
Importance is semantic metadata, never an implicit size or sorting key.
"""
from __future__ import annotations
from copy import deepcopy
from math import isfinite
from .geometry import document_grid

ROLES=("free","figure","animal","prop")
MEDIA=("ground","water","air","free")
ALIGNMENTS=("free","ground","eyes")
ART_TYPES=("clipart","image")


def default_stage(asset=None):
    asset=asset or {}
    ident=asset.get("id")
    rank=1 if ident in ("amun","amun-ra") else 2 if asset.get("category")=="deities" else None
    return {"importance":rank,"role":"free","medium":"free","scale":1.0,
            "body_span":None,"ground_y":1.0,"eye_y":None,"alignment":"free",
            "line":1.0,"elevation_units":0.0,"follow_owner_scale":False,
            "reference_units":None}


def validate_stage(stage):
    from .document_types import DocumentError
    if not isinstance(stage,dict) or set(stage)-{"adjust"}!=set(default_stage()):
        raise DocumentError("Invalid stage metadata")
    def number(value,lo,hi):
        return type(value) in (float,int) and isfinite(value) and lo<=value<=hi
    if stage["role"] not in ROLES or stage["medium"] not in MEDIA or stage["alignment"] not in ALIGNMENTS:
        raise DocumentError("Invalid stage role, medium or alignment")
    rank=stage["importance"]
    if rank is not None and (type(rank) is not int or not 1<=rank<=100):
        raise DocumentError("Importance must be an integer 1–100 or unset")
    for key,lo,hi in (("scale",.1,2),("ground_y",0,1),("line",0,1),("elevation_units",-80,80)):
        if not number(stage[key],lo,hi):
            raise DocumentError("Invalid stage "+key)
    for key,lo,hi in (("body_span",.05,3),("eye_y",0,1),("reference_units",.5,80)):
        if stage[key] is not None and not number(stage[key],lo,hi):
            raise DocumentError("Invalid stage "+key)
    if stage["alignment"]=="eyes" and stage["eye_y"] is None:
        raise DocumentError("Eye alignment requires an explicit eye anchor")
    if type(stage["follow_owner_scale"]) is not bool:
        raise DocumentError("Invalid owner scale preference")
    if stage["reference_units"] is not None and (stage["role"]!="figure" or stage["body_span"] is None):
        raise DocumentError("Anatomical scale requires calibrated figure geometry")


def asset_ratio(obj):
    """Full artwork height / width, not its anatomical body span."""
    from .document_media import asset_for
    if obj["type"]=="image":
        return obj["pixel_height"]/obj["pixel_width"]
    asset=asset_for(obj)
    return asset["default_height_mm"]/asset["default_width_mm"]


def stage_active(obj):
    s=obj.get("stage")
    return bool(s and (s["alignment"]!="free" or s["reference_units"] is not None))


def aligned_top(stage, *, anchor_offset, anchor_height, group_height, top, bottom, unit):
    """Align the real owner anchor, not the surrounding composite rectangle."""
    from .document_types import DocumentError
    if not stage or stage["alignment"]=="free":
        return None
    anchor=stage["ground_y"] if stage["alignment"]=="ground" else stage["eye_y"]
    line=top+(bottom-top)*stage["line"]-unit*stage["elevation_units"]
    wanted=line-anchor_offset-anchor*anchor_height
    if wanted<top-1e-6 or wanted+group_height>bottom+1e-6:
        raise DocumentError("Stage alignment does not fit the local writing height")
    return max(top,min(bottom-group_height,wanted))


def adjust_items(scope, index, count, reference_units):
    """Return changed records for exactly one explicit contiguous selection.

    Figures with calibrated anatomy use the same reference body scale. The
    rank never enters this equation. Uncalibrated artwork is left untouched.
    Selected attached props/animals may explicitly follow an owner's size
    factor; independently scaled animals and all text retain their dimensions.
    """
    from .document_types import DocumentError
    items=scope["items"]
    if type(index) is not int or type(count) is not int or count<1 or index<0 or index+count>len(items):
        raise DocumentError("Invalid scene selection")
    if type(reference_units) not in (int,float) or not isfinite(reference_units) or not .5<=reference_units<=80:
        raise DocumentError("Reference body height must be 0.5–80 grid units")
    if scope["surface"]!="papyrus":
        raise DocumentError("Stage adjustment requires a papyrus scope")
    unit=document_grid(scope).unit_mm
    selected=deepcopy(items[index:index+count])
    factors={}
    eligible=0
    for obj in selected:
        s=obj.get("stage")
        if obj["type"] not in ART_TYPES or not s or s["role"]!="figure" or s["body_span"] is None:
            continue
        eligible+=1
        factors[obj["id"]]=resize_figure(obj,unit,reference_units)
    if not eligible:
        raise DocumentError("Select at least one anatomically calibrated figure")
    scale_dependents(scope,selected,factors)
    return selected


def resize_figure(obj, unit, reference_units):
    from .document_types import DocumentError
    s=obj["stage"]
    old_width=obj["width_mm"]
    width=unit*reference_units*s["scale"]/(s["body_span"]*asset_ratio(obj))
    if not 6<=width<=300:
        raise DocumentError("Calibrated artwork width outside supported 6–300 mm range")
    obj["width_mm"]=width
    s["reference_units"]=reference_units
    return width/old_width


def scale_dependents(scope, selected, factors, *, protect_fixed=False):
    from .document_types import DocumentError
    by_id={obj["id"]:obj for obj in selected}
    # Graph is validated by the document; a dependent follows only when both
    # it and its direct owner were selected. Iterate the forest in owner order.
    links={r["source_id"]:r for r in scope.get("relations") or []
           if r["source_id"] in by_id and r["target_id"] in by_id}
    children={}
    for ident,r in links.items():
        children.setdefault(r["target_id"],[]).append(ident)
    pending=[ident for ident in by_id if ident not in links]
    cursor=0
    while cursor<len(pending):
        owner=pending[cursor]
        cursor+=1
        for ident in children.get(owner,()):
            pending.append(ident)
            obj=by_id[ident]
            r=links[ident]
            s=obj.get("stage")
            factor=factors.get(owner)
            if ident in factors or r["kind"] not in ("attached","contained") or factor is None:
                continue
            if obj["type"] not in ART_TYPES or not s or s["role"]=="figure" or not s["follow_owner_scale"]:
                continue
            if protect_fixed and obj.get("fixed_size"):
                continue
            width=obj["width_mm"]*factor
            if not 6<=width<=300:
                raise DocumentError("Dependent artwork width outside supported 6–300 mm range")
            obj["width_mm"]=width
            factors[ident]=factor
    if len(pending)!=len(by_id):
        raise DocumentError("Invalid stage relationship cycle")
