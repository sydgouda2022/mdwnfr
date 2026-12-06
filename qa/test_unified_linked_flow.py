"""Linked ranges must share the regular writing geometry, not a second grid."""
import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import clipart, word, transaction, asset_mask
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession

def words(layout):
    return [p for page in layout['pages'] for col in page['columns']
            for p in col['placements'] if p['type']=='word']

def figure(layout, ident):
    return next(p for page in layout['pages'] for col in page['columns']
                for p in col['placements'] if p['id']==ident)

def link(w, art, **extra):
    return {'source_id':w['id'],'target_id':art['id'],'kind':'label',
            'anchor':{'x':.5,'y':0},**extra}

class UnifiedLinkedFlow(unittest.TestCase):
    def test_flow_is_identical_to_regular_columns_and_reflows_on_resize(self):
        for direction in ('ltr','rtl'):
            with self.subTest(direction=direction):
                doc=handle({'method':'new'})['document']
                doc['direction']=direction
                art=clipart('maat-winged',90,'normal')
                art['fixed_size']=True
                art['y_align']=.35
                text=[word(['𓅓','𓏏','𓈖']) for _ in range(280)]
                doc['items']=[art,*text]
                ordinary=layout_document(doc)
                doc['relations']=[link(w,art,pending=True,flow=True) for w in text]
                self.assertEqual(layout_document(doc)['pages'],ordinary['pages'])
                active=transaction(doc,{'op':'adjust_document'})
                for candidate in (active,transaction(active,{'op':'set_clipart',
                                       'id':art['id'],'width_mm':130})):
                    before=deepcopy(candidate)
                    full=layout_document(candidate)
                    self.assertEqual(full,LayoutDocumentSession().open(candidate)['layout'])
                    unlinked={**candidate,'relations':[]}
                    baseline=layout_document(unlinked)
                    self.assertEqual([w['id'] for w in words(full)],[w['id'] for w in text])
                    self.assertEqual([w['linked_to'] for w in words(full)],[art['id']]*len(text))
                    self.assertEqual([dict((k,v) for k,v in w.items() if k!='linked_to')
                                      for w in words(full)],words(baseline))
                    self.assertEqual([p['dividers'] for p in full['pages']],
                                     [p['dividers'] for p in baseline['pages']])
                    self.assertTrue(full['pages'][0]['dividers'])
                    self.assertEqual(candidate,before)
                    p=figure(full,art['id'])
                    body={'x':p['x'],'y':p['y'],'width':p['width_mm'],'height':p['height'],
                          'mask':asset_mask(art),'flip':p['resolved_flip']}
                    for w in words(full):
                        q=w['quadrat']
                        rects=[(w['x']+(q['width']-g['x']-g['width'] if direction=='rtl' else g['x']),
                                w['y']+g['y'],g['width'],g['height']) for g in q['signs']]
                        # Canonical geometry is serialized to five decimals.
                        # Measure blocked length rather than mistaking boundary
                        # rounding for meaningful penetration of the silhouette.
                        from mdwnfr.silhouette import free_sectors
                        for x,y,gwidth,gheight in rects:
                            safe=free_sectors(p['artwork_id'],mask=body['mask'],
                                image_width=body['width'],image_height=body['height'],
                                x_offset=body['x'],image_top=body['y'],
                                slot_left=x,slot_right=x+gwidth,top=y,bottom=y+gheight,
                                clearance=full['column_width_mm']/10,flip=body['flip'])
                            blocked=gheight-sum(b-a for a,b in safe)
                            self.assertLessEqual(blocked,.0001,
                                f"{direction}: artwork width {p['width_mm']}, blocked ink {blocked} mm")

    def test_adjust_converts_old_contiguous_range_preserving_manual_caption(self):
        doc=handle({'method':'new'})['document']
        art=clipart('maat-winged',75)
        text=[word(['𓅓']) for _ in range(36)]
        caption=word(['𓏏'])
        doc['items']=[*text,art,caption]
        manual=link(caption,art,flow=False)
        manual['anchor']={'x':1.1,'y':.1}
        doc['relations']=[link(w,art) for w in text]+[manual]
        active=transaction(doc,{'op':'adjust_document','flow_ranges':True})
        self.assertEqual(active['items'],doc['items'])
        self.assertTrue(all(r.get('flow') for r in active['relations'][:-1]))
        self.assertEqual(active['relations'][-1],manual)
        result=layout_document(active)
        self.assertEqual(result,LayoutDocumentSession().open(active)['layout'])
        self.assertEqual([p['id'] for p in words(result) if p['id']!=caption['id']],
                         [w['id'] for w in text])
        a,b=figure(result,art['id']),figure(result,caption['id'])
        self.assertAlmostEqual(b['x']-a['x'],a['width_mm']*1.1,places=4)
        self.assertEqual(transaction(active,{'op':'adjust_document','flow_ranges':True})['relations'],
                         active['relations'])

if __name__=='__main__':
    unittest.main()
