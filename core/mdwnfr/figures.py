"""Opt-in scene sizing. Measurements belong to a specific drawing, never a name."""

from __future__ import annotations

from .document_types import DocumentError
from .geometry import document_grid
from .stage import default_stage, resize_figure, scale_dependents

# Version 1. Estimated pixel rows from the top of each 480 px PNG.
# Original entries remain unchanged for portable documents. See docs/FIGURE_COMPOSITION.md.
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
    "amunet": (
        "e7679cb306320e4dfd15be332f6744f63ea041f3d96a6cb1b8d4ff7f975a368a",
        "standing", 98, 105, 477,
    ),
    "anput": (
        "90ee1b66c541a4332d6b95459094d7200ab91d2defcde3528c4a6eabb1058b2b",
        "standing", 108, 115, 477,
    ),
    "anuket": (
        "eb11a640280a568b43141377023f0f9e5740734903aa38c72d0ae2f91268590d",
        "standing", 104, 111, 477,
    ),
    "atum": (
        "9a7ba122864d4573a10c7ed9d1efdfde7eb6eca45fc82fe34fc36c742988d258",
        "standing", 89, 99, 477,
    ),
    "bastet": (
        "d35dbad984667158aabcd5605b9ce7219234bd57525815b36caa116e3680fac6",
        "standing", 90, 101, 477,
    ),
    "bat": (
        "796e732bbd4c0db07a601d2855a476c6fbfbe2412cb72d9ecaa8dc714dc408ae",
        "standing", 98, 105, 477,
    ),
    "geb": (
        "7546e958ce0c291d56f80c9a3fcafb6d0e44ddd16dd4507a461ed4002e19701b",
        "standing", 67, 76, 477,
    ),
    "hapi-offerings": (
        "0a4b33d737310897736f5858821dd044d0e9c063f458c3f89aff55600815f7ed",
        "standing", 95, 103, 477,
    ),
    "hathor-horned": (
        "e0546bacd252fb61ab9e3eca7e9dbbfa167f2310651f779fdd5b7a24f22e6ef7",
        "standing", 125, 131, 477,
    ),
    "hathor-mistress-west": (
        "1a344b9c81a473269d0efbd68d24465cd009f71d5578ec4758cc8e7952fbddb6",
        "standing", 98, 105, 477,
    ),
    "hathor": (
        "e437f3c83a87438feec6d9a100a8ead2a4bb0a18dee88130748e3a0bbbc81ae2",
        "standing", 96, 105, 474,
    ),
    "imhotep": (
        "146cb0f99ea04016f8b6abf1f1be970aa5a9e7b531ad895673e2444f554339c4",
        "standing", 31, 42, 477,
    ),
    "khnum": (
        "21674a689be7ca686bc2c1f0738797c226db01951dbc4bcefce4c0738ecf19e3",
        "standing", 25, 34, 475,
    ),
    "khonsu-falcon": (
        "a3725b4f39ae3e8971ada7fdf76ce39ece08ce4de4fa24341d1518020a595bc7",
        "standing", 86, 99, 477,
    ),
    "khonsu": (
        "90a8a260d036f3b2efb9d6511db375523245664ca606c1a4a661526a61bebcb3",
        "standing", 80, 87, 444,
    ),
    "maahes": (
        "8ec9fa6ac5e9e76ca1417acc2996cea21b7507964e73e73e4b4c9bd9712fbdf9",
        "standing", 47, 57, 477,
    ),
    "maat-alternate": (
        "072f61539a8df756499c335f029daa4adf2ca3c82a8e0134c49ec70127a6869d",
        "standing", 73, 80, 477,
    ),
    "menhit": (
        "62a18f58ccc30cc74cb4651514e3f675feaf9c01d36dae78d49be198fba412b7",
        "standing", 91, 100, 477,
    ),
    "min": (
        "3194eed998c8ae257da50003aaca20218b0c9aa2a1feb1b7ad5e65471580a530",
        "standing", 136, 141, 450,
    ),
    "montu": (
        "5877e48af3c0ebad788b787b1f2da0f778556a2971dc37409239da2a029ae902",
        "standing", 139, 151, 477,
    ),
    "mut": (
        "46fcbbb56d7b2d87c47049df9de9b104797c50eccfdd7f63b8dc7a764e6ea353",
        "standing", 100, 108, 477,
    ),
    "nefertem-lion": (
        "156ef356e1038768f64aefa124287e3811d4f777621f9177967e3c18be0a79e2",
        "standing", 88, 99, 477,
    ),
    "nefertum": (
        "b3c90917bbe7b0b210cfe0aa0a14659b0ee115195b7a7a2efdb536a6c95f9146",
        "standing", 100, 108, 477,
    ),
    "neith": (
        "23d88dc2bba96fca4123747af934bf94d38d8b3cc5d1683651780ffea1518391",
        "standing", 99, 105, 477,
    ),
    "nekhbet-woman": (
        "ddbdfd66b0f16bbc7ea44baa26b08ce612ed71b1ca2cbddcafe7839bc8fddf38",
        "standing", 100, 108, 477,
    ),
    "neper": (
        "0c105562c92f18cf53051d2d772e402a80dab1dd39444b642c7da20f6a22dd68",
        "standing", 27, 37, 477,
    ),
    "nephthys": (
        "b9e84ecbe375c6d16ee5edf343607fdf58575223aa6e5b2ad2ee15cb1df627fb",
        "standing", 85, 92, 477,
    ),
    "nut": (
        "5a30f8393253bb62123884ac2c563fc61d84ef096cdec122a7a533be3afe6c10",
        "standing", 63, 70, 477,
    ),
    "osiris-black": (
        "887472bb253292cc28a4a57d456d0cbe7797252ee6bc7eca1ee6ad94b89b99ed",
        "seated", 121, 131, 474,
    ),
    "pakhet": (
        "696e1ce2815865ac692b160f723740738a7b5d3ffc8663d6350ae96482459a63",
        "standing", 93, 103, 477,
    ),
    "ptah-tatenen-osiris": (
        "1cabe9cd7682be901df434c8a89e244c30054130ca0b03c9a484116a7824adac",
        "seated", 106, 114, 433,
    ),
    "satis": (
        "6b712e6e76d6744d856dff0e9d6f87ad20c0ae8da6f97bfa510ae34a4b13880f",
        "standing", 91, 98, 477,
    ),
    "sekhmet": (
        "02bd1acedcff530184dc8cc86646480f5cfcf0847c3f3bc4aadf8d7a097c9768",
        "standing", 74, 85, 477,
    ),
    "serket": (
        "34a847de15044310b0479a1bcd74a951b43c7a9b6f8abde4a800ab76ad4abfb5",
        "standing", 81, 88, 477,
    ),
    "set": (
        "b454590036119c28025ac9a23f9cd9d911b2eefb829b6919235f9ed30d89503f",
        "standing", 56, 66, 477,
    ),
    "shu": (
        "0255b9b9603eff2ef05684be0632f97b2f7ea53c71bcf49b48943dffeebd250a",
        "standing", 118, 126, 477,
    ),
    "sobek": (
        "36348901cb90ab49630f7df0029d6cc56c0811e2d8713e1b9afc9cb04a5b552c",
        "standing", 122, 129, 477,
    ),
    "tatenen": (
        "0ad31e01d7fa0dc51a9954310ee2cf971fbc12952bc2b3bc854cc5e8b5dcdf4a",
        "standing", 117, 124, 477,
    ),
    "tefnut": (
        "daff460e084d591f8509020eb6498603edbfa1e054d65a78ccb1047664f1b77c",
        "standing", 93, 100, 477,
    ),
    "thoth": (
        "1142505c762f65bcef044bfef9bc55542ee3b3f00afcb3d116477b7ae32ea66b",
        "standing", 8, 18, 475,
    ),
    "wosret": (
        "3ca4dc6ab168c65d566ef8f731da669b28624289df57a1eab006fb79ad08f2c2",
        "standing", 138, 145, 477,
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


def configure_group(scope, action):
    """Record an explicit selection within one writing scope, without moving ink."""
    if scope["surface"] != "papyrus":
        raise DocumentError("Figure adjustment requires a papyrus scope")
    ids = action.get("ids")
    units, placement = action.get("figure_units"), action.get("placement")
    if (
        not isinstance(ids, list)
        or not ids
        or not all(isinstance(key, str) for key in ids)
        or len(set(ids)) != len(ids)
        or type(units) is not int
        or units not in (4, 6, 8)
        or placement not in tuple(PLACEMENTS)
    ):
        raise DocumentError("Invalid figure selection or scale")
    pending = set(ids)
    if any(r["source_id"] in pending for r in scope.get("relations") or []):
        raise DocumentError("Attached figures follow their owners")
    for i, obj in enumerate(scope["items"]):
        if obj["id"] in pending:
            updated = obj.copy()
            configure(updated, units, placement)
            scope["items"][i] = updated
            pending.remove(obj["id"])
    if pending:
        raise DocumentError("Select figures in the current writing area")


def restore_stages(items, stages):
    """History stores only prior stage records, never embedded artwork."""
    from copy import deepcopy

    if not isinstance(stages, dict) or not stages:
        raise DocumentError("Invalid figure history")
    pending = set(stages)
    for i, obj in enumerate(items):
        key = obj["id"]
        if key not in pending:
            continue
        if not measurement(obj):
            raise DocumentError("No figure measurements for this artwork")
        updated = obj.copy()
        if stages[key] is None:
            updated.pop("stage", None)
        else:
            updated["stage"] = deepcopy(stages[key])
        items[i] = updated
        pending.remove(key)
    if pending:
        raise DocumentError("Unknown figure in history")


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
