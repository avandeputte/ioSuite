/* ioSuite Weather: the start page's weather in the panel's solid inks.

   Everything is drawn in black, white, red, yellow, blue and green only (black and white in the mono look), and the
   manifest asks Tesserae not to dither this cell, so type and lines stay solid on e-ink. The icons are drawn here
   (no icon font), with a dark outline so they read on either ground. Sizes are in em of one unit that render()
   works out from the cell, so the same blocks fill a small cell and a whole panel. */

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const FACE = 'IW Archivo';

async function useFace() {
  if (typeof document === 'undefined') return;
  if (!document.getElementById('iosuite-weather-face')) {
    const el = document.createElement('style');
    el.id = 'iosuite-weather-face';
    const url = new URL('./static/fonts/archivo-normal-500_900.woff2', import.meta.url).href;
    el.textContent = `@font-face{font-family:'${FACE}';src:url('${url}') format('woff2');font-weight:500 900;font-style:normal;font-display:block}`;
    document.head.appendChild(el);
  }
  try {
    await Promise.race([
      Promise.all([document.fonts.load(`800 40px '${FACE}'`, '0123456789°'), document.fonts.load(`600 20px '${FACE}'`, 'Monday')]),
      new Promise((res) => setTimeout(res, 3000)),
    ]);
  } catch (e) { /* the fallback face still reads */ }
}

// ---------------------------------------------------------------- icons (48 x 48, classes say which ink)
const CLOUD = 'M13.5 37a8.5 8.5 0 0 1-1.2-16.9A11.5 11.5 0 0 1 34.6 17 10 10 0 0 1 35 37z';
const SUN_RAYS = [0, 45, 90, 135, 180, 225, 270, 315].map((a) => `<path class="k" transform="rotate(${a} 24 24)" d="M24 3.5v6"/>`).join('');
const ICONS = {
  sun: `<circle class="sun o" cx="24" cy="24" r="9.5"/>${SUN_RAYS}`,
  partly: `<g transform="translate(9 -6) scale(.72)"><circle class="sun o" cx="24" cy="24" r="9.5"/>${SUN_RAYS}</g><path class="cl o" transform="translate(-2 6) scale(.92)" d="${CLOUD}"/>`,
  cloud: `<path class="cl o" transform="translate(0 2)" d="${CLOUD}"/>`,
  fog: `<path class="cl o" transform="translate(0 -5)" d="${CLOUD}"/><path class="k" d="M9 38.5h30M14 44h20"/>`,
  rain: `<path class="cl o" transform="translate(0 -6)" d="${CLOUD}"/><path class="wet" d="M16 36l-2.5 7M24.5 36L22 43M33 36l-2.5 7"/>`,
  snow: `<path class="cl o" transform="translate(0 -6)" d="${CLOUD}"/><g class="ice"><circle cx="15" cy="39" r="2.4"/><circle cx="24" cy="42.5" r="2.4"/><circle cx="33" cy="39" r="2.4"/></g>`,
  thunder: `<path class="cl o" transform="translate(0 -6)" d="${CLOUD}"/><path class="bolt o" d="M26 30l-8 9.5h6L21.5 47l9-10.5h-6z"/>`,
};

function iconName(code) {
  if (code == null) return 'cloud';
  if (code <= 1) return 'sun';
  if (code === 2) return 'partly';
  if (code === 3) return 'cloud';
  if (code === 45 || code === 48) return 'fog';
  if (code >= 95) return 'thunder';
  if (code >= 71 && code <= 77) return 'snow';
  return 'rain';
}
const icon = (code, cls = '') => `<svg class="ic ${cls}" viewBox="0 0 48 48" aria-hidden="true">${ICONS[iconName(code)]}</svg>`;
const DROP = '<svg class="drop" viewBox="0 0 12 16" aria-hidden="true"><path d="M6 1.2C3.6 5 1.5 7.6 1.5 10.4a4.5 4.5 0 0 0 9 0C10.5 7.6 8.4 5 6 1.2z"/></svg>';

const deg = (v) => (v == null ? '–' : `${v}°`);
const rain = (v, always) => (v == null || (!always && v < 20) ? '' : `<span class="rain${v >= 50 ? ' much' : ''}">${DROP}${v}%</span>`);

// ---------------------------------------------------------------- blocks; each says how many units it needs
function todayBlock(d, look) {
  const t = d.today || {};
  const now = d.now || {};
  const current = look.current && now.temp != null;
  const code = current ? now.code ?? t.code : t.code ?? now.code;
  const cond = (current ? now.cond || t.cond : t.cond || now.cond) || '';
  const big = current
    ? `<div class="big">${deg(now.temp)}</div><div class="hl"><b>H ${deg(t.hi)}</b> <span>L ${deg(t.lo)}</span>${now.feels != null && now.feels !== now.temp ? ` <span>Feels ${deg(now.feels)}</span>` : ''}</div>`
    : `<div class="big">${deg(t.hi)}<span class="lo">${deg(t.lo)}</span></div>`;
  const facts = [];
  if (look.details) {
    if (t.sunrise) facts.push(['Sunrise', t.sunrise]);
    if (t.sunset) facts.push(['Sunset', t.sunset]);
    if (now.uv != null) facts.push(['UV', `${now.uv}`, now.uv >= 8 ? 'bad' : now.uv >= 6 ? 'warn' : '']);
    if (now.wind != null) facts.push(['Wind', `${now.wind} ${now.windUnit || ''}`.trim()]);
    if (t.air) facts.push(['Air', t.air, /unhealthy|hazard|poor|bad/i.test(t.air) ? 'bad' : /good|excellent/i.test(t.air) ? 'good' : '']);
  }
  const html = `<section class="today">
    <div class="main">${icon(code, 'huge')}
      <div class="nums">${look.place && d.place ? `<div class="place">${esc(d.place)}</div>` : ''}${big}
        <div class="cond">${esc(cond)}${rain(t.rain, true)}</div></div></div>
    ${facts.length ? `<div class="facts">${facts.map(([k, v, c]) => `<div class="fact ${c || ''}"><span>${k}</span><b>${esc(v)}</b></div>`).join('')}</div>` : ''}
  </section>`;
  return { html, w: Math.max(23.5, facts.length * 5.4), h: (facts.length ? 12.4 : 8.6) + (look.place && d.place ? 1.5 : 0) + (current ? 1.4 : 0) };
}

function hoursBlock(d, n) {
  const hours = (d.hours || []).slice(0, n);
  if (!hours.length) return null;
  const html = `<section class="cols hours" style="--n:${hours.length}">${hours.map((h) => `<div class="col">
    <div class="when">${esc(h.at)}</div>${icon(h.code)}<div class="t">${deg(h.temp)}</div><div class="r">${rain(h.rain)}</div></div>`).join('')}</section>`;
  return { html, w: hours.length * 4, h: 8.2 };
}

function daysBlock(d, skipToday) {
  const days = (d.days || []).slice(skipToday ? 1 : 0, 5);
  if (!days.length) return null;
  const html = `<section class="cols days" style="--n:${days.length}">${days.map((x, i) => `<div class="col">
    <div class="when">${!skipToday && i === 0 ? 'Today' : esc(x.day)}</div>${icon(x.code, 'mid')}<div class="t">${deg(x.hi)}</div><div class="lo">${deg(x.lo)}</div>
    <div class="r">${rain(x.rain)}</div></div>`).join('')}</section>`;
  return { html, w: days.length * 5.6, h: 11.6 };
}

const SEVERE = { Extreme: 4, Severe: 3, Moderate: 2, Minor: 1 };

function warning(d) {
  const all = (d.warnings || []).slice().sort((a, b) => (SEVERE[b.severity] || 0) - (SEVERE[a.severity] || 0));
  if (!all.length) return '';
  return `<div class="alert"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5L1.5 21h21zM12 9v6M12 17.2v1.6"/></svg>
    <b>${esc(all[0].event)}</b>${all.length > 1 ? `<span>+${all.length - 1} more</span>` : ''}</div>`;
}

const CSS = `
:host{display:block;width:100%;height:100%}
.w{--g:#fff;--k:#000;--red:#f00;--yellow:#ff0;--blue:#00f;--green:#0f0;
  box-sizing:border-box;width:100%;height:100%;overflow:hidden;background:var(--g);color:var(--k);display:flex;flex-direction:column;
  font-family:'${FACE}',system-ui,-apple-system,"Segoe UI",sans-serif;font-weight:700;line-height:1.1;
  -webkit-font-smoothing:none;text-rendering:geometricPrecision}
.w.black{--g:#000;--k:#fff}
.w.mono{--red:var(--k);--yellow:var(--g);--blue:var(--k);--green:var(--k)}
.body{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:space-around;padding:.9em 1em;gap:.7em}
.body.row{flex-direction:row;align-items:center;justify-content:space-around;gap:1.6em}
.body.row section{flex:0 0 auto}
.body.row>.rule{width:.14em;height:80%;align-self:center}
.rest{flex:1 1 0;min-width:0;align-self:stretch;display:flex;flex-direction:column;justify-content:space-around;gap:.7em}
.body.row>.today{flex:0 0 auto}
section{min-width:0}
.rule{flex:0 0 auto;height:.14em;background:var(--k)}

.ic{display:block;width:2.6em;height:2.6em;overflow:visible}
.ic.mid{width:3.6em;height:3.6em}
.ic.huge{width:7.6em;height:7.6em;flex:0 0 auto}
.ic *{fill:none;stroke-linecap:round;stroke-linejoin:round}
.ic .k{stroke:var(--k);stroke-width:3.2}
.ic .o{stroke:var(--k);stroke-width:2.8}
.ic .sun{fill:var(--yellow)}
.ic .cl{fill:var(--g)}
.ic .wet{stroke:var(--blue);stroke-width:3.6}
.ic .ice{fill:var(--blue)}
.ic .bolt{fill:var(--yellow);stroke-width:2.2}
.mono .ic .ice{fill:var(--k)}

.today{display:flex;flex-direction:column;gap:.7em}
.today .main{display:flex;align-items:center;justify-content:center;gap:1.1em}
.nums{min-width:0}
.place{font-size:1.15em;font-weight:800;letter-spacing:.06em;text-transform:uppercase;margin-bottom:.25em;white-space:nowrap;overflow:hidden;text-overflow:clip}
.big{font-size:5em;font-weight:800;line-height:.9;letter-spacing:-.03em;white-space:nowrap}
.big .lo{font-size:.52em;font-weight:700;margin-left:.3em;letter-spacing:-.01em}
.hl{font-size:1.25em;margin-top:.35em;white-space:nowrap}
.hl span{font-weight:600;margin-left:.5em}
.cond{font-size:1.5em;font-weight:700;margin-top:.4em;display:flex;align-items:center;flex-wrap:wrap;gap:.1em .6em}
.rain{display:inline-flex;align-items:center;gap:.22em;font-weight:800;color:var(--blue);white-space:nowrap}
.black .rain{color:var(--k)}
.black .rain.much{background:var(--k);color:var(--g)}
.black .ic .wet{stroke:var(--k)}
.black .ic .ice{fill:var(--k)}
.rain.much{background:var(--blue);color:#fff;padding:.06em .32em .1em}
.mono .rain.much{background:var(--k);color:var(--g)}
.drop{width:.6em;height:.8em;flex:0 0 auto}
.drop path{fill:currentColor}
.facts{display:flex;justify-content:space-around;gap:.5em;border-top:.14em solid var(--k);padding-top:.6em}
.fact{display:flex;flex-direction:column;align-items:center;gap:.22em;min-width:0}
.fact span{font-size:.92em;font-weight:800;letter-spacing:.08em;text-transform:uppercase}
.fact b{font-size:1.35em;font-weight:800;white-space:nowrap;padding:.04em .3em .08em}
.fact.bad b{background:var(--red);color:#fff}
.fact.warn b{background:var(--yellow);color:#000}
.fact.good b{background:var(--green);color:#000}
.mono .fact.bad b,.mono .fact.warn b,.mono .fact.good b{background:var(--k);color:var(--g)}

.cols{display:grid;grid-template-columns:repeat(var(--n),1fr);align-items:start}
.body.row>.hours{width:calc(var(--n)*4em)}
.body.row>.days{width:calc(var(--n)*5.6em)}
.col{display:flex;flex-direction:column;align-items:center;gap:.28em;min-width:0}
.col .when{font-size:1.05em;font-weight:800;letter-spacing:.05em;text-transform:uppercase;white-space:nowrap}
.col .t{font-size:1.5em;font-weight:800;white-space:nowrap}
.col .r{font-size:.95em;min-height:1.25em}
.days .col .when{font-size:1.25em}
.days .col .t{font-size:1.9em}
.days .col .lo{font-size:1.45em;font-weight:600}
.days .col .r{font-size:1.08em}

.alert{flex:0 0 auto;display:flex;align-items:center;gap:.5em;background:var(--red);color:#fff;padding:.4em 1em;font-size:1.3em;font-weight:800;white-space:nowrap;overflow:hidden}
.mono .alert{background:var(--k);color:var(--g)}
.alert svg{width:1.15em;height:1.15em;flex:0 0 auto}
.alert path{fill:none;stroke:currentColor;stroke-width:2.4;stroke-linejoin:round;stroke-linecap:round}
.alert span{font-weight:700}
.none{width:100%;height:100%;display:flex;align-items:center;justify-content:center;text-align:center;box-sizing:border-box;padding:1.2em;font-size:20px;font-weight:600;line-height:1.35;background:#fff;color:#000}
`;

// Which blocks to draw, stacked or side by side, and the size of one unit: the arrangement whose unit is larger.
function arrange(d, look, W, H, alertH) {
  const wants = { all: ['today', 'hours', 'days'], today: ['today'], hours: ['hours'], days: ['days'], today_days: ['today', 'days'] }[look.show] || ['today', 'hours', 'days'];
  const PAD_W = 2, PAD_H = 1.8, GAP = 1.5, GAP_ROW = 3.6;
  const make = (nHours) => wants.map((k) => (k === 'today' ? todayBlock(d, look) : k === 'hours' ? hoursBlock(d, nHours) : daysBlock(d, wants.includes('today')))).filter(Boolean);
  const fit = (how, blocks, w, h) => ({ how, blocks, u: Math.min(W / (w + PAD_W), (H - alertH) / (h + PAD_H)) });
  const ways = [];
  for (const n of wants.includes('hours') ? [12, 8, 6] : [0]) {
    const blocks = make(n);
    if (!blocks.length) continue;
    const ws = blocks.map((b) => b.w), hs = blocks.map((b) => b.h), sum = (a) => a.reduce((x, y) => x + y, 0);
    ways.push(fit('stack', blocks, Math.max(...ws), sum(hs) + GAP * (blocks.length - 1)));
    if (blocks.length > 1) ways.push(fit('row', blocks, sum(ws) + GAP_ROW * (blocks.length - 1), Math.max(...hs)));
    if (blocks.length === 3) ways.push(fit('side', blocks, ws[0] + GAP_ROW + Math.max(ws[1], ws[2]), Math.max(hs[0], hs[1] + hs[2] + GAP)));
  }
  return ways.reduce((best, x) => (!best || x.u > best.u * 1.04 ? x : best), null);
}

export default async function render(shadow, ctx) {
  const data = (ctx && ctx.data) || {};
  const look = data.look || { show: 'all', colour: true, details: true, place: true };
  const host = shadow.host;
  const W = (host && host.clientWidth) || 800;
  const H = (host && host.clientHeight) || 480;
  await useFace();
  if (!data.today && !(data.days || []).length && !(data.hours || []).length) {
    shadow.innerHTML = `<style>${CSS}</style><div class="none">${esc(data.error || 'No weather to show')}</div>`;
    return;
  }
  const alert = warning(data);
  let got = arrange(data, look, W, H, 0);
  if (alert && got) got = arrange(data, look, W, H, got.u * 1.3 * 2.1);   // the banner's height at that unit
  if (!got) {
    shadow.innerHTML = `<style>${CSS}</style><div class="none">${esc(data.error || 'No weather to show')}</div>`;
    return;
  }
  const u = Math.max(6, Math.floor(got.u * 4) / 4);
  const rule = '<div class="rule"></div>';
  const [first, ...rest] = got.blocks.map((b) => b.html);
  const body = got.how === 'side'
    ? `<div class="body row">${first}${rule}<div class="rest">${rest.join(rule)}</div></div>`
    : `<div class="body${got.how === 'row' ? ' row' : ''}">${[first, ...rest].join(rule)}</div>`;
  shadow.innerHTML = `<style>${CSS}</style><div class="w${look.black ? ' black' : ''}${look.colour === false ? ' mono' : ''}" style="font-size:${u}px">${alert}${body}</div>`;
}
