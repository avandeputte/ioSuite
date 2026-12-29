/* ioSuite Tasks: the family's open tasks, the late ones first, then day by day. */
import { esc, useFace, ink, badges, head, headUnit, mount, none, fit, unit, size } from './static/kit.js';

const CSS = `
.box{flex:0 0 auto;width:1em;height:1em;border:.17em solid var(--k);background:var(--g)}
.box.i-red{border-color:var(--red)}
.box.i-blue{border-color:var(--blue)}
.box.i-green{background:var(--green)}
.box.i-yellow{background:var(--yellow)}
.black .box.i-blue{border-color:var(--k);background:var(--blue)}
.mono .box{border-color:var(--k);background:var(--g)}
.row.late .end{background:var(--red);color:var(--on-red);padding:.06em .36em .1em}
.mono .row.late .end{background:var(--k);color:var(--g)}
.hi{flex:0 0 auto;font-weight:900;color:var(--red)}
.black .hi,.mono .hi{color:var(--k)}
`;

export default async function render(shadow, ctx) {
  const d = (ctx && ctx.data) || {};
  const look = d.look || {};
  const [W, H] = size(shadow);
  const u = unit(W, H, look);
  await useFace();
  const groups = d.groups || [];
  if (!groups.length) {
    none(shadow, look, 'Tasks', d.error || (look.range === 'today' ? 'Nothing due today' : 'Nothing to do'), u, headUnit(W, H));
    return;
  }
  const rows = groups.map((g) => `<div class="grp${g.late ? ' bad' : ''}"><span class="l">${esc(g.label)}</span></div>${g.items.map((t) => `
    <div class="row${t.late ? ' late' : ''}"><span class="box i-${ink(t.colour)}"></span>${t.high ? '<span class="hi">!</span>' : ''}
      <span class="nm">${look.badges === false ? '' : badges(t.who)}${esc(t.title)}</span>${t.time || t.day ? `<span class="end">${esc(t.time || t.day)}</span>` : ''}</div>`).join('')}`).join('');
  const root = mount(shadow, look, CSS, `${head(look, 'Tasks', d.overdue ? `${d.overdue} late` : `${d.count}`, !!d.overdue, headUnit(W, H))}<div class="rows">${rows}</div>`, u);
  fit(root);
}
