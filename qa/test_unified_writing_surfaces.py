"""Canonical word edits and content-fitted geometry in all writing scopes."""
from copy import deepcopy
import unittest
from mdwnfr.document import new_document, cartouche, register, word, transaction
from mdwnfr.layout import layout_document
from mdwnfr.tables import table
from mdwnfr.cartouches import typeset_cartouche
from mdwnfr.quadrat import compose
from mdwnfr.tables import typeset_table


class UnifiedWritingSurfaces(unittest.TestCase):
    def test_same_size_and_fit(self):
        for direction in ("rtl", "ltr"):
            w = word(["𓅓", "𓏏"])
            q = compose(w["signs"], 12).payload()
            seal = cartouche("vertical", [])
            blank = typeset_cartouche(seal, 12, 12, 120, direction=direction)
            seal["items"] = [w]
            filled = typeset_cartouche(seal, 12, 12, 120, direction=direction)
            self.assertEqual(filled["scale"], 1)
            self.assertEqual(filled["terminal_end"], "bottom")
            seal["items"].append(word(["𓅓"]))
            grown = typeset_cartouche(seal, 12, 12, 120, direction=direction)
            self.assertGreater(grown["height"], filled["height"])
            self.assertLess(blank["height"], grown["height"])
            t = table(2, 2, 120)
            empty = typeset_table(t, 12, 120, None, direction=direction)
            t["rows"][0][0]["items"] = [w, word(["𓅓"])]
            full = typeset_table(t, 12, 120, None, direction=direction)
            self.assertGreater(full["width_mm"], empty["width_mm"])
            for geo in (filled["words"][0], full["cells"][0]["words"][0]):
                actual = geo["quadrat"]
                for a, b in zip(actual["signs"], q["signs"]):
                    for k in ("x", "y", "width", "height"):
                        self.assertEqual(a[k], b[k])
            t["rows"][0][0]["items"] = []
            self.assertEqual(typeset_table(t, 12, 120, None, direction=direction), empty)

    def test_word_edit_in_document_and_level(self):
        for level in (False, True):
            for kind in ("table", "cartouche"):
                doc = new_document("Unified", surface="papyrus")
                item = table(2, 2) if kind == "table" else cartouche("vertical", [])
                block = register(130, 140, fixed_width=True) if level else None
                if block:
                    block["items"] = [item]
                    doc["items"] = [block]
                else:
                    doc["items"] = [item]
                cell = item["rows"][0][0] if kind == "table" else None
                command = {"op": "edit_"+kind+"_words", "id": item["id"], "word_id": None}
                if cell:
                    command.update(row=0, column=0, cell_id=cell["id"])
                def edit(current, **fields):
                    action = {**command, **fields}
                    if block:
                        action = {"op": "edit_register", "id": block["id"], "path": [block["id"]], "command": action}
                    return transaction(current, action)
                def words(current):
                    obj = current["items"][0]["items"][0] if block else current["items"][0]
                    return obj["rows"][0][0]["items"] if cell else obj["items"]
                one = edit(doc, words=[{"signs": ["𓅓"], "color": "#ac2533"}])
                first = deepcopy(words(one)[0])
                two = edit(one, words=[{"signs": ["𓏏"]}])
                changed = edit(two, word_id=first["id"], words=[{"signs": ["𓅓","𓏏"]}])
                self.assertEqual(words(changed)[0]["id"], first["id"])
                self.assertEqual(words(changed)[0]["symbol_ids"][0], first["symbol_ids"][0])
                self.assertEqual(words(changed)[0]["color"], "#ac2533")
                self.assertEqual(words(changed)[1], words(two)[1])
                deleted = edit(changed, word_id=first["id"], words=[])
                self.assertEqual(words(deleted), [words(two)[1]])
                layout_document(deleted)

    def test_overflow_is_atomic(self):
        doc = new_document("Fit", surface="papyrus")
        obj = cartouche("vertical", [])
        doc["items"] = [obj]
        before = deepcopy(doc)
        with self.assertRaisesRegex(ValueError, "Cartouche exceeds"):
            transaction(doc, {"op": "edit_cartouche_words", "id": obj["id"],
                            "word_id": None, "words": [{"signs": ["𓅓"]*20} for _ in range(12)]})
        self.assertEqual(doc, before)
