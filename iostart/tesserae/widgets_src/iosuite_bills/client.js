/* ioSuite Bills: what falls due in the coming days. Amounts only where the cell asks for them. */
import { esc, useFace, head, headUnit, mount, none, fit, unit, size } from './static/kit.js';

const CSS = `
.row .at{font-size:.86em;letter-spacing:.06em;text-transform:uppercase}
.row.soon .at b{background:var(--red);color:var(--on-red);padding:.08em .4em .12em;font-weight:900}
.mono .row.soon .at b{background:var(--k);color:var(--g)}
.row .at b{font-weight:900}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  const u = unit(W, H, look);
  await useFace();
  const bills = d.bills || [];
  if (!bills.length) {
    none(shadow, look, 'Bills', d.error || 'No bills due', u, headUnit(W, H));
    return;
  }
  const money = look.amounts === true;
  const rows = bills.map((b) => `<div class="row${b.soon ? ' soon' : ''}"><span class="at"><b>${esc(b.day)}</b></span>
    <span class="nm">${esc(b.name)}</span>${money && b.amount ? `<span class="end">${esc(b.amount)}</span>` : ''}</div>`).join('');
  const note = money && d.total ? d.total : `${bills.length + (d.more || 0)} due`;
  const root = mount(shadow, look, CSS, `${head(look, 'Bills', note, false, headUnit(W, H))}<div class="rows" style="--at:${(Math.max(...bills.map((x) => String(x.day).length)) * 0.66 + 0.9).toFixed(2)}em">${rows}</div>`, u);
  fit(root, d.more || 0);
}
