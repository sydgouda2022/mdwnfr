// Display-only presets. Python continues to own every document/style transaction.
export const EGYPTIAN_COLOURS = [
  {name:'Egyptian blue', shades:['#b5d2ee','#1f4ba8','#153f8e','#102e64']},
  {name:'Nile green', shades:['#b9cdb0','#6f9d70','#2e7d56','#154e3c']},
  {name:'Turquoise', shades:['#afe3e6','#2ab6c8','#148e9f','#116576']},
  {name:'Ochre and gold', shades:['#e3c790','#ddb441','#cc971d','#996017']},
  {name:'Red ochre', shades:['#d6957e','#c24c32','#ad282b','#77342d']},
  {name:'Limestone and ink', shades:['#eae4d3','#b9b0a0','#595752','#171817']},
];

export function normalizeColour(value) {
  const raw=String(value).trim().replace(/^#/,'');
  if(/^[0-9a-f]{3}$/i.test(raw))return '#'+[...raw].map(c=>c+c).join('').toLowerCase();
  return /^[0-9a-f]{6}$/i.test(raw)?'#'+raw.toLowerCase():null;
}

export function buildEgyptianPalette(container,onChoose) {
  const fragment=document.createDocumentFragment();
  for(let shade=0;shade<4;shade++)for(const family of EGYPTIAN_COLOURS) {
    const value=family.shades[shade];
    const button=document.createElement('button');
    button.type='button';button.className='egyptian-swatch';
    button.dataset.color=value;button.style.setProperty('--chip',value);
    const name=family.name+' — '+['light','medium','rich','deep'][shade];
    button.title=name;button.setAttribute('aria-label',name);
    button.setAttribute('aria-pressed','false');
    button.onclick=()=>onChoose(value);
    fragment.append(button);
  }
  container.replaceChildren(fragment);
}

// The visible grid starts small. Dragging past its edge reveals more tracks.
// The same single focus stop also supports arrows and direct cell activation.
export function installTablePicker(host, report){
 const grid=host.querySelector('.size-grid'),summary=host.querySelector('output');
 const maxRows=24,maxCols=12;
 let rows,columns,pointer,timer,previous;
 const buttons=[];
 function pick(r,c){
  rows=Math.max(1,Math.min(maxRows,r));
  columns=Math.max(1,Math.min(maxCols,c));
  for(const b of buttons){
   const {row,column}=b.dataset;
   b.classList.toggle('filled',row<=rows&&column<=columns);
   const end=Number(row)===rows&&Number(column)===columns;
   b.setAttribute('aria-pressed',String(end));b.tabIndex=end?0:-1;
  }
  summary.textContent=columns+' column'+(columns===1?'':'s')+' × '+rows+' row'+(rows===1?'':'s');
  report({rows,columns,orientation:host.querySelector('input:checked').value});
 }
 for(let r=1;r<=maxRows;r++)for(let c=1;c<=maxCols;c++){
  const b=document.createElement('button');
  b.type='button';b.dataset.row=r;b.dataset.column=c;
  b.setAttribute('aria-label',c+' columns, '+r+' rows');
  b.onclick=e=>{if(!e.detail)pick(r,c);};
  grid.append(b);buttons.push(b);
 }
 for(const choice of host.querySelectorAll('input'))choice.onchange=()=>pick(rows,columns);
 function reveal(){
  buttons[(rows-1)*maxCols+columns-1].scrollIntoView({block:'nearest',inline:'nearest'});
 }
 function track(x,y){
  clearTimeout(timer);
  if(!grid.clientWidth||!grid.clientHeight)return;
  const rect=grid.getBoundingClientRect();
  const dx=grid.dir==='rtl'?rect.right-x:x-rect.left;
  const dy=y-rect.top;
  const step=buttons[1].offsetLeft-buttons[0].offsetLeft;
  const c=1+Math.floor((Math.abs(grid.scrollLeft)+dx)/Math.abs(step));
  const r=1+Math.floor((grid.scrollTop+dy)/(buttons[maxCols].offsetTop-buttons[0].offsetTop));
  pick(r,c);reveal();
  if((dx<0&&columns>1)||(dy<0&&rows>1)||(dx>=grid.clientWidth&&columns<maxCols)||(dy>=grid.clientHeight&&rows<maxRows))
   timer=setTimeout(()=>track(x,y),160);
 }
 grid.onpointerdown=e=>{
  if(!e.isPrimary||e.button!==0)return;
  pointer=e.pointerId;previous=[rows,columns];grid.setPointerCapture(pointer);
  track(e.clientX,e.clientY);
 };
 grid.onpointermove=e=>{if(e.pointerId===pointer)track(e.clientX,e.clientY);};
 grid.onpointerup=grid.onpointercancel=grid.onlostpointercapture=e=>{
  if(e.pointerId!==pointer)return;
  clearTimeout(timer);pointer=undefined;
  if(e.type!=='pointerup')pick(...previous);
 };
 grid.onkeydown=e=>{
  const next={ArrowUp:[-1,0],ArrowDown:[1,0],ArrowLeft:[0,-1],ArrowRight:[0,1]}[e.key];
  if(!next)return;
  e.preventDefault();e.stopPropagation();
  pick(rows+next[0],columns+next[1]*(grid.dir==='rtl'?-1:1));
  buttons[(rows-1)*maxCols+columns-1].focus({preventScroll:true});reveal();
 };
 return direction=>{
  clearTimeout(timer);pointer=undefined;
  grid.dir=direction;grid.scrollLeft=grid.scrollTop=0;
  host.querySelector('[value="horizontal"]').checked=true;
  pick(2,2);
 };
}
