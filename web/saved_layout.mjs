// Private to the layout worker. Only the local DB can supply a checkpoint.
// No imported drawing data or portable document field enters this path.
import {readLayoutPart,writeLayoutPart} from './storage.js';
import {materializeWindow} from './layout_detail.mjs';

const validBuild=build=>/^[a-f0-9]{16}$/.test(build);
const partName=(method,p)=>method==='layout_page'?'page:'+p.index:
 'columns:'+p.index+':'+p.start+':'+p.limit;
async function fingerprint(key,part,text){
 const bytes=new TextEncoder().encode(JSON.stringify([key.id,key.revision,key.saveKey,key.build,part])+'\n'+text);
 const digest=await crypto.subtle.digest('SHA-256',bytes);
 return {bytes:bytes.length,hash:Array.from(new Uint8Array(digest)).join('.')};
}
async function read(key,part){
 const saved=await readLayoutPart(key.id,part);
 if(!saved||typeof saved.text!=='string')return null;
 if((await fingerprint(key,part,saved.text)).hash!==saved.hash)return null;
 return JSON.parse(saved.text);
}
// Only a drawing from the exact save and build can be shown before the
// worker finishes validating the full map. Never adopt it as editable state.
export async function readOpeningDrawing(key,part){
 if(!validBuild(key.build)||!/^columns:0:0:[0-9]+$/.test(part))return null;
 const drawing=await read(key,part);
 if(drawing?.document_id!==key.id||drawing.revision!==key.revision||
    drawing.start!==0||drawing.page?.index!==0||!drawing.page.columns?.length)return null;
 return drawing.page;
}
async function write(key,part,text){
 const meta=await fingerprint(key,part,text);
 return writeLayoutPart(key,part,{...meta,text});
}

export function savedLayout(handler){
 let key=null,haveMap=false,previous=null;
 const pending=new Map();
 function clear(){
  key=null;haveMap=false;previous=null;pending.clear();
 }
 async function open(payload,identity,openingJSON){
  clear();
  if(!identity||!validBuild(identity.build)||payload.metrics||!payload.summary_only)return null;
  const {id,revision}=payload.document;
  const candidate={id,revision,...identity};
  try{
   const stored=await read(candidate,'map');
   if(!stored?.ok||!stored.snapshot)return null;
   const answer=JSON.parse(handler(JSON.stringify({method:'layout_resume',
    document:payload.document,snapshot:stored.snapshot}),openingJSON));
   if(!answer.ok)return null;
   key=candidate;haveMap=true;
   return answer;
  }catch{return null;}
 }
 async function detail(method,payload){
  if(!haveMap||payload.document_id!==key.id||payload.revision!==key.revision)return null;
  try{
   const saved=await read(key,partName(method,payload));
   if(!saved||saved.document_id!==key.id||saved.revision!==key.revision||
      saved.page?.index!==payload.index||!Array.isArray(saved.page.columns))return null;
   // A token belongs to one in-memory Python session. Never replay it.
   previous=null;
   return {...saved,ok:true,detail_mode:'saved_drawing'};
  }catch{return null;}
 }
 function capture(method,payload,result){
  try{
   const page=method==='layout_page'?result.page:materializeWindow(result,previous);
   if(method==='layout_columns')previous={page,token:result.window_token};
   const part=partName(method,payload);
   pending.set(part,{document_id:result.document_id,revision:result.revision,page,
    start:result.start,end:result.end,total_columns:result.total_columns});
   // Bound temporary memory while an autosave is outstanding.
   if(pending.size>8)pending.delete(pending.keys().next().value);
  }catch{previous=null;}
 }
 function changed(){
  key=null;haveMap=false;pending.clear();
  // The next Python delta can still refer to the last visible window.
 }
 async function persist(identity){
  if(!validBuild(identity.build))return;
  const entries=[...pending].filter(([,d])=>d.document_id===identity.id&&d.revision===identity.revision);
  if(!entries.length)return;
  const {id,revision}=identity;
  if(!haveMap){
   // A long roll can take seconds to serialize. Publish its small opening
   // drawing first so an immediate reopen can read it independently.
   const first=entries.find(([part,d])=>part.startsWith('columns:0:0:')&&d.total_columns>512);
   if(first&&await write(identity,first[0],JSON.stringify(first[1]))){
    pending.delete(first[0]);
    entries.splice(entries.indexOf(first),1);
   }
   const text=handler(JSON.stringify({method:'layout_checkpoint',document_id:id,revision}));
   if(!JSON.parse(text).ok||!await write(identity,'map',text))return;
   key=identity;haveMap=true;
  }
  if(key.id!==id||key.revision!==revision||key.saveKey!==identity.saveKey||key.build!==identity.build)return;
  for(const [part,detail] of entries){
   pending.delete(part);
   await write(identity,part,JSON.stringify(detail));
  }
 }
 return {open,detail,capture,changed,clear,persist};
}
