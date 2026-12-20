// node tools/benchmark_edits.mjs path/to/book.mdwnfr [path/to/dist]
// Time the packaged Python JSON handler without DOM, storage or layout work.
// The input file is read only. Compare builds on the same machine.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {dirname,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [, , file, bundle='dist']=process.argv;
if(!file)throw Error('Supply a .mdwnfr document and optionally the packaged editor directory');
const {document:doc}=JSON.parse(readFileSync(file,'utf8'));
const runtime=resolve(bundle,'vendor/pyodide');
const {loadPyodide}=await import(pathToFileURL(resolve(runtime,'pyodide.mjs')));
const py=await loadPyodide({indexURL:runtime+'/'});
const inventory=JSON.parse(readFileSync(resolve(bundle,'runtime-status.json'),'utf8'));
for(const file of inventory.python_files){
 const dest='/home/pyodide/mdwnfr/'+file;
 py.FS.mkdirTree(dirname(dest));
 py.FS.writeFile(dest,readFileSync(resolve(bundle,'core/mdwnfr',file)));
}
const handle=py.runPython("import sys; sys.path.insert(0, '/home/pyodide')\nfrom mdwnfr.api import handle_json\nhandle_json");
function call(request,samples){
 const start=performance.now();
 const result=JSON.parse(handle(JSON.stringify(request)));
 if(samples)samples.push(performance.now()-start);
 assert.ok(result.ok,result.error);
 assert.equal(result.document_id,doc.id);
 return result;
}
function summary(samples){
 const sorted=samples.slice().sort((a,b)=>a-b);
 const n=sorted.length;
 return {n,medianMs:(sorted[n/2-1]+sorted[n/2])/2,p95Ms:sorted[Math.ceil(.95*n)-1],maxMs:sorted.at(-1)};
}

const append=[],undo=[],redo=[],words=[];
let revision=call({method:'session_open',document:doc}).revision;
const start=doc.items.length;
for(let i=0;i<30;i++){
 const action={op:'insert_word',signs:['𓅓'],index:start+i,lexicon_ref:null,base_revision:revision,name_defaults:{}};
 const result=call({method:'session_edit',action},append);
 assert.equal(result.revision,++revision);
 const {kind,index,objects,delete_count}=result.change;
 assert.equal(kind,'splice');
 assert.equal(index,start+i,'Use a manuscript whose last spelling does not form an automatic name with 𓅓');
 assert.equal(delete_count,0);
 assert.equal(objects.length,1);
 assert.deepEqual(objects[0].signs,action.signs);
 words.push(objects[0]);
}
for(const direction of ['undo','redo']){
 for(let i=0;i<words.length;i++){
  const removing=direction==='undo';
  const result=call({method:'session_history',direction},removing?undo:redo);
  assert.equal(result.revision,++revision);
  const at=removing?words.length-1-i:i;
  assert.deepEqual(result.change,{kind:'splice',index:start+at,
    delete_count:removing?1:0,objects:removing?[]:[words[at]]});
 }
}
console.log(JSON.stringify({rootItems:start,append:summary(append),undo:summary(undo),redo:summary(redo)},null,2));
