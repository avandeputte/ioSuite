"""ioSuite Photos, a widget for Tesserae (https://github.com/dmellok/tesserae): one of ioPix's photos, edge to edge.

It runs inside Tesserae, which ioSuite's ioTesserae installs it into with the address to ask (link.json beside this
file: iotesserae/widgets.py). GET <that address>/photo gives a photo for the cell, inside the answer; GET
<that address>/photo-sources the kinds of photos and albums to choose from.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TIMEOUT = 90
SCALES = ("fill", "fit", "blurred")
KINDS = [{"value": "rediscover", "label": "Rediscover: from the whole library"},
         {"value": "onthisday", "label": "On this day, in earlier years"}]


def _ask(path: str, timeout: int = TIMEOUT) -> dict:
    link = json.loads((Path(__file__).resolve().parent / "link.json").read_text())
    req = urllib.request.Request(f"{link['url']}/{path}", headers={"User-Agent": "ioSuite Photos (Tesserae widget)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - the address ioSuite installed it with
        return json.loads(r.read())


def choices(name: str) -> list[dict[str, Any]]:
    if name != "sources":
        return []
    try:
        got = _ask("photo-sources", 25).get("sources")
    except Exception:  # noqa: BLE001  ioSuite is away: the kinds every library has
        return KINDS
    return [{"value": str(s["value"]), "label": str(s["label"])} for s in got or [] if s.get("value") and s.get("label")] or KINDS


def _side(ctx: dict, *names: str) -> int:
    for n in names:
        try:
            v = int(float(ctx.get(n) or 0))
        except (TypeError, ValueError):
            v = 0
        if v > 0:
            return v
    return 0


def fetch(options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]) -> dict[str, Any]:
    del settings
    look = {"scale": options.get("scale") if options.get("scale") in SCALES else "fill", "caption": options.get("caption") is True}
    q = urllib.parse.urlencode({"source": str(options.get("source") or "rediscover"),
                                "w": _side(ctx or {}, "cell_w", "panel_w"), "h": _side(ctx or {}, "cell_h", "panel_h")})
    try:
        got = _ask(f"photo?{q}")
    except (OSError, ValueError) as err:
        if isinstance(err, urllib.error.HTTPError):
            return {"error": f"ioSuite: HTTP {err.code}", "look": look}
        if isinstance(err, FileNotFoundError):
            return {"error": "This widget is installed by ioSuite's ioTesserae, which gives it the suite's address.", "look": look}
        return {"error": f"ioSuite cannot be reached: {err}", "look": look}
    return {"image": got.get("image") or "", "year": got.get("year"), "yearsAgo": got.get("yearsAgo"), "kind": got.get("kind") or "",
            "error": got.get("error") or "", "look": look}
