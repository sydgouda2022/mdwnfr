"""The same table must survive changes of flow, text size and cell structure."""
from copy import deepcopy
import unittest

from mdwnfr.document import new_document, transaction, word
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.tables import table, typeset_table, validate_table


class TableFlowTests(unittest.TestCase):
    def test_switch_retains_words_and_symbols_in_both_directions(self):
        for direction in ('rtl', 'ltr'):
            obj = table(1, 1)
            self.assertEqual(obj['orientation'], 'horizontal')
            words = [word(['𓅓']), word(['𓅓']), word(['𓅓'])]
            obj['rows'][0][0]['items'] = words
            doc = new_document('Direction', direction, 'papyrus')
            doc['items'] = [obj]
            def entries(t):
                return typeset_table(t, 10, None, None, direction=direction)['cells'][0]['words']
            runs = entries(obj)
            self.assertEqual([w['id'] for w in runs], [w['id'] for w in words])
            self.assertEqual(len({w['y'] for w in runs}), 1)
            self.assertEqual(runs[0]['x'] > runs[1]['x'], direction == 'rtl')
            changed = transaction(doc, dict(op='set_table_spec', id=obj['id'], rows=1,
                                            columns=1, orientation='vertical'))['items'][0]
            self.assertEqual(changed['rows'], obj['rows'])
            down = entries(changed)
            self.assertGreater(down[1]['y'], down[0]['y'])
            self.assertEqual([w['quadrat'] for w in down], [w['quadrat'] for w in runs])
            del changed['orientation']
            legacy = entries(changed)
            self.assertEqual([w['y'] for w in legacy], [w['y'] for w in down])
            self.assertEqual([w['quadrat'] for w in legacy], [w['quadrat'] for w in down])
            self.assertAlmostEqual(legacy[0]['x'] + legacy[0]['ink_left'] +
                                   (legacy[0]['ink_width'] if direction == 'rtl' else 0),
                                   8.2 if direction == 'rtl' else 1.2, places=4)

    def test_wrapping_preserves_symbol_ids_and_scale(self):
        obj = table(1, 1)
        obj['rows'][0][0]['items'] = [word(['𓅓'] * 3), word(['𓅓'])]
        before = deepcopy(obj)
        def cell():
            return typeset_table(obj, 10, None, None)['cells'][0]
        wide = cell()
        self.assertEqual(obj, before)
        self.assertEqual(len({round(w['y'] + w['height'] / 2, 4) for w in wide['words']}), 1)
        obj['column_widths_mm'] = [10]
        narrow = cell()
        self.assertGreater(narrow['height'], wide['height'])
        def symbols(c):
            return [(g['id'], g['font_size']) for w in c['words'] for g in w['quadrat']['signs']]
        self.assertEqual(symbols(wide), symbols(narrow))
        self.assertEqual(len(symbols(narrow)), 4)
        obj['row_heights_mm'] = [70]
        self.assertEqual(cell()['height'], 70)
        self.assertGreater(cell()['words'][0]['y'], narrow['words'][0]['y'])

    def test_track_sizes_follow_cells_and_reject_invalid_data(self):
        obj = table(2, 2)
        obj.update(column_widths_mm=[30, 40], row_heights_mm=[20, 25])
        doc = new_document('Tracks', 'ltr', 'papyrus')
        doc['items'] = [obj]
        for axis, key in [('row', 'row_heights_mm'), ('column', 'column_widths_mm')]:
            action = dict(id=obj['id'], index=1)
            expanded = transaction(doc, dict(action, op='table_insert_' + axis))
            self.assertEqual(expanded['items'][0][key], [obj[key][0], None, obj[key][1]])
            shrunk = transaction(expanded, dict(action, op='table_delete_' + axis))
            self.assertEqual(shrunk['items'], doc['items'])
        for invalid in ([], [-1, 2], [0, 1], [False, 12], [float('nan'), 1]):
            with self.assertRaises(ValueError):
                validate_table(dict(obj, column_widths_mm=invalid))
        with self.assertRaises(ValueError):
            validate_table(dict(obj, orientation='sideways'))

    def test_fixed_frame_reflows_identically_on_reopen(self):
        doc = new_document('Wrapped', 'rtl', 'A4')
        obj = table(2, 2)
        obj['column_widths_mm'] = [130, 130]
        obj['rows'][0][1]['items'] = [word(['𓅓']) for _ in range(54)]
        doc['items'] = [obj]
        layout = layout_document(doc)
        mirror = LayoutDocumentSession()
        mirror.open(doc)
        self.assertEqual(mirror.page(doc['id'], 0, 0)['page'], layout['pages'][0])
