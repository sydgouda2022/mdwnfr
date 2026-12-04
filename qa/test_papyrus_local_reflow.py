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
