// Only the local picker can adjust the sends. Use the current audio host's
// limits and defaults so a second copy can never drift. — GPT-6.3 Astra
function sendDip(panel) {
  const inputs=panel.querySelector('#dip-inputs'), reset=panel.querySelector('#dip-reset');
  const check=panel.querySelector('#dip-check'), status=panel.querySelector('#dip-status');
  const labels={db:'Lower by',attackMs:'Fade down',holdMs:'Hold',releaseMs:'Fade back'};
  const states={
    off:'Turn on Allow app connections in Soundpost.',
    approval:'Allow Sound Player to lower Spotify in Soundpost.',
    denied:'Sound Player doesn’t have permission to lower Spotify.',
    missing:'Install the Gong Room send player to use this.',
    busy:'The audio service is busy. Try again shortly.',
    idle:'Ready for the next time Spotify plays.',
    ready:'Ready for the next send.',
    connecting:'Connecting to Spotify…',
    unavailable:'Open Soundpost, then check again.'
  };
  function add(key,label,spec){
    const field=document.createElement('label'), range=document.createElement('input');
    const amount=document.createElement('output');
    field.htmlFor=range.id='dip-'+key;
    range.disabled=spec.min===spec.max; range.type='range'; range.min=spec.min; range.max=spec.max; range.value=spec.value;
    amount.htmlFor.add(range.id);
    function show(){
      amount.textContent=range.value+(key==='db'?' dB':' ms');
      range.setAttribute('aria-valuetext',amount.textContent);
    }
    show();
    range.addEventListener('input',show);
    range.addEventListener('change',()=>update({[key]:Number(range.value)}));
    field.append(label,amount,range);
    inputs.append(field);
  }
  let pending=Promise.resolve(), ticket=0;
  function update(change={}){
    const id=++ticket, save=Object.keys(change).length>0;
    status.textContent=save?'Saving…':'Checking…';
    pending=pending.then(async()=>{
      const res=await fetch('/api/dip',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(change)});
      if(!res.ok)throw Error();
      const data=await res.json();
      if(ticket!==id)return;
      const active=panel.contains(document.activeElement)?document.activeElement.id:'';
      inputs.replaceChildren();
      const managed=data.controls && Object.values(data.controls).every(spec=>spec.min===spec.max);
      reset.hidden=!data.controls||managed;
      if(data.controls){
        for(const [key,label] of Object.entries(labels))add(key,label,data.controls[key]);
        if(active.startsWith('dip-'))document.getElementById(active)?.focus({preventScroll:true});
      }
      if(managed){status.textContent='Change volume and timing in Soundpost → App Access → Sound Player.';return;}
      const message=states[data.state]||'Check the audio settings in Soundpost.';
      status.textContent=(save?(data.controls?'Saved. ':'Couldn’t save. '):'')+message;
    }).catch(()=>{
      if(ticket!==id)return;
      inputs.replaceChildren(); reset.hidden=true;
      status.textContent=save?'Couldn’t save. Check again.':'Couldn’t reach Gong Room. Check again.';
    });
    return pending;
  }
  check.addEventListener('click',()=>update());
  reset.addEventListener('click',()=>update({reset:true}));
  panel.addEventListener('toggle',()=>{if(panel.open)update();});
  panel.hidden=false;
}
if(!offline)sendDip(document.getElementById('dip'));
