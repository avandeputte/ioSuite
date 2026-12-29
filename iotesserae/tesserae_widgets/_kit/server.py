"""One of ioSuite's smaller widgets for Tesserae (https://github.com/dmellok/tesserae): the same few lines for each of
them. ioSuite's ioTesserae puts this file into the widget it installs (iotesserae/widgets.py), with the address to
ask (link.json beside it).

Which widget this is, is the name of the folder it lies in; ROUTES says what it asks ioSuite for. The cell's options
travel as the query, and come back with the answer as `look`, which is what the page script draws by.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TIMEOUT = 40
HERE = Path(__file__).resolve().parent
ROUTES = {"iosuite_tasks": "card/tasks", "iosuite_agenda": "card/agenda", "iosuite_bills": "card/bills", "iosuite_dates": "card/dates",
          "iosuite_headlines": "card/headlines", "iosuite_onthisday": "card/onthisday", "iosuite_hourly": "weather", "iosuite_daily": "weather"}


def _ask(path: str) -> dict:
    link = json.loads((HERE / "link.json").read_text())
    req = urllib.request.Request(f"{link['url']}/{path}", headers={"User-Agent": "ioSuite (Tesserae widget)"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - the address ioSuite installed it with
        got = json.loads(r.read())
    if not isinstance(got, dict):
        raise ValueError("ioSuite answered something else")
    return got


def look(options: dict) -> dict:
    """The cell's options, each as the manifest declares it (its default where the cell has none)."""
    try:
        declared = json.loads((HERE / "plugin.json").read_text()).get("cell_options") or []
    except (OSError, ValueError):
        declared = []
    out = {}
    for o in declared:
        v = (options or {}).get(o["name"], o.get("default"))
        if o.get("type") == "boolean":
            v = v is True or str(v).lower() == "true"
        elif o.get("choices") and v not in [c["value"] for c in o["choices"]]:
            v = o.get("default")
        out[o["name"]] = v
    return out


def choices(name: str) -> list[dict[str, Any]]:
    """The feeds a headlines cell may be kept to."""
    if name != "feeds":
        return []
    out = [{"value": "", "label": "Every feed"}]
    try:
        out += [{"value": str(f), "label": str(f)} for f in _ask("card/headlines").get("feeds") or []]
    except Exception:  # noqa: BLE001  ioSuite is away: every feed
        pass
    return out


def fetch(options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]) -> dict[str, Any]:
    del settings, ctx
    how = look(options)
    q = urllib.parse.urlencode({k: ("1" if v is True else "0" if v is False else str(v)) for k, v in how.items() if v not in (None, "")})
    try:
        got = _ask(f"{ROUTES[HERE.name]}?{q}")
    except FileNotFoundError:
        return {"error": "This widget is installed by ioSuite's ioTesserae, which gives it the suite's address.", "look": how}
    except urllib.error.HTTPError as err:
        return {"error": f"ioSuite: HTTP {err.code}", "look": how}
    except Exception as err:  # noqa: BLE001
        return {"error": f"ioSuite cannot be reached: {err}", "look": how}
    return {**got, "look": how}
