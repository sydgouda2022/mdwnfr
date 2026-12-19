import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';

for(const [engine,width,height] of [[chromium,390,844],[webkit,1024,768]]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width,height},isMobile:true,hasTouch:true,serviceWorkers:'block'});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(45000);
  const find=selector=>page.locator(selector);
  const paste=text=>page.evaluate(value=>{
   const event=new Event('paste',{bubbles:true,cancelable:true});
   Object.defineProperty(event,'clipboardData',{value:{getData:type=>type==='text/plain'?value:''}});
   document.body.dispatchEvent(event);
  },text);
  const frames=n=>page.waitForFunction(n=>document.querySelectorAll('.cartouche-object').length===n,n,{timeout:90000});
  await page.goto('http://127.0.0.1:8123/');
  await page.waitForFunction(()=>document.querySelector('#create-document')?.disabled===false,null,{timeout:180000});
  await find('#create-document').click();
  await find('#keyboard-toggle').click();
  await find('#keys .key').filter({hasText:'𓇋'}).first().click();
  await find('[data-tab="bilaterals"]').click();
  await find('#keys .key').filter({hasText:'𓏠'}).first().click();
  assert.equal(await find('.cartouche-object').count(),0);
  await find('#suggestions button[aria-label^="Tutankhamun"]').first().click();
  await frames(1);
  await paste('𓇋𓏠𓈖 𓇳𓆣𓏥𓎟');
  await frames(2);
  assert.equal(await find('.word.selectable-item').count(),1);
  await find('#format-toggle').click();
  await find('#undo').click();
  await frames(1);
  await find('#redo').click();
  await frames(2);
  await find('#name-settings>summary').click();
  await find('#name-search').fill('Amun');
  assert.ok(await find('#name-scope').evaluate(el=>el.offsetWidth>=el.parentElement.clientWidth-2));
  const amun=find('#name-list [aria-label="Amun 𓇋𓏠𓈖"]');
  assert.equal(await amun.isChecked(),false);
  await amun.click();
  await page.waitForFunction(()=>document.querySelector('#name-list button')?.textContent==='Reset');
  await find('#name-existing').click();
  await frames(3);
  await find('#name-add>summary').click();
  await find('#name-label').fill('Custom name');
  await find('#name-signs').fill('𓅓 𓏏');
  await find('#name-save').click();
  await find('#name-list [aria-label="Custom name 𓅓𓏏"]').waitFor();
  await find('#format-toggle').click();
  await paste('𓅓 𓏏');
  await frames(4);
  assert.equal(await find('.cartouche-word').count(),5);
  await find('#format-toggle').click();
  if(!await find('#name-settings').evaluate(el=>el.open))await find('#name-settings>summary').click();
  await find('#name-scope').selectOption('device');
  await find('#name-search').fill('Horus');
  await find('#name-list [aria-label="Horus 𓅃𓅆"]').click();
  await page.waitForFunction(()=>document.querySelector('#name-notice').textContent.includes('Device defaults saved'));
  await find('#library').click();
  await find('#library-screen').waitFor({state:'visible'});
  await page.reload();
  await find('button.document-open').first().click({timeout:90000});
  await frames(4);
  await paste('𓅃𓅆 𓇋𓏠𓈖 𓅓𓏏');
  await frames(7);

  // A long following word wraps. The fitted name and both adjacent rules
  // must now reach the same baseline as the other complete columns.
  await find('#library').click();
  await find('#create-document').click();
  await find('#pages .paper').first().waitFor();
  await paste('𓅓 '.repeat(108)+'𓇋𓏠𓈖𓏏𓅱𓏏𓋹 '+'𓅓'.repeat(7)+' 𓅓'.repeat(72));
  await frames(1);
  const result=await find('#pages .cartouche-object').evaluate(frame=>{
   const page=frame.closest('.paper');
   const unit=parseFloat(page.style.height)/300;
   const end=node=>(parseFloat(node.style.top)+parseFloat(node.style.height))/unit;
   const center=node=>parseFloat(node.style.left)+parseFloat(node.style.width)/2;
   const nearest=[...page.querySelectorAll('.divider-line')].sort((a,b)=>
    Math.abs(center(a)-center(frame))-Math.abs(center(b)-center(frame))).slice(0,2);
   return {end:end(frame),edges:nearest.map(end),sides:nearest.map(n=>Math.sign(center(n)-center(frame))).sort()};
  });
  assert.deepEqual(result.sides,[-1,1]);
  for(const end of [result.end,...result.edges])assert.ok(Math.abs(end-282)<0.01,JSON.stringify(result));
  assert.deepEqual(errors,[]);
  console.log('PASS',engine.name(),width,'suggestion, paste, history, overrides, scan, custom name and reload');
 }finally{await browser.close();}
}
