/* ioSuite Week Weather: the days ahead, a row a day, with low and high on one scale. */
import { esc, useFace, head, headUnit, mount, none, size, unit, icon, deg, DROP } from './static/kit.js';

const CSS = `
.days{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:space-around;padding:.3em .9em}
.d{display:flex;align-items:center;gap:.7em;min-height:0}
.d+.d{border-top:.1em solid var(--k)}
.d{flex:1}
.d .when{flex:0 0 3.3em;font-size:1.25em;font-weight:900;letter-spacing:.05em;text-transform:uppercase;white-space:nowrap}
.d .ic{width:2.5em;height:2.5em}
.d .words{flex:1 1 8em;min-width:0;font-weight:600;white-space:nowrap;overflow:hidden}
.d .lo{flex:0 0 2.3em;text-align:right;font-size:1.3em;font-weight:600}
.d .hi{flex:0 0 2.3em;font-size:1.5em;font-weight:900}
.d .range{flex:2 1 5em;height:.8em;position:relative;border-top:.1em solid var(--k);border-bottom:.1em solid var(--k);border-color:transparent}
.d .range i{position:absolute;top:0;bottom:0;background:var(--k)}
.d .rain{flex:0 0 3.3em;display:flex;align-items:center;justify-content:flex-end;gap:.2em;font-weight:800;color:var(--blue);white-space:nowrap}
.d .rain.much b{background:var(--blue);color:var(--on-blue);padding:.06em .32em .1em;display:inline-flex;align-items:center;gap:.2em}
.d .rain b{font-weight:800;display:inline-flex;align-items:center;gap:.2em}
.black .d .rain{color:var(--k)}
.black .d .rain.much b,.mono .d .rain.much b{background:var(--k);color:var(--g)}
.mono .d .rain{color:var(--k)}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  await useFace();
  const days = (d.days || []).slice(0, 7);
  const title = look.place === true && d.place ? d.place : 'The days ahead';
  const headU = headUnit(W, H);
  if (!days.length) {
    none(shadow, look, title, d.error || 'No forecast to show', headU, headUnit(W, H));
    return;
  }
  const words = look.words !== false && W >= 520;
  const wet = look.rain !== false;
  const across = 3.3 * 1.25 + 2.5 + (words ? 9 : 0) + 2.3 * 1.3 + 6 + 2.3 * 1.5 + (wet ? 3.3 : 0) + 6;   // em of one row
  const headH = look.title === false ? 0 : headU * 1.96;
  const u = Math.max(9, Math.min(W / across, (H - headH) / (days.length * 3 + 0.6), 40));
  const los = days.map((x) => x.lo).filter((v) => v != null), his = days.map((x) => x.hi).filter((v) => v != null);
  const min = Math.min(...los, ...his), max = Math.max(...los, ...his), span = Math.max(1, max - min);
  const rows = days.map((x, i) => {
    const a = x.lo == null ? 0 : ((x.lo - min) / span) * 100, b = x.hi == null ? 100 : ((x.hi - min) / span) * 100;
    const r = wet ? `<span class="rain${x.rain >= 50 ? ' much' : ''}">${x.rain != null && x.rain >= 10 ? `<b>${DROP}${x.rain}%</b>` : ''}</span>` : '';
    return `<div class="d"><span class="when">${i === 0 ? 'Today' : esc(x.day)}</span>${icon(x.code)}${words ? `<span class="words">${esc(x.cond)}</span>` : ''}
      <span class="lo">${deg(x.lo)}</span><span class="range"><i style="left:${a.toFixed(1)}%;width:${Math.max(6, b - a).toFixed(1)}%"></i></span><span class="hi">${deg(x.hi)}</span>${r}</div>`;
  }).join('');
  mount(shadow, look, CSS, `${head(look, title, '', false, headU)}<div class="days">${rows}</div>`, Math.round(u * 2) / 2);
}
