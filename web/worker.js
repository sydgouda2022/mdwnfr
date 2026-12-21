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
self.onmessage = async ev => {
  const {id,method,payload}=ev.data;
  try {
    await boot();
    if (method === 'boot') return;
    const layoutMethods=['layout','layout_open','layout_sync','layout_page','layout_columns','print_layout'];
    if (LAYOUT_ONLY && method!=='session_close' && !layoutMethods.includes(method)) throw new Error('Layout worker accepts only layout jobs');
    if (!LAYOUT_ONLY && layoutMethods.includes(method)) throw new Error('Layout jobs belong to their isolated worker');
    const response=JSON.parse(handler(JSON.stringify({method,...payload})));
    self.postMessage({id,...response});
  } catch(err) {
    const explanation=String(err?.message||err);
    if(method==='boot') self.postMessage({type:'fatal',error:explanation});
    else self.postMessage({id,ok:false,error:explanation});
  }
};