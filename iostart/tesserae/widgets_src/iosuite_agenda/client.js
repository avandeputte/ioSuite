/* ioSuite Agenda: today and the days after it, each event with its time and whom it is for. */
import { esc, useFace, ink, badges, head, headUnit, mount, none, fit, unit, size, icon, deg, CAKE } from './static/kit.js';

const CSS = `
.grp .ic{width:1.7em;height:1.7em;margin:-.4em 0}
.grp .side b{font-weight:900}
.grp .side i{font-style:normal;font-weight:600}
.grp .dt{font-weight:700;letter-spacing:.04em}
.row .nm{display:flex;align-items:center}
.row .nm .cake{margin-right:.3em}
.row .nm span.t{min-width:0;overflow:hidden;white-space:nowrap}
.row.day{min-height:0;padding:.16em 0}
.row.day .nm{padding:.2em .5em .24em}
.row.day .nm.i-k .pb{box-shadow:inset 0 0 0 .1em var(--g)}
.row.empty{font-weight:600}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  const u = unit(W, H, look);
  await useFace();
  const days = d.days || [];
  if (!days.length || (d.error && !days.some((x) => x.events.length))) {
    none(shadow, look, 'Agenda', d.error || 'Nothing on the calendar', u, headUnit(W, H));
    return;
  }
  const who = (e) => (look.badges === false ? '' : badges(e.who));
  const wide = Math.max(0, ...days.flatMap((x) => x.events.map((e) => (e.time || '').length)));
  const rows = days.map((x) => {
    const wx = look.weather !== false && x.wx ? `<span class="side">${icon(x.wx.code)}<b>${deg(x.wx.hi)}</b><i>${deg(x.wx.lo)}</i></span>` : '';
    const evs = x.events.map((e) => (e.all_day
      ? `<div class="row day"><span class="nm blk i-${ink(e.colour)}">${who(e)}${e.birthday ? CAKE : ''}<span class="t">${esc(e.summary)}</span></span></div>`
      : `<div class="row"><span class="at">${esc(e.time)}</span><span class="nm">${who(e)}<span class="t">${esc(e.summary)}</span></span></div>`)).join('');
    return `<div class="grp"><span class="l">${esc(x.label)}</span><span class="dt">${esc(x.date)}</span>${wx}</div>${evs || '<div class="row empty">Nothing planned</div>'}`;
  }).join('');
  const root = mount(shadow, look, CSS, `${head(look, 'Agenda', '', false, headUnit(W, H))}<div class="rows" style="--at:${(wide * 0.56 + 0.2).toFixed(2)}em">${rows}</div>`, u);
  fit(root);
}
