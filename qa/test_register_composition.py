import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import DocumentError, register, word, transaction, assert_document, clipart, artwork_catalog
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.session import DocumentSession
from mdwnfr.printing import print_plan


class RegisterTests(unittest.TestCase):
    def doc(self):
        return handle({"method":"new"})["document"]

    def test_nested_register_geometry_and_compact_parity(self):
        doc=self.doc()
        inside=word(["𓅓","𓏏"])
        child=register(50,20,items=[inside])
        outer=register(100,40,items=[child,word(["𓈖"])])
        doc["items"]=[outer,word(["𓂋"])]
        full=layout_document(doc)
        placement=next(p for c in full["pages"][0]["columns"] for p in c["placements"] if p["id"]==outer["id"])
        self.assertEqual(placement["height"],100)
        self.assertGreaterEqual(placement["width_mm"],40)
        nested=next(p for c in placement["register"]["columns"] for p in c["placements"] if p["id"]==child["id"])
        self.assertEqual(nested["height"],50)
        self.assertTrue(any(p["id"]==inside["id"] for c in nested["register"]["columns"] for p in c["placements"]))
        mirrored=LayoutDocumentSession().open(deepcopy(doc))["layout"]
        self.assertEqual(full,mirrored)

    def test_register_anchor_follows_actual_obstacle_extent(self):
        for direction in ("rtl", "ltr"):
            for width in (100, 500, 1000, 1500):
                with self.subTest(direction=direction, width=width):
                    doc = self.doc()
                    doc["direction"] = direction
                    first = register(100, width, direction=direction, fixed_width=True)
                    tail = word(["𓅓"])
                    doc["items"] = [first, tail]
                    result = transaction(doc, {"op": "insert_register", "index": 1,
                        "height_mm": 100, "width_mm": 100, "direction": direction,
                        "fixed_width": True})
                    second = result["items"][1]
                    self.assertEqual(result["items"], [first, second, tail])
                    for shift in (0, -120):
                        second["x_offset_mm"] = shift
                        full = layout_document(result)
                        placements = {p["id"]: p for col in full["pages"][0]["columns"]
                                      for p in col["placements"]}
                        a, b = placements[first["id"]], placements[second["id"]]
                        self.assertEqual((a["width_mm"], b["width_mm"]), (width, 100))
                        left, right = (a, b) if direction == "ltr" else (b, a)
                        self.assertLess(left["x"] + left["width_mm"], right["x"])
                        self.assertIn(tail["id"], placements)
                        self.assertEqual(full, LayoutDocumentSession().open(result)["layout"])

    def test_wide_obstacle_cannot_expand_fixed_parent(self):
        doc = self.doc()
        outer = register(180, 600, fixed_width=True,
                         items=[register(100, 500, fixed_width=True)])
        doc["items"] = [outer]
        layout_document(doc)
        before = deepcopy(doc)
        with self.assertRaisesRegex(DocumentError, "fixed width"):
            transaction(doc, {"op": "edit_register", "path": [outer["id"]], "id": outer["id"],
                "command": {"op": "insert_register", "index": 1,
                           "height_mm": 100, "width_mm": 150, "fixed_width": True}})
        self.assertEqual(doc, before)

    def test_insert_register_between_words_and_delete_container_contents(self):
        doc=self.doc()
        first,second=word(["𓅓"]),word(["𓈖"])
        doc["items"]=[first,second]
        session=DocumentSession()
        session.open(doc)
        session.edit({"op":"insert_register","index":1,"height_mm":80,"width_mm":90,
                      "fixed_width":True})
        block=session.document["items"][1]
        self.assertEqual(session.document["items"],[first,block,second])
        session.edit({"op":"append_register_word","id":block["id"],"signs":["𓏏"]})
        filled=deepcopy(session.document["items"][1])
        session.edit({"op":"set_document","relations":[{
            "source_id":second["id"],"target_id":block["id"],"kind":"label",
            "anchor":{"x":.5,"y":0},"pending":True}]})
        linked=deepcopy(session.document)
        session.edit({"op":"splice","index":1,"delete_count":1,"objects":[]})
        self.assertEqual(session.document["items"],[first,second])
        self.assertEqual(session.document["relations"],[])
        session.history("undo")
        self.assertEqual(session.document["items"],[first,filled,second])
        self.assertEqual(session.document["relations"],linked["relations"])
        session.history("redo")
        self.assertEqual(session.document["items"],[first,second])
        self.assertEqual(session.document["relations"],[])

    def test_wrap_and_undo_preserve_all_ids(self):
        doc=self.doc()
        doc["items"]=[word(["𓅓"]),word(["𓏏"]),word(["𓈖"])]
        session=DocumentSession()
        session.open(doc)
        delta=session.edit({"op":"wrap_register","index":0,"count":2,"height_mm":100})
        obj=session.document["items"][0]
        self.assertEqual(obj["items"],doc["items"][:2])
        self.assertEqual(delta["change"]["delete_count"],2)
        session.history("undo")
        self.assertEqual(session.document["items"],doc["items"])
        session.history("redo")
        self.assertEqual(session.document["items"][0],obj)

    def test_links_validated_and_copied_inside_register(self):
        doc=self.doc()
        art=clipart(next(iter(artwork_catalog())))
        caption=word(["𓅓"])
        block=register(items=[art,caption])
        block["relations"]=[{"source_id":caption["id"],"target_id":art["id"],
                             "kind":"label","anchor":{"x":.5,"y":.5}}]
        doc["items"]=[block]
        assert_document(doc)
        edited=transaction(doc,{"op":"splice","index":1,"delete_count":0,"objects":[block]})
        duplicate=edited["items"][1]
        self.assertNotEqual(duplicate["id"],block["id"])
        self.assertEqual(duplicate["relations"][0]["source_id"],duplicate["items"][1]["id"])
        self.assertEqual(duplicate["relations"][0]["target_id"],duplicate["items"][0]["id"])
        duplicate["relations"][0]["target_id"]="missing"
        with self.assertRaises(ValueError):
            assert_document(edited)

    def test_root_linked_artwork_deletion_detaches_and_restores_atomically(self):
        doc=self.doc()
        caption=word(["𓅓"])
        art=clipart(next(iter(artwork_catalog())))
        doc["items"]=[caption,art]
        rel={"source_id":caption["id"],"target_id":art["id"],"kind":"label","anchor":{"x":0,"y":0}}
        s=DocumentSession()
        s.open(doc)
        result=s.edit({"op":"set_document","relations":[rel]})
        self.assertEqual(result["change"]["properties"]["relations"],[rel])
        linked=deepcopy(s.document)
        mirror=LayoutDocumentSession()
        mirror.open(linked)
        def replay(receipt):
            rev=receipt["revision"]
            actual=mirror.sync(linked["id"],rev-1,[{
                "document_id":linked["id"],"base_revision":rev-1,
                "revision":rev,"change":receipt["change"]}])
            self.assertEqual(mirror.document,s.document)
            self.assertEqual(actual["layout"],layout_document(s.document))
        receipt=s.edit({"op":"delete","id":art["id"]})
        self.assertEqual(s.document["items"],[caption])
        self.assertEqual(s.document["relations"],[])
        replay(receipt)
        replay(s.history("undo"))
        self.assertEqual(s.document["items"],linked["items"])
        self.assertEqual(s.document["relations"],[rel])
        replay(s.history("redo"))
        self.assertEqual(s.document["items"],[caption])
        self.assertEqual(s.document["relations"],[])

    def test_plain_paste_assigns_new_ids_without_requiring_existing_id(self):
        doc=self.doc()
        result=transaction(doc,{"op":"splice","index":0,"delete_count":0,
                                "objects":[{"type":"word","signs":["𓅓"],"color":"#192433","bold":False,"lexicon_ref":None}]})
        self.assertTrue(result["items"][0]["id"])
        self.assertTrue(result["items"][0]["symbol_ids"][0])

    def test_create_and_append_register_word_with_undo(self):
        doc=self.doc()
        session=DocumentSession()
        session.open(doc)
        session.edit({"op":"insert_register","height_mm":100,"width_mm":30})
        obj=session.document["items"][0]
        session.edit({"op":"append_register_word","id":obj["id"],"signs":["𓅓","𓏏"]})
        stored=deepcopy(session.document["items"][0])
        self.assertEqual(len(stored["items"]),1)
        session.history("undo")
        self.assertEqual(session.document["items"][0]["items"],[])
        session.history("redo")
        self.assertEqual(session.document["items"][0],stored)

    def test_print_protects_linked_text_and_art(self):
        layout={"surface":"papyrus","direction":"rtl","relations":[{"source_id":"text","target_id":"art"}],
          "pages":[{"index":0,"width":700,"height":300,"dividers":[],"columns":[
            {"x":20,"width":20,"placements":[{"id":"text","type":"word","x":20}]},
            {"x":550,"width":100,"placements":[{"id":"art","type":"image","x":550,"width_mm":100}]}
          ]}]}
        plan=print_plan(layout,"A4","landscape")
        self.assertLess(plan["scale"],.5)
        sheet_ids=[{p["id"] for c in s["page"]["columns"] for p in c["placements"]} for s in plan["sheets"]]
        self.assertIn({"text","art"},sheet_ids)

    def test_register_relocation_and_independent_dimensions(self):
        doc=self.doc()
        inside=word(["𓅓","𓏏"])
        block=register(100,80,items=[inside])
        doc["items"]=[word(["𓈖"]),block]
        session=DocumentSession()
        session.open(doc)
        original=deepcopy(block)
        resized={**block,"width_mm":110,"height_mm":120}
        session.edit({"op":"replace_register","id":block["id"],"object":resized})
        self.assertEqual(session.document["items"][1],resized)
        self.assertEqual(session.document["items"][1]["items"],[inside])
        session.edit({"op":"relocate_nested","id":block["id"],"index":0,"y_align":.4,"x_offset_mm":10})
        moved=deepcopy(session.document["items"][0])
        self.assertEqual(moved["id"],block["id"])
        self.assertEqual(moved["items"],[inside])
        self.assertEqual(moved["y_align"],.4)
        self.assertEqual(moved["x_offset_mm"],10)
        layout=layout_document(session.document)
        self.assertEqual(layout,LayoutDocumentSession().open(deepcopy(session.document))["layout"])
        session.history("undo")
        self.assertEqual(session.document["items"][1],resized)
        session.history("undo")
        self.assertEqual(session.document["items"][1],original)
        session.history("redo")
        session.history("redo")
        self.assertEqual(session.document["items"][0],moved)

    def test_register_cannot_resize_beyond_parent(self):
        doc=self.doc()
        block=register(100,80,items=[word(["𓅓"])])
        doc["items"]=[block]
        with self.assertRaises(ValueError):
            transaction(doc,{"op":"replace_register","id":block["id"],
                             "object":{**block,"height_mm":300}})
        self.assertEqual(doc["items"][0]["height_mm"],100)


    def test_fixed_register_accepts_artwork_that_exactly_fits_usable_width(self):
        from mdwnfr.document import register_document
        from mdwnfr.layout import typeset_register, column_width_mm
        from mdwnfr.geometry import writing_scale
        for direction in ("rtl", "ltr"):
            with self.subTest(direction=direction):
                doc=self.doc()
                block=register(100,83,direction=direction,fixed_width=True)
                local=register_document(block)
                available=block["width_mm"]-local["margins_mm"]["left"]-local["margins_mm"]["right"]
                nominal=column_width_mm(local["font_size_pt"])*writing_scale(local)
                self.assertNotAlmostEqual(available/nominal,round(available/nominal))
                art=clipart("maat-winged",available,"normal")
                art["fixed_size"]=True
                doc["items"]=[block]
                result=transaction(doc,{"op":"edit_register","id":block["id"],"path":[block["id"]],
                    "command":{"op":"insert_existing","index":0,"object":art}})
                edited=result["items"][0]
                inner=typeset_register(edited)
                placed=next(p for c in inner["columns"] for p in c["placements"])
                self.assertAlmostEqual(inner["width"],83)
                self.assertAlmostEqual(placed["width_mm"],available,places=5)
                self.assertAlmostEqual(placed["x"],local["margins_mm"]["left"],places=5)
                self.assertEqual(layout_document(result),LayoutDocumentSession().open(result)["layout"])

    def test_fixed_register_rejects_overflow_atomically(self):
        for direction in ("rtl", "ltr"):
            with self.subTest(direction=direction):
                doc=self.doc()
                session=DocumentSession()
                session.open(doc)
                session.edit({"op":"insert_register","height_mm":100,"width_mm":80,
                              "fixed_width":True,"direction":direction})
                block=session.document["items"][0]
                self.assertTrue(block["fixed_width"])
                session.edit({"op":"append_register_word","id":block["id"],"signs":["𓅓"]})
                baseline=deepcopy(session.document)
                undo_count=len(session.undo)
                oversized=register(30,100)
                with self.assertRaisesRegex(ValueError,"fixed width"):
                    session.edit({"op":"edit_register","id":block["id"],"path":[block["id"]],
                                  "command":{"op":"insert_existing","index":1,"object":oversized}})
                self.assertEqual(session.document,baseline)
                self.assertEqual(len(session.undo),undo_count)
                full=layout_document(session.document)
                p=next(p for c in full["pages"][0]["columns"] for p in c["placements"] if p["id"]==block["id"])
                self.assertEqual(p["width_mm"],80)
                self.assertEqual(full,LayoutDocumentSession().open(deepcopy(session.document))["layout"])
                session.history("undo")
                self.assertEqual(session.document["items"][0]["items"],[])
                session.history("redo")
                self.assertEqual(session.document["items"],baseline["items"])

    def test_fixed_register_rejects_shrink_and_preserves_legacy_extent(self):
        doc=self.doc()
        child=register(30,60)
        block=register(100,100,items=[child],fixed_width=True)
        doc["items"]=[block]
        with self.assertRaisesRegex(ValueError,"fixed width"):
            transaction(doc,{"op":"replace_register","id":block["id"],
                             "object":{**block,"width_mm":20}})
        self.assertEqual(doc["items"][0]["width_mm"],100)
        legacy=register(100,20,items=[child])
        doc["items"]=[legacy]
        full=layout_document(doc)
        p=next(p for c in full["pages"][0]["columns"] for p in c["placements"] if p["id"]==legacy["id"])
        self.assertGreater(p["width_mm"],20)


    def test_nested_table_cartouche_editing_is_atomic_and_replayable(self):
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc=self.doc()
                child=register(100,90,direction=direction,fixed_width=True)
                outer=register(160,130,direction=direction,items=[child],fixed_width=True)
                doc['items']=[outer]
                session=DocumentSession()
                session.open(doc)
                path=[outer['id'],child['id']]
                def edit(command):
                    return session.edit({'op':'edit_register','id':outer['id'],'path':path,'command':command})
                def local():
                    return session.document['items'][0]['items'][0]
                edit({'op':'insert_table','rows':2,'columns':2,'width_mm':24})
                table=local()['items'][0]
                cell_id=table['rows'][0][1]['id']
                edit({'op':'set_table_cell','id':table['id'],'row':0,'column':1,'words':[['𓅓']]})
                word_id=local()['items'][0]['rows'][0][1]['items'][0]['id']
                edit({'op':'set_table_cell','id':table['id'],'row':0,'column':1,'words':[['𓅓'],['𓈖']]})
                edit({'op':'insert_cartouche','orientation':'vertical'})
                cart=local()['items'][1]
                edit({'op':'set_cartouche_words','id':cart['id'],'words':[['𓏏']]})
                final=deepcopy(session.document)
                self.assertEqual(local()['items'][0]['rows'][0][1]['id'],cell_id)
                self.assertEqual(local()['items'][0]['rows'][0][1]['items'][0]['id'],word_id)
                self.assertEqual(local()['items'][1]['items'][0]['signs'],['𓏏'])
                self.assertEqual(layout_document(final),LayoutDocumentSession().open(final)['layout'])
                session.history('undo')
                self.assertEqual(local()['items'][1]['items'],[])
                session.history('redo')
                self.assertEqual(session.document['items'],final['items'])
                self.assertIsNone(session.edit({'op':'adjust_document'})['change'])

    def test_local_table_cannot_fragment_and_lose_rows(self):
        doc=self.doc()
        block=register(30,100)
        doc['items']=[block]
        session=DocumentSession()
        session.open(doc)
        before=deepcopy(session.document)
        from mdwnfr.tables import table
        oversized=table(24,2,orientation='vertical')
        for row in oversized['rows']:
            row[0]['items']=[word(['𓅓']) for _ in range(5)]
        with self.assertRaisesRegex(ValueError,'Table cannot split across a local register'):
            session.edit({'op':'edit_register','id':block['id'],'path':[block['id']],
                          'command':{'op':'insert_existing','object':oversized,'index':0}})
        self.assertEqual(session.document,before)
        self.assertFalse(session.undo)


    def test_local_table_and_cartouche_geometry_commands_preserve_contents(self):
        doc=self.doc()
        block=register(130,140,fixed_width=True)
        doc['items']=[block]
        session=DocumentSession()
        session.open(doc)
        def edit(command):
            return session.edit({'op':'edit_register','id':block['id'],'path':[block['id']],'command':command})
        def items():
            return session.document['items'][0]['items']
        edit({'op':'insert_table','rows':2,'columns':2,'width_mm':24})
        tid=items()[0]['id']
        edit({'op':'set_table_cell','id':tid,'row':0,'column':0,'words':[['𓅓']]})
        original=deepcopy(items()[0]['rows'][0][0])
        edit({'op':'set_table_spec','id':tid,'rows':2,'columns':3,'style':{'border_style':'dashed'}})
        edit({'op':'set_table_cell','id':tid,'row':1,'column':1,'mode':'formula','formula':'=2+3'})
        edit({'op':'set_table_width','id':tid,'width_mm':40})
        edit({'op':'set_nested_position','id':tid,'y_align':.4,'x_offset_mm':2})
        self.assertEqual(items()[0]['rows'][0][0],original)
        self.assertEqual(items()[0]['width_mm'],40)
        self.assertEqual(items()[0]['rows'][1][1]['formula'],'=2+3')
        edit({'op':'insert_cartouche','words':[['𓈖']]})
        cart=deepcopy(items()[1])
        edit({'op':'set_cartouche_orientation','id':cart['id'],'orientation':'horizontal'})
        edit({'op':'replace_cartouche','id':cart['id'],'object':{**items()[1],'enclosure_padding_mm':2}})
        edit({'op':'set_nested_position','id':cart['id'],'y_align':.6})
        self.assertEqual(items()[1]['items'],cart['items'])
        final=deepcopy(session.document)
        self.assertEqual(layout_document(final),LayoutDocumentSession().open(final)['layout'])
        session.history('undo')
        session.history('redo')
        self.assertEqual(session.document['items'],final['items'])


    def test_local_clipboard_splice_preserves_format_and_generates_new_ids(self):
        doc=self.doc()
        first=word(['𓅓'],color='#ac2533',bold=True)
        second=word(['𓈖'])
        block=register(120,100,items=[first,second],fixed_width=True)
        doc['items']=[block]
        session=DocumentSession()
        session.open(doc)
        def splice(index,count,objects):
            return session.edit({'op':'edit_register','id':block['id'],'path':[block['id']],
                                 'command':{'op':'splice','index':index,'delete_count':count,'objects':objects}})
        splice(2,0,[first,second])
        items=session.document['items'][0]['items']
        self.assertEqual(len({w['id'] for w in items}),4)
        self.assertEqual(items[2]['signs'],first['signs'])
        self.assertEqual(items[2]['color'],first['color'])
        self.assertEqual(items[2]['bold'],first['bold'])
        self.assertNotEqual(items[2]['symbol_ids'],first['symbol_ids'])
        pasted=deepcopy(items)
        splice(0,2,[])
        self.assertEqual(session.document['items'][0]['items'],pasted[2:])
        session.history('undo')
        self.assertEqual(session.document['items'][0]['items'],pasted)
        session.history('redo')
        self.assertEqual(session.document['items'][0]['items'],pasted[2:])
        self.assertEqual(layout_document(session.document),LayoutDocumentSession().open(session.document)['layout'])

    def test_local_splice_detaches_pending_relationship_and_undo_restores_it(self):
        doc=self.doc()
        art=clipart('amun-ra',12)
        caption=word(['𓅓'])
        block=register(100,100,items=[art,caption],fixed_width=True)
        block['relations']=[{'source_id':caption['id'],'target_id':art['id'],
                             'kind':'label','anchor':{'x':.5,'y':0},'pending':True}]
        doc['items']=[block]
        session=DocumentSession()
        session.open(doc)
        before=deepcopy(session.document)
        session.edit({'op':'edit_register','id':block['id'],'path':[block['id']],
                      'command':{'op':'splice','index':0,'delete_count':1,'objects':[]}})
        self.assertEqual(session.document['items'][0]['items'],[caption])
        self.assertEqual(session.document['items'][0]['relations'],[])
        session.history('undo')
        self.assertEqual(session.document['items'],before['items'])
        session.history('redo')
        self.assertEqual(session.document['items'][0]['items'],[caption])
