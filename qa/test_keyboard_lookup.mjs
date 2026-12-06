import assert from 'node:assert/strict';
import {test} from 'node:test';
import {findKeyboardSigns,keyboardSignLabel} from '../web/editor_controls.mjs';
import {createKeyboardFromData} from '../web/vendor/hieroglyphic/keyboard_api.mjs';
import {OTHER_SIGNS} from '../web/keyboard_extra.mjs';
const keyboard=createKeyboardFromData();
const groups={uni:keyboard.getSigns('uni'),bi:keyboard.getSigns('bi'),tri:keyboard.getSigns('tri'),other:OTHER_SIGNS};

test('sign lookup uses curated codes, names and uniliteral readings across groups',()=>{
 assert.equal(findKeyboardSigns(groups,'other','G17')[0].glyph,'𓅓');
 assert.equal(findKeyboardSigns(groups,'bi','owl')[0].glyph,'𓅓');
 assert.ok(findKeyboardSigns(groups,'other','ḥ').some(sign=>sign.code==='V28'));
 assert.deepEqual(findKeyboardSigns(groups,'uni',''),groups.uni);
 assert.deepEqual(findKeyboardSigns(groups,'uni','nonexistent-qa'),[]);
});
test('Other signs have assigned identities and remain searchable by Unicode code',()=>{
 const sign=OTHER_SIGNS[0];
 assert.ok(sign.unicode_name.startsWith('EGYPTIAN HIEROGLYPH'));
 assert.match(keyboardSignLabel(sign),/A1/);
 assert.equal(findKeyboardSigns(groups,'uni',sign.code)[0].glyph,sign.glyph);
});
