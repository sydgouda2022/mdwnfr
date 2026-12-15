import json
from mdwnfr.session import DocumentSession
import unittest,base64,hashlib,struct,zlib
from copy import deepcopy
from unittest.mock import patch
from mdwnfr.api import handle
from mdwnfr.document import clipart,word,register,artwork_catalog,portable_document,assert_document,transaction
from mdwnfr.layout import layout_document
from mdwnfr.stage import asset_ratio


def png():
    def chunk(name,data):
        return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0\x80\x80\x80\xff'))+chunk(b'IEND',b'')


class PortableArtworkTests(unittest.TestCase):
    def fixture(self):
        doc=handle({'method':'new'})['document']
        art=clipart('amun')
        block=register(150,items=[clipart('amun',20),word(['𓅓'])])
        doc['items']=[art,block]
        raw=png()
        data={'data_url':'data:image/png;base64,'+base64.b64encode(raw).decode(),
              'pixel_width':1,'pixel_height':1,'sha256':hashlib.sha256(raw).hexdigest(),
              'source_sha256':artwork_catalog()['amun']['sha256']}
        return doc,data

    def test_recursive_snapshot_preserves_layout_without_catalogue(self):
        doc,data=self.fixture()
        before=deepcopy(doc)
        layout=layout_document(doc)
        portable=portable_document(doc,{'amun':data})
        self.assertEqual(doc,before)
        self.assertEqual(layout_document(portable),layout)
        self.assertEqual(portable['items'][0]['asset_snapshot'],portable['items'][1]['items'][0]['asset_snapshot'])
        with patch('mdwnfr.document.artwork_catalog',side_effect=AssertionError('catalogue not available')), patch('mdwnfr.layout.artwork_catalog',side_effect=AssertionError('catalogue not available')), patch('mdwnfr.silhouette._profiles',side_effect=AssertionError('mask library not available')):
            assert_document(portable)
            self.assertEqual(layout_document(portable),layout)
            self.assertGreater(asset_ratio(portable['items'][0]),0)
            restored=handle({'method':'import_document','document':portable})['document']
            self.assertEqual(restored['items'],portable['items'])

    def test_mixed_backup_after_adjust_undo_and_redo(self):
        doc, data = self.fixture()
        level = doc["items"][1]
        nested_art, label = level["items"]
        level["relations"] = [{"source_id": label["id"], "target_id": nested_art["id"],
                               "kind": "label", "anchor": {"x": .2, "y": .1}, "pending": True}]
        doc["items"].insert(0, word(["𓈖"]))
        portable = portable_document(doc, {"amun": data})
        original = deepcopy(portable)
        session = DocumentSession()
        session.open(portable)
        session.edit({"op": "adjust_document", "flow_ranges": True})
        adjusted = deepcopy(session.document)
        self.assertFalse(adjusted["items"][2]["relations"][0].get("pending"))
        session.history("undo")
        self.assertEqual(session.document["items"], original["items"])
        session.history("redo")
        self.assertEqual(session.document["items"], adjusted["items"])
        exported = json.loads(json.dumps(session.document))
        reopened = handle({"method": "import_document", "document": exported})["document"]
        self.assertNotEqual(reopened["id"], doc["id"])
        self.assertEqual(reopened["revision"], 0)
        self.assertEqual(reopened["items"], adjusted["items"])
        self.assertEqual(reopened["style_profile"], original["style_profile"])
        self.assertEqual(layout_document(reopened)["pages"], layout_document(adjusted)["pages"])
        self.assertEqual(portable, original)

    def test_snapshot_insertion_and_checksum_rejection(self):
        doc,data=self.fixture()
        inserted=transaction(doc,{'op':'insert_clipart','artwork_id':'amun','embedded':data})
        item=inserted['items'][-1]
        self.assertIn('asset_snapshot',item)
        invalid=deepcopy(inserted)
        invalid['items'][-1]['asset_snapshot']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):
            assert_document(invalid)
        with self.assertRaises(ValueError):
            portable_document(doc,{})

    def test_existing_snapshot_not_replaced_by_export(self):
        doc,data=self.fixture()
        portable=portable_document(doc,{'amun':data})
        self.assertEqual(portable_document(portable,{}),portable)
