import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import word,transaction
from mdwnfr.layout import _adaptive_candidates,_cached_quadrat,layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.quadrat import _shape_ratio,regrouping_cost


class AdaptiveQuadratTests(unittest.TestCase):
    def test_legal_alternatives_keep_spelling_and_ratios(self):
        from mdwnfr.quadrat import glyph_profiles
        small=[sign for sign,p in glyph_profiles().items() if p['quadrat_class']=='small']
        signs=tuple(small[:4])
        ratios=tuple(_shape_ratio(s,None) for s in signs)
        natural=_cached_quadrat(signs,7.0,ratios)
        candidates=_adaptive_candidates(signs,7.0,ratios)
        self.assertTrue(candidates)
        self.assertTrue(any(shape.height>natural.height for _,_,shape in candidates))
        for cost,code,shape in candidates:
            self.assertEqual(tuple(g.sign for g in shape.signs),signs)
            self.assertEqual(cost,regrouping_cost(natural,shape))
            self.assertEqual(shape,_cached_quadrat(signs,7.0,ratios,regroup=code))
            for g,r in zip(shape.signs,ratios):
                self.assertAlmostEqual(g.width/g.height,r)
                self.assertGreaterEqual(g.x,-1e-8)
                self.assertLessEqual(g.x+g.width,7+1e-8)

    def test_boundary_regrouping_preserves_ids_and_compact_projection(self):
        from mdwnfr.quadrat import glyph_profiles
        signs=[s for s,p in glyph_profiles().items() if p['quadrat_class']=='small'][:4]
        doc=handle({'method':'new'})['document']
        doc=transaction(doc,{'op':'set_document','papyrus_height_mm':80,'margins_mm':{'left':5,'right':5,'top':5,'bottom':5}})
        doc['items']=[word(signs) for _ in range(160)]
        before=deepcopy(doc)
        full=layout_document(doc)
        self.assertEqual(full,LayoutDocumentSession().open(deepcopy(doc))['layout'])
        positions=[p for page in full['pages'] for c in page['columns'] for p in c['placements']]
        self.assertEqual([p['id'] for p in positions],[w['id'] for w in doc['items']])
        for placement,item in zip(positions,doc['items']):
            self.assertEqual([g['id'] for g in placement['quadrat']['signs']],item['symbol_ids'])
            self.assertLessEqual(placement['y']+max(g['y']+g['height'] for g in placement['quadrat']['signs']),75.0001)
        self.assertEqual(doc,before)
        self.assertTrue(any(c.get('adaptive_variants') for page in full['pages'] for c in page['columns']))

    def test_natural_grouping_unchanged_away_from_boundary(self):
        doc=handle({'method':'new'})['document']
        doc['items']=[word(['𓅓','𓏏'])]
        result=layout_document(doc)
        self.assertFalse(any(c.get('adaptive_variants') for page in result['pages'] for c in page['columns']))
