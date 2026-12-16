import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
for(const [name,engine,width,height] of [['chromium',chromium,390,844],['webkit',webkit,1024,768]]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true});
 try{
  const context=await browser.newContext({viewport:{width,height},hasTouch:true,serviceWorkers:'block'});
  const page=await context.newPage();
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(45000);
  async function openFormat(){
   const panel=page.locator('#format-panel');
   if(!await panel.isVisible())await page.locator('#format-toggle').click();
   await panel.waitFor({state:'visible'});
  }
  async function openGeometry(){
   await openFormat();
   const details=page.locator('#format-panel details.technical-controls');
   if(!await details.evaluate(node=>node.open))await details.locator(':scope > summary').click();
   await details.locator('#register-edit-content').waitFor({state:'visible'});
  }
  await page.goto('http://127.0.0.1:8123/',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
  await page.locator('#create-document').click();
  await page.locator('#editor-screen').waitFor({state:'visible'});
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓅓𓏏 𓈖');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(()=>document.querySelectorAll('.word').length===2,null,{timeout:90000});
  const ids=await page.locator('.word').evaluateAll(nodes=>nodes.map(n=>n.dataset.id));
  // Insert an empty level at a selected word, then undo without changing text.
  await page.locator('.word[data-id="'+ids[1]+'"]').press('Space');
  await openFormat();
  await page.locator('#insert-register').click();
  await page.locator('.register-object').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),0);
  assert.equal(await page.locator('.word').count(),2);
  const levelId=await page.locator('.register-object').getAttribute('data-id');
  // Immediately paste without entering a technical inspector or keyboard.
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓅓 𓈖');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===2,null,{timeout:90000});
  assert.equal(await page.locator('.word').count(),2);
  assert.equal(await page.locator('.register-object').getAttribute('data-id'),levelId);
  await openFormat();
  await page.locator('#undo').click();
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===0,null,{timeout:90000});
  assert.equal(await page.locator('.register-object').getAttribute('data-id'),levelId);
  await page.locator('#redo').click();
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===2,null,{timeout:90000});
  await page.locator('#undo').click();
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===0,null,{timeout:90000});
  await page.locator('#undo').click();
  await page.locator('.register-object').waitFor({state:'detached',timeout:90000});
  await page.locator('#wordcount').click();
  await page.evaluate(()=>document.dispatchEvent(new KeyboardEvent('keydown',{code:'KeyA',key:'a',ctrlKey:true,bubbles:true,cancelable:true})));
  await openGeometry();
  await page.locator('#register-wrap').click();
  await page.locator('.register-object').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),2);
  assert.equal(await page.locator('#wordcount').textContent(),'2 words');
  const restored=await page.locator('.register-word').evaluateAll(nodes=>nodes.map(n=>n.dataset.childId));
  assert.deepEqual([...restored].sort(),[...ids].sort());
  await openFormat();
  await page.locator('#undo').click();
  await page.waitForFunction(()=>document.querySelectorAll('.word').length===2,null,{timeout:90000});
  assert.equal(await page.locator('.register-object').count(),0);
  await page.locator('#redo').click();
  await page.locator('.register-object').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),2);
  await page.locator('.register-object').press('Enter');
  await page.locator('.register-object.selected').waitFor({state:'visible'});
  await openGeometry();
  await page.locator('#register-edit-content').click();
  await page.locator('#local-register-editor').waitFor({state:'visible'});
  await page.locator('#local-object').selectOption(ids[0]);
  assert.equal(await page.locator('#local-ink,#local-save-word,#local-art-flip,#local-save-art').count(),0);
  assert.equal(await page.locator('#register-height,#register-width,#register-update').count(),0);
  await page.locator('#color-red').click();
  const child=page.locator('.register-word[data-child-id="'+ids[0]+'"]');
  await child.locator('svg text[fill="#ac2533"]').first().waitFor({state:'attached',timeout:90000});
  await openFormat();
  await page.locator('#undo').click();
  await page.waitForFunction(id=>document.querySelector('.register-word[data-child-id="'+id+'"] svg text')?.getAttribute('fill')==='#192433',ids[0],{timeout:90000});
  await page.locator('#redo').click();
  await child.locator('svg text[fill="#ac2533"]').first().waitFor({state:'attached',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),2);
  await openGeometry();
  if(!await page.locator('#local-register-editor').isVisible()){
   if(!await page.locator('.register-object.selected').count()){
    await page.locator('.register-object').press('Enter');
    await openGeometry();
   }
   await page.locator('#register-edit-content').click();
  }
  const png=await page.evaluate(()=>{
   const canvas=document.createElement('canvas');canvas.width=32;canvas.height=32;
   const ctx=canvas.getContext('2d');ctx.fillStyle='#4686aa';ctx.fillRect(0,0,32,32);
   return canvas.toDataURL('image/png').split(',')[1];
  });
  assert.equal(await page.locator('#local-new-art-width').count(),0);
  await page.locator('#local-image-file').setInputFiles({name:'diagram.png',mimeType:'image/png',buffer:Buffer.from(png,'base64')});
  const localChoice=page.locator('#local-object option').filter({hasText:'diagram.png'});
  await localChoice.waitFor({state:'attached',timeout:90000});
  const imageId=await localChoice.getAttribute('value');
  const image=page.locator('[data-child-id="'+imageId+'"]');
  await image.locator('img').waitFor({state:'visible',timeout:90000});
  assert.match(await image.locator('img').getAttribute('src'),/^data:image\/png;base64,/);
  const beforeWidth=await image.evaluate(node=>parseFloat(node.style.width));
  await openGeometry();
  await page.locator('#local-object').selectOption(imageId);
  assert.equal(await page.locator('#stage-role,#stage-save-adjust,#local-link-resolve').count(),0);
  assert.equal(await page.locator('#local-art-width').count(),0);
  // Independent local image: close Format and resize on the papyrus before linking.
  await page.locator('#wordcount').click();
  const independentResize=page.locator('#linked-resize-handle');
  await independentResize.waitFor({state:'visible',timeout:90000});
  const ir=await independentResize.boundingBox(), ii=await image.boundingBox();
  await page.mouse.move(ir.x+22,ir.y+22);await page.mouse.down();
  await page.mouse.move(ir.x+22+Math.max(7,Math.round(ii.width*.5)),ir.y+22,{steps:6});await page.mouse.up();
  await page.waitForFunction(({imageId,beforeWidth})=>{
   const node=document.querySelector('[data-child-id="'+imageId+'"]');
   return node&&parseFloat(node.style.width)>beforeWidth+1;
  },{imageId,beforeWidth},{timeout:90000});
  const adjustedWidth=await image.evaluate(node=>parseFloat(node.style.width));
  await openFormat();
  await page.locator('#undo').click();
  await page.waitForFunction(({imageId,beforeWidth})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+imageId+'"]')?.style.width)-beforeWidth)<.01,{imageId,beforeWidth},{timeout:90000});
  await page.locator('#redo').click();
  await page.waitForFunction(({imageId,adjustedWidth})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+imageId+'"]')?.style.width)-adjustedWidth)<.01,{imageId,adjustedWidth},{timeout:90000});
  assert.equal(await page.locator('#stage-role').count(),0);
  assert.equal(await page.locator('.register-object').count(),1);
  assert.equal(await page.locator('.register-word').count(),2);
  // Select two contiguous local words visually (Shift-click) and create
  // deferred links together through the ordinary context menu.
  await openGeometry();
  await page.locator('#local-object').selectOption(ids[0]);
  await page.locator('#wordcount').click();
  const second=page.locator('.register-word[data-child-id="'+ids[1]+'"]');
  await second.scrollIntoViewIfNeeded();
  const sb=await second.boundingBox();
  await second.click({modifiers:['Shift']});
  await page.waitForFunction(()=>document.querySelectorAll('.register-word.local-selected').length===2,null,{timeout:90000});
  assert.equal(await page.locator('.local-range-handle').count(),2);
  await page.keyboard.press('Shift+F10');
  await page.locator('#link-selection').click();
  await image.scrollIntoViewIfNeeded();
  const groupRevision=await page.locator('#revision').textContent();
  await image.tap();
  await page.waitForFunction(before=>document.querySelector('#revision').textContent!==before,groupRevision,{timeout:90000});
  await page.waitForFunction(()=>!document.querySelector('#pages').classList.contains('choosing-link-target'));
  await openGeometry();
  await page.waitForFunction(()=>!document.querySelector('#local-link-remove').disabled);
  assert.equal(await page.locator('.register-word.local-selected').count(),2);
  const kindRevision=await page.locator('#revision').textContent();
  await page.locator('#relation-kind').selectOption('speech');
  await page.waitForFunction(before=>document.querySelector('#revision').textContent!==before,kindRevision,{timeout:90000});
  assert.equal(await page.locator('#relation-kind').inputValue(),'speech');
  // Selecting the current target is a genuine no-op.
  const beforeRetarget=await page.locator('#revision').textContent();
  await page.locator('#relation-retarget').click();
  await image.tap();
  await page.waitForFunction(()=>!document.querySelector('#pages').classList.contains('choosing-link-target'));
  assert.equal(await page.locator('#revision').textContent(),beforeRetarget);
  await openGeometry();
  const sharedUnlink=page.locator('#relation-unlink');
  await sharedUnlink.scrollIntoViewIfNeeded();
  // A movable floating launcher must not obscure an active inspector.
  assert.equal(await sharedUnlink.evaluate(button=>{
   const b=button.getBoundingClientRect();
   return button.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
  }),true,'Format controls must receive taps in front of the keyboard launcher');
  await sharedUnlink.click();
  await page.waitForFunction(()=>document.querySelector('#local-link-remove').disabled);
  // Local clipboard replacement uses the same scoped transaction and
  // must not modify the outer register or reuse copied identities.
  await page.locator('#local-object').selectOption('');
  await page.locator('#wordcount').click();
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓅓 𓈖');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===4,null,{timeout:90000});
  const pastedIds=await page.locator('.register-word').evaluateAll(nodes=>nodes.map(n=>n.dataset.childId));
  assert.equal(new Set(pastedIds).size,4);
  await openFormat();
  await page.locator('#undo').click();
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===2,null,{timeout:90000});
  assert.equal(await page.locator('.register-object').count(),1);
  // Link an existing local word to the embedded image, then move it using
  // the same on-canvas grip without switching to root document geometry.
  await openGeometry();
  await page.locator('#local-object').selectOption(ids[0]);
  const beforeLink=await child.evaluate(n=>({x:n.style.left,y:n.style.top}));
  await page.locator('#local-link-pick').click();
  // Wait for the actual canonical receipt, not merely disappearance of
  // the picking overlay (which could otherwise mean a canceled pick).
  await image.scrollIntoViewIfNeeded();
  const beforeRevision=await page.locator('#revision').textContent();
  await image.tap();
  try{
   await page.waitForFunction(before=>document.querySelector('#revision').textContent!==before,beforeRevision,{timeout:30000});
  }catch(error){
   console.log('LOCAL_LINK_DIAGNOSTICS',await page.evaluate(()=>({
    status:document.querySelector('#state')?.textContent,
    revision:document.querySelector('#revision')?.textContent,
    mode:document.querySelector('#pages')?.className,
    local:document.querySelector('#local-object')?.value,
    targets:document.querySelectorAll('.visual-link-target').length
   })));
   throw error;
  }
  await page.waitForFunction(()=>!document.querySelector('#pages').classList.contains('choosing-link-target'));
  await openGeometry();
  await page.waitForFunction(()=>document.querySelector('#local-link-remove').disabled===false,null,{timeout:90000});
  assert.deepEqual(await child.evaluate(n=>({x:n.style.left,y:n.style.top})),beforeLink);
  assert.equal(await page.locator('#local-link-place').isDisabled(),true);
  await page.locator('#adjust-document').click();
  // Adjust keeps Format open for continuing local edits. Wait for its
  // canonical receipt through the pending relation's enabled Place action.
  await openGeometry();
  await page.locator('#local-register-editor').waitFor({state:'visible'});
  await page.waitForFunction(()=>document.querySelector('#local-link-place').disabled===false,null,{timeout:90000});
  // Exercise the shared visual placement control instead of writing
  // numeric anchors through the old local inspector.
  await page.locator('#local-object').selectOption(ids[0]);
  await page.locator('#relation-place').click();
  await page.locator('#format-panel').waitFor({state:'hidden'});
  await image.scrollIntoViewIfNeeded();
  const placeBox=await image.boundingBox();
  await page.touchscreen.tap(placeBox.x+placeBox.width*.2,placeBox.y+placeBox.height*.2);
  const waitLocalAnchor=async(x,y)=>page.waitForFunction(({imageId,wordId,x,y})=>{
   const a=document.querySelector('[data-child-id="'+imageId+'"]'),b=document.querySelector('[data-child-id="'+wordId+'"]');
   return a&&b&&Math.abs((parseFloat(b.style.left)-parseFloat(a.style.left))/parseFloat(a.style.width)-x)<.04&&
    Math.abs((parseFloat(b.style.top)-parseFloat(a.style.top))/parseFloat(a.style.height)-y)<.04;
  },{imageId,wordId:ids[0],x,y},{timeout:90000});
  await waitLocalAnchor(.2,.2);
  const grip=page.locator('#linked-move-handle');
  try{await grip.waitFor({state:'visible'});}catch(error){
   console.error('LOCAL HANDLE',await page.evaluate(()=>({
    keyboard:!document.getElementById('keyboard-panel').hidden,format:!document.getElementById('format-panel').hidden,
    local:!document.getElementById('local-register-editor').hidden,item:document.getElementById('local-object').value,
    selected:[...document.querySelectorAll('.local-selected')].map(node=>({id:node.dataset.childId,box:node.getBoundingClientRect().toJSON()})),
    canvas:document.getElementById('canvas-area').getBoundingClientRect().toJSON(),state:document.getElementById('state').textContent
   })));
   await page.screenshot({path:'/tmp/mdwnfr-local-handle-failure.png'});throw error;
  }
  const g=await grip.boundingBox(),owner=await image.boundingBox();
  // Touch-compatible target, real pointer drag. Account for integer pixels.
  const dx=Math.round(owner.width*.5),dy=Math.round(owner.height*.5);
  await page.mouse.move(g.x+22,g.y+22);await page.mouse.down();
  await page.mouse.move(g.x+22+dx,g.y+22+dy,{steps:6});await page.mouse.up();
  await waitLocalAnchor(.2+dx/owner.width,.2+dy/owner.height);
  await openGeometry();await page.locator('#undo').click();await waitLocalAnchor(.2,.2);
  await page.locator('#redo').click();await waitLocalAnchor(.2+dx/owner.width,.2+dy/owner.height);
  await openGeometry();
  await page.locator('#local-object').selectOption(imageId);
  await page.locator('#wordcount').click();
  const resize=page.locator('#linked-resize-handle');
  await resize.waitFor({state:'visible',timeout:90000});
  const rb=await resize.boundingBox(),ib=await image.boundingBox();
  const oldWidth=await image.evaluate(n=>parseFloat(n.style.width));
  await page.mouse.move(rb.x+22,rb.y+22);await page.mouse.down();
  await page.mouse.move(rb.x+22+Math.max(7,Math.round(ib.width*.3)),rb.y+22,{steps:6});await page.mouse.up();
  await page.waitForFunction(({imageId,oldWidth})=>parseFloat(document.querySelector('[data-child-id="'+imageId+'"]')?.style.width)>oldWidth+1,{imageId,oldWidth},{timeout:90000});
  await waitLocalAnchor(.2+dx/owner.width,.2+dy/owner.height);
  await openGeometry();await page.locator('#undo').click();
  await page.waitForFunction(({imageId,oldWidth})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+imageId+'"]')?.style.width)-oldWidth)<.01,{imageId,oldWidth},{timeout:90000});
  await waitLocalAnchor(.2+dx/owner.width,.2+dy/owner.height);
  assert.deepEqual(errors,[]);
  // The active register uses the same direct-mode composer and commit path.
  await openGeometry();
  await page.locator('#local-write').click();
  await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await page.locator('#word-suggestions-toggle').click();
  const key=page.locator('#keys .key').first(),typed=await key.locator('.key-glyph').textContent();
  await key.click();await key.click();
  const raw=page.locator('#suggestions button');
  assert.equal(await raw.count(),1);
  assert.equal(await raw.locator('.facing-sequence').textContent(),typed.repeat(2));
  await raw.click();
  await page.waitForFunction(()=>document.querySelectorAll('.register-word').length===3,null,{timeout:90000});
  assert.equal(await page.locator('#word-suggestions-toggle').getAttribute('aria-pressed'),'false');
  // Nested registers use independent physical axes and retain their IDs.
  await openGeometry();
  if(!await page.locator('#local-register-editor').isVisible()){
   await page.locator('.register-object').first().press('Enter');
   await openGeometry();
   await page.locator('#register-edit-content').click();
  }
  assert.equal(await page.locator('#local-new-height').count(),0);
  assert.equal(await page.locator('#local-create-register').count(),0);
  await page.locator('#insert-register').click();
  const nested=page.locator('.register-object[data-child-id]');
  await nested.waitFor({state:'visible',timeout:90000});
  const nestedId=await nested.getAttribute('data-child-id');
  // Paste into the newly selected child, not its parent register.
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓅓');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await nested.locator('.register-word').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),4);
  await openGeometry();
  await page.locator('#undo').click();
  await nested.locator('.register-word').waitFor({state:'detached',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),3);
  await page.locator('#local-up').click();
  await openGeometry();
  await page.locator('#local-object').selectOption(nestedId);
  await page.locator('#wordcount').click();
  const nr=page.locator('#linked-resize-handle');
  await nr.waitFor({state:'visible',timeout:90000});
  const sizeBefore=await nested.evaluate(n=>({w:parseFloat(n.style.width),h:parseFloat(n.style.height)}));
  const gripBox=await nr.boundingBox(),childBox=await nested.boundingBox();
  await page.mouse.move(gripBox.x+22,gripBox.y+22);await page.mouse.down();
  await page.mouse.move(gripBox.x+22,gripBox.y+22+Math.max(8,Math.round(childBox.height*.25)),{steps:6});await page.mouse.up();
  await page.waitForFunction(({nestedId,sizeBefore})=>{
   const n=document.querySelector('[data-child-id="'+nestedId+'"]');
   return n&&parseFloat(n.style.height)>sizeBefore.h+1&&Math.abs(parseFloat(n.style.width)-sizeBefore.w)<.01;
  },{nestedId,sizeBefore},{timeout:90000});
  const heightAfter=await nested.evaluate(n=>parseFloat(n.style.height));
  await openFormat();await page.locator('#undo').click();
  await page.waitForFunction(({nestedId,sizeBefore})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+nestedId+'"]')?.style.height)-sizeBefore.h)<.01,{nestedId,sizeBefore},{timeout:90000});
  await page.locator('#redo').click();
  await page.waitForFunction(({nestedId,heightAfter})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+nestedId+'"]')?.style.height)-heightAfter)<.01,{nestedId,heightAfter},{timeout:90000});
  assert.deepEqual(errors,[]);
  // Move the independent nested register down, preserving size and x.
  await page.locator('#local-object').selectOption(nestedId);
  await page.locator('#wordcount').click();
  const nm=page.locator('#linked-move-handle');
  await nm.waitFor({state:'visible',timeout:90000});
  const positionBefore=await nested.evaluate(n=>({x:parseFloat(n.style.left),y:parseFloat(n.style.top),w:parseFloat(n.style.width),h:parseFloat(n.style.height)}));
  const mb=await nm.boundingBox(),nb=await nested.boundingBox();
  await page.mouse.move(mb.x+22,mb.y+22);await page.mouse.down();
  await page.mouse.move(mb.x+22,mb.y+22+Math.max(8,Math.round(nb.height*.25)),{steps:6});await page.mouse.up();
  await page.waitForFunction(({nestedId,positionBefore})=>{
   const n=document.querySelector('[data-child-id="'+nestedId+'"]');
   return n&&parseFloat(n.style.top)>positionBefore.y+1&&Math.abs(parseFloat(n.style.height)-positionBefore.h)<.01&&Math.abs(parseFloat(n.style.width)-positionBefore.w)<.01;
  },{nestedId,positionBefore},{timeout:90000});
  const positionAfter=await nested.evaluate(n=>parseFloat(n.style.top));
  await openFormat();await page.locator('#undo').click();
  await page.waitForFunction(({nestedId,positionBefore})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+nestedId+'"]')?.style.top)-positionBefore.y)<.01,{nestedId,positionBefore},{timeout:90000});
  await page.locator('#redo').click();
  await page.waitForFunction(({nestedId,positionAfter})=>Math.abs(parseFloat(document.querySelector('[data-child-id="'+nestedId+'"]')?.style.top)-positionAfter)<.01,{nestedId,positionAfter},{timeout:90000});
  assert.deepEqual(errors,[]);
  // Insert local structures through the existing Format Insert actions.
  await openFormat();
  await page.locator('#insert-table').click();
  const table=page.locator('.register-content .table-object[data-child-id]');
  await table.waitFor({state:'visible',timeout:90000});
  const tableId=await table.getAttribute('data-child-id');
  const cell=table.locator('.table-cell-view[data-row="0"][data-column="0"]');
  await cell.scrollIntoViewIfNeeded();
  await cell.tap();
  await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await key.click();
  await page.locator('#suggestions button').first().click();
  await cell.locator('.table-cell-word').waitFor({state:'visible',timeout:90000});
  await openFormat();
  await page.locator('#insert-cartouche').click();
  const cart=page.locator('.register-content .cartouche-object[data-child-id]');
  await cart.waitFor({state:'visible',timeout:90000});
  await cart.scrollIntoViewIfNeeded();
  await cart.tap();
  await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await key.click();
  await page.locator('#suggestions button').first().click();
  await cart.locator('.cartouche-word').waitFor({state:'visible',timeout:90000});
  assert.equal(await table.getAttribute('data-child-id'),tableId);
  await openGeometry();
  const cartId=await cart.getAttribute('data-child-id');
  await page.locator('#local-object').selectOption(cartId);
  await page.locator('#local-cartouche-orientation').selectOption('horizontal');
  await page.waitForFunction(id=>{const n=document.querySelector('[data-child-id="'+id+'"]');return n&&parseFloat(n.style.width)>parseFloat(n.style.height);},cartId,{timeout:90000});
  await page.locator('#local-object').selectOption(tableId);
  await page.locator('#local-table-rows').fill('3');
  await page.locator('#local-table-border').selectOption('dashed');
  await page.locator('#local-table-save').click();
  await table.locator('.table-cell-view[data-row="2"][data-column="0"]').waitFor({state:'visible',timeout:90000});
  assert.equal(await cell.locator('.table-cell-word').count(),1);
  await page.locator('#wordcount').click();
  await page.locator('#linked-move-handle').waitFor({state:'visible',timeout:90000});
  await page.locator('#linked-resize-handle').waitFor({state:'visible',timeout:90000});
  assert.deepEqual(errors,[]);
  console.log('PASS '+name+' register wrap, local artwork, nested registers, tables, cartouches and direct writing');
  await context.close();
 }finally{await browser.close();}
}
