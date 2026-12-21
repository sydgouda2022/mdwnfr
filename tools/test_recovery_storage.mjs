/* Runs actual web/storage.js operations using a deterministic IndexedDB transaction
   emulator. Network/service-worker behavior is NOT simulated or claimed. */
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';

let now=1_780_000_000_000;
let failNextDocumentWrite=false,failNextSnapshotWrite=false;
const tables=new Map();
const schema=new Map();
const db={
  objectStoreNames:{contains:name=>tables.has(name)},
  createObjectStore(name){tables.set(name,new Map());schema.set(name,{});return {
    createIndex(index,field){schema.get(name)[index]=field;},
    openCursor(){return {set onsuccess(fn){setImmediate(()=>fn({target:{result:null}}));}};}
  };},
  transaction(names,mode){
    const selection=(Array.isArray(names)?names:[names]);
    let pending=0,aborted=false,completionQueued=false;
    const changes=new Map(selection.map(name=>[name,new Map(tables.get(name))]));
    const tx={oncomplete:null,onerror:null,onabort:null,
      abort(){aborted=true;setImmediate(()=>tx.onabort?.());},
      objectStore(name){
        if(!changes.has(name))throw Error('Store not in transaction');
        const map=changes.get(name);
        function request(work){
          pending++;const r={onsuccess:null,onerror:null,result:undefined,error:null};
          setImmediate(()=>{
            if(aborted)return;
            try{r.result=work();r.onsuccess?.({target:r});}
            catch(e){r.error=e;r.onerror?.({target:r});aborted=true;tx.onerror?.();tx.onabort?.();}
            pending--;complete();
          });
          return r;
        }
        const keyOf=k=>Array.isArray(k)?JSON.stringify(k):k;
        return {
          get(k){return request(()=>structuredClone(map.get(keyOf(k))));},
          getAll(){return request(()=>[...map.values()].map(x=>structuredClone(x)));},
          put(o){return request(()=>{if(name==='documents'&&failNextDocumentWrite){failNextDocumentWrite=false;throw Error('Simulated quota/IO failure');}if(name==='document-snapshots'&&failNextSnapshotWrite){failNextSnapshotWrite=false;throw Error('Simulated snapshot quota failure');}map.set(keyOf(o.key??o.id),structuredClone(o));return o.key??o.id;});},
          delete(k){return request(()=>{
            if(k?.lower){
              for(const [key,value] of map)if(Array.isArray(value.key)&&
               k.lower.every((part,i)=>value.key[i]===part))map.delete(key);
            }else map.delete(keyOf(k));
          });},
          index(indexName){return {getAll(query){return request(()=>[...map.values()].filter(item=>item[schema.get(name)[indexName]]===query.value).map(item=>structuredClone(item)));}};},
        };
      }
    };
    function complete(){
      if(aborted||pending||completionQueued)return;
      completionQueued=true;
      setImmediate(()=>{
        if(aborted)return;
        if(pending){completionQueued=false;return;}
        for(const [name,values] of changes)tables.set(name,values);
        tx.oncomplete?.();
      });
    }
    return tx;
  },
  onversionchange:null,close(){}
};
const indexedDB={open(name,version){
 const req={result:db,error:null,onupgradeneeded:null,onsuccess:null,onerror:null,transaction:{objectStore(name){return {openCursor(){return {set onsuccess(fn){setImmediate(()=>fn({target:{result:null}}));}};}};}}};
 setImmediate(()=>{if(req.onupgradeneeded)req.onupgradeneeded();req.onsuccess?.();});
 return req;
}};
const DateFake=class extends Date {static now(){return now;}};
const context=vm.createContext({indexedDB,IDBKeyRange:{only:value=>({value}),bound:(lower,upper)=>({lower,upper})},
 TextEncoder,structuredClone,crypto:webcrypto,Date:DateFake,console,setImmediate});
const source=fs.readFileSync(new URL('../web/storage.js',import.meta.url),'utf8');
// Exercise the real pruning logic with a smaller budget to avoid allocating
// dozens of megabytes in every CI run. Production remains at 40 MiB.
const testSource=source.replace('const MAX_SNAPSHOT_BYTES=40*1024*1024;',
  'const MAX_SNAPSHOT_BYTES=4096;');
assert.notEqual(testSource,source,'Expected production history budget');
vm.runInContext(testSource.replaceAll('export async function ','async function ').replaceAll('export function ','function ')+
 'globalThis.storage={loadForEditor,writeLayoutPart,readLayoutPart,save,load,list,listSnapshots,restoreSnapshot,updateProfile,loadProfile,markOpened,setPinned,listTrash,moveToTrash,restoreSelected,emptyTrash,nextUntitled};',context);
const {save,load,list,listSnapshots,restoreSnapshot,updateProfile,loadProfile,markOpened,setPinned,listTrash,moveToTrash,restoreSelected,emptyTrash,nextUntitled}=context.storage;
const doc=(rev)=>({id:'d1',name:'Papyrus',revision:rev,items:[{type:'word',id:'w1',signs:['𓅓']},...Array.from({length:rev},(_,i)=>({type:'word',id:`w${i+2}`,signs:['𓏏']}))],surface:'A4',direction:'rtl',created_at:'2026-01-01',updated_at:new DateFake(now).toISOString()});
const {loadForEditor,writeLayoutPart,readLayoutPart}=context.storage;
const firstKey=await save(doc(0));
assert.equal((await loadForEditor('d1')).saveKey,firstKey);
const identity={id:'d1',revision:0,saveKey:firstKey,build:'0123456789abcdef'};
const part={bytes:200,text:'saved placement geometry'};
assert.equal(await writeLayoutPart({...identity,saveKey:'stale'},'map',part),false);
assert.equal(await writeLayoutPart(identity,'columns:0:0:64',part),true);
assert.equal((await loadForEditor('d1')).openingPart,'columns:0:0:64');
assert.equal(await writeLayoutPart(identity,'map',part),true);
assert.equal((await readLayoutPart('d1','columns:0:0:64')).text,part.text);
assert.equal(await writeLayoutPart(identity,'page:0',part),true);
assert.equal((await readLayoutPart('d1','page:0')).text,part.text);
assert.equal(await writeLayoutPart(identity,'page:1',{bytes:40*1024*1024}),false);
failNextSnapshotWrite=true;
await assert.rejects(writeLayoutPart(identity,'page:2',part));
assert.equal((await load('d1')).revision,0,'Cache quota cannot discard a committed document');
assert.equal((await listSnapshots('d1')).length,1,'first document gets a baseline snapshot');
await save(doc(1));
assert.equal(await readLayoutPart('d1','map'),undefined);
assert.equal(await readLayoutPart('d1','page:0'),undefined);
assert.equal((await loadForEditor('d1')).openingPart,undefined);
assert.equal(await writeLayoutPart(identity,'map',part),false,'Stale background write rejected');
assert.equal((await listSnapshots('d1')).length,1,'rapid edit does not duplicate baseline');
now+=6*60*1000;
await save(doc(2));
let history=await listSnapshots('d1');
assert.equal(history.length,2);
assert.equal(history[0].revision,1,'checkpoint captures preceding content');
const atTwo={...identity,revision:2,saveKey:(await loadForEditor('d1')).saveKey};
assert.equal(await writeLayoutPart(atTwo,'map',part),true);
let restored=await restoreSnapshot('d1',history[0].key);
assert.equal(await readLayoutPart('d1','map'),undefined);
assert.equal(await writeLayoutPart(atTwo,'map',part),false);
assert.equal(restored.revision,3);
assert.equal(restored.items.length,2);
assert.equal((await load('d1')).revision,3);
history=await listSnapshots('d1');
const checkpoint=history.find(item=>item.reason==='before-restore');
assert(checkpoint,'prior version must be retained when restoring');
assert.equal(checkpoint.revision,2);
restored=await restoreSnapshot('d1',checkpoint.key);
assert.equal(restored.items.length,3,'restore itself is reversible');
assert.equal(restored.revision,4);
await assert.rejects(restoreSnapshot('d1','missing'));
assert.equal((await load('d1')).revision,4,'invalid restore must not change current doc');
// A write failure must not publish partial snapshots or index changes.
const beforeFailure=(await listSnapshots('d1')).length;
failNextDocumentWrite=true;
await assert.rejects(save(doc(5)));
assert.equal((await load('d1')).revision,4);
assert.equal((await listSnapshots('d1')).length,beforeFailure);

// A stale editor must never win by incrementing its private revision further.
await assert.rejects(save(doc(6),3),/Another tab modified/);
assert.equal((await load('d1')).revision,4);
await assert.rejects(save(doc(4),4),/Another tab modified/);
await save(doc(6),4); // Coalesced revisions are permitted with a valid token.
assert.equal((await load('d1')).revision,6);
await assert.rejects(save(doc(7),4),/Another tab modified/);
await assert.rejects(moveToTrash('d1',4),/changed in another tab/);
assert.equal((await load('d1')).revision,6);
await assert.rejects(restoreSnapshot('d1',checkpoint.key,4));
assert.equal((await load('d1')).revision,6);

// Repeated edits across many hours must thin the history and remain bounded.
await save({...doc(0),id:'d2',name:'Papyrus 2'});
for(let i=1;i<=100;i++){
 now+=60*60*1000;
 await save({...doc(i),id:'d2',name:'Papyrus 2'});
}
const thinned=await listSnapshots('d2');
assert(thinned.length<=48,'bounded checkpoint count');
assert(thinned.length<100,'aging checkpoints are thinned');

// An illustrated document may exceed the automatic-history budget.
// Restoring older content must first persist a full rollback copy.
await save({...doc(0),id:'d3',name:'Papyrus 3'});
await save({...doc(1),id:'d3',name:'Papyrus 3',embedded_image:'z'.repeat(8192)},0);
const original=(await listSnapshots('d3'))[0];
assert(original,'A small earlier version can be restored');
let restoredLarge=await restoreSnapshot('d3',original.key,1);
assert.equal(restoredLarge.revision,2);
const largeCheckpoint=(await listSnapshots('d3')).find(x=>x.reason==='before-restore');
assert(largeCheckpoint&&largeCheckpoint.bytes>4096,
 'A large pre-restore checkpoint must bypass the automatic snapshot budget');
now+=6*60*1000;
await save({...doc(3),id:'d3',name:'Papyrus 3'},2);
const stillThere=(await listSnapshots('d3')).find(x=>x.key===largeCheckpoint.key);
assert(stillThere,'Routine autosaves must not prune the latest restore checkpoint');
restoredLarge=await restoreSnapshot('d3',largeCheckpoint.key,3);
assert.equal(restoredLarge.embedded_image.length,8192,'Rollback restores every byte');
assert.equal(restoredLarge.revision,4);
const beforeQuota=(await listSnapshots('d3')).length;
failNextDocumentWrite=true;
await assert.rejects(restoreSnapshot('d3',original.key,4));
assert.equal((await load('d3')).revision,4);
assert.equal((await listSnapshots('d3')).length,beforeQuota);
// Verify intent merging (native IndexedDB serializes readwrite transactions).
await updateProfile({op:'choice',spelling:'𓅓',document_id:'d1'});
await updateProfile({op:'choice',spelling:'𓏏',document_id:'d1'});
await updateProfile({op:'add-word',spelling:'𓈖'});
let profile=await loadProfile();
assert.equal(profile.global_choices['𓅓'],1);
assert.equal(profile.global_choices['𓏏'],1);
assert.equal(profile.personal_entries.length,1);
await updateProfile({op:'replace-word',previous:'𓈖',spelling:'𓇋'});
assert.equal((await loadProfile()).personal_entries[0].signs,'𓇋');
await updateProfile({op:'delete-word',spelling:'𓇋'});
await updateProfile({op:'forget-document',document_id:'d1'});
profile=await loadProfile();
assert.equal(profile.personal_entries.length,0);
assert.equal(profile.document_choices['d1'],undefined);
// Oversized automatic history is best effort: normal saves must succeed
// even if the optional snapshot would exceed IndexedDB quota.
await save({...doc(0),id:'d4',name:'Papyrus 4',embedded_image:'z'.repeat(8192)});
assert((await listSnapshots('d4')).some(x=>x.reason==='autosave-large'),
 'Initial oversized document must have a real automatic recovery point');
now+=6*60*1000;
failNextSnapshotWrite=true;
await save({...doc(1),id:'d4',name:'Papyrus 4',embedded_image:'y'.repeat(8192)},0);
assert.equal((await load('d4')).revision,1,
 'Automatic recovery quota failure cannot discard a committed edit');
await assert.rejects(save({...doc(0),id:'duplicate',name:' papyrus '}),/already exists/);
await markOpened('d1');await setPinned('d1',true);
const opened=(await list()).find(x=>x.id==='d1').last_opened_at;
await save(doc(7),6);
assert.equal((await list()).find(x=>x.id==='d1').last_opened_at,opened);
assert.equal((await list()).find(x=>x.id==='d1').pinned,true);
await moveToTrash('d1',7);await moveToTrash('d4',1);
await assert.rejects(save({...doc(0),id:'duplicate',name:'PAPYRUS'}),/already exists/);
await assert.rejects(save(doc(8),7),/Trash/);
const staleTrash=await listTrash();
await assert.rejects(restoreSelected(staleTrash.map(({id,revision})=>({id,revision}))),/Restore canceled/);
await assert.rejects(emptyTrash(staleTrash.map(({id,revision})=>({id,revision}))),/Trash changed/);
await restoreSelected(staleTrash.filter(e=>e.id==='d4'));
await moveToTrash('d4',1);
await assert.rejects(emptyTrash(staleTrash),/Trash changed/);
await assert.rejects(restoreSelected(staleTrash),/Restore canceled/);
assert.equal((await listTrash()).length,2,'A stale bulk edit must leave both records intact');
await restoreSelected(await listTrash());
assert.equal((await list()).find(x=>x.id==='d1').pinned,true);
assert.equal((await list()).find(x=>x.id==='d1').last_opened_at,opened);
await moveToTrash('d4',1);await emptyTrash(await listTrash());
assert.equal(await load('d4'),undefined);
assert.equal((await listTrash()).length,0);
assert.equal(await nextUntitled(),'Untitled');
const atSeven={...identity,revision:7,saveKey:(await loadForEditor('d1')).saveKey};
assert.equal(await writeLayoutPart(atSeven,'map',part),true);
await moveToTrash('d3',4);
await moveToTrash('d2',(await load('d2')).revision);
await moveToTrash('d1',7);
await emptyTrash(await listTrash());
assert.equal((await list()).length,0);
assert.equal(await readLayoutPart('d1','map'),undefined);
assert.equal((await listSnapshots('d1')).length,0,'delete cleans recovery points');
console.log('PASS: IndexedDB storage transactions, temporal snapshots, reversible restoration, rejected restore and deletion cleanup (simulated storage engine)');
