// Usage: node tools/benchmark_editor.mjs [port ...] with dist served on loopback.
// Alternate versions to reduce drift. Each trial has an empty browser profile.
import {chromium} from 'playwright';
import assert from 'node:assert/strict';

const ports=process.argv.length>2?process.argv.slice(2):['8123'];
for(const port of ports)assert.ok(/^\d+$/.test(port));
const browser=await chromium.launch({args:['--enable-precise-memory-info']});
try{
 for(let trial=1;trial<=5;trial++)for(const port of ports){
  const page=await browser.newPage({viewport:{width:1024,height:768},serviceWorkers:'block'});
  try{
   page.setDefaultTimeout(30000);
   await page.addInitScript(()=>{
    const metrics=window.metrics={peakWindowHeap:0,workerBytes:0,saves:[]};
    const original=Worker.prototype.postMessage;
    Worker.prototype.postMessage=function(message,...args){
     metrics.workerBytes+=new TextEncoder().encode(JSON.stringify(message)).length;
     return original.call(this,message,...args);
    };
    setInterval(()=>{metrics.peakWindowHeap=Math.max(metrics.peakWindowHeap,performance.memory.usedJSHeapSize);},100);
    const transaction=IDBDatabase.prototype.transaction;
    IDBDatabase.prototype.transaction=function(...args){
     const tx=transaction.apply(this,args);
     if(tx.mode==='readwrite'&&tx.objectStoreNames.contains('documents')){
      const start=performance.now();
      tx.addEventListener('complete',()=>metrics.saves.push(performance.now()-start));
     }
     return tx;
    };
   });
   await page.goto('http://127.0.0.1:'+port+'/');
   await page.waitForFunction(()=>document.querySelector('#create-document')?.disabled===false);
   const coldMs=await page.evaluate(()=>performance.now());
   const build=await page.locator('meta[name="mdwnfr-build"]').getAttribute('content');
   for(let repeat=1;repeat<=6;repeat++){
    await page.locator('#create-document').click();
    await page.locator('.paper').first().waitFor();
    await page.locator('#canvas-loading').waitFor({state:'hidden'});
    const paste=async(n,total)=>{
     await page.evaluate(count=>{
      const data=new DataTransfer();
      data.setData('text/plain',Array(count).fill('𓅓').join(' '));
      window.metrics.saves=[];window.metrics.workerBytes=0;
      window.start=performance.now();
      document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
     },n);
     await page.waitForFunction(expected=>parseInt(document.querySelector('#wordcount').textContent)===expected&&
      document.querySelectorAll('.paper .word').length>=(expected===1?1:2),total);
     const paintMs=await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>
      requestAnimationFrame(()=>resolve(performance.now()-window.start)))));
     await page.waitForFunction(()=>window.metrics.saves.length>0);
     const {workerBytes,saves}=await page.evaluate(()=>window.metrics);
     return {paintMs,workerBytes,saveMs:saves.at(-1)};
    };
    const edit=await paste(1,1);
    const bulk=await paste(500,501);
    await page.locator('#library').click();
    await page.locator('#create-document').click();
    await page.locator('#format-toggle').click();
    await page.locator('#insert-clipart').click();
    await page.locator('#artwork-grid [aria-label="Preview Amun"]').click();
    await page.locator('#insert-sheet-confirm').click();
    await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
    await page.locator('.paper .clipart-object').waitFor();
    if(!await page.locator('.paper .clipart-object.selected').count())
     await page.locator('.paper .clipart-object').press('Space');
    if(!await page.locator('#format-panel').isVisible())await page.locator('#format-toggle').click();
    await page.locator('#figure-units').waitFor();
    await page.locator('#figure-units').selectOption('6');
    await page.waitForFunction(()=>!document.querySelector('#figure-placement').disabled);
    const prior=await page.locator('#revision').textContent();
    await page.locator('#figure-placement').selectOption('platform');
    await page.waitForFunction(old=>document.querySelector('#revision').textContent!==old,prior);
    await page.locator('#adjust-document').evaluate(el=>{window.start=performance.now();el.click();});
    await page.locator('#composition-result').filter({hasText:'Figures adjusted (1)'}).waitFor();
    const adjustMs=await page.evaluate(()=>performance.now()-window.start);
    const peakWindowHeap=await page.evaluate(()=>window.metrics.peakWindowHeap);
    console.log(JSON.stringify({build,trial,repeat,port,coldMs,edit,bulk,adjustMs,peakWindowHeap}));
    await page.locator('#library').click();
   }
  }finally{await page.context().close();}
 }
}finally{await browser.close();}
