/* ioSuite Photos: one of ioPix's photos over the whole cell. The photo comes inside the data (server.py), so it
   draws wherever the dashboard is drawn. */

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const CSS = `
:host{display:block;width:100%;height:100%}
.p{position:relative;width:100%;height:100%;overflow:hidden;background:#000;container-type:size}
.p img{position:absolute;inset:0;width:100%;height:100%;display:block}
.p img.fill{object-fit:cover}
.p img.fit{object-fit:contain}
.p img.back{object-fit:cover;filter:blur(28px) brightness(.8);transform:scale(1.15)}
.p.fit{background:#fff}
.cap{position:absolute;left:0;bottom:0;background:#000;color:#fff;font:700 20px/1 system-ui,-apple-system,"Segoe UI",sans-serif;
  font-size:max(16px,2.6cqmin);padding:.45em .7em .5em;letter-spacing:.04em}
.none{width:100%;height:100%;display:flex;align-items:center;justify-content:center;text-align:center;background:#fff;color:#000;
  font:600 20px/1.35 system-ui,-apple-system,"Segoe UI",sans-serif;padding:24px;box-sizing:border-box}
`;

export default async function render(shadow, ctx) {
  const data = ctx?.data ?? {};
  const look = data.look || {};
  if (!data.image) {
    shadow.innerHTML = `<style>${CSS}</style><div class="none">${esc(data.error || 'No photo to show')}</div>`;
    return;
  }
  const scale = look.scale || 'fill';
  let cap = '';
  if (look.caption === true) {
    if (data.kind === 'onthisday' && data.yearsAgo) cap = `${data.yearsAgo} year${data.yearsAgo === 1 ? '' : 's'} ago`;
    else if (data.year) cap = String(data.year);
  }
  const src = esc(data.image);
  shadow.innerHTML = `<style>${CSS}</style><div class="p ${scale === 'fit' ? 'fit' : ''}">`
    + `${scale === 'blurred' ? `<img class="back" src="${src}" alt="">` : ''}`
    + `<img class="${scale === 'fill' ? 'fill' : 'fit'}" src="${src}" alt="">`
    + `${cap ? `<div class="cap">${esc(cap)}</div>` : ''}</div>`;
  const imgs = [...shadow.querySelectorAll('img')];
  await Promise.all(imgs.map((i) => (i.decode ? i.decode().catch(() => {}) : Promise.resolve())));
}
