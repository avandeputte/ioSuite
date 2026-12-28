"""ioSuite screen, a widget for Tesserae (https://github.com/dmellok/tesserae). It runs inside Tesserae, which ioSuite's
start page installs it into (iostart/trmnl/tesserae.py).

To the start page this widget is one more e-ink device: it asks GET /api/display as TRMNL's firmware does, with the
screen's name (ID) and key (Access-Token), the size of its place on the dashboard (Width, Height) and what the panel
can show (Model: tesserae_color, tesserae_gray or tesserae_bw). The answer names a picture, drawn in exactly that size
and in the panel's own inks; the widget hands it to the page as it is. Which of ioSuite's screens that is, and when the
next one comes, is the start page's to say (Settings › TRMNL there): it has Tesserae draw the dashboard again when the
picture would differ.

A place taller than wide gets its picture lying, turned to the right (the start page sends every panel its picture
lying); it is turned back here.

What it keeps (its data folder): the last picture of each screen, shown while the start page cannot be reached, and
screens.json, the screens it was asked for (address, name, key), which the ioSuite data widget reads so a dashboard's
own elements can be fed from ioSuite without typing a key again.
"""
from __future__ import annotations

import base64
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TIMEOUT = 30
PANELS = ("color", "gray", "bw")
AGENT = "ioSuite screen (Tesserae widget)"


def _get(url: str, headers: dict[str, str]) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, **headers})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - the address its owner gave
        return r.read()


def _said(err: urllib.error.HTTPError) -> str:
    """What the start page said was wrong, in its own words when it gave any."""
    try:
        return str(json.loads(err.read().decode("utf-8", "replace")).get("message") or "") or f"HTTP {err.code}"
    except Exception:  # noqa: BLE001
        return f"HTTP {err.code}"


def remember(data_dir: Path, server: str, device: str, key: str) -> None:
    """Keep the screen this place was set to, for the ioSuite data widget."""
    path = data_dir / "screens.json"
    try:
        known = json.loads(path.read_text())
    except (OSError, ValueError):
        known = {}
    if known.get(device) != {"server": server, "key": key}:
        known[device] = {"server": server, "key": key}
        path.write_text(json.dumps(known))


def _upright(png: bytes) -> bytes:
    """A picture sent lying for a place that stands: turned back (the start page turned it to the right)."""
    from PIL import Image

    img = Image.open(io.BytesIO(png))
    img.load()
    out = io.BytesIO()
    img.transpose(Image.Transpose.ROTATE_270).save(out, "PNG")
    return out.getvalue()


def fetch(options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]) -> dict[str, Any]:
    del settings
    server = str(options.get("server") or "").strip().rstrip("/")
    device = str(options.get("device") or "").strip().upper()
    key = str(options.get("key") or "").strip()
    if not (re.match(r"https?://", server) and device and key):
        return {"error": "Add this screen from ioSuite: the start page, Settings › TRMNL › Tesserae."}
    panel = options.get("panel") if options.get("panel") in PANELS else PANELS[0]
    w = int(ctx.get("cell_w") or ctx.get("panel_w") or 800)
    h = int(ctx.get("cell_h") or ctx.get("panel_h") or 480)
    data_dir = Path(ctx["data_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    kept = data_dir / f"{re.sub(r'[^A-Z0-9]', '', device)}-{w}x{h}.png"
    asks = {"ID": device, "Access-Token": key, "Model": f"tesserae_{panel}", "Width": str(w), "Height": str(h), "FW-Version": "Tesserae"}
    try:
        remember(data_dir, server, device, key)
        answer = json.loads(_get(f"{server}/api/display", asks))
        png = _get(str(answer["image_url"]), {})
        if h > w:
            png = _upright(png)
        kept.write_bytes(png)
        name = str(answer.get("filename") or "")
    except urllib.error.HTTPError as err:
        return {"error": f"ioSuite: {_said(err)}"}
    except Exception as err:  # noqa: BLE001 - the start page is away: the picture it gave last stays
        if not kept.exists():
            return {"error": f"ioSuite cannot be reached at {server}: {err}"}
        png, name = kept.read_bytes(), "kept"
    return {"src": "data:image/png;base64," + base64.b64encode(png).decode(), "name": name}
