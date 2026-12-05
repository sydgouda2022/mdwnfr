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
    const {loadPyodide}=await import(LOCAL+'pyodide.mjs');
    const pyodide=await loadPyodide({indexURL:LOCAL});
    const pythonVersion=pyodide.runPython('import sys; sys.version.split()[0]');
    if (!pythonVersion.startsWith('3.12.')) {
      throw new Error('Wrong browser Python runtime: expected 3.12, found '+pythonVersion);
    }
    const names=['__init__.py','geometry.py','stage.py','document.py','printing.py','quadrat.py','silhouette.py','tables.py','cartouches.py','typography.py','layout.py','history.py','session.py','layout_sync.py','api.py'];
    pyodide.FS.mkdirTree('/home/pyodide/mdwnfr');
    for (const filename of names) {
      const response=await fetch('/core/mdwnfr/'+filename,{cache:'force-cache'});
      if (!response.ok) throw new Error('Cannot load Python core: '+filename);
      pyodide.FS.writeFile('/home/pyodide/mdwnfr/'+filename,await response.text());
    }
    pyodide.FS.mkdirTree('/home/pyodide/mdwnfr/data');
    const artwork=await fetch('/core/mdwnfr/data/artwork_catalog.json',{cache:'force-cache'});
    if(!artwork.ok)throw new Error('Installed clip-art metadata not available');
    pyodide.FS.writeFile('/home/pyodide/mdwnfr/data/artwork_catalog.json',await artwork.text());
    const ink=await fetch('/core/mdwnfr/data/glyph_geometry.json',{cache:'force-cache'});
    if(!ink.ok)throw new Error('Verified glyph silhouettes are unavailable');
    pyodide.FS.writeFile('/home/pyodide/mdwnfr/data/glyph_geometry.json',await ink.text());
    const categories=await fetch('/core/mdwnfr/data/glyph_categories_unicode18.json',{cache:'force-cache'});
    if(!categories.ok)throw new Error('Pinned Unicode glyph categories are unavailable');
    pyodide.FS.writeFile('/home/pyodide/mdwnfr/data/glyph_categories_unicode18.json',await categories.text());
    const contour=await fetch('/core/mdwnfr/data/artwork_silhouettes.json',{cache:'force-cache'});
    if(!contour.ok)throw new Error('Installed artwork silhouettes not available');
    pyodide.FS.writeFile('/home/pyodide/mdwnfr/data/artwork_silhouettes.json',await contour.text());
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
    if (LAYOUT_ONLY && !layoutMethods.includes(method)) throw new Error('Layout worker accepts only layout jobs');
    if (!LAYOUT_ONLY && layoutMethods.includes(method)) throw new Error('Layout jobs belong to their isolated worker');
    const response=JSON.parse(handler(JSON.stringify({method,...payload})));
    self.postMessage({id,...response});
  } catch(err) {
    const explanation=String(err?.message||err);
    if(method==='boot') self.postMessage({type:'fatal',error:explanation});
    else self.postMessage({id,ok:false,error:explanation});
  }
};