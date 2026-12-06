"""Protect enclosed body holes without reserving genuine exterior gaps."""
import base64
import unittest
from copy import deepcopy

from mdwnfr.document import asset_mask, clipart, new_document, word
from mdwnfr.layout import layout_document, incremental_layout_document, expand_compact_layout
from mdwnfr.silhouette import (_mask_rows, _profiles, occupied_body_mask, free_sectors,
                              silhouettes_collide, solid_object_mask, union_object_mask)

def fixture():
    # Closed torso, open bay between two legs, and a detached disk.
    rows = [0] * 256
    def rect(x0,y0,x1,y1):
        bits=((1<<(x1-x0))-1)<<(256-x1)
        for y in range(y0,y1):
            rows[y] |= bits
    rect(40,40,216,44)
    rect(40,100,216,104)
    rect(40,40,44,104)
    rect(212,40,216,104)
    rect(45,104,65,210)
    rect(190,104,210,210)
    rect(80,10,100,25)
    return base64.b64encode(b''.join(r.to_bytes(32,'big') for r in rows)).decode('ascii')

def covered(mask,x,y):
    return bool(_mask_rows(mask)[y] & (1<<(255-x)))

class OccupiedArtworkBody(unittest.TestCase):
    def test_closed_body_and_open_leg_gap(self):
        raw=fixture()
        body=occupied_body_mask(raw)
        self.assertFalse(covered(raw,120,70))
        self.assertTrue(covered(body,120,70))
        self.assertFalse(covered(body,120,150))
        self.assertFalse(covered(body,120,30))
        self.assertFalse(covered(body,2,70))
        self.assertEqual(occupied_body_mask(body),body)
        self.assertEqual(occupied_body_mask(solid_object_mask()),solid_object_mask())
        self.assertEqual(asset_mask({'type':'image','mask':raw}),body)
        self.assertEqual(asset_mask({'type':'clipart','asset_snapshot':{'mask':raw}}),body)
        self.assertFalse(covered(raw,120,70),'Saved alpha remains untouched')
        for flip in ('normal','mirror'):
            self.assertEqual(free_sectors(None,mask=body,image_width=256,image_height=256,
                x_offset=0,image_top=0,slot_left=120,slot_right=121,top=40,bottom=104,
                clearance=0,flip=flip),[])
            self.assertEqual(free_sectors(None,mask=body,image_width=256,image_height=256,
                x_offset=0,image_top=0,slot_left=120,slot_right=121,top=110,bottom=200,
                clearance=0,flip=flip),[(110,200)])
        self.assertTrue(silhouettes_collide(
            {'x':0,'y':0,'width':256,'height':256,'mask':body},
            {'x':120,'y':70,'width':4,'height':4,'mask':solid_object_mask()},0))
        self.assertFalse(silhouettes_collide(
            {'x':0,'y':0,'width':256,'height':256,'mask':body},
            {'x':120,'y':150,'width':4,'height':4,'mask':solid_object_mask()},0))

    def test_separate_components_do_not_fill_union_holes(self):
        parts=[{'x':0,'y':0,'width':256,'height':10},
               {'x':0,'y':246,'width':256,'height':10},
               {'x':0,'y':10,'width':10,'height':236},
               {'x':246,'y':10,'width':10,'height':236}]
        union=union_object_mask(256,256,parts)
        self.assertFalse(covered(union,128,128))

    def test_apis_protection_in_final_full_and_compact_layout(self):
        raw=_profiles()['apis']['mask']
        protected=occupied_body_mask(raw)
        self.assertNotEqual(raw,protected)
        self.assertTrue(covered(protected,128,160))
        for direction in ('ltr','rtl'):
            with self.subTest(direction=direction):
                doc=new_document('Apis body',direction=direction,surface='papyrus',font_size_pt=10)
                bull=clipart('apis',75,'auto')
                bull['x_offset_mm']=-30
                bull['y_align']=.4
                doc['items']=[word(['𓅓','𓏏'] if i%3 else ['𓈖']) for i in range(600)]
                doc['items'].insert(240,bull)
                before=deepcopy(doc)
                full=layout_document(doc)
                compact,_=incremental_layout_document(doc,compact=True)
                detailed=expand_compact_layout(compact,{i['id']:i for i in doc['items']})
                for layout in (full,detailed):
                    page=layout['pages'][0]
                    art=next(p for c in page['columns'] for p in c['placements'] if p['id']==bull['id'])
                    gap=layout['column_width_mm']/10
                    for col in page['columns']:
                        for p in col['placements']:
                            if p['type']!='word':
                                continue
                            q=p['quadrat']
                            for g in q['signs']:
                                x=p['x']+(q['width']-g['x']-g['width'] if direction=='rtl' else g['x'])
                                y=p['y']+g['y']
                                if x>=art['x']+art['width_mm']+gap or x+g['width']<=art['x']-gap:
                                    continue
                                free=free_sectors(None,mask=protected,image_width=art['width_mm'],
                                    image_height=art['height'],x_offset=art['x'],image_top=art['y'],
                                    flip=art['resolved_flip'],slot_left=x,slot_right=x+g['width'],
                                    top=y-.0002,bottom=y+g['height']+.0002,clearance=gap)
                                self.assertTrue(any(a<=y+.0004 and b>=y+g['height']-.0004 for a,b in free))
                    for line in page['dividers']:
                        free=free_sectors(None,mask=protected,image_width=art['width_mm'],
                            image_height=art['height'],x_offset=art['x'],image_top=art['y'],
                            flip=art['resolved_flip'],slot_left=line['x']-line['thickness_mm']/2,
                            slot_right=line['x']+line['thickness_mm']/2,top=line['y1']-.0002,
                            bottom=line['y2']+.0002,clearance=gap)
                        self.assertTrue(any(a<=line['y1']+.0004 and b>=line['y2']-.0004 for a,b in free))
                self.assertEqual(doc,before)

if __name__=='__main__':
    unittest.main()
