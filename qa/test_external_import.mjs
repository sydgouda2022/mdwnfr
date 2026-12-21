import {exercise} from './engines.mjs';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {chromium,webkit} from 'playwright';

const docx=execFileSync('python',['-c',`
from io import BytesIO
import sys,zipfile
buf=BytesIO()
with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
 z.writestr("word/document.xml",'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>𓅓</w:t></w:r><w:r><w:t>𓈖 test</w:t></w:r></w:p><w:p><w:r><w:t>𓂋</w:t></w:r></w:p></w:body></w:document>')
sys.stdout.buffer.write(buf.getvalue())`]);
function makePdf(){
 const objs=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
  ...['120 180','180 120'].map(box=>'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 '+box+'] /Resources << >> /Contents 5 0 R >>')];
 const draw='1 0 0 rg 10 10 60 60 re f\n';
 objs.push('<< /Length '+draw.length+' >>\nstream\n'+draw+'endstream');
 let source='%PDF-1.4\n',refs='0000000000 65535 f \n';
 for(const [i,value] of objs.entries()){
  refs+=String(source.length).padStart(10,'0')+' 00000 n \n';
  source+=(i+1)+' 0 obj\n'+value+'\nendobj\n';
 }
 return Buffer.from(source+'xref\n0 6\n'+refs+'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+source.length+'\n%%EOF\n');
}
for(const engine of [chromium,webkit]){
 if(!exercise(engine))continue;
 const browser=await engine.launch();
 try{
  const page=await browser.newPage({viewport:{width:820,height:1080},hasTouch:true,serviceWorkers:'block'});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://127.0.0.1:8123/');
  const ready=()=>page.waitForFunction(()=>!document.getElementById('library-import').disabled,null,{timeout:180000});
  await ready();
  const [chooser]=await Promise.all([page.waitForEvent('filechooser'),page.click('#library-import')]);
  const input=page.locator('#library-import-file');
  assert.equal(await chooser.element().getAttribute('id'),'library-import-file');
  assert.equal(await page.locator('#import-options').count(),0);
  const types=(await input.getAttribute('accept')).split(',');
  for(const extension of ['.pdf','.docx','.mdwnfr','.json'])assert(types.includes(extension));
  assert(!types.includes('*/*'));
  const stored=()=>page.evaluate(async()=>{
   const {list,load}=await import('/storage.js');
   const result={};
   for(const item of await list()){
    const doc=await load(item.id);
    result[doc.name]=doc.items.map(o=>[o.type,o.signs?.join('')||o.flip,o.pixel_width||0]);
   }
   return result;
  });
  const wordFile={name:'Words.docx',mimeType:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',buffer:docx};
  await chooser.setFiles({name:'unsupported.txt',mimeType:'text/plain',buffer:Buffer.from('invalid')});
  await ready();
  assert.match(await page.locator('#library-error').textContent(),/Unsupported file type/);
  assert.deepEqual(await stored(),{});
  await input.setInputFiles(wordFile);await ready();
  assert.deepEqual((await stored()).Words,[['word','𓅓𓈖',0],['word','𓂋',0]],await page.locator('#library-error').textContent());
  await input.setInputFiles({name:'Pages.pdf',mimeType:'application/pdf',buffer:makePdf()});
  await ready();
  assert.deepEqual((await stored()).Pages,[['image','normal',1000],['image','normal',1500]],await page.locator('#library-error').textContent());
  await page.reload();await ready();
  assert.equal(Object.keys(await stored()).length,2);
  await page.locator('#doc-list .document-card').filter({hasText:'Pages'}).locator('.document-open').click();
  await page.waitForFunction(()=>document.querySelectorAll('#pages .clipart-image').length===2,null,{timeout:90000});
  assert.deepEqual(errors,[]);
  console.log('PASS direct picker, unsupported file rejection, Word runs and PDF pages survive reopening');
 }finally{await browser.close();}
}
