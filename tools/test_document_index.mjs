import assert from 'node:assert/strict';
import {countWords,updateDocumentIndex} from '../web/storage.js';

const word=id=>({id,type:'word'});
let items=[word('a'),word('b'),word('c')],total=0;
const index=new Map();
function check(next,change){
 total=updateDocumentIndex(index,total,items,next,change);
 items=next;
 assert.equal(total,countWords(next));
 assert.equal(index.size,next.length);
 next.forEach((item,i)=>assert.equal(index.get(item.id),i));
}
check(items);
const frame={id:'cart',type:'cartouche',items:items.slice(0,2)};
check([frame,items[2]],{kind:'splice',index:0,delete_count:2,objects:[frame]});
const table={id:'t',type:'table',rows:[[{mode:'text',items:[word('d')]},{mode:'formula'}]]};
check([frame,table,items[1]],{kind:'splice',index:1,delete_count:0,objects:[table]});
check([table,frame,items[2]],{kind:'move',from_index:1,to_index:0});
check([table,{...frame,items:[]},items[2]],{kind:'update',updates:[{index:1}]});
check([table,items[2],frame],{kind:'relocate',from_index:1,to_index:2});
check([{...table,rows:[]},items[1],frame],{kind:'adjustment',updates:[{index:0}]});
check(items,{kind:'properties'});
check(items.slice(1),{kind:'splice',index:0,delete_count:1,objects:[]});
check([word('x'),frame],{kind:'splice',index:0,delete_count:1,objects:[word('x')]});

// A normal append must never read existing records, even on a long roll.
const existing=Array.from({length:50000},(_,i)=>word(i));
const map=new Map();
const n=updateDocumentIndex(map,0,[],existing);
const added=word(n),after=existing.concat(added);
const bounded=arr=>new Proxy(arr,{get(target,key){
 if(Number(key)<n)throw Error('Scanned existing word '+key);
 return target[key];
}});
assert.equal(updateDocumentIndex(map,n,bounded(existing),bounded(after),
 {kind:'splice',index:n,delete_count:0,objects:[added]}),n+1);
assert.equal(map.get(n),n);
console.log('PASS: delta indexes and word counts including a 50,000-word append');
