"""ioSuite Weather, a widget for Tesserae (https://github.com/dmellok/tesserae): the start page's weather in the
panel's solid inks.

It runs inside Tesserae, which ioSuite's ioTesserae installs it into with the address to ask (link.json beside this
file: iotesserae/widgets.py). GET <that address>/weather gives today, the hours and the days ahead; this adds the
look.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TIMEOUT = 30
SHOW = ("all", "today", "hours", "days", "today_days")


def look(options: dict) -> dict:
    return {"show": options.get("show") if options.get("show") in SHOW else "all", "black": options.get("ground") == "black",
            "colour": options.get("colour") != "mono", "current": options.get("current") is True,
            "details": options.get("details", True) is not False, "place": options.get("place", True) is not False}


def fetch(options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]) -> dict[str, Any]:
    del settings, ctx
    how = look(options)
    try:
        link = json.loads((Path(__file__).resolve().parent / "link.json").read_text())
    except (OSError, ValueError):
        return {"error": "This widget is installed by ioSuite's ioTesserae, which gives it the suite's address.", "look": how}
    req = urllib.request.Request(f"{link['url']}/weather", headers={"User-Agent": "ioSuite Weather (Tesserae widget)"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - the address ioSuite installed it with
            got = json.loads(r.read())
    except urllib.error.HTTPError as err:
        return {"error": f"ioSuite: HTTP {err.code}", "look": how}
    except Exception as err:  # noqa: BLE001
        return {"error": f"ioSuite cannot be reached: {err}", "look": how}
    if not isinstance(got, dict):
        return {"error": "ioSuite answered something else", "look": how}
    return {**got, "look": how}
