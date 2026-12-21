// One-off end-to-end benchmark. The only input is a generated local document.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {chromium,webkit} from 'playwright';
import {exercise} from './engines.mjs';

const figures=JSON.parse(execFileSync('python',['-c',`
import sys,json
sys.path.insert(0,'core')
from mdwnfr.document import clipart
names=['bennu','ptah','djed-colored','isis','hapi-offerings','osiris','maat-winged','neper','hesat','osiris-black']
print(json.dumps([clipart(name,w) for name,w in zip(names,[43,34,25,31,42,37,65,32,51,42])]))
`],{encoding:'utf8'}));

async function buildRoll(art){
 const items=[], seen=new Set();
 const pool=[...'𓅓𓏏𓇋𓂋𓈖𓄿𓋴𓎛𓊪𓅱𓆓𓀀𓏺𓇳𓊹𓂝𓁹𓎡𓈙𓏤𓆑𓍿𓃀𓄂'];
 let seed=4701,glyphs=0;
 function random(n){ seed=(Math.imul(seed,1664525)+1013904223)>>>0; return Math.floor(seed/4294967296*n); }
 const words=Array.from({length:1500},()=>{
  const count=[1,1,1,1,2,2,2,2,3,4][random(10)];
  return Array.from({length:count},()=>pool[random(pool.length)]);
 });
 const id=n=>n.toString(16).padStart(32,'0');
 let serial=0;
 for(let i=0;i<300000;i++){
  if(i%3000===0)items.push({...art[(i/3000)%art.length],id:id(++serial)});
  const signs=words[random(words.length)].slice();
  glyphs+=signs.length;
  seen.add(signs.join(''));
  items.push({type:'word',id:id(++serial),signs,symbol_ids:signs.map(()=>id(++serial)),color:i%107===0?'#af3020':'#192433',bold:i%53===0,lexicon_ref:null});
 }
 const doc={schema:1,id:'roll-300k',name:'Illustrated stress test',surface:'papyrus',direction:'rtl',revision:0,
  font_size_pt:15,papyrus_height_mm:300,margins_mm:{left:18,right:18,top:18,bottom:18},items,relations:[],
  style_profile:{id:'book-of-dead-rubrics-v1',name:'Book of the Dead · rubric roles (custom grid)',period:'book-of-dead',
   status:'custom',grid_rows:20,reference_unit_mm:15,divider_policy:'occupied-columns'}};
 const {save}=await import('/storage.js');
 const size=new TextEncoder().encode(JSON.stringify(doc)).length;
 const t=performance.now();
 await save(doc,null);
 return {last:doc.items.at(-1).id,items:doc.items.length,glyphs,unique:seen.size,size,ms:Math.round(performance.now()-t)};
}
for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch({headless:true});
 const page=await browser.newPage({viewport:{width:1024,height:768},serviceWorkers:'block'});
 const log=(label,data)=>console.log('ROLL300',engine.name(),label,JSON.stringify(data));
 page.on('console',msg=>{if(msg.text().startsWith('ROLL300'))console.log(msg.text())});
 page.on('pageerror',e=>log('pageerr',e.message));
 page.on('crash',()=>log('crashed',true));
 let peak=0,base=0;
 function rss(){
  const lines=execFileSync('ps',['-eo','rss=,comm='],{encoding:'utf8'}).trim().split('\n');
  const mb=Math.round(lines.filter(s=>/chrome|headless|MiniBrowser|WebKit|^\s*\d+\s+pw_run/i.test(s)).reduce((s,x)=>s+parseInt(x),0)/1024);
  peak=Math.max(mb,peak);return mb;
 }
 const timer=setInterval(rss,750);
 try{
  page.setDefaultTimeout(145000);
  await page.addInitScript(()=>{
   window.metrics=[];window.requests=new Map();
   const Native=Worker;
   window.Worker=class extends Native {
    constructor(...args){
     super(...args);
     const work=new Map(); this.work=work;
     this.addEventListener('message',({data:d})=>{
      if(!work.has(d.id))return;
      const [op,start]=work.get(d.id);work.delete(d.id);
      const rec={op,ms:Math.round(performance.now()-start),rev:d.revision,columns:d.layout?.pages[0]?.column_count,
       mode:d.sync_mode||d.detail_mode,range:[d.start,d.end],error:d.error};
      window.metrics.push(rec);
      if(!d.ok||op==='layout_open'||op==='session_open'||op==='layout_sync')console.log('ROLL300 rpc',JSON.stringify(rec));
     });
    }
    postMessage(m,...rest){
     if(m.id!==undefined)this.work.set(m.id,[m.method,performance.now()]);
     const started=performance.now();
     const res=super.postMessage(m,...rest);
     if(window.steps&&['layout_open','session_open'].includes(m.method))
      steps.push([m.method,Math.round(started-t0),Math.round(performance.now()-t0)]);
     return res;
    }
   };
   window.startMark=()=>{window.steps=[];window.metrics=[];window.t0=performance.now()};
   window.finishMark=async()=>{
    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
    const nodes=document.querySelectorAll('.paper .word');
    return {ms:Math.round(performance.now()-window.t0),words:document.querySelector('#wordcount').textContent,
      mounted:nodes.length,first:nodes[0]?.dataset.index,last:nodes[nodes.length-1]?.dataset.index,
      figures:document.querySelectorAll('.paper .clipart-object').length,metrics:window.metrics};
   };
  });
  await page.goto('http://127.0.0.1:8123/');
  await page.waitForFunction(()=>!document.querySelector('#create-document').disabled);
  log('config',{art:figures.length,build:await page.locator('meta[name="mdwnfr-build"]').getAttribute('content'),browser:browser.version()});
  const fixture=await page.evaluate(buildRoll,figures);
  log('seed',fixture);assert.equal(fixture.items,300100);
  await page.reload();
  const card=page.locator('.document-open:enabled').first();
  await card.waitFor();
  base=rss();log('baseMiB',base);
  log('reloadToOpenEnabled',await page.evaluate(()=>Math.round(performance.now())));
  let expected;
  for(const stage of ['cold','cached']){
   await card.evaluate(b=>{startMark();b.click()});
   await page.waitForFunction(()=>document.querySelector('.opening-view .word[data-index="1"]'));
   const info=await page.evaluate(async()=>{
    // A user cannot tap the next control until the browser presents it.
    async function painted(name){
     const t=performance.now();
     const first=await new Promise(r=>requestAnimationFrame(()=>r(performance.now())));
     await new Promise(r=>requestAnimationFrame(r));
     steps.push([name,Math.round(t-t0),Math.round(first-t0),Math.round(performance.now()-t0)]);
    }
    const host=document.querySelector('.opening-view');
    const word=host.querySelector('.word[data-index="1"]');
    const before=word.getAttribute('aria-label').slice(5);
    const mode=host.dataset.mode;
    const box=word.getBoundingClientRect();
    if(host.inert||!box.width||box.right<0||box.left>=innerWidth)throw Error('Word not interactive');
    await painted('paper');
    word.click();
    await painted('menu');
    if(!word.classList.contains('selected'))throw Error('Word not selected');
    document.querySelector('#word-action-edit').click();
    await painted('keyboard');
    const key=document.querySelector('#keys .key');
    key.click();
    const now=performance.now();
    await painted('spelling');
    const choice=document.querySelector('#suggestions .user-choice');
    if(!choice||document.querySelector('#keyboard-panel').hidden)throw Error('No active keyboard');
    const after=choice.querySelector('.facing-sequence').textContent;
    const precheck=!window.metrics.some(m=>m.op==='session_open');
    const tap=performance.now();
    choice.click();
    const submittedMs=Math.round(performance.now()-t0);
    const ink=word.querySelector('.opening-ink[data-edge="replace"]');
    if(ink?.textContent!==after||getComputedStyle(word.querySelector('svg')).visibility!=='hidden')
     throw Error('Missing inline pending spelling');
    const inlineMs=Math.round(performance.now()-tap);
    await painted('pending');
    const rect=ink.getBoundingClientRect(),area=document.querySelector('#canvas-area').getBoundingClientRect();
    const keyboard=document.querySelector('#keyboard-panel').getBoundingClientRect();
    const visible=ink.isConnected&&rect.width>0&&rect.height>0&&rect.right>area.left&&rect.left<area.right&&
     rect.bottom>area.top&&rect.top<Math.min(keyboard.top,area.bottom)&&getComputedStyle(ink).visibility==='visible';
    const shown=performance.now();
    return {before,after,mode,precheck,inputMs:Math.round(now-t0),submittedMs,inlineMs,
     frameMs:Math.round(shown-tap),visibleMs:Math.round(shown-t0),visible,
     beforeValidation:!window.metrics.some(m=>m.op==='session_open'),
     bounds:[rect.x,rect.y,rect.width,rect.height,keyboard.top,area.top,area.bottom]};
   });
   log(stage+'Steps',await page.evaluate(()=>steps));
   log(stage+'Input',info);
   assert.ok(info.visible&&info.beforeValidation,JSON.stringify(info));
   if(expected)assert.equal(info.before,expected);
   assert.notEqual(info.after,info.before);expected=info.after;
   await page.waitForFunction(spelling=>document.querySelector('#pages .word[data-index="1"]')?.getAttribute('aria-label')==='Word '+spelling,expected);
   assert.equal(await page.locator('.opening-ink').count(),0);
   log(stage+'Updated',await page.evaluate(async()=>({duringOpen:!!document.querySelector('.opening-view'),...await finishMark()})));
   await page.waitForFunction(()=>document.querySelector('#state').textContent.includes('Saved locally'));
   log(stage+'Saved',await page.evaluate(()=>Math.round(performance.now()-t0)));
   await page.waitForFunction(spelling=>!document.querySelector('.opening-view')&&document.querySelector('#pages .word[data-index="1"]')?.getAttribute('aria-label')==='Word '+spelling,expected);
   log(stage+'Layout',await page.evaluate(()=>finishMark()));
   if(stage==='cold'){
    const part=await page.evaluate(async()=>{
     const {list,readLayoutPart}=await import('/storage.js');
     for(let i=0;i<220;i++){
      const summary=(await list())[0];
      if(summary?.opening_part&&summary.layout_bytes>5000000){
       return [summary.opening_part,(await readLayoutPart(summary.id,'map'))?.bytes];
      }
      await new Promise(r=>setTimeout(r,100));
     }
    });
    log('storedLayout',part);
   }
   await page.locator('#library').click();await card.waitFor();
  }
  await page.reload();await card.waitFor();
  await card.evaluate(b=>{startMark();b.click()});
  await page.waitForFunction(spelling=>document.querySelector('#pages .word[data-index="1"]')?.getAttribute('aria-label')==='Word '+spelling,expected);
  log('reloadedMs',await page.evaluate(()=>Math.round(performance.now()-t0)));
  await page.waitForFunction(()=>!document.querySelector('.opening-view')&&document.querySelector('#pages .word'));
  await page.locator('#library').click();await card.waitFor();
  const check=await page.evaluate(async()=>{
   const d=await (await import('/storage.js')).load('roll-300k');
   return {revision:d.revision,words:d.items.filter(w=>w.type==='word').length,art:d.items.filter(w=>w.type==='clipart').length,signs:d.items[1].signs.join(''),first:d.items[1].id,last:d.items.at(-1).id};
  });
  log('verified',check);assert.equal(check.revision,2);assert.equal(check.signs,expected);
  assert.equal(check.words,300000);assert.equal(check.art,100);
  assert.equal(check.first,'2'.padStart(32,'0'));
  assert.equal(check.last,fixture.last);
 }catch(e){
  log('failure',e.message);
  await page.evaluate(()=>[document.querySelector('#state').textContent,document.querySelector('#library-error').textContent,window.metrics.slice(-4)]).then(d=>log('state',d)).catch(()=>{});
  throw e;
 }finally{clearInterval(timer);log('peakBrowserRSSMiB',{base,peak});await browser.close()}
}
