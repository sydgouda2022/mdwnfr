"""Interactive worker results must equal an independent, uncached composition."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from mdwnfr.api import handle
from mdwnfr.document import DocumentError, cartouche, clipart, register, table, word
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.layout_flow import typeset_table


def scroll(direction='rtl'):
    doc = handle({'method': 'new'})['document']
    doc['direction'] = direction
    doc['papyrus_height_mm'] = 148
    doc['font_size_pt'] = 16
    doc['items'] = [word(list(('𓂋', '𓅓𓈖', '𓇋𓏏')[i % 3])) for i in range(135)]
    return doc


def replace(index, obj):
    return dict(kind='update', updates=[dict(index=index, object=obj)])


class WorkerLanes(unittest.TestCase):
    def open(self, doc):
        self.worker = LayoutDocumentSession()
        snapshot = self.worker.open(doc)
        self.assertEqual(snapshot['layout'], layout_document(doc))
        return snapshot['layout_stats']

    def sync(self, *changes, metrics=None):
        doc = self.worker.document
        rev = doc['revision']
        patches = [dict(document_id=doc['id'], base_revision=rev+i, revision=rev+i+1,
                        change=change) for i, change in enumerate(changes)]
        response = self.worker.sync(doc['id'], rev, patches, metrics)
        self.assertEqual(response['layout'], layout_document(self.worker.document, metrics))
        return response['layout_stats']

    def test_replay_both_passes_and_stop_when_breaks_converge(self):
        for direction in ('rtl', 'ltr'):
            doc = scroll(direction)
            doc['items'].insert(6, register(110, 37))
            doc['items'].insert(85, clipart('bennu', 32))
            first = self.open(doc)
            self.assertEqual(first['mode'], 'protected_object_reflow')
            for index in (0, 68, len(doc['items'])-1):
                w = self.worker.document['items'][index]
                stats = self.sync(replace(index, {**w, 'bold': True}))
                self.assertGreater(stats['replayed_lanes'], 3)
                self.assertLess(stats['computed_columns'], first['computed_columns'])
            # Moving a figure can reach back over earlier text. Its stream
            # position alone cannot establish the reuse boundary.
            art = self.worker.document['items'][85]
            self.sync(replace(85, {**art, 'x_offset_mm': -22, 'flip': 'mirror'}))
            self.sync(dict(kind='splice', index=6, delete_count=1, objects=[]))

    def test_lookahead_append_and_delete(self):
        for direction in ('rtl','ltr'):
            doc = scroll(direction)
            self.open(doc)
            lane = self.worker.layout_session._layout['pages'][0]['columns'][0]
            index = len(lane['placements'])
            self.sync(dict(kind='splice', index=index, delete_count=1,
                           objects=[word(list('𓅓𓇋𓈖𓏏')), word(['𓇳'])]))
            n = len(self.worker.document['items'])
            self.sync(dict(kind='splice', index=n, delete_count=0, objects=[word(['𓁹'])]))
            self.sync(dict(kind='splice', index=n-2, delete_count=3, objects=[]))
            stats = self.sync(dict(kind='properties', properties={'font_size_pt': 14}))
            self.assertEqual(stats['replayed_lanes'], 0)
            self.assertEqual(self.sync(metrics={'𓅓': .7})['replayed_lanes'], 0)

    def test_nested_edit_and_failed_batch_keep_geometry_coherent(self):
        doc = scroll()
        block = table(2, 2)
        box = register(64, 40, items=[word(['𓋹'])])
        name = cartouche(words=[['𓆣']])
        doc['items'][40:40] = [block, box, name]
        self.open(doc)
        changed = deepcopy(block)
        changed['rows'][0][1]['items'].append(word(['𓋹']))
        stats = self.sync(replace(40, changed))
        self.assertGreater(stats['replayed_lanes'], 0)
        self.sync(replace(41, {**box, 'items':[word(['𓅓'])]}),
                  replace(42, {**name, 'items':[word(['𓆣']),word(['𓇳'])]}))
        before = self.worker.document
        with self.assertRaises(DocumentError):
            self.sync(dict(kind='splice', index=1, delete_count=0, objects=[before['items'][0]]))
        self.assertIs(self.worker.document, before)
        # Unchanged frames require no nested typesetting for a summary.
        with patch('mdwnfr.layout_flow.typeset_table', wraps=typeset_table) as measure:
            rev = before['revision']
            self.worker.sync(doc['id'], rev, [dict(document_id=doc['id'], base_revision=rev,
                revision=rev+1, change=replace(0, {**before['items'][0], 'bold':True}))],
                summary_only=True)
            measure.assert_not_called()
        self.assertEqual(self.worker.page(doc['id'], rev+1, 0)['page'],
                         layout_document(self.worker.document)['pages'][0])

    def test_viewport_reuse_checks_ink_and_revision(self):
        doc = scroll()
        self.open(doc)
        def window(token=None):
            return self.worker.columns(doc['id'], self.worker.document['revision'], 0, 0, 8, token)
        first = window('')
        old = first['page']['columns']
        self.assertEqual(first['reused_columns'], [])
        self.sync(replace(0, {**doc['items'][0], 'color':'#b00'}))
        delta = window(first['window_token'])
        self.assertNotIn(0, delta['reused_columns'])
        self.assertGreater(len(delta['reused_columns']), 1)
        combined = delta['page']['columns']+[old[i] for i in delta['reused_columns']]
        self.assertEqual(sorted(combined, key=lambda c:c['index']), window()['page']['columns'])
        self.assertEqual(window(first['window_token'])['reused_columns'], [])
        self.open(doc)
        self.assertEqual(window(delta['window_token'])['reused_columns'], [])
