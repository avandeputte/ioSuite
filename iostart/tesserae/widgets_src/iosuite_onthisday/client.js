/* ioSuite On This Day: Wikipedia's On this day as a plain list. The name of each event is the large line, the
   sentence that tells it the small one; no pictures, no timeline. */
import { esc, useFace, head, headUnit, mount, none, unit, size } from './static/kit.js';

const CSS = `
.rows{column-width:26em;column-gap:1.6em}
.row{display:flex;gap:.7em;align-items:baseline;padding:.46em 0 .5em;border-bottom:.1em solid var(--k);break-inside:avoid}
.row .yr{flex:0 0 auto;min-width:2.5em;font-weight:900;font-size:1.2em;font-variant-numeric:tabular-nums}
.row .yr{color:var(--red)}
.row .what{flex:1;min-width:0}
.row .nm{white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;font-weight:900;font-size:1.2em;line-height:1.12}
.row .tx{white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:4;overflow:hidden;font-weight:700;font-size:max(.92em,20px);line-height:1.2;margin-top:.2em}
`;
const TITLES = { events: 'On this day', births: 'Born this day', deaths: 'Died this day', holidays: 'Today is' };

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  const u = unit(W, H, look);
  await useFace();
  const items = d.items || [];
  const title = TITLES[d.kind || look.type] || TITLES.events;
  if (!items.length) {
    none(shadow, look, title, d.error || 'Nothing for this day', u, headUnit(W, H));
    return;
  }
  const years = items.some((x) => x.year != null);
  const rows = items.map((x) => `<div class="row">${years ? `<span class="yr">${x.year == null ? '' : esc(x.year < 0 ? `${-x.year} BC` : x.year)}</span>` : ''}
    <span class="what"><span class="nm">${esc(x.name)}</span>${look.text !== false && x.text ? `<span class="tx">${esc(x.text)}</span>` : ''}</span></div>`).join('');
  const root = mount(shadow, look, CSS, `${head(look, title, look.date === true ? d.date || '' : '', false, headUnit(W, H))}<div class="rows">${rows}</div>`, u);
  const box = root.querySelector('.rows');
  // whole entries only, and no count of the ones left out: there are always more
  while (box.lastElementChild) {
    const b = box.getBoundingClientRect(), r = box.lastElementChild.getBoundingClientRect();
    if (r.right <= b.right + 1 && r.bottom <= b.bottom + 1) break;
    box.lastElementChild.remove();
  }
  if (box.lastElementChild) box.lastElementChild.style.borderBottom = '0';
}
