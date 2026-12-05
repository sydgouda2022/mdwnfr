import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import word,register,transaction
from mdwnfr.layout import LayoutSession,layout_document,expand_compact_layout,typeset_register,_register_geometry_cached


class LocalReflowTests(unittest.TestCase):
    def doc(self,direction):
        doc=handle({'method':'new'})['document']
        doc['direction']=direction
        doc['items']=[word(['𓅓','𓏏','𓈖'] if i%3 else ['𓂋']) for i in range(240)]
        return doc

    def test_reuses_completed_text_lanes_in_both_directions_and_modes(self):
        for direction in ('rtl','ltr'):
            for compact in (True,False):
                with self.subTest(direction=direction,compact=compact):
                    doc=self.doc(direction)
                    session=LayoutSession(compact=compact)
                    old,_=session.calculate(doc)
                    edited=transaction(doc,{'op':'splice','index':190,'delete_count':1,
                                             'objects':[word(['𓅓']),word(['𓈖','𓏏'])]})
                    new,stats=session.calculate(edited)
                    self.assertEqual(stats['mode'],'papyrus_text_prefix')
                    self.assertGreater(stats['reused_prefix_columns'],0)
                    self.assertLess(stats['start_index'],190)
                    projected=expand_compact_layout(new,{w['id']:w for w in edited['items']}) if compact else new
                    self.assertEqual(projected,layout_document(edited))

    def test_append_does_not_reuse_unfinished_last_lane(self):
        doc=self.doc('rtl')
        session=LayoutSession()
        old,_=session.calculate(doc)
        newdoc=transaction(doc,{'op':'insert_word','signs':['𓅓','𓏏']})
        new,stats=session.calculate(newdoc)
        self.assertLess(stats['reused_prefix_columns'],len(old['pages'][0]['columns']))
        self.assertEqual(new,layout_document(newdoc))

    def test_register_cached_without_aliasing_and_invalidated_on_local_edit(self):
        _register_geometry_cached.cache_clear()
        block=register(100,60,items=[word(['𓅓','𓏏'])])
        first=typeset_register(block)
        moved={**block,'x_offset_mm':30}
        second=typeset_register(moved)
        self.assertEqual(first,second)
        self.assertGreater(_register_geometry_cached.cache_info().hits,0)
        second['columns'].clear()
        self.assertEqual(typeset_register(block),first)
        revised=deepcopy(block)
        revised['items'].append(word(['𓈖']))
        self.assertNotEqual(typeset_register(revised),first)

    def test_mixed_stream_keeps_register_internal_geometry_when_root_text_changes(self):
        doc=self.doc('rtl')
        block=register(100,50,items=[word(['𓅓','𓏏'])])
        doc['items']=[*doc['items'][:12],block,*doc['items'][12:24]]
        session=LayoutSession()
        old,_=session.calculate(doc)
        revised=transaction(doc,{'op':'splice','index':0,'delete_count':0,
                                   'objects':[word(['𓂋']) for _ in range(10)]})
        new,stats=session.calculate(revised)
        def local(layout):
            return next(p['register'] for c in layout['pages'][0]['columns'] for p in c['placements'] if p['id']==block['id'])
        self.assertEqual(local(old),local(new))
        self.assertEqual(new,layout_document(revised))


    def test_protected_register_displaces_preceding_text_in_both_directions(self):
        from mdwnfr.layout_sync import LayoutDocumentSession
        for direction in ('rtl','ltr'):
            with self.subTest(direction=direction):
                doc=handle({'method':'new'})['document']
                doc['direction']=direction
                # Entire writing height: ordinary ink cannot occupy its band.
                block=register(264,60)
                preceding=[word(['𓅓','𓏏']) for _ in range(8)]
                doc['items']=[*preceding,block,word(['𓈖'])]
                original=deepcopy(doc)
                result,stats=LayoutSession().calculate(doc)
                self.assertEqual(stats['mode'],'protected_object_reflow')
                page=result['pages'][0]
                pos={p['id']:p for c in page['columns'] for p in c['placements']}
                protected=pos[block['id']]
                for w in [*preceding,doc['items'][-1]]:
                    p=pos[w['id']]
                    for glyph in p['quadrat']['signs']:
                        gx=p['x']+(p['quadrat']['width']-glyph['x']-glyph['width']
                                   if direction=='rtl' else glyph['x'])
                        self.assertTrue(gx+glyph['width']<=protected['x']+1e-4
                                        or gx>=protected['x']+protected['width_mm']-1e-4)
                # Compare logical leading anchor with a document containing
                # the register first. Absolute RTL x may change as width grows.
                alone=layout_document({**doc,'items':[block]})['pages'][0]
                q=next(p for c in alone['columns'] for p in c['placements'])
                lead=lambda page,p: page['width']-p['x']-p['width_mm'] if direction=='rtl' else p['x']
                self.assertAlmostEqual(lead(page,protected),lead(alone,q),places=4)
                self.assertEqual(doc,original)
                self.assertEqual(result,LayoutDocumentSession().open(doc)['layout'])
                self.assertEqual(protected['height'],264)
                self.assertEqual(protected['width_mm'],60)


    def test_bounded_projection_includes_reserved_overlay_outside_stream_slice(self):
        from mdwnfr.layout_sync import LayoutDocumentSession
        for direction in ('rtl','ltr'):
            doc=handle({'method':'new'})['document']
            doc['direction']=direction
            block=register(264,60)
            doc['items']=[word(['𓅓','𓏏']) for _ in range(8)]+[block,word(['𓈖'])]
            mirror=LayoutDocumentSession()
            full=mirror.open(doc)['layout']['pages'][0]
            object_column=next(c for c in full['columns'] if any(p['id']==block['id'] for p in c['placements']))
            # Reflow leaves empty reading slots in the protected band.
            # Their viewport must still render the register, even though the
            # zero-span seed appears later in logical stream order.
            protected=next(p for p in object_column['placements'] if p['id']==block['id'])
            probe=next(c for c in full['columns'] if c['index']!=object_column['index']
                       and c['x']<protected['x']+protected['width_mm']
                       and c['x']+c['width']>protected['x'])
            window=mirror.columns(doc['id'],doc['revision'],0,probe['index'],1)['page']
            self.assertTrue(any(p['id']==block['id'] for c in window['columns'] for p in c['placements']))
