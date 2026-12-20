import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';

// Exercise nested writing in both native touch-size layouts on the actual
// Python layout worker, including edits before the object is inserted.
for(const [label,engine,width,height] of [
 ['chromium-iphone',chromium,390,844],
 ['webkit-ipad',webkit,1024,768]
]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true,args:engine===chromium?['--disable-dev-shm-usage']:[]});
 const context=await browser.newContext({viewport:{width,height},isMobile:true,hasTouch:true,
  deviceScaleFactor:2,serviceWorkers:'block'});
 const page=await context.newPage();page.setDefaultTimeout(60000);
 const errors=[];page.on('pageerror',err=>errors.push(err.message));
 try{
  await page.goto('http://127.0.0.1:8123/',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,
   null,{timeout:180000});
  await page.locator('#create-document').click();
  await page.locator('#format-toggle').click();
  await page.locator('#insert-cartouche').click();
  const cart=page.locator('.cartouche-object').first();
  await cart.waitFor({state:'visible'});
  assert.equal(await page.locator('#insert-dialog-backdrop').isVisible(),false);
  await cart.tap();
  await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await page.locator('#word-suggestions-toggle').click();
  const first=page.locator('#keys .key').first(),second=page.locator('#keys .key').nth(1);
  const commit=async key=>{await key.click();await page.locator('#suggestions .user-choice').click();};
  await commit(first);
  await cart.locator('.cartouche-word').first().waitFor();
  const id=await cart.locator('.cartouche-word').first().getAttribute('data-nested-word-id');
  const frame=()=>cart.locator('.cartouche-outline path').evaluate(path=>{
   const box=path.ownerSVGElement.viewBox.baseVal;
   const stroke=Number(path.getAttribute('stroke-width'));
   const [loop,bar]=path.getAttribute('d').split(' Z M ');
   const [x1,y1,x2,y2]=bar.replace('L ','').split(' ').map(Number);
   const values=loop.split(' ').map(Number).filter(Number.isFinite);
   const foot=Math.max(...values.filter((_,i)=>i%2));
   return {width:box.width,stroke,joined:foot<y1&&foot+stroke>y1,
     flat:y1===y2&&Math.abs(y1+stroke/2-box.height)<.0001,
     full:Math.abs(x2-x1+stroke-box.width)<.0001};
  });
  const firstFrame=await frame();
  assert.ok(firstFrame.joined&&firstFrame.flat&&firstFrame.full);
  const initial=await cart.boundingBox();
  await commit(second);
  await cart.locator('.cartouche-word').nth(1).waitFor();
  assert.ok((await cart.boundingBox()).height>initial.height);
  assert.deepEqual(await frame(),firstFrame);
  await cart.locator('.cartouche-word').first().tap();
  assert.ok(await page.locator('#suggestions .user-choice').isVisible());
  await page.locator('#backspace').click();
  await commit(second);
  await page.waitForFunction(id=>{const w=document.querySelector('[data-nested-word-id="'+id+'"]');return w&&!document.querySelector('#suggestions .user-choice');},id);
  assert.equal(await cart.locator('.cartouche-word').count(),2);
  // Insert before the first word, then remove only the new word.
  await cart.locator('.cartouche-word').first().tap();
  await page.locator('#nested-before').click();
  await commit(first);
  await cart.locator('.cartouche-word').nth(2).waitFor();
  assert.equal(await cart.locator('.cartouche-word').nth(1).getAttribute('data-nested-word-id'),id);
  await cart.locator('.cartouche-word').first().tap();
  await page.locator('#nested-extend').click();
  assert.equal(await cart.locator('.nested-word-selected').count(),2);
  await page.keyboard.press('Control+a');
  assert.equal(await cart.locator('.nested-word-selected').count(),3);
  await cart.locator('.cartouche-word').first().tap();
  await page.locator('#nested-word-delete').click();
  await cart.locator('.cartouche-word').nth(2).waitFor({state:'detached'});
  await cart.locator('.cartouche-word').nth(1).tap();
  await page.locator('#nested-word-delete').click();
  await cart.locator('.cartouche-word').nth(1).waitFor({state:'detached'});
  await page.locator('#format-toggle').click();
  await page.locator('#insert-table').click();
  await page.locator('.size-grid [data-row="2"][data-column="3"]').click();
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  const table=page.locator('.table-object').first();
  await table.waitFor();
  assert.equal(await table.locator('.table-cell-view').count(),6);
  const cell=table.locator('.table-cell-view[data-row="0"][data-column="0"]');
  await cell.tap();await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await commit(first);await cell.locator('.table-cell-word').waitFor();
  const other=table.locator('.table-cell-view[data-row="1"][data-column="1"]');
  await other.tap();await commit(second);await other.locator('.table-cell-word').waitFor();
  await cell.locator('.table-cell-word').tap();
  await page.locator('#table-format-open').click();
  await page.locator('#table-row-after').click();
  await table.locator('.table-cell-view[data-row="2"][data-column="0"]').waitFor();
  await page.locator('#table-column-after').click();
  await table.locator('.table-cell-view[data-row="2"][data-column="3"]').waitFor();
  await page.locator('#table-row-delete').click();
  await table.locator('.table-cell-view[data-row="2"][data-column="0"]').waitFor({state:'detached'});
  await page.locator('#table-column-delete').click();
  await table.locator('.table-cell-view[data-column="3"]').first().waitFor({state:'detached'});
  // Dismiss the structure inspector before interacting with the page again.
  await page.locator('#wordcount').click();
  await page.locator('#format-panel').waitFor({state:'hidden'});
  // A selected nested word is a real clipboard destination, not a root splice.
  const remaining=table.locator('.table-cell-word').first();
  await remaining.tap();
  const remainingId=await remaining.getAttribute('data-nested-word-id');
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓈖');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(id=>document.querySelector('[data-nested-word-id="'+id+'"] .glyph-ink-svg text')?.textContent==='𓈖',remainingId);
  await page.locator('#format-toggle').click();
  await page.locator('#insert-register').click();
  const level=page.locator('.register-object[data-id]').first();
  await level.waitFor({state:'visible'});
  await page.locator('#context-edit').click();
  await page.locator('#local-register-editor').waitFor({state:'visible'});
  // Cell and cartouche insertion are identical inside a Level.
  await page.locator('#insert-table').click();
  await page.locator('.size-grid [data-row="1"][data-column="2"]').click();
  await page.locator('#insert-sheet-confirm').click();
  const localTable=level.locator('.table-object');
  await localTable.waitFor({state:'visible'});
  const localCell=localTable.locator('.table-cell-view').first();
  await localCell.tap();await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await commit(first);await localCell.locator('.table-cell-word').waitFor();
  await page.locator('#format-toggle').click();await page.locator('#insert-cartouche').click();
  const localCart=level.locator('.cartouche-object');
  await localCart.waitFor();await localCart.tap();
  await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await commit(second);await localCart.locator('.cartouche-word').waitFor();
  assert.equal(await page.locator('#keyboard-panel').count(),1);
  assert.equal(await page.locator('#insert-glyph-keyboard,#insert-table-cell-input,#insert-cartouche-words').count(),0);
  assert.deepEqual(errors,[]);
  console.log('PASS',label,'nested table and cartouche text entry');
 }finally{await context.close();await browser.close();}
}