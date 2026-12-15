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
  async function openGeometry(){
   const panel=page.locator('#format-panel');
   if(!await panel.isVisible())await page.locator('#format-toggle').click();
   await panel.waitFor({state:'visible'});
   const details=panel.locator('details.technical-controls');
   if(!await details.evaluate(node=>node.open))await details.locator(':scope > summary').click();
   const advanced=panel.locator('details.advanced-root-links');
   if(!await advanced.evaluate(node=>node.open))await advanced.locator('summary').click();
  }
  await page.goto('http://127.0.0.1:8123/',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
  await page.locator('#create-document').click();
  await page.locator('#editor-screen').waitFor({state:'visible'});
  await page.locator('#format-toggle').click();
  await page.locator('#insert-clipart').click();
  await page.locator('#artwork-grid .artwork-choice').first().click();
  await page.waitForFunction(()=>!document.getElementById('insert-sheet-confirm')?.disabled,null,{timeout:90000});
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  await page.locator('.paper .clipart-object').waitFor({state:'visible',timeout:90000});
  const artId=await page.locator('.paper .clipart-object').first().getAttribute('data-id');
  await page.evaluate(()=>document.dispatchEvent(new KeyboardEvent('keydown',{code:'End',key:'End',bubbles:true})));
  // Insert text at the normal caret; a selected art must not be replaced.
  await page.evaluate(()=>{
   const paper=document.querySelector('#pages .paper'),r=paper.getBoundingClientRect();
   paper.dispatchEvent(new MouseEvent('click',{clientX:r.right-2,clientY:r.top+2,bubbles:true}));
   const data=new DataTransfer();data.setData('text/plain','𓅓𓏏');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.locator('.paper .word').waitFor({state:'visible',timeout:90000});
  const wordId=await page.locator('.paper .word').first().getAttribute('data-id');
  const art=page.locator('.paper .clipart-object[data-id="'+artId+'"]');
  const word=page.locator('.paper .word[data-id="'+wordId+'"]');
  // Exercise the new selection-first path before testing explicit anchors.
  // Compare stable object geometry rather than CSS selection decorations.
  const geometry=()=>page.evaluate(()=>[...document.querySelectorAll('#pages .word,#pages .clipart-object')].map(n=>[n.dataset.id,n.style.left,n.style.top,n.style.width,n.style.height]).sort((a,b)=>a[0].localeCompare(b[0])));
  const beforeLink=await geometry();
  await word.press('Space');
  const revision=await page.locator('#revision').textContent();
  await page.locator('#word-action-link').click();
  await art.click();
  await page.waitForFunction(old=>document.getElementById('revision')?.textContent!==old,revision,{timeout:90000});
  await page.waitForTimeout(500);
  assert.deepEqual(await geometry(),beforeLink,'Link alone must not reposition ink');
  assert.equal(await word.locator('.hieroglyph-direction-layer').getAttribute('data-writing-direction'),'rtl');
  await page.locator('#format-toggle').click();
  await page.locator('#adjust-document').click();
  await page.waitForFunction(({artId,wordId})=>{
   const a=document.querySelector('#pages [data-id="'+artId+'"]'),b=document.querySelector('#pages [data-id="'+wordId+'"]');
   return a&&b&&Math.abs((parseFloat(b.style.left)-parseFloat(a.style.left))/parseFloat(a.style.width)-.5)<.001;
  },{artId,wordId},{timeout:90000});
  const result=page.locator('#composition-result');
  await result.filter({hasText:'Linked text adjusted'}).waitFor({state:'attached'});
  const adjustedRevision=await page.locator('#revision').textContent();
  await page.locator('#adjust-document').click();
  await result.filter({hasText:'No linked text needs adjustment'}).waitFor({state:'attached'});
  assert.equal(await page.locator('#revision').textContent(),adjustedRevision);
  const expectedDirection=await art.evaluate(async node=>{
   const img=node.querySelector('img'),asset=(await (await fetch('/artwork/catalog.json')).json()).artworks.find(a=>a.name===img.alt);
   if(!asset||asset.native_facing==='neutral')return 'rtl';
   const facing=img.style.transform.includes('-1')?(asset.native_facing==='left'?'right':'left'):asset.native_facing;
   return facing==='left'?'ltr':'rtl';
  });
  assert.equal(await word.locator('.hieroglyph-direction-layer').getAttribute('data-writing-direction'),expectedDirection);
  const undoRevision=await page.locator('#revision').textContent();
  await openGeometry();
  await page.locator('#undo').click();
  await page.waitForFunction(old=>document.getElementById('revision')?.textContent!==old,undoRevision,{timeout:90000});
  const secondUndo=await page.locator('#revision').textContent();
  await page.locator('#undo').click();
  await page.waitForFunction(old=>document.getElementById('revision')?.textContent!==old,secondUndo,{timeout:90000});
  await page.locator('#wordcount').click();
  await page.waitForFunction(before=>JSON.stringify([...document.querySelectorAll('#pages .word,#pages .clipart-object')].map(n=>[n.dataset.id,n.style.left,n.style.top,n.style.width,n.style.height]).sort((a,b)=>a[0].localeCompare(b[0])))===JSON.stringify(before),beforeLink,{timeout:90000});

  await art.press('Space');
  await art.locator('xpath=self::*[contains(concat(" ",normalize-space(@class)," ")," selected ")]').waitFor({state:'visible'});
  await openGeometry();
  await page.locator('#link-target').click();
  await word.press('Space');
  await word.locator('xpath=self::*[contains(concat(" ",normalize-space(@class)," ")," selected ")]').waitFor({state:'visible'});
  await openGeometry();
  await page.locator('#link-x').fill('50');
  await page.locator('#link-y').fill('20');
  await page.locator('#link-apply').click();
  const anchor=()=>page.evaluate(({artId,wordId})=>{
   const a=document.querySelector('#pages [data-id="'+artId+'"]'),b=document.querySelector('#pages [data-id="'+wordId+'"]');
   if(!a||!b)return null;
   return [(parseFloat(b.style.left)-parseFloat(a.style.left))/parseFloat(a.style.width),
           (parseFloat(b.style.top)-parseFloat(a.style.top))/parseFloat(a.style.height)];
  },{artId,wordId});
  await page.waitForFunction(({artId,wordId})=>{
   const a=document.querySelector('#pages [data-id="'+artId+'"]'),b=document.querySelector('#pages [data-id="'+wordId+'"]');
   return a&&b&&Math.abs((parseFloat(b.style.left)-parseFloat(a.style.left))/parseFloat(a.style.width)-.5)<.001;
  },{artId,wordId},{timeout:90000});
  const [x,y]=await anchor();
  assert(Math.abs(x-.5)<.001);assert(Math.abs(y-.2)<.001);
  await art.press('Space');
  await art.locator('xpath=self::*[contains(concat(" ",normalize-space(@class)," ")," selected ")]').waitFor({state:'visible'});
  await openGeometry();
  assert.equal(await page.locator('#stage-adjust,#stage-save-adjust,#stage-role,#link-resolve').count(),0);
  await page.locator('#wordcount').click();
  await word.press('Space');
  await word.locator('xpath=self::*[contains(concat(" ",normalize-space(@class)," ")," selected ")]').waitFor({state:'visible'});
  await openGeometry();
  await page.locator('#link-place').click();
  // Dispatch a pointer-position click through the same page capture route.
  await art.evaluate(node=>{
   const r=node.getBoundingClientRect();
   node.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:r.left+.3*r.width,clientY:r.top+.4*r.height}));
  });
  await page.waitForFunction(({artId,wordId})=>{
   const a=document.querySelector('#pages [data-id="'+artId+'"]'),b=document.querySelector('#pages [data-id="'+wordId+'"]');
   return a&&b&&Math.abs((parseFloat(b.style.left)-parseFloat(a.style.left))/parseFloat(a.style.width)-.3)<.01;
  },{artId,wordId},{timeout:90000});
  const [placedX,placedY]=await anchor();
  assert(Math.abs(placedX-.3)<.01);assert(Math.abs(placedY-.4)<.01);
  // The dedicated 44px grip moves the relative anchor, never the logical stream.
  const grip=page.locator('#linked-move-handle');
  await grip.waitFor({state:'visible',timeout:90000});
  const ownerBox=await art.boundingBox(),g=await grip.boundingBox();
  assert.ok(g.width>=44&&g.height>=44);
  const dx=ownerBox.width*.15,dy=ownerBox.height*.1;
  await page.mouse.move(g.x+g.width/2,g.y+g.height/2);
  await page.mouse.down();await page.mouse.move(g.x+g.width/2+dx,g.y+g.height/2+dy,{steps:5});
  await page.locator('#linked-move-preview').waitFor({state:'visible'});
  await page.keyboard.press('Escape');await page.mouse.up();
  assert.equal(await page.locator('#linked-move-preview').isVisible(),false);
  assert.deepEqual(await anchor(),[placedX,placedY]);
  await grip.waitFor({state:'visible'});
  const again=await grip.boundingBox();
  await page.mouse.move(again.x+22,again.y+22);await page.mouse.down();
  await page.mouse.move(again.x+22+dx,again.y+22+dy,{steps:6});await page.mouse.up();
  const expectAnchor=async(x,y)=>page.waitForFunction(({artId,wordId,x,y})=>{
   const a=document.querySelector('#pages [data-id="'+artId+'"]'),b=document.querySelector('#pages [data-id="'+wordId+'"]');
   return a&&b&&Math.abs((parseFloat(b.style.left)-parseFloat(a.style.left))/parseFloat(a.style.width)-x)<.035&&
    Math.abs((parseFloat(b.style.top)-parseFloat(a.style.top))/parseFloat(a.style.height)-y)<.025;
  },{artId,wordId,x,y},{timeout:90000});
  await expectAnchor(.45,.5);
  await openGeometry();await page.locator('#undo').click();await expectAnchor(.3,.4);
  await page.locator('#redo').click();await expectAnchor(.45,.5);
  // Resize the owner without detaching the label or rewriting its anchor.
  await art.press('Space');
  if(await page.locator('#format-panel').isVisible())await page.locator('#wordcount').click();
  const resize=page.locator('#linked-resize-handle');
  await resize.waitFor({state:'visible',timeout:90000});
  const initialWidth=await art.evaluate(n=>parseFloat(n.style.width)),rb=await resize.boundingBox(),ab=await art.boundingBox();
  const delta=Math.max(8,Math.round(ab.width*.2));
  await page.mouse.move(rb.x+22,rb.y+22);await page.mouse.down();
  await page.mouse.move(rb.x+22+delta,rb.y+22,{steps:6});await page.mouse.up();
  await page.waitForFunction(({artId,initialWidth})=>parseFloat(document.querySelector('[data-id="'+artId+'"]')?.style.width)>initialWidth+1,{artId,initialWidth},{timeout:90000});
  await expectAnchor(.45,.5);
  await openGeometry();await page.locator('#undo').click();
  await page.waitForFunction(({artId,initialWidth})=>Math.abs(parseFloat(document.querySelector('[data-id="'+artId+'"]')?.style.width)-initialWidth)<.01,{artId,initialWidth},{timeout:90000});
  await expectAnchor(.45,.5);
  // Force a second linked word onto the exact same anchor. The command
  // must remove the derived conflict and preserve both persistent words.
  await art.press('Space');
  await openGeometry();await page.locator('#link-target').click();
  await page.evaluate(()=>{
   const paper=document.querySelector('#pages .paper'),r=paper.getBoundingClientRect();
   paper.dispatchEvent(new MouseEvent('click',{clientX:r.right-2,clientY:r.top+2,bubbles:true}));
   const data=new DataTransfer();data.setData('text/plain','𓅓𓏏');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(id=>[...document.querySelectorAll('#pages .word')].some(n=>n.dataset.id!==id),wordId,{timeout:90000});
  const secondId=await page.evaluate(id=>[...document.querySelectorAll('#pages .word')].find(n=>n.dataset.id!==id).dataset.id,wordId);
  const secondWord=page.locator('#pages .word[data-id="'+secondId+'"]');
  await secondWord.press('Space');await openGeometry();
  await page.locator('#link-x').fill('45');await page.locator('#link-y').fill('50');
  // Use the existing word's precise stored anchor rather than rounded
  // percentages, as the earlier pointer test permits fractional pixels.
  const [actualX,actualY]=await anchor();
  await page.locator('#link-x').fill(String(actualX*100));
  await page.locator('#link-y').fill(String(actualY*100));
  await page.locator('#link-apply').click();
  await page.locator('#pages .word[data-linked-text-conflict]').first().waitFor({state:'visible',timeout:90000});
  await secondWord.press('Space');await openGeometry();
  await page.locator('#adjust-document').click();
  await page.waitForFunction(()=>document.querySelectorAll('#pages .word').length===2&&!document.querySelector('#pages [data-linked-text-conflict]'),null,{timeout:90000});
  await openGeometry();await page.locator('#undo').click();
  await page.locator('#pages .word[data-linked-text-conflict]').first().waitFor({state:'visible',timeout:90000});
  await page.locator('#redo').click();
  await page.waitForFunction(()=>document.querySelectorAll('#pages .word').length===2&&!document.querySelector('#pages [data-linked-text-conflict]'),null,{timeout:90000});
  assert.deepEqual(errors,[]);
  console.log('PASS '+name+' semantic link, unified Adjust and visual anchor placement');
  await context.close();
 }finally{await browser.close();}
}
