// Serve a static build on loopback. Compare the same script on both builds.
import {chromium,webkit} from 'playwright';
import assert from 'node:assert/strict';

const port=process.argv[2]||'8123';
assert.ok(/^\d+$/.test(port));
for(const engine of [chromium,webkit]){
 const browser=await engine.launch();
 try{
  const page=await browser.newPage({viewport:{width:1024,height:768},serviceWorkers:'block'});
  page.setDefaultTimeout(120000);
  await page.addInitScript(()=>{
   window.layoutStarts=0;
   const Original=window.Worker;
   window.Worker=class extends Original{
    constructor(url,...options){
     super(url,...options);
     if(String(url).includes('role=layout'))window.layoutStarts++;
    }
   };
  });
  await page.goto('http://127.0.0.1:'+port+'/');
  const build=await page.locator('meta[name="mdwnfr-build"]').getAttribute('content');
  const button=page.locator('#create-document');
  await page.waitForFunction(()=>!document.querySelector('#create-document').disabled);
  for(const n of [1,2]){
   await button.click();
   await page.locator('.paper').first().waitFor();
   await page.evaluate(count=>{
    const data=new DataTransfer();
    data.setData('text/plain',Array(count).fill('𓅓').join(' '));
    document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
   },n);
   await page.waitForFunction(count=>document.querySelectorAll('.paper .word').length===count,n);
   await page.locator('#library').click();
   await page.waitForFunction(count=>document.querySelectorAll('#doc-list .document-open').length===count,n);
  }
  const samples=[];
  const files=page.locator('#doc-list .document-open');
  const titles=await files.evaluateAll(nodes=>nodes.map(n=>n.getAttribute('aria-label')));
  assert.ok(titles[0]&&titles[1]&&titles[0]!==titles[1]);
  for(let i=0;i<30;i++){
   const title=titles[i%2];
   const file=page.getByRole('button',{name:title,exact:true,disabled:false});
   const expected=title.includes('2')?2:1;
   await file.evaluate(node=>{window.start=performance.now();node.click();});
   await page.waitForFunction(count=>document.querySelectorAll('.paper .word').length===count&&
    document.querySelector('#canvas-loading').hidden,expected);
   const ms=await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>
    requestAnimationFrame(()=>resolve(performance.now()-window.start)))));
   samples.push(ms);
   await page.locator('#library').click();
   await page.locator('#library-screen').waitFor({state:'visible'});
  }
  samples.sort((a,b)=>a-b);
  console.log(JSON.stringify({engine:engine.name(),build,opens:samples.length,
   layoutStarts:await page.evaluate(()=>window.layoutStarts),
   medianMs:(samples[14]+samples[15])/2,p95Ms:samples[28]}));
 }finally{await browser.close();}
}
