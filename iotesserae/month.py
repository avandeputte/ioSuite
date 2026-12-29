"""The suite's month for a Tesserae widget (tesserae_widgets/iosuite_month): the family's calendars over a run of
weeks with who each event is for, and the start page's weather for today and the days after.

    build(query)   {days: [{date, day, weekday, is_today, events: [{summary, time, all_day, continued, colour,
                   who: [{initials, name, colour}]}], wx}], today, now, ahead, place, units}

The events are ioCalendar's as the suite's own reader sees them (iosuite_shared.links: the calendars shared with
everyone, nobody's private ones), asked as the start page's wall asks them (GET /api/suite/tile, kind days). The
weather is the start page's (iotesserae/weather.py). Either may be away: the other is still given, with `error`.
"""
import datetime as dt
import re
import logging
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from iosuite_shared import links

from iotesserae import config, weather

log = logging.getLogger("iotesserae.month")
PROVIDER = "iocalendar"
WEEKS = (4, 5, 6)
PER_DAY = 12   # as many events of a day as are given (the widget shows what its tile and its today panel have room for)


def _zone():
    try:
        return ZoneInfo(config.TZ) if config.TZ else dt.datetime.now().astimezone().tzinfo
    except Exception:  # noqa: BLE001  a name this machine does not know
        return dt.datetime.now().astimezone().tzinfo


def clock(t: dt.datetime) -> str:
    """6p, 6:30p, 10a: short enough for a narrow tile."""
    return f"{t.hour % 12 or 12}{f':{t.minute:02d}' if t.minute else ''}{'a' if t.hour < 12 else 'p'}"


def _date(v) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _who(o: dict) -> list:
    out = []
    for w in o.get("who") or []:
        name = str((w or {}).get("name") or "").strip()
        if name:
            out.append({"name": name[:40], "initials": (str(w.get("initials") or "").strip() or name[0])[:3].upper(), "colour": w.get("color") or ""})
    return out[:4]


BIRTHDAY = re.compile(r"^(.+?)(?:['\u2019]s)?\s+birthday\b\s*(.*)$", re.I)


def _birthday(title: str) -> tuple[str, bool]:
    """("Ava", True) of "Ava's birthday" (ioContact's wording for the Birthdays calendar, or typed by hand; what
    follows, an age say, is kept): the widget draws a cake before the name in the place of the word."""
    m = BIRTHDAY.match(title.strip())
    if not m:
        return title, False
    return (m.group(1).strip() + (" " + m.group(2).strip() if m.group(2).strip() else "")), True


def _events(got: dict, first: dt.date, last: dt.date, zone, only: set) -> dict:
    """{date: [event]} from ioCalendar's days: an event of whole days is on each of its days in the window (continued
    after the first); the others at their time in the zone."""
    by: dict = {}
    for d in got.get("days") or []:
        for o in d.get("items") or []:
            if only and str(o.get("calendar") or "").strip().lower() not in only:
                continue
            title, birthday = _birthday(str(o.get("title") or "(no title)")[:120])
            e = {"summary": title, "birthday": birthday, "colour": o.get("color") or "", "who": _who(o),
                 "all_day": bool(o.get("allDay")), "continued": False, "time": ""}
            start = _date(o.get("start"))
            if start is None:
                continue
            if e["all_day"]:
                end = _date(o.get("end")) or start + dt.timedelta(days=1)       # the day after its last
                day, began = max(start, first), start
                while day < max(end, start + dt.timedelta(days=1)) and day <= last:
                    by.setdefault(day.isoformat(), []).append({**e, "continued": day > began, "_at": -1,
                                                               "_long": (start.isoformat(), -(end - start).days, title.lower(), id(o))
                                                               if (end - start).days > 1 else None})
                    day += dt.timedelta(days=1)
                continue
            try:
                t = dt.datetime.fromisoformat(str(o.get("start")).replace("Z", "+00:00"))
            except ValueError:
                continue
            t = t.astimezone(zone) if t.tzinfo else t
            if first <= t.date() <= last:
                by.setdefault(t.date().isoformat(), []).append({**e, "time": clock(t), "_at": t.hour * 60 + t.minute})
    return by


def _weather() -> dict:
    """{units, place, now: {temp, feels, wind, humidity, cond, code}, days: {date: {code, cond, hi, lo, rain}}}."""
    w = weather.source()
    imperial = w.get("units") == "imperial"
    deg = (lambda c: None if c is None else round(c * 9 / 5 + 32)) if imperial else (lambda c: None if c is None else round(c))
    unit = "imperial" if imperial else "metric"
    cur = w.get("current") or {}
    days = {}
    for d in (w.get("forecast") or {}).get("days") or []:
        if d.get("date"):
            days[d["date"]] = {"date": d["date"], "code": weather.WMO.get(d.get("icon")), "cond": d.get("text") or "",
                               "hi": deg(d.get("max")), "lo": deg(d.get("min")), "rain": d.get("rain")}
    temp, feels, wind = ((cur.get(k) or {}).get(unit) for k in ("temp", "feels", "wind"))
    now = {"temp": None if temp is None else round(temp), "feels": None if feels is None else round(feels),
           "wind": None if wind is None else round(wind), "windUnit": "mph" if imperial else "km/h", "humidity": cur.get("humidity"),
           "cond": cur.get("text") or "", "code": weather.WMO.get(cur.get("icon"))}
    return {"units": unit, "place": w.get("location") or "", "now": now, "days": days}


def _lanes(week: list) -> dict:
    """{event of several days: its row} for one week of the grid, so that it sits at the same height on each of its
    days: the one that starts first (then the longer one) takes the lowest row that is free on all its days."""
    days_of: dict = {}
    for i, evs in enumerate(week):
        for e in evs:
            if e.get("_long"):
                days_of.setdefault(e["_long"], set()).add(i)
    taken: list = []                     # per row, the days of the week it holds something
    rows = {}
    for key in sorted(days_of, key=lambda k: (min(days_of[k]), k[:3])):
        row = next((n for n, held in enumerate(taken) if not held & days_of[key]), len(taken))
        if row == len(taken):
            taken.append(set())
        taken[row] |= days_of[key]
        rows[key] = row
    return rows


def _in_lanes(evs: list, lanes: dict) -> list:
    """A day's events with those of several days in their rows: the rows between are filled with the day's other
    whole-day events, or left empty ({gap: True}) when there are none left."""
    long = {lanes[e["_long"]]: e for e in evs if e.get("_long") in lanes}
    if not long:
        return evs
    rest = [e for e in evs if e.get("_long") not in lanes]
    out = []
    for row in range(max(long) + 1):
        if row in long:
            out.append(long[row])
        elif rest and rest[0]["_at"] == -1:
            out.append(rest.pop(0))
        else:
            out.append({"gap": True})
    return out + rest


def build(query: dict) -> dict:
    zone = _zone()
    today = dt.datetime.now(zone).date()
    try:
        weeks = int(query.get("weeks") or 5)
    except (TypeError, ValueError):
        weeks = 5
    weeks = weeks if weeks in WEEKS else 5
    sunday = str(query.get("week_start") or "").lower() == "sunday"
    first = today - dt.timedelta(days=(today.weekday() + 1) % 7 if sunday else today.weekday())
    last = first + dt.timedelta(days=weeks * 7 - 1)
    only = {x.strip().lower() for x in str(query.get("calendars") or "").split(",") if x.strip()}
    errors = []
    by = {}
    if not links.available(PROVIDER):
        errors.append("ioCalendar is not one of this suite's apps")
    else:
        try:
            q = urlencode({"tz": config.TZ or "", "kind": f"days:{first.isoformat()}:{weeks * 7}"})
            by = _events(links.json(config.APP, PROVIDER, f"/api/suite/tile?{q}", timeout=30), first, last, zone, only)
        except Exception as e:  # noqa: BLE001  it is away, or answered something else
            log.warning("month: ioCalendar: %s", e)
            errors.append(f"ioCalendar does not answer ({e})")
    try:
        wx = _weather()
    except weather.Unavailable:
        wx = {"units": "metric", "place": "", "now": None, "days": {}}
    days = []
    for i in range(weeks * 7):
        day = first + dt.timedelta(days=i)
        iso = day.isoformat()
        if i % 7 == 0:
            lanes = _lanes([by.get((day + dt.timedelta(days=k)).isoformat(), []) for k in range(7)])
        evs = _in_lanes(sorted(by.get(iso, []), key=lambda e: (e["_at"], e["summary"].lower())), lanes)
        shown = evs[:PER_DAY]
        while shown and shown[-1].get("gap"):
            shown.pop()
        days.append({"date": iso, "day": day.day, "weekday": (day.weekday() + 1) % 7, "is_today": day == today,
                     "events": [{k: v for k, v in e.items() if not k.startswith("_")} for e in shown],
                     "extra": sum(1 for e in evs[PER_DAY:] if not e.get("gap")), "wx": wx["days"].get(iso)})
    return {"days": days, "today": (today - first).days, "now": wx["now"], "units": wx["units"], "place": wx["place"],
            "ahead": [wx["days"][k] for k in sorted(wx["days"]) if k > today.isoformat()][:4], "error": "; ".join(errors)}
