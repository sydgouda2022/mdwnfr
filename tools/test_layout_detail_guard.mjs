import assert from 'node:assert/strict';
import {createLayoutDetailGuard} from '../web/layout_detail.mjs';

let repairs=0;
const state={
 visible:true,
 document:{id:'document-1',revision:3},
 layout:{document_id:'document-1',revision:3},
 generation:11,
};
const {current,recover,clear}=createLayoutDetailGuard(()=>state,()=>{repairs++;});
const conflict={code:'LayoutRevisionConflict'};
assert(current('document-1',3,11));
assert(!current('document-1',2,11));
assert(!current('document-2',3,11));
assert(!current('document-1',3,12));
assert(!recover('document-1',2,11,conflict));
assert(!recover('document-1',3,10,conflict));
assert(!recover('document-1',3,11,{code:'OtherError'}));
assert(recover('document-1',3,11,conflict));
assert(!recover('document-1',3,11,conflict),'One automatic recovery per revision');

assert.equal(repairs,1);
state.document.revision=4;
assert(!recover('document-1',3,11,conflict));
assert.equal(repairs,1);
state.layout.revision=4;state.generation=12;
assert(recover('document-1',4,12,conflict));
assert.equal(repairs,2);
state.visible=false;
assert(!current('document-1',4,12));
clear();
assert(!recover('document-1',4,12,conflict));
state.visible=true;
assert(recover('document-1',4,12,conflict));
assert.equal(repairs,3);
console.log('PASS: stale page/column detail requests ignored; one bounded repair per revision');

import {materializeWindow} from '../web/layout_detail.mjs';
const kept={kind:'words',index:1,placements:[{id:'word'}]};
const fresh={kind:'clipart',index:0};
const reply={page:{columns:[fresh],dividers:[{x:7}]},reused_columns:[1]};
const page=materializeWindow(reply,{page:{columns:[kept]}});
assert.deepEqual(page.columns,[fresh,kept]);
assert.equal(page.columns[1],kept);
assert.equal(page.dividers,reply.page.dividers);
assert.throws(()=>materializeWindow(reply,null),{code:'LayoutRevisionConflict'});
assert.equal(materializeWindow({page},null),page);
console.log('PASS: viewport deltas preserve order, identity and current dividers');
