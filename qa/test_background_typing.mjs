import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
import {exercise} from './engines.mjs';

// Hold only composition. Real edits and persistence must continue while the
// previous viewport remains usable, then deliver contiguous revision batches.
for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch();
 try{
  const page=await browser.newPage({viewport:{width:390,height:844},serviceWorkers:'block'});
  page.setDefaultTimeout(90000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
   const post=Worker.prototype.postMessage;
   window.batches=[];
   Worker.prototype.postMessage=function(message,...rest){
    if(message.method==='layout_sync'&&window.track){
     window.batches.push(message.payload.changes.length);
     if(window.batches.length===1){
      window.resumeLayout=()=>post.call(this,message,...rest);
      return;
     }
    }
    return post.call(this,message,...rest);
   };
  });
  await page.goto('http://127.0.0.1:8123/');
  await page.locator('#create-document').click({timeout:180000});
  await page.locator('.paper').waitFor();
  // At 300 mm and 200% the 26 columns span about 1,659 CSS pixels.
  // A phone shows just one section of this roll, even with overscan.
  assert.equal(await page.locator('#papyrus-height').inputValue(),'300');
  await page.evaluate(()=>{
   const zoom=document.querySelector('#zoom');
   zoom.value='2';zoom.dispatchEvent(new Event('change'));
  });
  await page.evaluate(()=>{
   const data=new DataTransfer();
   data.setData('text/plain',Array(1500).fill('𓅓').join(' '));
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.locator('.paper .word[data-index="0"]').waitFor();
  assert.ok(await page.locator('#canvas-area').evaluate(el=>el.scrollWidth>3*el.clientWidth));
  const visible=await page.locator('.paper .word').count();
  assert.ok(visible>0&&visible<1500,'Keep distant columns out of the DOM');
  // A repaint with unchanged zoom must retain the actual verified word nodes.
  await page.evaluate(()=>{
   window.firstWord=document.querySelector('.word[data-index="0"]');
   window.oldPaper=window.firstWord.closest('.paper');
   document.querySelector('#zoom').dispatchEvent(new Event('change'));
  });
  await page.waitForFunction(()=>!window.oldPaper.isConnected&&document.querySelector('.word[data-index="0"]'));
  assert.ok(await page.evaluate(()=>window.firstWord===document.querySelector('.word[data-index="0"]')));
  await page.locator('#canvas-area').evaluate(el=>{el.scrollLeft=0;});
  await page.locator('.paper .word[data-index="1499"]').waitFor();
  await page.locator('#keyboard-toggle').click();
  await page.locator('#word-suggestions-toggle').click();
  const timings=await page.evaluate(()=>{
   window.track=true;
   window.beforeTyping=document.querySelector('.paper');
   const key=document.querySelector('#keys .key'),samples=[];
   for(let i=0;i<30;i++){
    const start=performance.now();
    key.click();
    const choice=document.querySelector('#suggestions .user-choice');
    if(!choice||choice.querySelector('.facing-sequence').textContent!==key.querySelector('.key-glyph').textContent)
     throw Error('Expected synchronous spelling feedback');
    samples.push(performance.now()-start);
    choice.click();
   }
   return samples.sort((a,b)=>a-b);
  });
  await page.waitForFunction(()=>document.querySelector('#wordcount').textContent==='1530 words');
  assert.deepEqual(await page.evaluate(()=>window.batches),[1]);
  assert.ok(await page.evaluate(()=>window.beforeTyping.isConnected));
  await page.evaluate(()=>window.resumeLayout());
  await page.waitForFunction(()=>!window.beforeTyping.isConnected&&document.querySelector('.paper .word'));
  assert.deepEqual(await page.evaluate(()=>window.batches),[1,29]);
  // The edit itself must not send a writer at the RTL end back to the start.
  await page.locator('.paper .word[data-index="1529"]').waitFor();
  assert.ok(await page.locator('.paper .word').count()<1500);
  assert.deepEqual(errors,[]);
  console.log('PASS',engine.name(),{visible,signToDraftMedianMs:timings[14],signToDraftP95Ms:timings[28]});
 }finally{await browser.close();}
}
