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
  await page.goto('http://127.0.0.1:8123/',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
  await page.locator('#create-document').click();
  await page.locator('#editor-screen').waitFor({state:'visible'});
  await page.locator('#format-toggle').click();
  const style=page.locator('#document-style');
  await style.selectOption('middle-kingdom-unruled-draft-v1');
  await page.waitForFunction(()=>!document.getElementById('undo').disabled);
  await page.locator('#undo').click();
  await page.waitForFunction(()=>document.getElementById('document-style').value==='middle-kingdom-draft-v1');
  await page.locator('#insert-clipart').click();
  await page.locator('#artwork-grid [aria-label="Preview Amun"]').click();
  await page.waitForFunction(()=>!document.getElementById('insert-sheet-confirm')?.disabled,null,{timeout:90000});
  await page.locator('#insert-sheet-confirm').click();
  await page.locator('#insert-dialog-backdrop').waitFor({state:'hidden'});
  await page.locator('.paper .clipart-object').waitFor({state:'visible',timeout:90000});
  const art=page.locator('.paper .clipart-object');
  const geometry=()=>art.evaluate(n=>[n.style.width,n.style.top,n.style.height]);
  const initial=await geometry();
  if(!await page.locator('.paper .clipart-object.selected').count())await art.press('Space');
  if(!await page.locator('#format-panel').isVisible())await page.locator('#format-toggle').click();
  const units=page.locator('#figure-units'),placement=page.locator('#figure-placement');
  await units.waitFor({state:'visible'});
  assert.equal(await units.inputValue(),'');
  await units.selectOption('6');
  await page.waitForFunction(()=>!document.getElementById('figure-placement').disabled);
  const revision=()=>page.locator('#revision').textContent();
  const before=await revision();
  await placement.selectOption('platform');
  await page.waitForFunction(old=>document.getElementById('revision').textContent!==old,before);
  assert.deepEqual(await geometry(),initial);
  const adjust=page.locator('#adjust-document'),result=page.locator('#composition-result');
  await adjust.click();
  await result.filter({hasText:'Figures adjusted (1)'}).waitFor({state:'visible'});
  await page.waitForFunction(w=>document.querySelector('.paper .clipart-object')?.style.width!==w,initial[0]);
  const adjusted=await geometry(),after=await revision();
  assert.notEqual(initial[1],adjusted[1]);
  if(width>=720){
   const panel=await page.locator('#format-panel').boundingBox(),box=await art.boundingBox();
   assert.ok(panel.x+panel.width<=box.x||box.x+box.width<=panel.x,'Format obscures the figure');
  }
  await adjust.click();
  await result.filter({hasText:'unchanged'}).waitFor({state:'visible'});
  assert.equal(await revision(),after);
  for(const [button,expected] of [['undo',initial],['redo',adjusted]]){
   await page.locator('#'+button).click();
   await page.waitForFunction(w=>document.querySelector('.paper .clipart-object')?.style.width===w,expected[0]);
   assert.deepEqual(await geometry(),expected);
  }
  // A subsequent local edit must not rescale the existing root figure.
  await page.locator('#insert-register').click();
  await page.locator('.register-object').waitFor({state:'visible'});
  if(!await page.locator('#format-panel').isVisible())await page.locator('#format-toggle').click();
  const details=page.locator('#format-panel details.technical-controls');
  if(!await details.evaluate(node=>node.open))await details.locator(':scope > summary').click();
  if(await page.locator('#register-edit-content').isEnabled())await page.locator('#register-edit-content').click();
  await page.locator('#local-load-art').click();
  await page.locator('#local-art-grid [aria-label="Preview Amun"]').click();
  await units.waitFor({state:'visible'});
  await units.selectOption('6');
  await page.waitForFunction(()=>!document.getElementById('figure-placement').disabled);
  const localBefore=await revision();
  await placement.selectOption('eyes');
  await page.waitForFunction(old=>document.getElementById('revision').textContent!==old,localBefore);
  await adjust.click();
  await result.filter({hasText:'Level 1 — 1 figure.'}).waitFor();
  const localAfter=await revision();
  await adjust.click();
  await result.filter({hasText:'unchanged'}).waitFor();
  assert.equal(await revision(),localAfter);
  assert.deepEqual(errors,[]);
  console.log(name,'PASS figure options, deferred sizing, placement, repeat and history');
 }finally{await browser.close();}
}
