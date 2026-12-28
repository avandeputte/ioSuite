// ioSuite screen: the picture the start page drew for this place, shown as it is. It is drawn in the panel's own inks
// (or grays), pixel for pixel, so nothing here scales or smooths it.

export default function render(shadow, ctx) {
  const data = ctx?.data ?? {};
  const style = `<style>
    :host { display: block; width: 100%; height: 100%; }
    img { display: block; width: 100%; height: 100%; image-rendering: pixelated; }
    p { margin: 0; padding: 12px; font: 16px/1.3 sans-serif; color: #000; background: #fff; height: 100%; box-sizing: border-box; }
  </style>`;
  if (data.src) {
    shadow.innerHTML = `${style}<img alt="">`;
    shadow.querySelector("img").src = data.src;
    return;
  }
  shadow.innerHTML = `${style}<p></p>`;
  shadow.querySelector("p").textContent = data.error || "ioSuite has no picture for this place yet.";
}
