/* ioSuite Headlines: the newest headlines of the feeds the family keeps on their start pages. */
import { esc, useFace, head, headUnit, mount, none, unit, size } from './static/kit.js';

const CSS = `
.rows{column-width:24em}
.row{display:block;padding:.42em 0 .46em;border-bottom:.1em solid var(--k)}
.row .nm{white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden;font-weight:800;line-height:1.16}
.row .src{display:block;font-size:.74em;font-weight:900;letter-spacing:.1em;text-transform:uppercase;margin-bottom:.22em;white-space:nowrap;overflow:hidden}
.row .src i{font-style:normal;font-weight:600;margin-left:.6em}
.row.more{border:0}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  const u = unit(W, H, look);
  await useFace();
  const items = d.items || [];
  const title = look.feed ? look.feed : 'Headlines';
  if (!items.length) {
    none(shadow, look, title, d.error || 'No headlines yet', u, headUnit(W, H));
    return;
  }
  const rows = items.map((x) => `<div class="row">${look.source === false ? '' : `<span class="src">${look.feed ? '' : esc(x.feed)}<i${look.feed ? ' style="margin-left:0"' : ''}>${esc(x.ago)}</i></span>`}
    <span class="nm">${esc(x.title)}</span></div>`).join('');
  const root = mount(shadow, look, CSS, `${head(look, title, '', false, headUnit(W, H))}<div class="rows">${rows}</div>`, u);
  const box = root.querySelector('.rows');
  // whole headlines only, and no count of the ones left out: there are always more
  while (box.lastElementChild) {
    const b = box.getBoundingClientRect(), r = box.lastElementChild.getBoundingClientRect();
    if (r.right <= b.right + 1 && r.bottom <= b.bottom + 1) break;
    box.lastElementChild.remove();
  }
  if (box.lastElementChild) box.lastElementChild.style.borderBottom = '0';
}
