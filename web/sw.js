/* One immutable inventory per worker. Existing clients finish on their release. */
const PREFIX = 'mdwnfr-offline-';
const CACHE = 'mdwnfr-offline-source';
const MANIFEST = '/offline-assets.json';
const INVENTORY_SHA = 'development';

async function digest(buffer){
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',buffer)))
    .map(v=>v.toString(16).padStart(2,'0')).join('');
}

async function inventory(){
  const response=await fetch(MANIFEST,{cache:'no-store'});
  if(!response.ok)throw Error('Offline manifest is not available');
  const bytes=await response.arrayBuffer();
  if(await digest(bytes)!==INVENTORY_SHA)throw Error('Offline inventory changed during installation');
  const publication=await new Response(bytes).json();
  if(publication.format!=='mdwnfr-offline-publication-v1'||publication.complete!==true||!Array.isArray(publication.assets))
    throw Error('Unsupported offline publication');
  const paths=publication.assets.map(record=>record?.path);
  if(!paths.length||paths.some(path=>typeof path!=='string'||!path.startsWith('/')||
      path.startsWith('//')||path===MANIFEST||new URL(path,self.location.origin).href!==self.location.origin+path||
      /[?#]/.test(path))||new Set(paths).size!==paths.length)
    throw Error('Invalid offline publication asset paths');
  return publication;
}

async function verifiedResponse(record){
  const response=await fetch(record.path,{cache:'no-store'});
  if(!response.ok)throw Error('Missing offline asset: '+record.path);
  const buffer=await response.arrayBuffer();
  if(buffer.byteLength!==record.bytes)throw Error('Incorrect size for '+record.path);
  if(await digest(buffer)!==record.sha256)throw Error('Incorrect checksum for '+record.path);
  const headers=new Headers(response.headers);
  headers.delete('Content-Encoding');
  headers.set('Content-Length',String(buffer.byteLength));
  return new Response(buffer,{status:200,headers});
}

self.addEventListener('install',event=>event.waitUntil((async()=>{
  const publication=await inventory();
  const cache=await caches.open(CACHE);
  // A repair of a partially evicted active release may only add missing files.
  // Never delete the surviving files if a repair is interrupted.
  const keys=new Set((await cache.keys()).map(key=>new URL(key.url).pathname));
  const missing=publication.assets.filter(record=>!keys.has(record.path));
  try{
    // Keep the network busy even when one large runtime file is outstanding.
    // Drain in-flight writes before rolling back a failed installation.
    let next=0, failure;
    async function installNext(){
      while(!failure&&next<missing.length){
        const record=missing[next++];
        try{await cache.put(record.path,await verifiedResponse(record));}
        catch(error){failure=error;}
      }
    }
    await Promise.all(Array.from({length:6},installNext));
    if(failure)throw failure;
    await cache.put(MANIFEST,new Response(JSON.stringify(publication),{
      headers:{'Content-Type':'application/json'}}));
  }catch(error){
    if(!keys.size)await caches.delete(CACHE);
    throw error;
  }
})()));

// Normal upgrades wait for every tab to close. Only a lone tab that detected
// incompatible HTML before starting the editor can request immediate recovery.
self.addEventListener('message',event=>{
  if(event.data!=='recover-before-boot')return;
  event.waitUntil((async()=>{
    const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    if(windows.length===1&&windows[0].id===event.source?.id)await self.skipWaiting();
  })());
});

self.addEventListener('activate',event=>event.waitUntil((async()=>{
  const previous=(await caches.keys()).filter(key=>key.startsWith(PREFIX)&&key!==CACHE);
  let retained=false;
  for(const key of previous.reverse()){
    if(!retained&&await (await caches.open(key)).match(MANIFEST)){retained=true;continue;}
    await caches.delete(key);
  }
  await self.clients.claim();
})()));

async function serve(request,url){
  const cache=await caches.open(CACHE);
  const path=request.mode==='navigate'&&url.pathname==='/'?'/index.html':url.pathname;
  let response=await cache.match(path);
  if(!response){
    // A cache miss must never silently pull code from a newer server build.
    const manifest=await cache.match(MANIFEST);
    const publication=manifest?await manifest.json():await inventory();
    const record=publication.assets.find(asset=>asset.path===path);
    if(!record)return fetch(request);
    response=await verifiedResponse(record);
    await cache.put(path,response.clone()).catch(()=>{});
  }
  if(path!=='/runtime-status.json')return response;
  const headers=new Headers(response.headers);
  headers.set('X-MdwNfr-Cache',CACHE);
  return new Response(response.body,{headers});
}

self.addEventListener('fetch',event=>{
  const request=event.request;
  const url=new URL(request.url);
  if(request.method!=='GET'||url.origin!==self.location.origin)return;
  event.respondWith(serve(request,url));
});
