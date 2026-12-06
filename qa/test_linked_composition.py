import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import artwork_catalog,clipart,word,transaction,register
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.printing import print_plan
from mdwnfr.silhouette import union_object_mask,free_sectors


def placements(layout):
    return {p['id']:p for page in layout['pages'] for col in page['columns'] for p in col['placements']}


def relation(source,target,kind='label',x=.2,y=.1):
    return {'source_id':source['id'],'target_id':target['id'],'kind':kind,'anchor':{'x':x,'y':y}}


class LinkedCompositionTests(unittest.TestCase):
    def fixture(self,direction='rtl'):
        doc=handle({'method':'new'})['document']
        doc['direction']=direction
        art=clipart(next(iter(artwork_catalog())),30)
        label=word(['𓅓','𓏏'])
        other=clipart(next(iter(artwork_catalog())),10)
        doc['items']=[label,art,other]+[word(['𓈖']) for _ in range(40)]
        doc['relations']=[relation(label,art),relation(other,art,'contained',.5,.2)]
        return doc,art,label,other

    def test_anchors_and_compact_parity_in_both_directions(self):
        for direction in ('rtl','ltr'):
            doc,art,label,other=self.fixture(direction)
            before=deepcopy(doc)
            full=layout_document(doc)
            pos=placements(full)
            a,b,c=(pos[item['id']] for item in (art,label,other))
            self.assertAlmostEqual(b['x']-a['x'],.2*a['width_mm'],places=4)
            self.assertAlmostEqual(b['y']-a['y'],.1*a['height'],places=4)
            self.assertAlmostEqual(c['x']-a['x'],.5*a['width_mm'],places=4)
            self.assertEqual(len(pos),len(doc['items']))
            self.assertEqual(doc,before)
            self.assertEqual(full,LayoutDocumentSession().open(deepcopy(doc))['layout'])

    def test_owner_resize_updates_anchor_without_changing_word_ids(self):
        doc,art,label,_=self.fixture()
        resized=transaction(doc,{'op':'set_clipart','id':art['id'],'width_mm':40})
        pos=placements(layout_document(resized))
        self.assertAlmostEqual(pos[label['id']]['x']-pos[art['id']]['x'],8,places=4)
        self.assertEqual([s['id'] for s in pos[label['id']]['quadrat']['signs']],label['symbol_ids'])
        plan=print_plan(layout_document(resized))
        owners=[{p['id'] for c in s['page']['columns'] for p in c['placements']} for s in plan['sheets']]
        self.assertTrue(any({art['id'],label['id']}<=ids for ids in owners))

    def test_linked_member_resize_preserves_parent_and_descendant_anchors(self):
        for direction in ('rtl','ltr'):
            doc,art,label,other=self.fixture(direction)
            doc['relations']=[relation(other,art,'contained',.5,.2),relation(label,other,'label',.2,.1)]
            before=deepcopy(doc)
            resized=transaction(doc,{'op':'set_clipart','id':other['id'],'width_mm':20})
            pos=placements(layout_document(resized))
            self.assertEqual(resized['relations'],before['relations'])
            self.assertEqual([i['id'] for i in resized['items']],[i['id'] for i in before['items']])
            self.assertAlmostEqual(pos[other['id']]['x']-pos[art['id']]['x'],.5*pos[art['id']]['width_mm'],places=4)
            self.assertAlmostEqual(pos[label['id']]['x']-pos[other['id']]['x'],4,places=4)
            self.assertEqual(layout_document(resized),LayoutDocumentSession().open(resized)['layout'])

    def test_text_conflict_is_derived_without_relocating_authored_anchors(self):
        for direction in ('rtl','ltr'):
            doc,art,label,other=self.fixture(direction)
            second=word(label['signs'])
            doc['items']=[art,label,second,other]
            doc['relations']=[relation(label,art,x=1.1),relation(second,art,x=1.1),relation(other,art,'contained',.2,.1)]
            before=deepcopy(doc)
            full=layout_document(doc)
            pos=placements(full)
            self.assertTrue(pos[art['id']]['linked_text_conflict'])
            self.assertTrue(pos[label['id']]['linked_text_conflict'])
            self.assertTrue(pos[second['id']]['linked_text_conflict'])
            self.assertFalse(pos[other['id']].get('linked_text_conflict',False))
            self.assertEqual(pos[label['id']]['x'],pos[second['id']]['x'])
            self.assertEqual(doc,before)
            self.assertEqual(full,LayoutDocumentSession().open(doc)['layout'])
            separated=transaction(doc,{'op':'set_document','relations':[
                relation(label,art,x=1.1),relation(second,art,x=1.5,y=.1),relation(other,art,'contained',.2,.1)]})
            self.assertFalse(any(p.get('linked_text_conflict') for p in placements(layout_document(separated)).values()))
            block=register(180,80,items=doc['items'])
            block['relations']=doc['relations']
            nested={**doc,'items':[block],'relations':[]}
            inner=placements(layout_document(nested))[block['id']]['register']
            self.assertTrue(placements({'pages':[inner]})[label['id']]['linked_text_conflict'])

    def test_resolve_linked_text_is_atomic_and_undoable(self):
        from mdwnfr.session import DocumentSession
        for direction in ('rtl','ltr'):
            doc,art,label,other=self.fixture(direction)
            second=word(label['signs'])
            third=word(label['signs'])
            doc['items']=[art,label,second,third,other]
            doc['relations']=[relation(label,art,x=1.1),relation(second,art,x=1.1),relation(third,art,x=1.1),
                              relation(other,art,'contained',.2,.1)]
            before=deepcopy(doc)
            s=DocumentSession()
            s.open(doc)
            receipt=s.edit({'op':'resolve_linked_text','id':second['id']})
            self.assertEqual(receipt['change']['kind'],'properties')
            changed=deepcopy(s.document)
            self.assertEqual(changed['items'],before['items'])
            self.assertEqual(changed['relations'][0],before['relations'][0])
            self.assertEqual(changed['relations'][-1],before['relations'][-1])
            self.assertFalse(any(p.get('linked_text_conflict') for p in placements(layout_document(changed)).values()))
            self.assertEqual(doc,before)
            self.assertEqual(layout_document(changed),LayoutDocumentSession().open(changed)['layout'])
            with self.assertRaisesRegex(ValueError,'No linked text overlaps'):
                s.edit({'op':'resolve_linked_text','id':art['id']})
            self.assertEqual(s.document,changed)
            s.history('undo')
            self.assertEqual(s.document['relations'],before['relations'])
            s.history('redo')
            self.assertEqual(s.document['relations'],changed['relations'])
            block=register(180,80,items=doc['items'])
            block['relations']=doc['relations']
            nested={**doc,'items':[block],'relations':[]}
            fixed=transaction(nested,{'op':'edit_register','id':block['id'],'path':[block['id']],
                                      'command':{'op':'resolve_linked_text','id':art['id']}})
            inner=placements(layout_document(fixed))[block['id']]['register']
            self.assertFalse(any(p.get('linked_text_conflict') for p in placements({'pages':[inner]}).values()))
            self.assertEqual(fixed['items'][0]['items'],block['items'])
            self.assertEqual(fixed['relations'],[])

    def test_linked_word_color_refreshes_cached_compact_layout(self):
        doc,art,label,_=self.fixture()
        mirror=LayoutDocumentSession()
        mirror.open(doc)
        changed=transaction(doc,{'op':'set_word_style','id':label['id'],'color':'#ac2533'})
        self.assertEqual(placements(mirror.open(changed)['layout'])[label['id']]['color'],'#ac2533')

    def test_union_preserves_free_region_and_reserves_labels(self):
        mask=union_object_mask(100,100,[
            {'x':0,'y':0,'width':20,'height':100},
            {'x':40,'y':20,'width':10,'height':10}])
        gaps=free_sectors(None,image_width=100,image_height=100,x_offset=0,
                          slot_left=42,slot_right=48,top=0,bottom=100,clearance=0,mask=mask)
        self.assertEqual(len(gaps),2)
        self.assertGreater(gaps[1][1]-gaps[1][0],65)
        self.assertEqual(free_sectors(None,image_width=100,image_height=100,x_offset=0,
                          slot_left=80,slot_right=90,top=0,bottom=100,clearance=0,mask=mask),[(0,100)])

    def test_local_register_uses_same_linked_compositor(self):
        doc,art,label,other=self.fixture()
        group=register(180,80,items=doc['items'][:3])
        group['relations']=doc['relations']
        doc['items']=[group]
        doc['relations']=[]
        inner=placements(layout_document(doc))[group['id']]['register']
        pos={p['id']:p for c in inner['columns'] for p in c['placements']}
        self.assertAlmostEqual(pos[label['id']]['x']-pos[art['id']]['x'],.2*pos[art['id']]['width_mm'],places=4)

    def test_unplaceable_link_rejected_atomically(self):
        doc=handle({'method':'new'})['document']
        catalog=artwork_catalog()
        ident=max(catalog,key=lambda k:catalog[k]['default_height_mm']/catalog[k]['default_width_mm'])
        art=clipart(ident,200)
        label=word(['𓅓'])
        doc['items']=[art,label]
        original=deepcopy(doc)
        with self.assertRaisesRegex(ValueError,'Linked composition exceeds'):
            transaction(doc,{'op':'set_document','relations':[relation(label,art,y=3)]})
        self.assertEqual(doc,original)

    def test_nested_invalid_link_rejected_before_register_replacement(self):
        doc=handle({'method':'new'})['document']
        catalog=artwork_catalog()
        ident=max(catalog,key=lambda k:catalog[k]['default_height_mm']/catalog[k]['default_width_mm'])
        art=clipart(ident,150)
        label=word(['𓅓'])
        block=register(100,items=[art,label])
        doc['items']=[block]
        bad=deepcopy(block)
        bad['relations']=[relation(label,art,y=3)]
        with self.assertRaisesRegex(ValueError,'Linked composition exceeds'):
            transaction(doc,{'op':'replace_register','id':block['id'],'object':bad})
        self.assertEqual(block['relations'],[])

    def test_deferred_text_range_links_do_not_move_until_adjust(self):
        from mdwnfr.session import DocumentSession
        doc,art,label,_=self.fixture()
        second=word(["𓈖"])
        doc["items"]=[label,second,art]
        doc["relations"]=[]
        before=layout_document(doc)
        links=[{**relation(w,art,x=.5,y=0), "pending":True} for w in (label,second)]
        session=DocumentSession()
        session.open(doc)
        session.edit({"op":"set_document","relations":links})
        linked=deepcopy(session.document)
        self.assertEqual(linked["relations"],links)
        self.assertEqual(layout_document(linked)["pages"],before["pages"])
        self.assertEqual(layout_document(linked)["relations"],[])
        session.edit({"op":"adjust_pending_links"})
        adjusted=deepcopy(session.document)
        self.assertEqual(adjusted["items"],doc["items"])
        self.assertTrue(all(not r.get("pending") for r in adjusted["relations"]))
        pos=placements(layout_document(adjusted))
        self.assertTrue(all(pos[w["id"]]["linked_to"]==art["id"] for w in (label,second)))
        self.assertFalse(any(p.get("linked_text_conflict") for p in pos.values()))
        self.assertEqual(layout_document(adjusted),LayoutDocumentSession().open(adjusted)["layout"])
        session.history("undo")
        self.assertEqual(session.document["relations"],links)
        self.assertEqual(layout_document(session.document)["pages"],before["pages"])
        session.history("redo")
        self.assertEqual(session.document["relations"],adjusted["relations"])

    def test_local_caption_direction_uses_actual_catalogue_facing(self):
        from mdwnfr.document import artwork_catalog
        for scope_direction in ("rtl","ltr"):
            for native in ("left","right"):
                asset=next((a for a in artwork_catalog().values() if a["native_facing"]==native),None)
                if asset is None:
                    continue
                for flip in ("normal","mirror","auto"):
                    with self.subTest(scope=scope_direction,native=native,flip=flip):
                        doc=handle({"method":"new"})["document"]
                        doc["direction"]=scope_direction
                        art=clipart(asset["id"],30,flip=flip)
                        caption=word(["𓅓","𓏏"])
                        ordinary=word(["𓈖"])
                        doc["items"]=[art,caption,ordinary]
                        doc["relations"]=[relation(caption,art)]
                        result=layout_document(doc)
                        pos=placements(result)
                        expected=native
                        if pos[art["id"]]["resolved_flip"]=="mirror":
                            expected="right" if native=="left" else "left"
                        expected="ltr" if expected=="left" else "rtl"
                        self.assertEqual(pos[caption["id"]]["direction"],expected)
                        self.assertEqual(pos[ordinary["id"]].get("direction",scope_direction),scope_direction)
                        self.assertEqual(doc["direction"],scope_direction)
                        self.assertEqual(pos[caption["id"]]["signs"],caption["signs"])
                        self.assertEqual(result,LayoutDocumentSession().open(doc)["layout"])
                        printed=[p for s in print_plan(result)["sheets"] for c in s["page"]["columns"] for p in c["placements"] if p["id"]==caption["id"]]
                        self.assertEqual(len(printed),1)
                        self.assertEqual(printed[0]["direction"],expected)

    def test_deferred_caption_direction_changes_only_after_adjust(self):
        doc=handle({"method":"new"})["document"]
        art=clipart("amun-ra",30,flip="normal")
        caption=word(["𓅓","𓏏"])
        doc["items"]=[art,caption]
        doc["relations"]=[{**relation(caption,art),"pending":True}]
        self.assertEqual(placements(layout_document(doc))[caption["id"]].get("direction","rtl"),"rtl")
        fixed=transaction(doc,{"op":"adjust_pending_links"})
        self.assertEqual(placements(layout_document(fixed))[caption["id"]]["direction"],"ltr")
        self.assertEqual(fixed["items"],doc["items"])

    def test_unknown_and_neutral_targets_use_scope_direction(self):
        from mdwnfr.layout import _linked_word_direction
        for direction in ("rtl","ltr"):
            self.assertEqual(_linked_word_direction({"type":"image"},"mirror",direction),direction)
            self.assertEqual(_linked_word_direction({"type":"register"},"normal",direction),direction)
            neutral=next((a for a in artwork_catalog().values() if a["native_facing"]=="neutral"),None)
            if neutral:
                self.assertEqual(_linked_word_direction(clipart(neutral["id"]),"mirror",direction),direction)


    def test_adjust_document_recurses_and_replays_as_one_revision(self):
        from mdwnfr.session import DocumentSession
        doc=handle({"method":"new"})["document"]
        art=clipart("amun-ra",24,flip="normal")
        first,second=word(["𓅓"]),word(["𓈖"])
        child_art=clipart("amun-ra",16,flip="normal")
        child_word=word(["𓏏"])
        child=register(100,75,items=[child_art,child_word])
        child["relations"]=[{**relation(child_word,child_art),"pending":True}]
        doc["items"]=[art,first,second,child]
        doc["relations"]=[{**relation(w,art),"pending":True} for w in (first,second)]
        original=deepcopy(doc)
        session=DocumentSession()
        session.open(doc)
        mirror=LayoutDocumentSession()
        mirror.open(deepcopy(doc))
        receipt=session.edit({"op":"adjust_document"})
        adjusted=deepcopy(session.document)
        self.assertEqual(adjusted["revision"],doc["revision"]+1)
        self.assertEqual(receipt["change"]["kind"],"adjustment")
        self.assertEqual(receipt["change"]["updates"][0]["index"],3)
        self.assertEqual(adjusted["items"][:3],doc["items"][:3])
        self.assertEqual(adjusted["items"][3]["items"],child["items"])
        self.assertEqual(adjusted["items"][3]["width_mm"],child["width_mm"])
        self.assertEqual(adjusted["items"][3]["height_mm"],child["height_mm"])
        self.assertFalse(any(r.get("pending") for r in adjusted["relations"]))
        self.assertFalse(any(r.get("pending") for r in adjusted["items"][3]["relations"]))
        self.assertEqual(len(session.undo),1)
        self.assertEqual(doc,original)
        def replay(receipt,base):
            actual=mirror.sync(doc["id"],base,[{"document_id":doc["id"],"base_revision":base,
                        "revision":receipt["revision"],"change":receipt["change"]}])["layout"]
            self.assertEqual(actual,layout_document(session.document))
        replay(receipt,0)
        undo=session.history("undo")
        self.assertEqual(session.document["items"],original["items"])
        self.assertEqual(session.document["relations"],original["relations"])
        replay(undo,1)
        redo=session.history("redo")
        self.assertEqual(session.document["items"],adjusted["items"])
        self.assertEqual(session.document["relations"],adjusted["relations"])
        replay(redo,2)
        noop=session.edit({"op":"adjust_document"})
        self.assertIsNone(noop["change"])
        self.assertEqual(noop["revision"],3)
        self.assertEqual(len(session.undo),1)

    def test_adjust_document_text_only_is_noop_with_redo_intact(self):
        from mdwnfr.session import DocumentSession
        doc=handle({"method":"new"})["document"]
        doc["items"]=[word(["𓅓"])]
        session=DocumentSession()
        session.open(doc)
        session.edit({"op":"insert_word","signs":["𓈖"]})
        session.history("undo")
        before=deepcopy(session.document)
        receipt=session.edit({"op":"adjust_document"})
        self.assertEqual(session.document,before)
        self.assertIsNone(receipt["change"])
        self.assertTrue(receipt["redo_available"])

    def test_adjust_document_repairs_active_conflicts_without_pending(self):
        doc,art,first,_=self.fixture()
        second=word(first["signs"])
        doc["items"]=[art,first,second]
        doc["relations"]=[relation(first,art,x=1.1),relation(second,art,x=1.1)]
        fixed=transaction(doc,{"op":"adjust_document"})
        self.assertEqual(fixed["items"],doc["items"])
        self.assertFalse(any(p.get("linked_text_conflict") for p in placements(layout_document(fixed)).values()))
        self.assertEqual(fixed["relations"][0],doc["relations"][0])


    def test_pending_adjustment_preserves_preexisting_caption_even_if_later_in_stream(self):
        from mdwnfr.session import DocumentSession
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc,art,_,_=self.fixture(direction)
                new,old=word(['𓅓']),word(['𓅓'])
                doc['items']=[art,new,old]
                active=relation(old,art,x=1.1,y=.1)
                pending={**relation(new,art,x=1.1,y=.1),'pending':True}
                doc['relations']=[pending,active]
                before=deepcopy(doc)
                session=DocumentSession()
                session.open(doc)
                session.edit({'op':'adjust_document'})
                fixed=deepcopy(session.document)
                self.assertEqual(fixed['items'],before['items'])
                self.assertEqual(fixed['relations'][1],active)
                self.assertNotEqual(fixed['relations'][0]['anchor'],pending['anchor'])
                pos=placements(layout_document(fixed))
                self.assertGreater(pos[new['id']]['y'],pos[old['id']]['y'])
                self.assertFalse(any(p.get('linked_text_conflict') for p in pos.values()))
                self.assertEqual(layout_document(fixed),LayoutDocumentSession().open(fixed)['layout'])
                session.history('undo')
                self.assertEqual(session.document['relations'],before['relations'])
                session.history('redo')
                self.assertEqual(session.document['relations'],fixed['relations'])

    def test_pending_caption_range_prefers_downward_order(self):
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc,art,_,_=self.fixture(direction)
                words=[word(['𓅓']) for _ in range(3)]
                doc['items']=[art,*words]
                doc['relations']=[{**relation(w,art,x=.2,y=.1),'pending':True} for w in words]
                fixed=transaction(doc,{'op':'adjust_document'})
                pos=placements(layout_document(fixed))
                self.assertEqual(fixed['items'],doc['items'])
                self.assertTrue(all(pos[a['id']]['y']<pos[b['id']]['y'] for a,b in zip(words,words[1:])))
                self.assertFalse(any(p.get('linked_text_conflict') for p in pos.values()))

    def test_activation_rejects_preexisting_overlap_without_changing_authored_anchors(self):
        from mdwnfr.session import DocumentSession
        doc,art,_,_=self.fixture()
        old1,old2,new=[word(['𓅓']) for _ in range(3)]
        doc['items']=[art,old1,old2,new]
        doc['relations']=[relation(old1,art,x=1.1),relation(old2,art,x=1.1),{**relation(new,art,x=1.1),'pending':True}]
        before=deepcopy(doc)
        session=DocumentSession()
        session.open(doc)
        with self.assertRaisesRegex(ValueError,'Existing linked captions conflict'):
            session.edit({'op':'adjust_document'})
        self.assertEqual(session.document,before)
        self.assertEqual(session.undo,[])


    def test_active_and_pending_links_share_scope_without_dangling_preflight(self):
        from mdwnfr.session import DocumentSession
        doc,art,active,new=self.fixture()
        new=word(['𓈖'])
        doc['items']=[art,active,new]
        doc['relations']=[relation(active,art)]
        session=DocumentSession()
        session.open(doc)
        pending={**relation(new,art,x=.5,y=.2),'pending':True}
        session.edit({'op':'set_document','relations':[doc['relations'][0],pending]})
        self.assertEqual(session.document['relations'][1],pending)
        self.assertNotIn('linked_to',placements(layout_document(session.document))[new['id']])
        session.history('undo')
        self.assertEqual(session.document['relations'],doc['relations'])
        session.history('redo')
        self.assertEqual(session.document['relations'][1],pending)


    def test_adjust_repositions_collision_free_caption_inside_fixed_register(self):
        from mdwnfr.session import DocumentSession
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc=handle({'method':'new'})['document']
                art=clipart('amun-ra',20,flip='normal')
                label=word(['𓅓'])
                block=register(100,45,direction=direction,items=[art,label],fixed_width=True)
                block['relations']=[{**relation(label,art,x=3,y=.1),'pending':True}]
                doc['items']=[block]
                baseline=deepcopy(doc)
                session=DocumentSession()
                session.open(doc)
                original=layout_document(doc)
                session.edit({'op':'adjust_document'})
                fixed=deepcopy(session.document)
                result=fixed['items'][0]
                self.assertEqual(result['items'],block['items'])
                self.assertEqual(result['width_mm'],45)
                self.assertEqual(result['height_mm'],100)
                self.assertNotEqual(result['relations'][0]['anchor'],block['relations'][0]['anchor'])
                self.assertFalse(result['relations'][0].get('pending',False))
                page=placements(layout_document(fixed))[block['id']]['register']
                self.assertEqual(page['width'],45)
                self.assertTrue(all(0<=p['x'] and p['x']+p['width_mm']<=45+1e-6
                                    for p in placements({'pages':[page]}).values()))
                self.assertEqual(layout_document(fixed),LayoutDocumentSession().open(fixed)['layout'])
                self.assertEqual(doc,baseline)
                session.history('undo')
                self.assertEqual(layout_document(session.document)['pages'],original['pages'])
                session.history('redo')
                self.assertEqual(session.document['items'],fixed['items'])


    def test_adjust_multiple_pending_trees_in_fixed_register(self):
        from mdwnfr.session import DocumentSession
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc=handle({'method':'new'})['document']
                first=clipart('amun-ra',20,flip='normal')
                second=clipart('amun-ra',20,flip='normal')
                first['y_align']=0.
                second['y_align']=1.
                a,b=word(['𓅓']),word(['𓈖'])
                block=register(150,70,direction=direction,items=[first,a,second,b],fixed_width=True)
                # The second group's provisional anchor must not prevent
                # solving the first; both are far beyond the writing frame.
                block['relations']=[{**relation(b,second,x=3,y=.1),'pending':True},
                                    {**relation(a,first,x=3,y=.1),'pending':True}]
                doc['items']=[block]
                original=deepcopy(doc)
                session=DocumentSession()
                session.open(doc)
                before=layout_document(doc)
                session.edit({'op':'adjust_document'})
                fixed=deepcopy(session.document)
                result=fixed['items'][0]
                self.assertEqual(result['items'],block['items'])
                self.assertEqual(result['width_mm'],70)
                self.assertEqual(result['height_mm'],150)
                self.assertEqual([r['source_id'] for r in result['relations']],
                                 [r['source_id'] for r in block['relations']])
                self.assertTrue(all(not r.get('pending') for r in result['relations']))
                page=placements(layout_document(fixed))[block['id']]['register']
                self.assertEqual(page['width'],70)
                pos=placements({'pages':[page]})
                self.assertEqual(pos[a['id']]['linked_to'],first['id'])
                self.assertEqual(pos[b['id']]['linked_to'],second['id'])
                self.assertFalse(any(p.get('linked_text_conflict') for p in pos.values()))
                self.assertEqual(layout_document(fixed),LayoutDocumentSession().open(fixed)['layout'])
                self.assertEqual(doc,original)
                session.history('undo')
                self.assertEqual(layout_document(session.document)['pages'],before['pages'])
                session.history('redo')
                self.assertEqual(session.document['items'],fixed['items'])
                self.assertIsNone(session.edit({'op':'adjust_document'})['change'])


    def test_fixed_artwork_insertion_and_frame_shrink_are_atomic(self):
        from mdwnfr.session import DocumentSession
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc=handle({'method':'new'})['document']
                doc['direction']=direction
                session=DocumentSession()
                session.open(doc)
                session.edit({'op':'insert_clipart','artwork_id':'amun-ra','width_mm':200,'fixed_size':True})
                art=session.document['items'][0]
                self.assertTrue(art['fixed_size'])
                self.assertLess(art['width_mm'],200)
                before=deepcopy(session.document)
                p=placements(layout_document(before))[art['id']]
                self.assertAlmostEqual(p['width_mm'],art['width_mm'],places=5)
                with self.assertRaisesRegex(ValueError,'Fixed-size artwork'):
                    session.edit({'op':'set_document','papyrus_height_mm':80})
                self.assertEqual(session.document,before)
                with self.assertRaisesRegex(ValueError,'Fixed-size artwork'):
                    session.edit({'op':'set_clipart','id':art['id'],'width_mm':300})
                self.assertEqual(session.document,before)
                session.history('undo')
                self.assertEqual(session.document['items'],[])
                session.history('redo')
                self.assertEqual(session.document['items'],before['items'])
                self.assertEqual(layout_document(session.document),LayoutDocumentSession().open(session.document)['layout'])

    def test_fixed_artwork_survives_adjust_without_scaling(self):
        doc=handle({'method':'new'})['document']
        block=register(120,100,fixed_width=True)
        doc['items']=[block]
        doc=transaction(doc,{'op':'edit_register','id':block['id'],'path':[block['id']],
                             'command':{'op':'insert_clipart','artwork_id':'amun-ra',
                                        'width_mm':25,'fixed_size':True}})
        block=doc['items'][0]
        art=block['items'][0]
        label=word(['𓅓'])
        block['items'].append(label)
        block['relations']=[{**relation(label,art,x=.5,y=.1),'pending':True}]
        fixed=transaction(doc,{'op':'adjust_document'})
        self.assertEqual(fixed['items'][0]['items'][0],art)
        page=placements(layout_document(fixed))[block['id']]['register']
        self.assertAlmostEqual(placements({'pages':[page]})[art['id']]['width_mm'],art['width_mm'])
        with self.assertRaisesRegex(ValueError,'Fixed-size artwork'):
            transaction(fixed,{'op':'replace_register','id':block['id'],
                               'object':{**fixed['items'][0],'height_mm':40}})
        # Existing unmarked objects keep their earlier fit-to-frame geometry.
        legacy=clipart('amun-ra',200)
        legacy_doc={**doc,'items':[legacy],'relations':[]}
        self.assertLess(placements(layout_document(legacy_doc))[legacy['id']]['width_mm'],200)


    def test_new_caption_extent_does_not_recenter_fixed_artwork(self):
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc=handle({'method':'new'})['document']
                doc['direction']=direction
                doc=transaction(doc,{'op':'insert_clipart','artwork_id':'amun-ra',
                                     'width_mm':20,'fixed_size':True})
                art=doc['items'][0]
                label=word(['𓅓'])
                doc['items'].append(label)
                x=1.5 if direction=='ltr' else -1.0
                doc['relations']=[{**relation(label,art,x=x,y=1.1),'pending':True}]
                before=layout_document(doc)
                fixed=transaction(doc,{'op':'adjust_document'})
                after=layout_document(fixed)
                def owner_position(layout):
                    page=layout['pages'][0]
                    p=placements(layout)[art['id']]
                    lead=p['x'] if direction=='ltr' else page['width']-p['x']-p['width_mm']
                    return lead,p['y'],p['width_mm'],p['height']
                for a,b in zip(owner_position(before),owner_position(after)):
                    self.assertAlmostEqual(a,b,places=4)
                self.assertEqual(fixed['items'],doc['items'])
                self.assertEqual(after,LayoutDocumentSession().open(fixed)['layout'])


    def test_shared_anchor_caption_wraps_in_figure_facing_order(self):
        for facing in ('left','right'):
            with self.subTest(facing=facing):
                asset=next(a for a in artwork_catalog().values()
                           if a['native_facing']=='left')
                doc=handle({'method':'new'})['document']
                art=clipart(asset['id'],12,flip='normal' if facing=='left' else 'mirror')
                words=[word(['𓅓']) for _ in range(8)]
                # The first column starts near the bottom of the writing
                # frame. Further words must eventually start a new column.
                block=register(60,90,items=[art,*words],fixed_width=True)
                block['relations']=[{**relation(w,art,x=.5,y=0),'pending':True} for w in words]
                doc['items']=[block]
                fixed=transaction(doc,{'op':'adjust_document'})
                page=placements(layout_document(fixed))[block['id']]['register']
                pos=placements({'pages':[page]})
                self.assertEqual(fixed['items'][0]['items'],block['items'])
                self.assertFalse(any(p.get('linked_text_conflict') for p in pos.values()))
                for a,b in zip(words,words[1:]):
                    p,q=pos[a['id']],pos[b['id']]
                    rtl=p['direction']=='rtl'
                    same=abs((p['x']+p['width_mm']-q['x']-q['width_mm']) if rtl else (p['x']-q['x']))<1e-3
                    forward=q['x']+q['width_mm']<=p['x']+1e-3 if rtl else q['x']>=p['x']+p['width_mm']-1e-3
                    self.assertTrue((same and q['y']>=p['y']+p['height']-1e-3) or forward)
                self.assertEqual(layout_document(fixed),LayoutDocumentSession().open(fixed)['layout'])

    def test_ordered_caption_search_is_deterministic_in_nested_register(self):
        doc=handle({'method':'new'})['document']
        art=clipart('amun-ra',12,flip='normal')
        words=[word(['𓅓']),word(['𓈖']),word(['𓏏']),word(['𓅓'])]
        child=register(70,65,items=[art,*words],fixed_width=True)
        child['relations']=[{**relation(w,art,x=.5,y=.1),'pending':True} for w in words]
        parent=register(140,100,items=[child],fixed_width=True)
        doc['items']=[parent]
        baseline=deepcopy(doc)
        a=transaction(doc,{'op':'adjust_document'})
        b=transaction(deepcopy(doc),{'op':'adjust_document'})
        self.assertEqual(a,b)
        self.assertEqual(doc,baseline)
        self.assertEqual(a['items'][0]['items'][0]['items'],child['items'])
        self.assertEqual(layout_document(a),LayoutDocumentSession().open(a)['layout'])
