"""Joined cartouche geometry and obstacle-mask consistency."""
import unittest

from mdwnfr.document import new_document, cartouche, clipart, register, word
from mdwnfr.geometry import default_style_profile
from mdwnfr.layout import LayoutSession, expand_compact_layout, layout_document, typeset_register
from mdwnfr.printing import print_plan
from mdwnfr.silhouette import cartouche_object_mask, _mask_rows


class JoinedCartoucheGeometryTests(unittest.TestCase):
    def test_cartouche_outline_is_one_continuous_path(self):
        for orientation in ('horizontal', 'vertical'):
            for direction in ('rtl', 'ltr'):
                with self.subTest(orientation=orientation, direction=direction):
                    doc = new_document('Joined cartouche', direction=direction,
                                       font_size_pt=16)
                    obj = cartouche(orientation, [['𓅓', '𓏏'], ['𓈖']])
                    doc['items'] = [obj]
                    layout = layout_document(doc)
                    entry = next(p for page in layout['pages']
                                 for column in page['columns']
                                 if column['kind'] == 'cartouche'
                                 for p in column['placements'])
                    geometry = entry['cartouche']
                    path = geometry['outline_path']
                    self.assertEqual(path.count('M '), 1,
                                     'The rope and finishing tie must share one path')
                    self.assertNotIn(' Z', path,
                                     'A closed oval plus a detached tie is not one rope')
                    self.assertEqual(len(geometry['words']), 2)
                    self.assertEqual(
                        geometry['terminal_end'],
                        'bottom' if orientation == 'vertical' else
                        ('left' if direction == 'rtl' else 'right'))
                    axis = 'y' if orientation == 'vertical' else 'x'
                    ordered = sorted(geometry['words'], key=lambda w: w[axis],
                                     reverse=axis == 'x' and direction == 'rtl')
                    self.assertEqual([w['id'] for w in ordered], [w['id'] for w in obj['items']])

    def test_vertical_name_between_continuous_rules(self):
        for direction in ('rtl', 'ltr'):
            for surface, index in [('A4', 35), ('papyrus', 49)]:
                with self.subTest(direction=direction, surface=surface):
                    doc = new_document('Inscription', direction, surface, 16)
                    if surface == 'papyrus':
                        doc['style_profile'] = default_style_profile()
                    seal = cartouche('vertical', [['𓅓'], ['𓇳'], ['𓆣']])
                    items = [word(['𓅓']) for _ in range(130)]
                    items.insert(index, seal)
                    doc['items'] = items
                    layout = layout_document(doc)
                    compact, _ = LayoutSession(compact=True).calculate(doc)
                    expanded = expand_compact_layout(compact, {i['id']:i for i in items})
                    page = layout['pages'][0]
                    self.assertEqual(page['dividers'], expanded['pages'][0]['dividers'])
                    by_id = {p['id']:p for c in page['columns'] for p in c['placements']}
                    before, entry, after = [by_id[i['id']] for i in items[index-1:index+2]]
                    self.assertEqual(entry, next(p for c in expanded['pages'][0]['columns']
                                                for p in c['placements'] if p['id']==seal['id']))
                    self.assertEqual(before['x'], after['x'])
                    self.assertLess(before['y']+before['height'], entry['y'])
                    self.assertLess(entry['y']+entry['height'], after['y'])
                    width = layout['column_width_mm']
                    self.assertAlmostEqual(entry['x']+entry['width_mm']/2,
                                           before['x']+width/2, places=4)
                    stroke = entry['cartouche']['stroke_mm']
                    for edge in (before['x'], before['x']+width):
                        rule, = [r for r in page['dividers'] if abs(r['x']-edge)<1e-4
                                 and r['y1'] <= entry['y']
                                 and r['y2'] >= entry['y']+entry['height']]
                        self.assertLess(entry['width_mm']+stroke+rule['thickness_mm'], width)

    def test_print_keeps_name_with_text_after_artwork_forces_reflow(self):
        for direction in ('rtl', 'ltr'):
            doc = new_document('Reflow', direction, 'papyrus', 16)
            doc['style_profile'] = default_style_profile()
            seal = cartouche('vertical', [['𓇳'], ['𓅓'], ['𓊖']])
            art = clipart('horus-falcon-raster', 28, 'normal')
            art['y_align'] = 0
            items = [word(['𓅓']) for _ in range(60)]
            items.insert(15, seal)
            items.insert(18, art)
            doc['items'] = items
            compact, stats = LayoutSession(compact=True).calculate(doc)
            self.assertEqual(stats['mode'], 'protected_object_reflow')
            layout = expand_compact_layout(compact, {i['id']:i for i in items})
            printed = [p for s in print_plan(layout)['sheets']
                       for c in s['page']['columns'] for p in c['placements']]
            self.assertCountEqual([p['id'] for p in printed], [i['id'] for i in items])
            by_id = {p['id']:p for p in printed}
            before, entry, after = [by_id[i['id']] for i in items[14:17]]
            self.assertEqual(before['x'], after['x'])
            self.assertAlmostEqual(entry['x']+entry['width_mm']/2,
                                   before['x']+layout['column_width_mm']/2, places=4)
            self.assertLess(before['y']+before['height'], entry['y'])
            self.assertLess(entry['y']+entry['height'], after['y'])

    def test_vertical_wrap_and_nested_unruled_level(self):
        for direction in ('rtl','ltr'):
            doc = new_document('Wrap', direction, 'A4', 16)
            seal = cartouche('vertical', [['𓆣'], ['𓇳'], ['𓈖']])
            doc['items'] = [word(['𓅓']) for _ in range(23)] + [seal, word(['𓅓'])]
            layout = layout_document(doc)
            first, enclosure, following = layout['pages'][0]['columns']
            self.assertNotEqual(first['x'], enclosure['x'])
            self.assertEqual(enclosure['x'], following['x'])
            self.assertEqual(enclosure['text_top'], layout['margins_mm']['top'])
            self.assertGreater(following['text_top'], enclosure['text_bottom'])
            profile = dict(default_style_profile(), divider_policy='none')
            seal.update(x_offset_mm=8, y_align=.3, enclosure_padding_mm=3)
            level = register(100, direction=direction, items=doc['items'], style_profile=profile)
            local = typeset_register(level)
            self.assertEqual(local['dividers'], [])
            col = next(c for c in local['columns'] if c['kind']=='cartouche')
            entry, = col['placements']
            width = col['width']/col['slot_width']
            center = entry['x']+entry['width_mm']/2
            self.assertAlmostEqual(((center-col['x'])/width)%1, .5, places=4)
            self.assertLess(entry['width_mm']+entry['cartouche']['stroke_mm'], width)

    def test_cartouche_obstacle_mask_matches_joined_capsule(self):
        for orientation in ('horizontal', 'vertical'):
            for direction in ('rtl', 'ltr'):
                with self.subTest(orientation=orientation, direction=direction):
                    doc = new_document('Cartouche mask', direction=direction,
                                       font_size_pt=16)
                    obj = cartouche(orientation, [['𓅓']])
                    doc['items'] = [obj]
                    layout = layout_document(doc)
                    entry = next(p for page in layout['pages']
                                 for column in page['columns']
                                 if column['kind'] == 'cartouche'
                                 for p in column['placements'])
                    geometry = entry['cartouche']
                    encoded = cartouche_object_mask(
                        geometry['width_mm'], geometry['height'], orientation,
                        geometry['terminal_end'], geometry['stroke_mm'])
                    rows = _mask_rows(encoded)
                    center_bit = 1 << (256 - 1 - 128)
                    if orientation == 'horizontal':
                        self.assertEqual(rows[128], (1 << 256) - 1)
                    else:
                        self.assertTrue(all(row & center_bit for row in rows))


if __name__ == '__main__':
    unittest.main()
