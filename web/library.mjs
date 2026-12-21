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

// The library reuses the editor's sign inventory, with a device keyboard
// switch for imported filenames. Typing never routes into an open document.
export function libraryInput(value,rename,draw){
 const dialog=$('library-input'),field=$('library-query');
 const title=rename?'Rename document':'Search names and content';
 dialog.setAttribute('aria-label',title);field.setAttribute('aria-label',title);
 dialog.returnValue='';field.value=value;field.inputMode='none';
 field.required=rename;
 function replace(text){
  field.setRangeText(text,field.selectionStart,field.selectionEnd,'end');
  field.focus({preventScroll:true});
 }
 function keys(group){
  const host=$('library-keys');
  host.hidden=false;
  field.inputMode='none';
  for(const tab of $('library-groups').querySelectorAll('[data-group]'))
   tab.setAttribute('aria-pressed',String(tab.dataset.group===group));
  draw(host,group,Math.max(5,Math.floor((dialog.clientWidth-28)/50)),replace);
  host.scrollTop=0;
 }
 $('library-erase').onclick=()=>{
  if(field.selectionStart===field.selectionEnd){
   const end=field.selectionStart;
   const last=Array.from(field.value.slice(0,end)).at(-1);
   if(last)field.setSelectionRange(end-last.length,end);
  }
  replace('');
 };
 $('library-native').onclick=()=>{
  field.blur();field.inputMode='text';$('library-keys').hidden=true;field.focus();
 };
 $('library-space').onclick=()=>replace(' ');
 $('library-input-close').onclick=()=>dialog.close();
 for(const tab of $('library-groups').querySelectorAll('[data-group]'))tab.onclick=()=>keys(tab.dataset.group);
 dialog.showModal();keys('unilaterals');field.focus();field.select();
 return new Promise(resolve=>{
  dialog.onclose=()=>{
   $('library-keys').replaceChildren();
   resolve(dialog.returnValue==='ok'?field.value.trim():null);
  };
 });
}

// Touch starts as ordinary scrolling. Only a stationary hold may turn into
// a drag. Dropping on Trash invokes the same confirmation as the action menu.
export function libraryGestures(root,changeDensity){
 let gesture,pinch,ghost;
 const bin=$('library-trash');
 const distance=touches=>Math.hypot(touches[0].clientX-touches[1].clientX,touches[0].clientY-touches[1].clientY);
 function reset(){
  gesture?.button.closest('article')?.classList.remove('held');
  clearTimeout(gesture?.timer);gesture=null;pinch=null;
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
  if(event.touches.length===2&&root.dataset.view==='grid'){
   event.preventDefault();pinch=distance(event.touches);return;
  }
  const button=event.target.closest('.document-open');
  if(event.touches.length!==1||!button||button.disabled)return;
  const {clientX:x,clientY:y}=event.touches[0];
  gesture={x,y,button,timer:setTimeout(()=>{
   gesture.held=true;button.closest('article').classList.add('held');
  },450)};
 },{passive:false});
 root.addEventListener('touchmove',event=>{
  if(pinch&&event.touches.length===2){
   event.preventDefault();
   const next=distance(event.touches);
   if(next>pinch*1.25||next<pinch*.8){changeDensity(next>pinch?-1:1);pinch=next;}
  }else if(gesture){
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
  }else if(pinch)event.preventDefault();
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
