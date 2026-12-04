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
  assert.deepEqual(errors,[]);
  console.log('PASS '+name+' register wrap, stable IDs, recursive rendering and undo/redo');
  await context.close();
 }finally{await browser.close();}
}
