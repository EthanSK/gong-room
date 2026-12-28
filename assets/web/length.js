// Agent Flow has the same switch and shares the saved choice, so show what the Mac has
// rather than what this page last sent. Offline it stays off limits. — Claude Opus 5.6
function lengthSwitch(){
  const input=document.getElementById('length'), feedback=document.getElementById('length-state');
  let saving=false;
  function receive(on){
    if(typeof on!=='boolean'||saving)return;
    input.checked=on;
    input.disabled=false;
  }
  input.addEventListener('change',async()=>{
    const match=input.checked;
    saving=input.disabled=true;
    feedback.textContent='Saving…';
    try{
      const response=await fetch('/api/length',{method:'POST',cache:'no-store',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({match}),
        signal:AbortSignal.timeout(5000)});
      if(!response.ok||(await response.json()).length!==match)throw Error();
      feedback.textContent='Saved on this Mac';
    }catch{
      input.checked=!match;
      feedback.textContent='Couldn’t save. Try again.';
    }finally{
      saving=input.disabled=false;
      input.focus();
    }
  });
  return {receive};
}
