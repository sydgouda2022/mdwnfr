"""Match committed names and replay the exact source and layout changes."""
from copy import deepcopy
import unittest

from mdwnfr.document import DocumentError, cartouche, new_document, register, word
from mdwnfr.layout import layout_document
from mdwnfr.layout_sync import _apply_delta_in_place
from mdwnfr.name_rules import CATALOG, validate_rules
from mdwnfr.session import DocumentSession

AMUN = '𓇋𓏠𓈖'
TUT = AMUN+'𓏏𓅱𓏏𓋹'
THRONE = '𓇳𓆣𓏥𓎟'


def rules(**choices):
    return {'entries': {s: {'name':'Test', 'enabled':on} for s,on in choices.items()}}


class AutomaticNames(unittest.TestCase):
    def setUp(self):
        self.session = DocumentSession()
        self.session.open(new_document('Names', surface='papyrus'))
        self.defaults = {}

    @property
    def items(self):
        return self.session.document['items']

    def edit(self, op, **fields):
        mirror = deepcopy(self.session.document)
        answer = self.session.edit(dict(op=op, name_defaults=self.defaults, **fields))
        if answer['change'] is not None:
            _apply_delta_in_place(mirror, answer['change'], answer['revision'])
        self.assertEqual(mirror, self.session.document)
        return answer

    def write(self, text, **fields):
        return self.edit('insert_word', signs=list(text), **fields)

    def paste(self, *texts):
        return self.edit('splice', index=len(self.items), delete_count=0,
                         objects=[word(list(t)) for t in texts])

    def test_every_catalog_spelling_and_conservative_defaults(self):
        for text, entry in CATALOG.items():
            with self.subTest(name=entry['name'], text=text):
                self.session.open(new_document())
                self.write(text)
                item, = self.items
                if entry['kind']=='Deity':
                    self.assertEqual(item['type'], 'word')
                else:
                    self.assertEqual(item['type'], 'cartouche')
                    self.assertEqual(item['items'][0]['signs'], list(text))
                    self.assertEqual(item['orientation'], 'vertical')
                layout_document(self.session.document)

    def test_boundaries_and_undo(self):
        for text in (TUT[:-1], TUT+'𓏏', '𓋹'+TUT, AMUN, '𓍹'+TUT+'𓍺'):
            self.write(text)
        self.assertTrue(all(i['type']=='word' for i in self.items))
        self.write(TUT, bold=True, color='#aa1111', lexicon_ref='name-tut')
        frame = deepcopy(self.items[-1])
        nested, = frame['items']
        self.assertTrue(nested['bold'])
        self.assertEqual(nested['lexicon_ref'], 'name-tut')
        self.assertEqual(nested['color'], '#aa1111')
        self.session.history('undo')
        self.assertEqual(len(self.items), 5)
        self.session.history('redo')
        self.assertEqual(frame, self.items[-1])

    def test_split_commits_extend_short_name_without_nesting(self):
        self.defaults = rules(**{AMUN:True})
        self.write(AMUN)
        short = deepcopy(self.items[0])
        self.assertEqual(short['type'], 'cartouche')
        self.write(TUT[len(AMUN):])
        long, = self.items
        self.assertEqual(long['items'][0], short['items'][0])
        self.assertEqual([w['type'] for w in long['items']], ['word','word'])
        self.session.history('undo')
        self.assertEqual(self.items, [short])

    def test_paste_longest_multiple_manual_and_literal_frames(self):
        self.defaults = rules(**{AMUN:True})
        self.paste(AMUN, TUT[len(AMUN):], THRONE, '𓍹', TUT, '𓍺')
        self.assertEqual([o['type'] for o in self.items], ['cartouche']*2+['word']*3)
        self.assertEqual(len(self.items[0]['items']), 2)
        manual = cartouche('horizontal', [list(TUT)])
        self.edit('splice', index=0, delete_count=0, objects=[manual])
        self.assertNotEqual(manual['id'], self.items[0]['id'])
        self.assertEqual(self.items[0]['items'][0]['type'], 'word')
        self.assertIsNone(self.edit('enclose_names')['change'])

    def test_preferences_and_retroactive_scan_are_reversible(self):
        self.defaults = rules(**{AMUN:True})
        self.edit('set_document', cartouche_rules=rules(**{AMUN:False, TUT:False}))
        self.paste(AMUN,TUT)
        plain = deepcopy(self.items)
        self.assertTrue(all(o['type']=='word' for o in plain))
        self.edit('set_document', cartouche_rules={})
        self.assertEqual(self.items, plain)
        self.assertEqual(self.edit('enclose_names')['names_enclosed'], 2)
        self.session.history('undo')
        self.assertEqual(self.items, plain)
        self.session.history('undo')
        self.assertFalse(self.session.document['cartouche_rules']['entries'][TUT]['enabled'])

    def test_local_scope(self):
        level = register(150)
        doc = new_document()
        doc['items'] = [word(list(AMUN)), level]
        self.session.open(doc)
        self.edit('append_register_word', id=level['id'], signs=list(TUT[len(AMUN):]))
        self.edit('edit_register', id=level['id'], path=[level['id']],
                  command={'op':'insert_word','index':1,'signs':list(TUT)})
        self.assertEqual([o['type'] for o in self.items[1]['items']],['word','cartouche'])
        self.assertEqual(self.items[0]['type'],'word')
        self.session.history('undo')
        self.assertEqual(len(self.items[1]['items']),1)

    def test_scan_preserves_links(self):
        level = register(130)
        caption = word(list(TUT))
        doc = new_document(surface='papyrus')
        doc['items'] = [word(list(TUT)), caption, level, word(list(THRONE))]
        doc['relations'] = [dict(source_id=caption['id'], target_id=level['id'],
                                 kind='label', anchor=dict(x=0,y=0), pending=True)]
        self.session.open(doc)
        self.assertEqual(self.edit('enclose_names')['names_enclosed'],2)
        self.assertEqual(self.items[1],caption)
        self.assertEqual(self.session.document['relations'],doc['relations'])

    def test_replace_preserves_word_identity(self):
        self.write(TUT[:-1])
        previous = deepcopy(self.items[0])
        self.edit('replace_signs',id=previous['id'], signs=list(TUT))
        self.assertEqual(self.items[0]['items'][0]['id'],previous['id'])
        self.session.history('undo')
        self.assertEqual(self.items,[previous])

    def test_custom_names_and_disabled_match(self):
        self.defaults = rules(**{'𓅓𓏏':True, '𓅓𓏏𓇋':False})
        self.paste('𓅓','𓏏','𓇋','𓅓𓏏')
        self.assertEqual([o['type'] for o in self.items],['word']*3+['cartouche'])
        self.edit('set_document',cartouche_rules={'enabled':False})
        self.write(TUT)
        self.assertEqual(self.items[-1]['type'],'word')

    def test_invalid_name_settings_are_atomic(self):
        for bad in ({'enabled':1}, rules(**{'text':True}), rules(**{'𓍹':True}),
                    rules(**{'𓅓'*33:True}), {'entries':{'𓅓':{'enabled':True}}}):
            with self.assertRaises(DocumentError):
                validate_rules(bad)
            with self.assertRaises(DocumentError):
                self.edit('set_document',cartouche_rules=bad)
        self.assertFalse(self.session.undo)
