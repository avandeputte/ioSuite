/* What ioSuite's smaller widgets for Tesserae share: the face, the panel's six inks, person badges, the small
   pictures, and a list that fills its cell. ioSuite's ioTesserae puts this file into each widget it installs, as
   static/kit.js.

   Everything is drawn in black, white, red, yellow, blue and green only (black and white in the mono look), and each
   manifest asks Tesserae not to dither its cell, so type and lines stay solid on e-ink. */

export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export const FACE = 'IW Archivo';

export async function useFace() {
  if (typeof document === 'undefined') return;
  if (!document.getElementById('iosuite-kit-face')) {
    const el = document.createElement('style');
    el.id = 'iosuite-kit-face';
    const url = new URL('./fonts/archivo-normal-500_900.woff2', import.meta.url).href;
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

// ---------------------------------------------------------------- inks
const INKS = { red: [255, 0, 0], yellow: [255, 255, 0], blue: [0, 0, 255], green: [0, 255, 0] };

/* The ink a colour of the suite (a calendar's, a list's, a person's) is drawn in: the nearest of the four by hue;
   a grey, or no colour at all, is black. */
export function ink(colour) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(colour || '').trim());
  if (!m) return 'k';
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  if (d < 0.18 || max < 0.2) return 'k';
  let h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  h = (h * 60 + 360) % 360;
  if (h < 25 || h >= 300) return 'red';
  if (h < 70) return 'yellow';
  if (h < 170) return 'green';
  return 'blue';
}
export { INKS };

export function badges(who) {
  return (who || []).map((w) => `<span class="pb i-${ink(w.colour)}" title="${esc(w.name)}">${esc(w.initials)}</span>`).join('');
}

// ---------------------------------------------------------------- small pictures
export const CAKE = '<svg class="cake" viewBox="0 0 24 24" aria-hidden="true">'
  + '<path class="f" d="M5 4.2c0-1.3 1.5-2 1.5-3.4C7.4 1.7 8 2.9 8 4.2a1.5 1.5 0 0 1-3 0z"/>'
  + '<path class="f" d="M10.5 4.2c0-1.3 1.5-2 1.5-3.4.9.9 1.5 2.1 1.5 3.4a1.5 1.5 0 0 1-3 0z"/>'
  + '<path class="f" d="M16 4.2c0-1.3 1.5-2 1.5-3.4.9.9 1.5 2.1 1.5 3.4a1.5 1.5 0 0 1-3 0z"/>'
  + '<rect class="c1" x="5.5" y="6.6" width="2" height="4.4"/><rect class="c2" x="11" y="6.6" width="2" height="4.4"/>'
  + '<rect class="c3" x="16.5" y="6.6" width="2" height="4.4"/>'
  + '<path class="t" d="M4 11h16a2.5 2.5 0 0 1 2.5 2.5v2.3h-21v-2.300A2.5 2.5 0 0 1 4 11z"/>'
  + '<path class="b" d="M1.5 15.800h21V21a2.5 2.5 0 0 1-2.5 2.5H4A2.5 2.5 0 0 1 1.5 21z"/>'
  + '</svg>';
export const STAR = '<svg class="star" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.2l3 6.3 6.9.9-5 4.8 1.2 6.800L12 17.7 5.9 21l1.2-6.8-5-4.800L9 8.500z"/></svg>';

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
/* A weather picture by WMO code; attrs places it (x, y, width, height) when it lies inside another drawing. */
export const icon = (code, attrs = '') => `<svg class="ic" viewBox="0 0 48 48" aria-hidden="true" ${attrs}>${ICONS[iconName(code)]}</svg>`;
export const DROP = '<svg class="drop" viewBox="0 0 12 16" aria-hidden="true"><path d="M6 1.2C3.6 5 1.5 7.6 1.5 10.4a4.5 4.5 0 0 0 9 0C10.5 7.6 8.4 5 6 1.200z"/></svg>';
export const deg = (v) => (v == null ? '–' : `${v}°`);

// ---------------------------------------------------------------- what every widget starts from
export const BASE = `
:host{display:block;width:100%;height:100%}
.w{--g:#fff;--k:#000;--red:#f00;--yellow:#ff0;--blue:#00f;--green:#0f0;--on-red:#fff;--on-blue:#fff;--on-yellow:#000;--on-green:#000;
  box-sizing:border-box;width:100%;height:100%;overflow:hidden;background:var(--g);color:var(--k);display:flex;flex-direction:column;
  font-family:'${FACE}',system-ui,-apple-system,"Segoe UI",sans-serif;font-weight:700;line-height:1.12;
  -webkit-font-smoothing:none;text-rendering:geometricPrecision}
.w *{box-sizing:border-box}
.w.black{--g:#000;--k:#fff}
.w.mono{--red:var(--k);--yellow:var(--k);--blue:var(--k);--green:var(--k);--on-red:var(--g);--on-blue:var(--g);--on-yellow:var(--g);--on-green:var(--g)}
.head{flex:0 0 auto;display:flex;align-items:center;gap:.6em;padding:.34em .8em .4em;background:var(--k);color:var(--g);white-space:nowrap;overflow:hidden}
.head b{font-size:1.12em;font-weight:900;letter-spacing:.09em;text-transform:uppercase;flex:1;min-width:0;overflow:hidden;text-overflow:clip}
.head .note{font-size:.92em;font-weight:800;letter-spacing:.04em;padding:.1em .45em .14em}
.head .note.bad{background:var(--red);color:var(--on-red)}
.w.black .head .note.bad{background:var(--red)}
.mono .head .note.bad{background:var(--g);color:var(--k)}
.rows{flex:1;min-height:0;padding:.5em .8em .3em;column-width:19em;column-gap:1.8em;column-fill:auto;column-rule:.12em solid var(--k);overflow:hidden}
.grp{break-after:avoid;break-inside:avoid;font-size:.86em;font-weight:900;letter-spacing:.1em;text-transform:uppercase;padding:.5em 0 .22em;display:flex;align-items:baseline;gap:.5em;border-bottom:.16em solid var(--k);margin-bottom:.12em}
.grp:first-child{padding-top:.1em}
.grp .side{margin-left:auto;display:flex;align-items:center;gap:.35em;letter-spacing:.02em;font-size:1.1em}
.grp.bad span.l{background:var(--red);color:var(--on-red);padding:.08em .4em .12em}
.mono .grp.bad span.l{background:var(--k);color:var(--g)}
.row{break-inside:avoid;display:flex;align-items:center;gap:.5em;padding:.3em 0;min-height:1.9em}
.row .nm{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:clip}
.row .nm.wrap{white-space:normal;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.row .end{flex:0 0 auto;font-weight:800;white-space:nowrap}
.row .at{flex:0 0 auto;font-weight:800;white-space:nowrap;min-width:var(--at,0)}
.row.more{font-size:.86em;font-weight:900;letter-spacing:.08em;text-transform:uppercase;min-height:0;padding:.35em 0 .1em}
.pb{flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;width:1.55em;height:1.55em;border-radius:50%;font-size:.74em;font-weight:900;letter-spacing:0;line-height:1;margin-right:.42em;vertical-align:.08em}
.i-k{background:var(--k);color:var(--g)}
.i-red{background:var(--red);color:var(--on-red)}
.i-blue{background:var(--blue);color:var(--on-blue)}
.i-yellow{background:var(--yellow);color:var(--on-yellow);box-shadow:inset 0 0 0 .1em var(--k)}
.i-green{background:var(--green);color:var(--on-green);box-shadow:inset 0 0 0 .1em var(--k)}
.black .i-blue{box-shadow:inset 0 0 0 .1em var(--k)}
.mono .pb,.mono .blk{box-shadow:none}
.blk{padding:.12em .45em .16em}
.cake,.star{flex:0 0 auto;width:1.15em;height:1.15em}
.cake .f{fill:var(--yellow);stroke:var(--k);stroke-width:.8}
.cake .c1,.cake .c3{fill:var(--blue)}
.cake .c2{fill:var(--green);stroke:var(--k);stroke-width:.5}
.cake .t{fill:var(--yellow);stroke:var(--k);stroke-width:1.1}
.cake .b{fill:var(--red);stroke:var(--k);stroke-width:1.1}
.star path{fill:var(--yellow);stroke:var(--k);stroke-width:1.6;stroke-linejoin:round}
.mono .cake *,.mono .star path{fill:var(--g);stroke:var(--k)}
.mono .cake .c1,.mono .cake .c3,.mono .cake .b{fill:var(--k)}
.ic{flex:0 0 auto;width:2em;height:2em;overflow:visible}
.ic .o{stroke:var(--k);stroke-width:2.6;stroke-linejoin:round}
.ic .k{stroke:var(--k);stroke-width:3;stroke-linecap:round;fill:none}
.ic .sun{fill:var(--yellow)}
.ic .cl{fill:#fff}
.black .ic .cl{fill:#000}
.ic .wet{stroke:var(--blue);stroke-width:3.4;stroke-linecap:round;fill:none}
.ic .ice{fill:var(--blue)}
.ic .bolt{fill:var(--yellow)}
.black .ic .wet{stroke:var(--k)}
.black .ic .ice{fill:var(--k)}
.mono .ic .sun,.mono .ic .bolt{fill:var(--g)}
.mono .ic .wet{stroke:var(--k)}
.mono .ic .ice{fill:var(--k)}
.drop{width:.6em;height:.8em;flex:0 0 auto}
.drop path{fill:currentColor}
.none{flex:1;display:flex;align-items:center;justify-content:center;text-align:center;padding:1.2em;font-weight:600;line-height:1.35}
`;

/* The size of type for a list in a cell of this width: one that reads from across a room on a large panel and still
   gives a small cell a few rows. */
export function unit(W, H, look) {
  const u = Math.max(12, Math.min(Math.max(17, W / 34), H / 9, 27)) * (look && look.size === 'large' ? 1.25 : 1);
  return Math.round(u * 2) / 2;
}

export function classes(look) {
  return `w${look && look.ground === 'black' ? ' black' : ''}${look && look.colour === 'mono' ? ' mono' : ''}`;
}

/* The size of a title bar's type: by the cell's width alone, so the bars of widgets side by side or one over the other
   on a panel are the same, whatever each one's Text size and height. Only a very low cell gets a smaller one. */
export function headUnit(W, H) {
  return Math.round(Math.max(12, Math.min(Math.max(17, W / 34), 27, H / 6)) * 2) / 2;
}

/* The title bar, in type of px (see headUnit). */
export function head(look, title, note = '', bad = false, px = 0) {
  if (look && look.title === false) return '';
  return `<div class="head"${px ? ` style="font-size:${px}px"` : ''}><b>${esc(title)}</b>${note ? `<span class="note${bad ? ' bad' : ''}">${esc(note)}</span>` : ''}</div>`;
}

/* Put a widget on its cell: its own rules after the shared ones. */
export function mount(shadow, look, css, html, u) {
  shadow.innerHTML = `<style>${BASE}${css || ''}</style><div class="${classes(look)}" style="font-size:${u}px">${html}</div>`;
  return shadow.querySelector('.w');
}

export function none(shadow, look, title, message, u, px = 0) {
  return mount(shadow, look, '', `${head(look, title, '', false, px)}<div class="none">${esc(message)}</div>`, u);
}

/* Keep the rows that fit: a list flows down its cell and into a next column where the cell is wide; whatever would
   run past the cell is taken out from the end, and one line says how many more there are. A heading left with
   nothing under it goes too. */
export function fit(root, extra = 0) {
  const box = root.querySelector('.rows');
  if (!box) return;
  const edge = () => box.getBoundingClientRect();
  const out = (el) => {
    const b = edge(), r = el.getBoundingClientRect();
    return r.right > b.right + 1 || r.bottom > b.bottom + 1;
  };
  const last = () => box.lastElementChild;
  let cut = 0, more = null;
  const trim = () => {
    while (last() && last() !== more && last().classList.contains('grp')) last().remove();
  };
  while (last() && out(last())) {
    const el = more ? more.previousElementSibling : last();
    if (!el) break;
    if (el.classList.contains('row')) cut += 1;
    el.remove();
    while (more && more.previousElementSibling && more.previousElementSibling.classList.contains('grp')) more.previousElementSibling.remove();
    if (!more) {
      trim();
      more = document.createElement('div');
      more.className = 'row more';
      box.appendChild(more);
    }
    more.textContent = `+ ${cut + extra} more`;
    if (box.children.length <= 1) break;
  }
  if (!more && extra > 0) {
    more = document.createElement('div');
    more.className = 'row more';
    more.textContent = `+ ${extra} more`;
    box.appendChild(more);
    if (out(more)) more.remove();
  }
}

export function size(shadow) {
  const host = shadow.host;
  return [(host && host.clientWidth) || 800, (host && host.clientHeight) || 480];
}
