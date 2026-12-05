"""First composition-foundation acceptance tests."""
import unittest
from mdwnfr.api import handle
from mdwnfr.document import new_document, transaction, word
from mdwnfr.geometry import Grid


class PapyrusFoundationTests(unittest.TestCase):
    def test_authoring_rpc_creates_continuous_papyrus(self):
        doc = handle({"method": "new", "name": "Papyrus"})["document"]
        self.assertEqual(doc["surface"], "papyrus")
        self.assertEqual(doc["papyrus_height_mm"], 300)
        self.assertEqual(doc["direction"], "rtl")
        self.assertEqual(doc["items"], [])
        self.assertEqual(handle({"method": "papyrus_grid", "document": doc})["grid"],
                         {"height_mm": 300.0, "rows": 20, "unit_mm": 15.0})

    def test_height_edit_recalculates_grid_without_replacing_text(self):
        doc = handle({"method": "new"})["document"]
        doc["items"] = [word(["𓅓", "𓏏"])]
        changed = transaction(doc, {"op": "set_document", "papyrus_height_mm": 240})
        self.assertEqual(changed["items"], doc["items"])
        self.assertEqual(handle({"method": "papyrus_grid", "document": changed})["grid"]["unit_mm"], 12)
        self.assertEqual(doc["papyrus_height_mm"], 300)

    def test_child_uses_independent_local_scale(self):
        parent = Grid(300, 30)
        child = parent.child(10, rows=20)
        self.assertEqual(parent.unit_mm, 10)
        self.assertEqual(child.height_mm, 100)
        self.assertEqual(child.unit_mm, 5)
        self.assertEqual(child.to_mm(2.5), 12.5)
        self.assertEqual(child.to_units(12.5), 2.5)

    def test_invalid_geometry_rejected(self):
        for h, rows in [(0, 20), (-1, 20), (float("nan"), 20), (300, 0),
                        (300, True), (300, 20.5)]:
            with self.subTest(h=h, rows=rows), self.assertRaises(ValueError):
                Grid(h, rows)
        with self.assertRaises(ValueError):
            Grid(300).child(21)
        with self.assertRaises(ValueError):
            Grid(300).to_mm(float("inf"))

    def test_existing_paper_document_not_silently_converted(self):
        doc = new_document(surface="A4")
        restored = handle({"method": "import_document", "document": doc})["document"]
        self.assertEqual(restored["surface"], "A4")
        with self.assertRaises(ValueError):
            handle({"method": "papyrus_grid", "document": restored})
