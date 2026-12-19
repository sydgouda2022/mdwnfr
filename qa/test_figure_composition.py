"""Adjust in a full document, in a level and across the worker boundary."""

import base64
import json
import struct
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from mdwnfr.api import handle
from mdwnfr.document import (
    assert_document,
    clipart,
    portable_document,
    register,
    transaction,
    word,
)
from mdwnfr.figures import LANDMARKS, configure, measurement
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.printing import print_plan
from mdwnfr.session import DocumentSession
from mdwnfr.stage import asset_ratio

ADJUST = {"op": "adjust_document", "flow_ranges": True}


def scene(*items):
    return {**handle({"method": "new"})["document"], "items": list(items)}


def measured(name="amun", units=6, placement="free", width=18):
    obj = {**clipart(name, width), "fixed_size": True}
    configure(obj, units, placement)
    return obj


def relation(source, target, kind="label", x=0.2, y=0.1, **kwargs):
    return dict(
        source_id=source["id"],
        target_id=target["id"],
        kind=kind,
        anchor=dict(x=x, y=y),
        **kwargs,
    )


def positions(layout):
    return {
        p["id"]: p
        for page in layout["pages"]
        for col in page["columns"]
        for p in col["placements"]
    }


def body(art):
    return art["width_mm"] * asset_ratio(art) * art["stage"]["body_span"]


class FigureComposition(unittest.TestCase):
    def test_all_measured_figures_share_scale_and_alignment(self):
        for placement in ("ground", "platform", "eyes"):
            with self.subTest(placement=placement):
                doc = scene(*(clipart(name) for name in LANDMARKS))
                choices = {
                    "op": "set_figure_group", "figure_units": 6, "placement": placement,
                    "ids": [obj["id"] for obj in doc["items"]],
                }
                pending = transaction(doc, choices)
                adjusted = transaction(pending, ADJUST)
                pos = positions(layout_document(adjusted))
                self.assertEqual(len(pos), len(LANDMARKS))
                for obj in adjusted["items"]:
                    box, stage = pos[obj["id"]], obj["stage"]
                    anchor = stage["eye_y"] if placement == "eyes" else stage["ground_y"]
                    expected = {"ground": 267, "platform": 252, "eyes": 123.6}[placement]
                    self.assertAlmostEqual(body(obj), 90)
                    self.assertAlmostEqual(box["y"] + box["height"] * anchor, expected, places=4)
                self.assertIs(transaction(adjusted, ADJUST), adjusted)

    def test_group_alignment_in_both_directions(self):
        for direction in ("ltr", "rtl"):
            doc = scene(*(clipart(key) for key in ("thoth", "osiris-black", "amun", "min")))
            doc["direction"] = direction
            choices = {"op": "set_figure_group", "figure_units": 6, "placement": "eyes",
                       "ids": [obj["id"] for obj in doc["items"]]}
            pending = transaction(doc, choices)
            adjusted = transaction(pending, ADJUST)
            pos = positions(layout_document(adjusted))
            for i, obj in enumerate(adjusted["items"]):
                self.assertAlmostEqual(body(obj), 90)
                self.assertEqual(obj["stage"]["importance"], doc["items"][i]["stage"]["importance"])
                box = pos[obj["id"]]
                self.assertAlmostEqual(box["y"] + box["height"] * obj["stage"]["eye_y"],
                                       18 + 264 * 0.4, places=4)
            self.assertIs(transaction(adjusted, ADJUST), adjusted)

    def test_group_rejects_mixed_invalid_choices_atomically(self):
        a, b, prop = clipart("amun"), clipart("thoth"), clipart("ankh")
        doc = scene(a, b, prop)
        doc["relations"] = [relation(b, a, "attached", 1, 0)]
        session = DocumentSession()
        session.open(doc)
        original = deepcopy(doc)
        command = {"op": "set_figure_group", "figure_units": 4, "placement": "ground",
                   "ids": [a["id"]]}
        for invalid in ({"ids": []}, {"ids": [a["id"], b["id"]]}, {"ids": [a["id"], prop["id"]]},
                        {"ids": [a["id"], a["id"]]}, {"ids": [a["id"], "missing"]},
                        {"figure_units": True}, {"placement": ["ground"]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                session.edit({**command, **invalid})
            self.assertEqual(session.document, original)
            self.assertEqual(len(session.undo), 0)

    def test_group_stays_in_its_level_and_undo_restores_individual_choices(self):
        a, b = measured("amun", 8, "platform"), clipart("thoth", 12)
        level = register(120, items=[a, b])
        outside = clipart("amun")
        doc = scene(outside, level)
        session = DocumentSession()
        session.open(doc)
        group = {"op": "set_figure_group", "ids": [a["id"], b["id"]],
                 "figure_units": 4, "placement": "ground"}
        command = {"op": "edit_register", "id": level["id"], "path": [level["id"]],
                   "command": group}
        session.edit(command)
        self.assertIsNone(session.edit(command)["change"])
        session.edit(ADJUST)
        changed = deepcopy(session.document["items"])
        self.assertEqual(changed[0], outside)
        for obj in changed[1]["items"]:
            self.assertAlmostEqual(body(obj), 24)
        for _ in range(2):
            session.history("undo")
        self.assertEqual(session.document["items"], doc["items"])
        for _ in range(2):
            session.history("redo")
        self.assertEqual(session.document["items"], changed)

    def test_pose_crowns_platform_and_eye_line(self):
        for direction in ("rtl", "ltr"):
            doc = scene(
                measured("amun", 6, "eyes"),
                measured("tefnut-seated", 6, "eyes"),
                measured("horus-anthropic", 4, "ground"),
                measured("osiris", 6, "platform"),
            )
            doc["direction"] = direction
            adjusted = transaction(doc, ADJUST)
            pos = positions(layout_document(adjusted))
            anchors = []
            for art, height in zip(adjusted["items"], [90, 90, 60, 90]):
                p = pos[art["id"]]
                stage = art["stage"]
                self.assertAlmostEqual(body(art), height)
                y = (
                    stage["eye_y"]
                    if stage["alignment"] == "eyes"
                    else stage["ground_y"]
                )
                anchors.append(p["y"] + y * p["height"])
            self.assertAlmostEqual(anchors[0], anchors[1], places=4)
            self.assertAlmostEqual(anchors[2] - anchors[3], 15, places=4)
            self.assertIs(transaction(adjusted, ADJUST), adjusted)

    def test_joint_adjustment_replay_and_history(self):
        caption = word(["𓅓"])
        child = register(120, items=[measured("isis"), caption])
        local = child["items"][0]
        child["relations"] = [relation(caption, local, pending=True)]
        art = measured()
        fixed = clipart("maat", 27)
        skipped = clipart("ankh", 12)
        doc = scene(art, child, fixed, skipped, word(["𓏏"]))
        original = deepcopy(doc)
        session = DocumentSession()
        session.open(doc)
        mirror = LayoutDocumentSession()
        mirror.open(deepcopy(doc))

        def replay(receipt):
            base = receipt["revision"] - 1
            actual = mirror.sync(
                doc["id"],
                base,
                [
                    {
                        "document_id": doc["id"],
                        "base_revision": base,
                        "revision": receipt["revision"],
                        "change": receipt["change"],
                    }
                ],
            )["layout"]
            self.assertEqual(actual, layout_document(session.document))

        receipt = session.edit(ADJUST)
        replay(receipt)
        changed = deepcopy(session.document)
        self.assertEqual(doc, original)
        self.assertEqual(len(session.undo), 1)
        self.assertAlmostEqual(body(changed["items"][0]), 90)
        self.assertAlmostEqual(body(changed["items"][1]["items"][0]), 36)
        self.assertEqual(changed["items"][2:], doc["items"][2:])
        scopes = {tuple(r["path"]): r for r in receipt["adjustment_report"]}
        self.assertEqual(scopes[()]["figures"], [art["id"]])
        self.assertEqual(scopes[()]["fixed"], [fixed["id"]])
        self.assertEqual(scopes[()]["unavailable"], [skipped["id"]])
        self.assertEqual(scopes[child["id"],]["links"], [caption["id"]])
        self.assertEqual(scopes[child["id"],]["figures"], [local["id"]])
        self.assertIsNone(session.edit(ADJUST)["change"])
        replay(session.history("undo"))
        self.assertEqual(session.document["items"], original["items"])
        replay(session.history("redo"))
        self.assertEqual(session.document["items"], changed["items"])

    def test_manual_width_and_keep_size_override_the_request(self):
        obj = {**clipart("amun", 22), "fixed_size": True}
        s = DocumentSession()
        s.open(scene(obj))

        def change(**kwargs):
            s.edit({"op": "set_clipart", "id": obj["id"], **kwargs})

        change(figure_units=6, placement="ground")
        self.assertEqual(s.document["items"][0]["width_mm"], 22)
        s.edit(ADJUST)
        adjusted = deepcopy(s.document["items"])
        for command in (dict(width_mm=17), dict(figure_units=None)):
            change(**command)
            self.assertNotIn("adjust", s.document["items"][0]["stage"])
            self.assertIsNone(s.edit(ADJUST)["change"])
            s.history("undo")
            self.assertEqual(s.document["items"], adjusted)

    def test_follower_graph_and_fixed_exception(self):
        owner = measured()
        prop = clipart("bennu", 12)
        prop["stage"].update(role="animal", follow_owner_scale=True)
        protected = {**clipart("ankh", 10), "fixed_size": True}
        protected["stage"].update(role="prop", follow_owner_scale=True)
        doc = scene(owner, prop, protected)
        doc["relations"] = [
            relation(prop, owner, "attached", 1, 0.2),
            relation(protected, owner, "contained"),
        ]
        adjusted = transaction(doc, ADJUST)
        a, b, c = adjusted["items"]
        self.assertAlmostEqual(b["width_mm"] / 12, a["width_mm"] / 18)
        self.assertEqual(protected, c)
        self.assertIs(transaction(adjusted, ADJUST), adjusted)

    def test_impossible_child_rolls_back_all_scopes_and_redo(self):
        good = register(120, items=[measured()])
        small = register(40, items=[measured("isis", 4, width=7)])
        doc = scene(good, small)
        s = DocumentSession()
        s.open(doc)
        s.edit({"op": "set_document", "direction": "ltr"})
        s.history("undo")
        original = deepcopy(s.document)
        with self.assertRaisesRegex(
            ValueError, small["id"] + ".*" + small["items"][0]["id"]
        ):
            s.edit(ADJUST)
        self.assertEqual(s.document, original)
        self.assertEqual((len(s.undo), len(s.redo)), (0, 1))

    def test_every_calibration_survives_portable_export_and_print(self):
        for name, (digest, *_) in LANDMARKS.items():
            with self.subTest(name=name):
                raw = (
                    Path(__file__).resolve().parents[1]
                    / "web"
                    / "artwork"
                    / (name + ".png")
                ).read_bytes()
                w, h = struct.unpack(">II", raw[16:24])
                data = dict(
                    data_url="data:image/png;base64," + base64.b64encode(raw).decode(),
                    pixel_width=w,
                    pixel_height=h,
                    source_sha256=digest,
                    sha256=digest,
                )
                doc = portable_document(scene(measured(name)), {name: data})
                with patch(
                    "mdwnfr.document_media.artwork_catalog",
                    side_effect=AssertionError("missing catalog"),
                ):
                    adjusted = transaction(doc, ADJUST)
                    imported = handle(
                        {
                            "method": "import_document",
                            "document": json.loads(json.dumps(adjusted)),
                        }
                    )["document"]
                    self.assertEqual(imported["items"], adjusted["items"])
                    self.assertIs(transaction(imported, ADJUST), imported)
                    layout = layout_document(imported)
                    self.assertTrue(print_plan(layout)["sheets"])
                    self.assertEqual(
                        layout["pages"], layout_document(adjusted)["pages"]
                    )

    def test_strict_version_and_snapshot(self):
        for key, bad in (
            ("version", True),
            ("units", 5),
            ("body_span", 0.9),
            ("placement", "bad"),
            ("sha256", "0" * 64),
        ):
            obj = measured()
            obj["stage"]["adjust"][key] = bad
            with self.assertRaisesRegex(ValueError, "calibration"):
                assert_document(scene(obj))
        self.assertIsNone(
            measurement({**clipart("amun"), "asset_snapshot": {"sha256": "f" * 64}})
        )
        with self.assertRaisesRegex(ValueError, "measurements"):
            configure(clipart("ankh"), 4, "eyes")

    def test_65_word_caption_in_root_and_three_nested_levels(self):
        for direction in ("rtl", "ltr"):
            for nested in (False, True):
                with self.subTest(direction=direction, nested=nested):
                    art = measured("amun", 6, "ground")
                    words = [word(["𓅓"]) for _ in range(65)]
                    links = [relation(w, art, "speech", pending=True) for w in words]
                    contents = [art, *words]
                    levels = []
                    for height in (120, 180, 240) if nested else ():
                        level = register(height, items=contents, direction=direction)
                        levels.append(level)
                        contents = [level]
                    doc = scene(*contents)
                    doc["direction"] = direction
                    owner = doc
                    for _ in levels:
                        owner = owner["items"][0]
                    owner["relations"] = links
                    adjusted = transaction(doc, ADJUST)
                    self.assertIs(transaction(adjusted, ADJUST), adjusted)
                    full = layout_document(adjusted)
                    mirror = LayoutDocumentSession().open(deepcopy(adjusted))
                    self.assertEqual(mirror["layout"], full)
                    reopened = handle({"method": "import_document", "document": deepcopy(adjusted)})
                    self.assertEqual(layout_document(reopened["document"])["pages"], full["pages"])
                    scope = adjusted
                    for level in reversed(levels):
                        full = {"pages": [positions(full)[level["id"]]["register"]]}
                        scope = scope["items"][0]
                    placed = [p["id"] for page in full["pages"]
                              for col in page["columns"] for p in col["placements"]]
                    self.assertCountEqual(placed, [art["id"], *(w["id"] for w in words)])
                    self.assertFalse(any(link.get("pending") for link in scope["relations"]))
                    self.assertCountEqual([link["source_id"] for link in scope["relations"]],
                                          [w["id"] for w in words])

    def test_42_equal_judges_at_both_scales(self):
        # Stand-ins exercise equality and packing without inventing judge iconography.
        for nested in (False, True):
            judges = [measured("maat", 6, "ground") for _ in range(42)]
            doc = scene(register(180, items=judges)) if nested else scene(*judges)
            adjusted = transaction(doc, ADJUST)
            layout = layout_document(adjusted)
            if nested:
                page = positions(layout)[doc["items"][0]["id"]]["register"]
                layout = {"pages": [page]}
            pos = positions(layout)
            self.assertEqual(set(pos), {j["id"] for j in judges})
            self.assertEqual(len({(p["width_mm"], p["y"]) for p in pos.values()}), 1)
            self.assertIs(transaction(adjusted, ADJUST), adjusted)

    def test_vertical_drag_releases_alignment_and_undo_restores_it(self):
        s = DocumentSession()
        art = measured(placement="platform")
        s.open(transaction(scene(art), ADJUST))
        initial = deepcopy(s.document["items"])
        s.edit({"op": "relocate_clipart", "id": art["id"], "index": 0, "y_align": 0.25})
        moved = deepcopy(s.document["items"])
        self.assertEqual(moved[0]["stage"]["adjust"]["placement"], "free")
        self.assertIsNone(s.edit(ADJUST)["change"])
        s.history("undo")
        self.assertEqual(s.document["items"], initial)
        s.history("redo")
        self.assertEqual(s.document["items"], moved)

    def test_independent_level_style_survives_reopen(self):
        from mdwnfr.geometry import draft_styles

        original, unruled = draft_styles()[:2]
        level = register(120, items=[word(["𓏏"]) for _ in range(45)])
        doc = scene(level)
        s = DocumentSession()
        s.open(doc)
        s.edit(
            dict(
                op="edit_register",
                id=level["id"],
                path=[level["id"]],
                command=dict(op="set_document", style_profile=unruled),
            )
        )
        self.assertEqual(s.document["style_profile"], original)
        self.assertEqual(s.document["items"][0]["style_profile"], unruled)
        adjusted = layout_document(s.document)["pages"]
        self.assertFalse(
            positions({"pages": adjusted})[level["id"]]["register"]["dividers"]
        )
        s.history("undo")
        self.assertEqual(
            layout_document(s.document)["pages"], layout_document(doc)["pages"]
        )
        s.history("redo")
        imported = handle(
            {"method": "import_document", "document": deepcopy(s.document)}
        )["document"]
        self.assertEqual(layout_document(imported)["pages"], adjusted)

    def test_role_sizes_speech_and_annotation_in_both_scopes(self):
        # Geometry stand-ins only. The author chooses each size independently.
        for nested in (False, True):
            king = measured("horus-anthropic", 8, "ground")
            servant = measured("isis", 4, "ground")
            captive = {**clipart("ptah", 13), "fixed_size": True}
            speaker = measured("amun-ra", 6)
            diagram = {**clipart("ankh", 18), "fixed_size": True}
            label, speech = word(["𓅓"]), word(["𓏏"])
            items = [servant, king, captive, speaker, speech, diagram, label]
            links = [
                relation(speech, speaker, "speech", pending=True),
                relation(label, diagram, "describes", x=1.5, y=0.2, flow=False),
            ]
            if nested:
                level = register(180, items=items)
                level["relations"] = links
                doc = scene(level)
            else:
                doc = scene(*items)
                doc["relations"] = links
            adjusted = transaction(doc, ADJUST)
            scope = adjusted["items"][0] if nested else adjusted
            stream = scope["items"]
            self.assertAlmostEqual(body(stream[1]), 2 * body(stream[0]))
            self.assertEqual(stream[2], captive)
            self.assertEqual(stream[4:], items[4:])
            self.assertEqual(scope["relations"][1], links[1])
            self.assertFalse(scope["relations"][0].get("pending"))
            layout = layout_document(adjusted)
            self.assertTrue(print_plan(layout)["sheets"])
            if nested:
                layout = {"pages": [positions(layout)[level["id"]]["register"]]}
            placed = positions(layout)
            self.assertFalse(
                any(p.get("linked_text_conflict") for p in placed.values())
            )
            self.assertEqual(set(placed), {item["id"] for item in items})
            self.assertIs(transaction(adjusted, ADJUST), adjusted)

    def test_fixed_artwork_cannot_be_replaced_by_adjustment_patch(self):
        art = clipart("maat", 20)
        with self.assertRaises(ValueError):
            transaction(
                scene(art),
                dict(
                    op="restore_adjustment",
                    updates=[dict(index=0, object={**art, "width_mm": 30})],
                ),
            )
