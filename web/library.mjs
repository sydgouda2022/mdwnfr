import {searchKey} from './library_search.mjs';
const $=id=>document.getElementById(id);
let stopSearch;
export async function filterLibrary(entries,query){
 stopSearch?.();
 const needle=searchKey(query);
 if(!needle)return entries;
 const matches=new Set(entries.filter(e=>searchKey(e.name).includes(needle)).map(e=>e.id));
 const ids=entries.filter(e=>!matches.has(e.id)).map(e=>e.id);
 if(!ids.length)return entries;
 let cancel;
 const worker=new Worker('/library_search.mjs',{type:'module'});
 $('doc-list').setAttribute('aria-busy','true');
 try{
  const found=await new Promise((resolve,reject)=>{
   stopSearch=cancel=()=>{worker.terminate();resolve([]);};
   worker.onmessage=({data})=>data.error?reject(Error(data.error)):resolve(data.found);
   worker.onerror=e=>reject(Error(e.message||'Search unavailable'));
   worker.postMessage({needle,ids});
  });
  for(const id of found)matches.add(id);
  return entries.filter(e=>matches.has(e.id));
 }finally{
  worker.terminate();
  if(stopSearch===cancel){stopSearch=null;$('doc-list').removeAttribute('aria-busy');}
 }
}

// The actual editor keyboard is temporarily hosted in the top-layer dialog.
// The field owns its draft. A suggestion replaces only the active word.
export function libraryInput(value,rename,refresh){
 const dialog=$('library-input'),field=$('library-query'),panel=$('keyboard-panel');
 const anchor=document.createComment('keyboard home'),hidden=panel.hidden;
 panel.before(anchor);dialog.append(panel);panel.hidden=false;
 const label=rename?'Rename document':'Search names and content';
 dialog.setAttribute('aria-label',label);field.setAttribute('aria-label',label);
 dialog.returnValue='';field.required=rename;field.value=value;
 const update=()=>{
  field.classList.toggle('signs-only',/^[\u{13000}-\u{1342f}\s]*$/u.test(field.value));
  $('library-input-ok').disabled=rename&&!field.value.trim();
  refresh();
 };
 const replace=(text,from=field.selectionStart,to=field.selectionEnd)=>{
  field.setRangeText(text,from,to,'end');field.focus({preventScroll:true});update();
 };
 function erase(){
  const end=field.selectionEnd;
  let start=field.selectionStart;
  if(start===end)start-=(Array.from(field.value.slice(0,start)).at(-1)||'').length;
  replace('',start,end);
 }
 function word(){
  if(field.selectionStart!==field.selectionEnd)return '';
  return field.value.slice(0,field.selectionStart).match(/[\u{13000}-\u{1342f}]+$/u)?.[0]||'';
 }
 function choose(signs){
  const start=field.selectionStart-word().length;
  const suffix=field.value.slice(field.selectionEnd).match(/^[\u{13000}-\u{1342f}]* */u)[0];
  replace(signs.join('')+' ',start,field.selectionEnd+suffix.length);
 }
 const result=new Promise(resolve=>{
  dialog.onclose=()=>{
   anchor.replaceWith(panel);panel.hidden=hidden;
   field.oninput=field.onkeyup=field.onpointerup=field.onclick=null;
   dialog.onkeydown=null;
   resolve(dialog.returnValue==='ok'?field.value.trim():null);
  };
 });
 dialog.onkeydown=e=>{
  e.stopPropagation();
  if(e.key==='Backspace'&&e.target!==field){e.preventDefault();erase();}
 };
 $('library-input-close').onclick=()=>dialog.close();
 $('library-space').onclick=()=>replace(' ');
 field.oninput=field.onkeyup=field.onpointerup=update;
 field.onclick=()=>{panel.hidden=false;};
 dialog.showModal();field.focus();field.select();
 return {result,replace,erase,choose,update,word,canErase:()=>field.selectionEnd>0};
}

// Keep browser zoom separate from the editor's own document magnification.
// Single-finger scrolling and individual repeated taps must still work.
export function fixedViewport(){
 const prevent=e=>{if(e.cancelable)e.preventDefault();};
 const capture={capture:true,passive:false};
 for(const type of ['gesturestart','gesturechange','gestureend'])document.addEventListener(type,prevent,capture);
 for(const type of ['touchstart','touchmove'])document.addEventListener(type,e=>{
  if(e.touches.length>1)prevent(e);
 },capture);
 document.addEventListener('wheel',e=>{if(e.ctrlKey||e.metaKey)prevent(e);},capture);
 document.addEventListener('dblclick',e=>{if(!e.target.closest('input,textarea,[contenteditable]'))prevent(e);},capture);
}

// Touch starts as ordinary scrolling. Only a stationary hold may turn into
// a drag. Dropping on Trash invokes the same confirmation as the action menu.
export function libraryGestures(root){
 let gesture,ghost;
 const bin=$('library-trash');
 function reset(){
  gesture?.button.closest('article')?.classList.remove('held');
  clearTimeout(gesture?.timer);gesture=null;
  ghost?.remove();ghost=null;bin.classList.remove('over-trash');
 }
 function over(x,y){
  const b=bin.getBoundingClientRect();
  return Math.hypot(x-b.left-b.width/2,y-b.top-b.height/2)<=b.width*.6;
 }
 function move(x,y){
  if(!ghost){
   ghost=document.createElement('img');ghost.className='library-drag';ghost.src='/icons/document.svg';ghost.alt='';
   $('library-screen').append(ghost);
  }
  ghost.style.left=x+'px';ghost.style.top=y+'px';
  bin.classList.toggle('over-trash',over(x,y));
 }
 root.addEventListener('contextmenu',event=>{
  const button=event.target.closest('.document-open');
  if(!button)return;
  event.preventDefault();
  if(!gesture)button.closest('article').querySelector('.document-more').click();
 });
 root.addEventListener('touchstart',event=>{
  reset();
  const button=event.target.closest('.document-open');
  if(event.touches.length!==1||!button||button.disabled)return;
  const {clientX:x,clientY:y}=event.touches[0];
  gesture={x,y,button,timer:setTimeout(()=>{
   gesture.held=true;button.closest('article').classList.add('held');
  },450)};
 },{passive:false});
 root.addEventListener('touchmove',event=>{
  if(event.touches.length!==1){reset();return;}
  if(gesture){
   const {clientX:x,clientY:y}=event.touches[0];
   if(gesture.held){event.preventDefault();move(x,y);}
   else if(Math.hypot(x-gesture.x,y-gesture.y)>10)reset();
  }
 },{passive:false});
 root.addEventListener('touchend',event=>{
  if(gesture?.held){
   event.preventDefault();
   const card=gesture.button.closest('article');
   const {clientX:x,clientY:y}=event.changedTouches[0];
   if(ghost&&over(x,y))card.querySelector('.delete-action').click();
   else if(!ghost)card.querySelector('.document-more').click();
  }
  reset();
 },{passive:false});
 root.addEventListener('touchcancel',reset);
 root.addEventListener('dragstart',event=>{
  const button=event.target.closest('.document-open');
  if(!button||gesture){event.preventDefault();return;}
  gesture={button};event.dataTransfer.effectAllowed='move';
  event.dataTransfer.setData('application/x-mdwnfr-local','document');
 });
 bin.addEventListener('dragover',event=>{
  if(gesture?.button&&!gesture.timer){event.preventDefault();bin.classList.add('over-trash');}
 });
 bin.addEventListener('dragleave',()=>bin.classList.remove('over-trash'));
 bin.addEventListener('drop',event=>{
  if(!gesture?.button||gesture.timer)return;
  event.preventDefault();gesture.button.closest('article').querySelector('.delete-action').click();reset();
 });
 root.addEventListener('dragend',reset);
}
