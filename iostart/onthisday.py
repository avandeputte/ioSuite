"""On this day in history, from Wikipedia: what happened on this day of the year, for the start page's card and for
the widget the start page puts on e-ink panels (iostart/tesserae).

    today(tz, kind, n)   {date, kind, items: [{year, name, text, url}], error}

Each entry has its year, its name (the article it is about) and the sentence that tells it. Wikimedia's feed is
asked once per day and kind and kept for six hours; when it does not answer, what was read before goes on showing."""
import datetime as dt
import json
import logging
import threading
import time
import urllib.request
from zoneinfo import ZoneInfo

from iostart import wall

log = logging.getLogger("iostart.onthisday")
FEED = "https://api.wikimedia.org/feed/v1/wikipedia/en/onthisday/{kind}/{mm:02d}/{dd:02d}"
KINDS = ("events", "births", "deaths", "holidays")
KEPT_S, MOST = 6 * 3600, 30
_days, _lock = {}, threading.Lock()   # (kind, month, day): (when read, its entries)


def _read(kind: str, month: int, day: int) -> list:
    req = urllib.request.Request(FEED.format(kind=kind, mm=month, dd=day), headers={"User-Agent": "ioSuite (ioStart, On this day)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - Wikimedia's own address
        got = json.loads(r.read())
    return (got.get(kind) or []) if isinstance(got, dict) else []


def _date(tz: str) -> dt.date:
    try:
        return dt.datetime.now(ZoneInfo(tz if wall._zone_ok(tz) else wall.server_zone())).date()
    except Exception:  # noqa: BLE001  a time zone this machine does not know
        return dt.date.today()


def _entry(r) -> dict | None:
    if not isinstance(r, dict) or not r.get("text"):
        return None
    pages = [p for p in r.get("pages") or [] if isinstance(p, dict)]
    first = pages[0] if pages else {}
    text = " ".join(str(r["text"]).split())[:400]
    name = " ".join(str(first.get("normalizedtitle") or first.get("title") or "").replace("_", " ").split())[:120]
    url = str(((first.get("content_urls") or {}).get("desktop") or {}).get("page") or "")
    return {"year": r.get("year") if isinstance(r.get("year"), int) else None, "name": name or text, "text": text if name else "",
            "url": url if url.startswith("https://") else ""}


def today(tz: str = "", kind: str = "events", n: int = 8) -> dict:
    kind = kind if kind in KINDS else "events"
    day = _date(tz)
    out = {"date": f"{day.day} {day.strftime('%B')}", "kind": kind, "items": [], "error": ""}
    key = (kind, day.month, day.day)
    with _lock:
        had = _days.get(key)
    if not had or time.time() - had[0] > KEPT_S:
        try:
            had = (time.time(), _read(*key))
            with _lock:
                if len(_days) > 16:
                    _days.clear()
                _days[key] = had
        except Exception as e:  # noqa: BLE001  no way out to Wikipedia, or it answered something else
            log.warning("On this day: Wikipedia: %s", e)
            if not had:
                return {**out, "error": "Wikipedia does not answer"}
    out["items"] = [e for e in map(_entry, had[1]) if e][:max(1, min(int(n), MOST))]
    if not out["items"]:
        out["error"] = "Nothing for this day"
    return out
