"""Desktop QA regressions through canonical transactions."""
import unittest
from copy import deepcopy
from mdwnfr.document import new_document, transaction, word, register, DocumentError, artwork_catalog
from mdwnfr.tables import table, evaluate_table
from mdwnfr.layout import layout_document


class DesktopQARegressions(unittest.TestCase):
    def test_keyboard_numerals_participate_in_formula_references(self):
        doc = new_document('Numerals')
        obj = table(2, 2)
        doc['items'] = [obj]
        for row, column, signs in [(0, 0, ['𓏻']), (0, 1, ['𓎆', '𓏽']), (1, 0, ['𓏏'])]:
            doc = transaction(doc, {'op': 'set_table_cell', 'id': obj['id'],
                'row': row, 'column': column, 'words': [signs]})
        doc = transaction(doc, {'op': 'set_table_cell', 'id': obj['id'],
            'row': 1, 'column': 1, 'mode': 'formula', 'formula': '=SUM(A1:B1)'})
        values = evaluate_table(doc['items'][0])
        self.assertEqual(values[(0, 0)], 2)
        self.assertEqual(values[(0, 1)], 14)
        self.assertEqual(values[(1, 0)], 0, 'Ordinary text remains nonnumeric')
        self.assertEqual(values[(1, 1)], 16)
        doc['items'][0]['rows'][0][0]['items'].append(word(['𓏏']))
        self.assertEqual(evaluate_table(doc['items'][0])[(0, 0)], 0,
                         'A mixed word must not be interpreted as a numeral')

    def test_wrap_grows_parent_to_contain_large_child_without_changing_ids(self):
        doc = new_document('Wrap')
        child = register(height_mm=150, items=[word(['𓅓'])])
        doc['items'] = [child]
        wrapped = transaction(doc, {'op': 'wrap_register', 'index': 0, 'count': 1, 'height_mm': 100})
        parent = wrapped['items'][0]
        self.assertGreater(parent['height_mm'], 150)
        self.assertEqual(parent['items'], [child])
        self.assertEqual(doc['items'], [child])

    def test_wrap_refuses_parent_that_cannot_fit_without_mutating_document(self):
        doc = new_document('No room')
        doc['items'] = [register(height_mm=260)]
        before = deepcopy(doc)
        with self.assertRaises(DocumentError):
            transaction(doc, {'op': 'wrap_register', 'index': 0, 'count': 1})
        self.assertEqual(doc, before)

    def test_legacy_falcon_id_uses_the_real_falcon_asset(self):
        assets = artwork_catalog()
        self.assertEqual(assets['horus-falcon']['file'], 'horus-falcon.png')
        self.assertEqual(assets['horus-falcon']['sha256'], assets['horus-falcon-raster']['sha256'])

    def test_formula_error_geometry_keeps_the_actionable_reason(self):
        doc = new_document('Formula error')
        obj = table(1, 1)
        doc['items'] = [obj]
        doc = transaction(doc, {'op':'set_table_cell', 'id':obj['id'],
            'row':0, 'column':0, 'mode':'formula', 'formula':'=1/0'})
        geometry = next(p['table'] for page in layout_document(doc)['pages']
                        for column in page['columns'] for p in column['placements'] if p['type']=='table')
        self.assertEqual(geometry['cells'][0]['error'], 'Division by zero')


if __name__ == '__main__':
    unittest.main()
