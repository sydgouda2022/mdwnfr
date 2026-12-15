// A single Tab stop per strip keeps the 818-sign group traversable.
// Buttons retain their native activation and labels for touch and screen readers.
export function installStripNavigation(strip,columns=()=>1){
 strip.addEventListener('focusin',event=>{
  if(!event.target.matches('button'))return;
  const previous=strip.querySelector('button[tabindex="0"]');
  if(previous&&previous!==event.target)previous.tabIndex=-1;
  event.target.tabIndex=0;
 });
 strip.addEventListener('keydown',event=>{
  if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey||event.isComposing)return;
  const {key,target}=event;
  if(!target.matches('button'))return;
  const buttons=Array.from(strip.querySelectorAll('button'));
  const index=buttons.indexOf(target),last=buttons.length-1;
  const stride=columns();
  const page=stride>1?stride*Math.max(1,Math.floor(strip.clientHeight/target.offsetHeight)):
    Math.max(1,Math.floor(strip.clientWidth/target.offsetWidth));
  const steps={ArrowLeft:-1,ArrowRight:1,ArrowUp:-stride,ArrowDown:stride,
   PageUp:-page,PageDown:page,Home:-index,End:last-index};
  if(!Object.hasOwn(steps,key))return;
  event.preventDefault();event.stopPropagation();
  const next=buttons[Math.min(last,Math.max(0,index+steps[key]))];
  next.focus({preventScroll:true});
  next.scrollIntoView({block:'nearest',inline:'nearest'});
 });
}
