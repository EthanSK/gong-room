// Every sound comes from this website's own files and only plays when someone asks.
// Until this script loads, each gong is a plain link to its sound. — Claude Opus 5.6
const $ = selector => document.querySelector(selector);
const tracks = JSON.parse($('#catalogue').textContent);
const byId = new Map(tracks.map(track => [track.id, track]));
const links = [...document.querySelectorAll('[data-gong]')];
const linkFor = new Map(links.map(link => [link.dataset.gong, link]));
const hall = $('#hall'), stage = $('#stage'), great = $('#strike'), mallet = $('#mallet');
const player = $('#player'), stopButton = $('#stop'), volume = $('#volume'), spoken = $('#status');
const tools = $('#tools'), place = $('#place'), match = $('#match'), showAll = $('#all');
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const downloads = new Map(), buffers = new Map(), lastHits = new Map();
const ridges = landscape($('#ridges'));
let audio, ringing, selected, upcoming, frame = 0, request = 0;


// Sound

function openAudio() {
  if (audio) return audio;
  const context = new AudioContext({ latencyHint: 'interactive' });
  const meter = new AnalyserNode(context, { fftSize: 1024 });
  const output = new GainNode(context, { gain: volume.value / 100 });
  // Measure before the volume, so the hills still move when it's turned down.
  meter.connect(output).connect(context.destination);
  audio = { context, meter, output, samples: new Float32Array(meter.fftSize) };
  return audio;
}

// Keep each file once, and let a failed one be tried again.
function remember(store, key, make) {
  if (!store.has(key)) {
    const work = make();
    store.set(key, work);
    work.catch(() => store.delete(key));
  }
  return store.get(key);
}

const download = file => remember(downloads, file, async () => {
  const response = await fetch(`gongs/${file}.mp3`);
  if (!response.ok) throw new Error(`${file} returned ${response.status}`);
  return response.arrayBuffer();
});

const decode = file => remember(buffers, file, async () => {
  const bytes = await download(file);
  downloads.delete(file);
  return openAudio().context.decodeAudioData(bytes);
});

const anyOf = list => list[Math.floor(Math.random() * list.length)];

// Gong Room plays them the same way on your Mac: the other strike each time, at a
// pitch that's never too close to the last one.
function nextHit(track) {
  const last = lastHits.get(track.id), pitches = [];
  for (let cents = -track.cents; cents <= track.cents; cents++) {
    if (Math.abs(cents) >= 2 && (!last || Math.abs(cents - last.cents) >= Math.min(6, track.cents / 2))) pitches.push(cents);
  }
  return { index: last ? 1 - last.index : 0, cents: anyOf(pitches) };
}

// Start loading as someone reaches for a gong, so it answers the press at once.
function warm(track) {
  const { file } = track.hits[nextHit(track).index];
  if (!buffers.has(file)) download(file).catch(() => {});
}

// Pick from what's showing. If nothing is, any of them will do.
function nextRandom() {
  const shown = showing().map(link => byId.get(link.dataset.gong)), choices = shown.length ? shown : tracks;
  if (!choices.includes(upcoming) || upcoming === selected) {
    upcoming = anyOf(choices.filter(track => track !== selected)) ?? choices[0];
  }
  return upcoming;
}

// Each strike was measured before the site was built. This is one steady gain that never
// clips, so nothing is squashed and the tail keeps its shape. — Claude Opus 5.6
const matchedGain = take => 10 ** (match.value / 100 * take.gain / 20);

async function strike(track, at) {
  const token = ++request, hit = nextHit(track), take = track.hits[hit.index];
  selected = track;
  swing(linkFor.get(track.id).querySelector('.hang'), 7);
  hitGreatGong(at);
  stopButton.disabled = false;
  try {
    const { context, meter } = openAudio();
    // Safari only allows sound when resume() runs inside the press itself.
    const [buffer] = await Promise.all([decode(take.file), context.resume()]);
    if (token !== request) return;
    silence();
    const speed = 2 ** (hit.cents / 1200);
    const voice = new AudioBufferSourceNode(context, { buffer, playbackRate: speed });
    const level = new GainNode(context, { gain: matchedGain(take) }), fade = new GainNode(context);
    voice.connect(level).connect(fade).connect(meter);
    const now = ringing = { track, take, voice, level, fade, start: context.currentTime, length: buffer.duration / speed };
    voice.onended = () => { for (const node of [voice, level, fade]) node.disconnect(); if (ringing === now) finish(); };
    voice.start();
    lastHits.set(track.id, hit);
    stopButton.disabled = false;
    show(track, take);
    if (!frame) frame = requestAnimationFrame(draw);
  } catch (error) {
    if (token !== request) return;
    console.error(error);
    silence();
    stopButton.disabled = true;
    describe(track, `Couldn’t play ${track.name}.`, 'Check your connection and try again.');
    player.dataset.problem = '';
    spoken.textContent = `Couldn’t play ${track.name}. Check your connection and try again.`;
  }
}

// A short fade avoids a click when one gong takes over from another.
function silence() {
  if (!ringing) return;
  const { voice, fade } = ringing, now = audio.context.currentTime;
  fade.gain.setValueAtTime(1, now);
  fade.gain.linearRampToValueAtTime(0, now + .06);
  voice.stop(now + .065);
  finish();
}

function finish() {
  linkFor.get(ringing.track.id).classList.remove('ringing');
  ringing = null;
  stopButton.disabled = true;
  player.style.setProperty('--progress', 0);
}

function stop() {
  if (stopButton.disabled) return;
  ++request;
  silence();
  stopButton.disabled = true;
  spoken.textContent = 'Stopped.';
}


// What you see

function describe(track, name, about) {
  delete player.dataset.problem;
  hall.dataset.maker = player.dataset.maker = track.maker;
  ridges.recolour();
  $('#now-name').textContent = name;
  $('#now-about').textContent = about;
}

function show(track, take) {
  describe(track, track.name, `${track.about} · ${track.maker}`);
  linkFor.get(track.id).classList.add('ringing');
  const bars = take.wave.map((height, i) => `<rect x="${i * 4}" y="${16 - height}" width="2.4" height="${height * 2}" rx="1.2"/>`).join('');
  $('#wave').innerHTML = `<g>${bars}</g><g class="past">${bars}</g>`;
  spoken.textContent = `Playing ${track.name} by ${track.maker}.`;
  spread(linkFor.get(track.id).querySelectorAll('.halo'), 1.7);
  spread(great.querySelectorAll('.rings i'), 1.5);
  $('.shine').animate([{ opacity: .95 }, { opacity: .34 }], { duration: 1600, easing: 'ease-out' });
}

function draw(time) {
  frame = 0;
  let level = 0;
  if (ringing) {
    const { context, meter, samples } = audio;
    meter.getFloatTimeDomainData(samples);
    level = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
    player.style.setProperty('--progress', Math.min(1, (context.currentTime - ringing.start) / ringing.length));
  }
  const moving = ridges.step(level, time);
  if (ringing || moving) frame = requestAnimationFrame(draw);
}

// A pendulum that settles back to where it started.
function swing(element, degrees, turn = 'rotate') {
  if (calm.matches) return;
  const frames = Array.from({ length: 49 }, (_, i) => {
    const t = i / 48;
    const angle = degrees * Math.exp(-3.8 * t) * Math.sin(t * Math.PI * 8) * (1 - t);
    return { transform: `${turn}(${angle.toFixed(3)}deg)` };
  });
  element.animate(frames, { duration: 4200 });
}

function hitGreatGong(at) {
  swing(great.querySelector('.swing'), -11, 'rotateX');
  if (calm.matches) return;
  const box = stage.getBoundingClientRect(), gong = great.getBoundingClientRect(), radius = gong.width / 2;
  const x = (at?.x ?? gong.left + radius) - box.left, y = (at?.y ?? gong.top + radius) - box.top;
  // The mallet is 17% as wide as the gong, and its head is as tall as it is wide.
  const place = `translate(${x - radius * .17}px, ${y - radius * .17}px)`;
  mallet.animate([
    { transform: `${place} rotate(34deg)`, opacity: 0, easing: 'ease-in' },
    { transform: `${place} rotate(0deg)`, opacity: 1, offset: .16, easing: 'ease-out' },
    { transform: `${place} rotate(26deg)`, opacity: 1, offset: .62 },
    { transform: `${place} rotate(34deg)`, opacity: 0 },
  ], { duration: 620 });
}

function spread(rings, reach) {
  rings.forEach((ring, i) => ring.animate(
    [{ transform: 'none', opacity: .85 }, { transform: calm.matches ? 'none' : `scale(${reach})`, opacity: 0 }],
    { duration: 2200, delay: i * 380, easing: 'cubic-bezier(.15,.6,.4,1)' },
  ));
}

// The hills from the Gong Room page. The loudness you're hearing leaves the gong and
// travels out across them, so a long, slow beat becomes long, slow waves. — Claude Opus 5.6
function landscape(canvas) {
  const pen = canvas.getContext('2d'), loudness = new Float32Array(420);
  let width = 0, height = 0, gong = { x: 0, y: 0 }, colour = '', last = 0, clock = 0;

  function measure() {
    const box = canvas.getBoundingClientRect(), near = great.getBoundingClientRect();
    const scale = Math.min(2, devicePixelRatio || 1);
    ({ width, height } = box);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    pen.setTransform(scale, 0, 0, scale, 0, 0);
    gong = { x: near.left + near.width / 2 - box.left, y: near.top + near.width / 2 - box.top };
    paint();
  }

  function recolour() {
    colour = getComputedStyle(canvas).color;
    if (pen) paint();
  }

  function paint() {
    pen.clearRect(0, 0, width, height);
    pen.strokeStyle = colour;
    for (let line = 0; line < 34; line++) {
      const near = line / 33;
      pen.globalAlpha = .13 + near * .34;
      pen.lineWidth = .7 + near * .5;
      pen.beginPath();
      for (let x = -6; x <= width + 6; x += 6) {
        const u = x / width * 700;
        const hill = Math.sin(u * .015 - line * .052) * 20 + Math.sin(u * .028 + line * .038) * 11 + Math.cos(u * .007 - line * .075) * 27;
        const y = height * (.2 + near * .76) + hill * height / 420;
        const away = Math.hypot(x - gong.x, (y - gong.y) * 1.6);
        const heard = loudness[Math.min(loudness.length - 1, Math.round(away / 6))];
        pen.lineTo(x, y - heard * 170 * Math.sin(away * .052 - clock * 9));
      }
      pen.stroke();
    }
  }

  // Move at the same speed on every display, and stop once the hills are still.
  function step(level, time) {
    if (!pen || calm.matches) return false;
    const elapsed = Math.min(.1, last ? (time - last) / 1000 : 1 / 60);
    const steps = Math.max(1, Math.round(elapsed * 60));
    clock += elapsed;
    loudness.copyWithin(steps, 0);
    loudness.fill(level, 0, steps);
    const moving = loudness.some(value => value > .0008);
    if (!moving) loudness.fill(0);
    last = moving ? time : 0;
    paint();
    return moving;
  }

  if (pen) {
    colour = getComputedStyle(canvas).color;
    new ResizeObserver(measure).observe(canvas);
  }
  return { step, recolour };
}


// Controls

function setVolume() {
  $('#percent').value = `${volume.value}%`;
  volume.setAttribute('aria-valuetext', `${volume.value}%`);
  audio?.output.gain.setTargetAtTime(volume.value / 100, audio.context.currentTime, .012);
}

// A ringing gong follows the slider, so you can hear what matching does to it.
function setMatch() {
  $('#matched').value = `${match.value}%`;
  match.setAttribute('aria-valuetext', `${match.value}%`);
  ringing?.level.gain.setTargetAtTime(matchedGain(ringing.take), audio.context.currentTime, .012);
}

// Random and the arrow keys stay inside what's showing.
function showing() {
  return links.filter(link => !link.parentElement.hidden);
}

function sift() {
  const kind = $('#kinds input:checked').value;
  for (const link of links) {
    link.parentElement.hidden = Boolean(kind && link.dataset.kind !== kind || place.value && link.dataset.place !== place.value);
  }
  for (const set of document.querySelectorAll('.set')) {
    const count = set.querySelectorAll('li:not([hidden])').length;
    set.hidden = !count;
    set.querySelector('.rack-title span').textContent = count;
  }
  const count = showing().length;
  showAll.hidden = count === tracks.length;
  $('#found').textContent = showAll.hidden ? '' : count ? `${count} of ${tracks.length}` : 'None like that yet.';
}

// Turn a link into a button, but leave Command-click and friends to the browser.
function onPress(link, action) {
  link.setAttribute('role', 'button');
  link.draggable = false;
  link.addEventListener('click', event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    link.focus({ preventScroll: true });
    // A keyboard press has no position, so the mallet lands in the middle.
    action(event.detail ? { x: event.clientX, y: event.clientY } : undefined);
  });
  link.addEventListener('keydown', event => {
    if (event.key !== ' ') return;
    event.preventDefault();
    if (!event.repeat) action();
  });
}

document.addEventListener('keydown', event => {
  if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return;
  if (event.key === 'Escape') return stop();
  // Typing in the list of places jumps to a name.
  if (event.target === place) return;
  if (event.key.toLowerCase() === 'r' && selected) return void strike(selected);
  const direction = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  const shown = showing(), here = shown.indexOf(document.activeElement);
  if (!direction || here < 0) return;
  event.preventDefault();
  const next = shown[(here + direction + shown.length) % shown.length];
  next.focus();
  strike(byId.get(next.dataset.gong));
});

for (const link of links) {
  const track = byId.get(link.dataset.gong);
  onPress(link, () => strike(track));
  link.addEventListener('pointerdown', () => warm(track));
}
onPress(great, at => strike(nextRandom(), at));
$('#random').addEventListener('click', () => strike(nextRandom()));
for (const control of [great, $('#random')]) {
  for (const reach of ['pointerenter', 'focus']) control.addEventListener(reach, () => warm(nextRandom()));
}
stopButton.addEventListener('click', stop);
volume.addEventListener('input', setVolume);
volume.addEventListener('dblclick', () => { volume.value = volume.defaultValue; setVolume(); });
match.addEventListener('input', setMatch);
match.addEventListener('dblclick', () => { match.value = match.defaultValue; setMatch(); });
tools.addEventListener('change', event => { if (event.target !== match) sift(); });
showAll.addEventListener('click', () => {
  const all = $('#kinds input');
  all.checked = true;
  place.value = '';
  sift();
  // The button has gone, so move to where the choice now is.
  all.focus();
});
addEventListener('pagehide', stop);

for (const button of document.querySelectorAll('[data-copy]')) {
  button.hidden = false;
  button.addEventListener('click', async () => {
    const text = document.getElementById(button.dataset.copy);
    try {
      await navigator.clipboard.writeText(text.textContent);
      button.textContent = 'Copied';
      spoken.textContent = 'Copied.';
    } catch {
      // Without clipboard access, select it so Command-C works.
      getSelection().selectAllChildren(text);
      button.textContent = 'Selected';
      spoken.textContent = 'Selected. Press Command-C to copy.';
    }
    setTimeout(() => { button.textContent = 'Copy'; }, 2000);
  });
}

// A browser can bring back earlier choices on reload, so read them rather than assume.
setVolume();
setMatch();
sift();
player.hidden = tools.hidden = false;
document.documentElement.classList.add('js');
