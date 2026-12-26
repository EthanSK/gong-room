// Both local players use one saved amount. A file opened offline stays a preview.
function loudnessControl({online,refresh}){
  const input=document.getElementById('match'), label=document.getElementById('matched');
  const feedback=document.getElementById('match-state');
  let writing=0, edits=0, saved=100, serial=Promise.resolve(), held=false;
  function changed(){
    label.textContent=input.value+'%';
    input.style.setProperty('--fill',input.value+'%');
    refresh();
  }
  function valid(n){return Number.isInteger(n)&&n>=0&&n<=100}
  function receive(n){
    if(!valid(n)||held||writing)return;
    saved=n;
    if(+input.value!==n){input.value=n;changed()}
  }
  function commit(){
    held=false;
    const amount=+input.value, edit=++edits;
    if(!online)return;
    writing++;
    feedback.textContent='Saving…';
    serial=serial.then(async()=>{
      try{
        const response=await fetch('/api/match',{method:'POST',cache:'no-store',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({amount}),
          signal:AbortSignal.timeout(30000)});
        if(!response.ok||(await response.json()).amount!==amount)throw Error();
        saved=amount;
        if(edit===edits)feedback.textContent='Saved on this Mac';
      }catch{
        if(edit===edits){
          if(!held){input.value=saved;changed()}
          feedback.textContent='Couldn’t save. Try again.';
        }
      }finally{writing--}
    });
  }
  input.addEventListener('input',()=>{held=true;changed()});
  input.addEventListener('change',commit);
  input.addEventListener('blur',()=>{if(held)commit()});
  label.textContent=input.value+'%';
  input.style.setProperty('--fill',input.value+'%');
  if(!online)feedback.textContent='Preview only';
  return {receive, busy:()=>held||writing>0, gain:db=>10**((db||0)*Number(input.value)/2000)};
}
