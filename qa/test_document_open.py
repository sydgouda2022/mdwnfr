"""Compare optimized opening with fully projected spacing trials."""
import unittest
from unittest.mock import patch

from mdwnfr.api import handle
from mdwnfr.document import clipart, word
from mdwnfr.layout_geometry import _adaptive_candidates
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.quadrat import _row_options, _shape_ratio, compose, gap_for_column


class DocumentOpenTests(unittest.TestCase):
    def test_adaptive_choices_reuse_measured_rows_and_respect_metrics(self):
        signs = tuple('𓅓𓏏𓇋𓊪')
        ratios = tuple(_shape_ratio(s) for s in signs)
        _row_options.cache_clear()
        _adaptive_candidates.cache_clear()
        compose(list(signs), 7)
        choices = _adaptive_candidates(signs, 7, ratios)
        self.assertTrue(choices)
        self.assertEqual(_row_options.cache_info().misses, 1)
        compose(list(signs), 7, {signs[0]: ratios[0] * 1.1})
        compose(list(signs), 8)
        self.assertEqual(_row_options.cache_info().misses, 3)
        self.assertIsInstance(_row_options(signs, 7, ratios, gap_for_column(7)), tuple)

    def test_spacing_trials_match_full_geometry_including_artwork(self):
        for direction in ('rtl', 'ltr'):
            for illustrated in (False, True):
                with self.subTest(direction=direction, illustrated=illustrated):
                    doc = handle({'method':'new'})['document']
                    doc.update(direction=direction, papyrus_height_mm=160)
                    for i in range(210):
                        if illustrated and i in (15, 106):
                            doc['items'].append(clipart('bennu', 32, 'mirror'))
                        item = word(list(('𓅓𓏏','𓇋','𓄂𓏏','𓂝𓎛','𓇋𓊪𓊪')[i % 5]), bold=i % 3 == 0)
                        if i % 23 == 0:
                            item['heading'] = 'rubric'
                        doc['items'].append(item)
                    actual = LayoutDocumentSession().open(doc)['layout']
                    with patch('mdwnfr.layout_flow._sector_trials',
                               return_value=lambda amount: None) as calls:
                        reference = LayoutDocumentSession().open(doc)['layout']
                    self.assertTrue(calls.called)
                    if illustrated:
                        self.assertTrue(any(call.args[1] for call in calls.call_args_list))
                    self.assertEqual(actual, reference)
