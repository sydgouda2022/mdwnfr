"""Exercise edits through the editing and layout workers, including history replay."""

import unittest
from copy import deepcopy

from mdwnfr.document import new_document, transaction, word
from mdwnfr.geometry import default_style_profile
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.session import DocumentSession
from mdwnfr.tables import table


class CommandReplayTests(unittest.TestCase):
    def check_round_trip(self, document, action):
        original = deepcopy(document)
        editor = DocumentSession()
        editor.open(document)
        mirror = LayoutDocumentSession()
        mirror.open(deepcopy(document))

        def replay(receipt):
            base = mirror.document["revision"]
            self.assertEqual(receipt["revision"], base + 1)
            self.assertEqual(receipt["change"]["kind"], "update")
            result = mirror.sync(document["id"], base, [{**receipt, "base_revision": base}])
            self.assertEqual(mirror.document, editor.document)
            self.assertEqual(result["layout"], layout_document(editor.document))

        replay(editor.edit(action))
        changed = deepcopy(editor.document)
        self.assertEqual(len(editor.undo), 1)
        replay(editor.history("undo"))
        self.assertEqual(editor.document, {**original, "revision": changed["revision"] + 1})
        replay(editor.history("redo"))
        self.assertEqual(editor.document, {**changed, "revision": changed["revision"] + 2})
        self.assertEqual(document, original)
        return changed

    def test_resize_table_restores_removed_cells_and_reuses_new_ids(self):
        doc = new_document(surface="papyrus")
        grid = table(2, 2)
        doc["items"] = [grid]
        doc = transaction(doc, {
            "op": "set_table_cell", "id": grid["id"], "row": 1, "column": 1,
            "mode": "text", "words": [["𓇋", "𓅓"]],
        })
        changed = self.check_round_trip(doc, {
            "op": "set_table_spec", "id": grid["id"], "rows": 1, "columns": 3,
            "width_mm": 79.125,
        })
        rows = changed["items"][0]["rows"]
        self.assertEqual((len(rows), len(rows[0])), (1, 3))
        self.assertEqual(rows[0][:2], grid["rows"][0])

    def test_mixed_selection_replays_only_requested_heading_changes(self):
        doc = new_document(surface="papyrus")
        doc["style_profile"] = default_style_profile()
        first, second = word(["𓅓"]), word(["𓏏"])
        first["heading"] = "rubric"
        doc["items"] = [first, second]
        changed = self.check_round_trip(doc, {"op": "set_styles", "styles": [
            {"id": second["id"], "heading": "rubric"},
            {"id": first["id"], "color": "#abc", "bold": True},
        ]})
        self.assertEqual(changed["items"][0], {**first, "color": "#abc", "bold": True})
        self.assertEqual(changed["items"][1], {**second, "heading": "rubric"})
