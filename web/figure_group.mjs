// Choose figures in the active writing area. Python validates every choice
// and owns all geometry, including the later Adjust operation.
export function installFigureGroup({measured, nameOf, save}) {
 const get=id=>document.getElementById(id);
 const panel=get('figure-group'), list=get('group-list'), all=get('group-all');
 const scale=get('group-scale'), placement=get('group-placement'), button=get('group-save');
 for(const option of get('figure-units').options)if(option.value)scale.add(option.cloneNode(true));
 for(const option of get('figure-placement').options)placement.add(option.cloneNode(true));
 let scope=null, busy=false;
 const checked=()=>Array.from(list.querySelectorAll('input:checked'),input=>input.value);

 function updateCount(){
  const count=checked().length;
  all.checked=count>0&&count===list.childElementCount;
  all.indeterminate=count>0&&!all.checked;
  button.disabled=busy||!count;
  button.textContent=count?'Set scale and placement ('+count+')':'Select figures';
 }
 all.onchange=()=>{
  for(const box of list.querySelectorAll('input'))box.checked=all.checked;
  updateCount();
 };
 list.onchange=updateCount;
 button.onclick=async()=>{
  const ids=checked();
  if(busy||!scope||!ids.length)return;
  busy=true;
  updateCount();
  try{
   await save({op:'set_figure_group',ids,figure_units:Number(scale.value),placement:placement.value});
  }finally{busy=false;updateCount();}
 };

 return function refresh(current,local){
  if(scope===current)return;
  scope=current;
  panel.open=false;
  panel.hidden=true;
  list.replaceChildren();
  if(!current||current.surface&&current.surface!=='papyrus')return;
  const sources=new Set((current.relations||[]).map(r=>r.source_id));
  const eligible=current.items.filter(item=>measured(item)&&!sources.has(item.id));
  if(eligible.length<2)return;
  panel.hidden=false;
  scale.value='6';
  placement.value='ground';
  get('group-caption').textContent='Select independent figures in '+(local?'this level':'the main text')+
   '. This replaces their individual settings when you confirm. Choose Adjust to move and size them.';
  const rows=document.createDocumentFragment();
  for(const [index,item] of eligible.entries()){
   const row=document.createElement('label'), box=document.createElement('input');
   box.type='checkbox';box.value=item.id;
   const policy=item.stage?.adjust;
   const detail=policy?policy.units+' · '+placement.querySelector('option[value="'+policy.placement+'"]').textContent:'Keep size';
   const text=document.createElement('span'), note=document.createElement('small');
   text.textContent=(index+1)+'. '+nameOf(item);
   note.textContent=detail;
   text.append(note);
   row.append(box,text);
   rows.append(row);
  }
  list.append(rows);
  updateCount();
 };
}
