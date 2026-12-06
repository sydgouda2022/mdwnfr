/* MdwNfr: the application shell is cached as one content-addressed release.
   An offline-ready installation requires ALL self-hosted Python/font assets.
   Incomplete updates never delete the previous working cache. */
const PREFIX = 'mdwnfr-offline-';
const CACHE = 'mdwnfr-offline-source';
const MANIFEST = '/offline-assets.json';

async function verifiedResponse(record) {
  const response=await fetch(record.path,{cache:'no-store'});
  if(!response.ok)throw Error('Missing offline asset: '+record.path);
  const buffer=await response.arrayBuffer();
  if(buffer.byteLength!==record.bytes)throw Error('Incorrect size for '+record.path);
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',buffer)))
    .map(v=>v.toString(16).padStart(2,'0')).join('');
  if(digest!==record.sha256)throw Error('Incorrect checksum for '+record.path);
  const headers=new Headers(response.headers);
  headers.set('Content-Length',String(buffer.byteLength));
  return new Response(buffer,{status:200,headers});
}

self.addEventListener('install',event=>event.waitUntil((async()=>{
  const response=await fetch(MANIFEST,{cache:'no-store'});
  if(!response.ok)throw Error('Offline manifest is not available');
  const publication=await response.json();
  if(publication.format!=='mdwnfr-offline-publication-v1'||publication.complete!==true||!Array.isArray(publication.assets))
    throw Error('Unsupported offline publication');
  const paths=publication.assets.map(record=>record?.path);
  if(!paths.length||paths.some(path=>typeof path!=='string'||!path.startsWith('/'))||
     new Set(paths).size!==paths.length)
    throw Error('Invalid offline publication asset paths');
  // build_static.py replaces CACHE with a release-specific fingerprint.
  // A partial replacement must never write into the active release cache.
  const cache=await caches.open(CACHE);
  try {
    // A user may explicitly reinstall the SAME release. If the previous
    // installation was already complete, never overwrite/delete its cache.
    const prior=await cache.match(MANIFEST);
    if(prior){
      const verified=await prior.json().catch(()=>null);
      if(verified?.complete===true &&
         JSON.stringify(verified.assets)===JSON.stringify(publication.assets)){
        const keys=new Set((await cache.keys()).map(key=>new URL(key.url).pathname));
        if(publication.assets.every(record=>keys.has(record.path))){
          await self.skipWaiting();return;
        }
      }
    }
    // A serial 126-file transfer can exceed the browser's service-worker
    // install lifetime on mobile. Bound parallel transfers to three at a time
    // so each batch finishes quickly without exhausting mobile memory.
    // allSettled ensures no writes remain in flight before rollback.
    for(let i=0;i<publication.assets.length;i+=3){
      const batch=publication.assets.slice(i,i+3);
      const results=await Promise.allSettled(batch.map(async record=>
        cache.put(record.path,await verifiedResponse(record))));
      const failure=results.find(item=>item.status==='rejected');
      if(failure)throw failure.reason;
    }
    await cache.put(MANIFEST,new Response(JSON.stringify(publication),{
      headers:{'Content-Type':'application/json'}}));
    await self.skipWaiting();
  }catch(error){await caches.delete(CACHE);throw error;}
})()));

self.addEventListener('activate',event=>event.waitUntil((async()=>{
  // Preserve one complete prior release for still-open tabs and rollback.
  // Do not remove anything until this release finished staging and activating.
  const previous=(await caches.keys()).filter(key=>key.startsWith(PREFIX)&&key!==CACHE);
  for(const key of previous.slice(0,-1))await caches.delete(key);
  await self.clients.claim();
})()));

self.addEventListener('fetch',event=>{
  const request=event.request;
  const url=new URL(request.url);
  if(request.method!=='GET'||url.origin!==self.location.origin)return;
  event.respondWith((async()=>{
    const active=await caches.open(CACHE);
    // Keep HTML and assets on the same verified release while online too.
    // A newly installed worker claims the next startup atomically.
    // Cache asset keys are paths without version queries.
    const match=await active.match(url.pathname,{ignoreSearch:false});
    if(match)return match;
    // The start URL is /, while its verified static asset is /index.html.
    if(request.mode==='navigate'&&(url.pathname==='/'||url.pathname==='/index.html')){
      const index=await active.match('/index.html');
      if(index)return index;
    }
    // An unlisted resource can be retrieved online but is not asserted offline.
    return fetch(request);
  })());
});
