"""Persisted layout must reproduce projections and never own a user edit."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from mdwnfr.api import handle
from mdwnfr.document import DocumentError, clipart, register, word, table, cartouche
from mdwnfr.layout_sync import LayoutDocumentSession, LayoutRevisionConflict
from mdwnfr.session import DocumentSession


def wire(obj):
    return json.loads(json.dumps(obj))


class SavedLayoutTests(unittest.TestCase):
    def make(self, direction='rtl', surface='papyrus'):
        doc = handle({'method':'new'})['document']
        doc.update(direction=direction, surface=surface)
        frame = cartouche()
        frame['items'] = [word(['𓅓', '𓊪'])]
        doc['items'] = [word(list(('𓅓𓊪', '𓇋𓇋', '𓄂𓏏')[i%3]), bold=i%7==0)
                        for i in range(230)]
        doc['items'][16:16] = [clipart('bennu', 36), frame]
        doc['items'][147:147] = [register(80, items=[word(['𓅓'])]), table(1, 1)]
        return doc

    def test_reopen_entire_roll_and_fixed_pages_without_recomposition(self):
        for surface in ('papyrus','A4'):
            for direction in ('rtl','ltr'):
                with self.subTest(surface=surface,direction=direction):
                    doc = self.make(direction, surface)
                    original, resumed = LayoutDocumentSession(), LayoutDocumentSession()
                    result = original.open(doc, summary_only=True)
                    snapshot = wire(original.checkpoint(doc['id'], doc['revision']))
                    with patch('mdwnfr.layout_sync.LayoutSession.calculate_worker_snapshot',
                               side_effect=AssertionError('Rebuilt a saved layout')):
                        reopened = resumed.resume(deepcopy(doc), snapshot)
                    self.assertEqual(wire(result['layout']), wire(reopened['layout']))
                    self.assertEqual(reopened['sync_mode'], 'saved_layout')
                    for page in result['layout']['pages']:
                        key = (doc['id'], doc['revision'], page['index'])
                        self.assertEqual(wire(original.page(*key)), wire(resumed.page(*key)))
                        for start in range(0,page['column_count'],4):
                            self.assertEqual(wire(original.columns(*key,start,4)),
                                             wire(resumed.columns(*key,start,4)))

    def test_reject_stale_or_missing_identities_atomically(self):
        source = self.make()
        worker = LayoutDocumentSession()
        worker.open(source, summary_only=True)
        key = source['id'], source['revision']
        with self.assertRaises(LayoutRevisionConflict):
            worker.checkpoint(key[0], key[1]+1)
        for case in ('revision','missing','foreign'):
            snap = wire(worker.checkpoint(*key))
            if case == 'revision':
                snap['revision'] += 1
            else:
                col = next(c for c in snap['pages'][0]['columns'] if c['kind']=='words' and c['placements'])
                if case == 'missing':
                    col['placements'].pop()
                else:
                    col['placements'][0][0]='absent'
            with self.assertRaises(DocumentError):
                worker.resume(deepcopy(source),snap)
            self.assertIs(worker.document, source)

    def test_first_edit_and_history_after_restore_equal_full_rebuild(self):
        doc = self.make()
        editor = DocumentSession()
        editor.open(doc)
        origin = LayoutDocumentSession()
        origin.open(doc, summary_only=True)
        resumed = LayoutDocumentSession()
        resumed.resume(doc, wire(origin.checkpoint(doc['id'],doc['revision'])))
        for command in ('append','undo','redo'):
            before = editor.document['revision']
            out = (editor.edit({'op':'insert_word','signs':['𓏏']}) if command=='append'
                   else editor.history(command))
            changed = resumed.sync(doc['id'],before,[dict(out,base_revision=before)])
            rebuilt = LayoutDocumentSession().open(editor.document)
            self.assertEqual(wire(changed['layout']),wire(rebuilt['layout']))
