/* Ask Home Assistant: its voice assistant (Assist) on the start page, typed or spoken. */
import { dialog, icon } from '../../api/auth/frame.js';
import { h } from '../../api/auth/ui.js';
import { api, S } from './core.js';

/* The server is the bridge (iostart/homeassistant/assist.py): a typed question goes to api/ha/assist, a spoken one to
   api/ha/assist/audio as 16 kHz 16-bit mono sound, and the answer comes back as words, with the address of the spoken
   answer when Settings lets it speak. The browser records with the Web Audio API (the microphone needs https), stops
   by itself after a pause, and plays the answer through the same audio context, which the tap that started it all
   has unlocked. */
const RATE = 16000;
const QUIET_MS = 1100;     // this long without a word after some: the question is over
const NOTHING_MS = 7000;   // no word at all for this long: nobody is asking
const LONGEST_MS = 20000;

/** Whether the assistant is offered: Home Assistant is set up and an admin has not switched it off. Asked once when
    nothing on the page has asked yet (the Home card and the wall keep S.ha fresh otherwise). */
export async function assistReady() {
  if (S.ha === undefined) { try { const d = await api('api/ha'); S.ha = d.enabled ? d : false; } catch { return false; } }
  return !!(S.ha && S.ha.assist);
}
export const canListen = () => !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && (window.AudioContext || window.webkitAudioContext));

/** A microphone button that opens the panel listening; hidden until the assistant is known to be on. `cls`: its look. */
export function assistButton(cls = 'iconbtn', opts = {}) {
  const b = h('button', { class: `${cls} assistbtn`, type: 'button', hidden: true, title: 'Ask Home Assistant', 'aria-label': 'Ask Home Assistant', onclick: (e) => { e.preventDefault(); e.stopPropagation(); assistOpen({ listen: canListen(), ...opts }); } }, icon('mic', opts.small ? 's' : undefined));
  assistReady().then((on) => { b.hidden = !on; });
  return b;
}

/** The sound of the microphone until a pause: {done: Promise<Int16Array | null>, stop()}. null: nothing was said. */
async function listen(ctx, onLevel) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  const src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1), mute = ctx.createGain();
  mute.gain.value = 0;  // the processor only runs when it leads somewhere; nothing of the microphone is played back
  const parts = [];
  let floor = 0.01, spoke = 0, quiet = 0, total = 0, over = false, finish;
  const done = new Promise((r) => { finish = r; });
  const end = (keep) => {
    if (over) return;
    over = true;
    proc.onaudioprocess = null;
    try { src.disconnect(); proc.disconnect(); mute.disconnect(); } catch { /* already apart */ }
    stream.getTracks().forEach((t) => t.stop());
    finish(keep && spoke ? toPcm(parts, ctx.sampleRate) : null);
  };
  proc.onaudioprocess = (e) => {
    const d = e.inputBuffer.getChannelData(0), ms = (d.length / ctx.sampleRate) * 1000;
    parts.push(new Float32Array(d));
    let sum = 0;
    for (let i = 0; i < d.length; i++) sum += d[i] * d[i];
    const rms = Math.sqrt(sum / d.length);
    total += ms;
    if (total < 400 && !spoke) floor = Math.max(floor, Math.min(rms * 1.5, 0.05));  // the room's own noise, measured first
    const loud = rms > Math.max(0.015, floor * 2.2);
    if (loud) { spoke += ms; quiet = 0; } else quiet += ms;
    onLevel(Math.min(1, rms * 8), spoke > 0);
    if ((spoke > 150 && quiet > QUIET_MS) || (!spoke && total > NOTHING_MS) || total > LONGEST_MS) end(true);
  };
  src.connect(proc); proc.connect(mute); mute.connect(ctx.destination);
  return { done, stop: () => end(true), drop: () => end(false) };
}
/** What was recorded (floats at the browser's rate) as 16-bit samples at 16 kHz: each one the mean of those it covers. */
function toPcm(parts, from) {
  const n = parts.reduce((a, p) => a + p.length, 0), all = new Float32Array(n);
  let at = 0;
  for (const p of parts) { all.set(p, at); at += p.length; }
  const step = from / RATE, out = new Int16Array(Math.floor(n / step));
  for (let i = 0; i < out.length; i++) {
    const a = Math.floor(i * step), b = Math.max(a + 1, Math.min(n, Math.floor((i + 1) * step)));
    let s = 0;
    for (let j = a; j < b; j++) s += all[j];
    const v = Math.max(-1, Math.min(1, s / (b - a)));
    out[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  return out;
}

/** The panel: what was asked and answered, a box to type in, the microphone. {text}: ask that at once; {listen}:
    start listening at once (the tap that opened it allows the microphone and the sound). */
export function assistOpen({ text = '', listen: hear = false, big = false } = {}) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  let ctx = null, rec = null, playing = null, conversation = '', busy = false, open = true;
  const audio = () => { if (!ctx && Ctx) ctx = new Ctx(); if (ctx && ctx.state === 'suspended') ctx.resume().catch(() => {}); return ctx; };
  const log = h('div', { class: 'aslog', 'aria-live': 'polite' });
  const status = h('div', { class: 'asstatus muted small' });
  const inp = h('input', { class: 't', type: 'text', placeholder: 'Turn off the kitchen lights', autocomplete: 'off', maxlength: 500, 'aria-label': 'Ask Home Assistant' });
  const mic = h('button', { class: 'iconbtn asmic', type: 'button', title: 'Speak', 'aria-label': 'Speak', hidden: !canListen() }, icon('mic'));
  const go = h('button', { class: 'pillbtn noic primary', type: 'button' }, 'Ask');
  const say = (who, words) => { const b = h('div', { class: `asline ${who}` }, words); log.append(b); log.scrollTop = log.scrollHeight; return b; };
  const state = (s) => { status.textContent = s || ''; };
  const hush = () => { if (playing) { try { playing.stop(); } catch { /* ended */ } playing = null; } };
  const play = async (url) => {
    const c = audio();
    if (!c) return;
    try {
      const buf = await c.decodeAudioData(await (await fetch(new URL(url, document.baseURI), { credentials: 'same-origin' })).arrayBuffer());
      if (!open) return;
      hush();
      const node = c.createBufferSource();
      node.buffer = buf; node.connect(c.destination);
      await new Promise((r) => { node.onended = r; playing = node; node.start(); });
      if (playing === node) playing = null;
    } catch { /* no sound: the words are on the screen */ }
  };
  const answer = async (ask, spoken) => {
    busy = true; go.disabled = true; state('Asking Home Assistant…');
    let d = null;
    try { d = await ask(); } catch (e) { if (open) say('err', e.message); }
    busy = false; go.disabled = false; state('');
    if (!open || !d) return;
    conversation = d.conversation || conversation;
    if (spoken && d.heard) say('me', d.heard);
    say('ha', d.said || 'Done.');
    if (d.audio) await play(d.audio);
    if (open && d.more && spoken) start();  // it asked something back: the answer, the same way
  };
  const send = (q) => {
    q = (q || '').trim();
    if (!q || busy) return;
    stop(false); hush(); audio();
    inp.value = '';
    say('me', q);
    answer(() => api('api/ha/assist', { json: { text: q, conversation, speak: !!(S.ha && S.ha.assistSpeak) } }), false);
  };
  const stop = (keep) => { if (rec) { const r = rec; rec = null; if (keep) r.stop(); else { r.dropped = true; r.drop(); } } mic.classList.remove('on'); mic.style.removeProperty('--lvl'); };
  const start = async () => {
    if (busy || rec || !canListen()) return;
    hush();
    const c = audio();
    state('Listening…'); mic.classList.add('on');
    let r;
    try { r = await listen(c, (lvl, spoke) => { mic.style.setProperty('--lvl', lvl.toFixed(2)); if (spoke && rec) state('Listening… tap the microphone when done'); }); }
    catch (e) { mic.classList.remove('on'); state(''); say('err', e && e.name === 'NotAllowedError' ? 'The microphone is not allowed for this page: allow it in the browser, or type instead.' : 'No microphone found: type instead.'); return; }
    if (!open) { r.drop(); return; }
    rec = r;
    const pcm = await r.done;
    if (rec === r) rec = null;
    mic.classList.remove('on'); mic.style.removeProperty('--lvl'); state('');
    if (!open || r.dropped) return;
    if (!pcm) { say('err', 'I did not hear anything.'); return; }
    const p = new URLSearchParams({ rate: RATE, conversation, speak: S.ha && S.ha.assistSpeak ? '1' : '0' });
    answer(() => api(`api/ha/assist/audio?${p}`, { method: 'POST', body: pcm.buffer, headers: { 'Content-Type': 'application/octet-stream' } }), true);
  };
  mic.onclick = () => { if (rec) stop(true); else start(); };
  go.onclick = () => send(inp.value);
  inp.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); send(inp.value); } };
  const body = h('div', { class: 'assist' }, log, status, h('div', { class: 'asrow' }, mic, inp, go));
  dialog('Ask Home Assistant', body, [{ label: 'Done', value: true }], `assistdlg${big ? ' big' : ''}`, { focus: hear ? '.asmic' : 'input' }).then(() => {
    open = false;
    stop(false);
    hush();
    if (ctx) ctx.close().catch(() => {});
  });
  if (text) send(text); else if (hear) start();
}
