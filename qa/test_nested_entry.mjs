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
  await page.locator('#insert-cartouche-words').fill('𓅓 𓏏');
  await page.waitForFunction(()=>!document.getElementById('insert-sheet-confirm')?.disabled,
   null,{timeout:90000});
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  await page.locator('.cartouche-word').first().waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.cartouche-word').count(),2);
  await page.locator('#format-toggle').click();
  await page.locator('#insert-table').click();
  await page.locator('#insert-table-cell-input').fill('𓅓𓏏');
  await page.waitForFunction(()=>!document.getElementById('insert-sheet-confirm')?.disabled,
   null,{timeout:90000});
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  await page.locator('.table-cell-word').first().waitFor({state:'visible',timeout:90000});
  // Tapping a cell opens the writing keyboard. Structural edits use Edit.
  await page.locator('.table-cell-view').first().tap();
  await page.locator('#keyboard-panel').waitFor({state:'visible'});
  await page.locator('#wordcount').click();
  await page.locator('#keyboard-panel').waitFor({state:'hidden'});
  await page.locator('#object-action-edit').click();
  await page.locator('#insert-table-cell-input').waitFor({state:'visible'});
  assert.equal(await page.locator('#insert-table-cell-input').inputValue(),'𓅓𓏏');
  // A different cell can be selected without overwriting the first cell.
  await page.locator('#insert-table-cell-grid button[aria-label="Edit cell B2"]').click();
  assert.equal(await page.locator('#insert-table-cell-input').inputValue(),'');
  await page.locator('#insert-table-cell-input').fill('𓈖');
  await page.waitForFunction(()=>!document.getElementById('insert-sheet-confirm')?.disabled,
   null,{timeout:90000});
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  await page.waitForFunction(()=>document.querySelectorAll('.table-cell-word').length>=2,
   null,{timeout:90000});
  assert.deepEqual(errors,[]);
  console.log('PASS',label,'nested table and cartouche text entry');
 }finally{await context.close();await browser.close();}
}