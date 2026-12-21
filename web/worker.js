import {savedLayout} from './saved_layout.mjs';
/* Dedicated browser adapter. ALL content/geometry decisions remain Python. */
const LAYOUT_ONLY = new URL(self.location.href).searchParams.get('role') === 'layout';
const LOCAL = '/vendor/pyodide/';
let initialized = false;
let handler = null;
let bootPromise = null;
async function boot() {
  if (initialized) return;
  if (bootPromise) return bootPromise;
  bootPromise = (async()=>{
    // Only the bundled, verified CPython 3.12 runtime is supported.
    const response=await fetch('/runtime-status.json',{cache:'no-store'});
    if (!response.ok) throw new Error('Missing MdwNfr runtime status');
    const meta=await response.json();
    if (meta.pyodide_version!=='0.27.8' || !meta.offline_ready)
      throw new Error('The installed Python 3.12 runtime is incomplete');
    if (!Array.isArray(meta.python_files) || !meta.python_files.includes('api.py'))
      throw new Error('Missing editor module inventory');
    for (const name of meta.python_files) {
      if (typeof name !== 'string' || !/^(?:[a-zA-Z_]\w*\/)*[a-zA-Z_]\w*\.(?:py|json)$/.test(name))
        throw new Error('Invalid editor module path');
    }
    // Fetch the verified inventory alongside WASM startup. Bound concurrency
    // so a cold offline installation still has room for fonts and UI assets.
    const files=new Array(meta.python_files.length);
    let next=0;
    async function fetchFiles(){
      while(next<files.length){
        const index=next++,name=meta.python_files[index];
        const file=await fetch('/core/mdwnfr/'+name,{cache:'force-cache'});
        if (!file.ok) throw new Error('Cannot load editor file '+name);
        files[index]=new Uint8Array(await file.arrayBuffer());
      }
    }
    const [pyodide]=await Promise.all([
      import(LOCAL+'pyodide.mjs').then(({loadPyodide})=>loadPyodide({indexURL:LOCAL})),
      ...Array.from({length:6},fetchFiles)
    ]);
    const pythonVersion=pyodide.runPython('import sys; sys.version.split()[0]');
    if (!pythonVersion.startsWith('3.12.')) {
      throw new Error('Wrong browser Python runtime: expected 3.12, found '+pythonVersion);
    }
    for (const [index,name] of meta.python_files.entries()) {
      const target='/home/pyodide/mdwnfr/'+name;
      pyodide.FS.mkdirTree(target.slice(0,target.lastIndexOf('/')));
      pyodide.FS.writeFile(target,files[index]);
    }
    // Dictionary prediction runs in the independent headless keyboard worker.
    pyodide.runPython("import sys;sys.path.insert(0, '/home/pyodide')");
    handler=pyodide.runPython('from mdwnfr.api import handle_json; handle_json');
    initialized=true;
    self.postMessage({type:'ready',python:pythonVersion});
  })();
  return bootPromise;
}
function dispatchPython(request,openingJSON){
  return openingJSON===undefined?handler(request):handler(request,openingJSON);
}
const saved=LAYOUT_ONLY?savedLayout(dispatchPython):null;
// IndexedDB reads yield between requests. Keep open, details, edits and
// close in message order even when a read finishes after a file switch.
let queue=Promise.resolve();
self.onmessage=ev=>{queue=queue.then(()=>dispatch(ev));};
async function dispatch(ev) {
  const {id,method,payload}=ev.data;
  try {
    await boot();
    if (method === 'boot') return;
    if(saved&&method==='layout_save'){
      try{await saved.persist(payload);}catch{/* Cache quota cannot fail a document save. */}
      return;
    }
    const layoutMethods=['layout','layout_open','layout_sync','layout_page','layout_columns','print_layout'];
    if (LAYOUT_ONLY && method!=='session_close' && !layoutMethods.includes(method)) throw new Error('Layout worker accepts only layout jobs');
    if (!LAYOUT_ONLY && layoutMethods.includes(method)) throw new Error('Layout jobs belong to their isolated worker');
    if(method==='layout_checkpoint'||method==='layout_resume')
      throw new Error('Internal layout method');
    if(saved&&method==='session_close')saved.clear();
    const detail=method==='layout_columns'||method==='layout_page';
    // Keep the large string out of the envelope, including cache resume.
    const openingJSON=payload?.openingJSON;
    if(openingJSON!==undefined){
      if(!['session_open','layout_open'].includes(method)||typeof openingJSON!=='string')
        throw Error('Invalid opening snapshot');
      delete payload.openingJSON;
    }
    const cached=method==='layout_open'?await saved.open(payload,ev.data.identity,openingJSON):
      detail?await saved.detail(method,payload):null;
    const response=cached||JSON.parse(dispatchPython(JSON.stringify({...payload,method}),openingJSON));
    self.postMessage({id,...response});
    if(saved&&response.ok){
      if(method==='layout_sync')saved.changed();
      if(detail&&!cached)saved.capture(method,payload,response);
    }
  } catch(err) {
    const explanation=String(err?.message||err);
    if(method==='boot') self.postMessage({type:'fatal',error:explanation});
    else self.postMessage({id,ok:false,error:explanation});
  }
};