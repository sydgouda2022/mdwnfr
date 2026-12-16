// Run against two trusted local build directories. No production services or
// existing browser profiles participate in this rehearsal.
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {extname,join} from 'node:path';
import {chromium,webkit} from 'playwright';

const [, ,previous,current]=process.argv;
assert.ok(previous&&current,'Pass the previous and candidate dist directories');
const types={'.html':'text/html','.css':'text/css','.js':'text/javascript','.mjs':'text/javascript',
 '.json':'application/json','.wasm':'application/wasm','.woff2':'font/woff2','.svg':'image/svg+xml',
 '.webmanifest':'application/manifest+json','.png':'image/png'};
const builds=await Promise.all([previous,current].map(async root=>{
 const index=await readFile(join(root,'index.html'),'utf8');
 const id=index.match(/name="mdwnfr-build" content="([a-f0-9]{16})"/)?.[1];
 assert.ok(id);
 return {root,id};
}));
assert.notEqual(builds[0].id,builds[1].id);
let release;
const server=createServer(async(req,res)=>{
 const url=new URL(req.url,'http://localhost');
 const path=url.pathname==='/'?'/index.html':url.pathname;
 try{
  const data=await readFile(join(release.root,path));
  res.writeHead(200,{'Content-Type':types[extname(path)]||'application/octet-stream','Cache-Control':'no-store'});
  res.end(data);
 }catch{res.writeHead(404);res.end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const origin='http://127.0.0.1:'+server.address().port;
try{
 for(const engine of [chromium,webkit]){
  const browser=await engine.launch();
  try{
   const context=await browser.newContext();
   let page;
   for(const [step,build] of [builds[0],builds[1],builds[0]].entries()){
    release=build;
    if(page){
     await page.evaluate(async()=>{
      const registration=await navigator.serviceWorker.getRegistration();
      await registration.update();
     });
     await page.waitForFunction(async()=>{
      const registration=await navigator.serviceWorker.getRegistration();
      return !!registration.waiting||registration.active!==window.originalWorker;
     },null,{timeout:90000});
     await page.close();
     // The last controlled page can close before its worker is released.
     await new Promise(resolve=>setTimeout(resolve,1500));
    }
    page=await context.newPage();
    page.setDefaultTimeout(120000);
    await page.goto(origin);
    await page.waitForFunction(()=>document.querySelector('#create-document')?.disabled===false&&
     document.querySelector('#offline-notice')?.hidden===true);
    console.log(engine.name(),await page.evaluate(async()=>{
     const r=await navigator.serviceWorker.getRegistration();
     return {active:r.active?.state,waiting:r.waiting?.state,caches:await caches.keys()};
    }));
    assert.equal(await page.locator('meta[name="mdwnfr-build"]').getAttribute('content'),build.id);
    await page.evaluate(()=>{window.originalWorker=navigator.serviceWorker.controller;});
    await page.locator(step?'#doc-list .document-open':'#create-document').click();
    await page.locator('.paper').first().waitFor();
    await page.locator('#canvas-loading').waitFor({state:'hidden'});
    assert.equal(parseInt(await page.locator('#wordcount').textContent()),step);
    await page.locator('#keyboard-toggle').click();
    await page.locator('#keys button').first().click();
    await page.locator('#suggestions .user-choice').click();
    await page.waitForFunction(n=>parseInt(document.querySelector('#wordcount').textContent)===n,step+1);
    await page.locator('#library').click();
    await page.locator('#doc-list .document-open').waitFor();
    console.log(engine.name(),build.id,'saved',step+1,'words');
   }
  }finally{await browser.close();}
 }
}finally{server.close();}
