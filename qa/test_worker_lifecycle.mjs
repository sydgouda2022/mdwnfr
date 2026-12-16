import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';
import {exercise} from './engines.mjs';

for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch();
 try{
  const page=await browser.newPage({viewport:{width:390,height:844},hasTouch:true,serviceWorkers:'block'});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
   window.starts=0;window.stops=0;window.holdNext=false;
   const NativeWorker=window.Worker;
   window.Worker=class extends NativeWorker {
    constructor(url,...args){
     super(url,...args);
     this.layout=String(url).includes('role=layout');
     if(this.layout)window.starts++;
    }
    postMessage(message,...args){
     // Simulate an unfinished reflow while the user returns to Documents.
     if(this.layout&&window.holdNext&&message.method==='layout_open'){
      window.holdNext=false;window.held=true;return;
     }
     super.postMessage(message,...args);
    }
    terminate(){
     if(this.layout)window.stops++;
     super.terminate();
    }
   };
   const schedule=window.setTimeout.bind(window);
   window.setTimeout=(callback,delay,...args)=>{
    if(delay===45000)window.expireLayout=callback;
    return schedule(callback,delay,...args);
   };
  });
  await page.goto('http://127.0.0.1:8123/');
  page.setDefaultTimeout(90000);
  const create=page.locator('#create-document');
  const back=async()=>{
   await page.locator('#library').click();
   await page.locator('#library-screen').waitFor({state:'visible'});
   await page.waitForFunction(()=>!document.querySelector('#create-document').disabled);
  };
  const check=async count=>{
   await page.waitForFunction(n=>document.querySelector('#canvas-loading').hidden&&
    document.querySelector('.paper')&&document.querySelectorAll('.paper .word').length===n,count);
   assert.ok(await page.locator('#undo').isDisabled());
   assert.ok(await page.locator('#redo').isDisabled());
   assert.match(await page.locator('#state').textContent(),/Saved locally/);
  };
  await create.click({timeout:180000});
  await check(0);
  await page.evaluate(()=>{
   const data=new DataTransfer();data.setData('text/plain','𓅓');
   document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
  });
  await page.waitForFunction(()=>document.querySelector('.paper .word')&&!document.querySelector('#undo').disabled);
  await back();
  await create.click();
  await check(0);
  await back();
  const first=page.getByRole('button',{name:'Open Untitled',exact:true});
  const second=page.getByRole('button',{name:'Open Untitled 2',exact:true});
  await first.click();
  await check(1);
  assert.equal(await page.evaluate(()=>window.starts),1,'Switching reuses one idle worker');
  await back();
  await page.evaluate(()=>{window.holdNext=true;});
  await second.click();
  await page.waitForFunction(()=>window.held);
  await back();
  assert.equal(await page.evaluate(()=>window.stops),1,'Closing a busy document cancels old layout work');
  await first.click();
  await check(1);
  await back();
  await page.waitForFunction(()=>typeof window.expireLayout==='function');
  await page.evaluate(()=>window.expireLayout());
  await page.waitForFunction(()=>window.stops===2);
  await second.click();
  await check(0);
  assert.equal(await page.evaluate(()=>window.starts),3);
  assert.deepEqual(errors,[]);
  console.log('PASS',engine.name(),'document isolation, busy close, idle expiry and cold reopen');
 }finally{await browser.close();}
}
