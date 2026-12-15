"""Opt-in scene sizing. Measurements belong to a specific drawing, never a name."""

from __future__ import annotations

from .document_types import DocumentError
from .geometry import document_grid
from .stage import default_stage, resize_figure, scale_dependents

# Version 1. Pixel rows from the top of the 480 px PNG, see docs/FIGURE_COMPOSITION.md.
# Digest, pose, brow/hairline boundary, eye centre, sole.
LANDMARKS = {
    "amun": (
        "1dfce365bd03d3f101ff37674eedbd97b1729f6188985a45819c892d8cd7714c",
        "standing",
        149,
        156,
        477,
    ),
    "amun-ra": (
        "3edad4b43b05582a3eacdcc4efe4c8115705d89860175d143fb294f41b50cf09",
        "standing",
        89,
        100,
        477,
    ),
    "horus-anthropic": (
        "a73a9cc560f9d6fb8c0e94d60ec64a3150b9f3d03e43f269f2e277cb77acc712",
        "standing",
        80,
        91,
        477,
    ),
    "isis": (
        "61b9cd5143b8fcf7f8e45c56908c0e7a538ac79073d91b0be78ff4a513559c5d",
        "standing",
        88,
        102,
        477,
    ),
    "maat": (
        "8e4cc0666f3c081ef0c81271801032ee5ec4f6711436f710140c172aecf58241",
        "standing",
        84,
        98,
        477,
    ),
    "osiris": (
        "5d1a629096d04f158fedf8439967e40ebdc696b65453110988a3a0d82642c05f",
        "standing",
        79,
        90,
        460,
    ),
    "ptah": (
        "ebecf088ad2dd5fee54c9a46ac4ab124cebc224ca51873b45f6b4c6a965f0d22",
        "standing",
        26,
        38,
        477,
    ),
    "tefnut-seated": (
        "16a3a1c45509147b645f256418a124653c155eb80a66e3f7490f09c4618eb134",
        "seated",
        93,
        103,
        476,
    ),
}
PLACEMENTS = {
    # alignment, line as a fraction of usable height, lift in local squares
    "free": ("free", 1, 0),
    "ground": ("ground", 1, 1),
    "platform": ("ground", 1, 2),
    "eyes": ("eyes", 0.4, 0),
}


def measurement(obj):
    from .document_media import artwork_catalog

    if obj["type"] != "clipart":
        return None
    ident = obj["artwork_id"]
    row = LANDMARKS.get(ident)
    if not row:
        return None
    asset = obj.get("asset_snapshot") or artwork_catalog().get(ident)
    if not asset or asset["sha256"] != row[0]:
        return None
    digest, pose, brow, eye, sole = row
    return dict(
        version=1,
        sha256=digest,
        pose=pose,
        eye_y=eye / 480,
        ground_y=sole / 480,
        body_span=(sole - brow) / 480 * (18 / 14 if pose == "seated" else 1),
    )


def validate_policy(obj):
    policy = obj.get("stage", {}).get("adjust")
    if "adjust" not in obj.get("stage", {}):
        return
    expected = measurement(obj)
    if (
        not expected
        or not isinstance(policy, dict)
        or type(policy.get("version")) is not int
        or type(policy.get("units")) is not int
        or policy["units"] not in (4, 6, 8)
        or policy.get("placement") not in tuple(PLACEMENTS)
        or policy
        != {**expected, "units": policy["units"], "placement": policy["placement"]}
    ):
        raise DocumentError("Invalid or unavailable figure calibration")


def configure(obj, units, placement):
    stage = dict(obj.get("stage") or default_stage())
    if units is None:
        if stage.pop("adjust", None) is not None:
            stage.update(
                reference_units=None, alignment="free", line=1, elevation_units=0
            )
    else:
        profile = measurement(obj)
        if not profile:
            raise DocumentError("No figure measurements for this artwork")
        stage["adjust"] = {**profile, "units": units, "placement": placement}
    obj["stage"] = stage
    validate_policy(obj)


def plan_figures(scope):
    """Copy only records that may change, then scale explicit followers once."""
    items = scope["items"]
    figures = [
        i
        for i, item in enumerate(items)
        if item["type"] == "clipart" and "adjust" in item.get("stage", {})
    ]
    if not figures:
        return
    if scope["surface"] != "papyrus":
        raise DocumentError("Figure adjustment requires a papyrus scope")
    unit = document_grid(scope).unit_mm
    sources = {r["source_id"] for r in scope.get("relations") or []}
    factors = {}
    for i in figures:
        obj = items[i]
        validate_policy(obj)
        stage = dict(obj["stage"])
        policy = stage["adjust"]
        align, line, elevation = PLACEMENTS[policy["placement"]]
        if align != "free" and obj["id"] in sources:
            raise DocumentError("An attached figure needs free placement")
        stage.update(
            role="figure",
            scale=1,
            alignment=align,
            line=line,
            elevation_units=elevation,
            **{k: policy[k] for k in ("body_span", "ground_y", "eye_y")},
        )
        items[i] = {**obj, "stage": stage}
        factors[obj["id"]] = resize_figure(items[i], unit, policy["units"])
    for i, obj in enumerate(items):
        if obj["type"] in ("clipart", "image") and obj.get("stage", {}).get(
            "follow_owner_scale"
        ):
            items[i] = obj.copy()
    scale_dependents(scope, items, factors, protect_fixed=True)


def valid_adjustment(old, new):
    if old["type"] == "register":
        return new.get("type") == "register"
    if old["type"] not in ("clipart", "image") or not isinstance(
        new.get("stage"), dict
    ):
        return False
    stage = old.get("stage", {})
    if "adjust" not in stage:
        return bool(
            stage.get("follow_owner_scale")
            and not old.get("fixed_size")
            and old == {**new, "width_mm": old["width_mm"]}
        )
    # Only stage results and physical width may change on a graphical record.
    return old.get("stage", {}).get("adjust") == new.get("stage", {}).get(
        "adjust"
    ) and {k: v for k, v in old.items() if k not in ("width_mm", "stage")} == {
        k: v for k, v in new.items() if k not in ("width_mm", "stage")
    }


def adjustment_report(before, after, path=()):
    """Stable IDs, not copies of image payloads, cross the worker boundary."""
    scopes = []
    figures, followers, fixed, unavailable = [], [], [], []
    previous = {r["source_id"]: r for r in before.get("relations") or []}
    links = [
        r["source_id"]
        for r in after.get("relations") or []
        if previous.get(r["source_id"]) != r
    ]
    for old, obj in zip(before["items"], after["items"]):
        ident = obj["id"]
        if obj["type"] == "register":
            scopes.extend(adjustment_report(old, obj, (*path, ident)))
        elif obj["type"] in ("clipart", "image"):
            if obj != old:
                (figures if obj.get("stage", {}).get("adjust") else followers).append(
                    ident
                )
            elif not obj.get("stage", {}).get("adjust"):
                (fixed if measurement(obj) else unavailable).append(ident)
    if figures or followers or fixed or unavailable or links:
        scopes.append(
            dict(
                path=list(path),
                figures=figures,
                followers=followers,
                fixed=fixed,
                unavailable=unavailable,
                links=links,
            )
        )
    return scopes
