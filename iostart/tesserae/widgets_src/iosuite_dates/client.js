/* ioSuite Birthdays: the birthdays and other dates that come up next. */
import { esc, useFace, head, headUnit, mount, none, fit, unit, size, CAKE, STAR } from './static/kit.js';

const CSS = `
.row .end{font-size:.86em;letter-spacing:.06em;text-transform:uppercase;font-weight:900}
.row.soon .end{background:var(--red);color:var(--on-red);padding:.08em .4em .12em}
.mono .row.soon .end{background:var(--k);color:var(--g)}
.row .nm i{font-style:normal;font-weight:600;margin-left:.4em}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  const u = unit(W, H, look);
  await useFace();
  const title = look.others === false ? 'Birthdays' : 'Birthdays & dates';
  const items = (d.items || []).filter((x) => look.others !== false || x.birthday);
  if (!items.length) {
    none(shadow, look, title, d.error || 'None coming up', u, headUnit(W, H));
    return;
  }
  const rows = items.map((x) => {
    const more = x.birthday ? (look.ages !== false && x.turns ? `<i>${x.turns}</i>` : '') : `<i>${esc(x.label)}${look.ages !== false && x.turns ? ` ${x.turns}` : ''}</i>`;
    return `<div class="row${x.soon ? ' soon' : ''}">${x.birthday ? CAKE : STAR}<span class="nm">${esc(x.name)}${more}</span><span class="end">${esc(x.day)}</span></div>`;
  }).join('');
  const root = mount(shadow, look, CSS, `${head(look, title, '', false, headUnit(W, H))}<div class="rows">${rows}</div>`, u);
  fit(root, look.others === false ? 0 : d.more || 0);
}
