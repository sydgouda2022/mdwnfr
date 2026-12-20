import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';

for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch();
 try{
  const page=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,serviceWorkers:'block'});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
   window.print=()=>{window.printRequested=true;};
   Object.defineProperty(navigator,'clipboard',{value:{writeText:text=>{window.copied=text;}}});
  });
  await page.goto('http://127.0.0.1:8123/');
  await page.locator('#create-document').click({timeout:180000});
  await page.locator('#share-toggle').click();
  await page.locator('#share-copy').click();
  assert.equal(await page.evaluate(()=>window.copied),undefined);
  await page.keyboard.press('Escape');
  await page.locator('#keyboard-toggle').click();
  const keys=page.locator('#keys button'),choices=page.locator('#suggestions button');
  await keys.first().click({delay:620});
  await page.locator('#large-sign').waitFor();
  assert.equal(await choices.count(),0,'Holding a sign must not type it');
  await page.locator('#favorite-sign').click();
  await page.locator('#shelf-toggle').click();
  assert.equal(await page.locator('#sign-shelf button').count(),1);
  await page.locator('#sign-shelf button').first().click();
  await page.locator('#shelf-toggle').click();
  await page.locator('#shelf-toggle').click();
  assert.equal(await page.locator('#sign-shelf button').count(),2);
  await page.locator('#shelf-toggle').click();
  await page.waitForFunction(()=>document.querySelectorAll('#suggestions button').length>1);
  await choices.first().focus();
  await page.keyboard.press('End');
  assert.ok(await choices.last().evaluate(el=>el===document.activeElement));
  await page.keyboard.press('Home');
  assert.ok(await choices.first().evaluate(el=>el===document.activeElement));
  await page.evaluate(()=>{
   const toggle=document.querySelector('#word-suggestions-toggle');
   toggle.click();toggle.click();toggle.click();
   document.querySelector('#keys button').click();
  });
  await page.keyboard.press('Backspace');
  assert.equal(await choices.count(),1);
  assert.equal(await page.locator('#word-suggestions-toggle').getAttribute('aria-pressed'),'false');
  await page.locator('.tab[data-tab="others"]').click();
  await keys.first().focus();
  await page.keyboard.press('End');
  assert.ok(await keys.last().evaluate(el=>el===document.activeElement));
  for(const [width,height] of [[844,390],[1024,768],[320,568],[390,844]]){
   await page.setViewportSize({width,height});
   await page.waitForFunction(w=>innerWidth===w&&document.querySelector('#keys .key-row').children.length===
    (w<360?6:w<600?7:w<850?10:13),width);
   assert.ok(await keys.last().evaluate(el=>el===document.activeElement));
   await page.keyboard.press('Home');
   const panel=page.locator('#keyboard-panel');
   assert.ok(await panel.evaluate(el=>el.scrollHeight<=el.clientHeight+1),'Panel overflow at '+width);
   for(const selector of ['.tab','#numbers button','#keys button']){
    const rect=await page.locator(selector).first().boundingBox();
    const bounds=await panel.boundingBox();
    assert.ok(rect.height>=44&&rect.width>=44&&rect.y+rect.height<=bounds.y+bounds.height+1,
     selector+' at '+width+' '+JSON.stringify(rect));
   }
   await page.keyboard.press('End');
  }
  assert.equal(await choices.count(),1);
  await choices.first().click();
  await page.waitForFunction(()=>document.querySelector('#wordcount').textContent.startsWith('1 '));
  const revision=await page.locator('#revision').textContent();
  await page.locator('#wordcount').click();
  for(const [paper,short,long] of [['A4',210,297],['A3',297,420],['A2',420,594]]){
   for(const orientation of ['portrait','landscape']){
    await page.locator('#share-toggle').click();
    await page.selectOption('#print-paper',paper);
    await page.selectOption('#print-orientation',orientation);
    await page.locator('#share-print').click();
    await page.waitForFunction(()=>window.printRequested);
    const dims=await page.locator('.print-sheet').first().evaluate(el=>[el.style.width,el.style.height]);
    assert.deepEqual(dims,(orientation==='portrait'?[short,long]:[long,short]).map(v=>v+'mm'));
    await page.evaluate(()=>{window.printRequested=false;window.dispatchEvent(new Event('afterprint'));});
    assert.equal(await page.locator('.print-sheet').count(),0);
    assert.equal(await page.locator('#revision').textContent(),revision);
   }
  }
  assert.deepEqual(errors,[]);
  console.log('PASS',engine.name(),'keyboard navigation, rotation, suggestion lock, clipboard and six print configurations');
 }finally{await browser.close();}
}
