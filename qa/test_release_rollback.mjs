// Rehearse an upgrade, a damaged download, then an offline return to A.
// Each worker runs the shipped installer, activation handler and fetch route.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {createHash, webcrypto} from 'node:crypto';

const source=fs.readFileSync(new URL('../dist/sw.js',import.meta.url),'utf8');
const origin='https://mdwnfr.example';
const stores=new Map();
const caches={
 async keys(){return [...stores.keys()];},
 async delete(key){return stores.delete(key);},
 async open(key){
  if(!stores.has(key))stores.set(key,new Map());
  const records=stores.get(key);
  return {
   async keys(){return [...records.keys()].map(path=>({url:origin+path}));},
   async match(path){return records.get(path)?.clone();},
   async put(path,response){records.set(path,response.clone());}
  };
 }
};
const hash=text=>createHash('sha256').update(text).digest('hex');
function release(tag,broken=false){
 const handlers=new Map(),name='mdwnfr-offline-'+hash(tag).slice(0,16);
 const paths=['/index.html','/app.js','/pdfjs/pdf.worker.min.mjs'];
 const manifest=JSON.stringify({format:'mdwnfr-offline-publication-v1',complete:true,
  assets:paths.map(path=>({path,bytes:tag.length,sha256:hash(tag)}))});
 let offline=false;
 const script=source.replace(/const CACHE = '[^']+';/,"const CACHE = '"+name+"';")
  .replace(/const INVENTORY_SHA = '[^']+';/,"const INVENTORY_SHA = '"+hash(manifest)+"';");
 vm.runInNewContext(script,{
  URL,Response,Headers,crypto:webcrypto,caches,
  self:{location:{origin},clients:{async claim(){}},addEventListener:(k,v)=>handlers.set(k,v)},
  async fetch(path){
   if(path==='/offline-assets.json')return new Response(manifest);
   if(offline)throw Error('Network unavailable');
   return new Response(broken&&path==='/app.js'?'X':tag);
  }
 });
 function lifecycle(key){
  let done;
  handlers.get(key)({waitUntil:p=>{done=p;}});
  assert.ok(done);return done;
 }
 return {name,install:()=>lifecycle('install'),activate:()=>lifecycle('activate'),
  offline(){offline=true;},
  async verify(){
   for(const path of paths){
    let response;
    handlers.get('fetch')({request:{method:'GET',url:origin+path},respondWith:p=>{response=p;}});
    assert.equal(await (await response).text(),tag);
   }
  }};
}
const a=release('A'),b=release('B'),bad=release('C',true);
await a.install();await a.activate();a.offline();
await b.install();await b.activate();b.offline();
await assert.rejects(bad.install(),/checksum/);
assert.equal(stores.has(bad.name),false);
await b.verify();
assert.ok(stores.has(a.name));
await a.install();await a.activate();await a.verify();
assert.ok(stores.has(b.name));
console.log('PASS rollback retained a complete release after a damaged upgrade');
