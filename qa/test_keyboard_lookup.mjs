import assert from 'node:assert/strict';
import fs from 'node:fs';
import {test} from 'node:test';
const read=name=>fs.readFileSync(new URL('../web/'+name,import.meta.url),'utf8');
test('Only approved glyph groups and suggestion strip are exposed',()=>{
 const html=read('index.html'),app=read('app.js'),controls=read('editor_controls.mjs');
 for(const token of ['sign-search','insert-sign-search','quick-undo','quick-redo','candidate-count']){
  assert.ok(!html.includes(token),token+' must not appear in the interface');
  assert.ok(!app.includes(token),token+' must not remain as unused wiring');
 }
 assert.ok(!app.includes('UNILITERAL_READINGS')&&!controls.includes('UNILITERAL_READINGS'));
 assert.ok(!app.includes('findKeyboardSigns')&&!controls.includes('findKeyboardSigns'));
 assert.ok(html.includes('id="undo"')&&html.includes('id="redo"')&&html.includes('id="suggestions"'));
 assert.ok(app.includes('const signs=glyphGroups[group]'));
});
