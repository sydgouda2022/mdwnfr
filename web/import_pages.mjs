// Read only text runs in the main Word story. Do not activate links, drawings,
// field instructions, external relationships, macros, XML entities or scripts.
export function parseWord(xml){
 if(/<!DOCTYPE|<!ENTITY/i.test(xml))throw Error('Unsupported XML declaration');
 const doc=new DOMParser().parseFromString(xml,'application/xml');
 const ns=doc.documentElement.namespaceURI;
 if(doc.querySelector('parsererror')||!['http://schemas.openxmlformats.org/wordprocessingml/2006/main',
  'http://purl.oclc.org/ooxml/wordprocessingml/main'].includes(ns)||doc.documentElement.localName!=='document')
  throw Error('Invalid Word document');
 const parts=[];
 const walker=doc.createTreeWalker(doc.documentElement,NodeFilter.SHOW_ELEMENT,{
  acceptNode(node){
   if(node.namespaceURI!==ns)return NodeFilter.FILTER_REJECT;
   return ['del','moveFrom','drawing','object','pict'].includes(node.localName)?NodeFilter.FILTER_REJECT:NodeFilter.FILTER_ACCEPT;
  }
 });
 for(let node;node=walker.nextNode();){
  if(node.localName==='t')parts.push(node.textContent);
  else if(['p','tab','br','cr','tc','tr'].includes(node.localName))parts.push(' ');
 }
 const text=parts.join(''),words=text.match(/[\u{13000}-\u{1342F}]+/gu)||[];
 if(!words.length)throw Error('No supported Unicode hieroglyphs found in this DOCX');
 if(words.some(word=>word.length>512))throw Error('A Word spelling exceeds 256 signs. Add spaces and retry.');
 const skipped=Array.from(text.replace(/[\s\u{13000}-\u{1342F}]/gu,'')).length;
 return {words,skipped};
}

async function readPdf(file,signal,progress){
 const lib=await import('/pdfjs/pdf.min.mjs');
 lib.GlobalWorkerOptions.workerSrc='/pdfjs/pdf.worker.min.mjs';
 const data=new Uint8Array(await file.arrayBuffer());
 signal.throwIfAborted();
 const task=lib.getDocument({data,isEvalSupported:false,useWasm:false,maxImageSize:16000000,stopAtErrors:true});
 const stop=()=>{task.destroy().catch(()=>{});};
 signal.addEventListener('abort',stop,{once:true});
 try{
  let pdf;
  try{pdf=await task.promise;}
  catch(error){throw Error(error.name==='PasswordException'?'Unlock this PDF before importing':'Cannot read this PDF');}
  if(pdf.numPages>24)throw Error('Choose a PDF with 24 pages or fewer');
  const pages=[];let bytes=0;
  for(let i=1;i<=pdf.numPages;i++){
   signal.throwIfAborted();
   progress('Rendering page '+i+' of '+pdf.numPages);
   const page=await pdf.getPage(i),base=page.getViewport({scale:1});
   const viewport=page.getViewport({scale:1500/Math.max(base.width,base.height)});
   const canvas=document.createElement('canvas');
   // Avoid a one-pixel fringe when an exact integral side is represented
   // as e.g. 1000.0000000000001 after PDF point conversion.
   canvas.width=Math.round(viewport.width);canvas.height=Math.round(viewport.height);
   if(!canvas.width||!canvas.height||canvas.width>1500||canvas.height>1500)throw Error('Invalid page size');
   try{
    const transform=[canvas.width/viewport.width,0,0,canvas.height/viewport.height,0,0];
    await page.render({canvasContext:canvas.getContext('2d'),viewport,transform,background:'#ffffff'}).promise;
    const url=canvas.toDataURL('image/png');
    bytes+=url.length;
    if(bytes>32000000)throw Error('Rendered PDF is too large. Import fewer pages.');
    pages.push({url,width:canvas.width,height:canvas.height});
   }finally{canvas.width=canvas.height=0;page.cleanup();}
  }
  return pages;
 }finally{
  signal.removeEventListener('abort',stop);
  if(!signal.aborted)await task.destroy();
 }
}

export async function convertFile(file,rpc,signal,progress,modal){
 const name=file.name.replace(/\.[^.]+$/,'').replace(/[\x00-\x1f]/g,' ').trim().slice(0,110)||'Imported';
 const kind=file.name.split('.').pop().toLowerCase();
 const limit=kind==='pdf'?25:10;
 if(file.size>limit*1024*1024)throw Error('File exceeds '+limit+' MiB');
 let data;
 if(kind==='pdf')data={pages:await readPdf(file,signal,progress)};
 else{
  const bytes=new Uint8Array(await file.arrayBuffer()),chunks=[];
  for(let i=0;i<bytes.length;i+=16384)chunks.push(String.fromCharCode(...bytes.subarray(i,i+16384)));
  signal.throwIfAborted();
  const {xml}=await rpc('word_xml',{data:btoa(chunks.join(''))});
  signal.throwIfAborted();
  const {words,skipped}=parseWord(xml);
  const result=await modal({title:'Import '+words.length+' hieroglyphic words?',
   description:'Only Unicode hieroglyphs in the document body will become editable words. Formatting, images and '+skipped+' other characters will be skipped.',action:'Import'});
  if(!result.confirmed)return null;
  data={words};
 }
 signal.throwIfAborted();
 progress('Checking document…');
 return (await rpc('convert_document',{name,kind,...data})).document;
}
