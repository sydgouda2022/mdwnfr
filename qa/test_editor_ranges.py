from base64 import b64encode
from copy import deepcopy
from io import BytesIO
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

from mdwnfr.api import handle
from mdwnfr.document import new_document, cartouche, word
from mdwnfr.geometry import draft_styles, document_grid
from mdwnfr.name_rules import CATALOG, NAMES
from mdwnfr.quadrat import compose
from mdwnfr.session import DocumentSession
from mdwnfr.tables import table, evaluate_table


class EditorRanges(unittest.TestCase):
    def open_item(self, item):
        self.session = DocumentSession()
        doc = new_document(surface="papyrus")
        doc["items"] = [item]
        self.session.open(doc)

    def test_table_reference_replay(self):
        t = table(2, 3)
        self.open_item(t)
        edit = lambda op, **args: self.session.edit(dict(op=op, id=t["id"], **args))
        for row, col, formula in [(0,0,"=2"),(1,0,"=4"),(0,1,"=a1+1"),
                                  (1,1,"=SUM(A1:A2)"),(0,2,"=B1+1")]:
            edit("set_table_cell", row=row, column=col, mode="formula", formula=formula)
        current = lambda: self.session.document["items"][0]
        edit("table_insert_row", index=0)
        self.assertEqual(evaluate_table(current())[1,1], 3)
        edit("table_insert_column", index=0)
        self.assertEqual(evaluate_table(current())[1,2], 3)
        edit("table_insert_row", index=2)
        self.assertEqual(current()["rows"][3][2]["formula"], "=SUM(B2:B4)")
        self.assertEqual(evaluate_table(current())[3,2], 6)
        before = deepcopy(current())
        edit("table_delete_row", index=2)
        self.assertEqual(current()["rows"][2][2]["formula"], "=SUM(B2:B3)")
        self.session.history("undo")
        self.assertEqual(current(), before)
        edit("table_delete_column", index=1)
        for c in (1,2):
            self.assertIn("#REF!", evaluate_table(current())[1,c])
        self.session.history("undo")
        self.assertEqual(current(), before)
        self.session.history("redo")
        self.assertIn("#REF!", evaluate_table(current())[1,2])

    def test_nested_splice_stale_selection_and_replay(self):
        for owner in (table(), cartouche("vertical", [])):
            is_table = owner["type"] == "table"
            target = owner["rows"][0][0] if is_table else owner
            target["items"] = [word([s]) for s in "𓅓𓈖"]
            original = deepcopy(owner)
            self.open_item(owner)
            command = dict(op="edit_"+owner["type"]+"_words", id=owner["id"])
            if is_table:
                command.update(row=0,column=0,cell_id=target["id"])
            def items():
                obj = self.session.document["items"][0]
                return (obj["rows"][0][0] if is_table else obj)["items"]
            self.session.edit(dict(command, index=1, selected_ids=[], words=[word(["𓂋"])]))
            self.assertEqual([w["signs"][0] for w in items()],list("𓅓𓂋𓈖"))
            ids = [w["id"] for w in items()[:2]]
            action = dict(command,index=0,word_id=ids[0],selected_ids=ids,words=[])
            with self.assertRaises(ValueError):
                self.session.edit(dict(action,index=1))
            self.session.edit(action)
            self.assertEqual(items(), target["items"][1:])
            self.session.history("undo")
            self.session.history("undo")
            self.assertEqual(self.session.document["items"][0],original)

    def test_grid_choices_and_catalog(self):
        self.assertEqual(len(CATALOG),sum(len(row)-2 for row in NAMES))
        for profile in draft_styles()[2:]:
            doc = new_document(surface="papyrus")
            doc["style_profile"] = profile
            self.assertIn(document_grid(doc).rows,(18,20,21))
            self.assertEqual(profile["status"],"custom")

    def test_spell_roles_keep_ordinary_ink_for_removal(self):
        from mdwnfr.geometry import word_ink_color
        doc = new_document(surface="papyrus")
        doc["style_profile"] = draft_styles()[-1]
        w = word(["𓅓"], color="#123456")
        doc["items"] = [w]
        session = DocumentSession()
        session.open(doc)
        for role in ("spell-heading","opening-formula",None):
            session.edit({"op":"set_styles","styles":[{"id":w["id"],"heading":role}]})
            item = session.document["items"][0]
            self.assertEqual(word_ink_color(item),"#ac2533" if role else "#123456")
            self.assertEqual(item["color"],"#123456")

    def test_overlay_preserves_input_order(self):
        for text in ("𓎛𓂝","𓂝𓎛"):
            q = compose(list(text),14)
            self.assertEqual([s.sign for s in q.signs],list(text))
            for atom in q.signs:
                single = compose([atom.sign],14).signs[0]
                self.assertEqual((atom.width,atom.height),(single.width,single.height))
            a,b = q.signs
            self.assertAlmostEqual(a.x+a.width/2,b.x+b.width/2)
            self.assertAlmostEqual(a.y+a.height/2,b.y+b.height/2)
            self.assertEqual(sorted(s.paint_order for s in q.signs),[0,1])

    def test_insertion_keeps_a_full_gap_from_the_host_ink(self):
        from mdwnfr.quadrat import glyph_scanlines
        for text in ("𓄂𓏏","𓆓𓀀","𓂇𓏏"):
            for width in (8,16,30):
                q = compose(list(text),width)
                self.assertEqual(q.rows,((0,1),))
                host,guest = q.signs
                self.assertGreaterEqual(guest.x,host.x-1e-6)
                self.assertLessEqual(guest.x+guest.width,host.x+host.width+1e-6)
                gap = width*.1-1e-6
                for band,span in enumerate(glyph_scanlines()[text[0]]):
                    if not span:
                        continue
                    self.assertTrue((band+1)*host.height/64 <= guest.y-gap or
                                    band*host.height/64 >= guest.y+guest.height+gap or
                                    host.x+span[0]*host.width/64 >= guest.x+guest.width+gap or
                                    host.x+span[1]*host.width/64 <= guest.x-gap)

    def test_docx_bounds_and_conversion(self):
        def read(xml):
            archive = BytesIO()
            with ZipFile(archive,"w",ZIP_DEFLATED) as z:
                z.writestr("word/document.xml",xml)
            return handle(dict(method="word_xml",data=b64encode(archive.getvalue()).decode()))["xml"]
        self.assertEqual(read("<w:t>𓅓</w:t>"),"<w:t>𓅓</w:t>")
        for invalid in ("<!DOCTYPE x>", "x"*(8*1024*1024+1)):
            with self.assertRaises(ValueError):
                read(invalid)
        doc = handle(dict(method="convert_document",name="Words",kind="docx",words=["𓅓𓈖","𓅓"]))["document"]
        self.assertEqual(doc["items"][0]["signs"],list("𓅓𓈖"))
        self.assertEqual(len(doc["items"]),2)
