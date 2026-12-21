import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
import {exercise} from './engines.mjs';

const wordCount=Number(process.env.MDWNFR_LARGE_WORDS||10000);
assert.ok(Number.isSafeInteger(wordCount)&&wordCount>=10000);

for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1024,height:768},serviceWorkers:'block'});
  page.setDefaultTimeout(120000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
   const Native=window.Worker;
   window.calls=[];
   new MutationObserver(()=>{
    const host=document.querySelector('.opening-view');
    if(!host||window.preview)return;
    window.preview={mode:host.dataset.mode,inert:host.inert,
      count:host.querySelectorAll('.word').length};
   }).observe(document,{childList:true,subtree:true});
   window.replies=[];
   window.Worker=class extends Native{
    constructor(...args){
     super(...args);
     this.addEventListener('message',({data})=>{
      if(data.sync_mode||data.detail_mode)window.replies.push(data.sync_mode||data.detail_mode);
     });
    }
    postMessage(message,...args){
     window.calls.push(message.method);
     if(window.rejectEdit&&message.method==='session_edit'){
      window.rejectEdit=false;
      queueMicrotask(()=>this.dispatchEvent(new MessageEvent('message',{
       data:{id:message.id,ok:false,error:'Rejected test spelling'}
      })));
      return;
     }
     if(window.pauseSection&&message.method==='session_section'){
      window.resumeSection=()=>super.postMessage(message,...args);
      return;
     }
     if(window.holdOpening&&['session_open','layout_open'].includes(message.method)){
      window[message.method]=()=>super.postMessage(message,...args);
      return;
     }
     super.postMessage(message,...args);
    }
   };
  });
  await page.goto('http://127.0.0.1:8123/');
  await page.waitForFunction(()=>!document.querySelector('#create-document').disabled);
  await page.evaluate(async(wordCount)=>{
   const {save}=await import('/storage.js');
   const items=Array.from({length:wordCount},(_,i)=>({
    type:'word',id:'w'+i,signs:['𓅓'],symbol_ids:['g'+i],color:'#192433',bold:false,lexicon_ref:null
   }));
   await save({schema:1,id:'long',revision:0,name:'Long roll',direction:'rtl',surface:'papyrus',
    font_size_pt:10,papyrus_height_mm:300,margins_mm:{top:18,bottom:18,left:18,right:18},items},null);
  },wordCount);
  await page.reload();
  const open=page.getByRole('button',{name:'Open Long roll',exact:true,disabled:false});
  await open.waitFor();
  assert.equal(await page.evaluate(()=>calls.includes('layout_open')||calls.includes('session_open')),false,
   'Library warmup must never open a document');
  for(const kind of ['first','reopen','restart']){
   await open.evaluate(button=>{window.preview=null;window.calls=[];window.replies=[];window.start=performance.now();button.click();});
   await page.waitForFunction(()=>document.querySelector('.paper .word[data-id="w0"]')&&
    document.querySelector('#canvas-loading').hidden&&!document.querySelector('.opening-view'));
   const result=await page.evaluate(async()=>{
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    return {ms:Math.round(performance.now()-window.start),visible:document.querySelectorAll('.paper .word').length,
     calls:window.calls,replies:window.replies,words:document.querySelector('#wordcount').textContent};
   });
   assert.equal(result.words,`${wordCount} words`);
   const preview=await page.evaluate(()=>window.preview);
   assert.ok(preview&&!preview.inert&&preview.count>0&&preview.count<wordCount,JSON.stringify(preview));
   assert.equal(preview.mode,kind==='first'?'prefix':'saved');
   assert.equal(await page.locator('.opening-view').count(),0);
   assert.ok(result.visible>0&&result.visible<wordCount);
   for(const method of ['session_open','layout_open']){
    assert.equal(result.calls.filter(call=>call===method).length,1);
   }
   assert.ok(result.calls.includes('layout_columns'));
   if(kind==='first'){
    assert.ok(result.replies.includes('full_open'));
    await page.waitForFunction(async()=>{
     const {readLayoutPart}=await import('/storage.js');
     const list=await (await import('/storage.js')).list();
     const map=await readLayoutPart('long','map');
     return map?.bytes>0&&list[0].layout_bytes>map.bytes;
    });
   }else{
    assert.ok(result.replies.includes('saved_layout'),JSON.stringify(result.replies));
    assert.ok(result.replies.includes('saved_drawing'),JSON.stringify(result.replies));
   }
   console.log(engine.name(),kind,`${wordCount} words to first viewport`,result.ms,'ms',result.visible,'mounted');
   await page.locator('#library').click();
   await open.waitFor();
   if(kind==='reopen'){await page.reload();await open.waitFor();}
  }
  // Hold both engines so even a fast runner must accept the first edit
  // before validation, and show its receipt before the full layout returns.
  await open.evaluate(button=>{
   window.calls=[];window.holdOpening=true;button.click();
  });
  await page.waitForFunction(()=>window.session_open&&window.layout_open&&
   document.querySelector('.opening-view .word[data-id="w0"]'));
  const first=page.locator('.opening-view .word[data-id="w0"]');
  await first.click();
  await page.locator('#word-action-edit').click();
  const key=page.locator('#keys .key').first();
  const signs='𓅓'+await key.locator('.key-glyph').textContent();
  await key.click();
  await page.locator('#suggestions .user-choice').click();
  const pending=first.locator('.opening-ink[data-edge="replace"]');
  assert.equal(await pending.isVisible(),true);
  assert.equal(await pending.textContent(),signs);
  assert.equal(await first.locator('.glyph-ink-svg').isVisible(),false);
  assert.equal(await page.evaluate(()=>window.calls.includes('session_edit')),false);
  assert.equal(await page.locator('.opening-view').getAttribute('data-revision'),'0');
  assert.equal(await page.evaluate(async()=>{
   const d=await (await import('/storage.js')).load('long');
   return d.items[0].signs.join('');
  }),'𓅓');
  // A rejected edit must restore the word and leave a retryable draft.
  await page.evaluate(()=>{window.rejectEdit=true;window.session_open()});
  await page.waitForFunction(()=>document.querySelector('#state').textContent.includes('Rejected test spelling'));
  assert.equal(await pending.count(),0);
  assert.equal(await first.locator('.glyph-ink-svg').isVisible(),true);
  assert.equal(await first.getAttribute('aria-label'),'Word 𓅓');
  const retry=page.locator('#suggestions .user-choice');
  assert.equal(await retry.locator('.facing-sequence').textContent(),signs);
  await page.evaluate(()=>{window.pauseSection=true});
  await retry.click();
  await page.waitForFunction(()=>!!window.resumeSection);
  assert.equal(await pending.textContent(),signs);
  await page.evaluate(()=>{window.pauseSection=false;window.resumeSection()});
  await page.waitForFunction(value=>document.querySelector(
   '.opening-view[data-revision="1"] .word[data-id="w0"]')?.getAttribute('aria-label')==='Word '+value,signs);
  assert.equal(await page.locator('.opening-ink').count(),0);
  assert.equal(await first.locator('.glyph-ink-svg').isVisible(),true);
  console.log(engine.name(),'PASS immediate pending ink, rejection rollback and retry through delayed section');
  await page.evaluate(()=>document.getElementById('undo').click());
  await page.waitForFunction(()=>document.querySelector(
   '.opening-view[data-revision="2"] .word[data-id="w0"]')?.getAttribute('aria-label')==='Word 𓅓');
  await page.evaluate(()=>document.getElementById('redo').click());
  await page.waitForFunction(()=>document.querySelector('.opening-view[data-revision="3"]')&&
   document.querySelector('#state').textContent.includes('Saved locally'));
  await page.evaluate(()=>{window.holdOpening=false;window.layout_open()});
  await page.waitForFunction(value=>!document.querySelector('.opening-view')&&
   document.querySelector('#pages .word[data-id="w0"]')?.getAttribute('aria-label')==='Word '+value,signs);
  await page.locator('#library').click();
  await open.waitFor();
  const stored=await page.evaluate(async()=>{
   const d=await (await import('/storage.js')).load('long');
   return [d.revision,d.items.length,d.items[0].signs.join(''),d.items.at(-1).id];
  });
  assert.deepEqual(stored,[3,wordCount,signs,'w'+(wordCount-1)]);
  await open.click();
  await page.waitForFunction(value=>document.querySelector('#pages .word[data-id="w0"]')?.getAttribute('aria-label')==='Word '+value,signs);
  console.log(engine.name(),'PASS edit during validation, undo/redo during layout, save and reopen');
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
}
