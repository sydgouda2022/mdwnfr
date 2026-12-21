/* One device-local IndexedDB. Library browsing never loads embedded image data.
   Only the current canonical document schema is accepted. */
const DB='mdwnfr-documents';
const STORE='documents';
const PROFILE='writing-profile';
const INDEX='document-index';
const SNAPSHOTS='document-snapshots';
const SNAPSHOT_META='snapshot-metadata';
const SNAPSHOT_INTERVAL_MS=5*60*1000;
const MAX_SNAPSHOT_BYTES=40*1024*1024;
const MAX_LARGE_SNAPSHOT_BYTES=120*1024*1024;
const MAX_SNAPSHOT_COUNT=48;
const SNAPSHOT_RETENTION_MS=365*24*60*60*1000;
const snapshotKey=(id,when)=>`${id}:${String(when).padStart(13,'0')}:${crypto.randomUUID()}`;
const snapshotBytes=doc=>new TextEncoder().encode(JSON.stringify(doc)).byteLength;
// Recent recovery points are dense, while older points become progressively sparse.
function pruneSnapshotMetadata(records,now,protectedKey=null){
 const periods=[
  [60*60*1000,5*60*1000],
  [24*60*60*1000,60*60*1000],
  [7*24*60*60*1000,6*60*60*1000],
  [30*24*60*60*1000,24*60*60*1000],
  [90*24*60*60*1000,7*24*60*60*1000],
  [SNAPSHOT_RETENTION_MS,30*24*60*60*1000],
 ];
 // Keep the latest pre-restore checkpoint even if it exceeds the automatic
 // snapshot budget. Without it, a large illustrated restoration is not
 // reversible. Retain no more than one oversized pre-restore safety point.
 const ordered=[...records].sort((a,b)=>b.captured_at-a.captured_at);
 const latestRestore=ordered.find(entry=>entry.reason==='before-restore');
 const latestLarge=ordered.find(entry=>entry.reason==='autosave-large');
 const retained=new Set(ordered.filter(entry=>
  entry.key===protectedKey||entry.key===latestRestore?.key||
  entry.key===latestLarge?.key).map(entry=>entry.key));
 const buckets=new Set();let total=0;
 for(const entry of ordered){
  if(retained.has(entry.key))continue;
  const age=Math.max(0,now-entry.captured_at);
  const group=periods.findIndex(([limit])=>age<=limit);
  if(group<0)continue;
  const period=periods[group][1],bucket=group+':'+Math.floor(entry.captured_at/period);
  if(buckets.has(bucket)||retained.size>=MAX_SNAPSHOT_COUNT||
     total+entry.bytes>MAX_SNAPSHOT_BYTES)continue;
  retained.add(entry.key);total+=entry.bytes;buckets.add(bucket);
 }
 return records.filter(entry=>!retained.has(entry.key));
}

let connection=null;
export function nameKey(name){return String(name??'').trim().normalize('NFC').toLowerCase();}
function assertUniqueName(name,id,entries){
 if(!nameKey(name))throw Error('Document name cannot be empty.');
 if(entries.some(entry=>entry.id!==id&&nameKey(entry.name)===nameKey(name)))throw Error('A document with this name already exists (including Trash).');
}
export async function checkName(name,id=null){assertUniqueName(name,id,await operation('readonly',s=>s.getAll(),INDEX));}
export async function nextUntitled(){
 const names=new Set((await operation('readonly',s=>s.getAll(),INDEX)).map(x=>nameKey(x.name)));
 // Papyrus roll and additive Egyptian numerals. Check Trash too, so names
 // remain unique when a previously deleted document is restored.
 for(let n=1;;n++){
  let name='𓏛 ';
  for(const [unit,sign] of [[1000000,'𓁨'],[100000,'𓆐'],[10000,'𓂭'],[1000,'𓆼'],[100,'𓍢'],[10,'𓎆']])
   name+=sign.repeat(unit===1000000?Math.floor(n/unit):Math.floor(n/unit)%10);
  if(n%10)name+=String.fromCodePoint(0x133f9+n%10);
  if(!names.has(nameKey(name)))return name;
 }
}
// A small indexed Unicode snippet enables previews without loading embedded images.
export function countWords(items){
 if(!Array.isArray(items))return 0;
 return items.reduce((total,item)=>{
  if(item.type==='word')return total+1;
  if(item.type==='cartouche'||item.type==='register')return total+countWords(item.items);
  if(item.type==='table')return total+(item.rows||[]).reduce((sum,row)=>sum+
   row.reduce((n,cell)=>n+(cell.mode==='text'?countWords(cell.items):0),0),0);
  return total;
 },0);
}

// Maintain the editor's derived values from the same immutable deltas that
// drive layout. A one-word append touches only the appended record.
export function updateDocumentIndex(index,total,before,after,change){
 if(!change){
  index.clear();
  for(let i=0;i<after.length;i++)index.set(after[i].id,i);
  return countWords(after);
 }
 if(change.kind==='splice'){
  const {index:start,delete_count:removed,objects}=change;
  const deleted=before.slice(start,start+removed);
  for(const item of deleted)index.delete(item.id);
  const end=removed===objects.length?start+removed:after.length;
  for(let i=start;i<end;i++)index.set(after[i].id,i);
  return total-countWords(deleted)+countWords(objects);
 }
 if(change.kind==='move'||change.kind==='relocate'){
  const {from_index:from,to_index:to}=change;
  for(let i=Math.min(from,to);i<=Math.max(from,to);i++)index.set(after[i].id,i);
  return change.kind==='move'?total:total-countWords([before[from]])+countWords([after[to]]);
 }
 for(const {index:i} of change.updates||[])total+=countWords([after[i]])-countWords([before[i]]);
 return total;
}
function previewWords(items){
 const words=[];
 function collect(arr){
  if(!Array.isArray(arr))return;
  for(const item of arr){
   if(words.length>=12)break;
   if(item.type==='word'&&Array.isArray(item.signs)){
    const sequence=item.signs.filter(x=>typeof x==='string').slice(0,16).join('');
    if(sequence)words.push(sequence);
   }else if(item.type==='cartouche'||item.type==='register')collect(item.items);
   else if(item.type==='table'&&Array.isArray(item.rows))
    for(const row of item.rows)for(const cell of row){if(words.length>=12)break;collect(cell.items);}
  }
 }
 collect(items);return words;
}
const summary=doc=>({id:doc.id,name:doc.name,revision:doc.revision,
 surface:doc.surface,direction:doc.direction,
 item_count:Array.isArray(doc.items)?doc.items.length:0,
 word_count:countWords(doc.items),
 object_types:[...new Set((doc.items||[]).filter(item=>item.type!=='word').map(item=>item.type))],
 preview_words:previewWords(doc.items),
 created_at:doc.created_at||'',updated_at:doc.updated_at||''});

function database(){
 if(connection)return connection;
 connection=new Promise((resolve,reject)=>{
  const req=indexedDB.open(DB,1);
  req.onupgradeneeded=()=>{
   const db=req.result;
   db.createObjectStore(STORE,{keyPath:'id'});
   db.createObjectStore(PROFILE,{keyPath:'id'});
   db.createObjectStore(INDEX,{keyPath:'id'});
   db.createObjectStore(SNAPSHOTS,{keyPath:'key'});
   const m=db.createObjectStore(SNAPSHOT_META,{keyPath:'key'});
   m.createIndex('by_document','document_id',{unique:false});
  };
  req.onsuccess=()=>{const db=req.result;
   db.onversionchange=()=>{db.close();connection=null;};resolve(db);};
  req.onerror=()=>{connection=null;reject(req.error);};
 });
 return connection;
}
async function operation(mode,fn,store=STORE){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction(store,mode);let value;
  let request;
  try{request=fn(tx.objectStore(store));}catch(e){tx.abort();reject(e);return;}
  request.onsuccess=()=>{value=request.result;};
  tx.oncomplete=()=>resolve(value);
  tx.onerror=()=>reject(tx.error||new Error('Document storage transaction failed'));
  tx.onabort=()=>reject(tx.error||new Error('Document storage transaction aborted'));
 });
}
// Derived layout data has an array key, disjoint from the string keys of
// recovery copies. No snapshot metadata, document schema or DB upgrade.
const layoutKey=(id,part)=>['layout',id,part];
const clearLayout=(store,id)=>store.delete(IDBKeyRange.bound(['layout',id],['layout',id,[]]));
const LAYOUT_BUDGET=32*1024*1024;

export async function loadForEditor(id){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([STORE,INDEX],'readonly');
  const doc=tx.objectStore(STORE).get(id),meta=tx.objectStore(INDEX).get(id);
  tx.oncomplete=()=>resolve({entry:doc.result,saveKey:meta.result?.layout_key??null,
    openingPart:meta.result?.opening_part});
  tx.onabort=()=>reject(tx.error||Error('Cannot load document'));
 });
}

export async function readLayoutPart(id,part){
 return operation('readonly',s=>s.get(layoutKey(id,part)),SNAPSHOTS);
}

// An optional write always follows the document commit. Check the save
// identity again inside the transaction, including after undo or restore.
export async function writeLayoutPart({id,revision,saveKey,build},part,record){
 if(record.bytes>LAYOUT_BUDGET)return false;
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([INDEX,SNAPSHOTS],'readwrite');
  const index=tx.objectStore(INDEX),parts=tx.objectStore(SNAPSHOTS);
  const check=index.get(id);
  let written=false;
  check.onsuccess=()=>{
   const meta=check.result;
   if(!meta||meta.deleted_at||meta.revision!==revision||(meta.layout_key??null)!==saveKey)return;
   if(meta.layout_build!==build){
    if(part!=='map'&&!part.startsWith('columns:0:0:'))return;
    clearLayout(parts,id);
    meta.layout_build=build;
    meta.layout_bytes=0;
    delete meta.opening_part;
   }
   const size=(meta.layout_bytes||0)+record.bytes;
   if(size>LAYOUT_BUDGET)return;
   parts.put({...record,key:layoutKey(id,part)});
   if(part.startsWith('columns:0:0:'))meta.opening_part=part;
   index.put({...meta,layout_bytes:size});
   written=true;
  };
  tx.oncomplete=()=>resolve(written);
  tx.onabort=()=>reject(tx.error||Error('Layout storage unavailable'));
 });
}

// A document, its library metadata, and any recovery snapshot commit together.
// A failed transaction never leaves a snapshot pointing at an unsaved document.
// Large recovery is best-effort in a SEPARATE transaction. A quota error in
// backup storage must never roll back an otherwise valid document save.
async function captureLargeSnapshot(id,previous,capturedAt,bytes){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([INDEX,SNAPSHOTS,SNAPSHOT_META],'readwrite');
  const index=tx.objectStore(INDEX),snapshots=tx.objectStore(SNAPSHOTS);
  const metas=tx.objectStore(SNAPSHOT_META);
  const indexReq=index.get(id);
  const existingReq=metas.index('by_document').getAll(IDBKeyRange.only(id));
  let loaded=0,meta;
  const ready=()=>{
   if(++loaded!==2)return;
   const old=indexReq.result;
   if(!old || old.last_snapshot_at>=capturedAt)return;
   const key=snapshotKey(id,capturedAt);
   meta={key,document_id:id,captured_at:capturedAt,revision:previous.revision,
    name:previous.name||'Untitled',bytes,reason:'autosave-large'};
   snapshots.put({key,document_id:id,document:previous});
   metas.put(meta);
   index.put({...old,last_snapshot_at:capturedAt});
   for(const drop of pruneSnapshotMetadata([...existingReq.result,meta],capturedAt,key)){
    snapshots.delete(drop.key);metas.delete(drop.key);
   }
  };
  indexReq.onsuccess=ready;existingReq.onsuccess=ready;
  tx.oncomplete=()=>resolve(Boolean(meta));
  tx.onerror=()=>reject(tx.error||Error('Large recovery snapshot could not be saved'));
  tx.onabort=()=>reject(tx.error||Error('Large recovery snapshot aborted'));
 });
}

export async function save(doc,expectedRevision){
 const id=doc.id,saveKey=crypto.randomUUID();
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([STORE,INDEX,SNAPSHOTS,SNAPSHOT_META],'readwrite');
  const docs=tx.objectStore(STORE),index=tx.objectStore(INDEX);
  const snapshots=tx.objectStore(SNAPSHOTS),metas=tx.objectStore(SNAPSHOT_META);
  let failed=false,largeCandidate=null;
  const fail=error=>{failed=true;try{tx.abort();}catch(_){};reject(error);};
  try{
   const oldReq=docs.get(id),summaryReq=index.get(id),namesReq=index.getAll();
   let loaded=0;
   const write=()=>{
    const previous=oldReq.result,oldIndex=summaryReq.result;
    const now=Date.now();
    // Compare the exact stored revision, not just whether it is lower
    // than the editor's revision. Several local edits may be coalesced.
    const actual=previous?.revision??null;
    const expected=expectedRevision===undefined?(previous?doc.revision-1:null):expectedRevision;
    if(actual!==expected||(previous&&doc.revision<=previous.revision)){
     fail(new Error('Another tab modified this document. Unsaved edits remain here; export a backup before reopening.'));return;
    }
    if(oldIndex?.deleted_at){fail(Error('Document is in Trash. Restore it before editing.'));return;}
    try{assertUniqueName(doc.name,id,namesReq.result);}catch(e){fail(e);return;}
    const due=!oldIndex?.last_snapshot_at || now-oldIndex.last_snapshot_at>=SNAPSHOT_INTERVAL_MS;
    const previousDocument=previous||doc;
    const eligible=due&&previousDocument&&(!previous||previous.revision!==doc.revision);
    const bytes=eligible?snapshotBytes(previousDocument):0;
    const canCapture=eligible&&bytes<=MAX_SNAPSHOT_BYTES;
    if(eligible&&bytes>MAX_SNAPSHOT_BYTES&&bytes<=MAX_LARGE_SNAPSHOT_BYTES)
     largeCandidate={document:previousDocument,at:now,bytes};
    const updatedIndex={...summary(doc),pinned:!!oldIndex?.pinned,last_opened_at:oldIndex?.last_opened_at||'',created_at:oldIndex?.created_at||doc.created_at||new Date(now).toISOString(),updated_at:new Date(now).toISOString(),last_snapshot_at:oldIndex?.last_snapshot_at||0};
    updatedIndex.layout_key=saveKey;
    if(oldIndex?.layout_bytes)clearLayout(snapshots,id);
    docs.put(doc);
    if(canCapture){
     const key=snapshotKey(id,now);
     const meta={key,document_id:id,captured_at:now,revision:previousDocument.revision,
                 name:previousDocument.name||'Untitled',bytes,reason:'autosave'};
     snapshots.put({key,document_id:id,document:previousDocument});
     metas.put(meta);
     updatedIndex.last_snapshot_at=now;
     const req=metas.index('by_document').getAll(IDBKeyRange.only(id));
     req.onsuccess=()=>{
      const unique=[...req.result.filter(item=>item.key!==key),meta];
      for(const drop of pruneSnapshotMetadata(unique,now,key)){
       snapshots.delete(drop.key);metas.delete(drop.key);
      }
     };
    }
    index.put(updatedIndex);
   };
   // These callbacks run after the transaction setup try block has returned.
   // Abort pending writes even if a store throws before returning a request.
   const ready=()=>{
    if(++loaded!==3)return;
    try{write();}catch(error){fail(error);}
   };
   oldReq.onsuccess=summaryReq.onsuccess=namesReq.onsuccess=ready;
  }catch(e){fail(e);return;}
  tx.oncomplete=()=>{
   if(!largeCandidate){resolve(saveKey);return;}
   // Never surface optional backup-quota failures as document-save failures.
   captureLargeSnapshot(id,largeCandidate.document,largeCandidate.at,largeCandidate.bytes)
    .then(()=>resolve(saveKey),()=>resolve(saveKey));
  };
  tx.onerror=()=>{if(!failed)reject(tx.error||new Error('Save failed'));};
  tx.onabort=()=>{if(!failed)reject(tx.error||new Error('Save aborted'));};
 });
}

export async function listSnapshots(id){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction(SNAPSHOT_META,'readonly');
  const req=tx.objectStore(SNAPSHOT_META).index('by_document').getAll(IDBKeyRange.only(id));
  req.onsuccess=()=>resolve(req.result.sort((a,b)=>b.captured_at-a.captured_at));
  req.onerror=()=>reject(req.error);
 });
}

// Restoring always takes a fresh checkpoint of the current document first.
// The restored revision is NEW, so future editing cannot replay an old revision.
export async function restoreSnapshot(id,key,expectedRevision=undefined){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([STORE,INDEX,SNAPSHOTS,SNAPSHOT_META],'readwrite');
  const docs=tx.objectStore(STORE),index=tx.objectStore(INDEX);
  const snapshots=tx.objectStore(SNAPSHOTS),metas=tx.objectStore(SNAPSHOT_META);
  let restored=null;
  const currentReq=docs.get(id),sourceReq=snapshots.get(key),indexReq=index.get(id),namesReq=index.getAll();
  let current,source,count=0;
  const ready=()=>{
   if(++count!==4)return;
   if(!current||!source||!indexReq.result||indexReq.result.deleted_at||source.document_id!==id||
       (expectedRevision!==undefined&&current.revision!==expectedRevision)){tx.abort();return;}
   try{assertUniqueName(current.name,id,namesReq.result);}catch(e){tx.abort();return;}
   const now=Date.now(),checkpointBytes=snapshotBytes(current);
   // The 40 MiB budget limits AUTOMATIC history, not a mandatory rollback
   // checkpoint. IndexedDB quota is the real limit, and the single
   // transaction aborts unchanged if storage quota is exhausted.
   const originalKey=snapshotKey(id,now);
   snapshots.put({key:originalKey,document_id:id,document:current});
   metas.put({key:originalKey,document_id:id,captured_at:now,revision:current.revision,
              name:current.name||'Untitled',bytes:checkpointBytes,reason:'before-restore'});
   restored={...structuredClone(source.document),id,name:current.name,revision:current.revision+1,
             updated_at:new Date(now).toISOString()};
   docs.put(restored);
   if(indexReq.result.layout_bytes)clearLayout(snapshots,id);
   index.put({...indexReq.result,...summary(restored),last_snapshot_at:now,
              layout_key:crypto.randomUUID(),layout_build:null,layout_bytes:0});
   const req=metas.index('by_document').getAll(IDBKeyRange.only(id));
   req.onsuccess=()=>{
    const checkpoint={key:originalKey,document_id:id,captured_at:now,revision:current.revision,
              name:current.name||'Untitled',bytes:checkpointBytes,reason:'before-restore'};
    const entries=[...req.result.filter(entry=>entry.key!==originalKey),checkpoint];
    for(const item of pruneSnapshotMetadata(entries,now,originalKey)){
     snapshots.delete(item.key);metas.delete(item.key);
    }
   };
  };
  currentReq.onsuccess=()=>{current=currentReq.result;ready();};
  sourceReq.onsuccess=()=>{source=sourceReq.result;ready();};indexReq.onsuccess=ready;namesReq.onsuccess=ready;
  tx.oncomplete=()=>resolve(restored);
  tx.onerror=()=>reject(tx.error||new Error('Restore failed'));
  tx.onabort=()=>reject(new Error('Restore could not preserve the current document; nothing was changed'));
 });
}
export async function load(id){return operation('readonly',s=>s.get(id));}
export async function list(){
 return (await operation('readonly',s=>s.getAll(),INDEX)).filter(item=>!item.deleted_at);
}
export async function listTrash(){
 return (await operation('readonly',s=>s.getAll(),INDEX)).filter(item=>!!item.deleted_at);
}
// Trash is a flag on the current metadata index, so moving into Trash never
// rewrites a validated document or destroys its existing recovery snapshots.
export async function moveToTrash(id,expectedRevision){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([STORE,INDEX],'readwrite');
  const docReq=tx.objectStore(STORE).get(id),index=tx.objectStore(INDEX),indexReq=index.get(id);
  let done=0;
  function ready(){
   if(++done!==2)return;
   const doc=docReq.result,summary=indexReq.result;
   if(!doc||!summary||doc.revision!==expectedRevision||summary.deleted_at){tx.abort();return;}
   // Restore and re-delete can leave the document revision unchanged.
   summary.trash_generation=(summary.trash_generation??0)+1;
   summary.deleted_at=new Date().toISOString();
   index.put(summary);
  }
  docReq.onsuccess=ready;indexReq.onsuccess=ready;
  tx.oncomplete=()=>resolve();
  tx.onerror=()=>reject(tx.error||Error('Trash update failed'));
  tx.onabort=()=>reject(Error('Document changed in another tab; reload and try again'));
 });
}
async function activeMetadata(id,change){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction(INDEX,'readwrite'),store=tx.objectStore(INDEX),req=store.get(id);
  req.onsuccess=()=>{const entry=req.result;if(!entry||entry.deleted_at){tx.abort();return;}store.put({...entry,...change});};
  tx.oncomplete=()=>resolve();tx.onabort=()=>reject(Error('Document is no longer in the library.'));tx.onerror=()=>reject(tx.error||Error('Library update failed'));
 });
}
export async function markOpened(id){return activeMetadata(id,{last_opened_at:new Date().toISOString()});}
export async function setPinned(id,pinned){return activeMetadata(id,{pinned:!!pinned});}
function sameTrashEntry(current,expected){
 return !!current?.deleted_at&&current.revision===expected?.revision&&
  current.deleted_at===expected?.deleted_at&&current.trash_generation===expected?.trash_generation;
}
export async function restoreSelected(entries){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction(INDEX,'readwrite'),store=tx.objectStore(INDEX),req=store.getAll();
  req.onsuccess=()=>{
   const all=req.result,byId=new Map(all.map(e=>[e.id,e])),chosen=entries.map(e=>byId.get(e.id));
   if(chosen.some((e,i)=>!sameTrashEntry(e,entries[i]))){tx.abort();return;}
   try{for(const e of chosen)assertUniqueName(e.name,e.id,all);}catch(e){tx.abort();return;}
   for(const e of chosen){delete e.deleted_at;store.put(e);}
  };
  tx.oncomplete=()=>resolve();tx.onabort=()=>reject(Error('Restore canceled: a document changed or its name conflicts.'));tx.onerror=()=>reject(tx.error||Error('Restore failed'));
 });
}
export async function emptyTrash(entries){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction([STORE,INDEX,SNAPSHOTS,SNAPSHOT_META],'readwrite');
  const docs=tx.objectStore(STORE),index=tx.objectStore(INDEX),snapshots=tx.objectStore(SNAPSHOTS),metas=tx.objectStore(SNAPSHOT_META);
  const req=index.getAll();
  req.onsuccess=()=>{
   const current=req.result.filter(e=>e.deleted_at),expected=new Map(entries.map(e=>[e.id,e]));
   if(current.length!==expected.size||current.some(e=>!sameTrashEntry(e,expected.get(e.id)))){tx.abort();return;}
   for(const e of current){
    if(e.layout_bytes)clearLayout(snapshots,e.id);
    docs.delete(e.id);index.delete(e.id);
    const history=metas.index('by_document').getAll(IDBKeyRange.only(e.id));
    history.onsuccess=()=>{for(const m of history.result){snapshots.delete(m.key);metas.delete(m.key);}};
   }
  };
  tx.oncomplete=()=>resolve();tx.onabort=()=>reject(Error('Trash changed; nothing was permanently deleted.'));tx.onerror=()=>reject(tx.error||Error('Empty Trash failed'));
 });
}
export async function loadProfile(){return (await operation('readonly',s=>s.get('profile'),PROFILE))||null;}
// Atomic cross-tab profile operations: every change starts from persisted data.
export async function updateProfile(change){
 const db=await database();
 return new Promise((resolve,reject)=>{
  const tx=db.transaction(PROFILE,'readwrite'),store=tx.objectStore(PROFILE);
  let updated;
  store.get('profile').onsuccess=event=>{
   try{
    const old=event.target.result||{};
    const p={id:'profile',global_choices:{...(old.global_choices||{})},
     document_choices:{...(old.document_choices||{})},
     personal_entries:[...(old.personal_entries||[])],
     cartouche_rules:old.cartouche_rules||{}};
    if(change.op==='cartouche-rules'){
     p.cartouche_rules=change.rules;
    }else if(change.op==='choice'){
     const key=change.spelling,id=change.document_id;
     if(typeof key!=='string'||!key||key.length>256||typeof id!=='string'||!id)
      throw Error('Invalid spelling choice');
     p.global_choices[key]=Math.min(10000,(Number(p.global_choices[key])||0)+1);
     const choices={...(p.document_choices[id]||{})};
     choices[key]=Math.min(10000,(Number(choices[key])||0)+1);
     p.document_choices[id]=choices;
     for(const map of [p.global_choices,choices]){
      const keys=Object.keys(map);
      if(keys.length>2048){
       keys.sort((a,b)=>(Number(map[a])||0)-(Number(map[b])||0)||a.localeCompare(b));
       for(const stale of keys.slice(0,keys.length-2048))delete map[stale];
      }
     }
    }else if(change.op==='add-word'){
     if(typeof change.spelling!=='string'||!change.spelling||change.spelling.length>256)
      throw Error('Invalid personal spelling');
     if(!p.personal_entries.some(item=>item.signs===change.spelling)){
      if(p.personal_entries.length>=5000)throw Error('My Words limit reached (5000)');
      p.personal_entries.push({signs:change.spelling});
     }
    }else if(change.op==='delete-word'){
     p.personal_entries=p.personal_entries.filter(item=>item.signs!==change.spelling);
    }else if(change.op==='replace-word'){
     if(typeof change.spelling!=='string'||!change.spelling||change.spelling.length>256)
      throw Error('Invalid personal spelling');
     const index=p.personal_entries.findIndex(item=>item.signs===change.previous);
     if(index<0)throw Error('Personal word not found');
     if(p.personal_entries.some((item,i)=>i!==index&&item.signs===change.spelling))
      throw Error('Personal spelling already exists');
     p.personal_entries[index]={signs:change.spelling};
    }else if(change.op==='forget-document'){
     delete p.document_choices[change.document_id];
    }else throw Error('Invalid profile operation');
    updated=p;store.put(p);
   }catch(error){try{tx.abort();}catch{}reject(error);}
  };
  tx.oncomplete=()=>resolve(updated);
  tx.onerror=()=>reject(tx.error||Error('Profile update failed'));
  tx.onabort=()=>reject(tx.error||Error('Profile update aborted'));
 });
}
