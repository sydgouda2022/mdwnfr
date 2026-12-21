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
 return {items:doc.items.length,glyphs,unique:seen.size,size,ms:Math.round(performance.now()-t)};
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
     return super.postMessage(m,...rest);
    }
   };
   window.startMark=()=>{window.metrics=[];window.t0=performance.now()};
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
  const runOpen=async label=>{
   await card.evaluate(b=>{startMark();b.click()});
   const result=await page.evaluate(async()=>{
    const until=performance.now()+30000;
    while(performance.now()<until){
     await new Promise(requestAnimationFrame);
     const host=document.querySelector('.opening-view');
     if(!host&&document.querySelector('#pages .word'))return {skipped:true};
     if(!host)continue;
     const scroller=host.querySelector('.opening-scroll');
     await new Promise(requestAnimationFrame);
     const v=scroller.getBoundingClientRect();
     const shown=[...host.querySelectorAll('.register-word')].filter(el=>{
      const b=el.getBoundingClientRect();
      return b.width>0&&b.bottom>v.top&&b.top<v.bottom&&b.left<v.right&&b.right>v.left;
     });
     return {ms:Math.round(performance.now()-window.t0),mode:host.dataset.mode,visible:shown.length,art:host.querySelectorAll('.clipart-image').length,first:shown[0]?.dataset.childId};
    }
    return {timeout:true};
   });
   log(label+'Readable',result);
   await page.waitForFunction(()=>document.querySelector('.paper .word')&&document.querySelector('#canvas-loading').hidden);
   const m=await page.evaluate(()=>finishMark());
   log(label+'FirstMatches',await page.evaluate(id=>id===document.querySelector('#pages .word')?.dataset.id,result.first));
   log(label,{...m,rss:rss()});assert.equal(m.words,'300000 words');assert.ok(m.mounted<300000);
  };
  const scroll=async fraction=>{
   await page.evaluate(f=>{const area=document.querySelector('#canvas-area');window.prev=document.querySelector('.paper');startMark();area.scrollLeft=f*(area.scrollWidth-area.clientWidth)},fraction);
   await page.waitForFunction(()=>!window.prev.isConnected&&document.querySelector('.paper .word'));
   log('jump-'+fraction,await page.evaluate(()=>finishMark()));
  };
  await runOpen('first');
  const stored=await page.evaluate(async()=>{
   const {list}=await import('/storage.js');
   const deadline=performance.now()+25000;
   while(performance.now()<deadline){
    const info=(await list()).find(d=>d.id==='roll-300k');
    if(info?.opening_part)return {part:info.opening_part,bytes:info.layout_bytes};
    await new Promise(resolve=>setTimeout(resolve,50));
   }
   return {};
  });
  log('cached',stored);
  await page.locator('#library').click();await card.waitFor();
  await runOpen('reopen');
  await page.locator('#library').click();await card.waitFor();
  await page.reload();await card.waitFor();
  log('restartToOpenEnabled',await page.evaluate(()=>Math.round(performance.now())));
  await runOpen('restart');
  for(const fraction of [.5,0,1,0])await scroll(fraction);
  await page.locator('.word[data-index="300099"]').waitFor();
  await page.locator('#keyboard-toggle').click();
  await page.locator('#word-suggestions-toggle').click();
  const keys=await page.evaluate(()=>{
   const key=document.querySelector('#keys .key'),times=[];
   startMark();
   for(let i=0;i<10;i++){
    const start=performance.now();key.click();
    const submit=document.querySelector('#suggestions .user-choice');
    if(!submit)throw Error('Missing word choice');
    times.push(performance.now()-start);submit.click();
   }
   return times.sort((a,b)=>a-b);
  });
  log('keyFeedbackMs',keys);
  await page.waitForFunction(()=>document.querySelector('#wordcount').textContent==='300010 words');
  log('tenCommitted',await page.evaluate(()=>finishMark()));
  await page.waitForFunction(()=>document.querySelector('.word[data-index="300109"]')&&document.querySelector('#state').textContent.includes('Saved locally'));
  log('tenPaintedAndSaved',{...await page.evaluate(()=>finishMark()),rss:rss()});
  await page.locator('#library').click();await card.waitFor();
  const count=await page.evaluate(async()=>(await (await import('/storage.js')).list())[0].word_count);
  assert.equal(count,300010);log('persistedWords',count);
 }catch(e){
  log('failure',e.message);
  await page.evaluate(()=>[document.querySelector('#state').textContent,document.querySelector('#library-error').textContent,window.metrics.slice(-4)]).then(d=>log('state',d)).catch(()=>{});
  throw e;
 }finally{clearInterval(timer);log('peakBrowserRSSMiB',{base,peak});await browser.close()}
}
