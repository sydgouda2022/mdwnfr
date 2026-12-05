"""Style snapshots drive live papyrus geometry through canonical edits."""
import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import transaction, word, new_document
from mdwnfr.geometry import default_style_profile
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.session import DocumentSession


class StyleProfileTests(unittest.TestCase):
    def document(self):
        doc = handle({"method": "new"})["document"]
        doc["items"] = [word(["𓅓", "𓏏"])]
        return doc

    def test_profile_snapshots_are_independent(self):
        a, b = self.document(), self.document()
        a["style_profile"]["grid_rows"] = 24
        self.assertEqual(b["style_profile"], default_style_profile())
        imported = handle({"method": "import_document", "document": a})["document"]
        self.assertEqual(imported["style_profile"], a["style_profile"])
        self.assertEqual(imported["items"], a["items"])

    def test_height_and_rows_change_actual_column_width(self):
        doc = self.document()
        baseline = layout_document(doc)["column_width_mm"]
        shorter = transaction(doc, {"op": "set_document", "papyrus_height_mm": 240})
        self.assertAlmostEqual(layout_document(shorter)["column_width_mm"], baseline * .8)
        profile = {**doc["style_profile"], "grid_rows": 25, "status": "custom"}
        changed = transaction(doc, {"op": "set_document", "style_profile": profile})
        self.assertAlmostEqual(layout_document(changed)["column_width_mm"], baseline * .8)
        self.assertEqual(doc["items"], changed["items"])
        profile["grid_rows"] = 30
        self.assertEqual(changed["style_profile"]["grid_rows"], 25)

    def test_profile_edit_undo_redo_and_layout_delta(self):
        doc = self.document()
        session, mirror = DocumentSession(), LayoutDocumentSession()
        session.open(doc)
        mirror.open(deepcopy(doc))
        profile = {**doc["style_profile"], "grid_rows": 25, "status": "custom"}
        result = session.edit({"op":"set_document","style_profile":profile})
        self.assertEqual(result["change"]["properties"]["style_profile"], profile)
        self.assertEqual(session.history("undo")["change"]["properties"]["style_profile"],
                         doc["style_profile"])
        self.assertEqual(session.history("redo")["change"]["properties"]["style_profile"], profile)
        # The layout worker's replay accepts the same canonical property.
        from mdwnfr.layout_sync import _apply_delta_in_place
        shadow = deepcopy(doc)
        _apply_delta_in_place(shadow, result["change"], result["revision"])
        self.assertEqual(shadow["style_profile"], profile)
        self.assertAlmostEqual(layout_document(shadow)["column_width_mm"],
                               layout_document(session.document)["column_width_mm"])

    def test_rejects_invalid_profile(self):
        doc = self.document()
        for rows in (0, True, 7, 81, 20.5):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                transaction(doc, {"op":"set_document","style_profile":{**doc["style_profile"],"grid_rows":rows}})
        self.assertEqual(doc["revision"], 0)

    def test_unprofiled_saved_papyrus_preserves_physical_type(self):
        doc = new_document(surface="papyrus")
        baseline = layout_document(doc)["column_width_mm"]
        resized = transaction(doc, {"op":"set_document","papyrus_height_mm":240})
        self.assertEqual(layout_document(resized)["column_width_mm"], baseline)

    def test_automatic_papyrus_margins_are_reversible(self):
        doc = self.document()
        session = DocumentSession()
        session.open(doc)
        result = session.edit({"op": "set_document", "papyrus_height_mm": 240})
        expected = {key: 14.4 for key in ("top", "bottom", "left", "right")}
        self.assertEqual(result["change"]["properties"]["margins_mm"], expected)
        self.assertEqual(session.document["margins_mm"], expected)
        self.assertEqual(session.document["items"], doc["items"])
        session.history("undo")
        self.assertEqual(session.document["margins_mm"], doc["margins_mm"])
        session.history("redo")
        self.assertEqual(session.document["margins_mm"], expected)


    def test_rubric_is_semantic_reversible_and_keeps_normal_scale(self):
        doc = self.document()
        doc["items"] = [word(["𓅓"]),word(["𓏏"]),word(["𓈖"])]
        session = DocumentSession()
        session.open(doc)
        ids = [w["id"] for w in doc["items"][:2]]
        session.edit({"op":"set_styles","styles":[{"id":i,"heading":"rubric"} for i in ids]})
        changed = deepcopy(session.document)
        self.assertEqual([w.get("heading") for w in changed["items"]],["rubric","rubric",None])
        self.assertEqual([w["color"] for w in changed["items"]],[w["color"] for w in doc["items"]])
        full = layout_document(changed)
        self.assertEqual(full,LayoutDocumentSession().open(changed)["layout"])
        self.assertEqual(full["column_width_mm"],layout_document(doc)["column_width_mm"])
        pos={p["id"]:p for page in full["pages"] for c in page["columns"] for p in c["placements"]}
        self.assertEqual([pos[w["id"]]["color"] for w in doc["items"]],["#ac2533","#ac2533","#192433"])
        self.assertEqual([pos[w["id"]].get("heading") for w in doc["items"]],["rubric","rubric",None])
        self.assertIn(ids[-1],full["pages"][0]["columns"][0]["sector_terminal_ids"])
        session.history("undo")
        self.assertEqual(session.document["items"],doc["items"])
        session.history("redo")
        self.assertEqual(session.document["items"],changed["items"])
        session.edit({"op":"set_styles","styles":[{"id":i,"heading":None} for i in ids]})
        self.assertEqual(session.document["items"],doc["items"])

    def test_unsupported_heading_role_is_atomic(self):
        doc=self.document()
        for role in ("h1","h2","title"):
            with self.assertRaises(ValueError):
                transaction(doc,{"op":"set_styles","styles":[{"id":doc["items"][0]["id"],"heading":role}]})
        self.assertNotIn("heading",doc["items"][0])
