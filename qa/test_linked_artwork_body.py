"""Author-directed regressions: text cannot occupy a linked artwork's body."""
import unittest
from copy import deepcopy
from mdwnfr.document import new_document, clipart, word, transaction, asset_mask
from mdwnfr.layout import layout_document, artwork_ink_conflict
from mdwnfr.layout_sync import LayoutDocumentSession


def placed(layout):
    return {p['id']:p for page in layout['pages'] for col in page['columns']
            for p in col['placements']}


def relation(source, target, pending=False):
    return {'source_id':source['id'], 'target_id':target['id'], 'kind':'label',
            'anchor':{'x':.5,'y':.5}, **({'pending':True} if pending else {})}


class LinkedArtworkBody(unittest.TestCase):
    def assert_clear(self, doc, art, labels):
        result=layout_document(doc)
        self.assertEqual(result,LayoutDocumentSession().open(doc)['layout'])
        p=placed(result)
        a=p[art['id']]
        body={'x':a['x'],'y':a['y'],'width':a['width_mm'],'height':a['height'],
              'mask':asset_mask(art),'flip':a['resolved_flip']}
        for label in labels:
            q=p[label['id']]
            self.assertEqual(q['linked_to'],art['id'])
            self.assertFalse(q.get('linked_text_conflict',False))
            rectangles=[(q['x']+(q['width_mm']-g['x']-g['width']
                if q['direction']=='rtl' else g['x']),q['y']+g['y'],g['width'],g['height'])
                for g in q['quadrat']['signs']]
            self.assertFalse(artwork_ink_conflict(rectangles,[body],result['column_width_mm']/10),
                'A linked word must not penetrate the protected body')

    def test_existing_caption_inside_apis_is_repaired_only_on_adjust(self):
        for direction in ('ltr','rtl'):
            for flip in ('normal','mirror'):
                with self.subTest(direction=direction,flip=flip):
                    doc=new_document('Apis caption',direction=direction,surface='papyrus',font_size_pt=10)
                    art=clipart('apis',75,flip)
                    caption=word(['𓅓'])
                    doc['items']=[art,caption]
                    doc['relations']=[relation(caption,art)]
                    old=deepcopy(doc)
                    self.assertTrue(placed(layout_document(doc))[caption['id']]['linked_text_conflict'])
                    revised=transaction(doc,{'op':'adjust_document'})
                    self.assertNotEqual(revised['relations'],old['relations'])
                    self.assertEqual(revised['items'],old['items'])
                    self.assertEqual(doc,old)
                    self.assert_clear(revised,art,[caption])

    def test_more_than_256_members_and_64_words_can_link_to_one_figure(self):
        for direction in ('ltr','rtl'):
            with self.subTest(direction=direction):
                doc=new_document('Long Apis caption',direction=direction,surface='papyrus',font_size_pt=10)
                art=clipart('apis',75,'normal')
                captions=[word(['𓅓']) for _ in range(270)]
                doc['items']=[art,*captions]
                old=deepcopy(doc)
                pending=[relation(w,art,True) for w in captions]
                linked=transaction(doc,{'op':'set_document','relations':pending})
                self.assertEqual(len(linked['relations']),270)
                revised=transaction(linked,{'op':'adjust_document'})
                self.assertEqual(len(revised['relations']),270)
                self.assertFalse(any(r.get('pending') for r in revised['relations']))
                self.assertEqual(revised['items'],old['items'])
                self.assert_clear(revised,art,captions)


if __name__=='__main__':
    unittest.main()
