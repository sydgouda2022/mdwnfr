"""Joined cartouche geometry and obstacle-mask consistency."""
import unittest

from mdwnfr.document import new_document, cartouche, clipart, register, word
from mdwnfr.geometry import default_style_profile
from mdwnfr.layout import LayoutSession, expand_compact_layout, layout_document, typeset_register
from mdwnfr.printing import print_plan
from mdwnfr.silhouette import cartouche_object_mask, _mask_rows


class JoinedCartoucheGeometryTests(unittest.TestCase):
    def test_loop_meets_full_width_bar_in_writing_direction(self):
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
                    loop, bar = path.split(' Z M ')
                    self.assertEqual(loop.count('C '), 6)
                    self.assertEqual(loop.count('L '), 2, 'Only two straight sides, no stem')
                    self.assertEqual(bar.count('L '), 1)
                    # Check the painted extent, including the round line caps.
                    stroke = geometry['stroke_mm']
                    w, h = geometry['width_mm'], geometry['height']
                    x1, y1, x2, y2 = map(float, bar.replace('L ', '').split())
                    coords = [float(v) for v in loop.split() if v not in ('M','C','L')]
                    xs, ys = coords[::2], coords[1::2]
                    if orientation == 'vertical':
                        self.assertAlmostEqual(x1, stroke/2, places=4)
                        self.assertAlmostEqual(x2, w-stroke/2, places=4)
                        self.assertEqual(y1, y2)
                        self.assertAlmostEqual(y1, h-stroke/2, places=4)
                        overlap = max(ys)+stroke-y1
                    else:
                        self.assertAlmostEqual(y1, stroke/2, places=4)
                        self.assertAlmostEqual(y2, h-stroke/2, places=4)
                        self.assertEqual(x1, x2)
                        if direction == 'rtl':
                            self.assertAlmostEqual(x1, stroke/2, places=4)
                            overlap = x1+stroke-min(xs)
                        else:
                            self.assertAlmostEqual(x1, w-stroke/2, places=4)
                            overlap = max(xs)+stroke-x1
                    self.assertAlmostEqual(overlap, stroke*(1-7/13.5), places=4)
                    for values, extent in ((xs, w), (ys, h)):
                        self.assertGreaterEqual(min(values), stroke/2-.00001)
                        self.assertLessEqual(max(values), extent-stroke/2+.00001)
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
                    for edge in (before['x'], before['x']+width):
                        rule, = [r for r in page['dividers'] if abs(r['x']-edge)<1e-4
                                 and r['y1'] <= entry['y']
                                 and r['y2'] >= entry['y']+entry['height']]
                        # The frame now includes both half strokes.
                        self.assertLess(entry['width_mm']+rule['thickness_mm'], width)

    def test_wrapped_word_justifies_the_run_above_an_inline_name(self):
        for direction in ('rtl', 'ltr'):
            with self.subTest(direction=direction):
                doc = new_document('Column end', direction, 'papyrus', 16)
                doc['style_profile'] = default_style_profile()
                seal = cartouche('vertical', [list('𓇋𓏠𓈖𓏏𓅱𓏏𓋹')])
                preceding = [word(['𓅓']) for _ in range(63)]
                doc['items'] = preceding + [seal]

                def placements(page):
                    return {p['id']:p for c in page['columns'] for p in c['placements']}

                # No following word yet. The unfinished column must stay natural.
                natural = placements(layout_document(doc)['pages'][0])
                original = natural[seal['id']]
                self.assertLess(original['y'] + original['height'], 270)
                following = word(['𓅓']*5)
                doc['items'] += [following] + [word(['𓅓']) for _ in range(56)]
                layout = layout_document(doc)
                page = layout['pages'][0]
                by_id = placements(page)
                entry = by_id[seal['id']]
                bottom = page['height'] - layout['margins_mm']['bottom']
                self.assertAlmostEqual(entry['y'] + entry['height'], bottom, places=4)
                self.assertEqual(entry['cartouche'], original['cartouche'])
                self.assertEqual(by_id[following['id']]['y'], layout['margins_mm']['top'])
                prior = [by_id[w['id']] for w in preceding[-10:]]
                # No hole above the frame and no resizing of the preceding glyphs.
                steps = [b['y'] - a['y'] for a,b in zip(prior,prior[1:])]
                self.assertLess(max(steps)-min(steps), .0001)
                self.assertGreater(steps[0], natural[preceding[-1]['id']]['y']
                                   - natural[preceding[-2]['id']]['y'])
                self.assertLess(entry['y'] - prior[-1]['y'], max(steps)+.0001)
                self.assertEqual(prior[-1]['quadrat']['signs'], natural[preceding[-1]['id']]['quadrat']['signs'])
                for edge in (prior[-1]['x'], prior[-1]['x']+layout['column_width_mm']):
                    rule, = [r for r in page['dividers'] if abs(r['x']-edge)<1e-4]
                    self.assertAlmostEqual(rule['y2'],bottom,places=4)
                compact, _ = LayoutSession(compact=True).calculate(doc)
                expanded = expand_compact_layout(compact, {i['id']:i for i in doc['items']})
                self.assertEqual(page['dividers'],expanded['pages'][0]['dividers'])
                self.assertEqual(entry,placements(expanded['pages'][0])[seal['id']])
                printed = [placements(s['page'])[seal['id']] for s in print_plan(layout)['sheets']
                           if seal['id'] in placements(s['page'])]
                self.assertEqual([p['y'] for p in printed],[entry['y']])
                # A small replacement fits below the original frame again.
                doc['items'] = preceding + [seal,word(['𓅓'])]
                reopened = placements(layout_document(doc)['pages'][0])
                self.assertEqual(reopened[seal['id']]['y'],original['y'])

    def test_consecutive_inline_names_end_a_level_as_a_rigid_group(self):
        frames = [cartouche('vertical', [list('𓇋𓏠𓈖𓏏𓅱𓏏𓋹')]) for _ in range(2)]
        level = register(150,items=[word(['𓅓']) for _ in range(101)]+frames)
        def names():
            return [c['placements'][0] for c in typeset_register(level)['columns']
                    if c['kind']=='cartouche']
        before = names()
        level['items'].append(word(['𓅓']*5))
        self.assertEqual(before, names(), 'The shorter foot leaves room for five signs')
        level['items'][-1] = word(['𓅓']*6)
        after = names()
        self.assertLess(before[-1]['y'],after[-1]['y'])
        self.assertAlmostEqual(after[-1]['y']+after[-1]['height'],142.5,places=4)
        self.assertAlmostEqual(after[0]['y']-before[0]['y'],after[1]['y']-before[1]['y'],places=4)
        self.assertEqual([p['cartouche'] for p in before],[p['cartouche'] for p in after])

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
            self.assertLess(entry['width_mm'], width)

    def test_cartouche_obstacle_mask_protects_the_full_bar_only_at_the_end(self):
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
                        end, start = (255, 0) if direction=='rtl' else (0, 255)
                        self.assertTrue(all(row & (1 << end) for row in rows))
                        self.assertFalse(rows[0] & (1 << start))
                    else:
                        self.assertTrue(all(row & center_bit for row in rows))
                        self.assertEqual(rows[-1], (1 << 256) - 1)
                        self.assertFalse(rows[0] & 1)
                        self.assertFalse(rows[-32] & 1)


if __name__ == '__main__':
    unittest.main()
