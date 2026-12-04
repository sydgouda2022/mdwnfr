import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
for(const [name,engine,width,height] of [['chromium',chromium,390,844],['webkit',webkit,1024,768]]){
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
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓅓𓏏 𓈖');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(()=>document.querySelectorAll('.word').length===2,null,{timeout:90000});
  const ids=await page.locator('.word').evaluateAll(nodes=>nodes.map(n=>n.dataset.id));
  await page.evaluate(()=>document.dispatchEvent(new KeyboardEvent('keydown',{code:'KeyA',key:'a',ctrlKey:true,bubbles:true,cancelable:true})));
  await page.locator('#format-toggle').click();
  await page.locator('#format-panel details.technical-controls > summary').click();
  await page.locator('#register-wrap').click();
  await page.locator('.register-object').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),2);
  assert.equal(await page.locator('#wordcount').textContent(),'2 words');
  const restored=await page.locator('.register-word').evaluateAll(nodes=>nodes.map(n=>n.dataset.childId));
  assert.deepEqual([...restored].sort(),[...ids].sort());
  await page.locator('#format-toggle').click();
  await page.locator('#undo').click();
  await page.waitForFunction(()=>document.querySelectorAll('.word').length===2,null,{timeout:90000});
  assert.equal(await page.locator('.register-object').count(),0);
  await page.locator('#redo').click();
  await page.locator('.register-object').waitFor({state:'visible',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),2);
  await page.locator('.register-object').click({force:true});
  if(!await page.locator('#format-panel').isVisible())await page.locator('#format-toggle').click();
  await page.evaluate(()=>document.querySelector('#format-panel details.technical-controls').open=true);
  await page.locator('#register-edit-content').click();
  await page.locator('#local-object').selectOption(ids[0]);
  await page.locator('#local-ink').fill('#ac2533');
  await page.locator('#local-save-word').click();
  const child=page.locator('.register-word[data-child-id="'+ids[0]+'"]');
  await child.locator('svg text[fill="#ac2533"]').first().waitFor({state:'attached',timeout:90000});
  await page.locator('#format-toggle').click();
  await page.locator('#undo').click();
  await page.waitForFunction(id=>document.querySelector('.register-word[data-child-id="'+id+'"] svg text')?.getAttribute('fill')==='#192433',ids[0],{timeout:90000});
  await page.locator('#redo').click();
  await child.locator('svg text[fill="#ac2533"]').first().waitFor({state:'attached',timeout:90000});
  assert.equal(await page.locator('.register-word').count(),2);
  assert.deepEqual(errors,[]);
  console.log('PASS '+name+' register wrap, stable IDs, scoped word editing and undo/redo');
  await context.close();
 }finally{await browser.close();}
}
