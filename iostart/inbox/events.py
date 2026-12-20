"""Events read off a message that carries no invitation: a flight confirmation, a hotel booking, an appointment.

    events.read(text, subject, sent)   # [{title, start, end, allDay, location, notes, uid, kind, travellers}]
    events.ics(found, tags)            # the calendar file ioCalendar takes in (one VEVENT each)

Read by rule, on this server, in this order; the first that finds something is the answer:

    flights   every flight number (UA583) with, after it, two airports, two times and a date or two: one event per
              flight, from take-off to landing. Each time is the airport's own (the airports' time zones come with the
              airportsdata package), so a flight that lands "before" it leaves by the clock is as long as it is.
    a stay    a check-in and a check-out day: one event of whole days.
    one time  a message that names a single day with a time (or two times that day): one event then, an hour long
              unless the second time says when it ends.

A message with several days and times that are no flights is not guessed at by rule. Where the server has the
suite's AI model (iosuite_shared.localmodel: a small model on this server, nothing leaves it), the Inbox asks it
instead (SYSTEM, SCHEMA) and from_model() keeps of its answer only what the message itself says: a day and a time
count only when the rules find that very day and time written in the text, so the model chooses and names the events,
and cannot make up when they are.

The same flight read again (the message forwarded twice, a changed booking) has the same UID, so ioCalendar changes the
event it has and adds no second one.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import re
from zoneinfo import ZoneInfo

MAX_EVENTS = 20            # of one message
WINDOW = 700               # characters after a flight number its airports, times and days are looked for in
SHORTEST, LONGEST = dt.timedelta(minutes=15), dt.timedelta(hours=20)  # what a flight may last

_MONTHS = {}
for _n, _names in enumerate((
        "jan january janvier januari januar enero", "feb february février fevrier februari februar febrero",
        "mar march mars maart märz marzo", "apr april avril abril", "may mai mei mayo", "jun june juin juni junio",
        "jul july juillet juli julio", "aug august août aout augustus agosto", "sep sept september septembre septiembre",
        "oct october octobre okt oktober octubre", "nov november novembre noviembre",
        "dec december décembre decembre dez dezember dic diciembre"), 1):
    for _w in _names.split():
        _MONTHS[_w] = _n
_MONTH = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"
_DATE = re.compile(
    rf"(?i)(?<![\w/])(?:(?P<y1>\d{{4}})-(?P<m1>\d{{2}})-(?P<d1>\d{{2}})(?![\d-])"
    rf"|(?P<a>\d{{1,2}})/(?P<b>\d{{1,2}})/(?P<y2>\d{{4}})(?!\d)"
    rf"|(?P<d3>\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?P<m3>{_MONTH})\b\.?(?:,?\s+(?P<y3>\d{{4}})(?!\d))?"
    rf"|(?P<m4>{_MONTH})\b\.?\s+(?P<d4>\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])(?:,?\s+(?P<y4>\d{{4}})(?!\d))?)")
_TIME = re.compile(r"(?i)(?<![\d:.,/])(?:(?P<h1>\d{1,2})(?:[:h.](?P<n1>[0-5]\d))?\s?(?P<ap>a\.?m\b\.?|p\.?m\b\.?)"
                   r"|(?P<h2>[01]?\d|2[0-3])[:h](?P<n2>[0-5]\d)(?![\d:]))")
_FLIGHT = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2}|[A-Z]\d|\d[A-Z]) ?(\d{1,4})(?![\dA-Za-z]|[:.]\d)")
_NOT_AIRLINES = {"AM", "PM"}
_IN_BRACKETS = re.compile(r"[(\[]([A-Z]{3})\b[^)\]\n]{0,30}[)\]]")
_BARE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{3})(?![A-Za-z0-9])")
# three capitals that are airports too, but hardly ever meant as one in a confirmation
_NOT_AIRPORTS = set("USD EUR GBP CAD AUD JPY CHF MON TUE WED THU FRI SAT SUN JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC "
                    "THE AND FOR YOU NOT ALL ANY ARE CAN HAS NEW OUT PDF PNR FAA TSA GDS PQP VAT TAX GST USA EST PST CST MST "
                    "EDT PDT CDT MDT UTC GMT".split())
_HEADER = re.compile(r"(?im)^\s*(?:(?:date|sent|from|to|cc|subject|envoyé|datum|verzonden|gesendet)\s*:.*|on\s.{0,120}\swrote:\s*)$")
_CODE = re.compile(r"(?i:confirmation|booking|reservation|record|r[ée]servation|buchungs?)\s*"
                   r"(?P<what>(?i:number|code|reference|ref\.?|locator|no\.?|nummer|#))?\s*[:#]?\s*(?P<code>[A-Z0-9]{5,8})(?![A-Za-z0-9])")
_NAME = re.compile(r"(?m)^[ \t]*([A-Z][A-Z'-]{1,30})/([A-Z][A-Z' -]{1,40}?)(?:[ \t]+(?:MR|MRS|MS|MISS|MSTR|DR))?[ \t]*$")
_STAY = (re.compile(r"(?i)\bcheck[\s-]?in\b(?![\s-]*(?:time|desk|counter|requirement|online))[^\n]{0,40}"),
         re.compile(r"(?i)\bcheck[\s-]?out\b(?![\s-]*time)[^\n]{0,40}"))


@functools.lru_cache(maxsize=1)
def airports() -> dict:
    """{IATA code: {name, city, tz, ...}} of the world's airports (the airportsdata package)."""
    import airportsdata
    return airportsdata.load("IATA")


def unquoted(text: str) -> str:
    """The text without the ">" a forwarded or answered message's lines begin with."""
    return re.sub(r"(?m)^[ \t]*(?:>[ \t]?)+", "", text or "").replace("\r", "")


def _dates(text: str, ref: dt.date) -> list:
    """[(where, where it ends, date)] of the days the text names; one without a year is the next such day from ref on."""
    out = []
    for m in _DATE.finditer(text):
        g = m.groupdict()
        try:
            if g["y1"]:
                d = dt.date(int(g["y1"]), int(g["m1"]), int(g["d1"]))
            elif g["y2"]:
                a, b = int(g["a"]), int(g["b"])
                d = dt.date(int(g["y2"]), b, a) if a > 12 else dt.date(int(g["y2"]), a, b)
            else:
                day, mon, year = (g["d3"], g["m3"], g["y3"]) if g["m3"] else (g["d4"], g["m4"], g["y4"])
                mon = _MONTHS[mon.lower()]
                if year:
                    d = dt.date(int(year), mon, int(day))
                else:
                    d = dt.date(ref.year, mon, int(day))
                    if d < ref - dt.timedelta(days=1):
                        d = dt.date(ref.year + 1, mon, int(day))
        except ValueError:
            continue
        out.append((m.start(), m.end(), d))
    return out


def _times(text: str) -> list:
    out = []
    for m in _TIME.finditer(text):
        g = m.groupdict()
        if g["ap"]:
            h, n = int(g["h1"]), int(g["n1"] or 0)
            if not 1 <= h <= 12:
                continue
            h = h % 12 + (12 if g["ap"][0].lower() == "p" else 0)
        else:
            h, n = int(g["h2"]), int(g["n2"])
        out.append((m.start(), m.end(), dt.time(h, n)))
    return out


def _airports_in(part: str) -> list:
    """The airports a stretch of text names, in its order: the codes in brackets ("Taipei (TPE)") when it has two, else
    every three capitals that are an airport."""
    known = airports()
    got = [c for c in _IN_BRACKETS.findall(part) if c in known]
    if len(got) < 2:
        got = [c for c in _BARE.findall(part) if c in known and c not in _NOT_AIRPORTS]
    return got


def _flight(no: str, part: str, before: str, ref: dt.date) -> dict | None:
    """The flight a stretch of text tells of (the first two airports, times and days in it), or None when it does not."""
    ap = _airports_in(part)
    times = [t for _, _, t in _times(part)]
    days = [d for _, _, d in _dates(part, ref)]
    if not days:  # the day as a heading above ("Monday, February 8" and the day's flights under it)
        days = [d for _, _, d in _dates(before[-200:], ref)][-1:]
    if len(ap) < 2 or ap[0] == ap[1] or len(times) < 2 or not days:
        return None
    a, b = airports()[ap[0]], airports()[ap[1]]
    try:
        start = dt.datetime.combine(days[0], times[0], ZoneInfo(a["tz"]))
        end = dt.datetime.combine(days[1] if len(days) > 1 else days[0], times[1], ZoneInfo(b["tz"]))
    except (KeyError, ValueError, OSError):
        return None
    if len(days) < 2 or days[1] < days[0] or days[1] - days[0] > dt.timedelta(days=2):
        # no day of its own for the landing (what follows is another flight's, or nothing): the first one that fits
        end = dt.datetime.combine(days[0], times[1], end.tzinfo)
        for _ in range(2):
            if end - start < SHORTEST:
                end += dt.timedelta(days=1)
        if end - start > LONGEST:
            end -= dt.timedelta(days=1)
    if not SHORTEST <= end - start <= LONGEST:
        return None
    return {"kind": "flight", "flight": no, "from": ap[0], "to": ap[1], "start": start, "end": end, "allDay": False,
            "title": f"{no} {ap[0]} → {ap[1]}", "location": f"{a['name']} ({ap[0]})",
            "uid": _uid("flight", no, days[0].isoformat(), ap[0], ap[1])}


def _uid(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:32] + "@inbox.iosuite"


def _clock(d: dt.datetime) -> str:
    return d.strftime("%a %b %-d, %-I:%M %p")


def flights(text: str, ref: dt.date) -> list:
    marks = [m for m in _FLIGHT.finditer(text) if m.group(1) not in _NOT_AIRLINES]
    ways = []
    for after in (True, False):  # the flight's details after its number, as most write it, or before it
        found = []
        for i, m in enumerate(marks):
            no = m.group(1) + m.group(2)
            if after:
                part = text[m.end():min(marks[i + 1].start() if i + 1 < len(marks) else len(text), m.end() + WINDOW)]
                before = text[:m.start()]
            else:
                lo = max(marks[i - 1].end() if i else 0, m.start() - WINDOW)
                part, before = text[lo:m.start()], text[:lo]
            f = _flight(no, part, before, ref)
            if f and not any(x["uid"] == f["uid"] or (x["from"], x["start"]) == (f["from"], f["start"]) for x in found):
                found.append(f)
        ways.append(found)
    found = max(ways, key=len)  # the way that reads the most flights (after the number, when both read as many)
    if not found:
        return []
    code = confirmation(text)
    people = travellers(text)
    known = airports()
    for f in found:
        a, b = known[f["from"]], known[f["to"]]
        seat = re.search(rf"\b{f['from']}\s?[-–→>]+\s?{f['to']}[ \t]+(\d{{1,2}}[A-L])\b", text)
        lines = [f"{a['city'] or a['name']} ({f['from']}) {_clock(f['start'])}", f"{b['city'] or b['name']} ({f['to']}) {_clock(f['end'])}"]
        if people:
            lines.append(("Travellers: " if len(people) > 1 else "Traveller: ") + ", ".join(people))
        if seat:
            lines.append(f"Seat {seat.group(1)}")
        if code:
            lines.append(f"Confirmation {code}")
        f["notes"] = "\n".join(lines)
        f["travellers"] = people
    return sorted(found, key=lambda f: f["start"])[:MAX_EVENTS]


def confirmation(text: str) -> str | None:
    """The booking's code ("Confirmation Number: N68CZE"): capitals and digits after such a word."""
    for m in _CODE.finditer(text):
        c = m.group("code")
        if re.search(r"[A-Z]", c) and (re.search(r"\d", c) or (m.group("what") and len(c) == 6)):
            return c
    return None


def travellers(text: str) -> list:
    """Who travels, where the message names them the way tickets do (SMITH/EMMA): ["Emma Smith"]."""
    out = []
    for m in _NAME.finditer(text):
        n = f"{m.group(2).strip().title()} {m.group(1).title()}"
        if n not in out:
            out.append(n)
    return out[:9]


def stay(text: str, subject: str, ref: dt.date) -> list:
    """A check-in and a check-out day: the nights between, as whole days."""
    days = []
    for rx in _STAY:
        got = None
        for m in rx.finditer(text):
            near = _dates(text[m.start():m.end() + 80], ref)
            if near:
                got = near[0][2]
                break
        days.append(got)
    if not days[0] or not days[1] or not days[0] < days[1] <= days[0] + dt.timedelta(days=60):
        return []
    code = confirmation(text)
    return [{"kind": "stay", "title": subject or "A stay", "start": days[0], "end": days[1] + dt.timedelta(days=1), "allDay": True,
             "location": None, "notes": f"Check-in {days[0]:%a %b %-d}, check-out {days[1]:%a %b %-d}" + (f"\nConfirmation {code}" if code else ""),
             "uid": _uid("stay", subject, days[0].isoformat(), days[1].isoformat()), "travellers": []}]


def one_time(text: str, subject: str, ref: dt.date) -> list:
    """The one day with a time the message names (what it is about, when it names no other): an event then, in the
    calendar's own time zone."""
    body = _HEADER.sub("", text)
    days, when = _dates(body, ref), set()
    for at, end, t in _times(body):
        near = [d for d in days if 0 <= at - d[1] <= 90 or 0 <= d[0] - end <= 40]
        if near:  # the day just before the time, else the one just after
            d = min(near, key=lambda d: (at - d[1], 0) if d[1] <= at else (d[0] - end, 1))[2]
            if d >= ref - dt.timedelta(days=1):
                when.add((d, t))
    on = {d for d, _ in when}
    if len(on) != 1 or not 1 <= len(when) <= 2:
        return []
    ts = sorted(t for _, t in when)
    start = dt.datetime.combine(on.pop(), ts[0])
    end = dt.datetime.combine(start.date(), ts[1]) if len(ts) == 2 else start + dt.timedelta(hours=1)
    return [{"kind": "event", "title": subject or "From the inbox", "start": start, "end": end, "allDay": False, "location": None,
             "notes": None, "uid": _uid("event", subject, start.isoformat()), "travellers": []}]


def read(text: str, subject: str = "", sent: float | None = None) -> list:
    """The events a message's text tells of (see the top), the earliest first; [] when it tells of none clearly."""
    text = unquoted(text)[:200_000]
    if not text.strip():
        return []
    ref = dt.datetime.fromtimestamp(sent).date() if sent else dt.date.today()
    title = re.sub(r"\s+", " ", subject or "").strip()[:200]
    return flights(text, ref) or stay(text, title, ref) or one_time(text, title, ref)


# ------------------------------------------------------------------ read by the suite's AI model

SYSTEM = """You find the events in an email so they can be put in a calendar. Answer with JSON only.

An event is something the reader will attend or must be on time for: an appointment, a reservation, a booking, a trip, \
a show, a class, a meeting, a delivery slot, a deadline. List each one once, in the order of their dates.

Copy dates and times exactly from the email; never guess one that is not written there. Leave out the date the email \
was sent, purchase dates, and dates in headers of forwarded messages, terms and footers.

- title: a short name for the event, in the email's own words ("Dentist: Dr. Lee", "Dinner at Chez Example").
- date: the day it starts, as YYYY-MM-DD.
- time: when it starts, 24-hour HH:MM, or "" when the email gives a day only.
- endDate: the day it ends as YYYY-MM-DD, or "" when it ends the day it starts.
- endTime: when it ends, 24-hour HH:MM, or "" when the email does not say.
- place: where it is, as the email writes it, or "".

events is empty when the email holds no event."""

SCHEMA = {
    "type": "object",
    "properties": {"events": {"type": "array", "items": {
        "type": "object",
        "properties": {"title": {"type": "string"}, "date": {"type": "string"}, "time": {"type": "string"},
                       "endDate": {"type": "string"}, "endTime": {"type": "string"}, "place": {"type": "string"}},
        "required": ["title", "date", "time", "endDate", "endTime", "place"]}}},
    "required": ["events"],
}


def for_model(text: str, subject: str, sent: float | None) -> tuple[str, str]:
    """(the line said before the text, the text) as the model is given a message."""
    day = dt.datetime.fromtimestamp(sent) if sent else dt.datetime.now()
    return f'An email with the subject "{subject}", sent on {day:%A, %B %-d, %Y}:', unquoted(text)[:60_000]


def from_model(answer: dict | None, text: str, subject: str = "", sent: float | None = None) -> list:
    """The events of the model's answer that the message bears out, the earliest first: each on a day, and at a time,
    that the rules find written in the text (a day or time they do not find drops the event, or its end; so does the
    day the message was sent, given with no time); a title or
    a place that is not the message's words gives way to the subject, or to none."""
    from iosuite_shared import localmodel
    text = unquoted(text)[:200_000]
    ref = dt.datetime.fromtimestamp(sent).date() if sent else dt.date.today()
    title = re.sub(r"\s+", " ", subject or "").strip()[:200]
    days, times = {d for _, _, d in _dates(text, ref)}, {t for _, _, t in _times(text)}
    said = set(localmodel.words(f"{title}\n{text}"))

    def day(v):
        try:
            d = dt.date.fromisoformat(str(v or "").strip()[:10])
        except ValueError:
            return None
        return d if d in days else None

    def time(v):
        m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", str(v or "").strip())
        t = dt.time(int(m.group(1)), int(m.group(2))) if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else None
        return t if t in times else None

    out = []
    for e in (answer or {}).get("events") or []:
        if not isinstance(e, dict):
            continue
        d, t = day(e.get("date")), time(e.get("time"))
        if d is None or d < ref - dt.timedelta(days=1) or (str(e.get("time") or "").strip() and t is None):
            continue
        if t is None and d == ref:  # a day with no time that is the day the message was sent: its date, not an event
            continue
        d2, t2 = day(e.get("endDate")), time(e.get("endTime"))
        if d2 is None or not d <= d2 <= d + dt.timedelta(days=60):
            d2 = d
        name = " ".join(str(e.get("title") or "").split())[:200]
        place = " ".join(str(e.get("place") or "").split())[:200]
        if t is None:
            start, end = d, d2 + dt.timedelta(days=1)
        else:
            start = dt.datetime.combine(d, t)
            end = dt.datetime.combine(d2, t2) if t2 is not None else None
            if end is None or not start < end:
                end = start + dt.timedelta(hours=1)
        ev = {"kind": "event", "title": name if name and localmodel.grounded(name, said) else title or "From the inbox",
              "start": start, "end": end, "allDay": t is None, "location": place if place and localmodel.grounded(place, said) else None,
              "notes": None, "travellers": []}
        ev["uid"] = _uid("read", ev["title"], start.isoformat())
        if not any(x["uid"] == ev["uid"] or (x["start"], x["end"]) == (start, end) for x in out):
            out.append(ev)
    return sorted(out, key=lambda e: (e["start"].isoformat()[:10], e["start"].isoformat()))[:MAX_EVENTS]


def summary(found: list) -> list:
    """What the Inbox page shows of them: [{title, start, end, allDay}], the times as the place's own clock shows them."""
    return [{"title": e["title"], "allDay": e["allDay"],
             "start": e["start"].replace(tzinfo=None).isoformat(timespec="minutes") if not e["allDay"] else e["start"].isoformat(),
             "end": e["end"].replace(tzinfo=None).isoformat(timespec="minutes") if not e["allDay"] else (e["end"] - dt.timedelta(days=1)).isoformat()}
            for e in found]


def label(found: list) -> str:
    if not found:
        return "the event"
    more = len(found) - 1
    return found[0]["title"][:80] + (f" and {more} more" if more else "")


# ------------------------------------------------------------------ as a calendar file

def _esc(s: str) -> str:
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _line(s: str) -> str:
    """One content line, folded at 75 octets as calendar files are."""
    raw, out = s.encode(), []
    while len(raw) > 75:
        cut = 75 if not out else 74
        while cut and (raw[cut] & 0xC0) == 0x80:  # not inside a character
            cut -= 1
        out.append(raw[:cut])
        raw = raw[cut:]
    out.append(raw)
    return "\r\n ".join(p.decode() for p in out)


def _when(name: str, d) -> str:
    if not isinstance(d, dt.datetime):
        return f"{name};VALUE=DATE:{d:%Y%m%d}"
    zone = getattr(d.tzinfo, "key", None)
    return f"{name};TZID={zone}:{d:%Y%m%dT%H%M%S}" if zone else f"{name}:{d:%Y%m%dT%H%M%S}"


def ics(found: list, tags: dict | None = None) -> str:
    """The events as one calendar file. tags: {a traveller's name: the family member's name the event is tagged with}."""
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//iothing.net//ioStart inbox//EN"]
    for e in found:
        out += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"DTSTAMP:{now}", _when("DTSTART", e["start"]), _when("DTEND", e["end"]),
                _line("SUMMARY:" + _esc(e["title"]))]
        if e.get("location"):
            out.append(_line("LOCATION:" + _esc(e["location"])))
        if e.get("notes"):
            out.append(_line("DESCRIPTION:" + _esc(e["notes"])))
        who = [t for t in dict.fromkeys((tags or {}).get(n) for n in e.get("travellers") or []) if t]
        if who:
            out.append(_line("CATEGORIES:" + ",".join(_esc(w) for w in who)))
        out.append("END:VEVENT")
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


def family_of(names: list, members: list) -> dict:
    """{a traveller's name: a family member's display name}, for the travellers who are plainly one of the family: the
    only member whose first name is in the traveller's given names ("Hsiujucarissa Yu": Carissa) and, when the member
    has one that the ticket has too, with the same last name."""
    out = {}
    for n in names:
        words = n.lower().split()
        given, last = "".join(words[:-1]) or words[0], words[-1]
        hits = []
        for m in members:
            w = str(m.get("displayName") or "").lower().split()
            if w and len(w[0]) >= 3 and w[0] in given:
                hits.append((0 if w[-1] == last else 1, m["displayName"]))
        best = [h for h in hits if h[0] == min(x[0] for x in hits)]
        if len(best) == 1:
            out[n] = best[0][1]
    return out
