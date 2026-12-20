import {exercise} from './engines.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {once} from 'node:events';

const base='http://127.0.0.1:8124';
const dist=new URL('../dist/',import.meta.url);
const oldWorker=new URL('release-test-sw.js',dist),fixture=new URL('release-test.html',dist);
const published=await fs.readFile(new URL('index.html',dist),'utf8');
const stale=published.replace(/name="mdwnfr-build" content="[^"]+"/,'name="mdwnfr-build" content="old-release"');
assert.notEqual(stale,published);
await fs.writeFile(fixture,'<!doctype html><title>Release test</title>');
await fs.writeFile(oldWorker,`
self.addEventListener('install',e=>e.waitUntil(self.skipWaiting()));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
 const p=new URL(e.request.url).pathname;
 if(e.request.mode==='navigate'&&p==='/')e.respondWith(Promise.resolve(new Response(${JSON.stringify(stale)},{headers:{'Content-Type':'text/html'}})));
 else if(p==='/app.js')e.respondWith(Promise.resolve(new Response('throw new Error("Stale app imported before update activated")',{headers:{'Content-Type':'application/javascript'}})));
});`);
try{
 for(const [name,type] of Object.entries({chromium,webkit})){
  if(!exercise(type))continue;
  const server=spawn('python3',['-m','http.server','8124','--bind','127.0.0.1','--directory',fileURLToPath(dist)],{stdio:'ignore'});
  let serving=false;
  for(let attempt=0;attempt<50;attempt++){
   try{serving=(await fetch(base+'/release-test.html')).ok;}catch{}
   if(serving)break;
   await new Promise(resolve=>setTimeout(resolve,100));
  }
  assert.ok(serving,'The isolated release-test server must start');
  const browser=await type.launch({headless:true});
  const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
  try{
   // A fresh visitor can receive old HTML while a newly installed worker
   // already owns the current app code. Boot must reload before importing JS.
   const fresh=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
   const first=await fresh.newPage();
   const freshErrors=[];
   first.on('pageerror',e=>freshErrors.push(e.message));
   let staleServed=false;
   await first.route(base+'/',async route=>{
    if(!staleServed){
     staleServed=true;
     await route.fulfill({status:200,contentType:'text/html',body:stale});
    }else await route.continue();
   });
   try{
    await first.goto(base+'/');
    await first.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,
      null,{timeout:180000});
    assert.ok(staleServed,'Test must first serve old HTML');
    assert.notEqual(await first.locator('meta[name="mdwnfr-build"]').getAttribute('content'),'old-release');
    assert.deepEqual(freshErrors,[],'First install must not combine old DOM and fresh JS');
    // Keep a pending spelling while another tab requests a new installation.
    await first.locator('#create-document').click();
    await first.locator('#keyboard-toggle').click();
    await first.locator('#keys button').first().click();
    const spelling=first.locator('#suggestions .user-choice');
    await spelling.waitFor({state:'visible'});
    const draft=await spelling.textContent();
    const second=await fresh.newPage();
    await second.goto(base+'/release-test.html');
    await second.evaluate(async()=>{
     const reg=await navigator.serviceWorker.register('/sw.js?next-release',{scope:'/'});
     const worker=reg.installing||reg.waiting;
     if(!worker)throw Error('Expected a staged release');
     await new Promise((resolve,reject)=>{
      function changed(){
       if(worker.state==='installed')resolve();
       if(['redundant','activating','activated'].includes(worker.state))reject(Error('Update did not wait'));
      }
      worker.addEventListener('statechange',changed);changed();
     });
    });
    assert.equal(await first.evaluate(()=>new URL(navigator.serviceWorker.controller.scriptURL).search),'');
    assert.equal(await spelling.textContent(),draft);
    await spelling.click();
    await first.waitForFunction(()=>document.querySelector('#wordcount').textContent==='1 word');
    await first.locator('#library').click();
    await first.locator('#library-screen').waitFor({state:'visible'});
   }finally{await fresh.close();}
   await page.goto(base+'/release-test.html');
   await page.evaluate(async()=>{
    await navigator.serviceWorker.register('/release-test-sw.js',{scope:'/'});
    await navigator.serviceWorker.ready;
    if(!navigator.serviceWorker.controller)await new Promise(resolve=>navigator.serviceWorker.addEventListener('controllerchange',resolve,{once:true}));
   });
   await page.goto(base+'/');
   await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
   assert.notEqual(await page.locator('meta[name="mdwnfr-build"]').getAttribute('content'),'old-release');
   try{
    await page.waitForFunction(()=>document.getElementById('offline-notice')?.hidden===true,
     null,{timeout:90000});
   }catch(error){
    console.error('RELEASE READINESS DIAGNOSTICS',JSON.stringify(await page.evaluate(async()=>({
     notice:document.getElementById('offline-notice')?.textContent,
     controller:navigator.serviceWorker.controller?.scriptURL,
     caches:await caches.keys()
    }))));
    throw error;
   }
   await page.locator('#create-document').click();
   await page.locator('#editor-screen').waitFor({state:'visible'});
   assert.equal(await page.locator('#papyrus-height').inputValue(),'300','The updated editor must expose the actual papyrus default');
    assert.equal(await page.locator('#font-size,#bold').count(),0);
   await page.locator('#library').click();
   await page.locator('#library-screen').waitFor({state:'visible'});
   // WebKit's emulated offline switch can fail a reload internally before its
   // service worker gets the request. Stop this test's own origin instead:
   // successful navigation now proves the installed cache can run unaided.
   const stopped=once(server,'exit');server.kill('SIGTERM');await stopped;
   await page.reload({waitUntil:'domcontentloaded'});
   await page.waitForFunction(()=>document.getElementById('offline-notice')?.hidden===true,
    null,{timeout:60000});
   try{
    await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
   }catch(error){
    console.error('OFFLINE RESTART DIAGNOSTICS',JSON.stringify({
     state:await page.locator('#state').textContent().catch(()=>null),
     libraryState:await page.locator('#library-state').textContent().catch(()=>null),
     libraryError:await page.locator('#library-error').textContent().catch(()=>null),
     pageErrors:errors
    }));
    throw error;
   }
   await page.locator('#create-document').click();
   await page.locator('#editor-screen').waitFor({state:'visible'});
   assert.equal(await page.locator('#papyrus-height').inputValue(),'300');
   await page.locator('#keyboard-toggle').click();
   await page.locator('#keys button').first().click();
   await page.waitForFunction(()=>document.querySelectorAll('#suggestions button').length>1,null,{timeout:90000});
   const glyphs=await page.locator('#suggestions button .facing-sequence').first().textContent();
   await page.locator('#suggestions button').first().click();
   await page.waitForFunction(()=>document.querySelector('#wordcount').textContent==='1 word');
   const title=await page.locator('#docname').inputValue();
   await page.locator('#library').click();
   const latest=page.locator('#doc-list .document-open').first();
   await latest.click();
   await page.locator('#editor-screen').waitFor({state:'visible'});
   assert.equal(await page.locator('#docname').inputValue(),title,'Recent must reopen the offline document');
   assert.equal(await page.locator('#wordcount').textContent(),'1 word');
   assert.equal(await page.locator('.paper .word').first().getAttribute('aria-label'),'Word '+glyphs);
   await page.locator('#format-toggle').click();
   await page.locator('#format-main').waitFor({state:'visible'});
   assert.deepEqual(errors,[]);
   console.log('PASS:',name,'stale installed release → atomic update → create → offline restart → create');
  }finally{await context.close();await browser.close();if(server.exitCode===null)server.kill('SIGTERM');}
 }
}finally{await fs.unlink(oldWorker).catch(()=>{});await fs.unlink(fixture).catch(()=>{});}
