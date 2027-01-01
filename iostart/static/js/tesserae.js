/* Settings › Tesserae (admins): the Tesserae the suite runs for the e-ink panels (iostart/tesserae): how it is, where
   its own pages are, its admin sign-in, its screens, the app a Samsung EM32DX fetches from the suite, its weather, and
   the suite's shared calendars as its feeds. */
import { addIcons, confirmDialog, fail, fill, icon, toast } from '../../api/auth/frame.js';
import { h } from '../../api/auth/ui.js';
import { api, S } from './core.js';

addIcons({
  open: 'M19 19H5V5h7V3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14c1.1 0 2-.9 2-2v-7h-2v7zM14 3v2h3.59l-9.83 9.83 1.41 1.41L19 6.41V10h2V3h-7z',
  restart: 'M17.65 6.35A7.96 7.96 0 0 0 12 4a8 8 0 1 0 7.73 10h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z',
});
const STAGE = { off: 'Not running', installing: 'Being put in place', starting: 'Starting', up: 'Running', down: 'Stopped', failed: 'Not running', elsewhere: 'Runs elsewhere' };
let timer = null;
const here = () => location.hash.startsWith('#/settings/tesserae');

/** Where its own pages are: what the server knows, else this page's host at Tesserae's port (never through a proxy's
    HTTPS name, where that port is not served). */
const address = (o) => o.address || (location.protocol === 'http:' ? `http://${location.hostname}:${o.port}` : null);

export async function setTesserae(el) {
  const state = h('div'), cals = h('div');
  el.append(state, cals);
  clearTimeout(timer);
  let looked = false;   // the screens are asked of Tesserae once per visit: each ask shows there as an agent at work
  let last = null;
  const draw = async () => {
    if (!here() || !state.isConnected) return;
    let o;
    try { o = last = await api(looked ? 'api/tesserae/overview?screens=0' : 'api/tesserae/overview'); looked = true; } catch (e) { fill(state, h('p', { class: 'warn' }, e.message)); return; }
    const at = address(o);
    const busy = ['installing', 'starting'].includes(o.stage);
    const bad = !!o.error && !busy;
    fill(state,
      h('div', { class: 'box' }, h('h2', null, icon('wall'), 'Tesserae'),
        h('p', { class: 'muted' }, 'Tesserae draws the dashboards of the e-ink panels. The suite installs it, runs it and keeps it up to date; a dashboard is built on Tesserae’s own pages, from its widgets and the suite’s (their names begin with ioSuite).'),
        h('div', { class: `tsstate s-${o.stage}${bad ? ' bad' : ''}` }, h('span', { class: 'dot' }), h('b', null, STAGE[o.stage] || o.stage),
          o.stage === 'off' ? null : h('span', { class: 'muted' }, o.elsewhere ? at : `Tesserae ${o.version}, ${o.own ? at : `port ${o.port}`}`)),
        o.stage === 'off' ? h('p', { class: 'muted' }, 'Settings › This app: Tesserae: run it on this machine.') : null,
        busy && o.step ? h('p', { class: 'muted' }, o.step, o.stage === 'installing' ? '. The first time takes a few minutes: its packages and its browser come down.' : '') : null,
        o.error ? h('p', { class: 'warn' }, o.error) : null,
        o.updating ? h('p', { class: 'muted' }, `Tesserae ${o.updating} is being put in place${o.step ? ` (${o.step})` : ''}. This one runs on until it is ready. A few minutes.`) : null,
        o.updateError && !o.updating ? h('p', { class: 'warn' }, o.updateError) : null,
        o.newest && !o.updating ? h('p', { class: 'tsupdate' }, h('b', null, `Tesserae ${o.newest} is out. `),
          h('a', { href: o.newestUrl, target: '_blank', rel: 'noopener' }, 'What is new'), ' ',
          h('button', { class: 'pillbtn primary', disabled: busy, onclick: update }, `Update to ${o.newest}`)) : null,
        o.stage === 'off' ? null : h('div', { class: 'tsbtns' },
          at && ['up', 'elsewhere'].includes(o.stage) ? h('a', { class: 'pillbtn primary', href: at, target: '_blank', rel: 'noopener' }, icon('open', 's'), 'Open Tesserae') : null,
          o.elsewhere ? null : h('button', { class: 'pillbtn', disabled: busy, onclick: () => restart(false) }, icon('restart', 's'), 'Start it again'),
          o.elsewhere ? null : h('button', { class: 'pillbtn', disabled: busy, onclick: () => restart(true) }, 'Put its program in place again')),
        !at && o.stage === 'up' ? h('p', { class: 'muted small' }, `Its own pages are at this machine’s address in your network, port ${o.port}. When it has a name of its own (a reverse proxy’s), give it under Settings › This app.`) : null),
      ['up', 'elsewhere'].includes(o.stage) ? signInBox(o, again) : null,
      o.screens ? screensBox(o) : null,
      o.panel ? panelBox(o, again) : null,
      o.weather ? weatherBox(o.weather) : null,
      !o.elsewhere && o.lines.length ? h('div', { class: 'box' }, h('h2', null, icon('list'), 'What it said last'), h('pre', { class: 'tslines' }, o.lines.join('\n'))) : null);
    const pre = state.querySelector('.tslines'); if (pre) pre.scrollTop = pre.scrollHeight;
    clearTimeout(timer);
    timer = setTimeout(draw, busy || o.updating ? 2000 : 15000);
  };
  const again = () => { clearTimeout(timer); timer = setTimeout(draw, 800); };
  const update = async () => {
    if (!await confirmDialog(`Update to Tesserae ${last.newest}`, 'The new version is fetched and installed beside this one, then Tesserae is started again on it. Its dashboards, screens and settings are kept. The suite’s widgets and weather were run against the version it installs first; a newer one usually works the same.', 'Update')) return;
    try { await api('api/tesserae/update', { method: 'POST' }); toast('Fetching the new version'); again(); } catch (e) { fail(e); }
  };
  const restart = async (reinstall) => {
    if (reinstall && !await confirmDialog('Put its program in place again', 'Tesserae is stopped, fetched and installed again, then started. Its dashboards, screens and settings are kept. A few minutes.', 'Do it')) return;
    try { await api('api/tesserae/restart', { method: 'POST', json: { reinstall } }); toast(reinstall ? 'Putting it in place again' : 'Starting it again'); again(); } catch (e) { fail(e); }
  };
  await draw();
  if (last && ['up', 'elsewhere'].includes(last.stage)) await calendars(cals);
}

function signInBox(o, again) {
  const shown = h('span', { class: 'tssecret' });
  const reveal = h('button', { class: 'pillbtn tiny noic', onclick: async () => {
    try { shown.textContent = (await api('api/tesserae/password')).password || '(none)'; reveal.hidden = true; } catch (e) { fail(e); }
  } }, 'Show');
  return h('div', { class: 'box' }, h('h2', null, icon('key'), 'Its sign-in'),
    o.password
      ? h('p', null, 'Tesserae has one admin, with a password of its own', o.elsewhere ? '' : ', which the suite made when it first started it', '. ',
        S.user.suiteAdmin ? ['Password: ', shown, ' ', reveal] : 'A suite admin can show it here.')
      : h('p', { class: 'muted' }, 'The suite does not know Tesserae’s admin password. Type it under Settings › Keys to let the suite add calendars for you.'),
    o.signIn ? h('p', { class: 'warn' }, o.signIn) : null,
    o.signIn && !o.elsewhere && S.user.suiteAdmin ? h('div', { class: 'tsbtns' }, h('button', { class: 'pillbtn', onclick: async () => {
      if (!await confirmDialog('A new admin password', 'Tesserae is stopped, its admin password cleared, and started again with a new one the suite makes and keeps. Its dashboards, screens and settings stay. Whoever is signed in to Tesserae signs in again.', 'Make a new one')) return;
      try { await api('api/tesserae/password/new', { method: 'POST' }); toast('Starting it again with a new password'); again(); } catch (e) { fail(e); }
    } }, icon('key', 's'), 'Make a new password')) : null,
    o.elsewhere && !o.token ? h('p', { class: 'warn' }, 'A Tesserae that runs elsewhere asks for a token: make one on its Agent page and type it under Settings › Keys.') : null);
}

function screensBox(o) {
  return h('div', { class: 'box' }, h('h2', null, icon('wall'), 'Its screens'),
    o.screens.length
      ? h('div', { class: 'tsrows' }, o.screens.map((d) => h('div', { class: 'r' }, h('span', { class: 'nm' }, d.name), h('span', { class: 'muted small' }, d.width && d.height ? `${d.width} × ${d.height}` : ''))))
      : h('p', { class: 'muted' }, 'None yet. A screen is added on Tesserae’s own pages (Devices), where it shows a code to type on the panel.'));
}

// the app of a Samsung EM32DX, kept by the suite for the panel to fetch (iostart/tesserae/em32dx.py)
const SAMSUNG = 'samsung_em32dx';
/** Whether version a ("0.1.8") is after b. */
const newer = (a, b) => {
  const x = String(a || '').split('.').map(Number), y = String(b || '').split('.').map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0);
  return false;
};
/** "just now", "5 minutes ago", "3 hours ago", "2 days ago", else the day. */
const ago = (sec) => {
  const s = Math.max(0, Date.now() / 1000 - sec), n = (v, w) => `${v} ${w}${v === 1 ? '' : 's'} ago`;
  if (s < 90) return 'just now';
  if (s < 3600) return n(Math.round(s / 60), 'minute');
  if (s < 86400) return n(Math.round(s / 3600), 'hour');
  if (s < 14 * 86400) return n(Math.round(s / 86400), 'day');
  return `on ${new Date(sec * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })}`;
};
const kb = (n) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`);

function panelBox(o, again) {
  const p = o.panel;
  const panels = (o.screens || []).filter((d) => d.kind === SAMSUNG);
  const at = p.address || (location.protocol === 'http:' ? location.origin + p.path : null);
  /** What one panel is at, beside the version kept here for it. */
  const told = (d) => {
    if (!d.app) return h('span', { class: 'muted small' }, 'has not said which version it runs');
    if (p.published && newer(p.version, d.app)) return h('span', { class: 'small' }, `runs ${d.app}: takes ${p.version} the next time it wakes`);
    if (p.published && newer(d.app, p.version)) return h('span', { class: 'muted small' }, `runs ${d.app}, newer than the one kept here`);
    return h('span', { class: p.published ? 'tsok small' : 'muted small' }, `runs ${d.app}`);
  };
  const pick = h('input', { type: 'file', accept: '.wgt', hidden: true, onchange: () => send(pick.files[0]) });
  const btn = h('button', { class: 'pillbtn primary', onclick: () => pick.click() }, icon('upload', 's'), p.published ? 'Put a new version here' : 'Put its app here');
  const send = async (file) => {
    pick.value = '';
    if (!file) return;
    btn.disabled = true;
    try {
      const d = await api('api/tesserae/em32dx/publish', { method: 'POST', body: file, headers: { 'Content-Type': 'application/widget' } });
      toast(!p.published || newer(d.version, p.version) ? `Version ${d.version} is here for the panel`
        : `Version ${d.version} is here, and it is not newer than ${p.version}: a panel takes only a newer one`);
      again();
    } catch (e) { fail(e); btn.disabled = false; }
  };
  return h('div', { class: 'box' }, h('h2', null, icon('wall'), 'A Samsung EM32DX panel'),
    h('p', { class: 'muted' }, 'Samsung’s colour e-paper sign shows Tesserae’s dashboards with an app of its own, which the panel fetches from the suite: whenever it wakes it looks here, and it takes a version newer than the one it has.'),
    p.published
      ? h('p', null, h('b', null, `Version ${p.version}`), ` is kept here for it (${kb(p.size)}, put here ${ago(p.at)}).`)
      : h('p', { class: p.size ? 'warn' : 'muted' }, p.size ? 'The app kept here is not whole, so the panel is given nothing: put it here again.' : 'No app is kept here yet.'),
    h('p', { class: 'small' }, 'On the panel, in Samsung’s E-Paper app, the Custom app URL is ',
      at ? h('span', { class: 'tssecret' }, at) : ['this machine’s address in your network, then ', h('span', { class: 'tssecret' }, p.path)],
      '. Changing that address on a panel that has the app makes it forget its screen in Tesserae.'),
    panels.length ? h('div', { class: 'tsrows' }, panels.map((d) => h('div', { class: 'r' }, h('span', { class: 'nm' }, d.name), told(d),
      d.battery === undefined ? null : h('span', { class: 'muted small' }, `battery ${d.battery} %`),
      d.seen ? h('span', { class: 'muted small' }, `heard from ${ago(d.seen)}`) : null))) : null,
    h('div', { class: 'tsbtns' }, btn, pick),
    h('p', { class: 'muted small' }, 'The app is made and signed for this one panel on a computer that holds its Samsung certificate; what comes out is the file TessEM32dx.wgt, the one to choose here.'));
}

// the suite's weather in Tesserae's own weather widgets (iostart/tesserae/weather.py)
function weatherBox(w) {
  const off = !w.wanted;
  const waits = w.wanted && !w.on && !w.error && !w.missing.length;   // written into its files as it starts
  return h('div', { class: 'box' }, h('h2', null, icon('cloud'), 'Its weather'),
    off ? h('p', { class: 'muted' }, 'Tesserae’s weather widgets use its own source (Open-Meteo) and the place set on each. Settings › This app: Tesserae: the suite’s weather in it.')
      : waits ? h('p', { class: 'muted' }, 'Tesserae’s weather widgets ask the suite once Tesserae is in place and started.')
        : h('p', { class: 'muted' }, 'Tesserae’s own weather widgets (now, forecast, hourly, scenic), and the ones built on them such as Month Ahead, show the start page’s weather',
          w.place ? [' for ', h('b', null, w.place)] : null, '. A place must still be picked on each widget; it is not used.'),
    w.problem ? h('p', { class: 'warn' }, w.problem) : null,
    w.error ? h('p', { class: 'warn' }, w.error) : null,
    w.missing.length ? h('p', { class: 'warn' }, `Not as this version of the suite knows them, so on their own source: ${w.missing.join(', ')}.`) : null);
}

// the suite's shared calendars as Tesserae's Calendar Feeds
async function calendars(el) {
  const body = h('div');
  fill(el, h('div', { class: 'box' }, h('h2', null, icon('event'), 'Calendars'),
    h('p', { class: 'muted' }, 'The calendars ioCalendar shares with everyone, as Tesserae’s Calendar Feeds: what its own calendar widgets show, and Month Ahead and others from its catalog. Nobody’s private calendar is offered. The suite’s own widgets need none of this.'),
    body));
  const draw = (d) => fill(body,
    d.error ? h('p', { class: 'warn' }, d.error) : null,
    d.calendars.length ? [
      h('div', { class: 'tsrows' }, d.calendars.map((c) => h('div', { class: 'r' },
        h('span', { class: 'sw', style: { background: c.color || 'var(--fg2)' } }), h('span', { class: 'nm' }, c.name),
        c.feed ? h('span', { class: 'tsok small' }, 'In Tesserae') : null,
        h('button', { class: 'pillbtn tiny noic', onclick: (e) => act(e.target, `api/tesserae/calendars/${c.id}`, c.feed ? 'DELETE' : 'POST') }, c.feed ? 'Take out' : 'Add')))),
      d.calendars.some((c) => !c.feed) ? h('div', { class: 'tsbtns' }, h('button', { class: 'pillbtn primary', onclick: (e) => act(e.target, 'api/tesserae/calendars', 'POST') }, icon('add', 's'), 'Add them all')) : null]
      : (d.error ? null : h('p', { class: 'muted' }, 'ioCalendar has no shared calendar.')));
  const act = async (btn, path, method) => {
    btn.disabled = true;
    try { draw(await api(path, { method })); toast('Saved'); } catch (e) { fail(e); btn.disabled = false; }
  };
  try { draw(await api('api/tesserae/calendars')); } catch (e) { fill(body, h('p', { class: 'warn' }, e.message)); }
}
