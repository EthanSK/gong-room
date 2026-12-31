// Star a sound here to use it on Codex sends. Optional preview variation alternates two
// strikes and varies the pitch slightly. — GPT-6.3 Astra
const q = s => document.querySelector(s);
const stopButton=q('#stop'), variant=q('#vary'), volume=q('#volume'), filter=q('#filter');
const statusLine=q('#status'), rows=new Map(), takes=new Map(), cache=new Map();
const offline=location.protocol==='file:';
const matchLevel=loudnessControl({online:!offline,refresh(){
  if(active)active.gain.gain.setTargetAtTime(matchLevel.gain(active.gainDb),audioContext.currentTime,.012);
}});
let audioContext, output, active, selected, frame, request=0, bundled;
const starPath='<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 2.3l3.04 6.15 6.8 1-4.92 4.8 1.16 6.77L12 17.82l-6.08 3.2 1.16-6.77-4.92-4.8 6.8-1z"/></svg>';
const playIcon='<svg aria-hidden="true" viewBox="0 0 16 16"><path d="M3 2a1 1 0 0 1 1.53-.85l9.1 6a1 1 0 0 1 0 1.7l-9.1 6A1 1 0 0 1 3 14Z"/></svg>';
const hitIcon='<svg aria-hidden="true" viewBox="0 0 16 16"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" d="M1 6v4m4-7v10M9 1v14m4-10v6"/></svg>';
const lengthMatch=lengthSwitch();
const stars=new Set(), pending=new Set();
const designer=t=>t.maker;
const shuffle=q('#shuffle'), state=q('#save-state'), retry=q('#retry');
const updates=offline||!window.BroadcastChannel ? null : new BroadcastChannel('gong-room-stars');
let reading=0, ready=false;
const sendModes=q('#send-mode'), sendState=q('#send-state');
let savingMode=false;

// The local hook reads this choice on the next send, even with this page closed. — GPT-6.3 Astra
function showSendMode(mode){
  if(savingMode||mode===undefined)return;
  sendModes.hidden=false;
  for(const input of sendModes.querySelectorAll('input'))input.checked=input.value===mode;
  sendState.textContent=mode===null?'Couldn’t read your setting. Choose again.':'';
}

sendModes.addEventListener('change',async event=>{
  const mode=event.target.value;
  ++reading;
  savingMode=true;
  sendState.textContent='Saving…';
  const inputs=sendModes.querySelectorAll('input');
  for(const input of inputs)input.disabled=input!==event.target;
  try{
    const result=await fetch('/api/send-mode',{method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({mode}),
      signal:AbortSignal.timeout(5000)});
    if(!result.ok||(await result.json()).sendMode!==mode)throw Error();
    sendState.textContent='Saved on this Mac';
    updates?.postMessage('changed');
  }catch{
    event.target.checked=false;
    sendState.textContent='Couldn’t confirm. Reload to check.';
  }finally{
    savingMode=false;
    for(const input of inputs)input.disabled=false;
  }
});

async function changeStar(track){
  if(!ready || pending.has(track.id))return;
  pending.add(track.id);
  ++reading;
  const starred=!stars.has(track.id);
  state.textContent='Saving…';
  redraw();
  try{
    // Each edit names just one sound so another tab's choices survive.
    const result=await fetch('/api/stars',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:track.id,starred}),keepalive:true,
      signal:AbortSignal.timeout(5000)
    });
    if(!result.ok)throw Error();
    const saved=await result.json();
    if(saved.stars.includes(track.id)!==starred)throw Error();
    if(starred)stars.add(track.id);else stars.delete(track.id);
    updates?.postMessage('changed');
  }catch{
    showError('Couldn’t confirm your changes. Reload stars to check.');
  }finally{
    pending.delete(track.id);
    redraw();
    if(rows.get(track.id).hidden)filter.focus();
    if(!pending.size&&ready)await refreshStars();
  }
}

async function refreshStars(){
  if(offline){
    state.textContent='Offline preview';
    q('#hint').textContent='Use the local Gong Room page to change your Codex sounds.';
    redraw();
    return;
  }
  if(pending.size)return;
  const token=++reading;
  try{
    const result=await fetch('/api/stars',{cache:'no-store',signal:AbortSignal.timeout(5000)});
    if(!result.ok)throw Error();
    const {stars:ids,defaults,amount,length,sendMode}=await result.json();
    if(token!==reading)return;
    showSendMode(sendMode);
    matchLevel.receive(amount);
    lengthMatch.receive(length);
    if(ids!==null&&!Array.isArray(ids))throw Error();
    stars.clear();
    for(const id of ids||[])if(rows.has(id))stars.add(id);
    ready=true;
    retry.hidden=true;
    state.textContent=ids===null?'Using the previous '+defaults.length+' until your first star':
      stars.size===0?'No stars. Send sounds are off.':
      stars.size===1?'Saved · 1 send sound':'Saved · '+stars.size+' send sounds';
    redraw();
  }catch{
    if(token===reading)showError('Couldn’t load stars.');
  }
}

function showError(message){
  ready=false;
  state.textContent=message;
  retry.hidden=false;
  redraw();
}

function playRandom(){
  const available=tracks.filter(t=>!rows.get(t.id).hidden);
  const choices=available.length>1?available.filter(t=>t!==selected):available;
  if(choices.length)strike(choices[Math.floor(Math.random()*choices.length)]);
}

async function strike(track) {
  const token=++request;
  try {
    if(!audioContext){
      audioContext=new AudioContext({latencyHint:'interactive'});
      output=audioContext.createGain();
      output.gain.value=Number(volume.value)/100;
      output.connect(audioContext.destination);
    }
    const choice=chooseHit(track);
    const take=track.strikes[choice.index];
    const speed=2**(choice.cents/1200);
    stopButton.disabled=false;
    const [,buffer]=await Promise.all([audioContext.resume(),decode(take.file)]);
    if(token!==request)return;
    if(rows.get(track.id).hidden){stopPreview();return;}
    fadePrevious();
    takes.set(track.id,choice);
    const voice=audioContext.createBufferSource(), gain=audioContext.createGain();
    voice.buffer=buffer;
    voice.playbackRate.value=speed;
    gain.gain.value=matchLevel.gain(take.gainDb);
    voice.connect(gain).connect(output);
    const duration=buffer.duration/speed, start=audioContext.currentTime;
    const row=rows.get(track.id);
    const state=active={track,voice,gain,row,start,duration,gainDb:take.gainDb};
    voice.onended=()=>{
      voice.disconnect();
      gain.disconnect();
      if(active===state)endPlayback();
    };
    voice.start(start);
    if(selected && selected!==track)rows.get(selected.id).querySelector('.details').hidden=true;
    selected=track;
    showHit(row,track,choice,duration);
    updateProgress();
  } catch(error) {
    if(token!==request)return;
    stopPreview();
    statusLine.classList.remove('sr');
    statusLine.textContent='Couldn’t play '+track.name+'. Try opening the saved page again.';
    console.error(error);
  }
}

function chooseHit(track){
  if(!variant.checked)return {index:0,cents:0};
  return varyStrike(track.strikes,track.cents,takes.get(track.id));
}

function stopPreview(){
  ++request;
  fadePrevious();
  stopButton.disabled=true;
}

function fadePrevious(){
  if(!active)return;
  // A short fade avoids a click when changing sounds.
  const now=audioContext.currentTime;
  active.gain.gain.cancelScheduledValues(now);
  active.gain.gain.setValueAtTime(active.gain.gain.value,now);
  active.gain.gain.linearRampToValueAtTime(0,now+.062);
  active.voice.stop(now+.065);
  endPlayback();
}

function endPlayback(){
  cancelAnimationFrame(frame);
  const {row}=active;
  row.classList.remove('playing');
  row.style.setProperty('--progress',0);
  row.querySelector('.disc').innerHTML=playIcon;
  q('.hero-gong').classList.remove('ringing');
  active=null;
  statusLine.textContent='Playback stopped.';
  stopButton.disabled=true;
}

function updateProgress(){
  if(!active)return;
  const {start,row,duration}=active;
  row.style.setProperty('--progress',Math.min(1,(audioContext.currentTime-start)/duration));
  frame=requestAnimationFrame(updateProgress);
}

function showHit(row,track,choice,duration){
  const take=track.strikes[choice.index], detail=row.querySelector('.details');
  const pitch=choice.cents===0?'original pitch':(choice.cents>0?'+':'−')+(100*Math.abs(2**(choice.cents/1200)-1)).toFixed(1)+'% pitch';
  const description='Strike '+(choice.index?'B':'A')+' · '+pitch;
  row.style.setProperty('--tail',duration+'s');
  row.classList.add('playing');
  row.querySelector('.disc').innerHTML=hitIcon;
  row.querySelector('.length').textContent=duration.toFixed(1)+'s';
  row.querySelector('.wave').innerHTML=bars(take.wave);
  detail.hidden=false;
  detail.querySelector('span').textContent=description;
  for(const link of detail.querySelectorAll('a')){
    const ext=link.textContent.toLowerCase();
    link.href=source(take.file,ext);
    link.download=take.file+'.'+ext;
    link.title='Download '+track.name+', strike '+(choice.index?'B':'A')+' at its original pitch ('+link.textContent+')';
    link.setAttribute('aria-label',link.title);
  }
  q('.hero-gong').classList.add('ringing');
  statusLine.classList.add('sr');
  statusLine.textContent='Playing '+designer(track)+' '+track.name+'. '+description;
  stopButton.disabled=false;
}

function source(name,format){
  if(format==='mp3'&&offline){
    bundled??=JSON.parse(q('#audio-data').textContent);
    return 'data:audio/mpeg;base64,'+bundled[name];
  }
  return 'Strikes/'+name+'.'+format;
}

async function decode(name){
  if(cache.has(name))return cache.get(name);
  const load=(async()=>{
    // Use full quality WAV on localhost. The portable HTML needs no server.
    if(!offline){
      try {
        const response=await fetch(source(name,'wav'));
        if(response.ok)return await audioContext.decodeAudioData(await response.arrayBuffer());
      }catch(e){/* The local server may have closed since this page loaded. */}
    }
    bundled??=JSON.parse(q('#audio-data').textContent);
    return audioContext.decodeAudioData(Uint8Array.from(atob(bundled[name]),c=>c.charCodeAt(0)).buffer);
  })();
  cache.set(name,load);
  try{return await load;}catch(error){cache.delete(name);throw error;}
}

function createRow(t){

  const row=document.createElement('article');
  row.className='track';
  row.dataset.maker=designer(t);
  row.innerHTML='<button class="strike"><span class="num">'+String(t.number).padStart(2,'0')+'</span>'+
    '<span class="disc">'+playIcon+'</span><span class="meta"><strong>'+t.name+
    (t.new?'<span class="new">New</span>':'')+'</strong><small><span class="maker">'+designer(t)+'</span> · '+t.subtitle+'</small></span>'+
    '<svg aria-hidden="true" class="wave" viewBox="0 0 144 32" preserveAspectRatio="none">'+bars(t.strikes[0].wave)+'</svg>'+
    '<span class="length">'+t.strikes[0].duration.toFixed(1)+'s</span></button>'+
    '<button class="star">'+starPath+'</button><div hidden class="details"><span></span><a>WAV</a><a>MP3</a></div>';
  const button=row.querySelector('.strike'), star=row.querySelector('.star');
  button.title='Play '+t.name+' by '+designer(t)+' (R to repeat)';
  button.setAttribute('aria-label','Play '+t.name+' by '+designer(t));
  button.addEventListener('click',()=>strike(t));
  star.setAttribute('aria-label','Star '+t.name);
  star.addEventListener('click',()=>changeStar(t));
  q('#sounds').append(row);
  rows.set(t.id,row);
}

function redraw(){
  const filtered=filter.getAttribute('aria-pressed')==='true';
  filter.title=filtered?'Show all sounds':'Show only starred sounds';
  q('#count').textContent=stars.size;
  q('#heading').textContent=filtered?'Starred sounds':'All '+tracks.length+' sounds';
  q('#empty').hidden=!filtered||stars.size>0;
  filter.disabled=!ready&&!filtered;
  for(const t of tracks){
    const row=rows.get(t.id), star=row.querySelector('.star');
    const saved=stars.has(t.id);
    row.hidden=filtered&&!saved;
    star.setAttribute('aria-pressed',String(saved));
    star.disabled=!ready||pending.has(t.id);
    star.title=(saved?'Remove from send sounds — ':'Use for Codex sends — ')+t.name;
  }
  shuffle.disabled=filtered&&!stars.size;
  if(selected && rows.get(selected.id).hidden)stopPreview();
}

function bars(heights){
  return heights.map((h,i)=>'<rect fill="currentColor" x="'+(3*i)+'" y="'+(16-h)+'" width="1.8" height="'+(2*h)+'" rx=".9"/>').join('');
}
function setVolume(){
  const value=Number(volume.value);
  q('#percent').value=value+'%';
  volume.style.setProperty('--fill',value+'%');
  if(output)output.gain.setTargetAtTime(value/100,audioContext.currentTime,.012);
}
function shortcuts(e){
  if(e.altKey||e.metaKey||e.ctrlKey||e.repeat)return;
  if(e.key==='Escape'){stopPreview();return;}
  if(sendModes.contains(e.target))return;
  if(e.target instanceof HTMLInputElement&&e.target.type==='range'&&e.key.startsWith('Arrow'))return;
  const visible=tracks.filter(t=>!rows.get(t.id).hidden);
  const current=visible.includes(selected)?selected:visible[0];
  if(!current)return;
  let next;
  if(e.key.toLowerCase()==='s'){
    const focused=visible.find(t=>rows.get(t.id).contains(e.target));
    const track=focused||(visible.includes(selected)?selected:null);
    if(track){e.preventDefault();changeStar(track);}
    return;
  }
  if(e.key.toLowerCase()==='r')next=current;
  if(['ArrowDown','ArrowUp','ArrowRight','ArrowLeft'].includes(e.key)){
    const forward=e.key==='ArrowDown'||e.key==='ArrowRight';
    const index=visible.indexOf(selected);
    next=visible[index<0?(forward?0:visible.length-1):(index+(forward?1:-1)+visible.length)%visible.length];
  }
  if(next){
    e.preventDefault();
    const button=rows.get(next.id).querySelector('.strike');
    button.focus({preventScroll:true});
    button.scrollIntoView({block:'nearest'});
    strike(next);
  }
}

q('.star-icon').innerHTML=starPath;
retry.addEventListener('click',refreshStars);
q('#all').addEventListener('click',()=>{filter.click();filter.focus();});
updates?.addEventListener('message',refreshStars);
window.addEventListener('focus',refreshStars);
window.addEventListener('pageshow',e=>{if(e.persisted)refreshStars();});
tracks.forEach(createRow);
shuffle.addEventListener('click',playRandom);
stopButton.addEventListener('click',stopPreview);
volume.addEventListener('input',setVolume);
volume.addEventListener('dblclick',()=>{volume.value=volume.defaultValue;setVolume();});
filter.addEventListener('click',()=>{
  filter.setAttribute('aria-pressed',filter.getAttribute('aria-pressed')!=='true'?'true':'false');
  redraw();
});
window.addEventListener('keydown',shortcuts);
window.addEventListener('pagehide',stopPreview);
setVolume();
redraw();
refreshStars();
