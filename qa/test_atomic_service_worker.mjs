import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {createHash,webcrypto} from 'node:crypto';

// Exercise the actual fingerprinted, packaged service worker. An interrupted
// update may NOT modify the previously complete, already-active release.
const script=fs.readFileSync(new URL('../dist/sw.js',import.meta.url),'utf8');
const current=(script.match(/const CACHE = '([^']+)';/)||[])[1];
assert.match(current,/^mdwnfr-offline-[a-f0-9]{16}$/);
const previous='mdwnfr-offline-1111111111111111';
const entries=new Map([[previous,new Map([['/index.html','KNOWN_GOOD'],['/offline-assets.json','OLD']])]]);
const handlers=new Map();
const dig=b=>createHash('sha256').update(b).digest('hex');
const publication=JSON.parse(fs.readFileSync(new URL('../dist/offline-assets.json',import.meta.url),'utf8'));
const publishedPaths=publication.assets.map(record=>record.path);
assert.equal(new Set(publishedPaths).size,publishedPaths.length,
 'The actual packaged inventory must contain each physical path exactly once');
const assets=[
 {path:'/index.html',bytes:4,sha256:dig('HOME')},
 {path:'/app.js',bytes:3,sha256:dig('APP')}
];
let failSecond=true,duplicatePath=false;
const caches={
 async has(k){return entries.has(k)},
 async keys(){return [...entries.keys()]},
 async delete(k){return entries.delete(k)},
 async open(k){
  if(!entries.has(k))entries.set(k,new Map());
  const cache=entries.get(k);
  return {
   async match(path){const value=cache.get(path);return value instanceof Response?value.clone():value},
   async keys(){return [...cache.keys()].map(path=>({url:'https://mdwnfr.example'+path}))},
   async put(path,response){cache.set(path,response)}
  };
 }
};
const inventory=()=>JSON.stringify({format:'mdwnfr-offline-publication-v1',complete:true,
 assets:duplicatePath?[...assets,assets[0]]:assets});
const fetch=async path=>{
 if(path==='/offline-assets.json')return new Response(inventory(),{headers:{'Content-Type':'application/json'}});
 const content=path==='/index.html'?'HOME':path==='/app.js'?'APP':null;
 if(content===null)throw Error('unexpected fetch '+path);
 // Simulate one corrupted asset mid-install after the first valid cache.put.
 return new Response(path==='/app.js'&&failSecond?'BAD':content);
};
let skips=0,windows=[];
const worker={
 location:{origin:'https://mdwnfr.example'},
 addEventListener(type,handler){handlers.set(type,handler)},
 async skipWaiting(){skips++;},
 clients:{async claim(){},async matchAll(){return windows;}}
};
const inventoryHash=dig(fs.readFileSync(new URL('../dist/offline-assets.json',import.meta.url)));
assert.ok(script.includes("const INVENTORY_SHA = '"+inventoryHash+"'"));
function boot(){
 vm.runInNewContext(script.replace(inventoryHash,dig(inventory())),{self:worker,caches,fetch,crypto:webcrypto,
 URL,Response,Headers},{filename:'sw.js'});
}
async function event(name){
 let promise;
 handlers.get(name)({waitUntil(p){promise=p}});
 return promise;
}
boot();
duplicatePath=true;
await assert.rejects(event('install'),/inventory changed/);
boot();
await assert.rejects(event('install'),/Invalid offline publication asset paths/);
assert.ok(entries.has(previous),'Malformed inventory must retain the previous release');
assert.ok(!entries.has(current),'Malformed inventory must not create a candidate cache');
duplicatePath=false;
boot();
await assert.rejects(event('install'),/Incorrect checksum/);
assert.ok(entries.has(previous),'A failed update must preserve existing release cache');
assert.equal(entries.get(previous).get('/index.html'),'KNOWN_GOOD');
assert.ok(!entries.has(current),'A failed update must delete incomplete candidate cache');
failSecond=false;
await event('install');
assert.ok(entries.has(current),'Successful install must stage its own cache');
assert.ok(entries.has(previous),'Previous cache persists until activation');
await event('activate');
assert.ok(entries.has(previous),'Retain previous complete release for open tabs');
assert.ok(entries.has(current),'New cache must survive activation');
const active=await caches.open(current);
assert.equal(await (await active.match('/app.js')).text(),'APP');
// A repeat installation of an already complete release must not overwrite
// or delete the only verified cache, even when the network has since failed.
failSecond=true;
await event('install');
assert.ok(entries.has(current),'Reinstall of same build must retain verified cache');
assert.equal(await (await active.match('/app.js')).text(),'APP');
assert.equal(skips,0,'Normal updates must wait for old clients');
windows=[{id:'first'},{id:'editing'}];
let finished;
handlers.get('message')({data:'recover-before-boot',source:windows[0],waitUntil(p){finished=p;}});
await finished;
assert.equal(skips,0,'A second open tab blocks forced activation');

entries.get(current).delete('/app.js');
await assert.rejects(event('install'),/Incorrect checksum/);
assert.equal(await (await active.match('/index.html')).text(),'HOME','Interrupted repair preserves surviving files');
async function requestApp(){
 let result;
 handlers.get('fetch')({request:{method:'GET',url:worker.location.origin+'/app.js'},respondWith(p){result=p;}});
 return result;
}
await assert.rejects(requestApp(),/Incorrect checksum/,'A network update cannot fill an older release cache');
failSecond=false;
assert.equal(await (await requestApp()).text(),'APP');
assert.equal(await (await active.match('/app.js')).text(),'APP');
console.log('PASS: failed offline update preserves previous release; verified candidate activates atomically');
