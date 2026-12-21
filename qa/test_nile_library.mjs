import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
import {exercise} from './engines.mjs';

for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1194,height:834},serviceWorkers:'block',hasTouch:true});
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.setDefaultTimeout(180000);
  const ready=()=>page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false);
  const count=n=>page.waitForFunction(n=>document.querySelectorAll('.document-card').length===n,n);
  await page.goto('http://127.0.0.1:8123/');
  await ready();
  await page.evaluate(async()=>{
   const {save,setPinned,markOpened}=await import('/storage.js');
   const names=['𓇋 𓀀 𓏛 𓂀 𓇳 𓋹 𓇋 𓇳','𓋹 𓈖𓈖','𓅓 𓇳','𓇳 𓏏','𓎟','𓅓 𓂀','𓏛'];
   for(const [index,name] of names.entries()){
    const id='doc'+index;
    const items=index===4?[{type:'word',id:'w0',signs:['𓆑'],symbol_ids:['g0'],color:'#192433',bold:false,lexicon_ref:null}]:[];
    await save({schema:1,id,revision:0,name,direction:'rtl',surface:'papyrus',font_size_pt:10,
     papyrus_height_mm:300,margins_mm:{top:18,bottom:18,left:18,right:18},items},null);
    if(index<2)await setPinned(id,true);
   }
   await markOpened('doc3');
  });
  await page.reload();
  await ready();
  await count(7);
  const root=page.locator('#doc-list');
  const docs=root.locator('.document-open');
  assert.equal(await root.getAttribute('data-view'),'grid');
  assert.equal(await root.locator('[data-pinned]').count(),2);
  const [first,second,third]=await Promise.all([0,1,2].map(i=>docs.nth(i).boundingBox()));
  assert(first.x>second.x&&first.y===second.y&&third.y>second.y&&first.x===third.x);
  await root.locator('.title-composed .hieroglyph-direction-layer[data-writing-direction=rtl]').first().waitFor({state:'attached'});
  const heights=await root.locator('.document-name').evaluateAll(names=>names.map(n=>Math.round(n.getBoundingClientRect().height)));
  assert.equal(new Set(heights).size,1,'Long and composed titles reserve the same row height');
  await page.selectOption('#library-sort','name');
  await page.waitForFunction(()=>Array.from(document.querySelectorAll('.library-section-heading')).at(-1)?.textContent==='Documents');
  assert.equal(await root.locator('[aria-current=true]').getAttribute('aria-label'),'Open 𓇳 𓏏');
  await root.evaluate(el=>{
   for(const [type,x] of [['touchstart',150],['touchmove',90],['touchend',0]]){
    const e=new Event(type,{bubbles:true,cancelable:true});
    Object.defineProperty(e,'touches',{value:x?[{clientX:5,clientY:10},{clientX:x,clientY:10}]:[]});
    el.dispatchEvent(e);
   }
  });
  assert.equal(await root.getAttribute('data-density'),'2');
  await page.reload();
  await ready();
  await count(7);
  assert.equal(await root.getAttribute('data-density'),'2');
  const query=page.locator('#library-query');
  for(const [key,expected] of [['𓆑','𓎟'],['𓈖𓈖','𓋹 𓈖𓈖']]){
   await page.click('#library-search');
   await page.locator('#library-keys .key').first().click();
   assert.equal(Array.from(await query.inputValue()).length,1);
   await page.click('#library-erase');
   assert.equal(await query.inputValue(),'');
   await query.fill(key);
   await page.click('#library-input-ok');
   await count(1);
   assert.equal(await docs.first().getAttribute('aria-label'),'Open '+expected);
   await page.click('#search-clear');
   await count(7);
  }
  await docs.first().click({button:'right'});
  await page.click('.document-menu:not([hidden]) .rename-action');
  await query.fill('𓂀 𓇳');
  await page.click('#library-input-ok');
  const renamed=page.getByRole('button',{name:'Open 𓂀 𓇳',exact:true});
  await renamed.waitFor();
  await renamed.evaluate(el=>{
   const e=new Event('touchstart',{bubbles:true,cancelable:true});
   Object.defineProperty(e,'touches',{value:[{clientX:100,clientY:100}]});
   el.dispatchEvent(e);
  });
  await page.locator('.document-card.held').waitFor();
  await renamed.evaluate(el=>{
   const box=document.getElementById('library-trash').getBoundingClientRect();
   const touches=[{clientX:box.x+box.width/2,clientY:box.y+box.height/2}];
   for(const type of ['touchmove','touchend']){
    const e=new Event(type,{bubbles:true,cancelable:true});
    Object.defineProperties(e,{touches:{value:type==='touchmove'?touches:[]},changedTouches:{value:touches}});
    el.dispatchEvent(e);
   }
  });
  await page.click('#dialog-cancel');
  assert.equal(await docs.count(),7);
  await page.setViewportSize({width:390,height:844});
  await page.waitForFunction(()=>document.querySelector('#doc-list').dataset.view==='list');
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);
  console.log('PASS Nile library: RTL, pins, recent, pinch, glyph keyboard, local search, rename, cancel drag to Trash, phone view');
 }finally{await browser.close();}
}
