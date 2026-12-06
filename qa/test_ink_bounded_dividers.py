"""An inserted object is the separator: lines must not rule blank space."""
import math
import unittest

from copy import deepcopy
from mdwnfr.api import handle
from mdwnfr.document import new_document, word, clipart, register, transaction
from mdwnfr.layout_sync import LayoutDocumentSession
from mdwnfr.session import DocumentSession
from mdwnfr.printing import print_plan
from mdwnfr.layout import divider_ink_runs, layout_document, object_clearance_mm
from mdwnfr.silhouette import free_sectors


class InkBoundedDividers(unittest.TestCase):
    def test_normal_word_gaps_join_but_long_empty_regions_do_not(self):
        runs = [(10, 13), (14, 17), (26, 28), (35, 39)]
        self.assertEqual(divider_ink_runs(runs, 2),
                         [(10, 17), (26, 28), (35, 39)])
        self.assertEqual(divider_ink_runs(runs, 0), runs)

    def test_no_divider_through_visual_extent_of_artwork(self):
        for direction in ('ltr', 'rtl'):
            with self.subTest(direction=direction):
                doc = new_document('Object is the divider', direction=direction,
                                   surface='A3', font_size_pt=10)
                art = clipart('horus-falcon-raster', 60, 'normal')
                art['y_align'] = .25
                doc['items'] = ([word(['𓅓', '𓏏']) for _ in range(24)]
                                + [art]
                                + [word(['𓅓', '𓈖']) for _ in range(900)])
                layout = layout_document(doc)
                clearance = object_clearance_mm(layout['column_width_mm'])
                found_art = False
                count = 0
                for page in layout['pages']:
                    for col in page['columns']:
                        if col['kind'] != 'clipart':
                            continue
                        for obj in col['placements']:
                            if obj['id'] != art['id']:
                                continue
                            found_art = True
                            for line in page['dividers']:
                                count += 1
                                # The line cannot overlap occupied alpha
                                # pixels expanded by the actual clearance;
                                # empty pixels of the picture frame are legal.
                                free = free_sectors(
                                    art['artwork_id'],
                                    image_width=obj['width_mm'],
                                    image_height=obj['height'],
                                    x_offset=obj['x'],
                                    slot_left=line['x']-line['thickness_mm']/2,
                                    slot_right=line['x']+line['thickness_mm']/2,
                                    top=line['y1'], bottom=line['y2'],
                                    clearance=clearance,
                                    flip=obj['resolved_flip'],
                                    image_top=obj['y'])
                                self.assertTrue(any(
                                    a <= line['y1']+1e-4 and
                                    b >= line['y2']-1e-4
                                    for a,b in free),
                                    'A line must stop at the real painted '
                                    'silhouette, not the image rectangle')
                self.assertTrue(found_art)
                self.assertGreater(count, 0)

    def test_every_divider_has_glyph_ink_on_both_sides(self):
        for direction in ('ltr', 'rtl'):
            with self.subTest(direction=direction):
                doc = new_document('Ink-bounded only', direction=direction,
                                   surface='A3', font_size_pt=10)
                art = clipart('bennu', 55, 'normal')
                art['y_align'] = .25
                doc['items'] = ([word(['𓅓', '𓈖']) for _ in range(18)]
                                + [art]
                                + [word(['𓈖', '𓇋']) for _ in range(360)])
                layout = layout_document(doc)
                width = layout['column_width_mm']
                margin = layout['margins_mm']['left']
                tested = 0
                for page in layout['pages']:
                    slots = {}
                    for col in page['columns']:
                        if col['kind'] == 'words' and col['placements']:
                            slot = round((col['x'] - margin)/width)
                            slots.setdefault(slot, []).extend(col['text_runs'])
                    prepared = {slot: divider_ink_runs(runs, width/2)
                                for slot, runs in slots.items()}
                    for line in page['dividers']:
                        right = round((line['x']-margin)/width)
                        for side in (right-1, right):
                            self.assertTrue(any(
                                a <= line['y1'] + 1e-4 and
                                b >= line['y2'] - 1e-4
                                for a, b in prepared.get(side, [])),
                                'Divider extends outside actual text ink')
                        tested += 1
                self.assertGreater(tested, 0)

    def test_linked_words_in_adjacent_physical_columns_receive_a_rule(self):
        for direction in ('ltr','rtl'):
            with self.subTest(direction=direction):
                doc = new_document('Linked rules', direction=direction,
                                   surface='papyrus', font_size_pt=10)
                width = layout_document(doc)['column_width_mm']
                art = clipart('bennu',40,'normal')
                a,b = word(['𓅓']),word(['𓅓'])
                doc['items'] = [art,a,b]
                doc['relations'] = [
                    {'source_id':a['id'],'target_id':art['id'],'kind':'label',
                     'anchor':{'x':1.5,'y':.2}},
                    {'source_id':b['id'],'target_id':art['id'],'kind':'label',
                     'anchor':{'x':1.5+1.1*width/40,'y':.2}}]
                page = layout_document(doc)['pages'][0]
                self.assertTrue(page['dividers'])
                self.assertTrue(all(d['y2']>d['y1'] for d in page['dividers']))
                doc['style_profile'] = {**handle({'method':'new'})['document']['style_profile'],'divider_policy':'none'}
                self.assertFalse(layout_document(doc)['pages'][0]['dividers'])

    def test_style_owns_automatic_dividers_without_moving_text(self):
        doc=handle({"method":"new"})["document"]
        doc["items"]=[word(["𓅓","𓏏"]) for _ in range(100)]
        before=layout_document(doc)
        self.assertTrue(before["pages"][0]["dividers"])
        session=DocumentSession()
        session.open(doc)
        profile={**doc["style_profile"],"divider_policy":"none"}
        session.edit({"op":"set_document","style_profile":profile})
        changed=deepcopy(session.document)
        after=layout_document(changed)
        self.assertTrue(all(not p["dividers"] for p in after["pages"]))
        self.assertEqual([p["columns"] for p in before["pages"]],
                         [p["columns"] for p in after["pages"]])
        self.assertEqual(after,LayoutDocumentSession().open(changed)["layout"])
        self.assertTrue(all(not s["page"]["dividers"] for s in print_plan(after)["sheets"]))
        session.history("undo")
        self.assertEqual(layout_document(session.document)["pages"],before["pages"])
        session.history("redo")
        self.assertEqual(layout_document(session.document)["pages"],after["pages"])
        with self.assertRaises(ValueError):
            transaction(changed,{"op":"set_document","style_profile":{**profile,"divider_policy":"arbitrary"}})

    def test_register_uses_local_rule_without_inventing_an_outline(self):
        doc=handle({"method":"new"})["document"]
        style={**doc["style_profile"],"divider_policy":"none"}
        block=register(100,60,items=[word(["𓅓"]) for _ in range(90)],style_profile=style)
        doc["items"]=[block]
        layout=layout_document(doc)
        child=next(p["register"] for c in layout["pages"][0]["columns"] for p in c["placements"] if p["id"]==block["id"])
        self.assertFalse(child["border"])
        self.assertEqual(child["dividers"],[])
        self.assertEqual(layout["pages"][0]["dividers"],[])
        updated=transaction(doc,{"op":"replace_register","id":block["id"],
                                 "object":{**block,"style_profile":doc["style_profile"]}})
        child2=next(p["register"] for c in layout_document(updated)["pages"][0]["columns"] for p in c["placements"] if p["id"]==block["id"])
        self.assertTrue(child2["dividers"])
        self.assertEqual(child2["columns"],child["columns"])
        self.assertFalse(child2["border"])

    def test_old_style_snapshot_retains_automatic_rules(self):
        doc=handle({"method":"new"})["document"]
        doc["items"]=[word(["𓅓"]) for _ in range(80)]
        original=layout_document(doc)
        old=deepcopy(doc)
        del old["style_profile"]["divider_policy"]
        self.assertEqual(layout_document(old),original)

    def test_rubric_does_not_create_an_independent_divider(self):
        doc=handle({"method":"new"})["document"]
        doc["items"]=[word(["𓅓"]),word(["𓏏"]),word(["𓈖"])]
        styled=transaction(doc,{"op":"set_styles","styles":[{"id":doc["items"][1]["id"],"heading":"rubric"}]})
        page=layout_document(styled)["pages"][0]
        self.assertEqual(len(page["columns"]),1)
        self.assertEqual(page["dividers"],[])


if __name__ == '__main__':
    unittest.main()
