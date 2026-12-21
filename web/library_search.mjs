// Search is opt-in. Read one local document at a time, without sending its
// contents across the worker boundary or building another persistent index.
import {load} from './storage.js';

export function searchKey(value){
 return value.normalize('NFC').toLowerCase().replace(/\s+/gu,'');
}
export function containsSpelling(items,needle){
 let tail='';
 for(const item of items){
  if(item.type==='word'){
   const text=tail+searchKey(item.signs.join(''));
   if(text.includes(needle))return true;
   tail=needle.length>1?text.slice(1-needle.length):'';
   continue;
  }
  if(item.items&&containsSpelling(item.items,needle))return true;
  if(item.type==='table'){
   for(const row of item.rows)for(const cell of row)
    if(cell.items&&containsSpelling(cell.items,needle))return true;
  }
  if(item.items||item.type==='table')tail='';
 }
 return false;
}
if(typeof WorkerGlobalScope!=='undefined'&&self instanceof WorkerGlobalScope){
 self.onmessage=async({data:{ids,needle}})=>{
  try{
   const found=[];
   for(const id of ids){
    const doc=await load(id);
    if(doc&&containsSpelling(doc.items,needle))found.push(id);
   }
   self.postMessage({found});
  }catch(error){self.postMessage({error:error.message});}
 };
}
