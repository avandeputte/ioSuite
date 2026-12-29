"""ioSuite Month Ahead, a widget for Tesserae (https://github.com/dmellok/tesserae): a whole-panel wall calendar fed
by ioSuite. It is a version of Month Ahead (https://github.com/dmellok/tesserae-widget-month-ahead, AGPL-3.0, by
Tesserae's author) whose events come from ioCalendar with the person each is for, whose weather is the start page's,
and whose today panel goes on with the coming days.

It runs inside Tesserae, which ioSuite's ioTesserae installs it into with the address to ask (link.json beside this
file: iotesserae/widgets.py). GET <that address>/month gives the days, the events and the weather; this adds the
bins and the look.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

TIMEOUT = 40
THEMES = ("noir", "paper", "poster", "ledger", "soft")
WEEKS = ("4", "5", "6")


def bins_for(day: date, bin_day: str, recycling: str, anchor: date | None) -> list[str]:
    """Which bins go out on ``day``: [] off bin night, ["trash"] or ["trash", "recycle"] on it. ``bin_day`` uses
    JavaScript's numbering (0 Sunday .. 6 Saturday). Fortnightly recycling counts whole weeks from ``anchor``."""
    try:
        want = int(bin_day)
    except (TypeError, ValueError):
        return []
    if (day.weekday() + 1) % 7 != want:
        return []
    out = ["trash"]
    if recycling == "weekly" or (recycling == "fortnightly" and ((day - (anchor or day)).days // 7) % 2 == 0):
        out.append("recycle")
    return out


def read_date(raw: str) -> date | None:
    """A date as people type it: 2026-12-21, 12/21/2026 or 21.12.2026 (month first with slashes unless that cannot
    be, day first with dots), a year of two digits being of this century."""
    raw = str(raw or "").strip()
    try:
        return date.fromisoformat(raw)
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2})\s*([/.\-])\s*(\d{1,2})\s*[/.\-]\s*(\d{2}|\d{4})", raw)
    if not m:
        return None
    a, b, y = int(m[1]), int(m[3]), int(m[4])
    y += 2000 if y < 100 else 0
    month, day = (b, a) if m[2] == "." or a > 12 else (a, b)
    try:
        return date(y, month, day)
    except ValueError:
        return None


def _anchor(raw: str, days: list, bin_day: str) -> date | None:
    typed = read_date(raw)
    if typed:
        return typed
    for d in days:  # blank or unreadable: the first bin night in the grid starts the fortnight
        if bins_for(date.fromisoformat(d["date"]), bin_day, "", None):
            return date.fromisoformat(d["date"])
    return None


def _per_day(options: dict) -> int:
    try:
        return max(1, min(8, int(options.get("max_events_per_day") or 4)))
    except (TypeError, ValueError):
        return 4


def build(got: dict, options: dict) -> dict:
    days = [d for d in got.get("days") or [] if isinstance(d, dict) and d.get("date")]
    bin_day, recycling = str(options.get("bin_day") or ""), str(options.get("recycling") or "fortnightly")
    anchor = _anchor(options.get("recycling_from") or "", days, bin_day)
    for d in days:
        d["bins"] = bins_for(date.fromisoformat(d["date"]), bin_day, recycling, anchor)
    return {
        "days": days, "today": int(got.get("today") or 0), "now": got.get("now"), "ahead": got.get("ahead") or [],
        "place": got.get("place") or "", "error": got.get("error") or "",
        "look": {"theme": options.get("theme") if options.get("theme") in THEMES else "noir", "colour": options.get("colour") != "mono",
                 "sidebar": options.get("sidebar", True) is not False, "badges": options.get("badges", True) is not False,
                 "current": options.get("current") is True, "large": options.get("text") == "large",
                 "per_day": _per_day(options)},
    }


def fetch(options: dict[str, Any], settings: dict[str, Any], *, ctx: dict[str, Any]) -> dict[str, Any]:
    del settings, ctx
    try:
        link = json.loads((Path(__file__).resolve().parent / "link.json").read_text())
    except (OSError, ValueError):
        return {"error": "This widget is installed by ioSuite's ioTesserae, which gives it the suite's address.", "days": []}
    weeks = str(options.get("weeks") or "5")
    q = urllib.parse.urlencode({"weeks": weeks if weeks in WEEKS else "5", "calendars": str(options.get("calendars") or ""),
                                "week_start": "sunday" if options.get("week_start") == "sunday" else "monday"})
    req = urllib.request.Request(f"{link['url']}/month?{q}", headers={"User-Agent": "ioSuite Month Ahead (Tesserae widget)"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - the address ioSuite installed it with
            got = json.loads(r.read())
    except urllib.error.HTTPError as err:
        return {"error": f"ioSuite: HTTP {err.code}", "days": []}
    except Exception as err:  # noqa: BLE001
        return {"error": f"ioSuite cannot be reached: {err}", "days": []}
    return build(got, options)
