import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {chromium,webkit} from 'playwright';

const origin='http://127.0.0.1:8123/';
for(const [label,engine] of [['chromium-phone',chromium],['webkit-ipad',webkit]]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true,args:label.startsWith('chromium')?['--disable-dev-shm-usage']:[]});
 const context=await browser.newContext({
  viewport:label.startsWith('chromium')?{width:390,height:844}:{width:1024,height:768},
  acceptDownloads:true,serviceWorkers:'block'
 });
 const page=await context.newPage();
 page.setDefaultTimeout(30000);
 const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 try{
  await page.goto(origin,{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.querySelector('#create-document')?.disabled===false,null,{timeout:180000});
  assert.equal(await page.locator('#library-import').isEnabled(),true);
  assert.equal(await page.locator('#doc-list').getAttribute('data-view'),label.startsWith('chromium')?'list':'grid');
  assert.equal(await page.locator('#library-trash svg').count(),1);
  assert.equal(await page.locator('.library-header button').count(),0);
  assert.equal(await page.locator('#library-import').textContent(),'Import');
  const trashFab=await page.locator('#library-trash').boundingBox();
  const createFab=await page.locator('#create-document').boundingBox();
  assert.equal(trashFab.y,createFab.y,'Trash and New must share the same vertical position');
  assert.equal(trashFab.width,createFab.width);
  assert.equal(trashFab.height,createFab.height);
  assert(trashFab.x<createFab.x,'Trash must appear on the opposite, left side');
  assert.equal(await page.locator('#library-view-grid svg').count(),1);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.locator('#create-document').click();
  await page.locator('#editor-screen').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('#zoom').inputValue(),'fit-height');
  await page.locator('#format-toggle').click();
  await page.locator('#insert-clipart').click();
  await page.locator('#artwork-grid .artwork-choice').first().click();
  await page.waitForFunction(()=>!document.getElementById('insert-sheet-confirm')?.disabled,null,{timeout:90000});
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  await page.locator('.paper .clipart-object img').first().waitFor({state:'visible'});
  await page.waitForFunction(()=>{const img=document.querySelector('.paper .clipart-object img');return img?.src.startsWith('data:image/png;base64,')&&img.complete&&img.naturalWidth>0;});
  await page.locator('#library').click();
  await page.locator('#library-screen').waitFor({state:'visible',timeout:90000});
  await page.locator('#doc-list .document-more').first().click();
  assert.equal(await page.locator('#library-menu-shade').isVisible(),true);
  const menuBounds=await page.locator('#doc-list .document-menu:not([hidden])').boundingBox();
  assert(menuBounds.x>=0&&menuBounds.y>=0&&menuBounds.x+menuBounds.width<= (label.startsWith('chromium')?390:1024)+1);
  if(label.startsWith('chromium'))assert(menuBounds.y+menuBounds.height>=843,'Phone actions form a bottom sheet');
  const downloadEvent=page.waitForEvent('download');
  await page.locator('#doc-list .document-menu:not([hidden]) .document-action').and(page.locator('[aria-label="Export file"]')).click();
  const download=await downloadEvent;
  assert.ok(download.suggestedFilename().endsWith('.mdwnfr'));
  const saved=await download.path();
  assert.ok(saved,'Exported editable file must exist');
  const backup=JSON.parse(await readFile(saved,'utf8'));
  const artwork=backup.document.items.find(item=>item.type==='clipart');
  assert.ok(artwork?.asset_snapshot?.data_url.startsWith('data:image/png;base64,'));
  assert.equal(artwork.asset_snapshot.id,artwork.artwork_id);
  assert.equal(artwork.asset_snapshot.sha256.length,64);
  assert.equal(artwork.asset_snapshot.mask.length,10924);
  await page.route('**/artwork/**',route=>route.abort());

  // Playwright's backing path is an extensionless UUID. Use the exported filename.
  await page.locator('#library-import-file').setInputFiles({name:download.suggestedFilename(),mimeType:'application/json',buffer:await readFile(saved)});
  await page.locator('#library-input-ok').click();
  await page.waitForFunction(()=>document.querySelectorAll('#doc-list .document-card').length===2,null,{timeout:90000});
  assert.match(await page.locator('#doc-list').textContent(),/imported/);
  await page.click('#library-sort');
  await page.click('[data-sort=name]');
  await page.locator('#library-view-grid').click();
  await page.waitForFunction(()=>document.querySelector('#doc-list')?.dataset.view==='grid');
  await page.locator('#library-view-list').click();
  await page.waitForFunction(()=>document.querySelector('#doc-list')?.dataset.view==='list');
  assert.equal(await page.locator('#doc-list .document-logo').first().textContent(),'𓏞');
  await page.locator('#doc-list .document-more').last().click();
  await page.locator('#doc-list .document-menu:not([hidden]) button').and(page.locator('[aria-label=Pin]')).click();
  await page.waitForFunction(()=>document.querySelector('#doc-list .library-section-heading')?.textContent==='Pinned');

  await page.locator('#library-import-file').setInputFiles({
   name:'deep.mdwnfr',mimeType:'application/json',
   buffer:Buffer.from('['.repeat(65)+']'.repeat(65))
  });
  await page.waitForFunction(()=>document.querySelector('#library-error')?.textContent?.includes('nesting exceeds'));
  assert.equal(await page.locator('#doc-list .document-card').count(),2);
  await page.locator('#library-import-file').setInputFiles({
   name:'invalid.mdwnfr',mimeType:'application/json',
   buffer:Buffer.from(JSON.stringify({schema:2,items:[]}))
  });
  await page.waitForFunction(()=>document.querySelector('#library-error')?.textContent?.includes('Not a current MdwNfr document backup'),null,{timeout:30000});
  assert.equal(await page.locator('#doc-list .document-card').count(),2);
  await page.locator('#doc-list .document-more').first().click();
  await page.locator('#doc-list .document-menu:not([hidden]) .delete-action').click();
  await page.locator('#dialog-ok').click();
  await page.waitForFunction(()=>document.querySelectorAll('#doc-list .document-card').length===1);
  await page.locator('#library-trash').click();
  await page.locator('#library-trash-dialog').waitFor({state:'visible'});
  assert.equal(await page.locator('#library-trash-items .trash-entry').count(),1);
  const trashBounds=await page.locator('#library-trash-dialog').boundingBox();
  assert.equal(Math.round(trashBounds.width),label.startsWith('chromium')?390:1024);
  await page.locator('#library-trash-items .trash-entry button').and(page.locator('[aria-label=Restore]')).click();
  await page.waitForFunction(()=>document.querySelectorAll('#doc-list .document-card').length===2);
  await page.locator('#library-trash-close').click();
  assert.equal(await page.locator('#library-trash-dialog').isVisible(),false);

  for(const remaining of [1,0]){
   await page.locator('#doc-list .document-more').first().click();
   await page.locator('#doc-list .document-menu:not([hidden]) .delete-action').click();
   await page.locator('#dialog-ok').click();
   await page.waitForFunction(n=>document.querySelectorAll('#doc-list .document-card').length===n,remaining);
  }
  await page.locator('#library-trash').click();
  const selectAll=page.locator('#trash-select-all');
  for(const count of [2,0,2]){
   await selectAll.click();
   assert.equal(await page.locator('.trash-entry input:checked').count(),count);
  }
  await page.locator('#trash-empty').click();
  await page.locator('#dialog-cancel').waitFor({state:'visible'});
  await page.keyboard.press('Escape');
  await page.locator('#library-trash-dialog').waitFor({state:'visible'});
  assert.equal(await page.locator('.trash-entry input:checked').count(),2);
  await page.locator('#trash-restore-selected').click();
  await page.waitForFunction(()=>!!document.querySelector('#library-trash-items .trash-empty-state'));
  assert.equal(await page.locator('#doc-list .document-card').count(),2);
  await page.keyboard.press('Escape');
  assert.equal(await page.evaluate(()=>document.activeElement.id),'library-trash');

  const nestedCount=await page.evaluate(async()=>{
   const {countWords}=await import('/storage.js');
   return countWords([{type:'word'},
    {type:'cartouche',items:[{type:'word'}]},
    {type:'table',rows:[[{mode:'text',items:[{type:'word'}]}]]}]);
  });
  assert.equal(nestedCount,3);
  assert.deepEqual(errors,[],'No JavaScript exceptions during backup and Trash workflow');
  console.log('PASS '+label+' editable export/import, strict validation, recoverable Trash, nested word counts');
 }finally{await browser.close();}
}
