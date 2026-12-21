import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';

// Hold the first edit before it reaches the real Python worker. No timing
// assumptions about the host CPU, worker startup, layout or IndexedDB.
for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true,args:engine===chromium?['--disable-dev-shm-usage']:[]});
 try{
  const page=await browser.newPage({viewport:{width:1024,height:768},hasTouch:true,serviceWorkers:'block'});
  page.setDefaultTimeout(90000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>{
   const send=Worker.prototype.postMessage;
   Worker.prototype.postMessage=function(message,...rest){
    if(message.method==='session_edit'&&window.holdNext){
     window.holdNext=false;
     window.releaseEdit=(reject=false)=>{
      window.releaseEdit=null;
      if(reject)this.dispatchEvent(new MessageEvent('message',{data:{id:message.id,ok:false,error:'Test rejection'}}));
      else send.call(this,message,...rest);
     };
     return;
    }
    return send.call(this,message,...rest);
   };
  });
  await page.goto('http://127.0.0.1:8123/',{waitUntil:'domcontentloaded'});
  const ui=selector=>page.locator(selector);
  await page.waitForFunction(()=>document.querySelector('#create-document')?.disabled===false,null,{timeout:180000});
  for(const surface of ['document','register','cartouche','table']){
   await ui('#create-document').click();
   await ui('#editor-screen').waitFor({state:'visible'});
   if(surface==='document'){
    await ui('#keyboard-toggle').click();
    await ui('#word-suggestions-toggle').click();
   }else{
    await ui('#format-toggle').click();
    await ui('#insert-'+surface).click();
    if(surface==='register'){
     await ui('.register-object').press('Enter');
     await ui('#format-toggle').click();
     const details=ui('#format-panel details.technical-controls');
     if(!await details.evaluate(node=>node.open))await details.locator(':scope > summary').click();
     await ui('#register-edit-content').click();
     await ui('#local-write').click();
    }else if(surface==='cartouche')await ui('.cartouche-object').tap();
    else{
     await ui('.size-grid [data-row="2"][data-column="2"]').click();
     await ui('#insert-sheet-confirm').click();
     await ui('.table-cell-view[data-row="0"][data-column="0"]').tap();
    }
   }
   await ui('#keyboard-panel').waitFor({state:'visible'});
   const draft=ui('#suggestions .user-choice .facing-sequence');
   const keys=ui('#keys .key');
   const signs=await keys.locator('.key-glyph').evaluateAll(nodes=>nodes.slice(0,3).map(n=>n.textContent));
   const submit=async i=>{await keys.nth(i).click();await ui('#suggestions .user-choice').click();};
   if(surface==='document'){
    await page.evaluate(()=>{window.holdNext=true;});
    await submit(0);
    await page.evaluate(()=>window.releaseEdit(true));
    await draft.waitFor();
    assert.equal(await draft.textContent(),signs[0]);
    await ui('#backspace').click();
   }
   await page.evaluate(()=>{window.holdNext=true;});
   await submit(0);
   await submit(1);
   await keys.nth(2).click();await keys.nth(0).click();await ui('#backspace').click();
   assert.equal(await draft.textContent(),signs[2]);
   if(surface==='table'){
    await ui('.table-cell-view[data-row="0"][data-column="1"]').tap();
    await submit(0);
    await ui('.table-cell-view[data-row="0"][data-column="0"]').tap();
    await submit(2);
    await ui('.table-cell-view[data-row="0"][data-column="1"]').tap();
    await keys.nth(2).click();
   }
   const count=surface==='table'?4:2;
   await page.evaluate(()=>window.releaseEdit());
   await page.waitForFunction(n=>document.querySelector('#wordcount').textContent===n+' words',count);
   assert.equal(await draft.textContent(),signs[2],surface+' must retain the next spelling');
   await page.evaluate(()=>{window.holdNext=true;});
   await ui('#suggestions .user-choice').click();
   await ui('#library').click();
   await page.evaluate(()=>window.releaseEdit());
   await ui('#library-screen').waitFor({state:'visible'});
   await ui('#doc-list .document-open').first().click();
   await ui('#editor-screen').waitFor({state:'visible'});
   assert.equal(await ui('#wordcount').textContent(),(count+1)+' words');
   const items=await page.evaluate(()=>new Promise((resolve,reject)=>{
    const open=indexedDB.open('mdwnfr-documents');
    open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
     const db=open.result,request=db.transaction('documents').objectStore('documents').getAll();
     request.onsuccess=()=>{resolve(request.result.find(d=>d.name===document.querySelector('#docname').value).items);db.close();};
     request.onerror=()=>reject(request.error);
    };
   }));
   const spellings=words=>words.map(word=>word.signs.join(''));
   if(surface==='table'){
    const [first,second]=items[0].rows[0];
    assert.deepEqual(spellings(first.items),signs);
    assert.deepEqual(spellings(second.items),[signs[0],signs[2]]);
   }else assert.deepEqual(spellings(surface==='document'?items:items[0].items),signs,surface);
   if(surface==='document'){
    // Converting the edited word to a cartouche removes its original root ID.
    // Its receipt must not discard or misplace the next pending spelling.
    await ui('.word[data-index="0"]').press('Enter');
    await ui('#backspace').click();
    await ui('#word-suggestions-toggle').click();
    await keys.filter({hasText:'𓇋'}).first().click();
    await ui('[data-tab="bilaterals"]').click();
    await keys.filter({hasText:'𓏠'}).first().click();
    await page.evaluate(()=>{window.holdNext=true;});
    await ui('#suggestions button[aria-label^="Tutankhamun"]').first().click();
    await ui('[data-tab="unilaterals"]').click();
    await ui('#word-suggestions-toggle').click();
    await keys.first().click();
    await page.evaluate(()=>window.releaseEdit());
    await ui('.cartouche-object').waitFor();
    assert.equal(await draft.textContent(),signs[0]);
    await ui('#suggestions .user-choice').click();
    await page.waitForFunction(()=>document.querySelector('#wordcount').textContent==='4 words');
    await ui('.word[data-index="1"][aria-label="Word '+signs[0]+'"]').waitFor();
   }
   await ui('#library').click();
   await ui('#library-screen').waitFor({state:'visible'});
  }
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
}
