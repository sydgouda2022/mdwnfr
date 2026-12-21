import {filterLibrary,libraryInput,libraryGestures,fixedViewport} from './library.mjs';
import {readOpeningDrawing} from './saved_layout.mjs';
import {installFigureGroup} from './figure_group.mjs';
import {checkRaster,checkBackupDepth} from './import_limits.mjs';
import {installStripNavigation} from './keyboard_navigation.mjs';
import {createLayoutDetailGuard,materializeWindow} from './layout_detail.mjs';
import {save,load,loadForEditor,list,listTrash,moveToTrash,restoreSelected,emptyTrash,markOpened,setPinned,checkName,nextUntitled,loadProfile,updateProfile,updateDocumentIndex} from './storage.js';
import {createKeyboardFromData} from './vendor/hieroglyphic/keyboard_api.mjs';
import {OTHER_SIGNS} from './keyboard_extra.mjs';
import {NO_MIRROR_HIEROGLYPHS,mirrorSign,reverseVisualQuadrat} from './hieroglyph_facing.mjs';
import {buildEgyptianPalette,normalizeColour,installTablePicker} from './editor_controls.mjs';

/* All document and typesetting decisions go through the Python RPC worker.
   JavaScript owns only interaction state, local persistence, and DOM drawing. */
const $=id=>document.getElementById(id);
const pxmm=96/25.4;
const signKeyboard=createKeyboardFromData();
const glyphGroups={unilaterals:signKeyboard.getSigns('uni'),bilaterals:signKeyboard.getSigns('bi'),trilaterals:signKeyboard.getSigns('tri'),others:OTHER_SIGNS};
const numerals=[...('𓏺𓏻𓏼𓏽𓏾𓏿𓐀𓐁𓐂')].map((sign,i)=>({sign,value:String(i+1)})).concat([
 {sign:'𓎆',value:'10'},{sign:'𓍢',value:'100'},{sign:'𓆼',value:'1,000'},
 {sign:'𓂭',value:'10,000'},{sign:'𓆐',value:'100,000'},{sign:'𓁨',value:'1,000,000'}]);
const worker=new Worker('/worker.js',{type:'module'});
// Separate Python layout worker: lengthy reflow never blocks document edits.
// Warm the runtime for a populated library without opening any document.
let layoutWorker=null,layoutRestarts=0,layoutIdleTimer=null;
function releaseLayoutWorker(){
 if(layoutIdleTimer!==null){clearTimeout(layoutIdleTimer);layoutIdleTimer=null;}
 if(layoutWorker){
  layoutWorker.onmessage=null;layoutWorker.onerror=null;
  layoutWorker.terminate();layoutWorker=null;
 }
 resetLayoutSynchronization();
}
function scheduleLayoutIdle(){
 if(layoutIdleTimer!==null)clearTimeout(layoutIdleTimer);
 layoutIdleTimer=setTimeout(()=>{
  layoutIdleTimer=null;
  // Free the second Pyodide runtime when all geometry jobs are idle.
  if(!layoutPending.size&&!layoutInFlight&&!queuedLayout)releaseLayoutWorker();
  else scheduleLayoutIdle();
 },45000);
}
function getLayoutWorker(){
 if(!layoutWorker){
  layoutWorker=new Worker('/worker.js?role=layout',{type:'module'});
  layoutWorker.onmessage=handleLayoutMessage;
  layoutWorker.onerror=handleLayoutError;
 }
 return layoutWorker;
}
let nextLayoutReq=0;const layoutPending=new Map();
let nextReq=0;const pending=new Map();
let ready=false,doc=null,selectedId=null,editingId=null,caretIndex=0;
let figureDigests={},draftStyles=[];
let artworkEntries=null,artworkById=new Map();
let insertDraft=null; // Python-projected temporary object; only Confirm may persist it.
let linkTarget=null; // {documentId,objectId}; UI choice, not persisted geometry
let selectedTableCell=null; // {tableId,row,column}; coordinates are UI-only
let localPath=[],localSelectedId=null,localWordEdit=false,localDocumentId=null,localFieldsKey=null;
let localCell=null,localNestedWrite=false;
let localRangeAnchor=null,localRangeFocus=null;
let linkPlacement=null;
let visualPickClickUntil=0;
let pendingLinkPick=null;
let linkDrag=null,linkHandleFrame=0;
// Selection endpoints are stable object IDs, never viewport coordinates.
let selectionAnchorId=null,selectionFocusId=null;
let internalClipboard=null;
const RICH_MIME='application/x-mdwnfr-fragment+json';
let suppressWordClick=false,suppressPaperClick=false;
let titleEntry=null;
let buffer=[],activeGroup='unilaterals',zoom=1,zoomChoice='fit-height',layoutVersion=0;
let personalEditingValue=null;
let alignInitialWritingSurface=false;
let queuedLayout=null,layoutInFlight=false;
// Python layout worker owns a revisioned shadow document. Ordinary edits send
// only editor-authorized deltas; never transfer the full document for reflow.
let layoutSyncedId=null,layoutSyncedRevision=null,layoutDeltas=[];
function resetLayoutSynchronization(){
 layoutSyncedId=null;layoutSyncedRevision=null;layoutDeltas=[];
}

// Learned spelling preferences stay local; ranking belongs to the headless keyboard API.
const emptyProfile=()=>({id:'profile',global_choices:{},document_choices:{},personal_entries:[]});
let writingProfile=emptyProfile(),profileSaveQueue=Promise.resolve();
let keyboardWorker=null,keyboardRequest=0;
const keyboardPending=new Map();
function keyboardSuggest(prefix,offset=0,limit=8){
 if(!keyboardWorker){
  keyboardWorker=new Worker('/keyboard-prediction-worker.mjs',{type:'module'});
  keyboardWorker.onmessage=({data})=>{
   const request=keyboardPending.get(data.id);if(!request)return;
   keyboardPending.delete(data.id);data.ok?request.resolve(data):request.reject(new Error(data.error));
  };
  keyboardWorker.onerror=event=>{
   for(const request of keyboardPending.values())request.reject(new Error(event.message||'Keyboard worker failed'));
   keyboardPending.clear();keyboardWorker.terminate();keyboardWorker=null;
  };
 }
 return new Promise((resolve,reject)=>{
  const id=++keyboardRequest;keyboardPending.set(id,{resolve,reject});
  keyboardWorker.postMessage({id,prefix,offset,limit,
   global_choices:writingProfile.global_choices,document_choices:docChoices(),
   personal_entries:writingProfile.personal_entries});
 });
}
// One device-wide UI preference, independent of document and lexicon data.
const SUGGESTIONS_PREF='mdwnfr-word-suggestions';
let wordSuggestionsEnabled=true;
try{wordSuggestionsEnabled=localStorage.getItem(SUGGESTIONS_PREF)!=='off';}catch{}

// Recognition runs in the editing worker at a committed word boundary.
let nameCatalog={},savingNames=false;
function deviceNames(){return writingProfile.cartouche_rules||{};}
function bookNames(){return doc?.cartouche_rules||{};}
function namesEnabled(){return bookNames().enabled??deviceNames().enabled??true;}
function mergedNames(device=false){
 const result={...nameCatalog};
 for(const rules of device?[deviceNames()]:[deviceNames(),bookNames()]){
  for(const [signs,entry] of Object.entries(rules.entries||{}))
   result[signs]={...result[signs],...entry};
 }
 return result;
}
function renderNames(){
 if(!doc||!$('name-settings').open)return;
 const device=$('name-scope').value==='device';
 const scope=device?deviceNames():bookNames();
 const mode=$('name-mode');
 mode.options[0].hidden=device;
 mode.options[0].textContent='Device default ('+(deviceNames().enabled===false?'off':'on')+')';
 mode.value=!device&&scope.enabled===undefined?'inherit':scope.enabled===false?'off':'on';
 const list=$('name-list'),query=$('name-search').value.trim().toLowerCase();
 const position=list.scrollTop;list.replaceChildren();
 const names=Object.entries(mergedNames(device));
 if(query)names.sort((a,b)=>Number(b[1].name.toLowerCase().startsWith(query))-Number(a[1].name.toLowerCase().startsWith(query)));
 for(const [signs,entry] of names){
  const category=entry.kind||'Personal';
  if(![entry.name,category,signs].join(' ').toLowerCase().includes(query))continue;
  const row=document.createElement('div'),label=document.createElement('label');
  const box=document.createElement('input');box.type='checkbox';box.checked=entry.enabled;
  box.setAttribute('aria-label',entry.name+' '+signs);
  box.onchange=()=>updateNames(rules=>{rules.entries[signs]={name:entry.name,enabled:box.checked};});
  const text=document.createElement('span'),kind=document.createElement('small'),glyphs=document.createElement('b');
  kind.textContent=category;glyphs.textContent=signs;
  text.append(entry.name,kind,glyphs);label.append(box,text);row.append(label);
  if(scope.entries?.[signs]){
   const reset=document.createElement('button');reset.type='button';
   reset.textContent=nameCatalog[signs]||(!device&&deviceNames().entries?.[signs])?'Reset':'Remove';
   reset.onclick=()=>updateNames(rules=>{delete rules.entries[signs];});
   row.append(reset);
  }
  list.append(row);
 }
 if(!list.children.length)list.textContent='No matching spellings';
 list.scrollTop=position;
 const existing=$('name-existing');
 existing.hidden=device;
 existing.disabled=!namesEnabled();
 existing.textContent=currentLocalRegister()?'Enclose names in this Level':'Enclose names in existing text';
}
async function updateNames(change){
 if(savingNames||!doc)return false;
 const device=$('name-scope').value==='device',id=doc.id,revision=doc.revision;
 const rules=structuredClone(device?deviceNames():bookNames());
 rules.entries??={};change(rules);
 savingNames=true;
 try{
  if(device){
   await rpc('validate_name_rules',{rules});
   await queueProfileChange({op:'cartouche-rules',rules});
  }else if(!await apply({op:'set_document',cartouche_rules:rules},
             ()=>doc?.id===id&&doc.revision===revision))throw Error('Could not save the name settings.');
  if(doc?.id===id){
   $('name-notice').textContent=device?'Device defaults saved.':'Document settings updated.';
   renderComposer();
  }
  return true;
 }catch(error){$('name-notice').textContent=error.message;return false;}
 finally{savingNames=false;renderNames();}
}
$('name-settings').ontoggle=()=>{
 renderNames();
 if($('name-settings').open)$('name-settings').scrollIntoView({block:'start'});
};
$('name-scope').onchange=()=>{$('name-notice').textContent='';renderNames();};
$('name-mode').onchange=()=>updateNames(rules=>{
 const mode=$('name-mode').value;
 if(mode==='inherit')delete rules.enabled;else rules.enabled=mode==='on';
});
$('name-search').oninput=()=>{$('name-list').scrollTop=0;renderNames();};
$('name-selection').onclick=()=>{
 const selection=scopedEditItems();
 const words=selection.length===1&&selection[0].type==='cartouche'?selection[0].items:selection;
 if(!words.length||words.some(w=>w.type!=='word')){
  $('name-notice').textContent='Select one or more complete words first.';return;
 }
 $('name-signs').value=words.map(w=>w.signs.join('')).join(' ');
 $('name-label').focus();
};
$('name-save').onclick=async()=>{
 const name=$('name-label').value.trim(),signs=$('name-signs').value.replace(/\s/gu,'');
 if(!name||!signs){$('name-notice').textContent='Enter a name and its hieroglyphs.';return;}
 if(await updateNames(rules=>{rules.entries[signs]={name,enabled:true};})){
  $('name-label').value='';$('name-signs').value='';$('name-search').value=name;
  $('name-add').open=false;renderNames();
 }
};
$('name-existing').onclick=async()=>{
 if(!doc||!namesEnabled()||savingNames)return;
 const path=currentLocalRegister()?localPath.slice():[],id=doc.id,revision=doc.revision;
 const command={op:'enclose_names'};
 const action=path.length?{op:'edit_register',path,id:path[0],command}:command;
 const success=await apply(action,()=>doc?.id===id&&doc.revision===revision&&
    JSON.stringify(localPath)===JSON.stringify(path),answer=>{
   const n=answer.names_enclosed||0;
   $('name-notice').textContent=n?n+' '+(n===1?'name':'names')+' enclosed. Undo to restore.':'No new matches.';
 });
 if(success&&path.length){selectLocalItem(null);refreshLocalEditor();}
};
function nameSuggestions(spelling){
 if(spelling.length<2||!namesEnabled()||(!titleEntry&&(personalEditingValue||selectedCartoucheObject()||
    localNestedWrite||selectedTable())))return [];
 const prefix=spelling.join('');
 return Object.entries(mergedNames()).filter(([s,e])=>e.enabled&&s!==prefix&&s.startsWith(prefix))
  .slice(0,6).map(([s,e])=>({signs:[...s],source:'name',name:e.name,direct:true}));
}

function docChoices(){return doc?.id?(writingProfile.document_choices[doc.id]||{}):{};}
function queueProfileChange(change){
 profileSaveQueue=profileSaveQueue.catch(()=>{}).then(async()=>{
  writingProfile=await updateProfile(change);return writingProfile;
 });
 return profileSaveQueue;
}
async function rememberChoice(candidate){
 // Direct transcription must not wait for or modify dictionary ranking.
 if(candidate.direct)return;
 const value=candidate.signs.join('');
 if(!doc||!value)return;
 try{await queueProfileChange({op:'choice',spelling:value,document_id:doc.id});}
 catch(e){status('Word saved; preference history could not save: '+e.message,true);}
}
let txQueue=Promise.resolve();
// Reversible Python-generated command patches, not full document copies.
let canUndo=false,canRedo=false;
const MAX_ATOMIC_OBJECTS=150000;
let layoutCache=null;
// Display-only indexes, reconstructed after every immutable layout publication.
// They are never authoritative document data or geometry calculations.
let itemIndexById=new Map(),placementById=new Map();
// Stable logical indices are independent of viewport and page-detail eviction.
const logicalIndexById=new Map();
let totalWords=0;
function objectById(id){
 if(id==null)return null;
 if(insertDraft?.object?.id===id)return insertDraft.object;
 const idx=logicalIndexById.get(id);
 return idx===undefined?null:doc?.items[idx];
}
let pageSlots=[],pageObserver=null;
const MAX_DETAILED_PAGES=7;
let pageUsageClock=0;
const detailGuard=createLayoutDetailGuard(
 ()=>({visible:!editorScreen.hidden,document:doc,layout:layoutCache,generation:layoutVersion}),
 ()=>{resetLayoutSynchronization();void reflow();}
);
const VIRTUALIZE_ABOVE_PAGES=10;
$('canvas-area').addEventListener('scroll',()=>{if(doc?.surface==='papyrus')schedulePapyrusWindow();},{passive:true});
function clearPageVirtualization(){
 if(pageObserver){pageObserver.disconnect();pageObserver=null;}
 pageSlots=[];itemIndexById=new Map();placementById.clear();pageUsageClock=0;
}
function unloadPageDetails(index){
 const slot=pageSlots[index];
 if(!slot||!slot.page)return;
 for(const col of slot.page.columns)for(const placement of col.placements)placementById.delete(placement.id);
 slot.page=null;
 slot.shell.replaceChildren();
}
async function renderPageDetails(index){
 if(doc?.surface==='papyrus')return renderPapyrusWindow();
 const slot=pageSlots[index];
 if(!slot||slot.shell.querySelector('.paper')||!doc)return;
 if(slot.pending)return slot.pending;
 const documentId=layoutCache?.document_id,revision=layoutCache?.revision;
 const generation=layoutVersion;
 // An edit can be queued while the previous page is still visible. Never
 // dispatch detail RPCs for a revision already superseded by that edit.
 if(!detailGuard.current(documentId,revision,generation))return;
 const task=(async()=>{
  let p=slot.page;
  if(!p){
   const response=await layoutRpc('layout_page',{document_id:documentId,revision,index});
   if(pageSlots[index]!==slot||!detailGuard.current(documentId,revision,generation))return;
   p=response.page;
   slot.page=p;
   for(const col of p.columns)for(const placement of col.placements)
    placementById.set(placement.id,{placement,column:col,pageIndex:index});
  }
  if(pageSlots[index]!==slot||slot.shell.querySelector('.paper'))return;
  slot.lastUsed=++pageUsageClock;
  const shell=slot.shell;
  paintPageContent(slot,p,shell);
  rememberLayout();
  drawInsertionCaret();drawSelectionHandles();
  // Browser retains detailed geometry only for a bounded working set.
  const loaded=pageSlots.map((entry,i)=>({entry,i})).filter(v=>v.entry.page);
  if(loaded.length>MAX_DETAILED_PAGES){
   loaded.sort((a,b)=>(a.entry.lastUsed||0)-(b.entry.lastUsed||0));
   for(const {entry,i} of loaded){
    if(pageSlots.filter(s=>s.page).length<=MAX_DETAILED_PAGES)break;
    if(i===index||entry.shell.getBoundingClientRect().bottom>=0&&
       entry.shell.getBoundingClientRect().top<=window.innerHeight)continue;
    unloadPageDetails(i);
   }
  }
 })();
 slot.pending=task;
 try{await task;}catch(err){
  if(!detailGuard.recover(documentId,revision,generation,err)&&
     detailGuard.current(documentId,revision,generation))status('Page loading: '+err.message,true);
 }
 finally{if(pageSlots[index]===slot)slot.pending=null;}
}
// Papyrus is a single long page. Ask Python for a bounded column window;
// JS computes ONLY the viewport range, never document geometry or text flow.
let papyrusRequestFrame=0, paintedWindow=null;
function schedulePapyrusWindow(){
 if(papyrusRequestFrame)return;
 papyrusRequestFrame=requestAnimationFrame(()=>{papyrusRequestFrame=0;renderPapyrusWindow();});
}
async function renderPapyrusWindow(){
 const slot=pageSlots[0],summary=slot?.summary;
 if(!slot||slot.opening||!summary||!doc||doc.surface!=='papyrus'||!layoutCache)return;
 const count=summary.column_count;
 const box=slot.shell.getBoundingClientRect();
 const viewport=$('canvas-area').getBoundingClientRect();
 const unit=zoom*pxmm;
 const margin=doc.direction==='rtl'?(doc.margins_mm?.right??18):(doc.margins_mm?.left??18);
  const left=Math.max(0,(viewport.left-box.left)/unit);
 const right=Math.max(left,(viewport.right-box.left)/unit);
 const w=layoutCache.column_width_mm;
 if(!(w>0))return;
 // Convert physical column bands into document-order column indices. The
 // same query handles RTL and LTR; coordinates themselves come from Python.
 let lo,hi;
 if(doc.direction==='rtl'){
  lo=(summary.width-margin-right)/w;
  hi=(summary.width-margin-left)/w;
 }else{
  lo=(left-margin)/w;
  hi=(right-margin)/w;
 }
 // A single image may occupy multiple physical column-width slots.
 // Page summaries carry spans only when necessary, so viewport indexing remains
 // bounded and accurate without ever requesting hidden quadrat geometry.
 const spans=summary.column_spans;
 const physicalToColumn=slotPosition=>{
  if(!spans)return slotPosition;
  if(!slot.slotStarts){
   slot.slotStarts=[0];for(const n of spans)slot.slotStarts.push(slot.slotStarts.at(-1)+n);
  }
  let low=0,high=slot.slotStarts.length-1;
  while(low<high){const mid=(low+high+1)>>1;
   if(slot.slotStarts[mid]<=slotPosition)low=mid;else high=mid-1;
  }
  return Math.min(count,low);
 };
 const first=physicalToColumn(Math.floor(lo));
 const last=physicalToColumn(Math.ceil(hi));
 const start=Math.max(0,Math.floor((first-4)/16)*16);
 const end=Math.min(count,Math.ceil((last+4)/16)*16);
 const windowKey=`${start}:${Math.max(0,end-start)}`;
 if(!count){
  if(!slot.page){slot.page={index:0,width:summary.width,height:summary.height,columns:[],dividers:[]};paintPageContent(slot,slot.page,slot.shell);}
  return;
 }
 if(start>=end)return;
 slot.wantWindow=windowKey;
 if(slot.page&&slot.windowKey===windowKey)return;
 if(slot.pending)return slot.pending;
 const documentId=layoutCache.document_id,revision=layoutCache.revision,generation=layoutVersion;
 if(!detailGuard.current(documentId,revision,generation))return;
 let succeeded=false;
 const task=(async()=>{
  // The Python server applies a strict cap; for unusually zoomed-out views,
  // request the first 256 columns and continue shifting as users scroll.
  const previous=paintedWindow?.id===documentId ? paintedWindow : null;
  // A zoom or resize can request the same verified range. Keep placement
  // identities and their live glyph nodes, even after a disk-cache hit.
  const sameWindow=previous?.revision===revision&&previous.windowKey===windowKey;
  const response=sameWindow
   ? {page:previous.page,window_token:previous.token}
   : await layoutRpc('layout_columns',{
      document_id:documentId,revision,index:0,start,limit:Math.min(256,end-start),
      window_token:previous?.token||''});
  if(pageSlots[0]!==slot||!detailGuard.current(documentId,revision,generation))return;
  // A fast scroll can overtake the worker. Never paint a superseded window.
  if(slot.wantWindow!==windowKey){succeeded=true;return;}
  const page=materializeWindow(response,previous);
  paintedWindow={id:documentId,revision,windowKey,token:response.window_token,page};
  const old=slot.page;
  if(old)for(const c of old.columns)for(const p of c.placements)placementById.delete(p.id);
  slot.page=page;slot.windowKey=windowKey;
  for(const col of page.columns)for(const placement of col.placements)
   placementById.set(placement.id,{placement,column:col,pageIndex:0});
  slot.shell.replaceChildren();
  paintPageContent(slot,page,slot.shell);
  drawOpeningInk(revision);
  rememberLayout();
  drawInsertionCaret();drawSelectionHandles();
  succeeded=true;
 })();
 slot.pending=task;
 try{await task;}catch(e){
  if(!detailGuard.recover(documentId,revision,generation,e)&&
     detailGuard.current(documentId,revision,generation))status('Papyrus columns: '+e.message,true);
 }
 finally{
  if(pageSlots[0]===slot){slot.pending=null;if(succeeded&&slot.wantWindow!==slot.windowKey)schedulePapyrusWindow();}
 }
}
// One verified font determines exact glyph ink and SVG baseline coordinates.
// Single SVG rendering path for ordinary, table, cartouche and preview glyphs.
const renderedWordInk = new WeakMap();
const renderedWordNodes = new WeakMap();
// Reused nodes must never retain a previous paper or its layout via closures.
function beginWordDrag(event){
 const node=event.currentTarget;
 beginMouseRangeDrag(event,closestRenderedWordInk(node.closest('.paper'),event.clientX,event.clientY)||node.dataset.id);
}
function wordKey(event){
 const id=event.currentTarget.dataset.id;
 if(event.key==='Enter')openWord(id);
 if(event.key===' '){event.preventDefault();selectWord(id,event.shiftKey);}
}
function drawQuadratInk(host,quadrat,color,bold,localDirection=null){
 // Attach the compositor's temporary geometry to the rendered word only.
 // It is a view projection, never saved document data.
 if(host.classList.contains('word'))renderedWordInk.set(host,quadrat);
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
 svg.classList.add('glyph-ink-svg');
 svg.setAttribute('viewBox',`0 0 ${quadrat.width} ${quadrat.height}`);
 svg.setAttribute('aria-hidden','true');
 const direction=localDirection||doc?.direction||'ltr';
 const layer=document.createElementNS(ns,'g');
 layer.classList.add('hieroglyph-direction-layer');
 layer.setAttribute('data-writing-direction',direction);
 // RTL reverses the whole quadrat: both sign faces and paired-row order.
 if(reverseVisualQuadrat(direction))
  layer.setAttribute('transform',`translate(${quadrat.width} 0) scale(-1 1)`);
 svg.append(layer);
 for(const glyph of [...quadrat.signs].sort((a,b)=>(a.paint_order??0)-(b.paint_order??0))){
  const text=document.createElementNS(ns,'text');text.textContent=glyph.sign;
   if(glyph.id)text.setAttribute('data-symbol-id',glyph.id);
  text.setAttribute('x',String(glyph.text_x));
  text.setAttribute('y',String(glyph.text_y));
  text.setAttribute('font-size',String(glyph.font_size));
  text.setAttribute('font-family','MdwNfr Hieroglyphs');
  text.setAttribute('direction','ltr');text.setAttribute('fill',color||'#192433');
  // Counter-mirror only semantic NoMirror glyphs; they still change position.
  if(reverseVisualQuadrat(direction)&&NO_MIRROR_HIEROGLYPHS.has(glyph.sign)){
   const center=glyph.x+glyph.width/2;
   text.setAttribute('transform',`translate(${2*center} 0) scale(-1 1)`);
   text.setAttribute('data-no-mirror','true');
  }
  if(bold){text.setAttribute('paint-order','stroke fill');
   text.setAttribute('stroke',color||'#192433');
   text.setAttribute('stroke-width',String(glyph.font_size*.012));}
  layer.append(text);
 }
 host.append(svg);
}
// The compositor may pack non-overlapping GLYPH INK into overlapping word
// rectangles. Select using the actual painted SVG glyphs instead of whichever
// transparent full-column rectangle happened to be above the finger.
// This is hit-testing only: no browser-generated text geometry is persisted.
function closestRenderedWordInk(paper,x,y,maxDistance=Infinity){
 let chosen=null,distance=Infinity;
 for(const wordNode of paper.querySelectorAll('.word')){
  const bounds=wordNode.getBoundingClientRect();
  if(x<bounds.left-44||x>bounds.right+44||y<bounds.top-44||y>bounds.bottom+44)
   continue;
  const quadrat=renderedWordInk.get(wordNode);
  const matrix=wordNode.querySelector('.hieroglyph-direction-layer')?.getScreenCTM();
  if(!quadrat?.signs?.length||!matrix)continue;
  // SVG text.getBoundingClientRect() reports font metrics, NOT glyph ink.
  // Flat signs can have font rectangles several times taller than their ink;
  // selecting their apparent centers then picks the wrong adjacent word.
  // The Python compositor already owns the exact painted ink rectangles.
  // Transform those rectangles through the real SVG CTM (including RTL,
  // paper zoom, and the browser's viewBox scaling), never remeasure the font.
  for(const glyph of quadrat.signs){
   const corners=[
    [glyph.x,glyph.y],[glyph.x+glyph.width,glyph.y],
    [glyph.x,glyph.y+glyph.height],
    [glyph.x+glyph.width,glyph.y+glyph.height]
   ].map(([gx,gy])=>[matrix.a*gx+matrix.c*gy+matrix.e,
                     matrix.b*gx+matrix.d*gy+matrix.f]);
   const left=Math.min(...corners.map(p=>p[0]));
   const right=Math.max(...corners.map(p=>p[0]));
   const top=Math.min(...corners.map(p=>p[1]));
   const bottom=Math.max(...corners.map(p=>p[1]));
   const dx=Math.max(left-x,0,x-right),dy=Math.max(top-y,0,y-bottom);
   const cx=(left+right)/2,cy=(top+bottom)/2;
   const score=dx*dx+dy*dy+.01*((cx-x)**2+(cy-y)**2);
   if(score<distance){distance=score;chosen=wordNode.dataset.id;}
  }
 }
 return distance<=maxDistance*maxDistance?chosen:null;
}
// A thin quadrat's painted ink may extend beyond its own word rectangle.
// If the browser actually targeted that small word, do not let a nearby
// taller word's broad ink rectangle steal its direct tap (WebKit/iPad).
// For the opposite case (a tall transparent word obscures a small sign),
// preserve the compositor's ink hit instead of blindly trusting DOM stacking.
function resolveRenderedWordHit(paper,target,x,y,maxDistance){
 const ink=closestRenderedWordInk(paper,x,y,maxDistance);
 if(!target||!ink||target.dataset.id===ink)return ink||target?.dataset.id||null;
 const box=target.getBoundingClientRect();
 const competing=[...paper.querySelectorAll('.word')].find(n=>n.dataset.id===ink);
 if(competing&&x>=box.left&&x<=box.right&&y>=box.top&&y<=box.bottom&&
    box.height<competing.getBoundingClientRect().height)
  return target.dataset.id;
 return ink;
}
function markCompositionConflict(node,item){
 if(!item.linked_text_conflict)return;
 node.classList.add('linked-text-conflict');
 node.title='Linked text overlaps another linked word in this composition';
 node.setAttribute('data-linked-text-conflict','true');
}
function paintPageContent(slot,p,shell,scope=null,registerPath=[]){
 const direction=p.direction||doc?.direction||'rtl';
 const renderOwner=id=>scope?scope.get(id):objectById(id);
 const paper=document.createElement('div');paper.className='paper';
 paper.style.width=mm(p.width);paper.style.height=mm(p.height);paper.style.transform=scope?'none':`scale(${zoom})`;
 // A tiny quadrat may have visible SVG ink OUTSIDE the hit rectangle:
 // a paper tap within 12 CSS px of painted glyph ink selects that word.
 // Farther-away paper taps still place the ordinary insertion caret.
 paper.addEventListener('click',e=>{
  const target=e.target.closest?.('.word');
  if(!target&&e.target!==paper)return;
  if(suppressWordClick||suppressPaperClick)return;
  const id=resolveRenderedWordHit(paper,target,e.clientX,e.clientY,target?Infinity:12);
  if(id){e.stopPropagation();selectWord(id,e.shiftKey);}
  else if(e.target===paper)placeCaretFromPoint(e,p);
 },true);
 paper.addEventListener('dblclick',e=>{
  const target=e.target.closest?.('.word');
  if(!target&&e.target!==paper)return;
  if(suppressWordClick||suppressPaperClick)return;
  const id=resolveRenderedWordHit(paper,target,e.clientX,e.clientY,target?Infinity:12);
  if(id){e.stopPropagation();openWord(id);}
 },true);
 const range=scope?null:selectedRange();
 for(const c of p.columns){
  for(const item of c.placements){
   if(item.type==='register'){
    const owner=renderOwner(item.id);
    const node=document.createElement('div');node.className='register-object selectable-item';
    node.dataset.id=item.id;node.dataset.index=String(itemIndexById.get(item.id));
    node.style.left=mm(item.x);node.style.top=mm(item.y);
    node.style.width=mm(item.width_mm);node.style.height=mm(item.height);
    node.classList.toggle('register-bordered',Boolean(item.register.border));
    node.classList.toggle('editing-local-scope',!scope&&localDocumentId===doc?.id&&localPath[0]===item.id);
    markCompositionConflict(node,item);
    if(range&&itemIndexById.get(item.id)>=range.start&&itemIndexById.get(item.id)<range.end)
      node.classList.add('selected','in-range');
    node.setAttribute('role','button');node.tabIndex=0;node.setAttribute('aria-label','Register');
    node.addEventListener('click',e=>{e.stopPropagation();if(suppressWordClick||e.target.closest('.art-move,.art-resize'))return;if(!scope&&localPath[0]===item.id&&localDocumentId===doc?.id){selectLocalAtPoint(node,e);return;}selectWord(item.id,e.shiftKey);});
    node.addEventListener('dblclick',e=>{e.stopPropagation();if(!scope&&localPath[0]===item.id&&localDocumentId===doc?.id){selectLocalAtPoint(node,e);editLocalSelection();return;}selectWord(item.id);openNestedKeyboard();});
    node.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();selectWord(item.id);}});
    const content=document.createElement('div');content.className='register-content';
    paintPageContent(null,item.register,content,new Map((owner?.items||[]).map(child=>[child.id,child])),[...registerPath,item.id]);
    node.append(content);
    // Root registers reuse the canonical object gestures. Linked members
    // remain under the composition anchor editor instead of independent drag.
    if(!scope&&!item.composition_root_id)addObjectResizeHandles(node,item,c,p);
    paper.append(node);continue;
   }
   if(item.type==='table'){
    const node=document.createElement('div');node.className='table-object selectable-item';
    node.dataset.id=item.id;const itemIndex=itemIndexById.get(item.id);
    node.dataset.index=String(itemIndex);node.style.left=mm(item.x);node.style.top=mm(item.y);
    node.style.width=mm(item.width_mm);node.style.height=mm(item.height);
    node.setAttribute('role','group');node.setAttribute('aria-label','Hieroglyphic table');
    if(range&&itemIndex>=range.start&&itemIndex<range.end)node.classList.add('selected','in-range');
    const geometry=item.table;
    node.dir=direction;
    node.dataset.flow=geometry.orientation||'vertical';
    const borderStyle=geometry.border_style||'solid',borderColor=geometry.border_color||'#bba477';
    const borderWidth=geometry.border_width_mm??.3;
    node.style.border=borderStyle==='none'?'none':Math.max(1,borderWidth*pxmm)+'px '+borderStyle+' '+borderColor;
    for(const cell of geometry.cells){
     const box=document.createElement('div');box.className='table-cell-view';
     box.style.border=borderStyle==='none'?'none':Math.max(1,borderWidth*pxmm)+'px '+borderStyle+' '+borderColor;
     box.style.left=mm(cell.x);box.style.top=mm(cell.y);
     box.style.width=mm(cell.width);box.style.height=mm(cell.height);
     box.dataset.row=cell.row;box.dataset.column=cell.column;
     box.setAttribute('role','button');box.tabIndex=0;
     box.setAttribute('aria-label',`Table cell ${String.fromCharCode(65+cell.column)}${cell.row+1}`);
     const choose=e=>selectTableCell(item.id,cell.row,cell.column,e.target.closest('[data-nested-word-id]')?.dataset.nestedWordId);
     box.addEventListener('click',e=>{e.stopPropagation();choose(e);});
     box.addEventListener('keydown',e=>{if(e.target===box&&(e.key==='Enter'||e.key===' ')){e.preventDefault();choose(e);}});
     if(selectedTableCell?.tableId===item.id&&selectedTableCell.row===cell.row&&selectedTableCell.column===cell.column)box.classList.add('active');
     for(const w of cell.words){
      const wordNode=document.createElement('div');wordNode.className='table-cell-word';wordNode.dataset.nestedWordId=w.id;wordNode.classList.toggle('nested-word-selected',w.id===nestedWordId);
      // Use ink bounds so transparent SVG margins never steal a neighbouring tap.
      wordNode.style.left=mm(w.x+w.ink_left);wordNode.style.top=mm(w.y);
      wordNode.style.width=mm(w.ink_width);wordNode.style.height=mm(w.height);
      drawQuadratInk(wordNode,w.quadrat,w.color,w.bold,direction);
      const svg=wordNode.querySelector('svg');
      svg.style.left=mm(-w.ink_left);svg.style.width=mm(w.quadrat.width);
      box.append(wordNode);
     }
     if(cell.error){
      const err=document.createElement('span');err.className='table-cell-error';err.textContent='⚠';err.title=cell.error;
      box.classList.add('has-formula-error');box.setAttribute('aria-label',box.getAttribute('aria-label')+' · '+cell.error);
      box.title=cell.error;box.append(err);
     }
     node.append(box);
    }
    addTableHandles(node,item,c,p,Boolean(scope));
    paper.append(node);continue;
   }
   if(item.type==='cartouche'){
    const node=document.createElement('div');node.className='cartouche-object selectable-item';
    const itemIndex=itemIndexById.get(item.id);node.dataset.id=item.id;node.dataset.index=String(itemIndex);
    node.style.left=mm(item.x);node.style.top=mm(item.y);
    node.style.width=mm(item.width_mm);node.style.height=mm(item.height);
    if(range&&itemIndex>=range.start&&itemIndex<range.end)node.classList.add('selected','in-range');
    node.setAttribute('role','button');node.tabIndex=0;node.setAttribute('aria-label','Hieroglyphic cartouche');
    node.addEventListener('click',e=>{
     e.stopPropagation();selectWord(item.id,e.shiftKey);
     if(!e.shiftKey){rootNestedWrite=true;openNestedKeyboard(e.target.closest('[data-nested-word-id]')?.dataset.nestedWordId);}
    });
    node.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();selectWord(item.id);rootNestedWrite=true;openNestedKeyboard();}});
    // Cartouche taps are text-entry gestures. Moving is handled only by
    // the dedicated .art-move grip, so pointer capture cannot swallow the tap.
    const geometry=item.cartouche;
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('class','cartouche-outline');svg.setAttribute('viewBox',geometry.view_box);
    const path=document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('d',geometry.outline_path);
    path.setAttribute('stroke-width',String(geometry.stroke_mm));
    svg.append(path);node.append(svg);
    for(const w of geometry.words){
     const wordNode=document.createElement('div');wordNode.className='cartouche-word';wordNode.dataset.nestedWordId=w.id;wordNode.classList.toggle('nested-word-selected',w.id===nestedWordId);
     wordNode.style.left=mm(w.x);wordNode.style.top=mm(w.y);
     wordNode.style.width=mm(w.quadrat.width);wordNode.style.height=mm(w.height);
     drawQuadratInk(wordNode,w.quadrat,w.color,w.bold,direction);
     node.append(wordNode);
    }
    addObjectResizeHandles(node,item,c,p);
    paper.append(node);continue;
   }
   const isArt=item.type==='clipart'||item.type==='image';
   const itemIndex=itemIndexById.get(item.id);
   // Only verified unchanged viewport columns retain placement identity.
   // Refresh mutable selection and logical positions even when ink is identical.
   const prior=slot&&!scope&&!isArt&&renderedWordNodes.get(item);
   if(prior){
    if(prior.dataset.index!==String(itemIndex))prior.dataset.index=String(itemIndex);
    const active=!!range&&itemIndex>=range.start&&itemIndex<range.end;
    prior.classList.toggle('selected',active);prior.classList.toggle('in-range',active);
    paper.append(prior);continue;
   }
   const sourceObject=isArt?renderOwner(item.id):null;
   const node=document.createElement('div');node.className=isArt?'clipart-object selectable-item':'word selectable-item';node.dataset.id=item.id;
   node.dataset.index=String(itemIndex);
   node.style.left=mm(item.x);node.style.top=mm(item.y);
   node.style.width=mm(item.width_mm??c.width);node.style.height=mm(item.height);
   markCompositionConflict(node,item);
   if(range&&itemIndex>=range.start&&itemIndex<range.end)node.classList.add('selected','in-range');
   node.setAttribute('role','button');node.setAttribute('tabindex','0');
   node.setAttribute('aria-label',isArt?(item.type==='image'?'Image '+(sourceObject?.name||'Imported image'):'Clip art '+(sourceObject?.asset_snapshot?.name||artworkById.get(item.artwork_id)?.name||item.artwork_id)):'Word '+item.signs.join(''));
   if(isArt)node.addEventListener('click',e=>{e.stopPropagation();if(!suppressWordClick)selectWord(item.id,e.shiftKey);});
   if(isArt&&!item.composition_root_id)node.addEventListener('pointerdown',e=>beginObjectDrag(e,item,c,p,node));
   else if(!scope)node.addEventListener('pointerdown',beginWordDrag);
   if(isArt)node.addEventListener('dblclick',e=>{e.stopPropagation();if(!suppressWordClick){if(item.composition_root_id){selectWord(item.id);if(activePanel!=='format')switchPanel('format');}else void beginInsertSheet(item.type,item.id);}});
   node.addEventListener('keydown',isArt?e=>{
    if(e.key==='Enter')void beginInsertSheet(item.type,item.id);
    if(e.key===' '){e.preventDefault();selectWord(item.id,e.shiftKey);}
   }:wordKey);
   if(isArt){
    const asset=artworkById.get(item.artwork_id);
    const img=document.createElement('img');img.className='clipart-image';
    // IDs are validated against the bundled catalog by the Python core.
    const original=renderOwner(item.id);
    img.src=item.type==='image'?(original?.data_url||(insertDraft?.object?.id===item.id?insertDraft.object.data_url:null)):(original?.asset_snapshot?.data_url||'/artwork/'+(asset?.file||item.artwork_id+'.png'));
    img.alt=item.type==='image'?(original?.name||'Imported image'):(original?.asset_snapshot?.name||asset?.name||item.artwork_id);img.draggable=false;
    // Python provides the same resolved orientation used for 2D clearance.
    const mirrored=(item.resolved_flip||item.flip)==='mirror';
    img.style.transform=mirrored?'scaleX(-1)':'';
    node.append(img);
    if(!item.composition_root_id)addObjectResizeHandles(node,item,c,p);
   }else{
    if(item.heading)node.dataset.heading=item.heading;
    drawQuadratInk(node,item.quadrat,item.color,item.bold,item.direction||direction);
    if(slot&&!scope)renderedWordNodes.set(item,node);
   }
   paper.append(node);
  }
 }
 for(const line of p.dividers){
  const el=document.createElement('div');el.className='divider-line';
  // CSS subpixel rounding made identical dividers look thin/thick at zoom.
  // Quantize both width and left edge to the same physical pixel grid.
  const thickness=line.thickness_mm??0.53;
  const physicalGrid=1/(Math.max(.01,zoom)*Math.max(1,window.devicePixelRatio||1));
  const widthPx=Math.max(physicalGrid,Math.round(thickness*pxmm/physicalGrid)*physicalGrid);
  const leftPx=Math.round((line.x*pxmm-widthPx/2)/physicalGrid)*physicalGrid;
  el.style.left=leftPx+'px';el.style.width=widthPx+'px';
  el.style.top=mm(line.y1);el.style.height=mm(line.y2-line.y1);
  paper.append(el);
 }
 if(scope){
  // A nested projection is locally positioned and not a top-level hit target.
  // All nested content remains in the canonical document; no DOM flattening.
  paper.classList.add('register-paper');
  for(const node of paper.querySelectorAll('[data-id]')){
   node.dataset.childId=node.dataset.id;node.dataset.registerPath=JSON.stringify(registerPath);
   node.classList.toggle('local-selected',localDocumentId===doc?.id&&node.dataset.registerPath===JSON.stringify(localPath)&&
     (localAll||node.dataset.childId===localSelectedId||localRangeWords().some(w=>w.id===node.dataset.childId)));
   delete node.dataset.id;delete node.dataset.index;
  }
  for(const node of paper.querySelectorAll('.word')){
   node.classList.remove('word');node.classList.add('register-word');
  }
  for(const node of paper.querySelectorAll('[data-register-path]'))markLocalInputTarget(node);
  for(const node of paper.querySelectorAll('[tabindex]'))node.removeAttribute('tabindex');
  for(const node of paper.querySelectorAll('.selectable-item'))node.classList.remove('selectable-item','selected','in-range');
  for(const node of paper.querySelectorAll('.art-resize,.art-move'))node.remove();
 }
 shell.append(paper);
 if(!scope&&!slot?.opening)setCanvasLoading(false);
 if(!scope&&pendingLinkPick)refreshVisualLinkTargets();
}
function showPageInViewport(index){
 renderPageDetails(index);drawInsertionCaret();drawSelectionHandles();
}
let libraryBusy=false;
const libraryPrefs=(()=>{
 try{const p=JSON.parse(localStorage.getItem('mdwnfr-library-view')||'{}');return {sort:p.sort==='name'?'name':'recent',view:['list','grid'].includes(p.view)?p.view:null};}
 catch{return {sort:'recent',view:null};}
})();
function libraryView(){return libraryPrefs.view||(matchMedia('(max-width: 720px)').matches?'list':'grid');}
function saveLibraryPreferences(){
 try{localStorage.setItem('mdwnfr-library-view',JSON.stringify(libraryPrefs));}catch{}
}
function libraryPreferencesChanged(){
 saveLibraryPreferences();
 void renderDocList().catch(e=>showLibraryError(e.message));
}
const libraryScreen=$('library-screen');
const editorScreen=$('editor-screen');
// Exactly one floating inspector is visible at a time; panels never resize the page.
const PANELS={format:'format-panel',keyboard:'keyboard-panel',share:'share-panel'};
const TRIGGERS={format:'format-toggle',keyboard:'keyboard-toggle',share:'share-toggle'};
let activePanel=null;
let selectedColour='#1f4ba8';
function setFormatView(view='main'){
 $('format-panel').dataset.view=view;
 $('format-main').hidden=view!=='main';
 $('format-colors').hidden=view!=='colors';
 $('color-picker').setAttribute('aria-expanded',String(view==='colors'));
 $('format-panel').scrollTop=0;
}
// Temporary viewport clearance does not alter the saved launcher position.
let launcherDragActive=false;
function positionKeyboardLauncher(){
 const owl=$('keyboard-toggle');
 if(launcherDragActive)return;
 owl.style.removeProperty('--launcher-clear-x');
 owl.style.removeProperty('--launcher-clear-y');
 if(editorScreen.hidden)return;
 const box=owl.getBoundingClientRect();
 if(!box.width||!box.height)return;
 let obstacle=null;
 if(activePanel==='format')obstacle=$('format-panel').getBoundingClientRect();
 else if(!activePanel){
  const item=currentLocalRegister()?.items.find(i=>i.id===localSelectedId);
  if(['table','cartouche'].includes(item?.type))obstacle=linkNode(localPath,item.id)?.getBoundingClientRect();
 }
 if(!obstacle?.width||!obstacle.height)return;
 const intersects=(x,y)=>x<obstacle.right+4&&x+box.width>obstacle.left-4&&
  y<obstacle.bottom+4&&y+box.height>obstacle.top-4;
 if(!intersects(box.left,box.top))return;
 const canvas=$('canvas-area').getBoundingClientRect();
 const minX=Math.max(4,canvas.left+4),maxX=Math.max(minX,Math.min(innerWidth,canvas.right)-box.width-4);
 const minY=Math.max(4,canvas.top+4),maxY=Math.max(minY,Math.min(innerHeight,canvas.bottom)-box.height-4);
 const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
 const choices=[[obstacle.left-box.width-8,box.top],[obstacle.right+8,box.top],
  [box.left,obstacle.top-box.height-8],[box.left,obstacle.bottom+8]];
 for(const x of [minX,maxX])for(const y of [minY,maxY])choices.push([x,y]);
 const legal=choices.map(([x,y])=>[clamp(x,minX,maxX),clamp(y,minY,maxY)])
  .filter(([x,y])=>!intersects(x,y))
  .sort((a,b)=>Math.hypot(a[0]-box.left,a[1]-box.top)-Math.hypot(b[0]-box.left,b[1]-box.top));
 if(!legal.length)return;
 const [x,y]=legal[0];
 owl.style.setProperty('--launcher-clear-x',(x-box.left)+'px');
 owl.style.setProperty('--launcher-clear-y',(y-box.top)+'px');
}
function placeArtworkInspector(){
 // Choose once on open so controls never move under the user's finger.
 const panel=$('format-panel');
 delete panel.dataset.artSide;
 if($('figure-options').hidden)return;
 const local=currentLocalRegister();
 const target=local?linkNode(localPath,localSelectedId):$('pages').querySelector('.clipart-object.selected');
 if(!target)return;
 const art=target.getBoundingClientRect(),box=panel.getBoundingClientRect();
 if(!art.width||!art.height||art.bottom<=box.top||art.top>=box.bottom)return;
 const covered=r=>Math.max(0,Math.min(art.right,r.right)-Math.max(art.left,r.left));
 if(!covered(box))return;
 panel.dataset.artSide=box.left<innerWidth-box.right?'right':'left';
 if(covered(panel.getBoundingClientRect())>=covered(box))delete panel.dataset.artSide;
}
function switchPanel(name=null){
 if(openingTicket?.validating&&name&&name!=='keyboard')return;
 if(name==='keyboard'&&!activeNestedTarget()&&!personalEditingValue){
  const local=currentLocalRegister();
  const item=local?local.items.find(i=>i.id===localSelectedId):selectedEmbeddedObject();
  if(item?.type==='cartouche'||item?.type==='table'){
   if(local)localNestedWrite=true;else rootNestedWrite=true;
   if(item.type==='table'){
    const first={row:0,column:0,cellId:item.rows[0][0].id};
    if(local&&localCell?.id!==item.id)localCell={id:item.id,...first};
    if(!local&&selectedTableCell?.tableId!==item.id)selectedTableCell={tableId:item.id,...first};
   }
   clearNestedRange();updateFormatState();renderComposer();
  }
 }
 if(activePanel===name)return;
 if(activePanel==='keyboard')hideKeyPreview();
 hideEditMenu();
 setFormatView('main');
 activePanel=name;
 for(const kind of Object.keys(PANELS)){
  const opened=kind===activePanel;
  $(PANELS[kind]).hidden=!opened;
  $(TRIGGERS[kind]).setAttribute('aria-expanded',String(opened));
  $(TRIGGERS[kind]).classList.toggle('is-active',opened);
 }
 if(activePanel==='format'){updateFormatState();placeArtworkInspector();}
 if(activePanel==='keyboard')requestAnimationFrame(keepWritingTargetVisible);
 editorScreen.dataset.panel=activePanel||'';
 positionKeyboardLauncher();
 updateObjectQuickActions();drawSelectionHandles();
}
function closePanels(){if(activePanel)switchPanel(null);}
function keepWritingTargetVisible(){
 if(activePanel!=='keyboard'||editorScreen.hidden)return;
 const canvas=$('canvas-area'),panel=$('keyboard-panel');
 // Give even a short, fit-height page enough scroll room above the keyboard.
 const overlap=Math.max(0,canvas.getBoundingClientRect().bottom-panel.getBoundingClientRect().top);
 canvas.style.setProperty('--keyboard-overlap',overlap+'px');
 const local=currentLocalRegister();
 const localTarget=local&&localSelectedId?linkNode(localPath,localSelectedId):null;
 const target=canvas.querySelector('.nested-word-selected')||canvas.querySelector('.table-cell-view.active')||canvas.querySelector('.cartouche-object.selected')||localTarget?.querySelector('.table-cell-view.active')||localTarget||
  canvas.querySelector('.register-object.selected')||canvas.querySelector('.word.selected')||
  canvas.querySelector('.insertion-caret')||[...canvas.querySelectorAll('.word')].at(-1);
 if(!target)return;
 const box=target.getBoundingClientRect(),area=canvas.getBoundingClientRect();
 const limit=Math.min(area.bottom,panel.getBoundingClientRect().top)-14;
 if(box.bottom>limit)canvas.scrollTop+=box.bottom-limit+12;
 else if(box.top<area.top+8)canvas.scrollTop-=area.top+8-box.top;
 if(box.right>area.right-14)canvas.scrollLeft+=box.right-area.right+24;
 else if(box.left<area.left+14)canvas.scrollLeft-=area.left+24-box.left;
}
// Switch icons own their clicks. Any click/tap outside the active panel closes it.
for(const kind of Object.keys(TRIGGERS)){
 $(TRIGGERS[kind]).addEventListener('click',()=>{
  if(kind==='keyboard'&&keyboardWasDragged){keyboardWasDragged=false;return;}
  switchPanel(kind);
 });
}


function textForSharing(items){
 return (items||[]).map(item=>{
  if(item.type==='word')return (item.signs||[]).map(s=>typeof s==='string'?s:(s.glyph||s.sign||'')).join('');
  if(item.type==='cartouche')return '𓍹'+textForSharing(item.items)+'𓍺';
  if(item.type==='register')return textForSharing(item.items);
  if(item.type==='table')return (item.rows||[]).map(row=>row.map(cell=>textForSharing(cell.items)).join('\t')).join('\n');
  return '';
 }).filter(Boolean).join(' ');
}
async function shareText(native){
 await txQueue;
 if(!doc)return;
 const text=textForSharing(doc.items);
 if(!text.trim()){
  status('No text to share. Export the editable file to keep artwork.',true);
  return;
 }
 try{
  if(native&&navigator.share)await navigator.share({title:doc.name,text});
  else{
   await navigator.clipboard.writeText(text);
   status(native?'Sharing unavailable: text copied':'Text copied');
  }
  closePanels();
 }catch(e){
  if(e.name!=='AbortError')status((native?'Share':'Copy')+' failed: '+e.message,true);
 }
}
$('share-copy').onclick=()=>shareText(false);
$('share-native').onclick=()=>shareText(true);
let printBusy=false;
function clearPrintProjection(){
 $('print-projection').replaceChildren();
 $('print-page-style').textContent='';
 document.body.classList.remove('printing-projection');
}
window.addEventListener('afterprint',clearPrintProjection);
$('share-print').onclick=async()=>{
 if(!doc||printBusy)return;
 printBusy=true;$('share-print').disabled=true;
 try{
  await txQueue;
  if(!doc)return;
  const snapshot=doc;
  const paper=$('print-paper').value,orientation=$('print-orientation').value;
  closePanels();status('Preparing complete print layout…');
  const result=await layoutRpc('print_layout',{document:snapshot,paper,orientation});
  if(!doc||doc.id!==snapshot.id||doc.revision!==snapshot.revision)
   throw Error('Document changed during print preparation; please print again');
  const plan=result.print;
  clearPrintProjection();
  const root=$('print-projection');
  const pageStyle=$('print-page-style');
  pageStyle.textContent='@page { size: '+plan.sheet_width_mm+'mm '+plan.sheet_height_mm+'mm; margin:0; }';
  const previousZoom=zoom;
  try{
   zoom=plan.scale;
   for(const sheet of plan.sheets){
    const physical=document.createElement('div');physical.className='print-sheet';
    physical.style.width=plan.sheet_width_mm+'mm';physical.style.height=plan.sheet_height_mm+'mm';
    const shell=document.createElement('div');shell.className='print-content';
    shell.style.left=sheet.offset_x_mm+'mm';shell.style.top=sheet.offset_y_mm+'mm';
    shell.style.width=mm(sheet.page.width*plan.scale);shell.style.height=mm(sheet.page.height*plan.scale);
    paintPageContent(null,sheet.page,shell);
    shell.querySelectorAll('.selected,.in-range,.active').forEach(node=>node.classList.remove('selected','in-range','active'));
    shell.querySelectorAll('.art-resize,.art-move').forEach(node=>node.remove());
    physical.append(shell);root.append(physical);
   }
  }finally{zoom=previousZoom;}
  await Promise.all([...root.querySelectorAll('img')].map(img=>img.decode()));
  if(document.fonts?.ready)await document.fonts.ready;
  if(!doc||doc.id!==snapshot.id||doc.revision!==snapshot.revision)
   throw Error('Document changed during print preparation; please print again');
  document.body.classList.add('printing-projection');
  status(plan.sheets.length+' print sheet(s) ready');
  window.print();
 }catch(e){clearPrintProjection();status('Print failed: '+e.message,true);}
 finally{printBusy=false;$('share-print').disabled=false;}
};
$('share-backup').onclick=async()=>{
 if(!doc)return;
 try{await flushAutosave();await downloadEditableBackup(doc);status('Editable file downloaded');closePanels();}
 catch(e){status('Editable export failed: '+e.message,true);}
};
// Outside dismissal must not accidentally replace an uncommitted draft.
let dismissDraftTap=false;
document.addEventListener('pointerdown',e=>{
 dismissDraftTap=false;
 if(!e.target.closest('#edit-menu'))hideEditMenu();
 if(!activePanel||editorScreen.hidden)return;
 if(e.target.closest('.panel-trigger')||e.target.closest('#'+PANELS[activePanel])||
    e.target.closest('#dialog-backdrop'))return;
 if(activePanel==='keyboard'&&e.target.closest('.table-cell-view,.table-grip,.cartouche-object'))return;
 dismissDraftTap=activePanel==='keyboard'&&buffer.length>0&&Boolean(e.target.closest('#canvas-area'));
 closePanels();
 if(dismissDraftTap)e.stopPropagation();
},true);
document.addEventListener('click',e=>{
 if(!dismissDraftTap)return;
 dismissDraftTap=false;
 if(e.target.closest('#canvas-area')){e.preventDefault();e.stopImmediatePropagation();}
},true);
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){
  if(!$('edit-menu').hidden){hideEditMenu();e.preventDefault();return;}
  if(activePanel==='format'&&$('format-panel').dataset.view==='colors'){
   setFormatView('main');$('color-picker').focus();e.preventDefault();
  }else if(activePanel==='share'||activePanel==='format'){
   const trigger=$(TRIGGERS[activePanel]);closePanels();trigger.focus();
  }
 }
});
// Physical key codes keep commands usable with Arabic, Coptic, or other
// active keyboard layouts. Do not capture native typing in text controls.
document.addEventListener('keydown',e=>{
 if(editorScreen.hidden||!doc||e.isComposing||e.repeat||e.altKey)return;
 const mod=e.ctrlKey||e.metaKey;
 const code=e.code||'';
 if(mod&&e.shiftKey&&['Digit1','Digit2','Numpad1','Numpad2'].includes(code)){
  e.preventDefault();
  const panel=code.endsWith('1')?'keyboard':'format';
  switchPanel(panel);
  $(PANELS[panel]).querySelector(panel==='keyboard'?'.tab.active':'button:not(:disabled)')?.focus({preventScroll:true});
  return;
 }
});
let keyboardWasDragged=false;
// Optional draggable owl, with normal tap semantics preserved.
{
 const owl=$('keyboard-toggle');let drag=null;
 const POSITION_KEY='mdwnfr-keyboard-launcher-position';
 function constrain(){
  if(!owl.style.left&&!owl.style.top)return;
  const rect=owl.getBoundingClientRect();
  owl.style.left=Math.max(8,Math.min(innerWidth-owl.offsetWidth-8,parseFloat(owl.style.left)||rect.left))+'px';
  owl.style.top=Math.max(8,Math.min(innerHeight-owl.offsetHeight-8,parseFloat(owl.style.top)||rect.top))+'px';
  owl.style.bottom='auto';
 }
 function restore(){
  try{
   const point=JSON.parse(localStorage.getItem(POSITION_KEY)||'null');
   if(!point||!Number.isFinite(point.x)||!Number.isFinite(point.y))return;
   owl.style.left=Math.round(Math.max(0,Math.min(1,point.x))*(innerWidth-owl.offsetWidth))+'px';
   owl.style.top=Math.round(Math.max(0,Math.min(1,point.y))*(innerHeight-owl.offsetHeight))+'px';
   constrain();
  }catch(_){}
 }
 function remember(){
  try{const rect=owl.getBoundingClientRect();
   localStorage.setItem(POSITION_KEY,JSON.stringify({
    x:rect.left/Math.max(1,innerWidth-rect.width),
    y:rect.top/Math.max(1,innerHeight-rect.height)}));
  }catch(_){}
 }
 requestAnimationFrame(()=>{restore();positionKeyboardLauncher();});
 window.addEventListener('mdwnfr-editor-open',()=>{restore();positionKeyboardLauncher();});
 window.addEventListener('resize',()=>{restore();constrain();positionKeyboardLauncher();});
 window.visualViewport?.addEventListener('resize',()=>{constrain();positionKeyboardLauncher();});
 if('ResizeObserver' in window){
  const observer=new ResizeObserver(()=>positionKeyboardLauncher());
  observer.observe($('format-panel'));observer.observe(owl);observer.observe($('canvas-area'));
 }
 owl.addEventListener('pointerdown',e=>{
  if(e.button!==0)return;
  const rect=owl.getBoundingClientRect();
  drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:rect.left,top:rect.top,moved:false};
 });
 owl.addEventListener('pointermove',e=>{
  if(!drag||e.pointerId!==drag.id)return;
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
  if(!drag.moved&&Math.hypot(dx,dy)<8)return;
  if(!drag.moved){
   drag.moved=true;launcherDragActive=true;
   owl.style.removeProperty('--launcher-clear-x');owl.style.removeProperty('--launcher-clear-y');
   owl.setPointerCapture(e.pointerId);
  }
  owl.style.left=Math.max(8,Math.min(innerWidth-owl.offsetWidth-8,drag.left+dx))+'px';
  owl.style.top=Math.max(8,Math.min(innerHeight-owl.offsetHeight-8,drag.top+dy))+'px';
  owl.style.bottom='auto';owl.style.right='auto';
 });
 owl.addEventListener('pointerup',e=>{
  if(drag?.id===e.pointerId){
   if(drag.moved){keyboardWasDragged=true;remember();setTimeout(()=>{keyboardWasDragged=false;},0);}
   drag=null;launcherDragActive=false;positionKeyboardLauncher();
  }
 });
 owl.addEventListener('pointercancel',()=>{drag=null;launcherDragActive=false;positionKeyboardLauncher();});
}
function updateHistoryState(){
 $('undo').disabled=!canUndo||!doc;
 $('redo').disabled=!canRedo||!doc;

}

function updateEditingContext(){
 const local=currentLocalRegister();
 const path=[];
 let scope=doc;
 for(const id of localPath){
  const index=scope===doc?(logicalIndexById.get(id)??-1):(scope?.items.findIndex(item=>item.id===id)??-1);
  if(index<0)break;
  path.push('Register '+(index+1));scope=scope.items[index];
 }
 const direction=(local?.direction||doc?.direction)==='rtl'?'Right to left':'Left to right';
 $('editing-scope').textContent=personalEditingValue?'Editing My Words':
  (local?path.join(' / '):'Document')+' · '+direction;
 $('context-exit').hidden=!local&&!personalEditingValue;
 $('context-exit').textContent=personalEditingValue?'Cancel spelling edit':'Exit register';
 const item=local?local.items.find(item=>item.id===localSelectedId):selectedEmbeddedObject();
 const labels={table:'Table cell',cartouche:'Write in cartouche',register:'Register contents',image:'Image settings',clipart:'Artwork settings'};
 $('context-edit').hidden=!labels[item?.type]||Boolean(insertDraft);
 $('context-edit').textContent=labels[item?.type]||'Edit object';
}
$('context-exit').onclick=()=>{
 if(personalEditingValue){personalEditingValue=null;buffer=[];renderComposer();status('Personal spelling edit canceled');}
 else $('local-exit').click();
};
$('context-edit').onclick=()=>{
 const local=currentLocalRegister();
 if(!local){$('object-action-edit').click();return;}
 switchPanel('format');$('local-register-editor').closest('details').open=true;
 const item=local.items.find(item=>item.id===localSelectedId);
 if(item?.type==='register'){$('local-enter').click();return;}
 const target=$('local-register-editor');
 if(['table','cartouche'].includes(item?.type)){editLocalSelection();return;}
 target.scrollIntoView({block:'nearest'});
};
function setCanvasLoading(loading){
 if(!loading)clearOpening();
 $('canvas-loading').hidden=!loading;
 $('canvas-area').setAttribute('aria-busy',String(loading));
}
function editableStyleWords(selection=selectedItems()){
 const nested=activeNestedTarget();
 if(nested)return nestedSelection(nested).items;
 const local=currentLocalRegister();
 if(local){
  const words=localSelectedWords(local);
  if(words.length)return words;
  const item=local.items.find(i=>i.id===localSelectedId);
  if(item?.type==='cartouche')return item.items;
  if(item?.type==='table'&&localCell?.id===item.id){
   const cell=item.rows[localCell.row]?.[localCell.column];
   return cell?.mode==='text'&&cell.id===localCell.cellId?cell.items:[];
  }
  return [];
 }
 const direct=selection.filter(item=>item.type==='word');
 if(direct.length)return direct;
 if(selection.length!==1)return [];
 const item=selection[0];
 if(item.type==='cartouche')return item.items;
 if(item.type==='table'&&selectedTableCell?.tableId===item.id){
  const cell=item.rows[selectedTableCell.row]?.[selectedTableCell.column];
  return cell?.mode==='text'?cell.items:[];
 }
 return [];
}
function updateFormatState(){
 updateHistoryState();
 updateLinkControls();
 refreshLocalEditor();
 const selection=selectedItems();
 updateEditingContext();
 $('save-personal-word').disabled=!personalSpelling();
 const local=currentLocalRegister();
 const focused=local?local.items.find(item=>item.id===localSelectedId):selection.length===1?selection[0]:null;
 const clip=['clipart','image'].includes(focused?.type)?focused:null;
 $('clipart-controls').hidden=!clip;
 if(clip)$('clipart-flip').value=clip.flip;
 updateFigureOptions(clip,local);
 // The figure picker scans the whole surface. Populate it on opening Format.
 if(activePanel==='format')refreshFigureGroup(local||doc,Boolean(local));

 const words=editableStyleWords(selection);
 updateHeadingControl();
 const hasWords=words.length>0;
 const target=activeNestedTarget(),editable=target?nestedSelection(target).items:scopedEditItems();
 refreshNestedActions();
 $('delete').disabled=!editable.length;
 $('color-black').disabled=!hasWords;$('color-red').disabled=!hasWords;
 $('color-custom').disabled=!hasWords;$('color-picker').disabled=!hasWords;
 $('color-hex').disabled=!hasWords;
 if(hasWords)selectedColour=normalizeColour(words[0].color)||'#192433';
 refreshColourState();
 $('copy-selection').disabled=!editable.length;
 $('cut-selection').disabled=!editable.length;
 $('paste-selection').disabled=!doc;
 $('select-all').disabled=target?!target.words.length:local?!local.items.length:!doc?.items.length;
 $('selection-summary').textContent=editable.length
   ? editable.length+' selected' : 'No selection';
}
async function ensureArtworkCatalog(){
 if(artworkEntries)return artworkEntries;
 const response=await fetch('/artwork/catalog.json',{cache:'force-cache'});
 if(!response.ok)throw Error('Clip-art catalog missing');
 const data=await response.json();
 if(data.format!=='mdwnfr-artwork-v1'||data.count!==data.artworks?.length)throw Error('Invalid clip-art catalog');
 artworkEntries=data.artworks;artworkById=new Map(artworkEntries.map(a=>[a.id,a]));
 return artworkEntries;
}
function displayArtworkGrid(filter='',root=$('artwork-grid'),choose=chooseInsertArtwork){
 root.replaceChildren();
 const term=filter.trim().toLowerCase();
 for(const art of artworkEntries||[]){
  if(term&&!`${art.name} ${art.category} ${art.id}`.toLowerCase().includes(term))continue;
  const button=document.createElement('button');button.type='button';button.className='artwork-choice';
  button.title=art.name;button.setAttribute('aria-label','Preview '+art.name);
  const img=document.createElement('img');img.src='/artwork/'+art.file;img.loading='lazy';img.alt='';
  const label=document.createElement('span');label.textContent=art.name;
  button.append(img,label);
  button.onclick=()=>choose(art);
  button.setAttribute('aria-pressed',String(insertDraft?.object?.artwork_id===art.id));
  root.append(button);
 }
 if(!root.childElementCount){
  const message=document.createElement('p');message.className='artwork-empty';
  message.setAttribute('role','status');message.textContent='No artwork matches this search.';
  root.append(message);
 }
}
$('insert-clipart').onclick=()=>beginInsertSheet('clipart');
$('artwork-search').addEventListener('input',e=>displayArtworkGrid(e.target.value));

// All four insert screens share ONE uncommitted Python document preview.
// No CSS-only text approximation, duplicate compositor or interim save.
let insertTicket=0,insertPreviewTimer=null,insertPreviewVersion=0;
let insertReturnFocus=null;
function closeInsertSheet(){
 ++insertTicket;++insertPreviewVersion;
 if(insertPreviewTimer!==null)clearTimeout(insertPreviewTimer);
 insertPreviewTimer=null;
 const previous=insertDraft;
 // Direct manipulation must restore the original selected DOM node if a
 // gesture is cancelled or the Python transaction is rejected. Moving it into
 // the overlay kept pointer identity stable during the drag.
 if(previous?.gestureOnly&&previous.liveObject){
  if(previous.basePaper?.isConnected&&
     previous.liveObject.parentElement!==previous.basePaper)
   previous.basePaper.append(previous.liveObject);
  if(previous.savedStyle!==undefined)
   previous.liveObject.style.cssText=previous.savedStyle;
 }
 if(previous?.previewHost){
  previous.previewHost.remove();
  previous.basePaper?.classList.remove('draft-source-hidden');
 }
 insertDraft=null;
 // A newly opened page may have been virtualized before the first detail
 // paint. The temporary page is still visible, but Cancel must explicitly
 // restore the normal Python-rendered page instead of leaving empty paper.

 if(previous&&!previous.basePaper&&Number.isInteger(previous.pageIndex))
  void renderPageDetails(previous.pageIndex);
 $('insert-dialog-backdrop').hidden=true;
 $('pages').style.paddingBottom='';
 $('insert-sheet-confirm').disabled=true;
 if(previous&&!previous.gestureOnly&&insertReturnFocus){
  const focus=insertReturnFocus.isConnected&&insertReturnFocus.getClientRects().length?insertReturnFocus:$('format-toggle');
  insertReturnFocus=null;focus.focus({preventScroll:true});
 }
 updateObjectQuickActions();
}
function insertIndex(){
 const range=selectedRange();
 return range?range.end:caretIndex;
}
async function insertPrototype(action,index){
 const response=await rpc('transact',{document:doc,action:{...action,index}});
 return response.document.items[index];
}
async function beginInsertSheet(kind,existingId=null){
 if(!doc||!ready||!['clipart','image','table'].includes(kind))return;
 const original=existingId?objectById(existingId):null;
 if(original&&original.type!==kind)return;
 closeInsertSheet();insertReturnFocus=document.activeElement;closePanels();
 const token=insertTicket,index=original?logicalIndexById.get(original.id):insertIndex();
 insertDraft={token,kind,index,existingId,object:original?structuredClone(original):null,busy:false,valid:false,
  documentId:doc.id,revision:doc.revision,path:localPath.slice()};
 $('object-quick-actions').hidden=true;$('word-quick-actions').hidden=true;
 $('insert-dialog-backdrop').hidden=false;
 if(innerWidth<=720)$('pages').style.paddingBottom='max(42dvh,330px)';
 $('insert-sheet-title').textContent=(original?'Edit ':'Insert ')+({clipart:'Clip Art',image:'Image',table:'Table'}[kind]);
 $('insert-sheet-confirm').textContent=kind==='table'?'Insert':'Done';
 for(const name of ['clipart','image','table'])$('insert-screen-'+name).hidden=name!==kind;
 $('insert-sheet-confirm').disabled=true;
 $('insert-preview-status').textContent='Choose an item to preview it on the page';
 try{
  if(kind==='table'){
   resetTablePicker((currentLocalRegister()||doc).direction);
  }else if(kind==='clipart'){
   await ensureArtworkCatalog();
   if(insertDraft?.token!==token)return;
   displayArtworkGrid($('artwork-search').value);
  }else{
   $('insert-image-name').textContent=original?.name||'No picture selected';
   $('insert-image-thumbnail').hidden=!original;
   if(original)$('insert-image-thumbnail').src=original.data_url;
  }
  if(insertDraft?.object)requestInsertPreview();
 }catch(error){
  if(insertDraft?.token===token)$('insert-preview-status').textContent=error.message;
 }
 $('insert-sheet').focus();
}
const resetTablePicker=installTablePicker($('insert-screen-table'),size=>{
 if(insertDraft?.kind!=='table'||insertDraft.busy)return;
 insertDraft.size=size;
 $('insert-sheet-confirm').disabled=false;
 $('insert-preview-status').textContent='';
});

async function chooseInsertArtwork(art){
 const draft=insertDraft;
 if(!draft||draft.kind!=='clipart'||draft.busy)return;
 draft.busy=true;
 try{
  const embedded=await prepareCatalogueArtwork(art);
  if(insertDraft!==draft)return;
  const created=await insertPrototype({op:'insert_clipart',
    artwork_id:art.id,embedded,fixed_size:true},draft.index);
  if(insertDraft!==draft)return;
  draft.object=created;
  $('insert-artwork-name').textContent=art.name;
  displayArtworkGrid($('artwork-search').value);
  requestInsertPreview();
 }catch(err){$('insert-preview-status').textContent=err.message;}
 finally{draft.busy=false;}
}
function previewDocument(){
 const d=insertDraft;
 if(!d?.object||!doc)return null;
 const items=doc.items.slice();
 if(d.existingId)items[d.index]=d.object;
 else items.splice(d.index,0,d.object);
 // Preview revision lives only in this isolated worker call. The active
 // editor session never receives a speculative transaction.
 return {...doc,items,revision:doc.revision};
}
function requestInsertPreview(){
 const d=insertDraft;if(!d?.object)return;
 d.valid=false;$('insert-sheet-confirm').disabled=true;
 if(insertPreviewTimer!==null)clearTimeout(insertPreviewTimer);
 const version=++insertPreviewVersion;
 insertPreviewTimer=setTimeout(()=>{insertPreviewTimer=null;
   void runInsertPreview(d,version);},130);
}

// Keep a temporary page composition on the ACTUAL writing surface. The saved
// Python editor session is unaffected until Done. Surrounding text is drawn
// from the same authoritative compositor as the normal page.
function showDraftPage(d,page,placement){
 const slot=pageSlots[page.index]||pageSlots.at(-1);
 if(!slot)throw Error('Writing surface is not available');
 d.pageIndex=pageSlots.indexOf(slot);
 const base=slot.shell.querySelector(':scope > .paper:not(.draft-paper)');
 // Detached scratch paper is safe to paint: it uses the same renderer and zoom.
 const scratch=document.createElement('div');
 paintPageContent(null,page,scratch);
 const rendered=scratch.querySelector('.paper');
 if(!rendered)throw Error('The page preview cannot be rendered');
 rendered.classList.add('draft-paper');
 const replacement=rendered.querySelector('[data-id="'+CSS.escape(d.object.id)+'"]');
 if(!replacement)throw Error('Object is not on this page');
 let actual=replacement;
 if(d.dragging && d.liveObject?.isConnected){
  // Do NOT destroy the selected DOM element mid-gesture. Pointer capture and
  // touch stability depend on retaining its identity while other text reflows.
  actual=d.liveObject;
  replacement.replaceWith(actual);
 }
 actual.classList.add('selected','draft-object');
 actual.style.pointerEvents='auto';
 actual.setAttribute('aria-label','Move or resize selected '+d.kind);
 actual.querySelectorAll('.art-resize').forEach(handle=>handle.style.pointerEvents='auto');
 if(!d.dragging){
  actual.style.transform='';
  actual.style.left=mm(placement.x);
  actual.style.top=mm(placement.y);
  actual.style.width=mm(placement.width_mm);
  actual.style.height=mm(placement.height);
 }
 if(!actual.dataset.draftPointerBound){
  actual.dataset.draftPointerBound='true';
  actual.addEventListener('pointerdown',e=>draftObjectPointerDown(e,d),true);
 }
 let host=d.previewHost;
 if(!host||host.parentElement!==slot.shell){
  if(host)host.remove();
  if(d.basePaper)d.basePaper.classList.remove('draft-source-hidden');
  host=document.createElement('div');host.className='draft-page-layer';
  d.previewHost=host;d.basePaper=base;
  slot.shell.append(host);
 }
 d.basePaper?.classList.add('draft-source-hidden');
 host.replaceChildren(rendered);
 d.liveObject=actual;
 d.placement=placement;
 d.previewPage=page;
 if(!d.firstPositionShown){
  d.firstPositionShown=true;
  // Keep the *whole* editable object reachable above the mobile sheet.
  // Otherwise a press on obscured ink dismisses the draft instead of moving it.
  slot.shell.scrollIntoView({behavior:'auto',block:'nearest',inline:'nearest'});
  if(innerWidth<=720){
   requestAnimationFrame(()=>{
    if(insertDraft!==d||d.dragging||!actual.isConnected)return;
    const area=$('canvas-area');
    const sheet=$('insert-sheet').getBoundingClientRect();
    const viewport=area.getBoundingClientRect();
    const rect=actual.getBoundingClientRect();
    const safeTop=viewport.top+22,safeBottom=Math.min(viewport.bottom,sheet.top)-22;
    const space=Math.max(44,safeBottom-safeTop);
    const displacement=rect.height>space?rect.top-safeTop:
      Math.max(rect.bottom-safeBottom,Math.min(0,rect.top-safeTop));
    if(Math.abs(displacement)>2)area.scrollTop+=displacement;
   });
  }
 }
}
function draftObjectPointerDown(e,d){
 if(insertDraft!==d||!d.object||e.button!==0)return;
 e.preventDefault();e.stopPropagation();e.stopImmediatePropagation();
 const resizing=Boolean(e.target.closest('.art-resize'));
 const baseline=structuredClone(d.object);
 const placement=d.placement,page=d.previewPage;
 if(!placement||!page)return;
 const unit=Math.max(.1,zoom)*pxmm;
 const node=d.liveObject;
 d.dragging=true;
 let moved=false,lastUpdate=0;
 trackObjectPointer(e,{node,threshold:0,
  onMove:({dx,dy})=>{
   moved=true;
   const x=dx/unit,y=dy/unit;
   if(resizing){
    d.object.width_mm=Math.min(300,Math.max(6,Math.round((placement.width_mm+x)*10)/10));
    node.style.width=mm(d.object.width_mm);
   }else{
    d.object.x_offset_mm=Math.max(-2000,Math.min(2000,
     Math.round(((baseline.x_offset_mm||0)+(doc.direction==='rtl'?-x:x))*10)/10));
    const margins=doc.margins_mm||{top:18,bottom:18};
    const room=Math.max(0,page.height-margins.top-margins.bottom-placement.height);
    d.object.y_align=Math.min(1,Math.max(0,
     (baseline.y_align??.5)+(room?y/room:0)));
    node.style.transform='translate('+x*pxmm+'px,'+y*pxmm+'px)';
   }
   const now=performance.now();
   if(now-lastUpdate>160){lastUpdate=now;requestInsertPreview();}
  },
  onCancel:()=>{
   d.object=baseline;d.dragging=false;
   node.style.transform='';requestInsertPreview();
  },
  onFinish:()=>{
   d.dragging=false;node.style.transform='';
   if(moved)requestInsertPreview();
  }
 });
}
async function runInsertPreview(d,version){
 if(insertDraft!==d)return;
 $('insert-preview-status').textContent='Updating the writing page…';
 try{
  const response=await layoutRpc('layout',{document:previewDocument()});
  if(insertDraft!==d||version!==insertPreviewVersion)return;
  // A draft may finish before the initial Python layout has painted a page.
  // Retain it until paint() supplies the only authoritative writing surface.
  if(!pageSlots.length){
   d.awaitingPageShell=true;
   $('insert-preview-status').textContent='Preparing the writing page…';
   return;
  }
  const pages=response.layout.pages;
  const page=pages.find(p=>p.columns.some(c=>c.placements.some(pos=>pos.id===d.object.id)));
  if(!page)throw Error('The object does not fit on the document');
  const position=page.columns.flatMap(c=>c.placements).find(pos=>pos.id===d.object.id);
  showDraftPage(d,page,position);
  $('insert-preview-status').textContent='Preview on page · changes are not saved';
  d.valid=true;$('insert-sheet-confirm').disabled=false;
 }catch(error){
  if(insertDraft===d&&version===insertPreviewVersion){
   d.valid=false;$('insert-sheet-confirm').disabled=true;
   $('insert-preview-status').textContent='Unable to preview: '+error.message;
  }
 }
}
function glyphKeyRows(container,group,columns,accept){
 container.replaceChildren();
 const signs=glyphGroups[group];
 for(let i=0;i<signs.length;i+=columns){
  const row=document.createElement('div');row.className='key-row';
  for(const sign of signs.slice(i,i+columns)){
   const key=document.createElement('button');key.type='button';key.className='key';
   if(container.id==='keys')key.tabIndex=i===0&&!row.children.length?0:-1;
   key.append(facingSignNode(sign.glyph,'key-glyph'));
   key.title=sign.code;key.setAttribute('aria-label',sign.code+' '+sign.glyph);
   bindSign(key,sign.glyph,accept);
   row.append(key);
  }
  container.append(row);
 }
}
function numeralKeyRow(container,accept){
 container.replaceChildren();
 for(const n of numerals){
  const key=document.createElement('button');key.type='button';key.className='numkey';
  if(container.id==='numbers')key.tabIndex=container.children.length?-1:0;
  key.append(facingSignNode(n.sign,'glyph'));key.title='Egyptian numeral '+n.value;
  key.setAttribute('aria-label','Egyptian numeral '+n.value);
  bindSign(key,n.sign,accept);
  container.append(key);
 }
}
$('insert-image-choose').onclick=()=>$('insert-image-file').click();
$('insert-image-file').addEventListener('change',async e=>{
 const file=e.target.files?.[0];e.target.value='';
 const d=insertDraft;if(!file||d?.kind!=='image'||d.busy)return;
 d.busy=true;
 try{
  $('insert-preview-status').textContent='Preparing embedded image…';
  const image=await prepareImportedImage(file);
  const created=await insertPrototype({op:'insert_image',...image,fixed_size:true},d.index);
  if(insertDraft!==d)return;
  d.object=created;
  $('insert-image-name').textContent=file.name;
  $('insert-image-thumbnail').src=created.data_url;
  $('insert-image-thumbnail').hidden=false;
  requestInsertPreview();
 }catch(error){if(insertDraft===d)$('insert-preview-status').textContent=error.message;}
 finally{d.busy=false;}
});
$('insert-sheet-cancel').onclick=closeInsertSheet;
// A contextual inspector is not a modal dialog. Touching outside it and the
// draft object dismisses the uncommitted draft, returning to the real page.
document.addEventListener('pointerdown',e=>{
 if(!insertDraft)return;
 if(e.target.closest('#insert-sheet,.draft-object'))return;
 closeInsertSheet();
},true);
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&!$('insert-dialog-backdrop').hidden){
  e.preventDefault();e.stopImmediatePropagation();closeInsertSheet();
 }
},true);
$('insert-sheet-confirm').onclick=async()=>{
 const d=insertDraft;
 if(!d||d.busy)return;
 if(d.kind==='table'){
  if(doc?.id!==d.documentId||doc.revision!==d.revision||JSON.stringify(localPath)!==JSON.stringify(d.path)){closeInsertSheet();status('Writing destination changed',true);return;}
  const {rows,columns,orientation}=d.size;
  if(!Number.isInteger(rows)||rows<1||rows>24||!Number.isInteger(columns)||columns<1||columns>12)return;
  d.busy=true;$('insert-sheet-confirm').disabled=true;
  if(!await insertWritingContainer('table',rows,columns,orientation)&&insertDraft===d){
   d.busy=false;$('insert-sheet-confirm').disabled=false;$('insert-preview-status').textContent='Table does not fit the writing frame';
  }
  return;
 }
 if(!d.object||!d.valid)return;
 d.busy=true;$('insert-sheet-confirm').disabled=true;
 const action=d.existingId?{op:'splice',index:d.index,
  delete_count:1,objects:[d.object],fresh_ids:false}:
  {op:'insert_existing',index:d.index,object:d.object};
 const success=await apply(action);
 if(insertDraft!==d)return;
 if(success){
  const committedId=d.object.id;
  closeInsertSheet();clearSelection();
  caretIndex=Math.min(doc.items.length,d.index+1);
  updateSelection();
  // Reveal the real object after dismissing the temporary sheet. At a
  // readable phone zoom, a correct page object may be outside the viewport.
  requestAnimationFrame(()=>{
   const node=$('pages').querySelector('[data-id="'+CSS.escape(committedId)+'"]');
   if(!node||editorScreen.hidden)return;
   const bounds=node.getBoundingClientRect();
   const area=$('canvas-area').getBoundingClientRect();
   if(bounds.top<area.top+32||bounds.bottom>area.bottom-46||
      bounds.left<area.left+12||bounds.right>area.right-12)
    node.scrollIntoView({behavior:'instant',block:'center',inline:'nearest'});
  });
 }
 else{
  d.busy=false;d.valid=true;$('insert-sheet-confirm').disabled=false;
  $('insert-preview-status').textContent='Could not commit the object. Check the editor status and try again.';
 }
};

// Convert local PNG/JPEG/WebP into a portable PNG plus a conservative alpha
// contour. No Blob URL or file-system path is persisted in the document.
async function prepareImportedImage(file, trustedCatalogue=false){
 if(!file||!['image/png','image/jpeg','image/webp',...(trustedCatalogue?['image/svg+xml']:[])].includes(file.type))throw Error('Choose PNG, JPEG or WebP');
 if(file.size>8*1024*1024)throw Error('Image file exceeds the 8 MiB import limit');
 if(file.type!=='image/svg+xml')checkRaster(await file.arrayBuffer(),file.type);
 const url=URL.createObjectURL(file);
 let source;
 try {
  source=new Image();source.decoding='async';source.src=url;await source.decode();
  const naturalW=source.naturalWidth,naturalH=source.naturalHeight;
  if(!naturalW||!naturalH||naturalW>16000||naturalH>16000)throw Error('Unsupported image dimensions');
  const factor=Math.min(1,1600/Math.max(naturalW,naturalH),Math.sqrt(3_000_000/(naturalW*naturalH)));
  const w=Math.max(1,Math.round(naturalW*factor)),h=Math.max(1,Math.round(naturalH*factor));
  const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  if(!ctx)throw Error('Canvas is unavailable');
  ctx.clearRect(0,0,w,h);ctx.drawImage(source,0,0,w,h);
  // Store a real two-dimensional alpha mask. A column queries its exact
  // occupied pixels; the renderer never calculates the silhouette.
  const maskCanvas=document.createElement('canvas');maskCanvas.width=256;maskCanvas.height=256;
  const maskContext=maskCanvas.getContext('2d',{willReadFrequently:true});
  if(!maskContext)throw Error('2D silhouette canvas unavailable');
  maskContext.clearRect(0,0,256,256);maskContext.drawImage(canvas,0,0,256,256);
  const maskPixels=maskContext.getImageData(0,0,256,256).data;
  const maskBytes=new Uint8Array(8192);
  let occupied=false;
  for(let p=0;p<65536;p++)if(maskPixels[p*4+3]>8){occupied=true;maskBytes[p>>3]|=1<<(7-(p&7));}
  if(!occupied)throw Error('Image has no visible pixels');
  const mask=btoa(String.fromCharCode(...maskBytes));
  const data_url=canvas.toDataURL('image/png');
  if(data_url.length>11_200_000)throw Error('Normalized PNG exceeds embedded image limit');
  return {data_url,pixel_width:w,pixel_height:h,mask,
   name:(file.name||'Imported image').slice(0,120),width_mm:65};
 }finally{URL.revokeObjectURL(url);}
}
// Table data is a nested word list. All edits are sent as one Python
// transaction and the page only mirrors the resulting geometry.
$('insert-cartouche').onclick=()=>insertWritingContainer('cartouche');
let rootNestedWrite=false,nestedWordId=null,nestedRangeEnd=null,nestedCaret=null,localCaret=null,localAll=false;
function clearNestedRange(index=null,keepDraft=false){
 nestedWordId=null;nestedRangeEnd=null;nestedCaret=index;if(!keepDraft)buffer=[];
}
function nestedSelection(target){
 const words=target.words,a=nestedWordId?words.findIndex(w=>w.id===nestedWordId):-1;
 if(a<0)return {index:Math.min(nestedCaret??words.length,words.length),items:[]};
 const b=words.findIndex(w=>w.id===nestedRangeEnd),end=b<0?a:b;
 return {index:Math.min(a,end),items:words.slice(Math.min(a,end),Math.max(a,end)+1)};
}
function resetLocalEditor(){
 rootNestedWrite=false;nestedWordId=nestedRangeEnd=nestedCaret=localCaret=null;localAll=false;selectedTableCell=null;
 localPath=[];localSelectedId=null;localWordEdit=false;localDocumentId=null;localFieldsKey=null;linkPlacement=null;
 localCell=null;localNestedWrite=false;localRangeAnchor=null;localRangeFocus=null;
}
function currentLocalRegister(){
 if(!doc||localDocumentId!==doc.id||!localPath.length||selectedId!==localPath[0])return null;
 let items=doc.items,node=null;
 for(const id of localPath){
  node=items===doc.items?items[logicalIndexById.get(id)]:items.find(i=>i.id===id);
  if(node?.type!=='register')return null;
  items=node.items;
 }
 return node;
}
function localRangeWords(scope=currentLocalRegister()){
 if(!scope||!localRangeAnchor||!localRangeFocus)return [];
 const a=scope.items.findIndex(i=>i.id===localRangeAnchor),b=scope.items.findIndex(i=>i.id===localRangeFocus);
 if(a<0||b<0)return [];
 const words=scope.items.slice(Math.min(a,b),Math.max(a,b)+1);
 return words.every(w=>w.type==='word')?words:[];
}
function localSelectedWords(scope=currentLocalRegister()){
 const range=localRangeWords(scope);
 if(range.length)return range;
 return scope?.items.filter(w=>w.id===localSelectedId&&w.type==='word')||[];
}
function localEditRange(scope=currentLocalRegister()){
 if(!scope)return null;
 if(localAll)return {start:0,end:scope.items.length};
 const words=localRangeWords(scope);
 const first=words[0]?.id||localSelectedId;
 if(!first)return null;
 const start=scope.items.findIndex(i=>i.id===first);
 return start<0?null:{start,end:start+(words.length||1)};
}
function scopedEditItems(){
 const local=currentLocalRegister();
 if(!local)return selectedItems();
 const range=localEditRange(local);
 return range?local.items.slice(range.start,range.end):[];
}
function clipboardContext(forPaste=false){
 const nested=activeNestedTarget();
 if(nested){
  const {index,items}=nestedSelection(nested);
  return {id:doc?.id,revision:doc?.revision,path:nested.local?localPath.slice():[],ids:items.map(w=>w.id),
   index,count:items.length,nested:{id:nested.owner.id,cell:nested.cell?.id},forPaste};
 }
 const local=currentLocalRegister(),range=local?localEditRange(local):selectedRange();
 // A selected register is a writing destination, like the keyboard's
 // register destination. Paste must not replace the container itself.
 // Other commands (copy, cut and delete) still select the container.
 const target=forPaste?(local?local.items.find(i=>i.id===localSelectedId&&i.type==='register'):selectedRegister()):null;
 if(target&&!localNestedWrite)return {id:doc?.id,revision:doc?.revision,
  path:[...(local?localPath:[]),target.id],ids:[],index:target.items.length,
  count:0,nestedWrite:false,forPaste:true};
 return {id:doc?.id,revision:doc?.revision,path:local?localPath.slice():[],
  ids:scopedEditItems().map(i=>i.id),index:range?.start??(local?localCaret??local.items.length:caretIndex),
  count:range?range.end-range.start:0,nestedWrite:Boolean(local&&localNestedWrite),forPaste};
}
function clipboardContextCurrent(context){
 return JSON.stringify(context)===JSON.stringify(clipboardContext(context.forPaste));
}
function scopedClipboardApply(context,objects,receipt=null){
 const target=context.nested?activeNestedTarget():null;
 if(context.nested&&(!target||target.cell?.mode==='formula'||objects.some(o=>o.type!=='word'))){status('Only words can be pasted into a text cell or cartouche',true);return false;}
 const command=target?nestedWordsAction(target,objects):{op:'splice',index:context.index,delete_count:context.count,objects};
 const action=context.path.length?{op:'edit_register',id:context.path[0],path:context.path,command}:command;
 return apply(action,()=>clipboardContextCurrent(context),receipt);
}
function protectedClipboardSelection(context){
 if(context.nested)return false;
 const scope=context.path.length?currentLocalRegister():doc;
 const ids=new Set(context.ids);
 return (scope?.relations||[]).some(r=>ids.has(r.source_id)||ids.has(r.target_id));
}
function finishClipboardEdit(context,inserted=0){
 if(context.nested){clearNestedRange(context.index+inserted);updateFormatState();renderComposer();return;}
 if(context.path.length){
  // An implicit paste target becomes the active local writing scope only
  // after the authoritative edit succeeds. Failed fits keep prior focus.
  if(context.forPaste&&JSON.stringify(localPath)!==JSON.stringify(context.path)){
   resetLocalEditor();
   localDocumentId=doc.id;localPath=context.path.slice();
   selectedId=localPath[0];selectionAnchorId=selectedId;selectionFocusId=selectedId;
  }
  selectLocalItem(null);localCaret=context.index+inserted;refreshNestedActions();return;
 }
 clearSelection();editingId=null;buffer=[];caretIndex=context.index+inserted;updateSelection();renderComposer();
}
function localLinkSources(scope=currentLocalRegister()){
 const words=localSelectedWords(scope);
 return words.length?words:scope?.items.filter(w=>w.id===localSelectedId&&['image','clipart','register'].includes(w.type))||[];
}
function localObjectName(item){
 if(item.type==='word')return item.signs.join('');
 return item.asset_snapshot?.name||item.name||artworkById.get(item.artwork_id)?.name||item.artwork_id||
  (item.type==='register'?'Register ('+item.items.length+' items)':item.type);
}
function markLocalInputTarget(node){
 const active=localDocumentId===doc?.id&&localPath.length>0&&node.dataset.registerPath===JSON.stringify(localPath);
 node.classList.toggle('local-word-hit',Boolean(active&&node.classList.contains('register-word')));
 node.classList.toggle('local-writing-hit',Boolean(active&&(node.classList.contains('table-object')||node.classList.contains('cartouche-object'))));
}
function updateDocumentStyle(local){
 const profile=$('document-style'),snapshot=(local||doc)?.style_profile;
 // Keep custom and old snapshots intact, even if they share a draft ID.
 const current=draftStyles.find(style=>snapshot&&Object.keys(style).every(key=>style[key]===snapshot[key]));
 const available=current?draftStyles:[snapshot];
 profile.replaceChildren(...available.map(style=>new Option(style?.name||'Unprofiled document',style?.id||'unprofiled')));
 profile.value=snapshot?.id||'unprofiled';
 profile.disabled=!current||(!local&&doc?.surface!=='papyrus');
 profile.labels[0].textContent=local?'Level style':'Current style';
}
$('document-style').onchange=async e=>{
 const local=currentLocalRegister();
 const style=draftStyles.find(style=>style.id===e.target.value);
 if(!style)return;
 const command={op:'set_document',style_profile:style};
 if(!await (local?editLocal(command):apply(command)))updateDocumentStyle(currentLocalRegister());
};
function refreshLocalEditor(){
 scheduleLinkHandle();
 const local=currentLocalRegister();
 updateDocumentStyle(local);
 for(const node of $('pages').querySelectorAll('.register-object[data-id]'))
  node.classList.toggle('editing-local-scope',Boolean(local&&node.dataset.id===localPath[0]));
 updateHeadingControl();
 $('local-register-editor').hidden=!local;
 $('insert-register').disabled=!doc;
 $('register-wrap').disabled=Boolean(local);
 for(const id of ['register-unwrap','register-edit-content','register-write'])$(id).disabled=!selectedRegister()||Boolean(local);
 if(!local){if(localPath.length)resetLocalEditor();for(const node of $('pages').querySelectorAll('.local-selected,.local-word-hit,.local-writing-hit'))node.classList.remove('local-selected','local-word-hit','local-writing-hit');return;}
 if((localRangeAnchor||localRangeFocus)&&!localRangeWords(local).length){localRangeAnchor=null;localRangeFocus=null;}
 const rangeWords=localRangeWords(local);
 const key=doc.id+':'+doc.revision+':'+localPath.join('/')+':'+localSelectedId+':'+(localCell?.cellId||'')+':'+localRangeAnchor+':'+localRangeFocus;
 if(key!==localFieldsKey){
  // Defer building the two full option lists until Format is visible.
  localFieldsKey=activePanel==='keyboard'?null:key;
  if(!local.items.some(i=>i.id===localSelectedId)){localSelectedId=null;localCell=null;localNestedWrite=false;}
  if(localCell){
   const table=local.items.find(i=>i.id===localCell.id&&i.type==='table');
   if(table)reconcileCellSelection(table,localCell);
   else{localCell=null;localNestedWrite=false;}
  }
  $('local-depth').textContent=$('editing-scope').textContent.split(' · ')[0]+' · '+local.items.length+(local.items.length===1?' item':' items')+(rangeWords.length>1?' · '+rangeWords.length+' words selected':'');
  if(localFieldsKey){
   const list=$('local-object');list.replaceChildren(new Option('Choose an item…',''));
   for(const [i,item] of local.items.entries())list.add(new Option((i+1)+'. '+localObjectName(item),item.id));
   list.value=localSelectedId||'';
  }
  const item=local.items.find(i=>i.id===localSelectedId);
  $('local-word-properties').hidden=item?.type!=='word';
  $('local-enter').disabled=!['register','table','cartouche'].includes(item?.type);
  $('local-enter').textContent=item?.type==='cartouche'?'Write inside cartouche':item?.type==='table'?'Write in selected cell':'Enter selected register';
  $('local-up').disabled=localPath.length===1;
  $('local-delete').disabled=!item;
  const idx=local.items.indexOf(item);
  $('local-earlier').disabled=idx<=0;$('local-later').disabled=idx<0||idx>=local.items.length-1;
  const link=local.relations.find(r=>r.source_id===item?.id);
  if(localFieldsKey){
   const targets=$('local-link-target');targets.replaceChildren(new Option('No target',''));
   for(const other of local.items.filter(o=>o.id!==item?.id&&['image','clipart','register'].includes(o.type)))
    targets.add(new Option(localObjectName(other),other.id));
   targets.value=link?.target_id||'';
  }
  setRelationOptions($('local-link-kind'),item,link?.kind);
  $('local-link-x').value=displayPercent(link?.anchor.x??.5);$('local-link-y').value=displayPercent(link?.anchor.y??0);
  $('local-link-save').disabled=!item||!['word','clipart','image','register'].includes(item.type);
  const sources=localLinkSources(local),sourceIds=new Set(sources.map(w=>w.id));
  const links=local.relations.filter(r=>sourceIds.has(r.source_id));
  $('local-link-pick').disabled=!sources.length||Boolean(links.length);
  $('local-link-remove').disabled=!links.length;$('local-link-place').disabled=!link||Boolean(link?.pending);
 }
 for(const node of $('pages').querySelectorAll('[data-register-path]')){
  const active=node.dataset.registerPath===JSON.stringify(localPath)&&(localAll||node.dataset.childId===localSelectedId||rangeWords.some(w=>w.id===node.dataset.childId));
  node.classList.toggle('local-selected',active);
  markLocalInputTarget(node);
  if(node.classList.contains('table-object'))for(const cell of node.querySelectorAll('.table-cell-view'))
   cell.classList.toggle('active',active&&localCell?.id===localSelectedId&&
    Number(cell.dataset.row)===localCell.row&&Number(cell.dataset.column)===localCell.column);
 }
}
function selectLocalItem(id,extend=false){
 const local=currentLocalRegister();
 if(!local)return false;
 const item=local.items.find(i=>i.id===id);
 if(extend&&item?.type==='word'&&(localRangeAnchor||localSelectedWords(local).length)){
  const anchor=localRangeAnchor||localSelectedId;
  const a=local.items.findIndex(i=>i.id===anchor),b=local.items.indexOf(item);
  if(a<0||local.items.slice(Math.min(a,b),Math.max(a,b)+1).some(i=>i.type!=='word')){
   status('Select a contiguous word range within this register',true);return false;
  }
  localRangeAnchor=anchor;localRangeFocus=id;localSelectedId=anchor===id?id:null;
 }else{
  localSelectedId=item?.id||null;
  localRangeAnchor=item?.type==='word'?id:null;localRangeFocus=localRangeAnchor;
 }
 resetLocalCaret();buffer=[];
 updateFormatState();updateObjectQuickActions();renderComposer();drawSelectionHandles();return true;
}
function resetLocalCaret(index=null){
 nestedWordId=nestedRangeEnd=nestedCaret=null;localCaret=index;
 localAll=false;localWordEdit=false;localCell=null;localNestedWrite=false;editingId=null;
}
function localHitAtPoint(root,x,y,wordsOnly=false){
 if(!root||!currentLocalRegister())return null;
 const path=JSON.stringify(localPath);
 const hits=[...root.querySelectorAll('[data-register-path]')].filter(n=>{
  if(n.dataset.registerPath!==path||(wordsOnly&&!n.classList.contains('register-word')))return false;
  const b=n.getBoundingClientRect();
  return x>=b.left&&x<=b.right&&y>=b.top&&y<=b.bottom;
 });
 return hits.at(-1)||null;
}
function selectLocalAtPoint(root,event){
 const direct=event.target?.closest(event.shiftKey?'.local-word-hit':'.local-word-hit,.local-writing-hit');
 const hit=direct&&direct.dataset.registerPath===JSON.stringify(localPath)?direct:
  localHitAtPoint(root,event.clientX,event.clientY,Boolean(event.shiftKey));
 if(event.shiftKey&&!hit)return;
 if(!selectLocalItem(hit?.dataset.childId||null,Boolean(event.shiftKey)))return;
 if(hit?.classList.contains('table-object')){
  const directCell=event.target?.closest('.table-cell-view');
  const cell=directCell&&hit.contains(directCell)?directCell:[...hit.querySelectorAll('.table-cell-view')].find(n=>{
   const b=n.getBoundingClientRect();
   return event.clientX>=b.left&&event.clientX<=b.right&&event.clientY>=b.top&&event.clientY<=b.bottom;
  });
  if(cell){
   const row=Number(cell.dataset.row),column=Number(cell.dataset.column);
   const table=currentLocalRegister()?.items.find(i=>i.id===localSelectedId&&i.type==='table');
   const entry=table?.rows[row]?.[column];
   if(entry){localCell={id:table.id,row,column,cellId:entry.id};localNestedWrite=true;openNestedKeyboard(event.target.closest('[data-nested-word-id]')?.dataset.nestedWordId);}
  }
 }else if(hit?.classList.contains('cartouche-object')){
  localNestedWrite=true;openNestedKeyboard(event.target.closest('[data-nested-word-id]')?.dataset.nestedWordId);
 }
}
// Capture the real local writing target before the enclosing paper can route
// the event to the root register. Do not override a visual link pick.
$('pages').addEventListener('click',event=>{
 if(pendingLinkPick||linkPlacement||suppressWordClick||suppressPaperClick)return;
 if(event.target.closest('.table-grip'))return;
 const node=event.target.closest('.local-word-hit,.table-object[data-register-path],.cartouche-object[data-register-path]');
 if(!node)return;
 if(node.dataset.registerPath!==JSON.stringify(localPath)){
  if(!node.matches('.table-object,.cartouche-object'))return;
  const path=JSON.parse(node.dataset.registerPath);
  selectWord(path[0]);localDocumentId=doc.id;localPath=path;localFieldsKey=null;refreshLocalEditor();
 }
 if(!currentLocalRegister())return;
 event.stopPropagation();
 selectLocalAtPoint(linkNode([],localPath[0]),event);
},true);
$('pages').addEventListener('dblclick',event=>{
 if(pendingLinkPick||linkPlacement||suppressWordClick||!currentLocalRegister())return;
 const node=event.target.closest('.local-word-hit');
 if(!node||node.dataset.registerPath!==JSON.stringify(localPath))return;
 event.stopPropagation();
 selectLocalItem(node.dataset.childId);editLocalSelection();
},true);
function editLocalSelection(){
 const local=currentLocalRegister();
 const item=local?.items.find(i=>i.id===localSelectedId);
 if(item?.type==='register'){localAll=false;localCaret=null;localPath=[...localPath,item.id];localSelectedId=null;localRangeAnchor=null;localRangeFocus=null;localCell=null;localNestedWrite=false;updateFormatState();renderComposer();return;}
 if(item?.type==='table'){
  if(localCell?.id!==item.id){status('Choose a cell on the papyrus first',true);return;}
  localNestedWrite=true;openNestedKeyboard();return;
 }
 if(item?.type==='cartouche'){localNestedWrite=true;openNestedKeyboard();return;}
 if(item?.type==='word'){
  localWordEdit=true;editingId=null;buffer=item.signs.slice();renderComposer();
  if(activePanel!=='keyboard')switchPanel('keyboard');
 }else if(item&&activePanel!=='format'){
  switchPanel('format');$('local-register-editor').closest('details').open=true;
  $('local-register-editor').scrollIntoView({block:'nearest'});
 }
}
async function editLocal(command){
 const local=currentLocalRegister();if(!local)return false;
 const path=localPath.slice(),id=localDocumentId,revision=doc.revision;
 const result=await apply({op:'edit_register',id:path[0],path,command},
  ()=>doc?.id===id&&doc.revision===revision&&JSON.stringify(localPath)===JSON.stringify(path)&&Boolean(currentLocalRegister()));
 if(result&&doc?.id===id)refreshLocalEditor();
 return result;
}
$('register-edit-content').onclick=()=>{
 const item=selectedRegister();if(!item){status('Select a register first',true);return;}
 // Reconcile the single-selection ID with the range before entering the scope.
 selectionAnchorId=item.id;selectionFocusId=item.id;selectedId=item.id;
 localDocumentId=doc.id;localPath=[item.id];localSelectedId=null;localRangeAnchor=null;localRangeFocus=null;localWordEdit=false;localFieldsKey=null;
 refreshLocalEditor();updateFormatState();renderComposer();updateObjectQuickActions();
 $('local-register-editor').scrollIntoView({block:'nearest'});
};
$('local-exit').onclick=()=>{resetLocalEditor();buffer=[];refreshLocalEditor();renderComposer();updateFormatState();};
$('local-object').onchange=e=>selectLocalItem(e.target.value);
$('local-enter').onclick=editLocalSelection;
$('local-up').onclick=()=>{
 if(localPath.length<2)return;
 localAll=false;localCaret=null;localSelectedId=localPath.pop();localRangeAnchor=null;localRangeFocus=null;localWordEdit=false;localCell=null;localNestedWrite=false;buffer=[];updateFormatState();renderComposer();
};
$('local-edit-word').onclick=editLocalSelection;
$('local-write').onclick=()=>{selectLocalItem(null);openNestedKeyboard();};
$('local-delete').onclick=async()=>{
 const item=currentLocalRegister()?.items.find(i=>i.id===localSelectedId);if(!item)return;
 if(await editLocal({op:'delete',id:item.id}))selectLocalItem(null);
};
async function moveLocal(delta){
 const local=currentLocalRegister();if(!local)return;
 const index=local.items.findIndex(i=>i.id===localSelectedId),next=index+delta;
 if(index>=0&&next>=0&&next<local.items.length)await editLocal({op:'move',id:localSelectedId,index:next});
}
$('local-earlier').onclick=()=>moveLocal(-1);
$('local-later').onclick=()=>moveLocal(1);
$('local-link-save').onclick=()=>{
 const local=currentLocalRegister(),source=localSelectedId,target=$('local-link-target').value;
 if(!local||!source||!target)return;
 const relation={source_id:source,target_id:target,kind:$('local-link-kind').value,
  ...(local.items.find(i=>i.id===source)?.type==='word'?{flow:false}:{}),anchor:{x:Number($('local-link-x').value)/100,y:Number($('local-link-y').value)/100}};
 void editLocal({op:'set_document',relations:[...local.relations.filter(r=>r.source_id!==source),relation]});
};
$('local-link-remove').onclick=()=>{
 const local=currentLocalRegister(),ids=new Set(localLinkSources(local).map(w=>w.id));
 if(local&&ids.size)void editLocal({op:'set_document',relations:local.relations.filter(r=>!ids.has(r.source_id))});
};
async function insertWritingContainer(kind,rows=2,columns=2,orientation='horizontal'){
 const local=currentLocalRegister();
 const index=local?(localCaret??localEditRange(local)?.end??local.items.length):insertIndex();
 const command=kind==='table'?{op:'insert_table',rows,columns,orientation,index}:{op:'insert_cartouche',orientation:'vertical',index};
 if(!await (local?editLocal(command):apply(command)))return false;
 const child=(local?currentLocalRegister():doc)?.items[index];
 closeInsertSheet();closePanels();
 if(child?.type===kind){
  if(local)selectLocalItem(child.id);else selectWord(child.id);
  requestAnimationFrame(()=>linkNode(local?localPath:[],child.id)?.scrollIntoView({block:'nearest',inline:'nearest'}));
 }
 return true;
}
function localUsableHeight(local){
 return local.height_mm-2*Math.min(80,local.height_mm/local.style_profile.grid_rows);
}
function localArtworkWidth(local,aspect,preferred){
 const available=localUsableHeight(local);
 const limit=Math.min(300,available*aspect);
 if(!Number.isFinite(limit)||limit<6)throw Error('Artwork cannot fit inside this register at the minimum width');
 // Initial size is a conservative engineering default, not a historical rule.
 return Math.max(6,Math.floor(Math.min(limit,preferred,available*aspect*.5)*10)/10);
}
async function insertChildRegister(){
 const local=currentLocalRegister();if(!local)return;
 const available=localUsableHeight(local);
 if(available<20){status('This register is too short for a child register',true);return;}
 const height=Math.min(30,Math.max(20,Math.floor(available/2*10)/10));
 const index=localEditRange(local)?.start??local.items.length;
 if(await editLocal({op:'insert_register',height_mm:height,width_mm:height,direction:local.direction,border:false,fixed_width:true,index})){
  const child=currentLocalRegister()?.items[index];
  if(child?.type==='register'){selectLocalItem(child.id);closePanels();}
 }
}
$('local-load-art').onclick=async()=>{
 try{
  await ensureArtworkCatalog();
  $('local-art-picker').hidden=false;
  displayArtworkGrid($('local-art-search').value,$('local-art-grid'),insertLocalArtwork);
 }catch(e){status('Catalogue: '+e.message,true);}
};
$('local-art-search').oninput=e=>displayArtworkGrid(e.target.value,$('local-art-grid'),insertLocalArtwork);
async function insertLocalArtwork(art){
 const local=currentLocalRegister();
 if(!art||!local)return;
 const path=localPath.join('/'),identity=doc.id,revision=doc.revision;
 try{
  const embedded=await prepareCatalogueArtwork(art);
  const scope=currentLocalRegister();
  if(doc?.id!==identity||doc.revision!==revision||localPath.join('/')!==path||!scope){
   status('Register changed; choose the artwork again',true);return;
  }
  const width=localArtworkWidth(scope,art.default_width_mm/art.default_height_mm,Math.min(20,art.default_width_mm));
  const index=scope.items.length;
  if(await editLocal({op:'insert_clipart',artwork_id:art.id,embedded,width_mm:width,index,fixed_size:true})){
   const child=currentLocalRegister()?.items[index];
   if(child?.type==='clipart'){selectLocalItem(child.id);$('local-art-picker').hidden=true;}
  }
 }catch(e){status('Artwork: '+e.message,true);}
}
$('local-image-choose').onclick=()=>$('local-image-file').click();
$('local-image-file').addEventListener('change',async event=>{
 const file=event.target.files?.[0];event.target.value='';
 if(!file||!currentLocalRegister()||$('local-image-choose').disabled)return;
 const path=JSON.stringify(localPath),identity=doc.id,revision=doc.revision;
 $('local-image-choose').disabled=true;
 try{
  const image=await prepareImportedImage(file);
  if(doc?.id!==identity||doc.revision!==revision||JSON.stringify(localPath)!==path||!currentLocalRegister()){
   status('Register changed; choose the image again',true);return;
  }
  const scope=currentLocalRegister(),index=scope.items.length;
  const width=localArtworkWidth(scope,image.pixel_width/image.pixel_height,12);
  if(await editLocal({op:'insert_image',...image,width_mm:width,index,fixed_size:true})){
   const child=currentLocalRegister()?.items[index];
   if(child?.type==='image')selectLocalItem(child.id);
   status('Image added to register');
  }
 }catch(error){status('Image: '+error.message,true);}
 finally{$('local-image-choose').disabled=false;}
});
// Only canonical scope-local relations are edited. The same command serves
// typed percentages, tap placement, and continuous pointer movement.
function linkScope(mode){
 if(!doc||doc.id!==mode.documentId||doc.revision!==mode.revision)return null;
 if(mode.path.length&&JSON.stringify(localPath)!==JSON.stringify(mode.path))return null;
 const scope=mode.path.length?currentLocalRegister():doc;
 if(!scope||!scope.relations?.some(r=>r.source_id===mode.source&&r.target_id===mode.target))return null;
 return scope;
}
function linkNode(path,id){
 const nodes=$('pages').querySelectorAll(path.length?'[data-register-path]':'[data-id]');
 const key=JSON.stringify(path);
 return [...nodes].find(n=>path.length?n.dataset.registerPath===key&&n.dataset.childId===id:n.dataset.id===id);
}
async function commitLinkAnchor(mode,x,y){
 const scope=linkScope(mode);
 if(!scope){status('Document or register changed; select the linked item again',true);return false;}
 const old=scope.relations.find(r=>r.source_id===mode.source);
 const graphical=['attached','contained'].includes(old.kind);
 if(!Number.isFinite(x)||!Number.isFinite(y)||(graphical&&(x< -2||x>3||y< -2||y>3))){
  status('The requested anchor is outside the allowed range',true);return false;
 }
 if(!old.flow&&Math.abs(x-old.anchor.x)<1e-7&&Math.abs(y-old.anchor.y)<1e-7)return false;
 const command={op:'set_document',relations:scope.relations.map(r=>r.source_id===mode.source?{...r,anchor:{x,y},...(!graphical?{flow:false}:{})}:r)};
 const action=mode.path.length?{op:'edit_register',id:mode.path[0],path:mode.path,command}:command;
 const done=await apply(action,()=>Boolean(linkScope(mode)));
 if(done)status('Linked position saved');
 scheduleLinkHandle();return done;
}
function selectedComposition(){
 if(!doc||editorScreen.hidden||activePanel||insertDraft||linkPlacement||pendingLinkPick||!$('edit-menu').hidden||
    layoutCache?.document_id!==doc.id||layoutCache?.revision!==doc.revision)return null;
 const local=currentLocalRegister(),path=local?localPath.slice():[];
 const source=local?localSelectedId:selectedId,scope=local||doc;
 const item=scope.items.find(i=>i.id===source);
 const linked=scope.relations?.some(r=>!r.pending&&!r.flow&&(r.source_id===source||r.target_id===source));
 // Root independent objects have their own handles; local independent artwork
 // and registers share the scope-aware composition resize gesture.
 if(!item||['table','cartouche'].includes(item.type)||(!linked&&!(local&&['clipart','image','register'].includes(item.type))))return null;
 const relation=scope.relations.find(r=>!r.pending&&!r.flow&&r.source_id===source);
 return {documentId:doc.id,revision:doc.revision,path,source,target:relation?.target_id??null};
}
function localFreeMove(mode){
 if(!mode?.path.length||mode.target||!doc||doc.id!==mode.documentId||doc.revision!==mode.revision||
    JSON.stringify(localPath)!==JSON.stringify(mode.path))return null;
 const scope=currentLocalRegister();
 if(!scope||scope.relations.some(r=>!r.pending&&r.source_id===mode.source))return null;
 const item=scope.items.find(i=>i.id===mode.source&&['register','clipart','image'].includes(i.type));
 return item?{scope,item}:null;
}
async function commitLocalPosition(mode,delta,geometry){
 const context=localFreeMove(mode);
 if(!context)return false;
 const {scope,item}=context;
 const {dx,dy}=delta;
 const {unit,room,top,margin}=geometry;
 const clamp=(v,min,max)=>Math.max(min,Math.min(max,v));
 const command={op:['register','table','cartouche'].includes(item.type)?'set_nested_position':item.type==='image'?'set_image':'set_clipart',id:item.id};
 if(Math.abs(dx)>=2){
  const offset=clamp((item.x_offset_mm||0)+(scope.direction==='rtl'?-dx:dx)/unit,-2000,2000);
  command.x_offset_mm=Math.round(offset*10)/10;
 }
 if(Math.abs(dy)>=2&&room>0)
  command.y_align=Math.round(clamp((top+dy/unit-margin)/room,0,1)*10000)/10000;
 if(Object.keys(command).length===2||Object.keys(command).slice(2).every(k=>command[k]===item[k]))return false;
 const action={op:'edit_register',id:mode.path[0],path:mode.path,command};
 const done=await apply(action,()=>Boolean(localFreeMove(mode)));
 if(done)status('Local position saved');
 scheduleLinkHandle();return done;
}
// Bound artwork drags to the same physical writing frame as Python.
// The papyrus width is elastic; a fixed sheet or register is not.
function artworkDragLimit(aspect,parent=null){
 if(!(aspect>0))return 300;
 const page=layoutCache?.pages?.[0];
 const height=parent?.height_mm??page?.height??doc.papyrus_height_mm;
 const margin=parent?Math.min(80,height/parent.style_profile.grid_rows):null;
 const m=doc.margins_mm||{top:18,bottom:18,left:18,right:18};
 const usableHeight=parent?height-2*margin:height-m.top-m.bottom;
 let usableWidth=Infinity;
 if(parent?.fixed_width)usableWidth=parent.width_mm-2*margin;
 else if(!parent&&doc.surface!=='papyrus'&&page)
  usableWidth=page.width-m.left-m.right;
 // Round down, never round a physically valid limit above its frame.
 return Math.max(6,Math.floor(Math.min(300,usableHeight*aspect,usableWidth)*10+1e-7)/10);
}
function resizeScope(mode){
 if(!doc||doc.id!==mode.documentId||doc.revision!==mode.revision)return null;
 const local=currentLocalRegister();
 if(JSON.stringify(local?localPath:[])!==JSON.stringify(mode.path))return null;
 const scope=local||doc;
 if(!local&&!scope.relations?.some(r=>!r.pending&&(r.source_id===mode.source||r.target_id===mode.source)))return null;
 return scope.items.find(i=>i.id===mode.source&&['clipart','image','register'].includes(i.type))||null;
}
function scheduleLinkHandle(){
 if(linkHandleFrame)return;
 linkHandleFrame=requestAnimationFrame(()=>{
  linkHandleFrame=0;
  positionKeyboardLauncher();
  if(linkDrag)return;
  const handle=$('linked-move-handle'),resize=$('linked-resize-handle'),mode=selectedComposition();
  const source=mode&&linkNode(mode.path,mode.source),target=mode?.target&&linkNode(mode.path,mode.target);
  handle.hidden=true;resize.hidden=true;
  if(!source)return;
  const b=source.getBoundingClientRect(),v=$('canvas-area').getBoundingClientRect();
  if(!b.width||!b.height||b.right<v.left||b.left>v.right||b.bottom<v.top||b.top>v.bottom||v.width<56||v.height<56)return;
  const left=b.right+50<=v.right?b.right+5:b.left-49;
  const x=Math.max(v.left+3,Math.min(v.right-47,left));
  const canResize=Boolean(resizeScope(mode)),canMove=Boolean(target||localFreeMove(mode));
  const y=Math.max(v.top+3,Math.min(v.bottom-(canMove&&canResize?95:47),b.top+(b.height-44)/2));
  if(canMove){handle.style.left=x+'px';handle.style.top=y+'px';handle.hidden=false;}
  if(canResize){resize.style.left=x+'px';resize.style.top=(canMove?y+48:y)+'px';resize.hidden=false;}
 });
}
$('canvas-area').addEventListener('scroll',scheduleLinkHandle,{passive:true});
window.addEventListener('resize',scheduleLinkHandle);
$('linked-move-handle').addEventListener('pointerdown',event=>{
 if(event.button!==0||!event.isPrimary||linkDrag)return;
 const mode=selectedComposition();
 const free=mode&&localFreeMove(mode);
 const scope=mode?.target?linkScope(mode):free?.scope;
 const source=mode&&linkNode(mode.path,mode.source),target=mode?.target&&linkNode(mode.path,mode.target);
 if(!scope||!source||(!target&&!free))return;
 const owner=target?.getBoundingClientRect(),anchor=target&&scope.relations.find(r=>r.source_id===mode.source)?.anchor;
 if(target&&(!owner.width||!owner.height||!anchor))return;
 let geometry=null;
 if(free){
  const parent=linkNode(mode.path.slice(0,-1),mode.path.at(-1));
  const p=parent?.getBoundingClientRect(),b=source.getBoundingClientRect();
  if(!p?.height||!b.height)return;
  const unit=p.height/scope.height_mm,margin=Math.min(80,scope.height_mm/scope.style_profile.grid_rows);
  geometry={unit,margin,top:(b.top-p.top)/unit,room:Math.max(0,scope.height_mm-2*margin-b.height/unit)};
 }
 // A ghost outlines the source and all same-scope descendants; no preview
 // changes the document or claims to solve collisions before Python validates.
 const ids=new Set([mode.source]);
 for(let i=0;i<scope.relations.length;i++)
  for(const r of scope.relations)if(!r.pending&&ids.has(r.target_id))ids.add(r.source_id);
 const boxes=[...ids].map(id=>linkNode(mode.path,id)?.getBoundingClientRect()).filter(Boolean);
 const bounds={left:Math.min(...boxes.map(b=>b.left)),top:Math.min(...boxes.map(b=>b.top)),
  right:Math.max(...boxes.map(b=>b.right)),bottom:Math.max(...boxes.map(b=>b.bottom))};
 const handle=$('linked-move-handle'),preview=$('linked-move-preview');
 linkDrag=mode;
 const reset=()=>{preview.hidden=true;preview.style.transform='';handle.style.transform='';linkDrag=null;scheduleLinkHandle();};
 const update=({dx,dy})=>{
  preview.style.left=bounds.left+'px';preview.style.top=bounds.top+'px';
  preview.style.width=(bounds.right-bounds.left)+'px';preview.style.height=(bounds.bottom-bounds.top)+'px';
  preview.style.transform='translate('+dx+'px,'+dy+'px)';
  handle.style.transform='translate('+dx+'px,'+dy+'px)';preview.hidden=false;
 };
 if(!trackObjectPointer(event,{node:handle,escapeCancels:true,onMove:update,onCancel:reset,
  onFinish:({moved,dx,dy})=>{
   reset();
   if(moved){if(free)void commitLocalPosition(mode,{dx,dy},geometry);
    else void commitLinkAnchor(mode,anchor.x+dx/owner.width,anchor.y+dy/owner.height);}
  }}))reset();
});
$('linked-resize-handle').addEventListener('pointerdown',event=>{
 if(event.button!==0||!event.isPrimary||linkDrag)return;
 const mode=selectedComposition(),item=mode&&resizeScope(mode);
 const source=mode&&linkNode(mode.path,mode.source);
 if(!item||!source)return;
 const b=source.getBoundingClientRect();
 if(!b.width||!b.height)return;
 const isRegister=item.type==='register';
 const parent=currentLocalRegister();
 const initial=item.width_mm;
 const parentHeight=parent?.height_mm??doc.papyrus_height_mm;
 const localMargin=parent?Math.min(80,parentHeight/parent.style_profile.grid_rows):0;
 const availableHeight=parent?parentHeight-2*localMargin:
  (layoutCache?.pages?.[0]?.height??parentHeight)-(doc.margins_mm?.top??18)-(doc.margins_mm?.bottom??18);
 const maxHeight=Math.max(20,Math.min(2000,availableHeight));
 const pixelsPerMm=isRegister?b.height/item.height_mm:0;
 const measuredWidth=isRegister?b.width/pixelsPerMm:0;
 const handle=$('linked-resize-handle'),preview=$('linked-move-preview');
 linkDrag=mode;
 const reset=()=>{preview.hidden=true;preview.style.transform='';handle.style.transform='';linkDrag=null;scheduleLinkHandle();};
 const proposed=({dx,dy})=>{
  if(isRegister)return {
   width:Math.abs(dx)<2?initial:Math.max(20,Math.min(20000,Math.round((measuredWidth+dx/pixelsPerMm)*10)/10)),
   height:Math.abs(dy)<2?item.height_mm:Math.max(20,Math.min(maxHeight,Math.round((item.height_mm+dy/pixelsPerMm)*10)/10))
  };
  const sx=dx/b.width,sy=dy/b.height;
  return {width:Math.max(6,Math.min(artworkDragLimit(b.width/b.height,parent),Math.round(initial*(1+(Math.abs(sx)>=Math.abs(sy)?sx:sy))*10)/10))};
 };
 const update=delta=>{
  const size=proposed(delta);
  const w=isRegister?(Math.abs(delta.dx)<2?b.width:size.width*pixelsPerMm):b.width*size.width/initial;
  const h=isRegister?size.height*pixelsPerMm:b.height*size.width/initial;
  preview.style.left=b.left+'px';preview.style.top=b.top+'px';
  preview.style.width=w+'px';preview.style.height=h+'px';
  preview.style.transform='';preview.hidden=false;
  handle.style.transform='translate('+(w-b.width)+'px,'+(h-b.height)+'px)';
 };
 if(!trackObjectPointer(event,{node:handle,escapeCancels:true,onMove:update,onCancel:reset,
  onFinish:async delta=>{
   reset();
   if(!delta.moved)return;
   const {width,height}=proposed(delta);
   if(width===initial&&(!isRegister||height===item.height_mm))return;
   const command=isRegister?{op:'replace_register',id:item.id,object:{...structuredClone(item),width_mm:width,height_mm:height}}:
    {op:item.type==='image'?'set_image':'set_clipart',id:item.id,width_mm:width};
   const action=mode.path.length?{op:'edit_register',id:mode.path[0],path:mode.path,command}:command;
   if(await apply(action,()=>Boolean(resizeScope(mode))))status(isRegister?'Register size saved':'Artwork size saved');
   scheduleLinkHandle();
  }}))reset();
});
function beginLinkPlacement(path,source){
 const scope=path.length?currentLocalRegister():doc;
 const relation=scope?.relations?.find(r=>!r.pending&&r.source_id===source);
 if(!relation)return;
 linkPlacement={documentId:doc.id,revision:doc.revision,path:path.slice(),source,target:relation.target_id};
 closePanels();drawSelectionHandles();updateObjectQuickActions();scheduleLinkHandle();
 status('Choose the upper-left position of the linked item; Escape cancels');
}
$('local-link-place').onclick=()=>beginLinkPlacement(localPath,localSelectedId);
$('link-place').onclick=()=>beginLinkPlacement([],selectedId);
$('pages').addEventListener('click',event=>{
 const mode=linkPlacement;if(!mode)return;
 event.preventDefault();event.stopImmediatePropagation();
 visualPickClickUntil=performance.now()+500;
 linkPlacement=null;drawSelectionHandles();updateObjectQuickActions();
 if(!doc||mode.documentId!==doc.id||mode.revision!==doc.revision){status('Document changed; choose Place again',true);return;}
 const path=JSON.stringify(mode.path);
 const scope=mode.path.length?currentLocalRegister():doc;
 if(!scope||mode.path.length&&JSON.stringify(localPath)!==path)return;
 const nodes=$('pages').querySelectorAll(mode.path.length?'[data-register-path]':'[data-id]');
 const target=[...nodes].find(n=>mode.path.length?n.dataset.registerPath===path&&n.dataset.childId===mode.target:n.dataset.id===mode.target);
 if(!target){status('Bring the linked target into view, then choose Place again',true);return;}
 if(mode.path.length){
  const outer=$('pages').querySelector('[data-id="'+CSS.escape(mode.path[0])+'"]');
  const r=outer?.getBoundingClientRect();
  if(!r||event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom){
   status('Choose a point inside the register',true);return;
  }
 }
 const box=target.getBoundingClientRect();
 if(!box.width||!box.height)return;
 const x=(event.clientX-box.left)/box.width,y=(event.clientY-box.top)/box.height;
 void commitLinkAnchor(mode,x,y);
},true);
$('pages').addEventListener('dblclick',event=>{
 // Browsers can synthesize a double-click from two separate target picks.
 // The consumed placement click must not then open the target's inspector.
 if(performance.now()<visualPickClickUntil){event.preventDefault();event.stopImmediatePropagation();}
},true);
document.addEventListener('keydown',event=>{
 if(event.key==='Escape'&&linkPlacement){linkPlacement=null;drawSelectionHandles();updateObjectQuickActions();scheduleLinkHandle();status('Link placement canceled');}
},true);
function registerOptions(){
 const height=Math.min(100,Math.max(20,(doc.papyrus_height_mm-2*(doc.margins_mm?.top||0))/2));
 return {height_mm:height,width_mm:height,direction:doc.direction,border:false};
}
$('insert-register').onclick=async()=>{
 if(!doc)return;
 if(currentLocalRegister())return insertChildRegister();
 const index=selectedRange()?.start??caretIndex;
 if(await apply({op:'insert_register',index,...registerOptions(),fixed_width:true})){
  selectWord(doc.items[index].id);closePanels();
 }
};
$('register-write').onclick=()=>{
 if(currentLocalRegister()){localWordEdit=false;openNestedKeyboard();}
 else if(selectedRegister())openNestedKeyboard();
 else status('Select a register to write inside it',true);
};
$('register-wrap').onclick=async()=>{
 if(!doc)return;
 const range=selectedRange();
 if(!range){status('Select the text or objects to place in a register',true);return;}
 if(await apply({op:'wrap_register',index:range.start,count:range.end-range.start,...registerOptions()})){
  selectWord(doc.items[range.start].id);closePanels();
 }
};
$('register-unwrap').onclick=async()=>{
 const item=selectedId?objectById(selectedId):null;
 if(item?.type!=='register'){status('Select a register',true);return;}
 if(item.relations?.length){status('Remove or transfer local semantic links before unwrapping',true);return;}
 const index=logicalIndexById.get(item.id);
 if(await apply({op:'splice',index,delete_count:1,objects:item.items,fresh_ids:false}))closePanels();
};
function focusedRelationSources(){
 const local=currentLocalRegister();
 if(local)return {scope:local,path:localPath.slice(),sources:localLinkSources(local)};
 const selected=selectedItems();
 const sources=selected.length&&selected.every(w=>w.type==='word')?selected:
  selected.length===1&&['clipart','image','register'].includes(selected[0].type)?selected:[];
 return {scope:doc,path:[],sources};
}
function refreshSharedRelationControls(){
 const {scope,sources}=focusedRelationSources();
 const ids=new Set(sources.map(w=>w.id));
 const linked=(scope?.relations||[]).filter(r=>ids.has(r.source_id));
 const allLinked=sources.length>0&&linked.length===sources.length;
 const text=sources.length>0&&sources.every(w=>w.type==='word');
 const control=$('relation-kind');
 $('shared-relation-controls').hidden=!sources.length;
 $('relation-retarget').disabled=!allLinked;
 $('relation-new').disabled=!sources.length||linked.length>0;
 $('relation-unlink').disabled=!linked.length;
 $('relation-place').disabled=sources.length!==1||linked.length!==1||Boolean(linked[0]?.pending);
 control.replaceChildren(...(text?[['label','Label'],['speech','Speech'],['describes','Description']]:
  [['attached','Attached'],['contained','Contained']]).map(([v,label])=>new Option(label,v)));
 const kinds=new Set(linked.map(r=>r.kind));
 if(kinds.size>1){control.add(new Option('Mixed relationship kinds','mixed'));control.value='mixed';}
 else if(linked.length)control.value=linked[0].kind;
 control.disabled=!allLinked;
}
async function changeSharedRelationKind(kind){
 const {scope,path,sources}=focusedRelationSources(),ids=new Set(sources.map(w=>w.id));
 if(!scope||!ids.size||kind==='mixed')return;
 const revision=doc.revision,identity=doc.id;
 const relations=scope.relations.map(r=>ids.has(r.source_id)?{...r,kind}:r);
 const command={op:'set_document',relations};
 if(!await (path.length?editLocal(command):apply(command,()=>doc?.id===identity&&doc.revision===revision)))
  refreshSharedRelationControls();
}
$('relation-kind').onchange=e=>void changeSharedRelationKind(e.target.value);
$('relation-new').onclick=()=>{const {sources,path}=focusedRelationSources();beginVisualLinkPick(sources,path);};
$('relation-retarget').onclick=()=>{const {sources,path}=focusedRelationSources();beginVisualLinkPick(sources,path,true);};
$('relation-place').onclick=()=>{const {sources,path}=focusedRelationSources();if(sources.length===1)beginLinkPlacement(path,sources[0].id);};
$('relation-unlink').onclick=async()=>{
 const {scope,path,sources}=focusedRelationSources(),ids=new Set(sources.map(w=>w.id));
 if(!scope||!ids.size)return;
 const revision=doc.revision,identity=doc.id;
 const command={op:'set_document',relations:scope.relations.filter(r=>!ids.has(r.source_id))};
 if(await (path.length?editLocal(command):apply(command,()=>doc?.id===identity&&doc.revision===revision)))
  status('Relationships removed');
};
function displayPercent(value){return Math.round(value*10000)/100;}
function setRelationOptions(control,item,kind=null){
 const options=item?.type==='word'?[['label','Label'],['speech','Speech'],['describes','Description']]:
  [['attached','Attached'],['contained','Contained']];
 const previous=control.value;
 control.replaceChildren(...options.map(([value,label])=>new Option(label,value)));
 control.value=options.some(([value])=>value===(kind||previous))?(kind||previous):options[0][0];
}
let relationFieldsKey='';
function updateLinkControls(){
 if(!linkTarget||!doc||linkTarget.documentId!==doc.id||!objectById(linkTarget.objectId))linkTarget=null;
 const selected=selectedItems();
 const item=selected.length===1?selected[0]:null;
 const existing=item&&(doc?.relations||[]).find(r=>r.source_id===item.id);
 const key=doc?.id+':'+doc?.revision+':'+item?.id;
 if(relationFieldsKey!==key){
  relationFieldsKey=key;
  setRelationOptions($('link-kind'),item,existing?.kind);
  $('link-x').value=displayPercent(existing?.anchor.x??.5);
  $('link-y').value=displayPercent(existing?.anchor.y??0);
  if(existing)linkTarget={documentId:doc.id,objectId:existing.target_id};
 }
 const target=linkTarget?objectById(linkTarget.objectId):null;
 $('link-target-name').textContent=target?(target.type==='clipart'?(target.asset_snapshot?.name||artworkById.get(target.artwork_id)?.name||target.artwork_id):target.name||target.type)+' · '+(logicalIndexById.get(target.id)+1):'No target selected';
 $('link-target').disabled=!item||!['clipart','image','register'].includes(item.type);
 $('graphic-link-pick').disabled=!item||!['clipart','image','register'].includes(item.type)||Boolean(existing)||Boolean(currentLocalRegister());
 $('link-apply').disabled=!target||!item||target.id===item.id||!['word','clipart','image','register'].includes(item.type);
 $('link-remove').disabled=!existing;
 $('link-load').disabled=!existing;
 $('link-place').disabled=!existing||Boolean(existing.pending);
 updateSemanticLinkActions();
 refreshSharedRelationControls();
 if(currentLocalRegister())for(const id of ['link-target','link-apply','link-remove','link-load','link-place'])$(id).disabled=true;
}
$('link-target').onclick=()=>{
 const item=selectedItems()[0];
 if(!item||!['clipart','image','register'].includes(item.type))return;
 linkTarget={documentId:doc.id,objectId:item.id};
 updateLinkControls();closePanels();status('Link target selected; choose a source');
};
$('link-load').onclick=()=>{
 const item=selectedItems()[0];
 const relation=(doc?.relations||[]).find(r=>r.source_id===item?.id);
 if(!relation)return;
 linkTarget={documentId:doc.id,objectId:relation.target_id};
 setRelationOptions($('link-kind'),item,relation.kind);$('link-x').value=displayPercent(relation.anchor.x);$('link-y').value=displayPercent(relation.anchor.y);
 updateLinkControls();
};
$('link-apply').onclick=async()=>{
 const item=selectedItems()[0];
 const target=linkTarget&&objectById(linkTarget.objectId);
 if(!item||!target||item.id===target.id)return;
 const kind=$('link-kind').value;
 const relation={source_id:item.id,target_id:target.id,kind,
  ...(item.type==='word'?{flow:false}:{}),anchor:{x:Number($('link-x').value)/100,y:Number($('link-y').value)/100}};
 const relations=[...(doc.relations||[]).filter(r=>r.source_id!==item.id),relation];
 if(await apply({op:'set_document',relations}))status('Link saved');
};
$('link-remove').onclick=async()=>{
 const item=selectedItems()[0];
 if(!item)return;
 if(await apply({op:'set_document',relations:(doc.relations||[]).filter(r=>r.source_id!==item.id)}))
  closePanels();
};
function selectedRegister(){const selected=selectedItems();
 return selected.length===1&&selected[0]?.type==='register'?selected[0]:null;}
function selectedCartoucheObject(){const selected=selectedItems();
 return selected.length===1&&selected[0]?.type==='cartouche'?selected[0]:null;}
$('insert-table').onclick=()=>beginInsertSheet('table');
function selectedTable(){
 const table=selectedItems();return table.length===1&&table[0]?.type==='table'?table[0]:null;
}
function openNestedKeyboard(wordId=null){
 editingId=null;clearNestedRange();
 const target=activeNestedTarget(),word=target?.words.find(w=>w.id===wordId);
 nestedWordId=word?.id||null;buffer=word?.signs.slice()||[];
 drawKeys();updateFormatState();renderComposer();
 if(activePanel!=='keyboard')switchPanel('keyboard');
 requestAnimationFrame(keepWritingTargetVisible);
}
function reconcileCellSelection(table,selection){
 const row=table.rows.findIndex(cells=>cells.some(c=>c.id===selection.cellId));
 if(row>=0){selection.row=row;selection.column=table.rows[row].findIndex(c=>c.id===selection.cellId);}
 else{
  selection.row=Math.min(selection.row,table.rows.length-1);
  selection.column=Math.min(selection.column,table.rows[0].length-1);
  selection.cellId=table.rows[selection.row][selection.column].id;
 }
}
function activeNestedTarget(){
 const local=currentLocalRegister();
 const owner=local?local.items.find(i=>i.id===localSelectedId):selectedEmbeddedObject();
 if(!owner||!(local?localNestedWrite:rootNestedWrite))return null;
 if(owner.type==='cartouche')return {owner,words:owner.items,local:Boolean(local)};
 if(owner.type!=='table')return null;
 const selection=local?localCell:selectedTableCell;
 if(!selection||(local?selection.id:selection.tableId)!==owner.id)return null;
 reconcileCellSelection(owner,selection);
 const {row,column,cellId}=selection,cell=owner.rows[row]?.[column];
 if(!cell||cell.id!==cellId)return null;
 return {owner,cell,row,column,words:cell.mode==='text'?cell.items:[],local:Boolean(local)};
}
function nestedWordsAction(target,words){
 const {index,items}=nestedSelection(target);
 return {op:target.cell?'edit_table_words':'edit_cartouche_words',id:target.owner.id,
  ...(target.cell?{row:target.row,column:target.column,cell_id:target.cell.id}:{}),word_id:items[0]?.id??null,index,selected_ids:items.map(w=>w.id),
  words:words.map(({signs,color,bold,lexicon_ref})=>({signs,...(color!==undefined?{color}:{}),...(bold!==undefined?{bold}:{}),...(lexicon_ref!==undefined?{lexicon_ref}:{})}))};
}
function selectTableCell(tableId,row,column,wordId=null){
 selectWord(tableId);
 const cell=selectedTable()?.rows[row]?.[column];if(!cell)return;
 selectedTableCell={tableId,row,column,cellId:cell.id};rootNestedWrite=true;
 openNestedKeyboard(wordId);
}
function tableTools(open){
 $('table-more').setAttribute('aria-expanded',String(open));
 $('table-more').textContent=open?'Done':'More';
 $('nested-keyboard-actions').scrollLeft=0;
}
$('table-more').onclick=()=>tableTools($('table-more').getAttribute('aria-expanded')!=='true');
function refreshNestedActions(){
 const target=activeNestedTarget();
 if(nestedWordId&&!target?.words.some(w=>w.id===nestedWordId))clearNestedRange();
 const local=currentLocalRegister(),range=target?nestedSelection(target):null;
 const levelRange=local&&!target?localEditRange(local):null;
 const total=target?target.words.length:local?.items.length||0;
 const first=range?.index??levelRange?.start??localCaret??total;
 const last=range?first+range.items.length:levelRange?.end??first;
 const formula=target?.cell?.mode==='formula';
 $('nested-keyboard-actions').hidden=!target&&!local;
 const more=$('table-more');
 more.hidden=!target?.cell;
 const current=target?.cell?.id||'';
 if(more.dataset.cell!==current){more.dataset.cell=current;tableTools(false);}
 $('nested-position').textContent=formula?'Formula':(first===last?first:(first+1)+'–'+last)+' / '+total;
 for(const id of ['nested-before','nested-after'])$(id).disabled=formula||first===last;
 $('nested-previous').disabled=formula||first===0;
 $('nested-next').disabled=formula||last>=total;
 $('nested-extend').disabled=formula||last>=total||first===last;
 $('nested-all').disabled=!total;
 $('nested-add').hidden=!target;
 $('nested-word-delete').hidden=!target;
 for(const id of ['cell-previous','cell-next','quick-row','quick-column'])$(id).hidden=!target?.cell;
 if(target?.cell){
  const rtl=keyboardWritingDirection()==='rtl';
  $('cell-previous').textContent=rtl?'→':'←';
  $('cell-next').textContent=rtl?'←':'→';
  $('quick-row').disabled=target.owner.rows.length>=24;
  $('quick-column').disabled=target.owner.rows[0].length>=12;
  $('cell-previous').disabled=!target.row&&!target.column;
  $('cell-next').disabled=target.row===target.owner.rows.length-1&&target.column===target.owner.rows[0].length-1;
 }
 $('nested-add').disabled=!target||target.cell?.mode==='formula';
 $('nested-word-delete').disabled=!nestedWordId;
 $('table-format-open').hidden=!target?.cell;
 $('table-actions').hidden=!target?.cell;
 $('table-direction').hidden=!target?.cell;
 $('table-fit').hidden=!target?.cell||!(target.owner.column_widths_mm||target.owner.row_heights_mm);
 if(target?.cell){
  const {owner,row,column,cell}=target;
  const horizontal=owner.orientation==='horizontal';
  $('table-direction').textContent=horizontal?'↔ Horizontal':'↕ Vertical';
  $('table-direction').setAttribute('aria-label','Table writing: '+(horizontal?'horizontal':'vertical')+'. Tap to switch');
  $('nested-position').textContent=String.fromCharCode(65+column)+(row+1)+' · '+$('nested-position').textContent;
  $('table-direction').title='Switch table to '+(horizontal?'vertical':'horizontal')+' writing';
  $('table-context').textContent=String.fromCharCode(65+column)+(row+1)+' · '+owner.rows.length+' rows × '+owner.rows[0].length+' columns';
  for(const id of ['table-row-before','table-row-after'])$(id).disabled=owner.rows.length>=24;
  for(const id of ['table-column-before','table-column-after'])$(id).disabled=owner.rows[0].length>=12;
  $('table-row-delete').disabled=owner.rows.length<=1;
  $('table-column-delete').disabled=owner.rows[0].length<=1;
  if($('table-formula').dataset.cell!==cell.id+':'+doc.revision){
   $('table-formula').dataset.cell=cell.id+':'+doc.revision;
   $('table-formula').value=cell.mode==='formula'?cell.formula:'';
  }
 }
 for(const box of $('pages').querySelectorAll('.table-cell-view')){
  const parent=box.closest('.table-object');
  box.classList.toggle('active',Boolean(target?.cell&&(parent?.dataset.id||parent?.dataset.childId)===target.owner.id&&Number(box.dataset.row)===target.row&&Number(box.dataset.column)===target.column));
 }
 const ids=new Set(range?.items.map(w=>w.id));
 for(const node of $('pages').querySelectorAll('[data-register-path].local-word-hit,[data-register-path].local-writing-hit')){
  const here=local&&!target&&localCaret!==null&&node.dataset.registerPath===JSON.stringify(localPath);
  node.classList.toggle('nested-caret-before',Boolean(here&&node.dataset.childId===local.items[localCaret]?.id));
  node.classList.toggle('nested-caret-after',Boolean(here&&localCaret===total&&node.dataset.childId===local.items.at(-1)?.id));
 }
 for(const word of $('pages').querySelectorAll('[data-nested-word-id]')){
  word.classList.toggle('nested-word-selected',ids.has(word.dataset.nestedWordId));
  const id=word.dataset.nestedWordId;
  word.classList.toggle('nested-caret-before',Boolean(target&&!ids.size&&id===target.words[first]?.id&&
   word.previousElementSibling?.dataset.nestedWordId!==id));
  word.classList.toggle('nested-caret-after',Boolean(target&&!ids.size&&first===total&&id===target.words.at(-1)?.id&&
   word.nextElementSibling?.dataset.nestedWordId!==id));
 }
}
function moveWritingCaret(move){
 const target=activeNestedTarget(),local=currentLocalRegister();
 if((!target&&!local)||target?.cell?.mode==='formula')return;
 const words=target?target.words:local.items;
 const range=target?nestedSelection(target):null,level=target?null:localEditRange(local);
 const start=range?.index??level?.start??localCaret??words.length;
 const end=range?start+range.items.length:level?.end??start;
 const index=Math.max(0,Math.min(words.length,({before:start,after:end,previous:start-1,next:end+1,home:0,end:words.length})[move]));
 if(target)clearNestedRange(index);
 else{selectLocalItem(null);localCaret=index;}
 updateFormatState();renderComposer();
}
function extendWritingSelection(delta){
 const target=activeNestedTarget(),local=currentLocalRegister();
 if(!target&&!local)return;
 const words=target?target.words:local.items;
 const focus=target?nestedRangeEnd||nestedWordId:localRangeFocus;
 const i=focus?words.findIndex(w=>w.id===focus)+delta:((target?nestedCaret:localCaret)??words.length)+(delta<0?-1:0);
 if(words[i]?.type!=='word')return;
 if(!target){selectLocalItem(words[i].id,Boolean(focus));return;}
 nestedWordId??=words[i].id;nestedRangeEnd=words[i].id;buffer=[];updateFormatState();renderComposer();
}
function moveTableCell(delta){
 const t=activeNestedTarget();if(!t?.cell)return;
 const width=t.owner.rows[0].length,index=t.row*width+t.column+delta;
 const row=Math.floor(index/width),column=index%width,cell=t.owner.rows[row]?.[column];
 if(!cell)return;
 if(t.local){localCell={id:t.owner.id,row,column,cellId:cell.id};openNestedKeyboard();}
 else selectTableCell(t.owner.id,row,column);
}
for(const name of ['before','after','previous','next'])$('nested-'+name).onclick=()=>moveWritingCaret(name);
$('nested-extend').onclick=()=>extendWritingSelection(1);
$('nested-all').onclick=()=>selectAll();
$('cell-previous').onclick=()=>moveTableCell(-1);
$('cell-next').onclick=()=>moveTableCell(1);
$('nested-add').onclick=()=>openNestedKeyboard();
$('nested-word-delete').onclick=()=>deleteSelection();
$('table-format-open').onclick=()=>{switchPanel('format');$('table-actions').closest('details')?.setAttribute('open','');$('table-actions').scrollIntoView({block:'nearest'});};
async function updateTableLayout(reset){
 const target=activeNestedTarget();if(!target?.cell)return;
 const {owner,local}=target;
 const object=structuredClone(owner);
 if(reset){delete object.column_widths_mm;delete object.row_heights_mm;}
 else object.orientation=owner.orientation==='horizontal'?'vertical':'horizontal';
 const action={op:'replace_table',id:object.id,object};
 if(await (local?editLocal(action):apply(action,()=>objectById(owner.id)===owner))){
  refreshNestedActions();requestAnimationFrame(keepWritingTargetVisible);
 }
}
$('table-direction').onclick=()=>updateTableLayout(false);
$('table-fit').onclick=()=>updateTableLayout(true);
$('quick-row').onclick=()=>changeTableStructure('row','insert',1);
$('quick-column').onclick=()=>changeTableStructure('column','insert',1);
async function changeTableStructure(axis,change,offset=0){
 const target=activeNestedTarget();if(!target?.cell)return;
 const {owner,row,column,cell,local}=target,index=(axis==='row'?row:column)+offset;
 const command={op:'table_'+change+'_'+axis,id:owner.id,index};
 if(!await (local?editLocal(command):apply(command)))return;
 const table=local?currentLocalRegister()?.items.find(i=>i.id===owner.id):selectedTable();
 if(!table)return;
 let r=table.rows.findIndex(cells=>cells.some(c=>c.id===cell.id));
 let c=r>=0?table.rows[r].findIndex(entry=>entry.id===cell.id):-1;
 if(r<0){r=Math.min(row,table.rows.length-1);c=Math.min(column,table.rows[0].length-1);}
 const cellId=table.rows[r][c].id;
 if(local){localCell={id:owner.id,row:r,column:c,cellId};localNestedWrite=true;}
 else{selectedTableCell={tableId:owner.id,row:r,column:c,cellId};rootNestedWrite=true;}
 clearNestedRange();updateFormatState();renderComposer();
}
for(const axis of ['row','column']){
 $('table-'+axis+'-before').onclick=()=>changeTableStructure(axis,'insert');
 $('table-'+axis+'-after').onclick=()=>changeTableStructure(axis,'insert',1);
 $('table-'+axis+'-delete').onclick=()=>changeTableStructure(axis,'delete');
}
$('table-formula-save').onclick=async()=>{
 const target=activeNestedTarget();if(!target?.cell)return;
 const {owner,row,column,cell,local}=target,formula=$('table-formula').value.trim();
 if(formula&&!formula.startsWith('=')){status('A formula must begin with =',true);return;}
 if(formula&&cell.mode==='text'&&cell.items.length){status('Clear the text cell before replacing it with a formula',true);return;}
 if(!formula&&cell.mode==='text')return;
 const command={op:'set_table_cell',id:owner.id,row,column,...(formula?{mode:'formula',formula}:{mode:'text',words:[]})};
 if(await (local?editLocal(command):apply(command))){clearNestedRange();updateFormatState();renderComposer();}
};
$('insert-image').onclick=()=>beginInsertSheet('image');
function measuredFigure(clip){
 if(clip.type!=='clipart')return false;
 const digest=clip.asset_snapshot?.sha256||artworkById.get(clip.artwork_id)?.sha256;
 return Boolean(digest&&figureDigests[clip.artwork_id]===digest);
}
const refreshFigureGroup=installFigureGroup({
 measured:measuredFigure,nameOf:localObjectName,
 save:async command=>{
  const target=doc;
  const changed=await (currentLocalRegister()?editLocal(command):
   apply(command,()=>doc===target&&!currentLocalRegister()));
  if(changed)$('composition-result').textContent='Figure settings saved. Choose Adjust to apply them.';
 }
});
function updateFigureOptions(clip,local){
 $('figure-options').hidden=!clip;
 if(!clip)return;
 const measured=measuredFigure(clip);
 $('figure-measured').hidden=!measured;
 const policy=clip.stage?.adjust;
 $('figure-units').value=policy?.units??'';
 $('figure-placement').value=policy?.placement??'free';
 $('figure-placement').disabled=!policy;
 $('figure-note').textContent=measured
  ? 'Body scale excludes crowns and uses '+(local?'this level’s':'the document’s')+' grid. Manual resizing returns to Keep size.'
  : 'No body measurements available. This artwork keeps its size.';
}
async function chooseFigureOptions(){
 const local=currentLocalRegister(),selection=selectedItems();
 const item=local?local.items.find(i=>i.id===localSelectedId):selection.length===1?selection[0]:null;
 if(item?.type!=='clipart')return;
 const command={op:'set_clipart',id:item.id,figure_units:Number($('figure-units').value)||null,
  placement:$('figure-placement').value};
 if(!await (local?editLocal(command):apply(command)))updateFormatState();
 $('composition-result').textContent='';
}
$('figure-units').onchange=chooseFigureOptions;
$('figure-placement').onchange=chooseFigureOptions;
$('clipart-flip').onchange=async e=>{
 const local=currentLocalRegister(),selection=selectedItems();
 const item=local?local.items.find(i=>i.id===localSelectedId):selection.length===1?selection[0]:null;
 if(!['clipart','image'].includes(item?.type))return;
 const command={op:item.type==='image'?'set_image':'set_clipart',id:item.id,flip:e.target.value};
 if(!await (local?editLocal(command):apply(command)))updateFormatState();
};
// Hit-test already-computed layout geometry. This is interaction mapping, not
// quadrat composition or visual-page layout. The Python engine owns the result.
async function clipartDropIndex(clientX,clientY,excludeId){
 // The viewport can contain an unloaded page shell. Hit-test the shell
 // before asking for its canonical Python placements; otherwise dropping on
 // a virtualized page silently relocates against the source page instead.
 const slot=pageSlots.find(entry=>{
  const r=entry.shell.getBoundingClientRect();
  return clientX>=r.left&&clientX<=r.right&&clientY>=r.top&&clientY<=r.bottom;
 });
 if(!slot)return null; // Dropping outside a writing page cancels the gesture.
 const pageIndex=slot.summary.index;
 if(!slot.page)await renderPageDetails(pageIndex);
 if(pageSlots[pageIndex]!==slot||!slot.page)return null;
 const paper=slot.shell.querySelector(':scope > .paper:not(.draft-paper)');
 if(!paper)return null;
 const bounds=paper.getBoundingClientRect();
 const x=(clientX-bounds.left)/(pxmm*zoom),y=(clientY-bounds.top)/(pxmm*zoom);
 const candidates=[];
 for(const col of slot.page.columns)for(const pos of col.placements){
  if(pos.id===excludeId)continue;
  const idx=itemIndexById.get(pos.id);
  if(idx===undefined)continue;
  const dx=x-Math.max(col.x,Math.min(x,col.x+col.width));
  const dy=y-Math.max(pos.y,Math.min(y,pos.y+pos.height));
  const gap=idx+(y>=pos.y+pos.height/2?1:0);
  candidates.push({gap,score:dx*dx*5+dy*dy});
 }
 candidates.sort((a,b)=>a.score-b.score||a.gap-b.gap);
 return {gap:candidates.length?candidates[0].gap:slot.summary.start_index,
         page:slot.page,paper};
}

// One pointer lifecycle for EVERY embedded object and the temporary Insert
// preview. Window-level capture keeps WebKit touch drags alive when a pointer
// crosses a handle or a partially re-rendered page; no stored pixel positions.
function startExistingObjectPreview(object,node){
 if(insertDraft)return null;
 const index=logicalIndexById.get(object.id);
 if(index===undefined)return null;
 const draft={token:++insertTicket,kind:object.type,index,
  existingId:object.id,object:structuredClone(object),
  gestureOnly:true,dragging:true,liveObject:node,
  firstPositionShown:true,savedStyle:node.style.cssText,
  busy:false,valid:false};
 insertDraft=draft;
 $('object-quick-actions').hidden=true;
 $('word-quick-actions').hidden=true;
 return draft;
}
function finishExistingObjectPreview(draft,action){
 if(insertDraft!==draft)return;
 draft.dragging=false;
 // Commit a single validated transaction. The preview never mutates the
 // persisted document, and a failed transaction restores the old page.
 if(action)void apply(action).finally(()=>{
  if(insertDraft===draft)closeInsertSheet();
 });
 else closeInsertSheet();
}
function trackObjectPointer(e,{node,onMove,onFinish,onCancel,threshold=5,autoScroll=false,escapeCancels=false}){
 if(e.button!==0||!e.isPrimary)return false;
 const pointer=e.pointerId,startX=e.clientX,startY=e.clientY;
 let lastX=startX,lastY=startY,moved=false,ended=false;
 const scrollArea=$('canvas-area');
 const initialScrollTop=scrollArea.scrollTop,initialScrollLeft=scrollArea.scrollLeft;
 let scrollFrame=null;
 const displacement=()=>{
  const dx=lastX-startX,dy=lastY-startY;
  // Edge-scroll cannot move an axis the user's pointer never moved.
  return {
   dx:Math.abs(dx)<2?0:dx+(autoScroll?scrollArea.scrollLeft-initialScrollLeft:0),
   dy:Math.abs(dy)<2?0:dy+(autoScroll?scrollArea.scrollTop-initialScrollTop:0),
   clientX:lastX,clientY:lastY
  };
 };
 // Auto-scroll only while MOVE gestures are active (never resizing). The
 // compositor still owns the resulting position; scrolling changes neither
 // document IDs nor saved page coordinates.
 const scrollAtEdge=()=>{
  if(ended||!moved||!autoScroll)return;
  const box=scrollArea.getBoundingClientRect();
  const edge=54;
  const velocity=(position,lo,hi)=>{
   if(position<lo+edge)return -Math.min(12,(lo+edge-position)*12/edge);
   if(position>hi-edge)return Math.min(12,(position-(hi-edge))*12/edge);
   return 0;
  };
  const beforeX=scrollArea.scrollLeft,beforeY=scrollArea.scrollTop;
  scrollArea.scrollTop+=velocity(lastY,box.top,box.bottom);
  scrollArea.scrollLeft+=velocity(lastX,box.left,box.right);
  if(scrollArea.scrollLeft!==beforeX||scrollArea.scrollTop!==beforeY)
   onMove?.({...displacement(),event:null});
  scrollFrame=requestAnimationFrame(scrollAtEdge);
 };
 const source=e.currentTarget;
 e.stopPropagation();
 if(source instanceof Element&&source.setPointerCapture){
  try{source.setPointerCapture(pointer);}catch(_){}
 }
 const release=()=>{
  if(ended)return false;ended=true;
  window.removeEventListener('pointermove',move,true);
  window.removeEventListener('pointerup',finish,true);
  window.removeEventListener('pointercancel',cancel,true);
  window.removeEventListener('keydown',escape,true);
  if(scrollFrame!==null)cancelAnimationFrame(scrollFrame);
  scrollFrame=null;
  try{if(source?.hasPointerCapture?.(pointer))source.releasePointerCapture(pointer);}catch(_){}
  return true;
 };
 const move=ev=>{
  if(ev.pointerId!==pointer||ended)return;
  lastX=ev.clientX;lastY=ev.clientY;
  const distance=Math.hypot(lastX-startX,lastY-startY);
  if(!moved&&distance<threshold)return;
  if(!moved&&autoScroll)scrollFrame=requestAnimationFrame(scrollAtEdge);
  moved=true;
  suppressWordClick=true;suppressPaperClick=true;
  if(ev.cancelable)ev.preventDefault();
  onMove?.({...displacement(),event:ev});
 };
 const finish=ev=>{
  if(ev.pointerId!==pointer||!release())return;
  try{onFinish?.({moved,...displacement()});}
  finally{if(moved)setTimeout(()=>{suppressWordClick=false;suppressPaperClick=false;},0);}
 };
 const cancel=ev=>{
  if(ev.pointerId!==pointer||!release())return;
  onCancel?.();
  suppressWordClick=false;suppressPaperClick=false;
 };
 const escape=ev=>{
  if(ev.key!=='Escape'||!release())return;
  ev.preventDefault();ev.stopImmediatePropagation();onCancel?.();
  suppressWordClick=false;suppressPaperClick=false;
 };
 window.addEventListener('pointermove',move,true);
 window.addEventListener('pointerup',finish,true);
 window.addEventListener('pointercancel',cancel,true);
 if(escapeCancels)window.addEventListener('keydown',escape,true);
 return true;
}
// Table controls sit outside the ink. Cell taps always belong to the keyboard.
// One release produces one command, with physical millimetres independent of zoom.
function addTableHandles(node,placement,column,page,local){
 const geo=placement.table;
 node.style.setProperty('--grip-gap',22/zoom+'px');
 node.style.setProperty('--resize-inverse',String(1/Math.max(.1,zoom)));
 function grip(kind,label,action,parent=node){
  const button=document.createElement('button');
  button.type='button';button.className='table-grip '+kind;
  button.setAttribute('aria-label',label);button.title=label;
  button.onpointerdown=e=>{
   if(e.button!==0||!e.isPrimary||pendingLinkPick||linkPlacement||insertDraft)return;
   e.stopPropagation();e.preventDefault();action(e);
  };
  button.onclick=e=>e.stopPropagation();
  parent.append(button);
 }
 grip('table-move','Move table',e=>local?gesture(e,'move'):beginObjectDrag(e,placement,column,page,node));
 grip('table-size','Resize table',e=>gesture(e,'size'));
 for(const cell of geo.cells){
  const box=node.querySelector('[data-row="'+cell.row+'"][data-column="'+cell.column+'"]');
  box.style.setProperty('--track-gap',((placement.height-cell.y-cell.height)*pxmm+68/zoom)+'px');
  box.style.setProperty('--row-gap',(placement.width_mm-cell.x-cell.width)*pxmm+24/zoom+'px');
  grip('column-size','Resize column '+String.fromCharCode(65+cell.column),e=>gesture(e,'column',cell),box);
  if(!cell.continues_below&&!cell.continued_from_above)
   grip('row-size','Resize row '+(cell.row+1),e=>gesture(e,'row',cell),box);
 }
 function gesture(event,kind,cell){
  const scope=local?currentLocalRegister():doc;
  const original=scope?.items.find(item=>item.id===placement.id);
  if(!original||original.type!=='table')return;
  const revision=doc.revision,unit=zoom*pxmm;
  const before=node.style.cssText,rtl=scope.direction==='rtl';
  const widths=geo.column_widths,heights=geo.row_heights;
  const clamp=v=>Math.max(.1,Math.min(2000,Math.round(v*100)/100));
  const restore=()=>{node.style.cssText=before;node.classList.remove('drag-preview');};
  let action;
  trackObjectPointer(event,{node,escapeCancels:true,threshold:3,
   onMove:({dx,dy})=>{
    node.classList.add('drag-preview');
    if(kind==='move'){
     node.style.transform='translate('+dx/zoom+'px,'+dy/zoom+'px)';
     const room=Math.max(0,localUsableHeight(scope)-placement.height);
     action={op:'set_nested_position',id:original.id};
     if(dx)Object.assign(action,nestedDragHorizontalPosition(original,placement,column,dx/unit,scope.direction));
     if(dy&&room)action.y_align=Math.min(1,Math.max(0,(original.y_align||0)+dy/unit/room));
     return;
    }
    const object={...original};
    if(kind==='column'){
     const i=cell.column;
     object.column_widths_mm=original.column_widths_mm?.slice()||widths.map(()=>null);
     object.column_widths_mm[i]=clamp(widths[i]+(rtl?-dx:dx)/unit);
     node.style.width=mm(placement.width_mm+object.column_widths_mm[i]-widths[i]);
    }else if(kind==='row'){
     object.row_heights_mm=original.row_heights_mm?.slice()||original.rows.map(()=>null);
     object.row_heights_mm[cell.row]=clamp(cell.height+dy/unit);
     node.style.height=mm(placement.height+object.row_heights_mm[cell.row]-cell.height);
    }else{
     if(dx){
      const scale=Math.max(.01,1+dx/unit/placement.width_mm);
      object.column_widths_mm=widths.map(v=>clamp(v*scale));
      node.style.width=mm(object.column_widths_mm.reduce((a,b)=>a+b,0));
     }
     if(dy){
      const total=geo.total_height||placement.height;
      const scale=Math.max(.01,1+dy/unit/total);
      object.row_heights_mm=(geo.all_heights||heights).map(v=>clamp(v*scale));
      node.style.height=mm(placement.height*scale);
     }
    }
    action={op:'replace_table',id:original.id,object};
   },
   onCancel:restore,
   onFinish:({moved})=>{
    restore();
    if(!moved||!action||doc?.revision!==revision||scope!==(local?currentLocalRegister():doc))return;
    if(local)void editLocal(action);else void apply(action,()=>scope===doc);
   }
  });
 }
}
const OBJECT_EDGES=['bottom-right']; // one unambiguous finger-sized resize target
function addObjectResizeHandles(node,placement,column,page){
 if(placement.type==='cartouche')return;
 // A cartouche can be smaller than either 44px touch target on a fitted
 // iPhone page. Place its move grip BESIDE the object rather than allowing
 // the move hit region to cover the independently tappable resize grip.
 const tinyWidth=placement.width_mm*pxmm*zoom<44;
 const tinyHeight=placement.height*pxmm*zoom<44;
 if(tinyWidth&&tinyHeight){
  // Avoid unsupported CSS length multiplication in Safari: compute the
  // scaled pixel offsets once from the view's existing zoom factor.
  const outside=44/Math.max(.1,zoom);
  node.style.setProperty('--move-grip-left',(-outside-22)+'px');
  node.style.setProperty('--move-grip-right',(outside-22)+'px');
  node.classList.add('compact-object-handles');
  // Respect both writing directions: choose whichever physical page side
  // has room, never assume that RTL artwork is on the left.
  if(placement.x*pxmm*zoom<52)
   node.classList.add('move-handle-right');
 }
 // Tables are covered by individually editable cells. A selected object
 // needs a dedicated move target so dragging never steals a cell tap.
 // All four object kinds use the same direct-manipulation gesture.
 const moveHandle=document.createElement('span');
 moveHandle.className='art-move';
 moveHandle.setAttribute('role','button');
 moveHandle.setAttribute('aria-label','Move '+placement.type);
 moveHandle.addEventListener('pointerdown',event=>{
  event.stopPropagation();
  beginObjectDrag(event,placement,column,page,node);
 });
 node.append(moveHandle);
 // The page itself is scaled to fit a phone. Cancel that scale on hit targets
 // so a 44px handle remains finger-sized in the actual viewport.
 node.style.setProperty('--resize-inverse',String(1/Math.max(.1,zoom)));
 for(const edge of OBJECT_EDGES){
  const handle=document.createElement('span');
  handle.className='art-resize '+edge;
  handle.dataset.handle=edge;
  handle.setAttribute('role','button');
  handle.setAttribute('aria-label','Resize '+placement.type+' '+edge);
  handle.addEventListener('pointerdown',ev=>beginObjectResize(ev,placement,node,edge));
  node.append(handle);
 }
}
// A single tap on nested writing opens the keyboard. Object movement and
// resize remain separate pointer gestures and never start text entry.
function nestedDragHorizontalPosition(original,placement,column,deltaX,direction){
 const room=Math.max(0,column.width-placement.width_mm);
 const desiredX=placement.x+deltaX;
 // x_align is physical within the visible writing band; an x_offset is
 // logical travel beyond the band. These must not be applied twice.
 if(room>0&&desiredX>=column.x&&desiredX<=column.x+room)
  return {x_offset_mm:0,
   x_align:Math.round((desiredX-column.x)/room*10000)/10000};
 const leading=direction==='rtl'
  ?column.x+column.width-placement.width_mm-desiredX
  :desiredX-column.x;
 return {x_offset_mm:Math.round(Math.max(-2000,Math.min(2000,leading))*10)/10};
}
function beginObjectDrag(e,placement,column,page,node){
 // Local input and link placement own the gesture. Capturing it here used
 // to select the enclosing register on pointerup and discard its local path.
 if(linkPlacement||pendingLinkPick||currentLocalRegister()&&localPath[0]===placement.id)return;
 if(e.button!==0||e.target.closest('.art-resize,.table-cell-view'))return;
 const original=objectById(placement.id);
 if(!original||insertDraft)return;
 const draft=startExistingObjectPreview(original,node);
 if(!draft)return;
 const source=itemIndexById.get(placement.id);
 const unit=zoom*pxmm;
 const grabY=(e.clientY-node.getBoundingClientRect().top)/unit;
 const isNested=['table','cartouche','register'].includes(original.type);
 const reset=()=>{node.classList.remove('drag-preview');node.style.transform='';};
 trackObjectPointer(e,{
  node,autoScroll:true,escapeCancels:true,
  onMove:({dx,dy})=>{
   node.classList.add('drag-preview');
   node.style.transform='translate('+dx/zoom+'px,'+dy/zoom+'px)';
   const x=dx/unit,y=dy/unit;
   const margins=doc.margins_mm||{top:18,bottom:18};
   const room=Math.max(0,page.height-margins.top-margins.bottom-placement.height);
   draft.object.y_align=Math.min(1,Math.max(0,
    (original.y_align??.5)+(room?y/room:0)));
   if(Math.abs(dx)>=2){
    if(isNested)Object.assign(draft.object,
     nestedDragHorizontalPosition(original,placement,column,x,doc.direction));
    else draft.object.x_offset_mm=Math.max(-2000,Math.min(2000,
     Math.round(((original.x_offset_mm||0)+
       (doc.direction==='rtl'?-x:x))*10)/10));
   }
   if(performance.now()-(draft.lastReflow||0)>170){
    draft.lastReflow=performance.now();requestInsertPreview();
   }
  },
  onCancel:()=>{reset();finishExistingObjectPreview(draft,null);},
  onFinish:async ({moved,dx,dy,clientX,clientY})=>{
   node.classList.remove('drag-preview');
   if(!moved){
    reset();finishExistingObjectPreview(draft,null);
    selectWord(placement.id);
    if(original.type==='cartouche' &&
       (e.pointerType==='touch'||e.pointerType==='pen'))
     openNestedKeyboard();
    return;
   }
   const deltaX=dx/unit,deltaY=dy/unit;
   // A cross-page drop may need to load an offscreen, virtualized page.
   // Snapshot the active revision before the await so a late response can
   // never commit an action to a document the user has since changed.
   const gestureRevision=doc.revision,gestureDocumentId=doc.id;
   let hit;
   try{hit=await clipartDropIndex(clientX,clientY,placement.id);}
   catch(error){status('Could not resolve the drop page: '+error.message,true);}
   if(insertDraft!==draft||!doc||doc.id!==gestureDocumentId||
      doc.revision!==gestureRevision)return;
   if(!hit){reset();finishExistingObjectPreview(draft,null);return;}
   const destination=hit.page;
   const margins=doc.margins_mm||{top:18,bottom:18};
   const room=Math.max(0,destination.height-margins.top-margins.bottom-placement.height);
   // A drop on another page is positioned from that page's surface and
   // the original grab point, not from the source page's old Y coordinate.
   const proposedTop=destination===page?placement.y+deltaY:
    (clientY-hit.paper.getBoundingClientRect().top)/unit-grabY;
   const yAlign=room?Math.max(0,Math.min(1,(proposedTop-margins.top)/room)):0;
   let target=source,action;
   // A purely vertical gesture must not silently rewrite horizontal
   // anchoring. The prior code derived a new x_offset from the painted x
   // even at dx=0, which could move an otherwise stationary illustration.
   const horizontal=Math.abs(dx)>=2,vertical=Math.abs(dy)>=2;
   if(!horizontal&&!vertical){
    reset();finishExistingObjectPreview(draft,null);return;
   }
   if(isNested){
    if(destination!==page||Math.abs(deltaX)>column.width*.45){
     if(hit?.gap!=null)target=Math.max(0,Math.min(doc.items.length-1,
      hit.gap-(source<hit.gap?1:0)));
    }
    action={op:'relocate_nested',id:placement.id,index:target};
    if(destination!==page)action.x_offset_mm=0;
    else if(horizontal)Object.assign(action,
     nestedDragHorizontalPosition(original,placement,column,deltaX,doc.direction));
    if(vertical||destination!==page)action.y_align=Math.round(yAlign*10000)/10000;
   }else{
    const desiredX=placement.x+deltaX;
    const rawOffset=doc.direction==='rtl'
      ?column.x+column.width-desiredX-placement.width_mm
      :desiredX-column.x;
    const maximalOffset=destination===page
      ?(doc.surface==='papyrus'?2000:Math.max(0,page.width-margins.left-margins.right-placement.width_mm))
      :0;
    let xOffset=Math.round(Math.max(-2000,Math.min(2000,maximalOffset,rawOffset))*10)/10;
    if(destination!==page){
     if(hit?.gap!=null)target=Math.max(0,Math.min(doc.items.length-1,
      hit.gap-(source<hit.gap?1:0)));
     xOffset=0;
    }
    action={op:original.type==='image'?'relocate_image':'relocate_clipart',
      id:placement.id,index:target};
    if(horizontal||destination!==page)action.x_offset_mm=xOffset;
    if(vertical||destination!==page)
     action.y_align=Math.round(yAlign*10000)/10000;
   }
   selectWord(placement.id);
   finishExistingObjectPreview(draft,action);
  }
 });
}
function beginObjectResize(e,placement,node,edge){
 if(e.button!==0||insertDraft)return;
 e.preventDefault();e.stopPropagation();
 const original=objectById(placement.id);
 if(!original)return;
 // Resize handles remain dedicated manipulation targets. A stationary
 // tap here selects the object but does not enter text; tap its interior to
 // open nested writing without risking an accidental resize.
 selectWord(placement.id);
 const draft=startExistingObjectPreview(original,node);
 if(!draft)return;
 const initial=placement.width_mm;
 const aspect=placement.width_mm/Math.max(.01,placement.height);
 const isRegister=original.type==='register';
 const baseline=original.width_mm??initial;
 let value=baseline,lastReflow=0,registerHeight=original.height_mm;
 const registerWidth=placement.width_mm;
 const margins=doc.margins_mm||{top:18,bottom:18};
 const maxRegisterHeight=Math.min(2000,(layoutCache?.pages?.[0]?.height??doc.papyrus_height_mm)-margins.top-margins.bottom);
 trackObjectPointer(e,{node,threshold:0,escapeCancels:true,
  onMove:({dx,dy})=>{
   const factor=(edge.includes('left')?-1:edge.includes('right')?1:0);
   const vfactor=(edge.includes('top')?-1:edge.includes('bottom')?1:0);
   const changeX=dx/(zoom*pxmm)*factor;
   const changeY=dy/(zoom*pxmm)*aspect*vfactor;
   const delta=Math.abs(changeX)>=Math.abs(changeY)?changeX:changeY;
   if(isRegister){
    // Independent physical axes: no image-style aspect ratio lock.
    value=Math.max(20,Math.min(20000,Math.round((registerWidth+changeX)*10)/10));
    registerHeight=Math.max(20,Math.min(maxRegisterHeight,Math.round((original.height_mm+dy/(zoom*pxmm)*vfactor)*10)/10));
    if(Math.abs(dx)<2)value=original.width_mm;
    if(Math.abs(dy)<2)registerHeight=original.height_mm;
    draft.object.width_mm=value;draft.object.height_mm=registerHeight;
    node.style.width=mm(Math.abs(dx)<2?registerWidth:value);
    node.style.height=mm(registerHeight);
    // Canonical preflight rejects overflowing fixed fields; older expandable
    // fields still protect their contents rather than clipping saved text.
    return;
   }
   value=Math.min(artworkDragLimit(aspect),Math.max(6,Math.round((baseline+delta)*10)/10));
   draft.object.width_mm=value;
   const width=value;
   node.style.width=mm(width);
   node.style.height=mm(placement.height*width/initial);
   if(performance.now()-lastReflow>170){
    lastReflow=performance.now();
    requestInsertPreview();
   }
  },
  onCancel:()=>{finishExistingObjectPreview(draft,null);},
  onFinish:({moved,clientX,clientY})=>{
   if(!moved){
    finishExistingObjectPreview(draft,null);
    return;
   }
   if(value===baseline&&(!isRegister||registerHeight===original.height_mm)){finishExistingObjectPreview(draft,null);return;}
   let action;
   if(isRegister)action={op:'replace_register',id:original.id,object:{...structuredClone(original),width_mm:value,height_mm:registerHeight}};
   else action={op:original.type==='image'?'set_image':'set_clipart',
    id:original.id,width_mm:value};
   finishExistingObjectPreview(draft,action);
  }
 });
}
buildEgyptianPalette($('egyptian-colors'),value=>chooseColour(value));
function refreshColourState(){
 $('color-custom').value=selectedColour;
 if(document.activeElement!==$('color-hex'))$('color-hex').value=selectedColour.toUpperCase();
 $('selected-color-chip').style.setProperty('--chip',selectedColour);
 for(const button of $('egyptian-colors').querySelectorAll('button')){
  button.setAttribute('aria-pressed',String(button.dataset.color===selectedColour));
  const rgb=button.dataset.color.slice(1).match(/../g).map(v=>parseInt(v,16));
  button.style.setProperty('--check',rgb[0]*.299+rgb[1]*.587+rgb[2]*.114>160?'#102d51':'#fff');
 }
 $('color-black').setAttribute('aria-pressed',String(selectedColour==='#192433'));
 $('color-red').setAttribute('aria-pressed',String(selectedColour==='#ac2533'));
}
function chooseColour(value){
 const colour=normalizeColour(value);
 if(!colour||!editableStyleWords().length)return false;
 selectedColour=colour;$('color-hex').removeAttribute('aria-invalid');
 $('color-error').hidden=true;
 refreshColourState();styleSelected({color:colour});return true;
}
function setColourMode(mode){
 $('egyptian-colors').hidden=mode!=='egyptian';
 $('spectrum-controls').hidden=mode!=='spectrum';
 $('color-egyptian').setAttribute('aria-pressed',String(mode==='egyptian'));
 $('color-spectrum').setAttribute('aria-pressed',String(mode==='spectrum'));
}
$('color-picker').onclick=()=>{
 if($('color-picker').disabled)return;
 setColourMode('egyptian');setFormatView('colors');refreshColourState();
 $('color-error').hidden=true;$('color-hex').removeAttribute('aria-invalid');
 $('color-back').focus({preventScroll:true});
};
$('color-back').onclick=()=>{setFormatView('main');$('color-picker').focus({preventScroll:true});};
$('color-egyptian').onclick=()=>setColourMode('egyptian');
$('color-spectrum').onclick=()=>setColourMode('spectrum');
$('color-custom').oninput=e=>chooseColour(e.target.value);
$('color-hex').onchange=e=>{
 const value=normalizeColour(e.target.value);
 if(!value){e.target.setAttribute('aria-invalid','true');$('color-error').hidden=false;return;}
 chooseColour(value);e.target.value=value.toUpperCase();
};
$('color-hex').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();e.currentTarget.blur();}});
function status(text,error=false){
 if(editorScreen.hidden){
  $('library-state').textContent=text;
  $('library-state').classList.toggle('error',error);
 }else{
  $('state').textContent=text;
  $('state').style.color=error?'#a72828':'#406c68';
 }
}
function showLibraryError(message=''){
 const el=$('library-error');el.hidden=!message;el.textContent=message;
}
function closeWorkerSessions(){
 // Closing and opening are sent in order to each worker. Discard a busy
 // layout worker instead of making the next document wait behind old work.
 if(ready&&doc)void rpc('session_close').catch(error=>showLibraryError(error.message));
 resetLayoutSynchronization();
 layoutRestarts=0;
 if(!layoutWorker)return;
 if(layoutPending.size||layoutInFlight||document.hidden){
  releaseLayoutWorker();
  for(const job of layoutPending.values())job.reject(new Error('Editor closed'));
  layoutPending.clear();
  return;
 }
 const closing=layoutWorker;
 void layoutRpc('session_close',{}).catch(()=>{
  if(layoutWorker===closing&&!doc)releaseLayoutWorker();
 });
}
function showLibrary(){
 openingInk.clear();drawOpeningInk();
 clearOpening();
 if(insertDraft)closeInsertSheet();
 ++layoutVersion;queuedLayout=null;detailGuard.clear();libraryScreen.hidden=false;editorScreen.hidden=true;
 closeWorkerSessions();
 if(pendingLinkPick)cancelSemanticLinkPick();
 resetLocalEditor();linkTarget=null;logicalIndexById.clear();
 ++predVersion;$('suggestions').replaceChildren();
 persistedDocumentId=null;persistedRevision=null;
 $('export-unsaved').hidden=true;
 selectedId=null;selectionAnchorId=null;selectionFocusId=null;selectedTableCell=null;editingId=null;buffer=[];doc=null;caretIndex=0;layoutCache=null;canUndo=false;canRedo=false;updateHistoryState();
 paintedWindow=null;
 clearPageVirtualization();$('pages').replaceChildren();closePanels();showLibraryError();
 document.title='MdwNfr — Documents';
 personalEditingValue=null;
 status(ready?'Ready':'Preparing editor…');
}
function showEditor(){
 if(insertDraft)closeInsertSheet();
 libraryScreen.hidden=true;editorScreen.hidden=false;closePanels();
 document.title='MdwNfr — '+doc.name;
 personalEditingValue=null;$('composition-result').textContent='';$('color-error').hidden=true;status('Loading document…');setCanvasLoading(true);
 requestAnimationFrame(()=>window.dispatchEvent(new Event('mdwnfr-editor-open')));
}
function setLibraryBusy(value){
 libraryBusy=value;$('empty-new').disabled=$('create-document').disabled=value||!ready;
 $('library-import').disabled=value||!ready;
 for(const btn of document.querySelectorAll('.document-grid button')){
  const needsEngine=btn.classList.contains('rename-action');
  btn.disabled=value||(needsEngine&&!ready);
 }
}

let signalBoot;
const engineStarted=new Promise(resolve=>{signalBoot=resolve;});
worker.onmessage=async ev=>{
 const m=ev.data;
 if(m.type==='fatal'){signalBoot(false);ready=false;setLibraryBusy(true);$('library-state').textContent='Editor unavailable';showLibraryError('Python runtime could not start: '+m.error);status('Python runtime unavailable',true);return;}
 if(m.type==='ready'){
  await profileLoaded;
  ready=true;signalBoot(true);
  if(!libraryBusy)status('Ready');
  setLibraryBusy(libraryBusy);
  return;
 }
 if(m.id!==undefined&&pending.has(m.id)) {const {resolve,reject}=pending.get(m.id);pending.delete(m.id);m.ok?resolve(m):reject(new Error(m.error));}
};
worker.onerror=e=>{
 signalBoot(false);ready=false;setLibraryBusy(true);
 for(const job of pending.values())job.reject(new Error(e.message||'Editor stopped'));
 pending.clear();
 showLibraryError('Python runtime error: '+e.message);status('Python runtime unavailable',true);
};
function handleLayoutMessage(ev){
 const m=ev.data;
 if(m.type==='ready'){scheduleLayoutIdle();return;}
 if(m.type==='fatal'&&!layoutPending.size&&!doc){releaseLayoutWorker();return;}
 if(m.type==='fatal'){handleLayoutError({message:m.error});return;}
 if(m.id!==undefined&&layoutPending.has(m.id)){
  const {resolve,reject}=layoutPending.get(m.id);layoutPending.delete(m.id);
  if(m.ok)resolve(m);
  else{const err=new Error(m.error);err.code=m.type;reject(err);}
  scheduleLayoutIdle();
 }
};
function handleLayoutError(e){
 status('Layout worker error: '+e.message,true);
 for(const {reject} of layoutPending.values())reject(new Error(e.message));
 layoutPending.clear();
 releaseLayoutWorker();
 if(doc&&!editorScreen.hidden&&++layoutRestarts<=2)void reflow();
}
const layoutBuild=document.querySelector('meta[name="mdwnfr-build"]')?.content;
let persistedLayoutKey=null;
function rememberLayout(){
 if(!layoutWorker||!doc||doc.id!==persistedDocumentId||doc.revision!==persistedRevision||
    layoutSyncedId!==doc.id||layoutSyncedRevision!==doc.revision)return;
 layoutWorker.postMessage({method:'layout_save',payload:{
  id:doc.id,revision:doc.revision,saveKey:persistedLayoutKey,build:layoutBuild}});
}
function layoutRpc(method,payload,identity){
 if(layoutIdleTimer!==null){clearTimeout(layoutIdleTimer);layoutIdleTimer=null;}
 return new Promise((resolve,reject)=>{
  const id=++nextLayoutReq;layoutPending.set(id,{resolve,reject});
  getLayoutWorker().postMessage({id,method,payload,identity});
 });
}
function recordLayoutReceipt(outcome,documentId){
 if(!doc||doc.id!==documentId||outcome.document_id!==documentId)return;
 layoutSyncedId=documentId;
 layoutSyncedRevision=outcome.revision;
 layoutDeltas=layoutDeltas.filter(patch=>patch.document_id===documentId&&
                                        patch.revision>outcome.revision);
}
function requiredLayoutDeltas(documentId,revision){
 if(layoutSyncedId!==documentId||layoutSyncedRevision===null)return null;
 let next=layoutSyncedRevision;
 const batch=[];
 for(const patch of layoutDeltas){
  if(patch.document_id!==documentId || patch.revision<=next)continue;
  if(patch.base_revision!==next)return null;
  batch.push(patch);next=patch.revision;
 }
 return next===revision?batch:null;
}
async function sendLayoutRequest(snapshot){
 const id=snapshot.id;
 const batch=requiredLayoutDeltas(id,snapshot.revision);
 if(batch===null){
  // First open, worker restart or missing revision: resynchronize once.
  const opened=await layoutRpc('layout_open',{document:snapshot,summary_only:true});
  recordLayoutReceipt(opened,id);return opened;
 }
 try{
  const result=await layoutRpc('layout_sync',{
   document_id:id,base_revision:layoutSyncedRevision,changes:batch,summary_only:true});
  recordLayoutReceipt(result,id);return result;
 }catch(error){
  if(error.code!=='LayoutRevisionConflict')throw error;
  // Revision gap is a recoverable transport failure, not a user edit.
  const opened=await layoutRpc('layout_open',{document:snapshot,summary_only:true});
  recordLayoutReceipt(opened,id);return opened;
 }
}
function rpc(method,payload={}){
 if(!ready) return Promise.reject(new Error('Python core not ready'));
 return new Promise((resolve,reject)=>{const id=++nextReq;pending.set(id,{resolve,reject});worker.postMessage({id,method,payload});});
}
worker.postMessage({id:0,method:'boot'});
function setUiFromDoc(indexReady=false){
 renderNames();
 if(!indexReady)totalWords=updateDocumentIndex(logicalIndexById,0,[],doc.items);
 $('docname').value=doc.name;
 $('docname').classList.toggle('signs-only',isSignTitle(doc.name));
 const oldFacing=$('editor-screen').dataset.writingDirection;
 $('editor-screen').dataset.writingDirection=doc.direction;
 if(oldFacing&&oldFacing!==doc.direction){drawKeys();renderComposer();}
 $('papyrus-height').value=doc.papyrus_height_mm;
 $('papyrus-height').disabled=doc.surface!=='papyrus';
 $('wordcount').textContent=totalWords+' '+(totalWords===1?'word':'words');
 $('revision').textContent='Revision '+doc.revision;
 updateFormatState();
 // Python's committed style delta can change Bold / ink without changing
 // which word is selected. Refresh the contextual strip from that revision.
 updateObjectQuickActions();
}
const profileLoaded=loadProfile().then(profile=>{
 writingProfile={...emptyProfile(),...(profile||{})};
 if(!Array.isArray(writingProfile.personal_entries))writingProfile.personal_entries=[];
}).catch(e=>showLibraryError('Unable to load preferences: '+e.message));
async function initialize(){
 try{await renderDocList();}
 catch(e){showLibraryError('Unable to read local documents: '+e.message);return;}
 if(!document.hidden&&!layoutWorker&&!doc&&$('doc-list').querySelector('.document-open')){
  // An optional warmup must never block library access or a later retry.
  try{getLayoutWorker().postMessage({method:'boot'});}
  catch{releaseLayoutWorker();}
 }
}
// The editing surface always addresses the full document by stable ID.
// Only its visible geometry is temporary. No section enters the layout
// cache, history, autosave queue or export path.
let openingView=null,openingTicket=null;
function clearOpening(){
 openingView?.remove();openingView=null;openingTicket=null;
 delete editorScreen.dataset.opening;
}
function startEditor(entry,saveKey){
 $('name-settings').open=false;$('name-scope').value='document';
 for(const key of ['name-search','name-label','name-signs'])$(key).value='';
 $('name-notice').textContent='';$('name-add').open=false;
 resetLayoutSynchronization();detailGuard.clear();doc=entry;
 persistedLayoutKey=saveKey;persistedDocumentId=entry.id;persistedRevision=entry.revision;
 selectedTableCell=null;selectedId=null;selectionAnchorId=null;selectionFocusId=null;
 editingId=null;buffer=[];canUndo=false;canRedo=false;layoutCache=null;
 caretIndex=doc.items.length;
 showEditor();
 alignInitialWritingSurface=true;refreshZoomOptions();setUiFromDoc();drawKeys();renderComposer();
}
function displayOpening(entry,page,mode,start=0){
 if(doc!==entry||layoutCache||!openingTicket||editorScreen.hidden)return;
 const shell=document.createElement('div');
 shell.className='page-shell opening-view';shell.dataset.mode=mode;
 shell.dataset.revision=String(entry.revision);
 const slot={opening:true,page,shell};
 const canvas=$('canvas-area'),rtl=entry.direction==='rtl';
 const distance=openingView?(rtl?canvas.scrollWidth-canvas.clientWidth-canvas.scrollLeft:canvas.scrollLeft):0;
 const atEnd=start>0&&start+384>=entry.items.length;
 shell.dataset.edge=atEnd?'end':'start';
 const placements=new Map();
 let left=page.width,right=0;
 for(const col of page.columns){
  left=Math.min(left,col.x);right=Math.max(right,col.x+col.width);
  for(const item of col.placements){
   if(objectById(item.id)?.type!==item.type)return;
   placements.set(item.id,{placement:item,column:col,pageIndex:0});
   left=Math.min(left,item.x);right=Math.max(right,item.x+(item.width_mm??col.width));
  }
 }
 // Preserve absolute positions when clipping the saved drawing to its window.
 const shift=rtl?Math.max(0,left-4):0;
 const width=rtl?page.width-shift:Math.min(page.width,right+4);
 zoom=resolveZoom({pages:[{width,height:page.height}]});
 itemIndexById=logicalIndexById;
 paintPageContent(slot,page,shell);
 const paper=shell.firstElementChild;
 shell.style.width=mm(width*zoom);shell.style.height=mm(page.height*zoom);
 paper.style.left=mm(-shift*zoom);
 // Object handles depend on whole-roll collision geometry. Text selection
 // and the normal keyboard are available as soon as words are painted.
 for(const node of paper.querySelectorAll('.selectable-item:not(.word)'))node.inert=true;
 placementById=placements;pageSlots=[slot];
 openingView=shell;
 $('pages').replaceChildren(shell);
 drawOpeningInk(entry.revision);
 editorScreen.dataset.opening='true';
 $('canvas-loading').hidden=true;
 $('canvas-area').setAttribute('aria-busy','false');
 canvas.scrollLeft=atEnd?(rtl?0:canvas.scrollWidth):
  (rtl?canvas.scrollWidth-canvas.clientWidth-distance:distance);
 drawInsertionCaret();drawSelectionHandles();
 if(mode==='edit')requestAnimationFrame(keepWritingTargetVisible);
}
// A queued spelling is visual feedback only. Keep it outside the document,
// layout, history and storage until the editing worker accepts the command.
// Retire each spelling when its revision is actually painted, not when the
// receipt arrives: section layout and full-roll layout can finish much later.
const openingInk=new Set();
let inkMounts=[];
function queueOpeningInk(run,signs){
 if(!openingView||run.path.length||run.command.words)return null;
 const command=run.command;
 if(command.op!=='insert_word'&&command.op!=='replace_signs')return null;
 // A second submission in the same run follows the first, even if the
 // replacement receipt hasn't advanced the canonical insertion point yet.
 const prior=[...openingInk].reverse().find(item=>item.run===run);
 const replace=command.op==='replace_signs'&&!prior;
 const next=command.op==='insert_word'?doc.items[command.index]:null;
 const anchor=prior?.anchor??command.id??next?.id??doc.items.at(-1)?.id;
 const edge=replace?'replace':prior?.edge==='replace'?'after':prior?.edge??(next?'before':'after');
 const item={run,anchor,edge,signs:signs.slice(),direction:keyboardWritingDirection(),revision:null};
 openingInk.add(item);
 drawOpeningInk();
 return item;
}
function drawOpeningInk(revision=-1){
 if(!openingInk.size&&!inkMounts.length)return;
 for(const node of inkMounts)node.remove();
 inkMounts=[];
 const groups=new Map();
 for(const item of openingInk){
  if(item.revision!==null&&item.revision<=revision){openingInk.delete(item);continue;}
  const location=placementById.get(item.anchor);
  const host=location&&renderedWordNodes.get(location.placement);
  // An append can target the unmounted end of a long roll. Do not imply
  // it was inserted after the last word of the short opening window.
  const mounted=host?.isConnected;
  const parent=mounted?host:$('editor-workspace');
  const edge=mounted?item.edge:'offscreen';
  let group=groups.get(parent);
  if(!group){group=new Map();groups.set(parent,group);}
  let strip=group.get(edge);
  if(!strip){
   strip=document.createElement('span');
   strip.className='opening-ink';
   strip.dataset.edge=edge;
   strip.dir=item.direction;
   strip.setAttribute('role','status');
   if(mounted){
    strip.style.fontSize=Math.min(30,Math.max(16,parseFloat(host.style.width)*.68))+'px';
    strip.style.color=location.placement.color||'#192433';
    if(location.placement.bold)strip.style.fontWeight='bold';
   }
   group.set(edge,strip);inkMounts.push(strip);parent.append(strip);
  }
  // A new edit of the same word supersedes its older pending spelling.
  if(edge==='replace')strip.replaceChildren();
  const sequence=document.createElement('span');
  sequence.className='pending-spelling';
  for(const sign of item.signs){
   const glyph=document.createElement('span');
   glyph.textContent=sign;
   if(mirrorSign(item.direction,sign))glyph.style.transform='scaleX(-1)';
   sequence.append(glyph);
  }
  strip.append(sequence);
  strip.setAttribute('aria-label','Pending spelling '+strip.textContent);
 }
}
function refreshOpening(){
 const ticket=openingTicket;
 if(!ticket||ticket.validating||!openingView||layoutCache||!doc||doc.relations?.length)return;
 // Collapse a burst of receipts and reject late results even after reopening
 // the same document at the same revision.
 if(ticket.scheduled)return;
 ticket.scheduled=true;
 requestAnimationFrame(async()=>{
  ticket.scheduled=false;
  if(ticket!==openingTicket||!doc||layoutCache)return;
  const entry=doc;
  const focus=logicalIndexById.get(editingId||selectedId)??caretIndex;
  try{
   const result=await rpc('session_section',{document_id:entry.id,revision:entry.revision,focus});
   if(ticket===openingTicket&&doc===entry&&!layoutCache&&
      result.document_id===entry.id&&result.revision===entry.revision)
     displayOpening(entry,result.page,'edit',result.start);
  }catch{/* The complete layout is still in flight and owns error reporting. */}
 });
}
async function openDocument(id){
 if(libraryBusy)return;
 setLibraryBusy(true);showLibraryError();status('Opening document…');
 const ticket={validating:true};openingTicket=ticket;
 // Accept gestures immediately. Every command, including close, waits for
 // validation of the entire original and uses the same ordered edit queue.
 let release;
 txQueue=new Promise(resolve=>{release=resolve;});
 try{
  const {entry,saveKey,openingPart}=await loadForEditor(id);
  if(!entry)throw new Error('Document not found. It may have been deleted.');
  const identity={build:layoutBuild,saveKey};
  // Queue the preview ahead of full layout. The editing worker can start
  // independently, even while the opening drawing is being decoded.
  const longRoll=entry.surface==='papyrus'&&entry.items.length>=5000;
  const saved=longRoll&&openingPart?await readOpeningDrawing(
   {...identity,id:entry.id,revision:entry.revision},openingPart).catch(()=>null):null;
  const artwork=unembeddedArtwork(entry.items).size?ensureArtworkCatalog():Promise.resolve();
  let preview=null;
  if(longRoll&&!saved&&!entry.relations?.length){
   const prefix={...entry,items:entry.items.slice(0,384)};
   preview=layoutRpc('layout',{document:prefix}).then(r=>r.layout.pages[0],()=>null);
  }
  const firstView=Promise.all([saved||preview,artwork]).then(([page])=>{
   if(!page||openingTicket!==ticket||layoutCache)return;
   if(!doc)startEditor(entry,saveKey);
   if(doc===entry)displayOpening(entry,page,saved?'saved':'prefix');
  }).catch(()=>{});

  if(saved){
   // Paint before cloning a large document twice on the main thread. Never
   // hold up a background tab, a missing illustration or a failed preview.
   await Promise.race([
    firstView.then(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)))),
    new Promise(done=>setTimeout(done,100))
   ]);
  }
  // The first view can collect input. Only the editor worker can accept
  // changes. A layout failure follows the usual revision-checked queue.
  // Encode once. Structured cloning hundreds of thousands of records twice
  // can stall the UI for seconds. Each worker decodes its own Python copy.
  const source=longRoll?{document:{id:entry.id,revision:entry.revision},
    openingJSON:JSON.stringify(entry)}:{document:entry};
  const initialLayout=layoutRpc('layout_open',{...source,summary_only:true},{build:layoutBuild,saveKey})
   .then(result=>({result}),error=>({error}));
  if(!ready&&!(await engineStarted))throw Error('Editor unavailable');
  const [opened]=await Promise.all([rpc('session_open',source),artwork]);
  figureDigests=opened.figure_digests;
  draftStyles=opened.draft_styles;
  nameCatalog=opened.cartouche_names||{};
  if(opened.document_id!==entry.id||opened.revision!==entry.revision)
   throw Error('Editing session does not match the stored document');
  ticket.validating=false;
  if(!doc)startEditor(entry,saveKey);
  else updateFormatState();
  // An editor can close while its first layout is still running. Start the
  // recency write now, so the next library read can't overtake it.
  void reflow(initialLayout);
  try{await markOpened(id);}catch{status('Could not update recent documents',true);}
 }catch(e){
  // A failed artwork load may race a successful editor session.
  if(!doc&&ready)void rpc('session_close').catch(()=>{});
  showLibrary();showLibraryError('Unable to open document: '+e.message);
  status('Could not open document',true);
 }finally{release();setLibraryBusy(false);}
}
async function backToLibrary(){
 if(!doc||$('library').disabled)return;
 $('library').disabled=true;
 try{await saveAndCloseEditor();}
 finally{$('library').disabled=false;}
}
async function saveAndCloseEditor(){
 // An edit can arrive during *either* IndexedDB write. Only close after a
 // stable pass through the edit, document and preference queues.
 let tail,preferences;
 do{
  tail=txQueue;await tail;
  if(typingFailed){status('Check the unsaved spelling before leaving',true);typingFailed=false;return;}
  if(tail!==txQueue)continue;
  try{await flushAutosave();}catch(e){
   status('Save failed: '+e.message,true);
   const choice=await modal({title:'Unsaved document',
    description:'The document could not be saved. Download a separate copy of your edits before reopening. The editor will remain open.',
    action:'Download unsaved copy'});
   if(choice.confirmed)try{await downloadUnsavedDocumentCopy();}
   catch(error){status('Backup failed: '+error.message,true);}
   return;
  }
  preferences=profileSaveQueue;await preferences.catch(()=>{});
 }while(tail!==txQueue||preferences!==profileSaveQueue);
 // Never expose cards sorted before the last open while list() is pending.
 $('doc-list').replaceChildren();
 showLibrary();
 try{await renderDocList();}catch(e){showLibraryError('Could not load documents: '+e.message);}
}
async function createDocument(){
 if(libraryBusy||!ready)return;
 setLibraryBusy(true);showLibraryError();
 try{
  setSearch('');
  const name=await nextUntitled();
  const entry=(await rpc('new',{name})).document;
  await save(entry,null);
  setLibraryBusy(false);
  await openDocument(entry.id);
 }catch(e){showLibraryError('Could not create document: '+e.message);status('Could not create document',true);setLibraryBusy(false);}
}
function finishDocumentChange(){
 if(selectionAnchorId&&!logicalIndexById.has(selectionAnchorId))selectionAnchorId=null;
 if(selectionFocusId&&!logicalIndexById.has(selectionFocusId))selectionFocusId=null;
 selectedId=selectionAnchorId&&selectionAnchorId===selectionFocusId?selectionAnchorId:null;
 if(editingId&&!logicalIndexById.has(editingId)){editingId=null;buffer=[];renderComposer();}
 caretIndex=Math.max(0,Math.min(caretIndex,doc.items.length));
 setUiFromDoc(true);
}
// The browser maintains only a read-only *mirror* of the Python session.
// Deltas below are canonical results returned by Python; no edit policy lives here.
function receiveSessionResult(answer,receipt=null){
 $('composition-result').textContent='';
 if(!doc || answer.document_id!==doc.id || answer.revision!==doc.revision+1)
  throw new Error('Document session out of sync; reopen the document');
 const change=answer.change;
 const previousRevision=doc.revision,before=doc.items;
 const items=change.kind==='splice'||change.kind==='properties'?before:before.slice();
 let properties={};
 if(change.kind==='splice'){
  // Never spread a 100,000-element paste into splice(...args): browser argument
  // counts are limited and may throw RangeError. Use concatenated slices.
  if(!Number.isInteger(change.index)||change.index<0||change.index+change.delete_count>items.length)
   throw new Error('Invalid document delta');
  const nextItems=change.index===items.length?items.concat(change.objects)
   :items.slice(0,change.index).concat(change.objects,items.slice(change.index+change.delete_count));
  doc={...doc,...(change.properties||{}),items:nextItems,revision:answer.revision};
 }else if(change.kind==='update'||change.kind==='adjustment'){
  for(const entry of change.updates){
   if(!items[entry.index] || items[entry.index].id!==entry.object.id)
    throw new Error('Invalid word identity in document delta');
   items[entry.index]=entry.object;
  }
  properties=change.kind==='adjustment'?change.properties:{};
  doc={...doc,...properties,items,revision:answer.revision};
 }else if(change.kind==='relocate'){
  if(items[change.from_index]?.id!==change.object_id || change.object?.id!==change.object_id)
   throw new Error('Invalid relocation identity');
  items.splice(change.from_index,1);items.splice(change.to_index,0,change.object);
  doc={...doc,items,revision:answer.revision};
 }else if(change.kind==='move'){
  if(items[change.from_index]?.id!==change.object_id)throw new Error('Invalid move identity');
  const moved=items.splice(change.from_index,1)[0];
  items.splice(change.to_index,0,moved);
  doc={...doc,items,revision:answer.revision};
 }else if(change.kind==='properties'){
  properties=change.properties;
  doc={...doc,...properties,revision:answer.revision};
 }else throw new Error('Unknown document session delta');
 canUndo=answer.undo_available;canRedo=answer.redo_available;
 updateHistoryState();
 totalWords=updateDocumentIndex(logicalIndexById,totalWords,before,doc.items,change);
 // Let typing advance its caret before generic selection cleanup can discard
 // the new draft when recognition has replaced the edited word with a frame.
 receipt?.(answer);
 finishDocumentChange();
 // The delta comes from the authoritative Python editing worker. It contains
 // complete canonical records, so layout replay never invents IDs or spellings.
 layoutDeltas.push({document_id:answer.document_id,base_revision:previousRevision,
                    revision:answer.revision,change});
}

// Coalesce rapid edits into one persisted document write. The last completed
// save is awaited when leaving the editor; these are NOT independent versions.
let autosaveTimer=null,autosaveWanted=null,autosaveQueue=Promise.resolve();
// Compare-and-swap token: advanced only after IndexedDB confirms a write.
let persistedDocumentId=null,persistedRevision=null;
function savingMessage(revision){return 'Revision '+revision+' · Saving locally…';}
function savedMessage(revision){return 'Revision '+revision+' · Saved locally';}
function scheduleAutosave(){
 autosaveWanted=doc;
 status(savingMessage(doc.revision));
 if(autosaveTimer)clearTimeout(autosaveTimer);
 autosaveTimer=setTimeout(()=>{autosaveTimer=null;flushAutosave().catch(e=>status('Save failed: '+e.message,true));},300);
}
async function flushAutosave(){
 if(autosaveTimer){clearTimeout(autosaveTimer);autosaveTimer=null;}
 const snapshot=autosaveWanted;
 autosaveWanted=null;
 if(snapshot){
  const job=autosaveQueue.catch(()=>{}).then(async()=>{
   if(persistedDocumentId!==snapshot.id||persistedRevision===null)
    throw new Error('Save target changed; reopen the document');
   persistedLayoutKey=await save(snapshot,persistedRevision);
   persistedRevision=snapshot.revision;
   rememberLayout();
  });
  autosaveQueue=job;
 }
 try{await autosaveQueue;
  if(snapshot&&doc&&doc.id===snapshot.id&&doc.revision===snapshot.revision){
   $('export-unsaved').hidden=true;
   if($('state').textContent===savingMessage(snapshot.revision))status(savedMessage(snapshot.revision));
  }
 }catch(error){
  if(snapshot && (!autosaveWanted||autosaveWanted.revision<snapshot.revision))autosaveWanted=snapshot;
  $('export-unsaved').hidden=false;
  throw error;
 }
 if(autosaveWanted)return flushAutosave();
}
function apply(request,guard=null,receipt=null){
 const task=txQueue.then(async()=>{
  if(!doc||guard&&!guard())return false;
  let action;
  try{
   // Resolve queued typing positions against the preceding canonical receipt.
   action=typeof request==='function'?request():request;
   if(!action)return false;
   const command=action.op==='edit_register'?action.command:action;
   const recognize=['insert_word','replace_signs','append_register_word','enclose_names'].includes(command.op)
     ||(command.op==='splice'&&command.objects?.length&&command.fresh_ids!==false);
   const answer=await rpc('session_edit',{action:{...action,base_revision:doc.revision,
     ...(recognize?{name_defaults:deviceNames()}:{})}});
   if(command.op==='set_figure_group'&&answer.change===null){
    $('composition-result').textContent='These settings are already selected. Choose Adjust to apply them.';
    return false;
   }
   if(command.op==='enclose_names'&&answer.change===null){receipt?.(answer);return false;}
   if(action.op==='adjust_document'&&answer.document_id===doc.id&&answer.revision===doc.revision&&answer.change===null){
    showAdjustment(answer);
    return false;
   }
   receiveSessionResult(answer,receipt);
   scheduleAutosave();
   if(action.op==='adjust_document')showAdjustment(answer);
   reflow();return true;
  }catch(e){
   if(action?.op==='adjust_document')$('composition-result').textContent='Could not adjust. '+e.message;
   status('Edit failed: '+e.message,true);return false;
  }
 });
 txQueue=task.then(()=>undefined,()=>undefined);
 return task;
}
function replayHistory(kind){
 const task=txQueue.then(async()=>{
  if(!doc || !(kind==='undo'?canUndo:canRedo))return false;
  try{
   const answer=await rpc('session_history',{direction:kind});
   if(activeNestedTarget())clearNestedRange();
   localCaret=null;localAll=false;
   receiveSessionResult(answer);
   renderComposer();
   // Previous styles/signs may be restored during undo; the layout worker
   // measures any newly present signs when preparing the next snapshot.
   
   scheduleAutosave();reflow();return true;
  }catch(e){status((kind==='undo'?'Undo':'Redo')+' failed: '+e.message,true);return false;}
 });
 txQueue=task.then(()=>undefined,()=>undefined);
 return task;
}
// Document commands never override native text editing in titles, values, or dialogs.
function editingField(target){
 return target instanceof Element&&Boolean(target.closest('input,textarea,select,[contenteditable="true"],[role="dialog"]'));
}
document.addEventListener('keydown',e=>{
 if(editorScreen.hidden||!doc||e.isComposing||e.altKey||editingField(e.target))return;
 const mod=e.ctrlKey||e.metaKey;
 const code=e.code||'';
 if(!mod&&activePanel==='keyboard'&&(activeNestedTarget()||currentLocalRegister())&&!e.target.closest?.('#suggestions')&&(!buffer.length||nestedWordId)){
  const move={ArrowUp:'previous',ArrowDown:'next',Home:'home',End:'end'}[e.key];
  if(move){e.preventDefault();if(e.shiftKey)extendWritingSelection(move==='previous'||move==='home'?-1:1);else moveWritingCaret(move);return;}
 }
 if(!mod&&!e.shiftKey&&activePanel==='keyboard'&&e.key==='Backspace'){
  e.preventDefault();
  if(buffer.length)$('backspace').click();
  else if(activeNestedTarget()&&nestedWordId)deleteSelection();
  return;
 }
 if(!mod&&!e.shiftKey&&['Delete','Backspace'].includes(code||e.key)&&scopedEditItems().length){
  e.preventDefault();hideEditMenu();deleteSelection();return;
 }
 if(e.key==='ContextMenu'||e.shiftKey&&e.key==='F10'){
  e.preventDefault();const node=$('pages').querySelector(currentLocalRegister()?'.local-selected':'.selected')||$('pages').querySelector('.paper');
  if(node){const r=node.getBoundingClientRect();showEditMenu(r.left+r.width/2,r.top,node,true);}return;
 }
 if(!mod||e.shiftKey&&!['KeyZ'].includes(code))return;
 const key=(code.startsWith('Key')?code.slice(3):e.key).toLowerCase();
 const action={a:selectAll,c:copySelection,x:cutSelection,v:pasteSelection};
 if(action[key]){e.preventDefault();hideEditMenu();action[key]();}
 else if(key==='z'||key==='y'){
  e.preventDefault();hideEditMenu();replayHistory(key==='y'||e.shiftKey?'redo':'undo');
 }
});
for(const [kind,action] of [['copy',copySelection],['cut',cutSelection],['paste',pasteSelection]]){
 document.addEventListener(kind,e=>{
  if(editorScreen.hidden||!doc||editingField(e.target)||kind!=='paste'&&!scopedEditItems().length)return;
  hideEditMenu();action(e);
 });
}
$('undo').onclick=()=>replayHistory('undo');
$('redo').onclick=()=>replayHistory('redo');
// Only one geometry calculation is queued at a time. Edits stay on the
// independent document worker and new revisions replace obsolete queued jobs.
// The renderer never sees a half-computed layout.
function reflow(initialLayout=null){
 if(!doc || editorScreen.hidden)return Promise.resolve();
 if(!initialLayout)refreshOpening();
 const request={version:++layoutVersion,snapshot:doc,initialLayout};
 queuedLayout=request;
 return pumpLayoutQueue();
}
async function pumpLayoutQueue(){
 if(layoutInFlight)return;
 layoutInFlight=true;
 try{
  while(queuedLayout){
   const {version,snapshot,initialLayout}=queuedLayout;queuedLayout=null;
   try{
    let outcome;
    if(initialLayout){
     const {result,error}=await initialLayout;
     if(error)throw error;
     outcome=result;
     recordLayoutReceipt(outcome,snapshot.id);
    }else outcome=await sendLayoutRequest(snapshot);
    if(version!==layoutVersion||!doc||snapshot.id!==doc.id||
       snapshot.revision!==doc.revision||editorScreen.hidden)continue;
    layoutCache=outcome.layout;paint(outcome.layout);layoutRestarts=0;
    if(outcome.layout.warnings.length)status('Layout warning: '+outcome.layout.warnings[0],true);
    else if($('state').textContent==='Loading document…'&&persistedRevision===doc.revision)
     status(savedMessage(doc.revision));
   }catch(e){
    if(version===layoutVersion){setCanvasLoading(false);status('Layout: '+e.message,true);}
   }
  }
 }finally{layoutInFlight=false;}
}
function repaintCurrentLayout(){
 // A zoom/resize while reflow is pending must preserve the last coherent
 // painted pages; rebuilding them from a superseded summary would blank them.
 if(layoutCache && doc && layoutCache.document_id===doc.id &&
    layoutCache.revision===doc.revision)paint(layoutCache);
}
function mm(v){return v*pxmm+'px';}
function resolveZoom(layout){
 const first=layout.pages?.[0];
 if(!first)return 1;
 if(!['fit-page','fit-width','fit-height'].includes(zoomChoice))return Number(zoomChoice)||1;
 const viewport=$('canvas-area');
 const availableWidth=Math.max(100,viewport.clientWidth-82);
 const availableHeight=Math.max(100,viewport.clientHeight-72);
 if(zoomChoice==='fit-width')return Math.min(2,availableWidth/(first.width*pxmm));
 if(zoomChoice==='fit-height')return Math.min(2,availableHeight/(first.height*pxmm));
 return Math.min(2,availableWidth/(first.width*pxmm),availableHeight/(first.height*pxmm));
}
function refreshZoomOptions(){
 const selector=$('zoom');
 const options=doc?.surface==='papyrus'
 ?[['1','100%'],['fit-height','Fit Height'],['fit-width','Fit Width'],['1.5','150%'],['2','200%']]
 :[['fit-page','Fit Page'],['fit-width','Fit Page Width'],['1','100%'],['1.5','150%'],['2','200%']];
 selector.replaceChildren();for(const [value,label] of options){const opt=document.createElement('option');opt.value=value;opt.textContent=label;selector.append(opt);}
 if(!options.some(([value])=>value===zoomChoice))zoomChoice=options[0][0];
 selector.value=zoomChoice;
}
function paint(layout){
 if(layout.surface!=='papyrus'||!layout.pages[0]?.column_count)paintedWindow=null;
 // Hold the visible roll until its next verified window is ready. The
 // outgoing nodes are inert and never provide hit targets for a new edit.
 const outgoing=paintedWindow?.id===layout.document_id&&pageSlots[0]?.shell.firstElementChild;
 zoom=resolveZoom(layout);
 clearPageVirtualization();
 const root=$('pages');
 // Preserve the editor viewport rather than jumping to document start on reflow.
 const scrollArea=$('canvas-area');
 const previousTop=scrollArea.scrollTop,previousLeft=scrollArea.scrollLeft;
 const edge=openingView?.dataset.edge;
 const fromRight=scrollArea.scrollWidth-scrollArea.clientWidth-previousLeft;
 if(edge)clearOpening();
 const hadOverflow=scrollArea.scrollWidth>scrollArea.clientWidth;
 root.replaceChildren();
 itemIndexById=logicalIndexById;
 const fragment=document.createDocumentFragment();
 for(const p of layout.pages){
  const shell=document.createElement('div');shell.className='page-shell';
  shell.dataset.pageIndex=String(p.index);
  shell.style.width=mm(p.width*zoom);shell.style.height=mm(p.height*zoom);
  if(outgoing&&p.index===0){
   outgoing.inert=true;
   outgoing.setAttribute('aria-hidden','true');
   outgoing.style.pointerEvents='none';
   shell.append(outgoing);
  }
  pageSlots.push({summary:p,page:null,shell,pending:null,lastUsed:0});fragment.append(shell);
 }
 root.append(fragment);
 if(!('IntersectionObserver' in window)){
  // Old browsers use a bounded visible-range scroll check.
  const checkVisible=()=>{
   const viewport=scrollArea.getBoundingClientRect();
   for(let i=0;i<pageSlots.length;i++){
    const bounds=pageSlots[i].shell.getBoundingClientRect();
    if(bounds.bottom>viewport.top-400&&bounds.top<viewport.bottom+400)renderPageDetails(i);
    else if(pageSlots[i].page)unloadPageDetails(i);
   }
  };
  scrollArea.onscroll=checkVisible;
  queueMicrotask(checkVisible);
 }else{
  pageObserver=new IntersectionObserver(entries=>{
   if(editorScreen.hidden)return;
   for(const entry of entries){
    const index=Number(entry.target.dataset.pageIndex);
    if(entry.isIntersecting)showPageInViewport(index);
    else if(pageSlots[index]?.shell.querySelector('.paper')){
     // Release all glyph DOM for distant pages; their immutable layout remains cached.
     // Discard geometry and DOM together; revisioned worker retains authority.
     unloadPageDetails(index);
    }
   }
  },{root:scrollArea,rootMargin:'600px 600px'});
  for(const {shell} of pageSlots)pageObserver.observe(shell);
 }
 scrollArea.scrollTop=previousTop;scrollArea.scrollLeft=previousLeft;
 if(alignInitialWritingSurface){
  alignInitialWritingSurface=false;
  if(innerWidth<=720&&doc?.direction==='rtl')scrollArea.scrollLeft=scrollArea.scrollWidth;
 }
 if(doc?.surface==='papyrus'&&doc.direction==='rtl'&&!hadOverflow){
  // Align the first overflow to the RTL start. On an existing roll, zero
  // means the writer has deliberately reached the last column.
  scrollArea.scrollLeft=scrollArea.scrollWidth;
 }
 if(edge&&doc?.surface==='papyrus'){
  if(edge==='end')scrollArea.scrollLeft=doc.direction==='rtl'?0:scrollArea.scrollWidth;
  else if(doc.direction==='rtl')scrollArea.scrollLeft=scrollArea.scrollWidth-scrollArea.clientWidth-fromRight;
 }
 // Request details after restoring scroll. A provisional request for the
 // opposite edge would evict the worker's one retained column window.
 if(pageObserver)renderPageDetails(0);
 if(doc?.surface==='papyrus')schedulePapyrusWindow();
 drawInsertionCaret();drawSelectionHandles();
 // Re-run only the preview that finished before our first page shell existed.
 // Both passes use the same Python compositor, never a second layout path.
 if(insertDraft?.awaitingPageShell&&insertDraft.object&&!insertDraft.gestureOnly){
  insertDraft.awaitingPageShell=false;
  requestInsertPreview();
 }
}
// A caret is a gap in the logical object sequence, never a screen coordinate.
// Rendering derives its visible position exclusively from the latest layout.
function drawInsertionCaret(){
 document.querySelectorAll('.insertion-caret').forEach(n=>n.remove());
 if(!doc||(!layoutCache&&!openingView)||selectedItems().length||editingId)return;
 const target=doc.items[caretIndex]||doc.items.at(-1);
 if(!target)return;
 const location=placementById.get(target.id);
 if(!location)return;
 const {placement,column:col,pageIndex}=location;
 const paper=pageSlots[pageIndex]?.shell.querySelector('.paper');
 if(!paper)return;
 const before=caretIndex<doc.items.length;
 let y=before?placement.y-4:placement.y+placement.height+4;
 if(before&&caretIndex>0){
  const preceding=doc.items[caretIndex-1];
  const inColumn=col.placements.find(it=>it.id===preceding.id);
  if(inColumn)y=(inColumn.y+inColumn.height+placement.y)/2;
 }
 const marker=document.createElement('div');marker.className='insertion-caret';
 marker.style.left=mm(placement.x+col.width*0.10);
 marker.style.top=mm(Math.max(1,y));
 marker.style.width=mm(col.width*.80);
 marker.setAttribute('aria-label','Insertion position '+caretIndex);
 paper.append(marker);
}
function placeCaretFromPoint(e,page){
 if(!doc||(!layoutCache&&!openingView))return;
 const rect=e.currentTarget.getBoundingClientRect();
 const x=(e.clientX-rect.left)/(zoom*pxmm);
 const y=(e.clientY-rect.top)/(zoom*pxmm);
 const positions=[];
 for(const col of page.columns){
  const dx=Math.max(0,Math.abs(x-(col.x+col.width/2))-col.width/2);
  for(const placement of col.placements){
   const index=itemIndexById.get(placement.id)??-1;
   if(index<0)continue;
   positions.push({index,dist:dx*dx*6+(y-placement.y)**2});
   positions.push({index:index+1,dist:dx*dx*6+(y-placement.y-placement.height)**2});
  }
 }
 // On a blank page the logical insertion point is simply the document end.
 positions.sort((a,b)=>a.dist-b.dist||a.index-b.index);
 caretIndex=positions.length?positions[0].index:doc.items.length;
 clearSelection();editingId=null;buffer=[];
 updateSelection();renderComposer();
}
function selectedRange(){
 if(!doc||!selectionAnchorId||!selectionFocusId)return null;
 const a=logicalIndexById.get(selectionAnchorId);
 const b=logicalIndexById.get(selectionFocusId);
 return a===undefined||b===undefined?null:{start:Math.min(a,b),end:Math.max(a,b)+1};
}
function selectedItems(){
 const range=selectedRange();return range?doc.items.slice(range.start,range.end):[];
}
function isIndexSelected(index){
 const range=selectedRange();return !!range&&index>=range.start&&index<range.end;
}
function clearSelection(){
 resetLocalEditor();
 selectedId=null;selectionAnchorId=null;selectionFocusId=null;
}
function selectWord(id,extend=false){
 if(!doc||!logicalIndexById.has(id))return;
 resetLocalEditor();
 if(!extend||!selectionAnchorId)selectionAnchorId=id;
 selectionFocusId=id;
 selectedId=selectionAnchorId===selectionFocusId?id:null;
 editingId=null;buffer=[];
 const range=selectedRange();caretIndex=range.end;
 updateSelection();renderComposer();

}
function selectAll(){
 const target=activeNestedTarget();
 if(target){
  if(!target.words.length)return;
  nestedWordId=target.words[0].id;nestedRangeEnd=target.words.at(-1).id;
  buffer=[];updateFormatState();renderComposer();return;
 }
 const local=currentLocalRegister();
 if(local){
  if(!local.items.length)return;
  if(local.items.some(i=>i.type!=='word')){
   selectLocalItem(null);localAll=true;updateFormatState();renderComposer();drawSelectionHandles();return;
  }
  selectLocalItem(local.items[0].id);
  if(local.items.length>1)selectLocalItem(local.items.at(-1).id,true);
  return;
 }
 if(!doc?.items.length)return;
 resetLocalEditor();
 selectionAnchorId=doc.items[0].id;selectionFocusId=doc.items.at(-1).id;
 selectedId=doc.items.length===1?selectionAnchorId:null;
 editingId=null;buffer=[];caretIndex=doc.items.length;
 updateSelection();renderComposer();
}
function drawLocalRangeHandles(local){
 const words=localRangeWords(local);
 const root=linkNode([],localPath[0]),paper=root?.closest('.paper');
 const previous=[...$('pages').querySelectorAll('.local-range-handle')];
 if(!paper||words.length<2||activePanel||pendingLinkPick||linkPlacement){
  previous.forEach(n=>n.remove());return;
 }
 const path=localPath.slice(),paperBox=paper.getBoundingClientRect();
 const scale=paperBox.width/parseFloat(paper.style.width);
 if(!Number.isFinite(scale)||scale<=0)return;
 for(const [edge,id] of [['start',words[0].id],['end',words.at(-1).id]]){
  let node=previous.find(n=>n.dataset.edge===edge);
  const host=linkNode(path,id),b=host?.getBoundingClientRect();
  if(!b){node?.remove();continue;}
  if(!node){
   node=document.createElement('div');
   node.className='range-handle local-range-handle';
   node.dataset.edge=edge;
   node.setAttribute('role','slider');
   node.setAttribute('aria-label',edge==='start'?'Local selection start handle':'Local selection end handle');
   node.tabIndex=0;
   node.addEventListener('pointerdown',event=>{
    if(event.button!==0||!event.isPrimary)return;
    const scope=currentLocalRegister(),held=localRangeWords(scope);
    if(held.length<2)return;
    event.preventDefault();event.stopPropagation();cancelTouchEdit();
    const identity=doc.id,revision=doc.revision,key=JSON.stringify(localPath);
    const fixed=held[node.dataset.edge==='start'?held.length-1:0].id;
    suppressPaperClick=true;suppressWordClick=true;
    function move(e){
     if(doc?.id!==identity||doc.revision!==revision||JSON.stringify(localPath)!==key)return;
     const scope=currentLocalRegister(),a=scope?.items.findIndex(w=>w.id===fixed);
     if(a===undefined||a<0)return;
     let nearest=null,best=Infinity;
     for(let i=0;i<scope.items.length;i++){
      const item=scope.items[i];
      if(item.type!=='word'||scope.items.slice(Math.min(a,i),Math.max(a,i)+1).some(w=>w.type!=='word'))continue;
      const b=linkNode(localPath,item.id)?.getBoundingClientRect();
      if(!b)continue;
      const dx=Math.max(b.left-e.clientX,0,e.clientX-b.right);
      const dy=Math.max(b.top-e.clientY,0,e.clientY-b.bottom);
      const distance=dx*dx+dy*dy;
      if(distance<best){best=distance;nearest=item.id;}
     }
     if(nearest&&(nearest!==localRangeFocus||fixed!==localRangeAnchor)){
      localRangeAnchor=fixed;selectLocalItem(nearest,true);
     }
    }
    function done(){
     window.removeEventListener('pointermove',move);
     window.removeEventListener('pointerup',done);
     window.removeEventListener('pointercancel',done);
     setTimeout(()=>{suppressPaperClick=false;suppressWordClick=false;},0);
    }
    window.addEventListener('pointermove',move);
    window.addEventListener('pointerup',done,{once:true});
    window.addEventListener('pointercancel',done,{once:true});
   });
  }
  if(node.parentElement!==paper)paper.append(node);
  node.style.left=((b.left+b.width*.08-paperBox.left)/scale)+'px';
  node.style.top=(((edge==='start'?b.top:b.bottom)-paperBox.top)/scale)+'px';
 }
}
function drawSelectionHandles(){
 scheduleLinkHandle();
 const local=currentLocalRegister();
 if(local){
  document.querySelectorAll('.range-handle:not(.local-range-handle)').forEach(n=>n.remove());
  drawLocalRangeHandles(local);return;
 }
 document.querySelectorAll('.local-range-handle').forEach(n=>n.remove());
 const indices=pendingLinkPick||linkPlacement?null:selectedRange();
 // Handles are for an EXTENDED whole-word selection, never a single
 // quadrat. At Fit Page zoom a 44px handle can completely cover a glyph and
 // block re-selection or double tap. Single selection uses the highlight and
 // contextual actions instead; ranges of two or more words keep handles.
 if(!indices||(!layoutCache&&!openingView)||indices.end-indices.start<2||
    doc.items.slice(indices.start,indices.end).some(item=>item.type!=='word')){
  document.querySelectorAll('.range-handle').forEach(n=>n.remove());return;
 }
 const limits=[['start',doc.items[indices.start]?.id],['end',doc.items[indices.end-1]?.id]];
 for(const [edge,id] of limits){
  let node=document.querySelector('.range-handle[data-edge="'+edge+'"]');
  const location=placementById.get(id);
  const placement=location?.placement;
  const columnWidth=placement?.width_mm??location?.column.width??0;
  const paper=pageSlots[location?.pageIndex]?.shell.querySelector('.paper');
  if(!paper||!placement){node?.remove();continue;}
  if(!node){
   node=document.createElement('div');node.className='range-handle';node.dataset.edge=edge;
   node.setAttribute('role','slider');node.setAttribute('aria-label',edge==='start'?'Selection start handle':'Selection end handle');
   node.setAttribute('tabindex','0');
   node.addEventListener('pointerdown',e=>{
    if(e.button!==0)return;
    e.preventDefault();e.stopPropagation();suppressPaperClick=true;
    const activeEdge=node.dataset.edge;
    const heldRange=selectedRange();
    // Fix the opposite endpoint for the entire gesture, including crossing.
    const fixedId=doc.items[activeEdge==='start'?heldRange.end-1:heldRange.start]?.id;
    function move(event){
     const id=nearestWordToScreenPoint(event.clientX,event.clientY);
     if(!id)return;
     if(activeEdge==='start'){
      selectionAnchorId=fixedId;selectionFocusId=id;
     }else{
      selectionAnchorId=fixedId;selectionFocusId=id;
     }
     selectedId=selectionAnchorId===selectionFocusId?selectionAnchorId:null;
     caretIndex=selectedRange().end;
     updateSelection();
    }
    function done(){window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',done);window.removeEventListener('pointercancel',done);setTimeout(()=>suppressPaperClick=false,0);}
    window.addEventListener('pointermove',move);window.addEventListener('pointerup',done,{once:true});
    window.addEventListener('pointercancel',done,{once:true});
   });
  }
  if(node.parentElement!==paper)paper.append(node);
  node.style.left=mm(placement.x+columnWidth*.08);
  node.style.top=mm(edge==='start'?placement.y:placement.y+placement.height);
 }
}
// Desktop mouse drag extends the logical range; touch uses the two handles.
function beginMouseRangeDrag(e,id){
 if(e.pointerType!=='mouse'||e.button!==0||e.shiftKey)return;
 const startX=e.clientX,startY=e.clientY;
 let dragging=false;
 function move(ev){
  if(!(ev.buttons&1))return;
  if(!dragging&&Math.hypot(ev.clientX-startX,ev.clientY-startY)<7)return;
  if(!dragging){dragging=true;selectWord(id,false);}
  const nearest=nearestWordToScreenPoint(ev.clientX,ev.clientY);
  if(nearest)selectWord(nearest,true);
 }
 function done(){
  window.removeEventListener('pointermove',move);
  window.removeEventListener('pointerup',done);
  window.removeEventListener('pointercancel',done);
  if(dragging){suppressWordClick=true;setTimeout(()=>suppressWordClick=false,0);}
 }
 window.addEventListener('pointermove',move);
 window.addEventListener('pointerup',done,{once:true});
 window.addEventListener('pointercancel',done,{once:true});
}
function nearestWordToScreenPoint(x,y){
 let best=null,bestDist=Infinity;
 for(const node of $('pages').querySelectorAll('.selectable-item')){
  const rect=node.getBoundingClientRect();
  const dx=Math.max(rect.left-x,0,x-rect.right),dy=Math.max(rect.top-y,0,y-rect.bottom);
  const dist=dx*dx+dy*dy;
  if(dist<bestDist){bestDist=dist;best=node.dataset.id;}
 }
 return best;
}
async function copySelection(event=null){
 const context=clipboardContext();
 const items=context.nested?nestedSelection(activeNestedTarget()).items:scopedEditItems();if(!items.length)return false;
 const plain=textForSharing(items);
 const rich=JSON.stringify({format:'mdwnfr-fragment-v1',objects:items});
 internalClipboard={text:plain,objects:items,systemWritten:false};
 if(event?.clipboardData){
  event.clipboardData.setData('text/plain',plain);
  event.clipboardData.setData(RICH_MIME,rich);
  event.preventDefault();internalClipboard.systemWritten=true;
 }else{
  try{
   if(typeof ClipboardItem==='function'&&navigator.clipboard?.write){
    await navigator.clipboard.write([new ClipboardItem({
     'text/plain':new Blob([plain],{type:'text/plain'}),
     [RICH_MIME]:new Blob([rich],{type:RICH_MIME})
    })]);
   }else await navigator.clipboard.writeText(plain);
   internalClipboard.systemWritten=true;
  }catch(_){status('Copied inside MdwNfr; system clipboard unavailable');}
 }
 return true;
}
async function deleteSelection(context=clipboardContext()){
 if(!context.count||context.nestedWrite||!clipboardContextCurrent(context))return false;
 const success=await scopedClipboardApply(context,[]);
 if(success)finishClipboardEdit(context);
 return success;
}
async function cutSelection(event=null){
 const context=clipboardContext();
 if(protectedClipboardSelection(context)){
  if(event)event.preventDefault();
  status('Remove the selected elements’ links before cutting them',true);return false;
 }
 if(!await copySelection(event))return false;
 if(!clipboardContextCurrent(context)){
  status('Selection changed; cut canceled');return false;
 }
 return deleteSelection(context);
}
async function pasteSelection(event=null){
 if(!doc)return;
 const context=clipboardContext(true);
 let textValue=event?.clipboardData?.getData('text/plain')??null;
 let richValue=event?.clipboardData?.getData(RICH_MIME)||null;
 // A private MIME type proves rich-fragment provenance; text equality does not.
 let useInternal=false;
 if(event)event.preventDefault();
 if(textValue===null&&internalClipboard&&!internalClipboard.systemWritten){
  textValue=internalClipboard.text;useInternal=true;
 }
 if(textValue===null){
  try{
   if(navigator.clipboard.read){
    for(const item of await navigator.clipboard.read()){
     if(item.types.includes(RICH_MIME)){
      richValue=await (await item.getType(RICH_MIME)).text();break;
     }
    }
   }
   textValue=await navigator.clipboard.readText();
  }catch(_){
   if(internalClipboard){textValue=internalClipboard.text;useInternal=true;}
   else{
    const answer=await modal({title:'Paste',description:'Paste hieroglyphic Unicode from the clipboard.',action:'Paste',initialValue:''});
    if(!answer.confirmed)return false;
    textValue=answer.value;
   }
  }
 }
 let objects=[];
 if(richValue){
  try{
   if(richValue.length>60*1024*1024)throw Error('Fragment too large');
   const fragment=JSON.parse(richValue);
   if(fragment?.format!=='mdwnfr-fragment-v1'||!Array.isArray(fragment.objects))
    throw Error('Invalid MdwNfr fragment');
   objects=fragment.objects;
  }catch(e){status('Invalid rich clipboard fragment: '+e.message,true);return false;}
 }else if(useInternal&&internalClipboard&&textValue===internalClipboard.text){
  objects=internalClipboard.objects;
 }else{
  const tokens=(textValue||'').trim().split(/\s+/u).filter(Boolean);
  if(tokens.length>MAX_ATOMIC_OBJECTS){status('Paste exceeds 150,000-word limit',true);return;}
  objects=tokens.map(token=>({type:'word',signs:[...token],color:'#192433',bold:false,lexicon_ref:null}));
  if(objects.some(item=>item.signs.some(sign=>{
   const cp=sign.codePointAt(0);return !(cp>=0x13000&&cp<=0x1342f);
  }))){status('Paste only accepts hieroglyphic Unicode words',true);return;}
 }
 if(!objects.length)return;
 if(objects.length>MAX_ATOMIC_OBJECTS){status('Paste exceeds 150,000 objects',true);return false;}
 if(!clipboardContextCurrent(context)){status('Selection changed; paste canceled',true);return false;}
 if(protectedClipboardSelection(context)){status('Remove links before replacing the selection',true);return false;}
 let next=context.index+objects.length;
 const success=await scopedClipboardApply(context,objects,({change})=>{
  if(change.kind==='splice')next=change.index+change.objects.length;
 });
 if(success)finishClipboardEdit(context,next-context.index);
 return success;
}
for(const [id,action] of [['copy-selection',copySelection],['cut-selection',cutSelection],['paste-selection',pasteSelection],['select-all',selectAll]]){
 $(id).onclick=()=>{hideEditMenu();action();};
}
// Touch-and-hold and a contextual menu share the canonical clipboard commands.
let touchEditGesture=null,ignoreDocumentClickUntil=0,ignoreContextMenuUntil=0;
function hideEditMenu(){
 $('edit-menu').hidden=true;
}
function showEditMenu(x,y,target,preserveSelection=false){
 if(editorScreen.hidden||!doc)return;
 const local=currentLocalRegister();
 const localHit=local&&(localHitAtPoint(linkNode([],localPath[0]),x,y,true)||localHitAtPoint(linkNode([],localPath[0]),x,y));
 const item=target?.closest('.selectable-item');
 const nestedNode=target?.closest('.cartouche-object,.table-object'),nestedWord=target?.closest('[data-nested-word-id]')?.dataset.nestedWordId;
 if(!preserveSelection&&nestedNode&&!activeNestedTarget()?.words.some(w=>w.id===nestedWord&&nestedSelection(activeNestedTarget()).items.includes(w))){
  if(nestedNode.dataset.registerPath){
   const path=JSON.parse(nestedNode.dataset.registerPath);
   if(JSON.stringify(localPath)!==JSON.stringify(path)){selectWord(path[0]);localDocumentId=doc.id;localPath=path;refreshLocalEditor();}
   selectLocalAtPoint(linkNode([],path[0]),{target,clientX:x,clientY:y});
  }else if(nestedNode.classList.contains('cartouche-object')){
   selectWord(nestedNode.dataset.id);rootNestedWrite=true;openNestedKeyboard(nestedWord);
  }else{
   const cell=target.closest('.table-cell-view');
   if(cell)selectTableCell(nestedNode.dataset.id,Number(cell.dataset.row),Number(cell.dataset.column),nestedWord);
  }
 }else if(nestedNode&&activeNestedTarget()){
  // Preserve the range when opening its menu.
 }else if(local){
  if(!preserveSelection&&localHit&&!localSelectedWords(local).some(w=>w.id===localHit.dataset.childId))
   selectLocalItem(localHit.dataset.childId);
 }else if(item&&!preserveSelection){
  const index=Number(item.dataset.index);
  if(!isIndexSelected(index))selectWord(item.dataset.id);
 }else if(!item&&!preserveSelection){
  const paper=target?.closest('.paper');
  const slot=paper&&pageSlots.find(entry=>entry.shell.contains(paper));
  if(slot?.page)placeCaretFromPoint({clientX:x,clientY:y,currentTarget:paper},slot.page);
 }
 closePanels();updateFormatState();
 $('object-quick-actions').hidden=true;
 $('word-quick-actions').hidden=true;
 const menu=$('edit-menu');menu.hidden=false;
 const vv=window.visualViewport;
 const left=vv?.offsetLeft||0,top=vv?.offsetTop||0;
 const width=vv?.width||innerWidth,height=vv?.height||innerHeight;
 const r=menu.getBoundingClientRect();
 menu.style.left=Math.max(left+12,Math.min(x-r.width/2,left+width-r.width-12))+'px';
 const preferred=y-r.height-14>=top+12?y-r.height-14:y+18;
 menu.style.top=Math.max(top+12,Math.min(preferred,top+height-r.height-36))+'px';
 const first=menu.querySelector('button:not(:disabled)');
 first?.focus({preventScroll:true});
}
function cancelTouchEdit(){
 if(touchEditGesture)clearTimeout(touchEditGesture.timer);
 touchEditGesture=null;
}
$('pages').addEventListener('pointerdown',e=>{
 ignoreDocumentClickUntil=0;
 if(e.pointerType!=='touch'&&e.pointerType!=='pen')return;
 cancelTouchEdit();
 if(!e.isPrimary||e.button!==0||e.target.closest('.art-resize,.table-grip,input,textarea'))return;
 const target=e.target;
 const gesture={id:e.pointerId,x:e.clientX,y:e.clientY,target,timer:null};
 gesture.timer=setTimeout(()=>{
  if(touchEditGesture!==gesture)return;
  ignoreDocumentClickUntil=performance.now()+1000;
  const local=currentLocalRegister();
  if(local){
   const hit=localHitAtPoint(linkNode([],localPath[0]),gesture.x,gesture.y,true)||localHitAtPoint(linkNode([],localPath[0]),gesture.x,gesture.y);
   const id=hit?.dataset.childId;
   if(hit?.classList.contains('register-word')&&localSelectedWords(local).length&&
      !localSelectedWords(local).some(w=>w.id===id)){
    selectLocalItem(id,true);hideEditMenu();closePanels();ignoreContextMenuUntil=performance.now()+1000;return;
   }
   showEditMenu(gesture.x,gesture.y,target);return;
  }
  const word=target.closest('.word');
  const paper=word?.closest('.paper');
  const index=word?Number(word.dataset.index):-1;
  // A second long press extends the existing selection without requiring
  // a desktop Shift key. This runs after the 550 ms stationary-touch hold.
  // An ordinary initial long press still opens the familiar edit menu.
  if(paper&&selectionAnchorId&&Number.isInteger(index)&&!isIndexSelected(index)){
   const id=resolveRenderedWordHit(paper,word,gesture.x,gesture.y,Infinity);
   if(id&&id!==selectionAnchorId){
    selectWord(id,true);hideEditMenu();closePanels();
    ignoreContextMenuUntil=performance.now()+1000;
    return;
   }
  }
  showEditMenu(gesture.x,gesture.y,target,Boolean(target.closest('.range-handle')));
 },550);
 touchEditGesture=gesture;
},true);
window.addEventListener('pointermove',e=>{
 if(touchEditGesture?.id===e.pointerId&&Math.hypot(e.clientX-touchEditGesture.x,e.clientY-touchEditGesture.y)>8)cancelTouchEdit();
},{passive:true});
window.addEventListener('pointerup',e=>{if(touchEditGesture?.id===e.pointerId)cancelTouchEdit();});
window.addEventListener('pointercancel',cancelTouchEdit);
$('pages').addEventListener('click',e=>{
 if(performance.now()<ignoreDocumentClickUntil){e.preventDefault();e.stopImmediatePropagation();}
},true);
$('pages').addEventListener('contextmenu',e=>{
 if(performance.now()<ignoreContextMenuUntil){e.preventDefault();return;}
 if(e.target.closest('input,textarea'))return;
 e.preventDefault();cancelTouchEdit();
 showEditMenu(e.clientX,e.clientY,e.target);
});
$('canvas-area').addEventListener('scroll',()=>{cancelTouchEdit();hideEditMenu();},{passive:true});
$('edit-menu').addEventListener('keydown',e=>{
 const buttons=[...$('edit-menu').querySelectorAll('button:not(:disabled)')];
 const index=buttons.indexOf(document.activeElement);
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){
  e.preventDefault();buttons[(index+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length]?.focus();
 }else if(e.key==='Home'||e.key==='End'){
  e.preventDefault();buttons[e.key==='Home'?0:buttons.length-1]?.focus();
 }
});
if(!/Mac|iPhone|iPad/.test(navigator.platform||'')){
 for(const kbd of $('edit-menu').querySelectorAll('kbd'))kbd.textContent=kbd.textContent.replace('⌘','Ctrl+');
}
window.addEventListener('resize',()=>{cancelTouchEdit();hideEditMenu();});
// A lightweight Google Docs-style selection strip. The actual editing,
// clipboard, and deletion paths stay the same validated document commands.
function selectedEmbeddedObject(){
 const items=selectedItems();
 return items.length===1 && items[0]?.type!=='word' ? items[0] : null;
}
function selectedWholeWords(){
 const items=selectedItems();
 return items.length&&items.every(item=>item.type==='word')?items:[];
}
function updateSemanticLinkActions(){
 const local=currentLocalRegister();
 const words=local?localSelectedWords(local):selectedWholeWords();
 const relations=(local||doc)?.relations||[];
 const ids=new Set(words.map(w=>w.id));
 const linked=relations.filter(r=>ids.has(r.source_id));
 const canLink=words.length>0&&!linked.length;
 for(const id of ['link-selection','word-action-link'])$(id).disabled=!canLink;
 $('unlink-selection').disabled=!linked.length;
 $('word-action-unlink').hidden=!linked.length;
 $('word-action-link').hidden=Boolean(linked.length);
}
function visualLinkScope(mode){
 if(!mode||doc?.id!==mode.id||doc.revision!==mode.revision)return null;
 const local=currentLocalRegister();
 if(mode.path.length)return local&&JSON.stringify(localPath)===JSON.stringify(mode.path)?local:null;
 return local?null:doc;
}
function refreshVisualLinkTargets(){
 const mode=pendingLinkPick,scope=visualLinkScope(mode);
 const ids=new Set((scope?.items||[]).filter(item=>
  ['clipart','image','register'].includes(item.type)&&!mode.sources.includes(item.id)).map(item=>item.id));
 const key=JSON.stringify(mode?.path||[]);
 for(const node of $('pages').querySelectorAll('[data-id],[data-register-path]')){
  const local=Boolean(mode?.path.length);
  const id=local?(node.dataset.registerPath===key?node.dataset.childId:null):node.dataset.id;
  const eligible=Boolean(scope&&id&&ids.has(id));
  let distant=false;
  if(eligible&&!mode.text){
   const a=linkNode(mode.path,mode.sources[0])?.getBoundingClientRect(),b=node.getBoundingClientRect();
   const x=a&&b.width?(a.left-b.left)/b.width:Infinity,y=a&&b.height?(a.top-b.top)/b.height:Infinity;
   distant=x< -2||x>3||y< -2||y>3;
  }
  node.classList.toggle('visual-link-target',eligible);
  node.classList.toggle('link-target-too-far',eligible&&distant);
  if(eligible)node.title=distant?'Move the source closer before linking':'Choose as link target';
 }
}
function cancelSemanticLinkPick(){
 pendingLinkPick=null;
 $('pages').classList.remove('choosing-link-target','committing-link-target');
 for(const node of $('pages').querySelectorAll('.visual-link-target')){
  node.classList.remove('visual-link-target','link-target-too-far');node.removeAttribute('title');
 }
 drawSelectionHandles();updateObjectQuickActions();scheduleLinkHandle();
}
function beginVisualLinkPick(sources,path=[],retarget=false){
 const scope=path.length?currentLocalRegister():doc;
 if(!doc||!scope||!sources.length)return;
 const existing=(scope.relations||[]).filter(r=>sources.some(w=>w.id===r.source_id));
 if(retarget?existing.length!==sources.length:existing.length>0)return;
 const text=sources.every(w=>w.type==='word');
 if(!text&&(sources.length!==1||!['clipart','image','register'].includes(sources[0].type)))return;
 hideEditMenu();closePanels();
 pendingLinkPick={id:doc.id,revision:doc.revision,path:path.slice(),sources:sources.map(w=>w.id),text,retarget};
 $('pages').classList.add('choosing-link-target');
 refreshVisualLinkTargets();drawSelectionHandles();updateObjectQuickActions();scheduleLinkHandle();
 status(text?'Choose an image, artwork or register; Adjust will place the text. Escape cancels':
  'Choose a nearby image, artwork or register. Gray targets are too far away; move the source closer first. Escape cancels');
}
function beginSemanticLinkPick(){
 const local=currentLocalRegister();
 if(local)beginVisualLinkPick(localSelectedWords(local),localPath);
 else beginVisualLinkPick(selectedWholeWords());
}
$('local-link-pick').onclick=()=>{
 const scope=currentLocalRegister();
 if(scope)beginVisualLinkPick(localLinkSources(scope),localPath);
};
$('graphic-link-pick').onclick=()=>{
 if(!currentLocalRegister())beginVisualLinkPick(selectedItems());
};
async function unlinkSelectedText(){
 const local=currentLocalRegister();
 const ids=new Set((local?localSelectedWords(local):selectedWholeWords()).map(w=>w.id));
 if(!doc||!ids.size)return;
 const id=doc.id,revision=doc.revision,old=(local||doc).relations||[];
 const relations=old.filter(r=>!ids.has(r.source_id));
 hideEditMenu();
 if(relations.length===old.length)return;
 const command={op:'set_document',relations};
 if(await (local?editLocal(command):apply(command,()=>doc?.id===id&&doc.revision===revision)))
  status('Text links removed');
}
$('link-selection').onclick=beginSemanticLinkPick;
$('word-action-link').onclick=beginSemanticLinkPick;
$('unlink-selection').onclick=unlinkSelectedText;
$('word-action-unlink').onclick=unlinkSelectedText;
// Consume target taps before art drag/selection handlers can change the range.
document.addEventListener('pointerdown',e=>{
 if(!pendingLinkPick)return;
 if(pendingLinkPick.committing){if(e.target.closest('#pages'))e.stopPropagation();return;}
 if(e.target.closest('#pages')){e.stopPropagation();return;}
 cancelSemanticLinkPick();
},true);
document.addEventListener('click',async e=>{
 const mode=pendingLinkPick;
 if(!mode||!e.target.closest('#pages'))return;
 e.preventDefault();e.stopImmediatePropagation();
 visualPickClickUntil=performance.now()+500;
 if(mode.committing)return;
 const valid=()=>pendingLinkPick===mode&&Boolean(visualLinkScope(mode));
 const scope=visualLinkScope(mode);
 if(!scope){cancelSemanticLinkPick();status('Document changed; select Link again',true);return;}
 const key=JSON.stringify(mode.path);
 let node=e.target,target=null;
 while(node&&node!==$('pages')){
  const id=mode.path.length?(node.dataset?.registerPath===key?node.dataset.childId:null):node.dataset?.id;
  const item=id&&scope.items.find(w=>w.id===id);
  if(item&&['clipart','image','register'].includes(item.type)){target=item;break;}
  node=node.parentElement;
 }
 // Register descendants are intentionally pointer-transparent in normal
 // editing. Resolve a local target against the exact current scope and
 // canonical painted rectangles when the outer register receives the tap.
 if(!target&&mode.path.length){
  const outer=linkNode([],mode.path[0]);
  const parent=linkNode(mode.path.slice(0,-1),mode.path.at(-1));
  const contains=(node)=>{
   const b=node?.getBoundingClientRect();
   return b&&e.clientX>=b.left&&e.clientX<=b.right&&e.clientY>=b.top&&e.clientY<=b.bottom;
  };
  if(outer?.contains(e.target)&&contains(parent)){
   const hits=[...parent.querySelectorAll('[data-register-path]')].filter(n=>
    n.dataset.registerPath===key&&contains(n));
   for(const n of hits.reverse()){
    const item=scope.items.find(w=>w.id===n.dataset.childId);
    if(item&&['clipart','image','register'].includes(item.type)&&!mode.sources.includes(item.id)){
     target=item;break;
    }
   }
  }
 }
 if(!target||mode.sources.includes(target.id)){
  status('Choose another image, artwork or register in this scope',true);return;
 }
 const old=new Map((scope.relations||[]).filter(r=>mode.sources.includes(r.source_id)).map(r=>[r.source_id,r]));
 if(mode.retarget&&mode.sources.every(id=>old.get(id)?.target_id===target.id)){
  cancelSemanticLinkPick();status('Relationship target unchanged');return;
 }
 let links;
 if(mode.text){
  links=mode.sources.map(source_id=>old.get(source_id)?.target_id===target.id?old.get(source_id):
    ({source_id,target_id:target.id,kind:old.get(source_id)?.kind||'label',anchor:{x:.5,y:0},pending:true,...(mode.sources.length>1?{flow:true}:{})}));
 }else{
  const source=linkNode(mode.path,mode.sources[0]);
  const owner=linkNode(mode.path,target.id);
  const a=source?.getBoundingClientRect(),b=owner?.getBoundingClientRect();
  if(!a||!b?.width||!b.height){status('Bring both elements into view',true);return;}
  const x=(a.left-b.left)/b.width,y=(a.top-b.top)/b.height;
  if(x< -2||x>3||y< -2||y>3){status('Move the source closer to the target before linking',true);return;}
  links=[{source_id:mode.sources[0],target_id:target.id,kind:old.get(mode.sources[0])?.kind||'attached',anchor:{x,y}}];
 }
 mode.committing=true;
 $('pages').classList.add('committing-link-target');
 const command={op:'set_document',relations:mode.retarget?
  (scope.relations||[]).map(r=>links.find(link=>link.source_id===r.source_id)||r):[...(scope.relations||[]),...links]};
 const action=mode.path.length?{op:'edit_register',id:mode.path[0],path:mode.path,command}:command;
 const committed=await apply(action,valid);
 if(pendingLinkPick===mode){
  if(committed){
   cancelSemanticLinkPick();updateFormatState();
   status(mode.text?'Text linked; choose Adjust to apply the composition':'Composition link saved');
  }else if(visualLinkScope(mode)){
   mode.committing=false;$('pages').classList.remove('committing-link-target');
   refreshVisualLinkTargets();
  }else cancelSemanticLinkPick();
 }
},true);
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&pendingLinkPick){
  e.preventDefault();e.stopImmediatePropagation();
  if(!pendingLinkPick.committing){cancelSemanticLinkPick();status('Link canceled');}
 }
},true);
function showAdjustment(answer){
 const scopes=answer.adjustment_report;
 const count=key=>scopes.reduce((sum,scope)=>sum+scope[key].length,0);
 const figures=count('figures'),links=count('links'),followers=count('followers');
 const changed=scopes.filter(s=>s.links.length||s.figures.length||s.followers.length);
 const lines=[];
 if(figures)lines.push('Figures adjusted ('+figures+').');
 if(followers)lines.push('Attachments resized ('+followers+').');
 if(links)lines.push('Linked text adjusted ('+links+').');
 if(!answer.change)lines.push('No linked text needs adjustment. Figure sizes are unchanged.');
 if(count('unavailable'))lines.push('Kept original size for unmeasured artwork ('+count('unavailable')+').');
 if(count('fixed'))lines.push('Kept fixed size ('+count('fixed')+').');
 if(changed.some(s=>s.path.length)){
  for(const scope of changed){
   let parent=doc;
   const location=scope.path.map(id=>{
    const levels=parent.items.filter(item=>item.type==='register');
    const index=levels.findIndex(item=>item.id===id);
    parent=levels[index];
    return index+1;
   });
   const counts=[['figures','figure'],['links','link'],['followers','attachment']]
    .filter(([key])=>scope[key].length)
    .map(([key,label])=>scope[key].length+' '+label+(scope[key].length===1?'':'s'));
   lines.push((location.length?'Level '+location.join('.'):'Document')+' — '+counts.join(', ')+'.');
  }
 }
 $('composition-result').textContent=lines.join(' ');
 status(lines[0]);
}
$('adjust-document').onclick=async()=>{
 if(!doc||insertDraft)return;
 const id=doc.id,revision=doc.revision,button=$('adjust-document');
 const result=$('composition-result');
 result.textContent='';
 button.disabled=true;
 try{
  await apply({op:'adjust_document',flow_ranges:true},
    ()=>doc?.id===id&&doc.revision===revision);
 }finally{button.disabled=false;}
};
function updateObjectQuickActions(){
 scheduleLinkHandle();
 const available=!!doc&&!editorScreen.hidden&&!insertDraft&&!activePanel&&!currentLocalRegister()&&
  !pendingLinkPick&&!linkPlacement&&$('edit-menu').hidden;
 const selected=available?selectedEmbeddedObject():null;
 const words=available&&!editingId?selectedWholeWords():[];
 $('object-quick-actions').hidden=!selected;
 $('word-quick-actions').hidden=!words.length;
 if(selected){
  const label={clipart:'illustration',image:'image',table:'table',
   cartouche:'cartouche',register:'register'}[selected.type]||'object';
  $('object-action-edit').setAttribute('aria-label','Edit selected '+label);
 }
 updateSemanticLinkActions();
 if(words.length){
  $('word-action-edit').hidden=words.length!==1;
  $('word-action-black').setAttribute('aria-pressed',
   String(words.every(word=>word.color==='#192433')));
  $('word-action-red').setAttribute('aria-pressed',
   String(words.every(word=>word.color==='#ac2533')));
 }
}
$('object-action-edit').onclick=()=>{
 const selected=selectedEmbeddedObject();
 if(selected?.type==='cartouche'){rootNestedWrite=true;openNestedKeyboard(nestedWordId);return;}
 if(selected?.type==='table'){const cell=selectedTableCell;selectTableCell(selected.id,cell?.row||0,cell?.column||0,nestedWordId);return;}
 if(selected&&(doc.relations||[]).some(r=>r.source_id===selected.id||r.target_id===selected.id)&&selected.type!=='register'){
  if(activePanel!=='format')switchPanel('format');
 }else if(selected?.type==='register'){
  if(activePanel!=='format')switchPanel('format');
  $('register-edit-content').closest('details').open=true;
  $('register-edit-content').click();
 }else if(selected&&!insertDraft)void beginInsertSheet(selected.type,selected.id);
};
$('object-action-copy').onclick=async()=>{
 if(selectedEmbeddedObject()&&!insertDraft){rootNestedWrite=false;nestedWordId=null;await copySelection();}
};
$('object-action-delete').onclick=async()=>{
 if(selectedEmbeddedObject()&&!insertDraft){rootNestedWrite=false;nestedWordId=null;await deleteSelection();}
};
$('word-action-edit').onclick=()=>{
 const words=selectedWholeWords();
 if(words.length===1&&!insertDraft)openWord(words[0].id);
};
$('word-action-black').onclick=()=>{
 if(selectedWholeWords().length&&!insertDraft)void styleSelected({color:'#192433'});
};
$('word-action-red').onclick=()=>{
 if(selectedWholeWords().length&&!insertDraft)void styleSelected({color:'#ac2533'});
};
$('word-action-copy').onclick=async()=>{
 if(selectedWholeWords().length&&!insertDraft)await copySelection();
};
$('word-action-delete').onclick=async()=>{
 if(selectedWholeWords().length&&!insertDraft)await deleteSelection();
};
function updateSelection(){
 const range=selectedRange();
 for(const el of $('pages').querySelectorAll('.selectable-item')){
  const index=Number(el.dataset.index);
  const active=!!range&&index>=range.start&&index<range.end;
  el.classList.toggle('selected',active);
  el.classList.toggle('in-range',active);
 }
 drawInsertionCaret();drawSelectionHandles();updateFormatState();
 updateObjectQuickActions();
}
function openWord(id){const target=objectById(id);if(!target||target.type!=='word')return;resetLocalEditor();
 const draft=[...openingInk].reverse().find(item=>item.edge==='replace'&&item.anchor===id&&item.revision===null);
 if(draft)typingRun=null;
 selectionAnchorId=id;selectionFocusId=id;selectedId=id;editingId=id;buffer=(draft||target).signs.slice();drawKeys();renderComposer();updateSelection();if(activePanel!=='keyboard')switchPanel('keyboard');}
// Glyphs change VISUAL facing only; logical input and codes never change.
function keyboardWritingDirection(){
 if(titleEntry)return 'rtl';
 // Edit an existing caption in its projected local direction; a new word
 // uses the current register or document direction. Logical signs never flip.
 const local=currentLocalRegister();
 const id=local&&localWordEdit?localSelectedId:editingId;
 if(id){
  const host=linkNode(local?localPath:[],id);
  const direction=host?.querySelector('.hieroglyph-direction-layer')?.dataset.writingDirection;
  if(direction==='rtl'||direction==='ltr')return direction;
 }
 return local?.direction||doc?.direction||'ltr';
}
function facingSignNode(sign,kind=''){
 const span=document.createElement('span');span.textContent=sign;
 span.className=kind?kind+' facing-sign':'facing-sign';
 span.setAttribute('dir','ltr');
 if(mirrorSign(keyboardWritingDirection(),sign))span.classList.add('mirrored-sign');
 return span;
}
function facingSequenceNode(signs){
 const sequence=document.createElement('span');sequence.className='facing-sequence';
 sequence.dataset.writingDirection=keyboardWritingDirection();
 for(const glyph of signs)sequence.append(facingSignNode(glyph));
 return sequence;
}

let keyboardColumns=0;
installStripNavigation($('keys'),()=>keyboardColumns);
installStripNavigation($('numbers'));
installStripNavigation($('suggestions'));
{
 const strip=$('suggestions'),prev=$('suggest-previous'),next=$('suggest-next');
 function refreshPages(){
  const show=strip.childElementCount>1&&strip.clientWidth>0&&strip.scrollWidth>strip.clientWidth+1;
  prev.hidden=next.hidden=!show;
  const total=strip.childElementCount;
  prev.title='Previous suggestions · '+total+' choices';
  next.title='Next suggestions · '+total+' choices';
  prev.disabled=strip.scrollLeft<1;
  next.disabled=strip.scrollLeft+strip.clientWidth>=strip.scrollWidth-1;
 }
 const schedule=()=>requestAnimationFrame(refreshPages);
 for(const [button,delta] of [[prev,-1],[next,1]])button.onclick=()=>{
  strip.scrollBy({left:delta*Math.max(40,strip.clientWidth-24),behavior:'instant'});
  refreshPages();
 };
 strip.addEventListener('scroll',schedule,{passive:true});
 new ResizeObserver(schedule).observe(strip);
 new MutationObserver(schedule).observe(strip,{childList:true});
}
installStripNavigation($('keyboard-panel').querySelector('.keyboard-tabs'));
function columnCount(){
 const w=Math.min(window.innerWidth,document.documentElement.clientWidth);
 return w<360?6:w<600?7:w<850?10:w<1180?13:14;
}

// A private, device-local shelf. Only glyphs are stored, never input strings.
const shelfKey='mdwnfr-sign-shelf-v1';
const availableSigns=new Set([...Object.values(glyphGroups).flat().map(s=>s.glyph),...numerals.map(n=>n.sign)]);
let favorites=[],recent=[];
try{
 const saved=JSON.parse(localStorage.getItem(shelfKey));
 const clean=values=>Array.isArray(values)?[...new Set(values.filter(s=>availableSigns.has(s)))]:[];
 favorites=clean(saved?.favorites);recent=clean(saved?.recent).slice(0,24);
}catch{/* A blocked store still allows temporary shortcuts. */}
function saveShelf(){
 try{localStorage.setItem(shelfKey,JSON.stringify({favorites,recent}));}catch{/* Session only. */}
}
function drawShelf(){
 const shelf=$('sign-shelf');shelf.replaceChildren();
 for(const [title,signs] of [['Favorites',favorites],['Recent',recent]]){
  const heading=document.createElement('strong');heading.textContent=title;shelf.append(heading);
  for(const sign of signs){
   const button=document.createElement('button');button.type='button';
   button.append(facingSignNode(sign));button.setAttribute('aria-label',sign);
   bindSign(button,sign,typeSign);shelf.append(button);
  }
  if(!signs.length){
   const hint=document.createElement('span');
   hint.textContent=title==='Favorites'?'Hold a sign to add it here.':'No recent signs';
   shelf.append(hint);
  }
 }
}
function showShelf(open){
 $('sign-shelf').hidden=!open;$('keys').hidden=open;
 $('shelf-toggle').setAttribute('aria-pressed',String(open));
 if(open)drawShelf();
}
$('shelf-toggle').onclick=()=>showShelf($('sign-shelf').hidden);
$('dismiss-keys').onclick=()=>{
 if(titleEntry)$('keyboard-panel').hidden=true;
 else closePanels();
};
let previewSign=null;
function previewKey(sign){
 previewSign=sign;
 $('favorite-sign').setAttribute('aria-pressed',String(favorites.includes(sign)));
 $('large-sign').replaceChildren(facingSignNode(sign));
 $('favorite-sign').textContent=favorites.includes(sign)?'★ Remove favorite':'☆ Add favorite';
 $('sign-preview').hidden=false;
}
function hideKeyPreview(){$('sign-preview').hidden=true;previewSign=null;}
$('close-preview').onclick=hideKeyPreview;
$('favorite-sign').onclick=()=>{
 if(!previewSign)return;
 favorites=favorites.includes(previewSign)?favorites.filter(s=>s!==previewSign):[previewSign,...favorites];
 saveShelf();hideKeyPreview();if(!$('sign-shelf').hidden)drawShelf();
};
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&previewSign){e.preventDefault();e.stopImmediatePropagation();hideKeyPreview();}
},true);
function bindSign(key,sign,accept){
 let timer,held=false;
 const stop=()=>clearTimeout(timer);
 key.onpointerdown=e=>{
  if(!e.isPrimary||e.button!==0)return;
  held=false;stop();
  timer=setTimeout(()=>{held=true;previewKey(sign);},480);
 };
 key.onpointerleave=key.onpointerup=key.onpointercancel=stop;
 key.oncontextmenu=e=>{e.preventDefault();stop();held=true;previewKey(sign);};
 key.onclick=e=>{
  if(held&&e.detail){held=false;return;}
  if(e.shiftKey){previewKey(sign);return;}
  accept(sign);
 };
}
function drawKeys(){
 showShelf(false);hideKeyPreview();
 const columns=columnCount();keyboardColumns=columns;
 const keys=$('keys');keys.style.setProperty('--columns',String(columns));
 glyphKeyRows(keys,activeGroup,columns,sign=>typeSign(sign));
 numeralKeyRow($('numbers'),sign=>typeSign(sign));
 for(const tab of document.querySelectorAll('.tab')){
  const active=tab.dataset.tab===activeGroup;
  tab.tabIndex=active?0:-1;
  tab.classList.toggle('active',active);
  tab.setAttribute('aria-pressed',String(active));
 }
 keys.scrollTop=0;
}
window.addEventListener('resize',()=>{
 if((editorScreen.hidden&&!titleEntry)||!keyboardColumns)return;
 if(columnCount()!==keyboardColumns){
  const strip=$('keys'),first=strip.querySelector('button');
  const step=first?.parentElement.nextElementSibling?.offsetTop-first?.parentElement.offsetTop;
  const start=step?Math.floor(strip.scrollTop/step)*keyboardColumns:0;
  const focused=document.activeElement;
  const index=strip.contains(focused)||$('numbers').contains(focused)?focused.getAttribute('aria-label'):null;
  drawKeys();
  const button=strip.querySelectorAll('button')[start];
  if(button)strip.scrollTop=button.parentElement.offsetTop-strip.firstElementChild.offsetTop;
  if(index){
   const target=$('keyboard-panel').querySelector('button[aria-label="'+CSS.escape(index)+'"]');
   target?.focus({preventScroll:true});target?.scrollIntoView({block:'nearest',inline:'nearest'});
  }
 }
 if(activePanel==='keyboard')requestAnimationFrame(keepWritingTargetVisible);
});

function typeSign(sign){
 recent=[sign,...recent.filter(s=>s!==sign)].slice(0,24);saveShelf();
 if(titleEntry){titleEntry.replace(sign);return;}
 buffer.push(sign);renderSpelling();
}
let predVersion=0,predicting=false,latestPrediction=null;
// Prediction requests are handled by the headless keyboard worker.
$('word-suggestions-toggle').onclick=()=>{
 wordSuggestionsEnabled=!wordSuggestionsEnabled;
 try{localStorage.setItem(SUGGESTIONS_PREF,wordSuggestionsEnabled?'on':'off');}catch{}
 renderComposer();
};
function renderComposer(){
 if(titleEntry){renderSpelling();return;}
 refreshNestedActions();
 const table=selectedTable();
 const local=currentLocalRegister(),nested=local?.items.find(i=>i.id===localSelectedId);
 const context=local&&localNestedWrite&&nested?.type==='table'&&localCell?.id===nested.id
  ? `Compose local table cell ${String.fromCharCode(65+localCell.column)}${localCell.row+1}`
  : local&&localNestedWrite&&nested?.type==='cartouche'?'Compose local cartouche word'
  : table&&selectedTableCell?.tableId===table.id
  ? `Compose table cell ${String.fromCharCode(65+selectedTableCell.column)}${selectedTableCell.row+1}`
  : local?(localWordEdit?'Edit local word':'Compose local word')
  : selectedRegister()?'Compose register word'
  : selectedCartoucheObject()?'Compose cartouche word'
  : editingId?'Edit selected word':'Compose a word';
 const strip=$('suggestions');
 strip.setAttribute('aria-label',context+' — choose a spelling to insert');
 const toggle=$('word-suggestions-toggle');
 toggle.setAttribute('aria-pressed',String(wordSuggestionsEnabled));
 $('word-suggestions-state').textContent=wordSuggestionsEnabled?'On':'Locked';
 toggle.setAttribute('aria-label',wordSuggestionsEnabled?'Word suggestions. Lock to your spelling':'Word suggestions locked to your spelling. Unlock suggestions');
 $('backspace').title='Erase one pending sign. Select document text to delete it.';
 updateEditingContext();
 renderSpelling();
}
// A sign changes the draft only. Leave table selection, the canvas and the
// editing controls alone until the writing position actually changes.
function renderSpelling(){
 const strip=$('suggestions');
 const spelling=titleEntry?Array.from(titleEntry.word()):buffer.slice();
 $('backspace').disabled=titleEntry?!titleEntry.canErase():!spelling.length;
 if(titleEntry){
  strip.setAttribute('aria-label','Choose spelling');
  $('word-suggestions-toggle').setAttribute('aria-pressed',String(wordSuggestionsEnabled));
  $('word-suggestions-toggle').setAttribute('aria-label',wordSuggestionsEnabled?'Lock spelling':'Enable suggestions');
 }else $('save-personal-word').disabled=!personalSpelling();
 $('keyboard-help').textContent=personalEditingValue?
  'Edit the spelling with the signs below, then choose a candidate to save it to My Words. Escape cancels.':
  wordSuggestionsEnabled?'Tap a spelling to insert. Swipe for more.':'Locked to your spelling. Tap it to insert.';
 $('word-suggestions-toggle').title=wordSuggestionsEnabled?'Lock suggestions to your spelling':'Unlock dictionary suggestions';
 // The exact spelling is the only draft display and is always first.
 // Prediction never commits a word to the document.
 showSuggestions(spelling.length?[{signs:spelling,source:'user',direct:!wordSuggestionsEnabled}]:[]);
 strip.setAttribute('aria-busy',String(Boolean(spelling.length&&wordSuggestionsEnabled)));
 const current=++predVersion;latestPrediction=null;
 if(!spelling.length||!wordSuggestionsEnabled)return;
 // All bounded API results share the same horizontal candidate strip.
 const names=nameSuggestions(spelling);
 for(const candidate of names)strip.append(suggestionButton(candidate));
 // Bound prediction work while the keyboard loads or a long prefix changes.
 latestPrediction={current,names,spelling};
 void predictLatest();
}
async function predictLatest(){
 if(predicting||!latestPrediction)return;
 const {current,names,spelling}=latestPrediction,strip=$('suggestions');
 latestPrediction=null;
 if(current!==predVersion)return;
 predicting=true;
 try{
  const answer=await keyboardSuggest(spelling,0,80);
  if(current!==predVersion||!wordSuggestionsEnabled)return;
  strip.setAttribute('aria-busy','false');
  for(const candidate of answer.suggestions)
   if(candidate.source!=='user'&&!names.some(n=>n.signs.join('')===candidate.signs.join('')))strip.append(suggestionButton(candidate));
  const available=strip.childElementCount-1;
  $('word-suggestions-toggle').title=available?available+' other spellings. Lock to your spelling':'No other spellings found';
  $('keyboard-help').textContent=available?'Your spelling and '+available+' alternatives. Swipe or page to browse.':'No other spellings found. Tap your spelling to insert.';
 }catch(e){
  if(current!==predVersion)return;
  strip.setAttribute('aria-busy','false');
  status('Prediction: '+e.message,true);
 }finally{
  predicting=false;
  if(latestPrediction)void predictLatest();
 }
}
function suggestionButton(candidate){
 const button=document.createElement('button');button.type='button';button.append(facingSequenceNode(candidate.signs));
 button.tabIndex=candidate.source==='user'?0:-1;
 if(candidate.source==='user')button.classList.add('user-choice');
 if(candidate.source==='name')button.classList.add('royal-choice');
 if(candidate.source==='personal')button.classList.add('personal-choice');
  if(candidate.source_tier==='ramses_corpus')button.classList.add('ramses-choice');
 if(candidate.source_tier==='unlinked_attestation')button.classList.add('unlinked-choice');
 const rtc=candidate.source_tier==='ramses_corpus';
 
 const provenance=candidate.source==='name'?candidate.name+' — ':candidate.source==='user'?'Use own spelling ':
  candidate.source==='personal'?'Use personal spelling ':
  rtc?'Use Ramses corpus word-model sequence (unlinked) ':
  candidate.source_tier==='unlinked_attestation'?'Use attested spelling ':
  candidate.source_tier==='lemma_linked'?'Use verified dictionary spelling ':'Use unverified spelling ';
 button.setAttribute('aria-label',provenance+candidate.signs.join(''));
 button.title=provenance.trim();
 // Dictionary candidates show the spelling alone; lexical IDs remain in
 // the candidate data and are saved unchanged by commit(candidate).
 if(candidate.source==='user'||candidate.source==='personal'||candidate.source==='name'){
  const detail=document.createElement('small');detail.className='candidate-detail';
  detail.textContent=candidate.source==='name'?candidate.name:candidate.source==='user'?'Your spelling':'My Words';
  button.append(detail);
 }
 button.onclick=()=>{
  if(!button.isConnected)return;
  if(titleEntry)titleEntry.choose(candidate.signs);
  else commit(candidate);
 };
 return button;
}
function showSuggestions(candidates){
 const wrap=$('suggestions');wrap.replaceChildren();wrap.scrollLeft=0;
 if(!candidates.length)return;
 for(const c of candidates)wrap.append(suggestionButton(c));
}
$('manage-personal-words').onclick=()=>{
 const target=$('personal-words-list');target.hidden=!target.hidden;
 if(!target.hidden)renderPersonalWords();
};
function renderPersonalWords(){
 const target=$('personal-words-list');target.replaceChildren();
 if(!writingProfile.personal_entries.length){target.textContent='No saved personal words.';return;}
 for(const entry of writingProfile.personal_entries){
  const row=document.createElement('div');row.className='personal-item';
  const spelling=document.createElement('span');spelling.textContent=entry.signs;
  const editButton=document.createElement('button');editButton.type='button';editButton.textContent='Edit';
  editButton.setAttribute('aria-label','Edit personal word '+entry.signs);
  editButton.onclick=async()=>{
   personalEditingValue=entry.signs;buffer=Array.from(entry.signs);
   switchPanel('keyboard');renderComposer();
  };
  const removeButton=document.createElement('button');removeButton.type='button';removeButton.textContent='Delete';
  removeButton.setAttribute('aria-label','Remove personal word '+entry.signs);
  removeButton.onclick=async()=>{
   const choice=await modal({title:'Remove personal spelling?',
    description:'Remove this spelling from My Words on this device? Document text is kept. This dictionary removal has no Undo.',
    action:'Remove spelling',destructive:true});
   if(!choice.confirmed)return;
   try{await queueProfileChange({op:'delete-word',spelling:entry.signs});renderPersonalWords();renderComposer();}
   catch(e){status('My Words: '+e.message,true);}
  };
  row.append(spelling,editButton,removeButton);target.append(row);
 }
}
function personalSpelling(){
 if(buffer.length)return buffer.join('');
 const words=editableStyleWords();
 return words.length===1?words[0].signs.join(''):'';
}
async function savePersonalSpelling(value){
 if(!value)return;
 const previous=personalEditingValue;
 if(!previous&&writingProfile.personal_entries.some(entry=>entry.signs===value)){
  status('This spelling is already in My Words');return;
 }
 try{await queueProfileChange(previous?{op:'replace-word',previous,spelling:value}:{op:'add-word',spelling:value});}
 catch(e){status('Personal word not saved: '+e.message,true);return;}
 personalEditingValue=null;
 status(previous?'Personal spelling updated':'Saved to My Words');
 if(!$('personal-words-list').hidden)renderPersonalWords();
 renderComposer();
 if(previous){buffer=[];renderComposer();switchPanel('format');$('personal-words-list').hidden=false;renderPersonalWords();}
}
$('save-personal-word').onclick=()=>savePersonalSpelling(personalSpelling());
document.addEventListener('keydown',event=>{
 if(event.key==='Escape'&&personalEditingValue){
  personalEditingValue=null;buffer=[];renderComposer();status('Personal spelling edit canceled');
 }
});
// A sequence of submissions shares an insertion point, never a mutable draft.
// A click elsewhere detaches the visual caret without redirecting pending words.
let typingRun=null,pendingWords=0,typingFailed=false;
function writingPosition(){
 return JSON.stringify([doc?.id,selectionAnchorId,selectionFocusId,caretIndex,editingId,
  localPath,localSelectedId,localRangeAnchor,localRangeFocus,localCaret,localWordEdit,
  localNestedWrite,rootNestedWrite,localCell?.cellId,selectedTableCell?.cellId,
  nestedWordId,nestedRangeEnd,nestedCaret,personalEditingValue]);
}
function startTypingRun(position){
 const target=activeNestedTarget(),local=currentLocalRegister(),path=local?localPath.slice():[];
 if(target?.cell?.mode==='formula'){status('Clear the formula to write text in this cell',true);return null;}
 const register=!local&&selectedRegister();
 const replace=local?(localWordEdit?localSelectedId:null):editingId;
 const command=target?nestedWordsAction(target,[])
  :register?{op:'append_register_word',id:register.id}
  :replace?{op:'replace_signs',id:replace}
  :{op:'insert_word',index:local?(localCaret??localEditRange(local)?.end??local.items.length):caretIndex};
 // A return to the same surface may happen before its earlier edits land.
 // Resolve end-of-surface insertions against the current canonical length.
 const append=target?!command.selected_ids.length&&command.index===target.words.length
  :command.op==='insert_word'&&command.index===(local||doc).items.length;
 return {position,path,command,append,documentId:doc.id,pending:0,unsaved:[]};
}
function typingScope(run){
 let scope=doc;
 for(const id of run.path){
  scope=scope===doc?objectById(id):scope?.items.find(item=>item.id===id);
  if(scope?.type!=='register')return null;
 }
 return scope;
}
function typingCommand(run,candidate){
 if(run.unsaved.length||doc.id!==run.documentId)return null;
 const scope=typingScope(run);
 if(!scope)throw Error('The writing level is no longer available');
 if(run.append){
  const cmd=run.command;
  if(cmd.words){
   const owner=run.path.length?scope.items.find(i=>i.id===cmd.id):objectById(cmd.id);
   const cell=cmd.cell_id?owner?.rows?.[cmd.row]?.[cmd.column]:null;
   if(!owner||(cmd.cell_id&&cell?.id!==cmd.cell_id))throw Error('Writing target changed');
   cmd.index=(cell||owner).items.length;
  }else cmd.index=scope.items.length;
 }
 const word={signs:candidate.signs,lexicon_ref:candidate.lexicon_ref||null};
 const command=run.command.words?{...run.command,words:[word]}:{...run.command,...word};
 run.size=scope.items.length;
 if(command.op==='replace_signs')run.replaceIndex=run.path.length
  ?scope.items.findIndex(item=>item.id===command.id):logicalIndexById.get(command.id);
 return run.path.length?{op:'edit_register',id:run.path[0],path:run.path,command}:command;
}
function advanceTyping(run,{change}){
 const command=run.command,local=run.path.length>0;
 const focused=typingRun===run&&run.position===writingPosition();
 const scope=typingScope(run);
 if(!scope)return;
 if(command.words){
  run.command={...command,index:command.index+1,word_id:null,selected_ids:[]};
  if(focused)clearNestedRange(run.command.index,true);
 }else if(command.op!=='append_register_word'){
  // Recognition can collapse multiple words into a single cartouche.
  const after=!local&&change.kind==='splice'?change.index+change.objects.length
   :(command.op==='insert_word'?command.index:run.replaceIndex+1)+scope.items.length-run.size;
  run.command={op:'insert_word',index:after};
  if(focused){
   if(local){
    localSelectedId=localRangeAnchor=localRangeFocus=null;
    resetLocalCaret(after);
   }
   else{
    if(command.op!=='replace_signs'||change.kind==='splice')clearSelection();
    caretIndex=after;editingId=null;
   }
  }
 }
 if(focused){
  run.position=writingPosition();
  renderComposer();
 }
}
async function commit(candidate){
 if(personalEditingValue){await savePersonalSpelling(candidate?.signs?.join(''));return;}
 if(!doc||!candidate?.signs?.length)return;
 const position=writingPosition();
 if(typingRun?.position!==position)typingRun=startTypingRun(position);
 const run=typingRun;if(!run)return;
 const ink=queueOpeningInk(run,candidate.signs);
 run.pending++;pendingWords++;
 const message=pendingWords===1?'Inserting word…':'Inserting '+pendingWords+' words…';
 status(openingView?candidate.signs.join('')+' · '+message:message);
 buffer=[];renderSpelling();
 const success=await apply(()=>typingCommand(run,candidate),null,answer=>{
  if(ink)ink.revision=answer.revision;
  advanceTyping(run,answer);
  // Preference writes already have their own ordered queue, drained on exit.
  void rememberChoice(candidate);
 });
 if(!success){
  if(ink&&openingInk.delete(ink))drawOpeningInk();
  run.unsaved.push(candidate.signs);
 }
 pendingWords--;
 if(--run.pending)return;
 const focused=typingRun===run&&run.position===writingPosition();
 if(typingRun===run)typingRun=null;
 if(!run.unsaved.length){if(focused)typingFailed=false;return;}
 if(!doc||doc.id!==run.documentId){
  void modal({title:'Document could not open',description:'Copy your pending words before leaving.',
   initialValue:run.unsaved.map(signs=>signs.join('')).join(' '),inputLabel:'Unsaved words',action:'Close'});
  return;
 }
 typingFailed=true;
 if(focused&&!buffer.length&&run.unsaved.length===1){
  buffer=run.unsaved[0].slice();renderComposer();
 }else{
  void modal({title:'Words could not be inserted',description:'Copy these unsaved words before closing.',
   initialValue:run.unsaved.map(signs=>signs.join('')).join(' '),inputLabel:'Unsaved words',action:'Close'});
 }
}
$('backspace').onclick=()=>{if(titleEntry){titleEntry.erase();return;}buffer.pop();renderSpelling();};
for(const tab of document.querySelectorAll('.tab'))tab.onclick=()=>{activeGroup=tab.dataset.tab;drawKeys();if(!titleEntry)requestAnimationFrame(keepWritingTargetVisible);};
$('zoom').onchange=e=>{zoomChoice=e.target.value;repaintCurrentLayout();};
window.addEventListener('resize',()=>{if(!editorScreen.hidden&&zoomChoice.startsWith('fit-'))repaintCurrentLayout();});
$('docname').onclick=async()=>{
 if(!doc||titleEntry)return;
 const id=doc.id;
 closePanels();
 const name=await libraryText(doc.name,true);
 if(!name||doc?.id!==id||doc.name===name)return;
 try{
  await checkName(name,id);
  if(doc?.id===id&&await apply({op:'set_document',name})&&doc)document.title='MdwNfr — '+doc.name;
 }catch(error){status(error.message,true);}
};
$('docname').onkeydown=e=>{
 if(e.key==='Enter'||e.key===' '){e.preventDefault();e.currentTarget.click();}
};
$('papyrus-height').onchange=async e=>{
 if(!doc||doc.surface!=='papyrus')return;
 if(!await apply({op:'set_document',papyrus_height_mm:Number(e.target.value)})&&doc)setUiFromDoc();
};
function headingSelection(){
 const local=currentLocalRegister();
 const words=local?localSelectedWords(local):selectedWholeWords();
 return {local,words,profile:(local||doc)?.style_profile};
}
function updateHeadingControl(){
 const {words,profile}=headingSelection(),control=$('heading-role');
 const supported=['middle-kingdom','custom','book-of-dead'].includes(profile?.period);
 const role=!words.length?'none':words.every(w=>(w.heading||'')===(words[0].heading||''))?(words[0].heading||''):'mixed';
 control.replaceChildren(new Option('Normal text',''));
 if(supported)control.add(new Option('Rubric — section heading','rubric'));
 if(profile?.period==='book-of-dead'||role==='spell-heading')control.add(new Option('Spell heading','spell-heading'));
 if(profile?.period==='book-of-dead'||role==='opening-formula')control.add(new Option('Opening formula','opening-formula'));
 if(role==='mixed')control.add(new Option('Mixed selection','mixed'));
 if(role==='none')control.add(new Option('Select text','none'));
 control.value=role;
 control.disabled=!supported||!words.length;
}
$('heading-role').onchange=async e=>{
 const {local,words,profile}=headingSelection(),role=e.target.value;
 if(!doc||!words.length||!profile||role==='mixed')return;
 const id=doc.id,revision=doc.revision,path=local?localPath.slice():[];
 const command={op:'set_styles',styles:words.map(w=>({id:w.id,heading:role||null}))};
 if(!await apply(local?{op:'edit_register',id:path[0],path,command}:command,
     ()=>doc?.id===id&&doc.revision===revision&&JSON.stringify(currentLocalRegister()?localPath:[])===JSON.stringify(path)))updateHeadingControl();
};
function styleSelected(patch){
 const target=activeNestedTarget();
 if(target){
  const words=nestedSelection(target).items;
  if(!words.length)return false;
  const command=nestedWordsAction(target,words.map(word=>({...word,...patch})));
  return target.local?editLocal(command):apply(command);
 }
 const local=currentLocalRegister();
 if(local){
  const words=localSelectedWords(local);
  if(words.length)return editLocal({op:'set_styles',styles:words.map(w=>({id:w.id,...patch}))});
  const owner=local.items.find(i=>i.id===localSelectedId);
  if(!owner)return false;
  const copy=structuredClone(owner);
  if(owner.type==='cartouche'&&copy.items.length){
   copy.items=copy.items.map(word=>({...word,...patch}));
   return editLocal({op:'replace_cartouche',id:owner.id,object:copy});
  }
  if(owner.type==='table'&&localCell?.id===owner.id){
   const cell=copy.rows[localCell.row]?.[localCell.column];
   if(cell?.mode!=='text'||cell.id!==localCell.cellId||!cell.items.length)return false;
   cell.items=cell.items.map(word=>({...word,...patch}));
   return editLocal({op:'replace_table',id:owner.id,object:copy});
  }
  return false;
 }
 const selected=selectedItems();
 const words=selected.filter(item=>item.type==='word');
 if(words.length)return apply({op:'set_styles',styles:words.map(item=>({id:item.id,...patch}))});
 if(selected.length!==1)return false;
 const owner=selected[0],copy=structuredClone(owner);
 if(owner.type==='cartouche'){
  copy.items=copy.items.map(word=>({...word,...patch}));
  return apply({op:'replace_cartouche',id:owner.id,object:copy});
 }
 if(owner.type==='table'&&selectedTableCell?.tableId===owner.id){
  const cell=copy.rows[selectedTableCell.row]?.[selectedTableCell.column];
  if(cell?.mode!=='text'||!cell.items.length)return false;
  cell.items=cell.items.map(word=>({...word,...patch}));
  return apply({op:'replace_table',id:owner.id,object:copy});
 }
 return false;
}
$('color-black').onclick=()=>styleSelected({color:'#192433'});
$('color-red').onclick=()=>styleSelected({color:'#ac2533'});
$('delete').onclick=()=>{hideEditMenu();deleteSelection();};
$('library').onclick=()=>{closePanels();backToLibrary();};
$('empty-new').onclick=$('create-document').onclick=createDocument;
let libraryQuery='';
function setSearch(value){
 libraryQuery=value;
 $('search-clear').hidden=!value;
 $('search-clear').querySelector('span').textContent=value;
 document.querySelector('.library-main').scrollTop=0;
}
async function libraryText(value,rename=false){
 if(titleEntry)return null;
 titleEntry=libraryInput(value,rename,renderSpelling);
 try{
  drawKeys();titleEntry.update();
  return await titleEntry.result;
 }finally{
  titleEntry=null;hideKeyPreview();++predVersion;latestPrediction=null;
  $('suggestions').replaceChildren();
  if(doc){drawKeys();renderComposer();}
 }
}
$('library-search').onclick=async()=>{
 const value=await libraryText(libraryQuery);
 if(value!==null){setSearch(value);libraryPreferencesChanged();}
};
$('search-clear').onclick=()=>{setSearch('');libraryPreferencesChanged();};
fixedViewport();
libraryGestures($('doc-list'));
document.addEventListener('visibilitychange',()=>{if(document.hidden&&doc)flushAutosave().catch(()=>{});});
window.addEventListener('pagehide',()=>{if(doc)flushAutosave().catch(()=>{});});

// All modal completion paths settle the promise; cancel/outside/Escape never mutate the DB.
// Keep keyboard navigation inside the active confirmation or recovery sheet.
document.addEventListener('keydown',e=>{
 if(e.key!=='Tab')return;
 const dialog=document.querySelector('#dialog-backdrop:not(.hidden) .dialog')||
  (!$('library-trash-dialog').hidden?$('library-trash-dialog'):null);
 if(!dialog)return;
 const controls=[...dialog.querySelectorAll('button:enabled,input:enabled')].filter(node=>node.getClientRects().length);
 if(!controls.length){e.preventDefault();return;}
 const first=controls[0],last=controls.at(-1);
 if(!dialog.contains(document.activeElement)||document.activeElement===(e.shiftKey?first:last)){
  e.preventDefault();(e.shiftKey?last:first).focus();
 }
});
function modal({title,description='',action='Continue',initialValue=null,destructive=false,inputLabel='Document name',libraryIcon=null,subject=''}){
 return new Promise(resolve=>{
  const bg=$('dialog-backdrop'),ok=$('dialog-ok'),cancel=$('dialog-cancel'),input=$('dialog-input');
  const previousFocus=document.activeElement;
  $('dialog-title').textContent=title;$('dialog-desc').textContent=description;
  ok.textContent=action;ok.classList.toggle('danger',destructive);
  if(libraryIcon){
   bg.classList.add('library-confirm');
   $('dialog-title').classList.add('visually-hidden');$('dialog-desc').classList.add('visually-hidden');
   const preview=document.createElement('div');preview.className='library-confirm-subject';
   preview.innerHTML=libraryMenuIcons[libraryIcon==='empty'?'warning':'trash'];
   const name=document.createElement('strong');showDocumentName(name,subject);preview.append(name);
   input.before(preview);decorateLibraryAction(ok,libraryIcon,action);decorateLibraryAction(cancel,'cancel','Cancel');
  }
  input.hidden=initialValue===null;input.value=initialValue??'';
  input.setAttribute('aria-label',title==='Paste'?'Paste hieroglyphic text':inputLabel);
  bg.classList.remove('hidden');
  function finish(confirmed){
   if(confirmed&&initialValue!==null&&!input.value.trim()){
    input.setCustomValidity('Document name cannot be empty');input.reportValidity();return;
   }
   input.setCustomValidity('');bg.classList.add('hidden');
   if(libraryIcon){
    bg.classList.remove('library-confirm');bg.querySelector('.library-confirm-subject').remove();
    $('dialog-title').classList.remove('visually-hidden');$('dialog-desc').classList.remove('visually-hidden');
    ok.removeAttribute('aria-label');cancel.removeAttribute('aria-label');cancel.textContent='Cancel';
   }
   ok.removeEventListener('click',yes);cancel.removeEventListener('click',no);
   input.removeEventListener('keydown',keys);bg.removeEventListener('click',outside);
   document.removeEventListener('keydown',escape);
   if(previousFocus?.isConnected)previousFocus.focus();
   resolve({confirmed,value:input.value.trim()});
  }
  const yes=()=>finish(true),no=()=>finish(false);
  const outside=e=>{if(e.target===bg)no();};
  const keys=e=>{if(e.key==='Enter'){e.preventDefault();yes();}};
  const escape=e=>{if(e.key==='Escape'){e.preventDefault();no();}};
  ok.addEventListener('click',yes);cancel.addEventListener('click',no);
  input.addEventListener('keydown',keys);bg.addEventListener('click',outside);
  document.addEventListener('keydown',escape);
  (initialValue!==null?input:cancel).focus();
  if(initialValue!==null)input.select();
 });
}
async function renameDocument(id){
 if(libraryBusy||!ready)return;
 const entry=await load(id);if(!entry){await renderDocList();return;}
 const newName=await libraryText(entry.name,true);
 if(!newName||newName===entry.name)return;
 setLibraryBusy(true);showLibraryError();
 try{
  // Rename through the authoritative Python transaction engine.
  const latest=await load(id);
  if(!latest)throw new Error('Document no longer exists');
  if(latest.revision!==entry.revision)throw new Error('This document changed in another tab. Reopen it before renaming.');
  const result=await rpc('transact',{document:latest,action:{op:'set_document',name:newName,base_revision:latest.revision}});
  await save(result.document,latest.revision);
  await renderDocList();
 }catch(e){showLibraryError('Could not rename document: '+e.message);}
 finally{setLibraryBusy(false);}
}
async function deleteDocument(id){
 if(libraryBusy)return;
 const entry=await load(id);if(!entry){await renderDocList();return;}
 const decision=await modal({title:'Delete document?',description:'Move “'+entry.name+'” to Trash? You can restore it until permanently deleted or site data is cleared.',action:'Delete',destructive:true,libraryIcon:'trash',subject:entry.name});
 if(!decision.confirmed)return;
 setLibraryBusy(true);showLibraryError();
 try{
   await moveToTrash(id,entry.revision);
   await renderDocList();
  }
 catch(e){showLibraryError('Could not delete document: '+e.message);}
 finally{setLibraryBusy(false);}
}
async function sha256Hex(buffer){
 const bytes=new Uint8Array(await crypto.subtle.digest('SHA-256',buffer));
 return Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
}
async function prepareCatalogueArtwork(art){
 const response=await fetch('/artwork/'+art.file);
 if(!response.ok)throw Error('Unable to embed artwork: '+art.id);
 const bytes=await response.arrayBuffer();
 if(bytes.byteLength>8*1024*1024)throw Error('Artwork exceeds embedded image limit');
 const source_sha256=await sha256Hex(bytes);
 if(source_sha256!==art.sha256)throw Error('Artwork integrity mismatch: '+art.id);
 let data_url,pixel_width,pixel_height,sha256;
 if(art.file.endsWith('.png')){
  const view=new DataView(bytes);
  if(bytes.byteLength<24)throw Error('Invalid catalogue PNG');
  pixel_width=view.getUint32(16);pixel_height=view.getUint32(20);
  const blob=new Blob([bytes],{type:'image/png'});
  data_url=await new Promise((resolve,reject)=>{
   const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error('Unable to read artwork'));reader.readAsDataURL(blob);
  });
  sha256=source_sha256;
 }else if(art.file.endsWith('.svg')){
  // Only verified installed SVG is rasterized. Never persist active SVG
  // markup supplied by an imported document.
  const normalized=await prepareImportedImage(new File([bytes],art.file,{type:'image/svg+xml'}),true);
  ({data_url,pixel_width,pixel_height}=normalized);
  const binary=Uint8Array.from(atob(data_url.split(',')[1]),c=>c.charCodeAt(0));
  sha256=await sha256Hex(binary);
 }else throw Error('Unsupported catalogue artwork');
 return {data_url,pixel_width,pixel_height,sha256,source_sha256};
}
function unembeddedArtwork(items,result=new Set()){
 for(const item of items){
  if(item.type==='clipart'&&!item.asset_snapshot)result.add(item.artwork_id);
  else if(item.type==='register'||item.type==='cartouche')unembeddedArtwork(item.items,result);
  else if(item.type==='table')for(const row of item.rows)for(const cell of row)
   if(cell.mode==='text')unembeddedArtwork(cell.items,result);
 }
 return result;
}
async function portableBackup(record){
 const missing=unembeddedArtwork(record.items);
 if(!missing.size)return record;
 await ensureArtworkCatalog();
 const resources=Object.create(null);
 for(const id of missing){
  const art=artworkById.get(id);
  if(!art)throw Error('Missing artwork cannot be embedded: '+id);
  resources[id]=await prepareCatalogueArtwork(art);
 }
 return (await rpc('portable_document',{document:record,resources})).document;
}
const BACKUP_FORMAT='mdwnfr-document';
const BACKUP_MAX_BYTES=120*1024*1024;
async function downloadEditableBackup(record){
 if(!record)throw Error('No document to export');
 const portable=await portableBackup(record);
 const payload=JSON.stringify({format:BACKUP_FORMAT,schema:1,document:portable});
 const blob=new Blob([payload],{type:'application/json'});
 if(blob.size>BACKUP_MAX_BYTES)throw Error('Portable backup exceeds 120 MiB');
 const safeName=Array.from((record.name||'document').replace(/[^\p{L}\p{N}_-]+/gu,'-')).slice(0,60).join('')||'document';
 const url=URL.createObjectURL(blob);
 const anchor=document.createElement('a');anchor.href=url;anchor.download=safeName+'.mdwnfr';
 document.body.append(anchor);anchor.click();anchor.remove();
 setTimeout(()=>URL.revokeObjectURL(url),60000);
}
$('library-import').onclick=()=>$('library-import-file').click();
$('library-import-file').onchange=async event=>{
 const file=event.target.files?.[0];event.target.value='';
 if(!file||!ready||libraryBusy)return;
 setLibraryBusy(true);showLibraryError();
 const abort=new AbortController(),signal=abort.signal;
 $('import-cancel').onclick=()=>abort.abort();
 const progress=value=>{$('import-progress').hidden=false;$('import-status').textContent=value;};
 try{
  if(!/\.(mdwnfr|json|pdf|docx)$/i.test(file.name))throw Error('Unsupported file type');
  let imported,name;
  if(/\.(pdf|docx)$/i.test(file.name)){
   progress(/\.pdf$/i.test(file.name)?'Reading PDF as page images…':'Reading Word text…');
   const {convertFile}=await import('./import_pages.mjs');
   imported=await convertFile(file,rpc,signal,progress);
   if(!imported||signal.aborted)return;
   name=imported.name;
  }else{
   if(file.size>BACKUP_MAX_BYTES)throw Error('Backup exceeds the 120 MiB file limit');
   let value;
   const text=await file.text();
   checkBackupDepth(text);
   try{value=JSON.parse(text);}
   catch{throw Error('This file is not a readable MdwNfr backup. Export an editable .mdwnfr file and try again.');}
   // The raw form is supported for emergency backups produced by MdwNfr.
   const record=value?.format===BACKUP_FORMAT&&value.schema===1?value.document:value;
   if(record?.schema!==1||!Array.isArray(record?.items))
    throw Error('Not a current MdwNfr document backup');
   const response=await rpc('import_document',{document:record});
   imported=response.document;name=record.name;
  }
  $('import-progress').hidden=true;
  for(;;){
   try{await checkName(name);break;}
   catch(error){
    showLibraryError(error.message);
    name=await libraryText(imported.name,true);
    showLibraryError();
    if(!name)return;
   }
  }
  if(imported.name!==name)imported=(await rpc('transact',{document:imported,action:{op:'set_document',name,base_revision:imported.revision}})).document;
  await save(imported,null);
  setSearch('');
  await renderDocList();
 }catch(error){if(!signal.aborted)showLibraryError('Import failed: '+error.message);}
 finally{$('import-progress').hidden=true;$('import-cancel').onclick=null;setLibraryBusy(false);}
};
let trashBusy=false;
async function showTrash(){
 const panel=$('library-trash-dialog'),root=$('library-trash-items'),error=$('trash-error');
 const entries=(await listTrash()).sort((a,b)=>(b.deleted_at||'').localeCompare(a.deleted_at||'')||a.name.localeCompare(b.name));
 root.replaceChildren();error.hidden=true;
 const selected=new Set(),restoreButton=$('trash-restore-selected'),emptyButton=$('trash-empty');
 function refresh(){
  const all=entries.length>0&&selected.size===entries.length;
  decorateLibraryAction(selectAll,all?'deselect':'select',all?'Deselect all':'Select all');
  selectAll.setAttribute('aria-pressed',String(all));
  selectAll.disabled=trashBusy;
  for(const node of root.querySelectorAll('button,input'))node.disabled=trashBusy;
  restoreButton.disabled=trashBusy||!selected.size;
  decorateLibraryAction(restoreButton,'restore',selected.size?'Restore selected ('+selected.size+')':'Restore selected');
  emptyButton.disabled=trashBusy||!entries.length;
 }
 async function perform(action){
  if(trashBusy)return;trashBusy=true;refresh();
  try{await action();showLibraryError();await renderDocList();trashBusy=false;await showTrash();}
  catch(e){trashBusy=false;error.textContent=e.message;error.hidden=false;refresh();}
 }
 const selectAll=$('trash-select-all');
 selectAll.hidden=!entries.length;
 selectAll.onclick=()=>{
  if(trashBusy)return;
  const checked=selected.size!==entries.length;
  selected.clear();
  if(checked)for(const entry of entries)selected.add(entry.id);
  for(const box of root.querySelectorAll('input'))box.checked=checked;
  refresh();
 };
 decorateLibraryAction(emptyButton,'empty','Empty Trash');
 if(!entries.length){
  const empty=document.createElement('div');empty.className='trash-empty-state';empty.setAttribute('role','img');
  empty.setAttribute('aria-label','Trash is empty');empty.innerHTML=libraryMenuIcons.trash;root.append(empty);
 }
 for(const entry of entries){
  const row=document.createElement('div');row.className='trash-entry';
  const check=document.createElement('input');check.type='checkbox';check.setAttribute('aria-label','Select '+entry.name);
  check.onchange=()=>{if(check.checked)selected.add(entry.id);else selected.delete(entry.id);refresh();};
  const pick=document.createElement('label');pick.className='trash-pick';pick.append(check);
  const thumbnail=document.createElement('span');thumbnail.className='trash-thumbnail';thumbnail.setAttribute('aria-hidden','true');
  const details=document.createElement('div');details.className='trash-details';
  const title=document.createElement('strong');showDocumentName(title,entry.name);
  const date=document.createElement('span');date.className='document-date';date.textContent=new Intl.DateTimeFormat(undefined,{dateStyle:'short'}).format(new Date(entry.deleted_at));details.append(title,date);
  const restore=document.createElement('button');restore.type='button';decorateLibraryAction(restore,'restore','Restore');
  restore.onclick=()=>perform(()=>restoreSelected([entry]));
  row.append(pick,thumbnail,details,restore);root.append(row);
 }
 restoreButton.onclick=()=>perform(()=>restoreSelected(entries.filter(e=>selected.has(e.id))));
 emptyButton.onclick=async()=>{
  if(trashBusy||!entries.length)return;
  trashBusy=true;refresh();panel.hidden=true;
  const decision=await modal({title:'Empty Trash?',description:'Permanently delete all '+entries.length+' documents and their local checkpoints? This cannot be undone.',action:'Empty Trash',destructive:true,libraryIcon:'empty',subject:String(entries.length)});
  panel.hidden=false;trashBusy=false;refresh();emptyButton.focus();
  if(decision.confirmed)await perform(()=>emptyTrash(entries));
 };
 refresh();panel.hidden=false;$('library-trash-close').focus();
}
$('library-trash').onclick=()=>{void showTrash().catch(e=>showLibraryError('Trash unavailable: '+e.message));};
function closeTrash(){
 if(trashBusy)return;
 $('library-trash-dialog').hidden=true;
 $('library-trash').focus();
}
$('library-trash-close').onclick=closeTrash;
$('library-trash-dialog').addEventListener('click',e=>{if(e.target===$('library-trash-dialog'))closeTrash();});
const sortOptions=$('sort-options'),sortTrigger=$('library-sort');
sortTrigger.onclick=()=>{
 const open=sortOptions.hidden;
 closeLibraryMenus();
 if(open){
  sortOptions.hidden=false;sortTrigger.setAttribute('aria-expanded','true');
  sortOptions.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
 }
};
for(const option of sortOptions.querySelectorAll('button'))option.onclick=()=>{
 libraryPrefs.sort=option.dataset.sort;closeLibraryMenus();sortTrigger.focus();libraryPreferencesChanged();
};
$('library-view-list').onclick=()=>{libraryPrefs.view='list';libraryPreferencesChanged();};
$('library-view-grid').onclick=()=>{libraryPrefs.view='grid';libraryPreferencesChanged();};
window.addEventListener('resize',()=>{if(!libraryPrefs.view&&!libraryScreen.hidden){const v=libraryView();$('doc-list').dataset.view=v;$('library-view-list').setAttribute('aria-pressed',String(v==='list'));$('library-view-grid').setAttribute('aria-pressed',String(v==='grid'));}});
const libraryMenuIcons={"more":"<svg class=\"library-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><circle cx=\"12\" cy=\"5\" r=\"1.7\" fill=\"currentColor\" stroke=\"none\"/><circle cx=\"12\" cy=\"12\" r=\"1.7\" fill=\"currentColor\" stroke=\"none\"/><circle cx=\"12\" cy=\"19\" r=\"1.7\" fill=\"currentColor\" stroke=\"none\"/></svg>","pin":"<svg class=\"library-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m15 3 6 6-4 2-3 6-7-7 6-3 2-4ZM10 14l-7 7\"/></svg>","unpin":"<svg class=\"library-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m15 3 6 6-4 2-2 4M12 17l-5-7 4-2M10 14l-7 7M3 3l18 18\"/></svg>","rename":"<svg class=\"library-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"m15 4 5 5M4 20l5-1L21 7l-5-5L4 14z\"/></svg>","export":"<svg class=\"library-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4\"/></svg>","trash":"<svg class=\"library-icon\" viewBox=\"0 0 24 24\" aria-hidden=\"true\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><path d=\"M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6m4-6v6\"/></svg>"};
for(const [key,path] of Object.entries({
 restore:'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2',
 empty:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 11l4 5m0-5-4 5',
 select:'M4 3h16v17H4zM8 11l3 3 6-7',
 deselect:'M4 3h16v17H4zM8 12h8',
 cancel:'M6 6l12 12M6 18L18 6',
 warning:'M12 3L2 21h20zM12 9v5m0 3v.3'
}))libraryMenuIcons[key]='<svg class="library-icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+path+'"/></svg>';
function decorateLibraryAction(button,icon,label){
 button.innerHTML=libraryMenuIcons[icon];button.setAttribute('aria-label',label);
}
function closeLibraryMenus(){
 sortOptions.hidden=true;sortTrigger.setAttribute('aria-expanded','false');
 $('library-menu-shade').hidden=true;
 for(const more of document.querySelectorAll('#doc-list .document-more')){
  more.setAttribute('aria-expanded','false');
  const menu=document.getElementById(more.getAttribute('aria-controls'));
  if(menu)menu.hidden=true;
 }
}
$('library-menu-shade').addEventListener('click',closeLibraryMenus);
document.addEventListener('pointerdown',e=>{
 if(!libraryScreen.hidden&&!e.target.closest('#doc-list .document-actions,.library-sort-control')&&e.target!==$('library-menu-shade'))closeLibraryMenus();
});
document.addEventListener('keydown',e=>{
 if(libraryScreen.hidden||e.key!=='Escape'||!$('dialog-backdrop').classList.contains('hidden'))return;
 if(!$('library-trash-dialog').hidden){closeTrash();return;}
 const trigger=!sortOptions.hidden?sortTrigger:$('doc-list').querySelector('.document-more[aria-expanded=true]');
 closeLibraryMenus();trigger?.focus();
});
// Titles always occupy one horizontal line, independent of the document's
// writing surface. Preserve logical sign order in storage and screen readers.
function isSignTitle(title){return /^[\u{13000}-\u{1342f}\s]+$/u.test(title);}
function showDocumentName(node,title){
 node.dir='rtl';node.classList.add('file-title');
 if(!isSignTitle(title)){node.textContent=title;return;}
 node.lang='egy';
 const line=document.createElement('bdi');line.dir='ltr';
 if(!Array.from(title).some(sign=>NO_MIRROR_HIEROGLYPHS.has(sign)))line.textContent=title;
 else for(const sign of title){
  if(!NO_MIRROR_HIEROGLYPHS.has(sign)){line.append(sign);continue;}
  const span=document.createElement('span');span.className='mirrored-sign';
  span.textContent=sign;line.append(span);
 }
 node.replaceChildren(line);
}
let libraryRender=0;
async function renderDocList(){
 const generation=++libraryRender;
 closeLibraryMenus();const root=$('doc-list');
 const byName=(a,b)=>a.name.localeCompare(b.name,undefined,{sensitivity:'base'})||a.name.localeCompare(b.name)||a.id.localeCompare(b.id);
 const all=await list();
 if(generation!==libraryRender)return;
 const latest=all.reduce((best,e)=>e.last_opened_at&&(e.last_opened_at>(best?.last_opened_at||''))?e:best,null);
 const entries=(await filterLibrary(all,libraryQuery)).sort((a,b)=>Number(!!b.pinned)-Number(!!a.pinned)||(libraryPrefs.sort==='name'?byName(a,b):(b.last_opened_at||'').localeCompare(a.last_opened_at||'')||byName(a,b)));
 if(generation!==libraryRender)return;
 root.replaceChildren();
 const view=libraryView();root.dataset.view=view;
 for(const option of sortOptions.querySelectorAll('button'))option.setAttribute('aria-pressed',String(option.dataset.sort===libraryPrefs.sort));
 $('library-view-list').setAttribute('aria-pressed',String(view==='list'));$('library-view-grid').setAttribute('aria-pressed',String(view==='grid'));
 $('library-empty').hidden=entries.length>0;
 $('empty-new').hidden=!!libraryQuery;$('search-empty').hidden=!libraryQuery;
 $('library-count').textContent=entries.length?entries.length+' document'+(entries.length===1?'':'s'):'';
 let section=null;
 for(const entry of entries){
  const pinned=!!entry.pinned;
  if(section!==pinned){section=pinned;const heading=document.createElement('h2');heading.className='library-section-heading';heading.textContent=pinned?'Pinned':(libraryPrefs.sort==='name'?'Documents':'Recent');root.append(heading);}
  const title=entry.name||'𓏛';
  const card=document.createElement('article');card.className='document-card';
  if(pinned)card.dataset.pinned='';
  if(entry===latest)card.dataset.latest='';
  const open=document.createElement('button');open.className='document-open';open.type='button';
  open.draggable=true;
  if(entry===latest)open.setAttribute('aria-current','true');
  open.setAttribute('aria-label','Open '+title);open.onclick=()=>{closeLibraryMenus();void openDocument(entry.id);};
  const preview=document.createElement('span');preview.className='document-preview';preview.setAttribute('aria-hidden','true');
  const logo=document.createElement('span');logo.className='document-logo';logo.textContent='𓏞';preview.append(logo);
  const detail=document.createElement('span');detail.className='document-details';
  const name=document.createElement('strong');name.className='document-name';showDocumentName(name,title);
  detail.append(name);open.append(preview,detail);
  const controls=document.createElement('div');controls.className='document-actions';
  const more=document.createElement('button');more.type='button';more.className='document-more';
  more.innerHTML=libraryMenuIcons.more;more.setAttribute('aria-label','More options for '+title);more.setAttribute('aria-expanded','false');more.setAttribute('aria-haspopup','menu');
  const menu=document.createElement('div');menu.className='document-menu';menu.hidden=true;
  menu.id='document-menu-'+root.childElementCount;more.setAttribute('aria-controls',menu.id);
  menu.setAttribute('role','menu');menu.setAttribute('aria-label','Actions for '+title);
  const menuTitle=document.createElement('div');menuTitle.className='document-menu-title';showDocumentName(menuTitle,title);menu.append(menuTitle);
  more.onclick=()=>{
   const next=menu.hidden;closeLibraryMenus();if(!next)return;
   menu.hidden=false;more.setAttribute('aria-expanded','true');$('library-menu-shade').hidden=false;
   if(!matchMedia('(max-width: 720px)').matches){
    const anchor=more.getBoundingClientRect(),w=menu.offsetWidth,h=menu.offsetHeight;
    menu.style.left=Math.max(8,Math.min(innerWidth-w-8,anchor.right-w))+'px';
    menu.style.top=Math.max(8,Math.min(innerHeight-h-8,anchor.bottom+4))+'px';
   }
   menu.querySelector('button')?.focus({preventScroll:true});
  };
  const rename=document.createElement('button');rename.type='button';rename.className='document-action rename-action';decorateLibraryAction(rename,'rename','Rename');rename.setAttribute('role','menuitem');
  rename.onclick=()=>{closeLibraryMenus();void renameDocument(entry.id);};
  const exportBtn=document.createElement('button');exportBtn.type='button';
  exportBtn.className='document-action';decorateLibraryAction(exportBtn,'export','Export file');
  exportBtn.setAttribute('role','menuitem');
  exportBtn.onclick=async()=>{closeLibraryMenus();
   try{const current=await load(entry.id);if(!current)throw Error('Document not found');await downloadEditableBackup(current);}
   catch(error){showLibraryError('Export failed: '+error.message);}
  };
  const del=document.createElement('button');del.type='button';del.className='document-action delete-action';decorateLibraryAction(del,'trash','Move to Trash');del.setAttribute('role','menuitem');
  del.onclick=()=>{closeLibraryMenus();void deleteDocument(entry.id);};
  const pin=document.createElement('button');pin.type='button';pin.className='document-action';decorateLibraryAction(pin,entry.pinned?'unpin':'pin',entry.pinned?'Unpin':'Pin');pin.setAttribute('role','menuitem');
  pin.onclick=async()=>{closeLibraryMenus();if(libraryBusy)return;try{await setPinned(entry.id,!entry.pinned);showLibraryError();await renderDocList();}catch(e){showLibraryError(e.message);}};
  menu.append(pin,rename,exportBtn,del);controls.append(more,menu);card.append(open,controls);root.append(card);
 }
 setLibraryBusy(libraryBusy);
}

// A cached shell is not proof that the Python editor runs without Internet.
async function showOfflineReadiness(){
  // Cache completion is the only proof of offline installation. Distinguish a
  // pending installation from a missing/incomplete one, and keep checking when
  // the browser returns from the background.
  if(showOfflineReadiness.running)return;
  showOfflineReadiness.running=true;
  const notice=$('offline-notice'),retry=$('offline-retry');
  let installed=false,reason='';
  try{
    const response=await fetch('/runtime-status.json',{cache:'no-store'});
    if(!response.ok)throw new Error('Missing runtime manifest');
    const state=await response.json();
    if(state.offline_ready!==true){
      reason='This release is missing its local Python runtime or hieroglyphic font.';
    }else if(!('serviceWorker' in navigator)){
      reason='This browser does not support the service worker required for offline editing.';
    }else if(!('caches' in window)){
      reason='This browser does not expose offline storage. Check private browsing or site storage permissions.';
    }else{
      let expected=0,found=0;
      const active=response.headers.get('X-MdwNfr-Cache');
      const names=(await caches.keys()).filter(name=>name===active&&/^mdwnfr-offline-[a-f0-9]{16}$/.test(name));
      for(const name of names){
        const cache=await caches.open(name);
        const manifest=await cache.match('/offline-assets.json');
        if(!manifest)continue;
        const publication=await manifest.json().catch(()=>null);
        if(publication?.complete!==true||publication.format!=='mdwnfr-offline-publication-v1'||
           !Array.isArray(publication.assets)||!publication.assets.length)continue;
        const critical=['/index.html','/app.js','/keyboard-prediction-worker.mjs',
         '/keyboard-release-pin.json','/vendor/pyodide/pyodide.asm.wasm',
         '/assets/fonts/hieroglyphs.woff2'];
        const paths=publication.assets.map(entry=>entry?.path);
        if(paths.some(path=>typeof path!=='string'||!path.startsWith('/'))||
           new Set(paths).size!==paths.length)continue;
        const assets=new Set(paths);
        if(!critical.every(path=>assets.has(path)))continue;
        const cached=new Set((await cache.keys()).map(request=>new URL(request.url).pathname));
        const count=paths.filter(path=>cached.has(path)).length;
        if(count>found){found=count;expected=paths.length;}
        if(count===paths.length&&navigator.serviceWorker.controller){
          installed=true;break;
        }
      }
      if(!installed){
        const registration=await navigator.serviceWorker.getRegistration?.();
        if(registration?.installing){
          reason='Offline installation is downloading the editor files. '+(expected?
            found+' of '+expected+' files are cached.':'It has not completed yet.');
        }else if(!navigator.serviceWorker.controller){
          reason='The offline service worker is not controlling this tab. Reopen Mdwnfr, or retry setup.';
        }else if(expected){
          reason='Offline installation is incomplete ('+found+'/'+expected+' files). Retry offline setup.';
        }else if(!names.length){
          reason='The offline files are not installed on this device. Retry offline setup.';
        }else{
          reason='No complete offline file inventory was found. Retry offline setup.';
        }
      }
    }
  }catch(error){
    reason='Cannot verify offline installation: '+String(error?.message||error)+'. Retry when connected.';
  }finally{
    showOfflineReadiness.running=false;
    notice.hidden=installed;
    retry.hidden=installed||!('serviceWorker' in navigator);
    if(!installed)notice.textContent=reason;
    if(showOfflineReadiness.timer)clearTimeout(showOfflineReadiness.timer);
    showOfflineReadiness.timer=installed?null:setTimeout(()=>{void showOfflineReadiness();},15000);
  }
}
if('serviceWorker' in navigator){
 navigator.serviceWorker.addEventListener('controllerchange',()=>{void showOfflineReadiness();});
 // Installation can finish after app startup without any new navigation.
 void navigator.serviceWorker.getRegistration().then(registration=>{
   if(!registration)return;
   const watch=sw=>sw?.addEventListener('statechange',()=>{void showOfflineReadiness();});
   watch(registration.installing);
   registration.addEventListener('updatefound',()=>{
     watch(registration.installing);void showOfflineReadiness();
   });
 }).catch(()=>{});
}
window.addEventListener('online',()=>{void showOfflineReadiness();});
window.addEventListener('focus',()=>{void showOfflineReadiness();});
document.addEventListener('visibilitychange',()=>{
 if(document.hidden&&!doc&&layoutWorker&&!layoutPending.size)releaseLayoutWorker();
 if(!document.hidden)void showOfflineReadiness();
});
$('offline-retry').onclick=async()=>{
 const retry=$('offline-retry');
 if(retry.disabled||!('serviceWorker' in navigator))return;
 retry.disabled=true;
 $('offline-notice').textContent='Restarting the offline installation…';
 try{
   // Changing the service-worker script URL triggers installation even if the
   // old script bytes were unchanged. Never clear document or storage data.
   await navigator.serviceWorker.register('/sw.js?offline-retry='+Date.now(),{
     scope:'/',updateViaCache:'none'});
   await showOfflineReadiness();
 }catch(error){
   $('offline-notice').hidden=false;
   $('offline-notice').textContent='Offline setup failed: '+String(error?.message||error);
 }finally{retry.disabled=false;}
};

// Emergency backups use the current schema and the same validated import path.
async function downloadUnsavedDocumentCopy(){
 await txQueue;
 if(!doc)throw Error('No document to export');
 await downloadEditableBackup(doc);
}
$('export-unsaved').onclick=async()=>{try{await downloadUnsavedDocumentCopy();}catch(e){status('Recovery export failed: '+e.message,true);}};
window.addEventListener('beforeunload',event=>{
 if(doc&&doc.id===persistedDocumentId&&(pendingWords||doc.revision!==persistedRevision)){
  event.preventDefault();event.returnValue='';
 }
});
// Library appears immediately, even if the Python engine is still loading.
showLibrary();
showOfflineReadiness();
void initialize();
