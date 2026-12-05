import assert from 'node:assert/strict';
import {chromium,webkit} from 'playwright';

const base=process.env.MDWNFR_QA_URL||'http://127.0.0.1:8123/';
const engines=(process.env.MDWNFR_QA_ENGINES||'chromium,webkit').split(',');
const results=[];
for(const engineName of engines){
 const browser=await ({chromium,webkit}[engineName]).launch({headless:true});
 try{
  for(const viewport of [{width:390,height:844},{width:1024,height:768}]){
   const context=await browser.newContext({viewport,isMobile:true,hasTouch:true,serviceWorkers:'block'});
   // Exercise the Safari-style denied-system-clipboard path deliberately.
   // Native clipboard events are tested separately below, without mocking Python.
   await context.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{
    writeText:async()=>{throw new DOMException('Not allowed','NotAllowedError');},
    readText:async()=>{throw new DOMException('Not allowed','NotAllowedError');}
   }}));
   const page=await context.newPage();
   const errors=[];page.on('pageerror',e=>errors.push(e.message));
   page.setDefaultTimeout(45000);
   const count=async n=>{
    await page.waitForFunction(n=>document.getElementById('wordcount')?.textContent===n+' '+(n===1?'word':'words'),n,{timeout:90000});
    // The Python layout worker publishes asynchronously after the transaction.
    await page.waitForFunction(n=>document.querySelectorAll('.word').length===n,n,{timeout:90000});
   };
   const shortcut=async(letter,{meta=false,shift=false,key='ش'}={})=>page.evaluate(({letter,meta,shift,key})=>{
    document.dispatchEvent(new KeyboardEvent('keydown',{code:'Key'+letter,key,ctrlKey:!meta,metaKey:meta,shiftKey:shift,bubbles:true,cancelable:true}));
   },{letter,meta,shift,key});
   const pasteText=async text=>page.evaluate(text=>{
    const transfer=new DataTransfer();transfer.setData('text/plain',text);
    document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:transfer,bubbles:true,cancelable:true}));
   },text);
   const closeFormat=async()=>{if(await page.locator('#format-panel').isVisible())await page.locator('#wordcount').click();};
   // A continuous papyrus can be narrower than 110 CSS px, or wider
   // than the viewport. Find a real visible blank point, not a hard-coded
   // page-local offset that may lie outside its transformed surface.
   const blankPoint=async()=>{
    await page.waitForFunction(()=>{
     const paper=document.querySelector('#pages > .page-shell > .paper');
     return paper&&paper.getBoundingClientRect().width>0;
    },null,{timeout:90000});
    const point=await page.evaluate(()=>{
     const paper=document.querySelector('#pages > .page-shell > .paper');
     const p=paper.getBoundingClientRect(),v=document.getElementById('canvas-area').getBoundingClientRect();
     const left=Math.max(p.left,v.left,0)+3,right=Math.min(p.right,v.right,innerWidth)-3;
     const top=Math.max(p.top,v.top,0)+3,bottom=Math.min(p.bottom,v.bottom,innerHeight)-3;
     const words=[...paper.querySelectorAll('.word')].map(el=>el.getBoundingClientRect());
     for(let y=bottom-10;y>top;y-=8)for(let x=(left+right)/2;x<right;x+=5){
      if(document.elementFromPoint(x,y)!==paper)continue;
      if(words.every(b=>Math.hypot(Math.max(b.left-x,0,x-b.right),Math.max(b.top-y,0,y-b.bottom))>20))return {x,y};
     }
     return null;
    });
    assert.ok(point,'A real blank point must be available on the visible papyrus');
    return point;
   };
   const clickBlank=async()=>{
    const point=await blankPoint();await page.mouse.click(point.x,point.y);
    assert.equal(await page.locator('#selection-summary').textContent(),'No selection');
   };
   const hold=async(locator,at=null)=>{
    // Reflow swaps whole page nodes; a word can disappear momentarily
    // between a style transaction and the next layout detail receipt.
    let box=null;
    for(let attempt=0;attempt<8&&!box;attempt++){
     await locator.waitFor({state:'visible',timeout:90000});
     box=await locator.boundingBox();
     if(!box)await page.waitForTimeout(100);
    }
    assert.ok(box,'The selected word must become visible after reflow');
    const point={pointerId:71,pointerType:'touch',isPrimary:true,button:0,buttons:1,clientX:at?.x??box.x+box.width/2,clientY:at?.y??box.y+box.height/2};
    await locator.dispatchEvent('pointerdown',point);
    await page.locator('#edit-menu').waitFor({state:'visible'});
    await locator.dispatchEvent('pointerup',{...point,buttons:0});
   };
   try{
    await page.goto(base,{waitUntil:'domcontentloaded'});
    await page.locator('#create-document').waitFor({state:'visible'});
    await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
    await page.locator('#create-document').click();
    await page.locator('#editor-screen').waitFor({state:'visible'});
    assert.equal(await page.locator('#papyrus-height').inputValue(),'300','New papyri start at 300 mm');
    await pasteText('𓅓𓏏 𓈖 𓂋');await count(3);
    await page.locator('.word').first().waitFor({state:'visible'});
    await page.locator('.word').first().click();
    await page.locator('#format-toggle').click();
    const layout=await page.evaluate(()=>{
     const panel=document.getElementById('format-panel'),r=panel.getBoundingClientRect();
     const groups=[...document.querySelectorAll('[data-format-group]')].map(x=>x.dataset.formatGroup);
     const bad=[...document.querySelectorAll('#format-main .format-control,#font-family,#document-style,#papyrus-height')]
      .filter(el=>!el.hidden&&el.getClientRects().length).map(el=>({id:el.id,r:el.getBoundingClientRect()}))
      .filter(({r})=>r.width<43.9||r.height<43.9).map(({id,r})=>({id,width:r.width,height:r.height}));
     return {groups,width:r.width,left:r.left,right:r.right,top:r.top,bottom:r.bottom,bad,viewport:{width:innerWidth,height:innerHeight}};
    });
    assert.deepEqual(layout.groups,['colors','history','font','surface','insert']);
    assert.equal(await page.locator('#format-panel #surface').count(),0,'Paper size must not be an authoring option');
    assert.equal(await page.locator('#format-panel #papyrus-height').count(),1);
    assert.equal(await page.locator('#format-panel #grid-rows,#format-panel #papyrus-margin,#format-panel #font-size,#format-panel #bold').count(),0);
    assert.match(await page.locator('#document-style option:checked').textContent(),/Middle Kingdom/);
    assert.equal(await page.locator('#pages-panel,#pages-toggle').count(),0,'Continuous papyrus has no Pages panel');
    assert.ok(layout.width<=260,'The inspector must be slim');
    assert.ok(layout.left>=0&&layout.right<=viewport.width&&layout.top>=0&&layout.bottom<=viewport.height);
    assert.deepEqual(layout.bad,[],'All editing targets must be at least 44 CSS px');
    assert.equal(await page.locator('#font-family').inputValue(),'hieroglyphic');
    assert.equal(await page.locator('#font-family option').count(),1);
    await page.locator('#color-picker').click();
    await page.locator('#format-colors').waitFor({state:'visible'});
    assert.equal(await page.locator('#format-main').isVisible(),false,'Colors replace the same inspector');
    assert.equal(await page.locator('.egyptian-swatch').count(),24);
    const small=await page.locator('.egyptian-swatch').evaluateAll(els=>els.filter(el=>{const r=el.getBoundingClientRect();return r.width<43.9||r.height<43.9;}).length);
    assert.equal(small,0,'Egyptian color choices need finger-sized targets');
    await page.locator('.egyptian-swatch[data-color="#1f4ba8"]').click();
    await page.waitForFunction(()=>{const t=document.querySelector('.word .glyph-ink-svg text');return t&&getComputedStyle(t).fill==='rgb(31, 75, 168)';});
    await page.locator('#color-back').click();
    assert.equal(await page.locator('#format-main').isVisible(),true);
    // Rubric is semantic and does not destroy the chosen underlying color.
    await page.locator('#heading-role').selectOption('rubric');
    await page.waitForFunction(()=>document.querySelector('.word')?.dataset.heading==='rubric'&&document.querySelector('.word .glyph-ink-svg text')?.getAttribute('fill')==='#ac2533');
    await page.locator('#heading-role').selectOption('');
    await page.waitForFunction(()=>!document.querySelector('.word')?.dataset.heading&&document.querySelector('.word .glyph-ink-svg text')?.getAttribute('fill')==='#1f4ba8');
    await closeFormat();
    await shortcut('B');
    assert.equal(await page.locator('#bold,#word-action-bold').count(),0);
    // Touch menu includes semantic linking and a real Cut can be undone.
    await hold(page.locator('.word').first());
    // Shortcut hints vary by platform, so assert semantic labels separately.
    assert.deepEqual(await page.locator('#edit-menu button').evaluateAll(els=>els.map(x=>x.getAttribute('aria-label'))),['Cut','Copy','Paste','Select all','Link','Unlink','Delete selection']);
    await page.locator('#cut-selection').click();await count(2);
    assert.equal(await page.locator('#edit-menu').isVisible(),false);
    await shortcut('Z',{meta:true});await count(3);
    // Physical codes must continue to work with a non-Latin e.key.
    await shortcut('A');
    assert.equal(await page.locator('#selection-summary').textContent(),'3 selected');
    await shortcut('C');
    await page.waitForFunction(()=>document.getElementById('state').textContent.includes('Copied inside'));
    await clickBlank();
    assert.equal(await page.locator('#selection-summary').textContent(),'No selection');
    await shortcut('V',{meta:true});await count(6);
    const ids=await page.locator('.word').evaluateAll(els=>els.map(x=>x.dataset.id));
    assert.equal(new Set(ids).size,6,'Pasting creates fresh stable object identities');
    const blueWords=await page.locator('.word').evaluateAll(els=>els.filter(el=>{
     const text=el.querySelector('.glyph-ink-svg text');return text&&getComputedStyle(text).fill==='rgb(31, 75, 168)';
    }).length);
    assert.equal(blueWords,2,'The rich internal clipboard preserves color across paste');
    await shortcut('A',{meta:true});await shortcut('X');await count(0);
    await shortcut('Z');await count(6);
    await shortcut('A');
    await page.keyboard.press('Backspace');await count(0);
    await shortcut('Z');await count(6);
    await shortcut('A');
    await page.keyboard.press('Delete');await count(0);
    await shortcut('Z');await count(6);
    // Native clipboard events work for external Unicode; foreign text is rejected atomically.
    await clickBlank();
    await pasteText('latin');
    await page.waitForFunction(()=>document.getElementById('state').textContent.includes('Paste only accepts'));
    await count(6);
    // A *native* clipboard paste is always plain Unicode. Repeated text must
    // never inherit the cached rich styles of a previously copied word.
    await page.locator('.word').first().click();
    await shortcut('C'); // Browser clipboard is denied; internal copy is styled.
    await clickBlank();
    await pasteText('𓅓𓏏'); // Exact spelling of the copied blue word.
    await count(7);
    const blueAfterNativePaste=await page.locator('.word').evaluateAll(els=>els.filter(el=>{
     const t=el.querySelector('.glyph-ink-svg text');
     return t&&getComputedStyle(t).fill==='rgb(31, 75, 168)';
    }).length);
    assert.equal(blueAfterNativePaste,2,'Native clipboard provenance must not paste a styled internal object');
    await shortcut('Z');await count(6);
    // A native rich MdwNfr fragment DOES preserve styles, but must receive
    // fresh persistent object identities rather than trusting clipboard IDs.
    await page.evaluate(()=>{
     const transfer=new DataTransfer();
     transfer.setData('text/plain','𓅓');
     transfer.setData('application/x-mdwnfr-fragment+json',JSON.stringify({
      format:'mdwnfr-fragment-v1',objects:[{type:'word',id:'external-object-id',
       signs:['𓅓'],color:'#ac2533',bold:true,lexicon_ref:null}]
     }));
     document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:transfer,bubbles:true,cancelable:true}));
    });
    await count(7);
    const richPaste=await page.locator('.word').evaluateAll(els=>({
     ids:els.map(el=>el.dataset.id),
     red:els.filter(el=>{
      const t=el.querySelector('.glyph-ink-svg text');
      return t&&getComputedStyle(t).fill==='rgb(172, 37, 51)';
     }).length
    }));
    assert.equal(richPaste.ids.includes('external-object-id'),false,'Clipboard object IDs must be replaced');
    assert.equal(richPaste.red,1,'Private native clipboard format must preserve formatting');
    await shortcut('Z');await count(6);
    // On a blank insertion point the touch menu still offers Paste and Select All.
    await hold(page.locator('.paper'),await blankPoint());
    assert.equal(await page.locator('#cut-selection').isEnabled(),false);
    assert.equal(await page.locator('#copy-selection').isEnabled(),false);
    assert.equal(await page.locator('#paste-selection').isEnabled(),true);
    await page.locator('#select-all').click();
    assert.equal(await page.locator('#selection-summary').textContent(),'6 selected');
    // Native form fields retain their own Select All shortcut.
    await page.locator('#format-toggle').click();
    const before=await page.locator('#selection-summary').textContent();
    await page.locator('#papyrus-height').focus();await page.keyboard.press('Control+a');
    assert.equal(await page.locator('#selection-summary').textContent(),before);
    await closeFormat();
    await page.locator('#library').click();
    await page.locator('#library-screen').waitFor({state:'visible'});
    await page.reload({waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>document.getElementById('create-document')?.disabled===false,null,{timeout:180000});
    await page.locator('.document-open').first().click();await count(6);
    assert.equal(await page.locator('#papyrus-height').inputValue(),'300');
    // Authoring remains continuous as the papyrus grows and changes height.
    await clickBlank();
    await pasteText(Array(40).fill('𓅓').join(' '));await count(46);
    await page.locator('#format-toggle').click();
    await page.locator('#papyrus-height').fill('240');
    await page.locator('#papyrus-height').press('Tab');
    await page.waitForFunction(()=>document.getElementById('papyrus-height')?.value==='240'&&document.querySelectorAll('#pages > .page-shell').length===1,null,{timeout:90000});
    assert.equal(await page.locator('#wordcount').textContent(),'46 words');
    assert.equal(await page.locator('#pages-panel,#pages-toggle,.page-overview-item').count(),0);
    assert.equal(await page.locator('#pages > .page-shell').count(),1,'A longer papyrus still uses a single continuous writing surface');
    assert.equal(await page.locator('#zoom').inputValue(),'fit-height');
    assert.deepEqual(errors,[]);
    console.log('PASS:',engineName,viewport.width+'x'+viewport.height,'touch menu, clipboard, colors, delete/undo, reopen');
    results.push({engine:engineName,viewport,commands:'cut/copy/paste/select-all/delete',persistence:true,targets:'44px minimum'});
   }finally{await context.close();}
  }
 }finally{await browser.close();}
}
console.log('Touch editing acceptance:',JSON.stringify(results));
