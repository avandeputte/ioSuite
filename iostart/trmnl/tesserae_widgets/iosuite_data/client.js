// ioSuite data: a source for a dashboard's own elements (a code element's sources, a data element). Placed by itself
// it says what the data holds, for whoever builds the dashboard.

export default function render(shadow, ctx) {
  const data = ctx?.data ?? {};
  shadow.innerHTML = `<style>
    :host { display: block; width: 100%; height: 100%; }
    div { padding: 12px; font: 15px/1.35 sans-serif; color: #000; background: #fff; height: 100%; box-sizing: border-box; overflow: hidden; }
    b { display: block; margin-bottom: 6px; }
  </style><div><b></b><span></span></div>`;
  shadow.querySelector("b").textContent = data.error ? "ioSuite data" : `ioSuite data: ${ctx?.cell?.options?.screen || "today"}`;
  shadow.querySelector("span").textContent = data.error || Object.keys(data).join(", ");
}
