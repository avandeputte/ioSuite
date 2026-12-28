"""ioSuite data, a widget for Tesserae that is a data source (https://github.com/dmellok/tesserae): what one of ioSuite's screens is made
from, for a dashboard's own elements (a code element's sources, a data element). It runs inside Tesserae, which
ioSuite's start page installs it into (iostart/trmnl/tesserae.py).

It asks the start page GET /api/trmnl/data/<screen> as a screen the start page knows (ID and Access-Token), and gets
that screen's data, read as the person the screen belongs to. The screens it may ask as are the ones the ioSuite screen
widget was set to (that widget's screens.json): nothing is typed here.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TIMEOUT = 30
SCREENS = ("today", "calendar", "tasks", "docs", "health", "money", "weather")


def _get(url: str, headers: dict[str, str]) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ioSuite data (Tesserae widget)", **headers})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - the address the screen was added with
        return r.read()


def fetch(options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]) -> dict[str, Any]:
    del settings
    screen = options.get("screen") if options.get("screen") in SCREENS else SCREENS[0]
    try:
        known = json.loads((Path(ctx["data_dir"]).parent / "iosuite_screen" / "screens.json").read_text())
    except (OSError, ValueError):
        known = {}
    device = str(options.get("device") or "").strip().upper() or next(iter(known), "")
    link = known.get(device)
    if not link:
        return {"error": "Add a screen from ioSuite first: the start page, Settings › TRMNL › Tesserae."}
    if not re.match(r"https?://", str(link.get("server") or "")):
        return {"error": "The screen's address is not one of the start page's."}
    try:
        return dict(json.loads(_get(f"{link['server']}/api/trmnl/data/{screen}", {"ID": device, "Access-Token": str(link.get("key") or "")})))
    except urllib.error.HTTPError as err:
        return {"error": f"ioSuite: HTTP {err.code}"}
    except Exception as err:  # noqa: BLE001
        return {"error": f"ioSuite cannot be reached: {err}"}
