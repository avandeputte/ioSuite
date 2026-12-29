/* ioSuite Hourly Weather: the hours ahead as a graph. The temperature is a line over a solid ground, the chance of
   rain is bars under it; everything is drawn to the cell's own pixels, so lines stay whole on e-ink. */
import { esc, useFace, head, headUnit, mount, none, size, unit, icon } from './static/kit.js';

const CSS = `
.plot{flex:1;min-height:0;display:block}
.plot text{font-family:inherit;fill:var(--k);text-anchor:middle}
.plot .tm{font-weight:900}
.plot .hr{font-weight:800;letter-spacing:.04em}
.plot .pc{font-weight:800;fill:var(--blue)}
.plot .under{fill:var(--yellow)}
.plot .line{fill:none;stroke:var(--k);stroke-linejoin:round;stroke-linecap:round}
.plot .dot{fill:var(--g);stroke:var(--k)}
.plot .bar{fill:var(--blue)}
.plot .base{stroke:var(--k)}
.black .plot .bar{fill:var(--k)}
.black .plot .pc{fill:var(--k)}
.black .plot .under{fill:var(--blue)}
.mono .plot .under{fill:none}
.mono .plot .bar,.mono .plot .pc{fill:var(--k)}
.plot .ic{width:auto;height:auto}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  await useFace();
  const want = [6, 8, 12].includes(Number(look.hours)) ? Number(look.hours) : 12;
  const hours = (d.hours || []).filter((h) => h.temp != null).slice(0, want);
  const u = unit(W, H, {});
  const title = look.place === true && d.place ? `${d.place} · hours` : 'The hours ahead';
  if (hours.length < 2) {
    none(shadow, look, title, d.error || 'No hourly weather to show', u, headUnit(W, H));
    return;
  }
  const headH = look.title === false ? 0 : headUnit(W, H) * 1.96;
  const w = W, h = H - headH, n = hours.length, col = w / n;
  const f = Math.max(11, Math.min(col * 0.36, h * 0.085, 44));         // the size of the numbers
  const s = Math.min(col * 0.7, h * 0.22);                             // an icon's side
  const wet = look.rain !== false;
  const hrH = f * 1.5, rainH = wet ? Math.max(f * 2.4, h * 0.2) : 0;
  const top = f * 0.3 + s + f * 1.7, bot = h - hrH - rainH - f * 0.5;
  const temps = hours.map((x) => x.temp), lo = Math.min(...temps), hi = Math.max(...temps);
  const y = (t) => (hi === lo ? (top + bot) / 2 : bot - ((t - lo) / (hi - lo)) * (bot - top) * 0.86 - (bot - top) * 0.07);
  const x = (i) => col * (i + 0.5);
  const pts = hours.map((p, i) => `${x(i).toFixed(1)},${y(p.temp).toFixed(1)}`);
  const floor = h - hrH - rainH;
  const out = [];
  out.push(`<polygon class="under" points="0,${y(temps[0]).toFixed(1)} ${pts.join(' ')} ${w},${y(temps[n - 1]).toFixed(1)} ${w},${floor.toFixed(1)} 0,${floor.toFixed(1)}"/>`);
  out.push(`<polyline class="line" stroke-width="${(f * 0.2).toFixed(1)}" points="0,${y(temps[0]).toFixed(1)} ${pts.join(' ')} ${w},${y(temps[n - 1]).toFixed(1)}"/>`);
  out.push(`<line class="base" x1="0" x2="${w}" y1="${floor.toFixed(1)}" y2="${floor.toFixed(1)}" stroke-width="${Math.max(2, f * 0.12).toFixed(1)}"/>`);
  hours.forEach((p, i) => {
    out.push(icon(p.code, `x="${(x(i) - s / 2).toFixed(1)}" y="${(f * 0.3).toFixed(1)}" width="${s.toFixed(1)}" height="${s.toFixed(1)}"`));
    out.push(`<text class="tm" x="${x(i).toFixed(1)}" y="${(f * 0.3 + s + f * 1.15).toFixed(1)}" font-size="${f.toFixed(1)}">${p.temp}°</text>`);
    out.push(`<circle class="dot" cx="${x(i).toFixed(1)}" cy="${y(p.temp).toFixed(1)}" r="${(f * 0.26).toFixed(1)}" stroke-width="${(f * 0.14).toFixed(1)}"/>`);
    if (wet && p.rain != null) {
      const room = rainH - f * 1.05, bh = Math.max(p.rain > 0 ? 2 : 0, (p.rain / 100) * room);
      out.push(`<rect class="bar" x="${(x(i) - col * 0.27).toFixed(1)}" y="${(h - hrH - bh).toFixed(1)}" width="${(col * 0.54).toFixed(1)}" height="${bh.toFixed(1)}"/>`);
      if (p.rain >= 10) out.push(`<text class="pc" x="${x(i).toFixed(1)}" y="${(h - hrH - bh - f * 0.22).toFixed(1)}" font-size="${(f * 0.72).toFixed(1)}">${p.rain}%</text>`);
    }
    out.push(`<text class="hr" x="${x(i).toFixed(1)}" y="${(h - f * 0.36).toFixed(1)}" font-size="${(f * 0.86).toFixed(1)}">${esc(p.at)}</text>`);
  });
  if (wet) out.push(`<line class="base" x1="0" x2="${w}" y1="${(h - hrH).toFixed(1)}" y2="${(h - hrH).toFixed(1)}" stroke-width="${Math.max(2, f * 0.12).toFixed(1)}"/>`);
  mount(shadow, look, CSS, `${head(look, title, '', false, headUnit(W, H))}<svg class="plot" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" preserveAspectRatio="none">${out.join('')}</svg>`, u);
}
