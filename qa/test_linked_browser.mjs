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
  await art.click({force:true});
  if(!await page.locator('#format-panel').isVisible())await page.locator('#format-toggle').click();
  await page.evaluate(()=>document.querySelector('#format-panel details.technical-controls').open=true);
  await page.locator('#link-target').click();
  await word.click({force:true});
  if(!await page.locator('#format-panel').isVisible())await page.locator('#format-toggle').click();
  await page.evaluate(()=>document.querySelector('#format-panel details.technical-controls').open=true);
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
  assert.deepEqual(errors,[]);
  console.log('PASS '+name+' stable semantic link and relative geometry');
  await context.close();
 }finally{await browser.close();}
}
