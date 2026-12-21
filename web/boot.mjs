// Start one verified release. An older controlling service worker may otherwise
// combine fresh HTML with its cached app, stylesheet, and Python modules.
async function activate(worker) {
  if(!worker||worker.state==='activated')return;
  if(worker.state==='redundant')throw new Error('Update installation failed');
  await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{worker.removeEventListener('statechange',changed);reject(new Error('Update installation timed out'));},15000);
    function changed(){
      if(worker.state==='installed')worker.postMessage('recover-before-boot');
      if(worker.state!=='activated'&&worker.state!=='redundant')return;
      clearTimeout(timer);worker.removeEventListener('statechange',changed);
      worker.state==='activated'?resolve():reject(new Error('Update installation failed'));
    }
    worker.addEventListener('statechange',changed);changed();
  });
}

async function prepareRelease() {
  if('serviceWorker' in navigator){
    let updateError=null,registration;
    try{
      // A controlled tab can prove coherence from the installed cache alone.
      // Never block that path on registration or an update-server round trip.
      if(navigator.serviceWorker.controller){
        const current=document.querySelector('meta[name="mdwnfr-build"]')?.content;
        const response=await fetch('/index.html',{cache:'no-store'}).catch(()=>null);
        if(response?.ok&&current){
          const html=new DOMParser().parseFromString(await response.text(),'text/html');
          if(html.querySelector('meta[name="mdwnfr-build"]')?.content===current){
            void navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'})
              .then(reg=>reg.update()).catch(()=>{});
            return true;
          }
        }
      }
      registration=await navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'});
      if(registration&&!registration.installing&&!registration.waiting)
        await registration.update().catch(error=>{updateError=error;});
      if(registration)await activate(registration.installing||registration.waiting||registration.active);
    }catch(error){updateError=error;}
    // A freshly installed worker can activate before clients.claim() has
    // assigned a controller to this tab. Never import new JS into HTML from
    // the previous release during that window.
    // When registration is blocked there is no worker that can claim this
    // tab. Still compare the HTML below before starting the application.
    if(registration&&!navigator.serviceWorker.controller){
      await new Promise(resolve=>{
        if(navigator.serviceWorker.controller)return resolve();
        let finish=()=>{};
        const timeout=setTimeout(()=>finish(),5000);
        finish=()=>{
          clearTimeout(timeout);
          navigator.serviceWorker.removeEventListener('controllerchange',finish);
          resolve();
        };
        navigator.serviceWorker.addEventListener('controllerchange',finish);
        if(navigator.serviceWorker.controller)finish();
      });
    }
    // Check against the active release even on the *first* installation.
    // On a controlled page this fetch comes from the worker's verified cache.
    const installed=await fetch('/index.html',{cache:'no-store'});
    if(!installed.ok)throw new Error('Installed release is unavailable');
    const html=new DOMParser().parseFromString(await installed.text(),'text/html');
    const current=document.querySelector('meta[name="mdwnfr-build"]')?.content;
    const complete=html.querySelector('meta[name="mdwnfr-build"]')?.content;
    if(current!==complete){
      if(updateError)throw updateError;
      location.reload();return false;
    }
    // An unavailable update server must not block a coherent offline release.
  }
  // Re-request CSS after activation as well; its initial request may have been
  // fulfilled by the previous worker. Cache keys intentionally ignore queries.
  const stylesheet=document.querySelector('link[rel="stylesheet"]');
  if(stylesheet)await new Promise(resolve=>{
    stylesheet.onload=resolve;stylesheet.onerror=resolve;
    stylesheet.href='/style.css?boot='+Date.now();
  });
  return true;
}

async function boot(){
  if(await prepareRelease())await import('./app.js');
}

boot().catch(error=>{
  const message=document.getElementById('library-error');
  message.hidden=false;message.textContent='MdwNfr could not finish loading. Reopen the app to retry. '+error.message;
  document.getElementById('library-state').textContent='Could not start';
});
