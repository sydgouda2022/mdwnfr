import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import clipart,word,register,transaction
from mdwnfr.stage import default_stage,asset_ratio
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.session import DocumentSession


def positions(layout):
    return {p['id']:p for page in layout['pages'] for col in page['columns'] for p in col['placements']}


def figure(asset,span,rank,scale=1,**kwargs):
    obj=clipart(asset)
    obj['stage']={**obj['stage'],'role':'figure','body_span':span,'importance':rank,
                  'scale':scale,**kwargs}
    return obj


class StageAdjustTests(unittest.TestCase):
    def doc(self):
        return handle({'method':'new'})['document']

    def test_rank_is_not_size_and_poses_share_body_scale(self):
        doc=self.doc()
        a=figure('amun',.7,1)
        b=figure('tefnut-seated',1.25,2)
        c=figure('horus-anthropic',.8,2,scale=2/3)
        outside=word(['𓅓'])
        doc['items']=[a,b,c,outside]
        changed=transaction(doc,{'op':'adjust_scene','index':0,'count':3,'reference_units':6})
        for obj,ratio in zip(changed['items'],[1,1,2/3]):
            if obj['type']=='word': continue
            self.assertAlmostEqual(obj['width_mm']*asset_ratio(obj)*obj['stage']['body_span'],90*ratio)
        self.assertEqual([x['id'] for x in changed['items']],[x['id'] for x in doc['items']])
        self.assertEqual(changed['items'][3],outside)
        self.assertEqual(changed['items'][0]['stage']['importance'],1)
        self.assertEqual(changed['items'][1]['stage']['importance'],2)
        again=transaction(changed,{'op':'adjust_scene','index':0,'count':3,'reference_units':6})
        self.assertEqual(again['items'],changed['items'])

    def test_ground_and_eye_alignment_and_elevation_are_independent(self):
        doc=self.doc()
        a=figure('amun',.7,1,alignment='ground')
        b=figure('tefnut-seated',1.25,2,alignment='ground',elevation_units=1)
        c=figure('horus-anthropic',.8,2,alignment='eyes',eye_y=.2,line=.5)
        doc['items']=[a,b,c]
        changed=transaction(doc,{'op':'adjust_scene','index':0,'count':3,'reference_units':5})
        p=positions(layout_document(changed))
        self.assertAlmostEqual(p[a['id']]['y']+p[a['id']]['height'],282,places=4)
        self.assertAlmostEqual(p[b['id']]['y']+p[b['id']]['height'],267,places=4)
        self.assertAlmostEqual(p[c['id']]['y']+.2*p[c['id']]['height'],150,places=4)
        self.assertEqual(layout_document(changed),LayoutDocumentSession().open(changed)['layout'])

    def test_composite_root_alignment_and_attached_animal(self):
        doc=self.doc()
        a=figure('amun',.8,1,alignment='ground',line=.8)
        bird=clipart('bennu',20)
        bird['stage']={**bird['stage'],'role':'animal','medium':'air','follow_owner_scale':True}
        caption=word(['𓅓'])
        doc['items']=[a,bird,caption]
        doc['relations']=[
            {'source_id':bird['id'],'target_id':a['id'],'kind':'attached','anchor':{'x':1,'y':.2}},
            {'source_id':caption['id'],'target_id':a['id'],'kind':'label','anchor':{'x':0,'y':-.1}}]
        changed=transaction(doc,{'op':'adjust_scene','index':0,'count':3,'reference_units':5})
        ratio=changed['items'][0]['width_mm']/a['width_mm']
        self.assertAlmostEqual(changed['items'][1]['width_mm'],20*ratio)
        self.assertEqual(changed['items'][2],caption)
        self.assertEqual(doc['relations'],changed['relations'])
        p=positions(layout_document(changed))
        self.assertAlmostEqual(p[a['id']]['y']+p[a['id']]['height'],18+264*.8,places=4)
        self.assertAlmostEqual(p[bird['id']]['x']-p[a['id']]['x'],p[a['id']]['width_mm'],places=4)

    def test_register_uses_local_grid_and_history_is_atomic(self):
        doc=self.doc()
        fig=figure('amun',.8,1)
        group=register(100,items=[fig])
        doc['items']=[group]
        s=DocumentSession();s.open(doc)
        result=s.edit({'op':'adjust_scene','index':0,'count':1,'reference_units':6})
        changed=deepcopy(s.document)
        art=changed['items'][0]['items'][0]
        self.assertAlmostEqual(art['width_mm']*asset_ratio(art)*.8,30)
        self.assertEqual(result['change']['kind'],'splice')
        s.history('undo')
        self.assertEqual(s.document['items'],doc['items'])
        s.history('redo')
        self.assertEqual(s.document['items'],changed['items'])

    def test_unmeasured_and_impossible_edits_not_silently_scaled(self):
        doc=self.doc()
        art=clipart('amun')
        doc['items']=[art]
        with self.assertRaises(ValueError):
            transaction(doc,{'op':'adjust_scene','index':0,'count':1,'reference_units':6})
        with self.assertRaises(ValueError):
            transaction(doc,{'op':'set_stage','id':art['id'],'stage':{**art['stage'],'alignment':'eyes'}})
        calibrated=figure('amun',.8,1,alignment='ground',elevation_units=30)
        doc['items']=[calibrated]
        with self.assertRaises(ValueError):
            transaction(doc,{'op':'adjust_scene','index':0,'count':1,'reference_units':5})

    def test_set_stage_and_adjust_in_one_transaction_and_manual_resize_undo(self):
        doc=self.doc()
        art=clipart('amun')
        doc['items']=[art]
        s=DocumentSession();s.open(doc)
        s.edit({'op':'set_stage','id':art['id'],'stage':{**art['stage'],'role':'figure','body_span':.8},
                'reference_units':6})
        adjusted=deepcopy(s.document['items'][0])
        self.assertEqual(adjusted['stage']['reference_units'],6)
        s.edit({'op':'set_clipart','id':art['id'],'width_mm':20})
        self.assertIsNone(s.document['items'][0]['stage']['reference_units'])
        s.history('undo')
        self.assertEqual(s.document['items'][0],adjusted)
        s.history('undo')
        self.assertEqual(s.document['items'][0],art)
