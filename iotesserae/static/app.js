/* ioTesserae web app: one module, no build step, laid out as the other ioSuite apps. Pages: Tesserae (how the one the
   suite runs is, where its own pages are, its admin sign-in, its screens), Calendars (the suite's shared calendars
   as Tesserae's feeds) and Settings (account, display, and for admins this app, for suite admins the suite's). */
import { client, h } from '../api/auth/ui.js';  // the suite's shared helpers (iosuite_shared/static/account-panel.js)
import * as frame from '../api/auth/frame.js';  // what every app's page has (iosuite_shared/static/frame.js)
import { accountUi, addIcons, closeDialogs, closeNav, confirmDialog, fail, fill, icon, openNav, toast } from '../api/auth/frame.js';
const store = frame.storeFor('iotesserae');  // what this browser remembers for the app
const api = client(document.baseURI, { signIn: () => showSignIn() });

// ------------------------------------------------------------------ helpers
const $ = (s, el = document) => el.querySelector(s);
addIcons({
  tiles: 'M3 3h8v8H3V3zm10 0h8v8h-8V3zM3 13h8v8H3v-8zm10 0h8v8h-8v-8z',
  calendar: 'M19 4h-1V2h-2v2H8V2H6v2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 16H5V9h14v11z',
  open: 'M19 19H5V5h7V3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14c1.1 0 2-.9 2-2v-7h-2v7zM14 3v2h3.59l-9.83 9.83 1.41 1.41L19 6.41V10h2V3h-7z',
  restart: 'M17.65 6.35A7.96 7.96 0 0 0 12 4a8 8 0 1 0 7.73 10h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z',
  screen: 'M21 3H3c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h5v2h8v-2h5c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 14H3V5h18v12z',
  sun: 'M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z',
  key: 'M12.65 10A5.99 5.99 0 0 0 7 6c-3.31 0-6 2.69-6 6s2.69 6 6 6a5.99 5.99 0 0 0 5.65-4H17v4h4v-4h2v-4H12.65zM7 14c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2z',
});

// ------------------------------------------------------------------ state
const S = { status: {}, user: null, suite: [], settings: {}, o: null };
const STAGE = { off: 'Not running', installing: 'Being put in place', starting: 'Starting', up: 'Running', down: 'Stopped', failed: 'Not running', elsewhere: 'Runs elsewhere' };
let timer = null;

// ------------------------------------------------------------------ chrome
function drawUser() {
  frame.userMenu($('#usermenu'), S.user, api, (close) => [
    frame.menuLink('#/settings/account', 'person', 'Account', close),
    frame.themeEntry(frame.applyTheme, close)]);
}
/* The suite (iosuite_shared's suite_apps): when other ioSuite apps are registered, the app mark opens a menu of them. */
async function loadSuite() { S.suite = await frame.loadSuite(api); drawNav(); }

/* The sidebar: Tesserae, Calendars, Settings. Docked beside the page on a wide screen, sliding over it otherwise, a
   bottom bar on a phone. */
function drawNav() {
  const nav = $('#nav'); if (!S.user) return;
  const r = route();
  // the sidebar's parts, the same in every app (iosuite_shared/static/frame.js); below them, its own rows
  const { head, link, gap } = frame.navParts(store, { name: 'Tesserae', title: 'Tesserae', redraw: drawNav });
  fill(nav, head(),
    link('home', '#/', 'tiles', 'Tesserae', null, r.view === 'home', '--c-blue'),
    link('calendars', '#/calendars', 'calendar', 'Calendars', null, r.view === 'calendars', '--c-teal'),
    gap(),
    h('div', { class: 'navfoot' }, link('settings', '#/settings', 'settings', 'Settings', null, r.view === 'settings')));
  applySidebar();
}
function applySidebar() { frame.applySidebar(store); }

// ------------------------------------------------------------------ routes
function route() {
  const [a, b, c] = location.hash.replace(/^#\/?/, '').split('?')[0].split('/').map(decodeURIComponent);
  if (a === 'calendars') return { view: 'calendars' };
  if (a === 'settings') return { view: 'settings', tab: b || 'account', sub: c };
  return { view: 'home' };
}
async function onRoute() {
  const r = route();
  const main = $('#main');
  const page = h('div', { class: 'page' });
  clearTimeout(timer);
  if (location.hash !== main.dataset.at) { main.scrollTop = 0; main.dataset.at = location.hash; }  // a new page starts at the top; the same one, redrawn, stays put
  main.replaceChildren(page);
  try {
    await ({ home: showHome, calendars: showCalendars, settings: showSettings })[r.view](page, r);
  } catch (e) { page.append(h('p', { class: 'warn' }, e.message)); }
  drawNav();
}

// ------------------------------------------------------------------ Tesserae: how it is
/** Where its own pages are: what the server knows, else this page's host at Tesserae's port (never through a proxy's
    HTTPS name, where that port is not served). */
const address = (o) => o.address || (location.protocol === 'http:' ? `http://${location.hostname}:${o.port}` : null);

async function showHome(page) {
  if (!S.status.isAdmin) { fill(page, h('div', { class: 'pagehead' }, h('h1', null, 'Tesserae')), h('p', { class: 'muted' }, 'Tesserae is run by the suite’s admins.')); return; }
  const body = h('div');
  fill(page, h('div', { class: 'pagehead' }, h('h1', null, 'Tesserae')), body);
  let looked = false;   // the screens are asked of Tesserae once per visit: each ask shows there as an agent at work
  const draw = async () => {
    if (route().view !== 'home') return;
    let o;
    try { o = S.o = await api(looked ? 'api/overview?screens=0' : 'api/overview'); looked = true; } catch (e) { fill(body, h('p', { class: 'warn' }, e.message)); return; }
    const at = address(o);
    const busy = ['installing', 'starting'].includes(o.stage);
    const bad = !!o.error && !busy;
    fill(body,
      h('div', { class: 'box' },
        h('div', { class: `state s-${o.stage}${bad ? ' bad' : ''}` }, h('span', { class: 'dot' }), h('b', null, STAGE[o.stage] || o.stage),
          h('span', { class: 'muted' }, o.elsewhere ? at : `Tesserae ${o.version}, ${o.own ? at : `port ${o.port}`}`)),
        busy && o.step ? h('p', { class: 'muted' }, o.step, o.stage === 'installing' ? '. The first time takes a few minutes: its packages and its browser come down.' : '') : null,
        o.error ? h('p', { class: 'warn' }, o.error) : null,
        o.updating ? h('p', { class: 'muted' }, `Tesserae ${o.updating} is being put in place${o.step ? ` (${o.step})` : ''}. This one runs on until it is ready. A few minutes.`) : null,
        o.updateError && !o.updating ? h('p', { class: 'warn' }, o.updateError) : null,
        o.newest && !o.updating ? h('p', { class: 'update' }, h('b', null, `Tesserae ${o.newest} is out. `),
          h('a', { href: o.newestUrl, target: '_blank', rel: 'noopener' }, 'What is new'), ' ',
          h('button', { class: 'pillbtn primary', disabled: busy, onclick: update }, `Update to ${o.newest}`)) : null,
        h('div', { class: 'btns' },
          at && ['up', 'elsewhere'].includes(o.stage) ? h('a', { class: 'pillbtn primary', href: at, target: '_blank', rel: 'noopener' }, icon('open', 's'), 'Open Tesserae') : null,
          o.elsewhere ? null : h('button', { class: 'pillbtn', disabled: busy, onclick: () => restart(false) }, icon('restart', 's'), 'Start it again'),
          o.elsewhere ? null : h('button', { class: 'pillbtn', disabled: busy, onclick: () => restart(true) }, 'Put its program in place again')),
        !at && o.stage === 'up' ? h('p', { class: 'muted small' }, `Its own pages are at this machine’s address in your network, port ${o.port}. When it has a name of its own (a reverse proxy’s), give it under Settings › This app.`) : null),
      ['up', 'elsewhere'].includes(o.stage) ? signInBox(o) : null,
      o.screens ? screensBox(o) : null,
      o.weather ? weatherBox(o.weather) : null,
      !o.elsewhere && o.lines.length ? h('div', { class: 'box' }, h('h2', null, icon('list'), 'What it said last'), h('pre', { class: 'lines' }, o.lines.join('\n'))) : null);
    const pre = $('.lines', body); if (pre) pre.scrollTop = pre.scrollHeight;
    timer = setTimeout(draw, busy || o.updating ? 2000 : 15000);
  };
  const update = async () => {
    if (!await confirmDialog(`Update to Tesserae ${S.o.newest}`, 'The new version is fetched and installed beside this one, then Tesserae is started again on it. Its dashboards, screens and settings are kept. The suite’s widgets and weather were run against the version the suite came with, so look at your screens afterwards.', 'Update')) return;
    try { await api('api/update', { method: 'POST' }); toast('Fetching the new version'); clearTimeout(timer); timer = setTimeout(draw, 800); } catch (e) { fail(e); }
  };
  const restart = async (reinstall) => {
    if (reinstall && !await confirmDialog('Put its program in place again', 'Tesserae is stopped, fetched and installed again, then started. Its dashboards, screens and settings are kept. A few minutes.', 'Do it')) return;
    try { await api('api/restart', { method: 'POST', json: { reinstall } }); toast(reinstall ? 'Putting it in place again' : 'Starting it again'); clearTimeout(timer); timer = setTimeout(draw, 800); } catch (e) { fail(e); }
  };
  await draw();
}

function signInBox(o) {
  const shown = h('span', { class: 'secret' });
  const reveal = h('button', { class: 'pillbtn tiny noic', onclick: async () => {
    try { shown.textContent = (await api('api/password')).password || '(none)'; reveal.hidden = true; } catch (e) { fail(e); }
  } }, 'Show');
  return h('div', { class: 'box' }, h('h2', null, icon('key'), 'Its sign-in'),
    o.password
      ? h('p', null, 'Tesserae has one admin, with a password of its own', o.elsewhere ? '' : ', which the suite made when it first started it', '. ',
        S.user.suiteAdmin ? ['Password: ', shown, ' ', reveal] : 'A suite admin can show it here.')
      : h('p', { class: 'muted' }, 'The suite does not know Tesserae’s admin password. Type it under Settings › Keys to let the suite add calendars for you.'),
    o.signIn ? h('p', { class: 'warn' }, o.signIn) : null,
    o.signIn && !o.elsewhere && S.user.suiteAdmin ? h('div', { class: 'btns' }, h('button', { class: 'pillbtn', onclick: async () => {
      if (!await confirmDialog('A new admin password', 'Tesserae is stopped, its admin password cleared, and started again with a new one the suite makes and keeps. Its dashboards, screens and settings stay. Whoever is signed in to Tesserae signs in again.', 'Make a new one')) return;
      try { await api('api/password/new', { method: 'POST' }); toast('Starting it again with a new password'); location.hash = '#/'; setTimeout(onRoute, 800); } catch (e) { fail(e); }
    } }, icon('key', 's'), 'Make a new password')) : null,
    o.elsewhere && !o.token ? h('p', { class: 'warn' }, 'A Tesserae that runs elsewhere asks for a token: make one on its Agent page and type it under Settings › Keys.') : null);
}

function screensBox(o) {
  return h('div', { class: 'box' }, h('h2', null, icon('screen'), 'Its screens'),
    o.screens.length
      ? h('div', { class: 'rows' }, o.screens.map((d) => h('div', { class: 'r' }, h('span', { class: 'nm' }, d.name), h('span', { class: 'muted small' }, d.width && d.height ? `${d.width} × ${d.height}` : ''))))
      : h('p', { class: 'muted' }, 'None yet. A screen is added on Tesserae’s own pages (Devices), where it shows a code to type on the panel.'),
    h('p', { class: 'muted small' }, 'A dashboard for one of them is built on Tesserae’s own pages, from its widgets and the suite’s (their names begin with ioSuite).'));
}

// the suite's weather in Tesserae's own weather widgets (iotesserae/weather.py)
function weatherBox(w) {
  const off = !w.wanted;
  const waits = w.wanted && !w.on && !w.error && !w.missing.length;   // written into its files as it starts
  return h('div', { class: 'box' }, h('h2', null, icon('sun'), 'Its weather'),
    off ? h('p', { class: 'muted' }, 'Tesserae’s weather widgets use its own source (Open-Meteo) and the place set on each. Settings › This app: The suite’s weather in Tesserae.')
      : waits ? h('p', { class: 'muted' }, 'Tesserae’s weather widgets ask the suite once Tesserae is in place and started.')
        : h('p', { class: 'muted' }, 'Tesserae’s own weather widgets (now, forecast, hourly, scenic), and the ones built on them such as Month Ahead, show the start page’s weather',
          w.place ? [' for ', h('b', null, w.place)] : null, '. A place must still be picked on each widget; it is not used.'),
    w.problem ? h('p', { class: 'warn' }, w.problem) : null,
    w.error ? h('p', { class: 'warn' }, w.error) : null,
    w.missing.length ? h('p', { class: 'warn' }, `Not as this version of the suite knows them, so on their own source: ${w.missing.join(', ')}.`) : null);
}

// ------------------------------------------------------------------ calendars: the suite's, as Tesserae's feeds
async function showCalendars(page) {
  const body = h('div');
  fill(page, h('div', { class: 'pagehead' }, h('h1', null, 'Calendars')),
    h('p', { class: 'muted' }, 'The calendars ioCalendar shares with everyone, as Tesserae’s Calendar Feeds: what its calendar widgets show (the built-in ones, and Month Ahead and others from its catalog). Nobody’s private calendar is offered.'),
    body);
  const draw = (d) => fill(body,
    d.error ? h('p', { class: 'warn' }, d.error) : null,
    d.calendars.length ? h('div', { class: 'box' },
      h('div', { class: 'rows' }, d.calendars.map((c) => h('div', { class: 'r' },
        h('span', { class: 'sw', style: { background: c.color || 'var(--fg2)' } }), h('span', { class: 'nm' }, c.name),
        c.feed ? h('span', { class: 'okmsg small' }, 'In Tesserae') : null,
        h('button', { class: 'pillbtn tiny noic', onclick: (e) => act(e.target, `api/calendars/${c.id}`, c.feed ? 'DELETE' : 'POST') }, c.feed ? 'Take out' : 'Add')))),
      d.calendars.some((c) => !c.feed) ? h('div', { class: 'btns' }, h('button', { class: 'pillbtn primary', onclick: (e) => act(e.target, 'api/calendars', 'POST') }, icon('add', 's'), 'Add them all')) : null)
      : (d.error ? null : h('div', { class: 'empty' }, icon('calendar'), h('p', null, 'ioCalendar has no shared calendar.'))));
  const act = async (btn, path, method) => {
    btn.disabled = true;
    try { draw(await api(path, { method })); toast('Saved'); } catch (e) { fail(e); btn.disabled = false; }
  };
  if (!S.status.isAdmin) { fill(body, h('p', { class: 'muted' }, 'The suite’s admins choose them.')); return; }
  draw(await api('api/calendars'));
}

// ------------------------------------------------------------------ settings
const SUITE_TABS = { people: 'People', apps: 'Apps', servers: 'Servers', keys: 'Keys' };
async function showSettings(page, r) {
  const tabs = [['account', 'Account'], ['display', 'Display'],
    ...(S.status.isAdmin ? [['app', 'This app']] : []), ...(S.user.suiteAdmin ? Object.entries(SUITE_TABS) : [])];
  page.append(h('div', { class: 'pagehead' }, h('h1', null, 'Settings')),
    h('div', { class: 'tabs' }, tabs.map(([k, l]) => h('button', { class: r.tab === k ? 'on' : '', onclick: () => { location.hash = `#/settings/${k}`; } }, l))));
  const body = h('div'); page.append(body);
  await ({ account: setAccount, display: setDisplay, app: setApp, people: setSuite, apps: setSuite, servers: setSuite, keys: setSuite }[r.tab] || setAccount)(body, r);
}
async function setAccount(el) {
  const ui = await accountUi();
  const pw = h('div');
  await ui.mountAccount(el, { toast, onSaved: (u) => { Object.assign(S.user, u); drawUser(); } });
  el.append(pw);
  await ui.mountAppPasswords(pw, { toast });
}
async function setDisplay(el) {
  const ui = await accountUi();
  el.append(ui.box('theme', 'Appearance', ui.themeRow(frame.themeChoice(), frame.applyTheme)));
}
/** Settings › This app (its admins): every setting this app declares, in the suite's one home for them. The same
    block in every app, served by iosuite_shared (frame.appSettings). */
function setApp(el) { return frame.appSettings(el, { toast }); }
function setSuite(el, r) { return frame.suitePanel(el, r); }
// ------------------------------------------------------------------ sign-in
function showSignIn() { frame.signInScreen({ api, name: 'Tesserae', first: !S.status.usersExist }); }

// ------------------------------------------------------------------ start
async function start() {
  frame.applyTheme();
  document.querySelectorAll('[data-ic]').forEach((el) => el.replaceWith(icon(el.dataset.ic)));
  S.status = await api('api/status');
  if (!S.status.user) { showSignIn(); return; }
  S.user = S.status.user;
  try { S.settings = (await api('api/auth/me')).settings || {}; } catch { S.settings = {}; }
  frame.themeFromAccount(S.settings);
  drawUser();
  $('#menubtn').onclick = openNav;
  $('#navscrim').onclick = closeNav;
  $('#nav').addEventListener('click', (e) => { if (e.target.closest('a') && !document.body.classList.contains('side-docked')) closeNav(); });
  addEventListener('resize', applySidebar);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { if (document.querySelector('.dialog-back')) closeDialogs(); else if (document.body.classList.contains('side-open')) closeNav(); }
  });
  addEventListener('hashchange', onRoute);
  await onRoute();
  loadSuite();
}
start().catch(fail);
