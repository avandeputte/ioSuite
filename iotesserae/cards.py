"""What the suite's smaller widgets in Tesserae show (tesserae_widgets/iosuite_tasks, _agenda, _bills, _dates,
_headlines): the family's side of each app, short enough for a cell.

    tasks(query)      {groups: [{label, late, items: [{title, time, late, colour, high, who}]}], count, overdue, error}
    agenda(query)     {days: [{label, date, today, wx, events: [{summary, time, all_day, birthday, colour, who}]}], error}
    bills(query)      {bills: [{day, date, name, amount, soon}], more, total, error}
    dates(query)      {items: [{name, birthday, label, turns, day, date, soon}], more, error}
    headlines(query)  {items: [{title, feed, ago}], error}
    onthisday(query)  {date, kind, items: [{year, name, text}], error}   (Wikipedia's, read by the start page)

Each app is read as the suite's own reader (iosuite_shared.links: what everyone shares, nobody's private lists,
calendars, accounts or address books), the way the month widget reads ioCalendar. An app that is not in this suite or
does not answer gives an empty answer with `error`, which the widget shows in the place of its rows.
"""
import datetime as dt
import logging
import time
from urllib.parse import urlencode

from iosuite_shared import links

from iotesserae import config, month

log = logging.getLogger("iotesserae.cards")
RANGES = ("today", "week", "all")


def _int(v, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(int(v), high))
    except (TypeError, ValueError):
        return default


def _ask(provider: str, path: str, params: dict = None):
    """The provider's answer as the reader, or a sentence saying why there is none."""
    if not links.available(provider):
        return None, f"{provider} is not one of this suite's apps"
    try:
        got = links.json(config.APP, provider, path + ("?" + urlencode(params) if params else ""), timeout=30)
    except Exception as e:  # noqa: BLE001  it is away, or answered something else
        log.warning("cards: %s%s: %s", provider, path, e)
        return None, f"{provider} does not answer ({e})"
    return (got, "") if isinstance(got, dict) else (None, f"{provider} answered something else")


def day_label(day: dt.date, today: dt.date, long: bool = False) -> str:
    """Today, Tomorrow, then the weekday for a week, then Sat 3 Jan."""
    n = (day - today).days
    if n == 0:
        return "Today"
    if n == 1:
        return "Tomorrow"
    if 1 < n < 7:
        return day.strftime("%A") if long else day.strftime("%a")
    return f"{day.strftime('%a')} {day.day} {day.strftime('%b')}"


def _people(members) -> list:
    out = []
    for m in members or []:
        name = str((m or {}).get("displayName") or (m or {}).get("name") or "").strip()
        if name:
            out.append({"name": name[:40], "initials": (str(m.get("initials") or "").strip() or name[0])[:3].upper(), "colour": m.get("color") or ""})
    return out[:4]


# ------------------------------------------------------------------ tasks

def tasks(query: dict) -> dict:
    """The open tasks of the lists everyone shares: the late ones, today's, then day by day. range: today (late and
    today), week (and the six days after; the default) or all (and the later and undated ones)."""
    zone = month._zone()
    today = dt.datetime.now(zone).date()
    span = query.get("range") if query.get("range") in RANGES else "week"
    got, error = _ask("iotask", "/api/tasks", {"status": "open", "limit": 400, "tz": config.TZ or ""})
    if got is None:
        return {"groups": [], "count": 0, "overdue": 0, "error": error}
    lists, _ = _ask("iotask", "/api/lists")
    colours = {c.get("id"): c.get("color") or "" for c in (lists or {}).get("items") or []}
    groups: dict = {}
    overdue = 0
    for t in got.get("items") or []:
        if t.get("parent"):
            continue
        due, at = None, ""
        if t.get("due"):
            try:
                when = dt.datetime.fromisoformat(str(t["due"]).replace("Z", "+00:00"))
                if not t.get("dueAllDay"):
                    when = when.astimezone(zone) if when.tzinfo else when
                    at = month.clock(when)
                due = when.date()
            except ValueError:
                due = month._date(t["due"])
        late = due is not None and due < today
        overdue += late
        if due is None:
            if span != "all":
                continue
            key = (3, dt.date.max, "No date")
        elif late:
            key = (0, dt.date.min, "Late")
        elif (due - today).days > 6:
            if span != "all":
                continue
            key = (2, dt.date.max, "Later")
        else:
            if span == "today" and due != today:
                continue
            key = (1, due, day_label(due, today, long=True))
        item = {"title": str(t.get("title") or "(no title)")[:120], "time": at, "late": late, "colour": colours.get(t.get("listId"), ""),
                "high": t.get("priority") == "high", "who": _people(t.get("members")),
                "day": "" if due is None or key[0] == 1 else f"{due.day} {due.strftime('%b')}"}
        groups.setdefault(key, []).append((due or dt.date.max, item))
    out = [{"label": k[2], "late": k[0] == 0, "items": [i for _, i in sorted(v, key=lambda x: x[0])]} for k, v in sorted(groups.items(), key=lambda kv: kv[0][:2])]
    return {"groups": out, "count": sum(len(g["items"]) for g in out), "overdue": overdue, "error": ""}


# ------------------------------------------------------------------ the days ahead

def agenda(query: dict) -> dict:
    """Today and the days after it (days: 1 to 14, 3 unless asked), each with its events as the month widget gives
    them and the day's weather; a day with nothing on it is left out, but for today."""
    zone = month._zone()
    today = dt.datetime.now(zone).date()
    n = _int(query.get("days"), 3, 1, 14)
    last = today + dt.timedelta(days=n - 1)
    only = {x.strip().lower() for x in str(query.get("calendars") or "").split(",") if x.strip()}
    got, error = _ask("iocalendar", "/api/suite/tile", {"tz": config.TZ or "", "kind": f"days:{today.isoformat()}:{n}"})
    by = month._events(got, today, last, zone, only) if got else {}
    try:
        wx = month._weather()["days"]
    except Exception:  # noqa: BLE001  no weather: the days without it
        wx = {}
    days = []
    for i in range(n):
        day = today + dt.timedelta(days=i)
        evs = sorted(by.get(day.isoformat(), []), key=lambda e: (e["_at"], e["summary"].lower()))
        if evs or i == 0:
            days.append({"label": day_label(day, today, long=True), "date": f"{day.day} {day.strftime('%b')}", "today": i == 0, "wx": wx.get(day.isoformat()),
                         "events": [{k: v for k, v in e.items() if not k.startswith("_") and k not in ("long", "continued")} for e in evs[:20]]})
    return {"days": days, "error": error}


# ------------------------------------------------------------------ bills

SIGNS = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "$", "AUD": "$", "JPY": "¥", "CHF": "CHF "}


def money(amount, currency: str) -> str:
    if not isinstance(amount, (int, float)):
        return ""
    whole = float(amount).is_integer() or currency == "JPY"
    n = f"{abs(amount):,.0f}" if whole else f"{abs(amount):,.2f}"
    return SIGNS[currency] + n if currency in SIGNS else f"{n} {currency}".strip()


def bills(query: dict) -> dict:
    """The household's recurring payments not paid yet that fall due in the coming days (days: 7 to 60, 14 unless
    asked), the soonest first. Accounts that are one person's are not the reader's to see, so their bills are not
    here."""
    zone = month._zone()
    today = dt.datetime.now(zone).date()
    n = _int(query.get("days"), 14, 7, 60)
    got, error = _ask("iomoney", "/api/bills", {"start": today.isoformat(), "end": (today + dt.timedelta(days=n)).isoformat()})
    if got is None:
        return {"bills": [], "more": 0, "total": "", "error": error}
    due = [b for b in got.get("items") or [] if not b.get("paid") and (b.get("amount") or 0) < 0]
    out = []
    for b in due:
        day = month._date(b.get("day"))
        if day is None:
            continue
        cur = b.get("currency") or got.get("currency") or ""
        out.append((day, {"day": day_label(day, today), "date": f"{day.day} {day.strftime('%b')}", "soon": (day - today).days <= 1,
                          "name": str(b.get("merchant") or "(no name)")[:60], "amount": ("~" if b.get("approximate") else "") + money(b.get("amount"), cur)}))
    out.sort(key=lambda x: x[0])
    monies = {b.get("currency") or got.get("currency") or "" for b in due}
    total = money(sum(b.get("amount") or 0 for b in due), monies.pop()) if len(monies) == 1 and due else ""
    return {"bills": [b for _, b in out[:30]], "more": max(0, len(out) - 30), "total": total, "error": ""}


# ------------------------------------------------------------------ birthdays and other dates

def dates(query: dict) -> dict:
    """The birthdays and other dates of the shared address books in the coming days (days: 7 to 120, 30 unless
    asked), the soonest first."""
    zone = month._zone()
    today = dt.datetime.now(zone).date()
    n = _int(query.get("days"), 30, 7, 120)
    got, error = _ask("iocontact", "/api/upcoming", {"days": n})
    if got is None:
        return {"items": [], "more": 0, "error": error}
    out = []
    for x in got.get("items") or []:
        day = month._date(x.get("date"))
        if x.get("remind") is False or day is None or not x.get("fn"):
            continue
        label = str(x.get("label") or "birthday").strip()
        out.append((day, {"name": str(x["fn"])[:60], "birthday": label.lower() == "birthday", "label": label[:30],
                          "turns": x.get("turns") if isinstance(x.get("turns"), int) and x["turns"] > 0 else None,
                          "day": day_label(day, today), "date": f"{day.day} {day.strftime('%b')}", "soon": (day - today).days <= 1}))
    out.sort(key=lambda x: (x[0], x[1]["name"].lower()))
    return {"items": [i for _, i in out[:30]], "more": max(0, len(out) - 30), "error": ""}


# ------------------------------------------------------------------ headlines

def _ago(at, now: float) -> str:
    try:
        s = max(0, now - float(at))
    except (TypeError, ValueError):
        return ""
    return f"{int(s // 60) or 1}m" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d"


def headlines(query: dict) -> dict:
    """The newest articles of the feeds the family keeps on their start pages (the start page's GET /api/news/family),
    or with `feed` of the one feed of that name."""
    want = " ".join(str(query.get("feed") or "").lower().split())
    got, error = _ask("iostart", "/api/news/family", {"n": 30, "days": 3})
    if got is None:
        return {"items": [], "feeds": [], "error": error}
    now = time.time()
    items = [{"title": " ".join(str(x.get("title") or "").split())[:200], "feed": str(x.get("feed") or "")[:60], "ago": _ago(x.get("at"), now)}
             for x in got.get("items") or [] if x.get("title")]
    feeds = sorted({i["feed"] for i in items if i["feed"]}, key=str.lower)
    if want:
        items = [i for i in items if i["feed"].lower() == want]
    return {"items": items[:20], "feeds": feeds, "error": "" if items else "No headlines yet: the feeds people keep on their start page show here"}


def onthisday(query: dict) -> dict:
    """On this day in history, from Wikipedia through the start page (its GET /api/onthisday): for each entry its
    year, its name and the sentence that tells it. `type`: events, births, deaths or holidays; `count`: how many."""
    kind = query.get("type") if query.get("type") in ("events", "births", "deaths", "holidays") else "events"
    got, error = _ask("iostart", "/api/onthisday", {"type": kind, "n": _int(query.get("count"), 8, 1, 30), "tz": config.TZ or ""})
    if got is None:
        return {"date": "", "kind": kind, "items": [], "error": error}
    items = [{"year": x.get("year"), "name": str(x.get("name") or "")[:200], "text": str(x.get("text") or "")[:400]} for x in got.get("items") or [] if x.get("name")]
    return {"date": str(got.get("date") or ""), "kind": kind, "items": items, "error": "" if items else str(got.get("error") or "Nothing for this day")}
