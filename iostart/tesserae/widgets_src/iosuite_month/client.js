/* ioSuite Month Ahead: a wall calendar for a whole panel, fed by ioSuite. A version of Month Ahead
   (https://github.com/dmellok/tesserae-widget-month-ahead, AGPL-3.0, by Tesserae's author): today up close in a
   panel (beside the grid on a landscape cell, across the top on a portrait one), then the next weeks as tiles, each
   event edged in its calendar's colour. Five looks, muted colour or black and white.

   What is ioSuite's: each event has a badge for the person of the family it is for; the today panel goes on with
   the coming days for as long as it has room; and the weather (the start page's) stands without rules around it,
   as large as the panel allows.

   The layout is drawn at a panel's own size (1872 wide landscape, 1200 wide portrait) and scaled to
   the cell, so type and spacing keep their proportions on any panel. render() waits for the look's
   faces, so a screenshot never catches a fallback font. */

const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

const DOW = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];
const WD = ['SUNDAY', 'MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY'];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

// ---------------------------------------------------------------- faces

const FACES = [
  ['MA Fraunces', 'fraunces-normal-400_900.woff2', '400 900', 'normal'],
  ['MA Inter', 'inter-normal-400_800.woff2', '400 800', 'normal'],
  ['MA Cormorant', 'cormorant-normal-500_700.woff2', '500 700', 'normal'],
  ['MA Cormorant', 'cormorant-italic-500_700.woff2', '500 700', 'italic'],
  ['MA Archivo', 'archivo-normal-500_900.woff2', '500 900', 'normal'],
  ['MA Plex Mono', 'plexmono-normal-400.woff2', '400', 'normal'],
  ['MA Plex Mono', 'plexmono-normal-600.woff2', '600', 'normal'],
  ['MA Plex Mono', 'plexmono-normal-700.woff2', '700', 'normal'],
  ['MA Manrope', 'manrope-normal-300_700.woff2', '300 700', 'normal'],
];

// The faces each look actually paints with, so render() only waits on those.
const LOOK_FACES = {
  noir: ["800 40px 'MA Fraunces'", "600 20px 'MA Inter'"],
  paper: ["700 40px 'MA Cormorant'", "italic 600 40px 'MA Cormorant'", "600 20px 'MA Inter'"],
  poster: ["900 40px 'MA Archivo'", "700 20px 'MA Archivo'"],
  ledger: ["700 40px 'MA Plex Mono'", "400 20px 'MA Plex Mono'"],
  soft: ["300 40px 'MA Manrope'", "500 20px 'MA Manrope'"],
};

async function useFaces(theme) {
  if (typeof document === 'undefined') return;
  if (!document.getElementById('iosuite-month-faces')) {
    const rules = FACES.map(([family, file, weight, style]) => {
      const url = new URL(`./static/fonts/${file}`, import.meta.url).href;
      return `@font-face{font-family:'${family}';src:url('${url}') format('woff2');font-weight:${weight};font-style:${style};font-display:block}`;
    });
    const el = document.createElement('style');
    el.id = 'iosuite-month-faces';
    el.textContent = rules.join('\n');
    document.head.appendChild(el);
  }
  // Fonts declared inside a shadow root are ignored, so the icon face is linked at page level too
  // (a no-op where the page already has it).
  let sheet = Promise.resolve();
  if (!document.querySelector('link[href$="/icons/phosphor/bold/style.css"]')) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = '/static/icons/phosphor/bold/style.css';
    sheet = new Promise((res) => { link.onload = res; link.onerror = res; });
    document.head.appendChild(link);
  }
  const icons = sheet.then(() => document.fonts.load("20px 'Phosphor-Bold'", '')).catch(() => {});
  try {
    await Promise.race([
      Promise.all([icons, ...(LOOK_FACES[theme] || LOOK_FACES.noir).map((f) => document.fonts.load(f, 'November 0123456789'))]),
      new Promise((res) => setTimeout(res, 3000)),
    ]);
  } catch (e) { /* the fallback faces still read */ }
}

// ---------------------------------------------------------------- pieces

function iconName(code) {
  if (code == null) return 'cloud';
  if (code === 0) return 'sun';
  if (code <= 2) return 'cloud-sun';
  if (code === 3) return 'cloud';
  if (code === 45 || code === 48) return 'cloud-fog';
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'cloud-snow';
  if (code >= 95) return 'cloud-lightning';
  return 'cloud-rain';
}
const icon = (code) => `<i class="ph-bold ph-${iconName(code)}"></i>`;
const binIcons = (bins) => bins.map((n) => `<i class="ph-bold ph-${n}"></i>`).join('');
const tint = (c) => (c ? ` hasc" style="--ec:${esc(c)}` : '');
const deg = (v) => (v == null ? '–' : `${Math.round(v)}°`);

function dateOf(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return { y, m: m - 1, d };
}

// A birthday: a small cake with candles before the name, in the place of the word (drawn, so it does not depend on
// the machine having an emoji face).
const CAKE = '<svg class="cake" viewBox="0 0 24 24" aria-hidden="true">'
  + '<path class="f" d="M5 4.2c0-1.3 1.5-2 1.5-3.400C7.400 1.700 8 2.900 8 4.200a1.500 1.500 0 0 1-3 0z"/>'
  + '<path class="f" d="M10.500 4.200c0-1.300 1.500-2 1.500-3.400.900.900 1.500 2.100 1.500 3.400a1.500 1.500 0 0 1-3 0z"/>'
  + '<path class="f" d="M16 4.200c0-1.300 1.500-2 1.500-3.400.900.900 1.500 2.100 1.500 3.400a1.500 1.500 0 0 1-3 0z"/>'
  + '<rect class="c1" x="5.500" y="6.600" width="2" height="4.400"/><rect class="c2" x="11" y="6.600" width="2" height="4.400"/>'
  + '<rect class="c3" x="16.500" y="6.600" width="2" height="4.400"/>'
  + '<path class="t" d="M4 11h16a2.500 2.500 0 0 1 2.500 2.500V15.800h-21v-2.300A2.500 2.500 0 0 1 4 11z"/>'
  + '<path class="b" d="M1.500 15.800h21V21a2.500 2.500 0 0 1-2.500 2.500H4A2.500 2.500 0 0 1 1.500 21z"/>'
  + '</svg>';

function name(e) {
  return `${e.birthday ? CAKE : ''}${esc(e.summary)}`;
}

// Who an event is for: a round badge per person, their initials on their colour.
function badges(e, look) {
  if (!look.badges) return '';
  return (e.who || []).map((w) => `<span class="pb"${w.colour ? ` style="--pc:${esc(w.colour)}"` : ''}>${esc(w.initials)}</span>`).join('');
}

function agendaRows(evs, look) {
  // an event of the whole day takes the whole width (no "all day"); a timed one has its time in a narrow column
  return evs.map((e) => `<div class="row">${e.all_day ? '' : `<div class="tm">${esc(e.time)}</div>`}`
    + `<div class="what${e.all_day ? ' full' : ''}${tint(e.colour)}">${badges(e, look)}<span class="nm">${name(e)}</span></div></div>`).join('');
}

// Today and tomorrow, then each coming day that has something on, for as long as the panel has room (fit() takes
// away what does not). An event of several days is named on its first day only, after today.
function plans(data, days, look) {
  let h = '';
  for (let i = data.today; i < days.length; i++) {
    const day = days[i];
    const n = i - data.today;
    const evs = (day.events || []).filter((e) => !e.gap && (n === 0 || !e.continued));
    if (!evs.length && n > 1) continue;
    const { m, d } = dateOf(day.date);
    const label = n === 0 ? 'TODAY' : n === 1 ? 'TOMORROW' : `${DOW[day.weekday]} ${d} ${MONTHS[m].slice(0, 3).toUpperCase()}`;
    h += `<div class="dg"><div class="lab">${label}</div><div class="ag">`
      + `${evs.length ? agendaRows(evs, look) : '<div class="none">Nothing planned</div>'}</div></div>`;
  }
  return `<div class="plans">${h}</div>`;
}

// Take away from the end what the today panel has no room for: an event, then the day it leaves empty.
// A day's tile shows whole events only: the ones that do not fit are counted in its "+n more".
function fitTiles(shadow) {
  shadow.querySelectorAll('.tile').forEach((tile) => {
    let guard = 20;
    while (tile.scrollHeight > tile.clientHeight + 1 && guard-- > 0) {
      const evs = tile.querySelectorAll('.ev,.trip');
      if (evs.length <= 1) break;
      let more = tile.querySelector('.more');
      if (!more) {
        more = document.createElement('div');
        more.className = 'more';
        more.dataset.n = '0';
        evs[evs.length - 1].after(more);
      } else if (more.dataset.n == null) {
        more.dataset.n = String(parseInt(more.textContent.replace(/\D/g, ''), 10) || 0);
      }
      evs[evs.length - 1].remove();
      for (let k = evs.length - 2; k >= 0 && evs[k].classList.contains('gap'); k--) evs[k].remove();   // a row kept free for it
      more.dataset.n = String(Number(more.dataset.n) + 1);
      more.textContent = `+${more.dataset.n} more`;
    }
  });
}

// An event of several days is one bar over its days: each day keeps a hidden entry for it in the same row
// (month.py: its rows), and the bar is laid over each run of them in a week, with the name once.
function bars(shadow) {
  const grid = shadow.querySelector('.grid');
  if (!grid) return;
  const tiles = [...grid.querySelectorAll('.tile')];
  for (let w = 0; w < tiles.length; w += 7) {
    const open = new Map();                       // key -> the run that reaches the day before
    const runs = [];
    tiles.slice(w, w + 7).forEach((tile, i) => {
      tile.querySelectorAll('.trip.long').forEach((el) => {
        const key = el.dataset.long;
        const run = open.get(key);
        if (run && run.to === i - 1) { run.to = i; run.last = el; } else { const r = { from: i, to: i, first: el, last: el }; open.set(key, r); runs.push(r); }
      });
    });
    runs.forEach((r) => {
      if (r.from === r.to) return;                // a single day of it in this week: it stays as it is
      // measured as drawn, since the entries (and the whole board) may be zoomed: gs is the board's zoom, k the entry's own
      const g = grid.getBoundingClientRect(), a = r.first.getBoundingClientRect(), z = r.last.getBoundingClientRect();
      const gs = g.width / grid.offsetWidth || 1;
      const k = (a.height / gs) / r.first.offsetHeight || 1;
      const bar = r.first.cloneNode(true);
      bar.classList.add('bar');
      bar.removeAttribute('data-long');
      bar.style.zoom = String(k);
      bar.style.left = `${(a.left - g.left) / gs / k}px`;
      bar.style.top = `${(a.top - g.top) / gs / k}px`;
      bar.style.width = `${(z.right - a.left) / gs / k}px`;
      bar.style.height = `${a.height / gs / k}px`;
      grid.appendChild(bar);
      tiles.slice(w + r.from, w + r.to + 1).forEach((tile) => tile.querySelectorAll('.trip.long').forEach((el) => {
        if (el.dataset.long === r.first.dataset.long) el.classList.add('held');
      }));
    });
  }
}

function fit(shadow) {
  fitTiles(shadow);
  bars(shadow);
  trim(shadow);
  // what loads late (a face, the icons' sheet) makes rows taller after this: the list is cut again when its box
  // or what is in it changes size, so a day is never left half shown above the bins note
  const box = shadow.querySelector('.plans');
  if (box && typeof ResizeObserver === 'function') {
    const again = new ResizeObserver(() => trim(shadow));
    again.observe(box);
    for (const g of box.children) again.observe(g);
  }
}

// The sidebar's list of days, cut to what its box holds: the last day's rows go first, then the day.
function trim(shadow) {
  const box = shadow.querySelector('.plans');
  if (!box) return;
  let guard = 400;
  while (box.scrollHeight > box.clientHeight + 1 && guard-- > 0) {
    const groups = box.querySelectorAll('.dg');
    const last = groups[groups.length - 1];
    if (!last || groups.length <= 1) {
      const rows = box.querySelectorAll('.row');
      if (rows.length <= 1) break;
      rows[rows.length - 1].remove();
      continue;
    }
    const rows = last.querySelectorAll('.row');
    if (rows.length > 1) rows[rows.length - 1].remove();
    else last.remove();
  }
}

function todayPanel(data, days, look) {
  const day = days[data.today] || days[0];
  const { y, m, d } = dateOf(day.date);
  const w0 = day.wx;
  const date = `<div class="col ca"><div class="wd">${WD[day.weekday]}</div><div class="big">${d}</div><div class="my">${MONTHS[m]} ${y}</div></div>`;
  let weather = '';
  const now = look.current ? data.now : null;     // the moment's readings only where asked: a panel is redrawn seldom
  if (w0 || now) {
    const code = now && now.code != null ? now.code : w0 && w0.code;
    const cond = (now && now.cond) || (w0 && w0.cond) || '';
    const facts = [];
    if (now && now.feels != null) facts.push(`feels ${deg(now.feels)}`);
    if (w0 && w0.rain) facts.push(`${w0.rain}% rain`);
    if (now && now.wind != null) facts.push(`wind ${now.wind} ${esc(now.windUnit)}`);
    const big = now && now.temp != null
      ? `<div class="t">${deg(now.temp)}</div>${w0 ? `<div class="hl">${deg(w0.hi)}<span>/</span><span>${deg(w0.lo)}</span></div>` : ''}`
      : (w0 ? `<div class="t range">${deg(w0.hi)}<span>/</span><span>${deg(w0.lo)}</span></div>` : '');
    weather += `<div class="now">${icon(code)}<div>${big}`
      + `<div class="c">${esc(cond)}</div>${facts.length ? `<div class="f">${facts.map((x) => `<span>${x}</span>`).join('')}</div>` : ''}</div></div>`;
  }
  if ((data.ahead || []).length) {
    weather += `<div class="fc">${data.ahead.map((f) => {
      const p = dateOf(f.date);
      const wd = new Date(Date.UTC(p.y, p.m, p.d)).getUTCDay();
      return `<div><div class="d">${DOW[wd]}</div>${icon(f.code)}<div class="h">${deg(f.hi)}<span> ${deg(f.lo)}</span></div>`
        + `<div class="r">${f.rain ? `${f.rain}%` : '&nbsp;'}</div></div>`;
    }).join('')}</div>`;
  }
  let foot = '';
  if ((day.bins || []).length) {
    foot = `<div class="binnote">${binIcons(day.bins)}<span>Bins out tonight${day.bins.length > 1 ? ' · recycling too' : ''}</span></div>`;
  }
  return `<div class="side">${date}<div class="col cb">${weather}</div><div class="col cc">${plans(data, days, look)}${foot}</div></div>`;
}

function grid(data, days, look) {
  const today = days[data.today] || days[0];
  const first = dateOf(days[0].date);
  const last = dateOf(days[days.length - 1].date);
  const title = MONTHS[first.m] + (last.m !== first.m ? ` – ${MONTHS[last.m]}` : '');
  const weeks = Math.ceil(days.length / 7);
  let h = `<div class="main"><div class="mh"><div class="m">${title}</div><div class="s">the next ${weeks} weeks</div>`
    + `${data.error ? `<div class="note">${esc(data.error)}</div>` : ''}</div><div class="dow">`;
  for (let i = 0; i < 7; i++) h += `<div>${DOW[days[i] ? days[i].weekday : i]}</div>`;
  h += `</div><div class="grid" style="grid-template-rows:repeat(${weeks},1fr)">`;
  days.forEach((d) => {
    const past = d.date < today.date;
    const { m, d: dn } = dateOf(d.date);
    let top = `<span class="num">${dn}</span>`;
    if (dn === 1) top += `<span class="mo">${MONTHS[m].slice(0, 3).toUpperCase()}</span>`;
    if (!past && (d.bins || []).length) top += `<span class="bins">${binIcons(d.bins)}</span>`;
    let body = '';
    const evs = d.events || [];
    evs.slice(0, look.per_day || 4).forEach((e) => {
      if (e.gap) body += '<div class="trip gap">&nbsp;</div>';
      else if (e.all_day) body += `<div class="trip${e.long ? ' long' : ''}${tint(e.colour)}"${e.long ? ` data-long="${esc(e.long)}"` : ''}>${badges(e, look)}${name(e)}</div>`;
      else body += `<div class="ev${tint(e.colour)}">${badges(e, look)}${name(e)}${e.time ? `<span class="tm">${esc(e.time)}</span>` : ''}</div>`;
    });
    const extra = evs.slice(look.per_day || 4).filter((e) => !e.gap).length + (d.extra || 0);
    if (extra) body += `<div class="more">+${extra} more</div>`;
    let wx = '';
    if (!look.sidebar && !past && d.wx) {
      wx = `<div class="cwx">${icon(d.wx.code)}<span class="hi">${deg(d.wx.hi)}</span><span class="lo">${deg(d.wx.lo)}</span></div>`;
    }
    const weekend = d.weekday === 0 || d.weekday === 6;
    const cls = `tile${past ? ' past' : ''}${d.is_today ? ' today' : ''}${weekend ? ' weekend' : ''}${wx ? ' has-wx' : ''}`;
    h += `<div class="${cls}"><div class="top">${top}</div>${body}${wx}</div>`;
  });
  return `${h}</div></div>`;
}

// ---------------------------------------------------------------- inks
// An e-ink panel has a few inks and nothing between them. Whatever the look asks for (soft greys, tints, muted
// colours) is drawn in the nearest ink, so that the panel shows flat colour and sharp type and has nothing to dither:
// black, white, red, yellow, blue and green on a colour panel, black and white otherwise. Type stays readable on what
// is behind it (never yellow on white, never an ink on itself).
const K = [0, 0, 0];
const WH = [255, 255, 255];
const RED = [255, 0, 0];
const YEL = [255, 255, 0];
const BLU = [0, 0, 255];
const GRN = [0, 255, 0];
const same = (a, b) => a[0] === b[0] && a[1] === b[1] && a[2] === b[2];
const css3 = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;

function inkOf(r, g, b, ground, colour) {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const lum = 0.299 * r + 0.587 * g + 0.114 * b;
  if (!colour || max - min < 48) {
    if (ground) return lum < 110 ? K : WH;
    return lum > 215 ? WH : K;
  }
  let h;
  if (max === r) h = ((g - b) / (max - min)) * 60;
  else if (max === g) h = (2 + (b - r) / (max - min)) * 60;
  else h = (4 + (r - g) / (max - min)) * 60;
  h = (h + 360) % 360;
  if (h < 22 || h >= 295) return RED;
  if (h < 75) return YEL;
  if (h < 165) return GRN;
  return BLU;
}

function parse(v) {
  const m = /rgba?\(([^)]+)\)/.exec(v || '');
  if (!m) return null;
  const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
  if (p.length > 3 && p[3] < 0.05) return null;       // nothing drawn
  if (p.length > 3 && p[3] < 1) {                      // over white, as most of the looks have it
    const a = p[3];
    return [0, 1, 2].map((i) => Math.round(p[i] * a + 255 * (1 - a)));
  }
  return p.slice(0, 3);
}

function inks(shadow, colour) {
  const root = shadow.querySelector('.ma');
  if (!root) return;
  const grounds = new Map();
  const jobs = [];
  const all = [root, ...root.querySelectorAll('*')];
  // Read everything first, then write: one layout.
  all.forEach((el) => {
    const cs = getComputedStyle(el);
    const svg = el instanceof SVGElement;
    let ground = grounds.get(el.parentElement) || WH;
    const set = {};
    if (!svg) {
      const bg = parse(cs.backgroundColor);
      if (bg) {
        ground = inkOf(bg[0], bg[1], bg[2], true, colour);
        set.backgroundColor = css3(ground);
      }
      if (cs.backgroundImage && cs.backgroundImage !== 'none' && /rgb/.test(cs.backgroundImage)) {
        set.backgroundImage = cs.backgroundImage.replace(/rgba?\([^)]+\)/g, (m) => {
          const c = parse(m);
          return c ? css3(inkOf(c[0], c[1], c[2], true, colour)) : m;
        });
      }
    }
    if (!svg && el.parentElement && (el.classList.contains('pb') || el.classList.contains('trip'))) {
      const under = grounds.get(el.parentElement) || WH;      // a badge or a block in the ink of what it lies on
      if (same(ground, under) && !same(under, WH) && set.backgroundColor) {
        ground = WH;
        set.backgroundColor = css3(WH);
      }
    }
    grounds.set(el, ground);
    const onIt = (c) => {            // an ink for type or a line on this ground
      if (!c) return null;
      const light = same(ground, WH) || same(ground, YEL);
      let k = inkOf(c[0], c[1], c[2], false, colour);
      if (Math.max(...c) - Math.min(...c) < 48) k = light ? K : WH;    // a grey: whichever reads on this ground
      if (same(k, YEL) && light) k = same(ground, YEL) ? K : RED;
      if (same(k, WH) && same(ground, YEL)) k = K;
      if (same(k, ground)) k = light ? K : WH;
      return k;
    };
    if (svg) {
      const f = parse(cs.fill);
      const st = parse(cs.stroke);
      if (f) set.fill = css3(inkOf(f[0], f[1], f[2], true, colour));
      if (st) set.stroke = css3(inkOf(st[0], st[1], st[2], false, colour));
    } else {
      const fg = onIt(parse(cs.color));
      if (fg) set.color = css3(fg);
      ['Top', 'Right', 'Bottom', 'Left'].forEach((side) => {
        if (parseFloat(cs[`border${side}Width`]) > 0 && cs[`border${side}Style`] !== 'none') {
          const b = onIt(parse(cs[`border${side}Color`]));
          if (b) set[`border${side}Color`] = css3(b);
        }
      });
      if (cs.boxShadow && cs.boxShadow !== 'none') {
        set.boxShadow = cs.boxShadow.replace(/rgba?\([^)]+\)/g, (m) => {
          const k = onIt(parse(m));
          return k ? css3(k) : m;
        });
      }
    }
    if (!svg) {                                           // dots and dashes break up on a panel: lines are solid
      ['Top', 'Right', 'Bottom', 'Left'].forEach((side) => {
        if (/dotted|dashed/.test(cs[`border${side}Style`])) set[`border${side}Style`] = 'solid';
      });
    }
    if (parseFloat(cs.opacity) < 1) set.opacity = '1';
    jobs.push([el, set]);
  });
  jobs.forEach(([el, set]) => Object.assign(el.style, set));
}

// ---------------------------------------------------------------- render

export default async function render(shadow, ctx) {
  const data = (ctx && ctx.data) || {};
  const look = data.look || { theme: 'noir', colour: true, sidebar: true, badges: true, per_day: 4 };
  const host = shadow.host;
  const W = (host && host.clientWidth) || 1872;
  const H = (host && host.clientHeight) || 1404;
  const tall = H > W;
  const DW = tall ? 1200 : 1872;
  const DH = Math.round((DW * H) / W);

  let days = Array.isArray(data.days) ? data.days : [];
  if (!days.length) {
    shadow.innerHTML = `<style>${CSS}</style><div class="ma empty"><p>${esc(data.error || 'No calendar to show yet.')}</p></div>`;
    return;
  }

  await useFaces(look.theme);

  const classes = ['ma', `th-${look.theme}`];
  if (tall) classes.push('tall');
  if (!look.sidebar) classes.push('nosb');
  if (look.colour) classes.push('color');
  if (look.large) classes.push('large');
  const css = `<link rel="stylesheet" href="/static/icons/phosphor/bold/style.css">`;
  shadow.innerHTML = `${css}<style>${CSS}</style>`
    + `<div class="${classes.join(' ')}" style="width:${DW}px;height:${DH}px;zoom:${W / DW}">`
    + `<div class="wrap">${look.sidebar ? todayPanel(data, days, look) : ''}${grid(data, days, look)}</div></div>`;
  // the icons' sheet inside the widget and every face in use are in before anything is measured
  const link = shadow.querySelector('link[rel="stylesheet"]');
  const wait = (p) => Promise.race([p, new Promise((res) => setTimeout(res, 2500))]).catch(() => {});
  if (link && !link.sheet) await wait(new Promise((res) => { link.onload = res; link.onerror = res; }));
  await wait(document.fonts.ready);
  await new Promise((res) => requestAnimationFrame(() => res()));
  fit(shadow);
  inks(shadow, !!look.colour);
}

// ---------------------------------------------------------------- styles

const CSS = `
:host{display:block;position:relative;width:100%;height:100%;overflow:hidden}
*{box-sizing:border-box;margin:0;padding:0}
.ma{position:absolute;left:0;top:0;transform-origin:0 0;background:#fff;color:#000;font-family:'MA Inter',system-ui,sans-serif;overflow:hidden}
.ma.empty{position:static;width:100%;height:100%;display:flex;align-items:center;justify-content:center;font-size:20px;color:#555;padding:24px;text-align:center}
.wrap{display:flex;height:100%}
.side{width:470px;flex:none;background:#111;color:#fff;padding:44px 40px 36px;display:flex;flex-direction:column}
.col{display:contents}
/* landscape: one column, in reading order (the column groups only matter in portrait) */
.now{order:1}.plans{order:2}.binnote{order:3}.fc{order:4}
.wd{font-size:36px;font-weight:700;letter-spacing:.2em;color:#bbb;white-space:nowrap}
.big{font-family:'MA Fraunces',Georgia,serif;font-weight:800;font-size:250px;line-height:.9;margin:6px 0 0 -8px;font-variant-numeric:lining-nums}
.my{font-family:'MA Fraunces',Georgia,serif;font-weight:400;font-size:46px;margin-top:8px}
.now{display:flex;align-items:center;gap:22px;margin-top:30px}
.now i{font-size:128px;flex:none}
.now .t{font-size:84px;font-weight:700;line-height:1;white-space:nowrap}
.now .t.range{font-size:62px;display:flex;align-items:baseline;gap:.12em}
.now .hl{display:flex;align-items:baseline;gap:.2em}
.now .t.range span{color:#999;font-weight:500;font-size:.62em}
.th-poster .now .t.range span{color:#ccc}
.tall .now .t.range{font-size:44px}
.now .hl{font-size:30px;font-weight:700;margin-top:4px}
.now .hl span{color:#999;font-weight:500}
.now .c{font-size:28px;color:#ccc;margin-top:8px}
.now .f{font-size:21px;color:#999;margin-top:4px}
.now .f span{white-space:nowrap;margin-right:.9em;display:inline-block}
.plans{flex:1 1 0;min-height:0;overflow:hidden;margin-top:8px}
.lab{font-size:20px;font-weight:700;letter-spacing:.28em;color:#999;margin:22px 0 10px}
.ag{display:grid;grid-template-columns:max-content 1fr;column-gap:12px;row-gap:9px;font-size:27px;line-height:1.2}
.row{display:contents}
.ag .tm{color:#bbb;font-weight:600;font-size:23px;padding-top:3px}
.ag .none{grid-column:1/-1;color:#888;font-style:italic}
.ag .what{display:flex;align-items:flex-start;gap:4px 6px;min-width:0}
.ag .what.full{grid-column:1/-1}
.ag .what .nm{flex:1 1 0;min-width:0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.pb{display:inline-flex;align-items:center;justify-content:center;flex:none;min-width:1.5em;height:1.5em;padding:0 .3em;border-radius:1em;background:var(--pc,#000);color:#fff;font-family:'MA Inter',system-ui,sans-serif;font-size:.62em;font-weight:800;font-style:normal;letter-spacing:.02em;line-height:1;vertical-align:.12em;margin-right:.35em;text-transform:none}
.ag .pb{font-size:.6em;margin:.25em 0 0 0}
.ma:not(.color) .pb{background:#fff;color:#000;box-shadow:inset 0 0 0 2px #000}
.binnote{margin-top:18px;display:flex;align-items:center;gap:16px;background:#fff;color:#000;border-radius:16px;padding:18px 22px;font-size:24px;font-weight:700}
.binnote i{font-size:40px}
.fc{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:20px;text-align:center}
.fc .d{font-size:22px;font-weight:700;letter-spacing:.14em;color:#999}
.fc i{font-size:66px;margin:8px 0 4px;display:block}
.fc .h{font-size:27px;font-weight:700;white-space:nowrap}
.fc .h span{color:#888;font-weight:500}
.fc .r{font-size:19px;color:#999;margin-top:2px}
.main{flex:1;display:flex;flex-direction:column;padding:40px 32px 32px 30px;min-width:0}
.mh{display:flex;align-items:baseline;gap:20px;margin-bottom:18px}
.mh .m{font-family:'MA Fraunces',Georgia,serif;font-weight:600;font-size:60px;line-height:1}
.mh .s{font-size:22px;color:#777}
.mh .note{margin-left:auto;font-size:19px;color:#888;font-style:italic}
.dow{display:grid;grid-template-columns:repeat(7,1fr);gap:8px;margin-bottom:8px}
.dow div{font-size:19px;font-weight:700;letter-spacing:.2em;color:#777;padding-left:14px}
.grid{flex:1;display:grid;grid-template-columns:repeat(7,1fr);gap:8px;min-height:0}
.tile{position:relative;background:#ececec;border-radius:14px;padding:10px 12px;display:flex;flex-direction:column;gap:6px;overflow:hidden;min-width:0}
.tile.past{background:transparent;border:2px dashed #ccc;color:#aaa}
.tile.today{background:#111;color:#fff}
.trip .pb,.ev .pb{font-size:.66em}
.top{display:flex;align-items:center;min-height:38px}
.num{font-family:'MA Fraunces',Georgia,serif;font-weight:600;font-size:34px;line-height:1;font-variant-numeric:lining-nums}
.mo{font-size:15px;font-weight:700;letter-spacing:.18em;margin-left:8px;color:#777}
.bins{margin-left:auto;display:flex;gap:4px;font-size:24px}
.ev{font-size:20px;line-height:1.2;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ev .tm{font-size:17px;color:#666;font-weight:600;margin-left:4px;white-space:nowrap}
.today .ev .tm{color:#aaa}
.past .ev .tm{color:#bbb}
.trip{font-size:18px;font-weight:700;border:2px solid #000;background:#fff;border-radius:10px;padding:4px 10px;line-height:1.2;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.trip.gap,.trip.held{visibility:hidden}
.trip.long,.trip.gap{display:block;white-space:nowrap;text-overflow:clip}
.grid{position:relative}
.grid>.trip.bar{position:absolute;z-index:2;box-sizing:border-box;margin:0}
.cake{display:inline-block;width:1.2em;height:1.2em;vertical-align:-.2em;margin-right:.28em}
.cake *{fill:currentColor}
.color .cake *{stroke:#111;stroke-width:.9;stroke-linejoin:round;paint-order:stroke}
.color .cake .f{fill:#f5c400}
.color .cake .c1{fill:#1f5fd0}
.color .cake .c2{fill:#1c8f3c}
.color .cake .c3{fill:#1f5fd0}
.color .cake .t{fill:#e0262d}
.color .cake .b{fill:#f5c400}
.more{font-size:16px;color:#777;font-weight:700;flex:none}
.tile>.ev,.tile>.trip,.tile>.top{flex:none}
.nosb .main{padding-left:36px}
.nosb .tile.has-wx{padding-bottom:50px}
.cwx{position:absolute;right:12px;bottom:10px;display:flex;align-items:center;gap:6px;font-size:20px;font-weight:700;line-height:1}
.cwx i{font-size:36px}
.cwx .lo{opacity:.55;font-weight:500}

/* Paper: a printed desk planner */
.th-paper .side{background:#fff;color:#000;border-right:2px solid #000}
.th-paper .wd{color:#555;font-family:'MA Cormorant',serif;font-style:italic;letter-spacing:.04em;font-size:40px;font-weight:600}
.th-paper .big,.th-paper .my,.th-paper .mh .m,.th-paper .num,.th-paper .lab{font-family:'MA Cormorant',Georgia,serif}
.th-paper .big{font-weight:700;font-size:290px}
.th-paper .my{font-style:italic;font-weight:600;font-size:50px}
.th-paper .now .c,.th-paper .now .f,.th-paper .ag .tm,.th-paper .fc .d,.th-paper .fc .r{color:#555}
.th-paper .lab{color:#000;font-style:italic;letter-spacing:.02em;font-size:30px;font-weight:700;border-bottom:1px solid #000;padding-bottom:4px}
.th-paper .binnote{background:#000;color:#fff;border-radius:0}
.th-paper .mh .m{font-weight:700;font-style:italic;font-size:70px}
.th-paper .dow div{color:#000;border-bottom:2px solid #000;padding-bottom:6px}
.th-paper .grid{gap:0 14px}
.th-paper .tile{background:transparent;border-radius:0;border-bottom:1px solid #000;padding:10px 2px}
.th-paper .tile.past{border:0;border-bottom:1px solid #bbb;color:#999}
.th-paper .tile.today{background:transparent;color:#000;border-bottom:5px double #000}
.th-paper .tile.today .num{text-decoration:underline;text-underline-offset:5px;text-decoration-thickness:3px}
.th-paper .tile.today .ev .tm{color:#555}
.th-paper .num{font-size:42px;font-weight:700}
.th-paper .ev .tm{color:#555;font-style:italic}
.th-paper .trip{border:0;border-radius:0;background:transparent;font-family:'MA Cormorant',serif;font-style:italic;font-size:24px;padding:0;border-top:2px solid #000;border-bottom:2px solid #000}
.th-paper .trip.cont{color:#555;border-style:solid;border-color:#888}

/* Poster: heavy grotesk, hard edges */
.th-poster{font-family:'MA Archivo',sans-serif}
.th-poster .side{background:#fff;color:#000;border-right:10px solid #000}
.th-poster .wd{color:#000;font-weight:900;font-size:48px;letter-spacing:.02em}
.th-poster .big,.th-poster .my,.th-poster .mh .m,.th-poster .num{font-family:'MA Archivo',sans-serif}
.th-poster .big{font-weight:900;font-size:330px;letter-spacing:-.06em;line-height:.8;margin-top:14px}
.th-poster .my{font-weight:900;font-size:40px;text-transform:uppercase}
.th-poster .now{background:#000;color:#fff;padding:20px 22px;margin-top:28px}
.th-poster .now .hl span,.th-poster .now .c,.th-poster .now .f{color:#ccc}
.th-poster .lab{color:#000;font-weight:900;font-size:24px;letter-spacing:.06em;border-bottom:5px solid #000;padding-bottom:6px}
.th-poster .ag{font-weight:700}
.th-poster .ag .tm{color:#000;font-weight:900}
.th-poster .fc .d{color:#000;font-weight:900}
.th-poster .fc .h span{color:#555}
.th-poster .binnote{border:5px solid #000;border-radius:0;font-weight:900;text-transform:uppercase;font-size:22px}
.th-poster .mh .m{font-weight:900;text-transform:uppercase;font-size:66px;letter-spacing:-.02em}
.th-poster .mh .s{color:#000;font-weight:700}
.th-poster .dow div{background:#000;color:#fff;font-weight:900;padding:6px 10px;letter-spacing:.1em}
.th-poster .grid,.th-poster .dow{gap:6px}
.th-poster .tile{background:#fff;border:4px solid #000;border-radius:0}
.th-poster .tile.past{border:4px solid #ccc;color:#aaa}
.th-poster .tile.today{background:#000}
.th-poster .num{font-weight:900;font-size:40px;letter-spacing:-.04em}
.th-poster .ev{font-weight:700;font-size:19px}
.th-poster .ev .tm{color:#000;font-weight:900}
.th-poster .today .ev .tm{color:#fff}
.th-poster .past .ev .tm{color:#aaa}
.th-poster .trip{background:#000;color:#fff;border-radius:0;border:0;font-weight:900;text-transform:uppercase;font-size:16px}
.th-poster .trip.cont{background:repeating-linear-gradient(45deg,#000 0 6px,#fff 6px 12px);color:transparent}
.th-poster .cwx{font-weight:900}

/* Ledger: monospaced, dotted rules */
.th-ledger,.th-ledger .big,.th-ledger .my,.th-ledger .mh .m,.th-ledger .num{font-family:'MA Plex Mono',monospace}
.th-ledger .side{background:#fff;color:#000;border-right:3px dotted #000}
.th-ledger .wd{color:#000;letter-spacing:.06em;font-weight:700;font-size:44px}
.th-ledger .big{font-weight:700;font-size:230px;letter-spacing:-.04em;line-height:1;margin-top:10px}
.th-ledger .my{font-size:34px;text-transform:uppercase;letter-spacing:.08em}
.th-ledger .now .t{font-size:70px}
.th-ledger .now .hl{font-size:26px}
.th-ledger .now .c{font-size:24px}
.th-ledger .now .f{font-size:18px;letter-spacing:-.03em}
.th-ledger .now .c,.th-ledger .now .f,.th-ledger .ag .tm,.th-ledger .fc .d,.th-ledger .fc .r,.th-ledger .lab{color:#555}
.th-ledger .fc .h{font-size:21px;letter-spacing:-.05em}
.th-ledger .lab{font-weight:700;font-size:24px;letter-spacing:.1em}
.th-ledger.tall .lab{font-size:20px}
.th-ledger .ag{font-size:24px}
.th-ledger .binnote{background:#fff;border:3px dashed #000;border-radius:0;font-size:21px}
.th-ledger .mh .m{font-size:50px;font-weight:700;text-transform:uppercase;letter-spacing:.04em}
.th-ledger .dow div{color:#000;border-bottom:3px dotted #000;padding-bottom:4px}
.th-ledger .grid{gap:0}
.th-ledger .tile{background:transparent;border-radius:0;border-right:2px dotted #888;border-bottom:2px dotted #888}
.th-ledger .tile.past{border:0;border-right:2px dotted #ccc;border-bottom:2px dotted #ccc;color:#aaa}
.th-ledger .tile.today{background:#000}
.th-ledger .num{font-size:30px;font-weight:700}
.th-ledger .ev{font-size:17px}
.th-ledger .ev .tm{font-size:16px;font-weight:400}
.th-ledger .trip{border-radius:0;border:2px solid #000;font-size:16px}
.th-ledger .trip.cont{border-style:dotted}
.th-ledger .cwx{font-size:17px}

/* Soft: airy, light weights */
.th-soft,.th-soft .big,.th-soft .my,.th-soft .mh .m,.th-soft .num{font-family:'MA Manrope',sans-serif}
.ma.th-soft{background:#f2f2f2}
.th-soft .side{background:#ddd;color:#000;margin:24px 0 24px 24px;border-radius:36px;padding:40px 36px}
.th-soft .wd{color:#555;font-weight:500;letter-spacing:.16em}
.th-soft .big{font-weight:300;font-size:270px;letter-spacing:-.05em}
.th-soft .my{font-weight:300;font-size:42px}
.th-soft .now .t{font-weight:300;font-size:90px}
.th-soft .now .c,.th-soft .now .f,.th-soft .ag .tm,.th-soft .fc .d,.th-soft .fc .r,.th-soft .lab{color:#555}
.th-soft .ag{font-weight:500}
.th-soft .binnote{border-radius:24px;font-weight:500}
.th-soft .mh .m{font-weight:300;font-size:62px;letter-spacing:-.02em}
.th-soft .dow div{color:#777;font-weight:500}
.th-soft .grid,.th-soft .dow{gap:12px}
.th-soft .tile{background:#fff;border-radius:24px;padding:14px 16px}
.th-soft .tile.past{background:transparent;border:0;color:#aaa}
.th-soft .tile.today{background:#fff;color:#000;box-shadow:inset 0 0 0 5px #000}
.th-soft .num{font-weight:300;font-size:36px}
.th-soft .today .num{font-weight:700}
.th-soft .today .ev .tm{color:#666}
.th-soft .ev{font-weight:500;font-size:19px}
.th-soft .ev .tm{font-weight:500;color:#888}
.th-soft .trip{border:0;background:#ccc;font-weight:700}
.th-soft .trip.cont{background:#e2e2e2;color:#777}

/* Portrait: the today panel becomes a band across the top, in three columns */
.tall .wrap{flex-direction:column}
.tall .side{width:auto;flex-direction:row;gap:34px;padding:30px 34px 28px;margin:0;border-right:0}
.tall .col{display:flex;flex-direction:column;min-width:0}
.tall .ca{flex:none}
.tall .cb{flex:none;width:360px}
.tall .cc{flex:1}
.tall .big{font-size:190px}
.tall .my{font-size:34px;white-space:nowrap}
.tall .now{margin-top:0;gap:14px}
.tall .now i{font-size:84px}
.tall .now .t{font-size:56px}
.tall .now .hl{font-size:22px;margin-top:2px}
.tall .now .c{font-size:21px;margin-top:4px}
.tall .now .f{font-size:16px}
.tall .fc{margin-top:auto;padding-top:14px}
.tall .fc i{font-size:44px;margin:4px 0 2px}
.tall .fc .h{font-size:19px}
.tall .fc .d{font-size:16px}
.tall .fc .r{font-size:14px}
.tall .plans{margin-top:0}
.tall .lab{margin:0 0 8px;font-size:17px}
.tall .dg ~ .dg .lab{margin-top:14px}
.th-ledger.tall .now .t{font-size:46px}
.th-ledger.tall .now .hl{font-size:19px}
.th-ledger.tall .fc .h{font-size:16px}
.tall .ag{font-size:23px;row-gap:6px}
.tall .ag .tm{font-size:20px}
.tall .binnote{margin-top:auto;padding:12px 16px;font-size:20px;border-radius:12px}
.tall .binnote i{font-size:30px}
.tall .main{padding:24px}
.tall .mh{margin-bottom:12px}
.tall .mh .m{font-size:44px}
.tall .mh .s{font-size:18px}
.tall .dow div{font-size:15px;letter-spacing:.12em;padding-left:8px}
.tall .grid,.tall .dow{gap:6px}
.tall .tile{padding:8px 9px;gap:4px;border-radius:10px}
.tall .num{font-size:28px}
.tall .top{min-height:30px}
.tall .bins{font-size:19px;gap:2px}
.tall .ev{font-size:16px;line-height:1.15}
.tall .ev .tm{font-size:14px;margin-left:3px}
.tall .trip{font-size:14px;padding:3px 7px}
.tall .cwx{font-size:16px;right:8px;bottom:8px}
.tall .cwx i{font-size:28px}
.tall.nosb .tile.has-wx{padding-bottom:40px}
.tall.nosb .main{padding-left:24px}
.th-soft.tall .side{margin:18px 18px 0;border-radius:28px}
.th-paper.tall .side{border-bottom:2px solid #000}
.th-poster.tall .side{border-bottom:10px solid #000}
.th-ledger.tall .side{border-bottom:3px dotted #000}
.th-paper.tall .big{font-size:220px}
.th-poster.tall .big{font-size:230px}
.th-ledger.tall .big{font-size:170px}
.th-ledger.tall .ev{font-size:14px}
.th-paper.tall .num{font-size:34px}
.th-poster.tall .num{font-size:32px}
.th-poster.tall .trip{font-size:12px;letter-spacing:.02em;line-height:1.25}

/* Muted colour: dithered tones, and each event edged in its calendar's colour */
/* Larger type for the events, where a panel is read from across a room. */
.large .tile .ev,.large .tile .trip,.large .tile .more,.large .ag .row{zoom:1.2}
/* Type that keeps its weight once a panel has only ink or no ink for each dot. */
.ma .ev,.ma .ag .row,.ma .ev .tm,.ma .now .c,.ma .now .f,.ma .fc .r,.ma .fc .h span,.ma .mh .s,.ma .more{font-weight:600}
.color{--rust:#8C2A1C;--navy:#1F2E5C;--forest:#2F5A38;--ochre:#B08A2E;--slate:#4F6A92;--blush:#F2D6CC;--cream:#F4EAC8;--sage:#DCE5D2}
.color .ph-recycle{color:var(--forest)}
.color .ph-sun,.color .ph-cloud-sun{color:var(--ochre)}
.color .ph-cloud-rain,.color .ph-cloud-snow,.color .ph-cloud-lightning{color:var(--slate)}
.color .tile.today{background:var(--rust);color:#fff}
.color .tile.today .ev .tm{color:#fff}
.color .tile.today i{color:#fff}
.color .ev.hasc{border-left:5px solid var(--ec);padding-left:7px;margin-left:-2px}
.color .tile.today .ev.hasc{border-left-color:#fff}
.color .tile.past .ev.hasc{border-left-color:color-mix(in srgb,var(--ec) 35%,#fff)}
.color .trip.hasc{border-color:var(--ec);background:var(--ec);color:#fff}
.color .trip.cont.hasc{background:#fff;color:#000}
.color .ag .what.hasc{border-left:5px solid var(--ec);padding-left:10px}
.color.th-noir .side{background:#1d1d1d}
.color.th-noir .big,.color.th-noir .lab{color:var(--cream)}
.color.th-noir .side .ph-sun,.color.th-noir .side .ph-cloud-sun{color:#E8C468}
.color.th-noir .side .ph-cloud-rain,.color.th-noir .side .ph-cloud-snow{color:#B9C6DC}
.color.th-noir .tile:not(.past):not(.today){background:#fff;box-shadow:inset 0 0 0 2px #000}
.color.th-noir .tile.weekend:not(.past):not(.today){background:var(--cream)}
.color.th-paper .big,.color.th-paper .mh .m{color:var(--rust)}
.color.th-paper .tile.today,.color.th-soft .tile.today{color:#000}
.color.th-paper .tile.today{background:transparent;border-bottom-color:var(--rust)}
.color.th-paper .tile.today .num,.color.th-soft .tile.today .num{color:var(--rust)}
.color.th-paper .tile.today .ev .tm,.color.th-soft .tile.today .ev .tm{color:#555}
.color.th-paper .tile.today .ev.hasc,.color.th-soft .tile.today .ev.hasc{border-left-color:var(--ec)}
.color.th-paper .tile.today .ph-cloud-rain,.color.th-soft .tile.today .ph-cloud-rain,.color.th-paper .tile.today .ph-cloud-snow,.color.th-soft .tile.today .ph-cloud-snow{color:var(--slate)}
.color.th-paper .tile.today .ph-sun,.color.th-soft .tile.today .ph-sun,.color.th-paper .tile.today .ph-cloud-sun,.color.th-soft .tile.today .ph-cloud-sun{color:var(--ochre)}
.color.th-paper .tile.today .ph-recycle,.color.th-soft .tile.today .ph-recycle{color:var(--forest)}
.color.th-paper .tile.today .ph-trash,.color.th-soft .tile.today .ph-trash,.color.th-paper .tile.today .ph-cloud,.color.th-soft .tile.today .ph-cloud{color:#000}
.color.th-paper .binnote{background:var(--rust)}
.ma.color .binnote{background:#ff0!important;color:#000!important;border:4px solid #000!important}
.ma.color .binnote i{color:#000!important}
.color.th-poster .now,.color.th-poster .dow div{background:var(--navy)}
.color.th-poster .now i{color:#fff}
.color.th-poster .big{color:var(--rust)}
.color.th-poster .trip.hasc{background:var(--ec);color:#fff}
.color.th-poster .trip.cont.hasc{background:repeating-linear-gradient(45deg,var(--ec) 0 6px,#fff 6px 12px);color:transparent}
.color.th-ledger .tile.today{background:var(--navy)}
.color.th-ledger .wd,.color.th-ledger .lab{color:var(--rust)}
.ma.color.th-soft,.color.th-soft .tile.past{background:#fff}
.color.th-soft .side{background:var(--sage)}
.color.th-soft .tile:not(.past){background:#fff;box-shadow:inset 0 0 0 2px #999}
.color.th-soft .tile.today{background:var(--blush);box-shadow:inset 0 0 0 4px var(--rust)}
`;
