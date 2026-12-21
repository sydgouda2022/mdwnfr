"""Temporary editing projections never own the document or its history."""
import json
import unittest

from mdwnfr.api import handle, handle_json
from mdwnfr.document import clipart, word


class OpeningEditTests(unittest.TestCase):
    def setUp(self):
        self.doc = handle({'method': 'new'})['document']
        self.doc['items'] = [word(['𓅓']) for _ in range(860)]
        self.doc['items'][0] = clipart('bennu', 35)
        self.key = dict(document_id=self.doc['id'], revision=self.doc['revision'])
        handle({'method': 'session_open', 'document': self.doc})

    def tearDown(self):
        handle({'method': 'session_close'})

    def section(self, focus, **overrides):
        response = handle(dict({'method': 'session_section', 'focus': focus,
                                **self.key}, **overrides))
        return [p for col in response['page']['columns'] for p in col['placements']]

    def test_edit_then_history_across_section_boundaries(self):
        end = self.doc['items'][-1]['id']
        self.assertEqual(self.section(860)[-1]['id'], end)
        first = self.doc['items'][1]['id']
        out = handle({'method': 'session_edit', 'action': {
            'op': 'replace_signs', 'id': first, 'signs': ['𓏏']}})
        with self.assertRaises(ValueError):
            self.section(1)
        self.key['revision'] = out['revision']
        start = self.section(1)
        self.assertEqual(len(start), 384)
        self.assertEqual(next(w for w in start if w['id']==first)['signs'], ['𓏏'])
        self.assertEqual(self.section(860)[-1]['id'], end)
        self.key['revision'] = handle({'method': 'session_history','direction': 'undo'})['revision']
        self.assertEqual(next(w for w in self.section(0) if w['id']==first)['signs'], ['𓅓'])
        self.key['revision'] = handle({'method': 'session_history','direction': 'redo'})['revision']
        self.assertEqual(next(w for w in self.section(0) if w['id']==first)['signs'], ['𓏏'])

    def test_separate_opening_snapshot(self):
        header = {key: self.doc[key] for key in ('id', 'revision')}
        document = json.dumps(self.doc)
        def dispatch(method, snapshot=document, **extra):
            request = dict(method=method, document=header, **extra)
            return json.loads(handle_json(json.dumps(request), snapshot))

        for method in ('session_open', 'layout_open'):
            result = dispatch(method, summary_only=True)
            self.assertTrue(result['ok'], result.get('error'))
            self.assertEqual(result['document_id'], self.doc['id'])
            for mismatch in ({'id': 'other'}, {'revision': 1}, {'items': [None]}):
                bad = json.dumps({**self.doc, **mismatch})
                self.assertFalse(dispatch(method, bad)['ok'])
        self.assertFalse(dispatch('session_close')['ok'])
        self.assertEqual(self.section(0)[1]['id'], self.doc['items'][1]['id'])

    def test_foreign_invalid_and_closed_requests(self):
        for focus in (-1, 861, True, 0.5):
            with self.assertRaises(ValueError):
                self.section(focus)
        with self.assertRaises(ValueError):
            self.section(1, document_id='other')
        handle({'method': 'session_close'})
        with self.assertRaises(ValueError):
            self.section(0)
