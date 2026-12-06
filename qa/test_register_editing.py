import unittest
from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import register,word,clipart,transaction
from mdwnfr.session import DocumentSession
from mdwnfr.stage import asset_ratio
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession


class RegisterEditingTests(unittest.TestCase):
    def fixture(self):
        doc=handle({'method':'new'})['document']
        w=word(['𓅓','𓏏'])
        art=clipart('amun',10)
        inner=register(50,items=[w,art])
        outer=register(120,items=[inner])
        doc['items']=[outer,word(['𓈖'])]
        return doc,outer,inner,w,art

    def action(self,outer,inner,command):
        return {'op':'edit_register','id':outer['id'],'path':[outer['id'],inner['id']],
                'command':command}

    def test_deep_edit_and_undo_keep_ids(self):
        doc,outer,inner,w,art=self.fixture()
        before=deepcopy(doc)
        s=DocumentSession();s.open(doc)
        receipt=s.edit(self.action(outer,inner,{'op':'replace_signs','id':w['id'],'signs':['𓅓','𓈖']}))
        changed=deepcopy(s.document)
        actual=changed['items'][0]['items'][0]['items'][0]
        self.assertEqual(actual['id'],w['id'])
        self.assertEqual(actual['symbol_ids'][0],w['symbol_ids'][0])
        self.assertEqual(receipt['change']['kind'],'update')
        self.assertEqual(changed['items'][1],doc['items'][1])
        self.assertEqual(doc,before)
        self.assertEqual(layout_document(changed),LayoutDocumentSession().open(changed)['layout'])
        s.history('undo')
        self.assertEqual(s.document['items'],doc['items'])
        s.history('redo')
        self.assertEqual(s.document['items'],changed['items'])

    def test_local_link_move_and_delete(self):
        doc,outer,inner,w,art=self.fixture()
        relation={'source_id':w['id'],'target_id':art['id'],'kind':'label','anchor':{'x':.2,'y':0}}
        changed=transaction(doc,self.action(outer,inner,{'op':'set_document','relations':[relation]}))
        self.assertEqual(changed['items'][0]['items'][0]['relations'],[relation])
        self.assertEqual(changed['relations'],[])
        s=DocumentSession();s.open(changed)
        s.edit(self.action(outer,inner,{'op':'move','id':art['id'],'index':0}))
        moved=deepcopy(s.document)
        self.assertEqual(moved['items'][0]['items'][0]['items'][0]['id'],art['id'])
        self.assertEqual(moved['items'][0]['items'][0]['relations'],[relation])
        s.edit(self.action(outer,inner,{'op':'delete','id':art['id']}))
        detached=deepcopy(s.document)
        self.assertEqual(detached['items'][0]['items'][0]['items'],[w])
        self.assertEqual(detached['items'][0]['items'][0]['relations'],[])
        self.assertEqual(detached['items'][1],doc['items'][1])
        self.assertEqual(layout_document(detached),LayoutDocumentSession().open(detached)['layout'])
        s.history('undo')
        self.assertEqual(s.document['items'],moved['items'])
        s.history('redo')
        self.assertEqual(s.document['items'],detached['items'])

    def test_reject_invalid_path_and_local_root_changes(self):
        doc,outer,inner,w,art=self.fixture()
        with self.assertRaises(ValueError):
            transaction(doc,{**self.action(outer,inner,{'op':'delete','id':w['id']}),'path':[outer['id'],'missing']})
        with self.assertRaises(ValueError):
            transaction(doc,self.action(outer,inner,{'op':'set_document','surface':'A4'}))
        with self.assertRaises(ValueError):
            transaction(doc,self.action(outer,inner,{'op':'replace_signs','id':doc['items'][1]['id'],'signs':['𓅓']}))

    def test_deep_stage_adjustment_uses_local_grid_and_history(self):
        doc,outer,inner,w,art=self.fixture()
        s=DocumentSession();s.open(doc)
        stage={**art['stage'],'role':'figure','body_span':.8}
        s.edit(self.action(outer,inner,{'op':'set_stage','id':art['id'],
            'stage':stage,'reference_units':8}))
        changed=deepcopy(s.document)
        adjusted=changed['items'][0]['items'][0]['items'][1]
        units=inner['style_profile']['grid_rows']
        self.assertAlmostEqual(adjusted['width_mm']*asset_ratio(adjusted)*.8,50/units*8)
        self.assertEqual(adjusted['id'],art['id'])
        self.assertEqual(changed['items'][1],doc['items'][1])
        self.assertEqual(changed['items'][0]['items'][0]['items'][0],w)
        self.assertEqual(layout_document(changed),LayoutDocumentSession().open(changed)['layout'])
        s.history('undo')
        self.assertEqual(s.document['items'],doc['items'])
        s.history('redo')
        self.assertEqual(s.document['items'],changed['items'])
        s.edit(self.action(outer,inner,{'op':'adjust_scene','index':0,'count':2,'reference_units':7}))
        resized=s.document['items'][0]['items'][0]['items'][1]
        self.assertAlmostEqual(resized['width_mm']*asset_ratio(resized)*.8,50/units*7)
        self.assertEqual(s.document['items'][1],doc['items'][1])
