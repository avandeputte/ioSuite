"""The month board: a TRMNL screen of this server alone, made for a large colour panel hung upright (the Inky
Impression 13.3 or the reTerminal E1004 on its side): the month's calendar on top, a large weather card under it,
and today's tasks and the feeds' headlines at the foot, the way a family's wall calendar with notes under it looks.

    +----------------------------------+
    | DECEMBER 2026      updated 6:10  |
    | MON TUE WED THU FRI SAT SUN      |
    | each day with its events,        |
    | today in red                     |
    +----------------------------------+
    | NOW  | wind humidity uv sun air  |
    | 38°  | the next 12 hours, curve  |
    |      | the coming days           |
    +----------------+-----------------+
    | Today          | Headlines       |
    +----------------+-----------------+

Any card that is not there (no weather set up, no ioTask, no feed on the start page) gives its room to the others,
and the calendar takes what is left. Nothing of ioMoney's: a wall is read by guests too.

It is drawn here in Pillow, straight in the panel's inks (white, black, red, green, blue, yellow; draw.PALETTE),
rather than as TRMNL markup: a month's grid of small cells, a weather curve and rounded cards are more than the
framework's classes lay out. Every colour is one ink, solid, with no dithered tints or grays (they read as grain on a
Spectra panel): colour comes from blocks of ink (the weekday band, the weather's "now", the card headers, the
all-day events, today's date) and from inks that mean something (an event's calendar, a temperature's warmth, rain
blue, what is late red). On a panel of grays the inks become black (yellow, white).

Two halves: data() reads the person's suite (as the device's owner, with their TRMNL app password, like every
screen), draw() lays it out for any size, standing or lying (made for 1200 x 1600; at least 1000 pixels the long way).
"""
import base64
import datetime as dt
import functools
import os
import re

from PIL import Image, ImageDraw

from iostart import trmnl, wall, weather
from iostart.trmnl import draw as trmnldraw

KEY = "board"
NAME = "Month board"
ABOUT = "The month's calendar on top, a large weather card, today's tasks and headlines below (a large screen)"
MIN_SIDE = 1000  # pixels the long way: on a smaller screen its cells would hold no words

WHITE, BLACK, RED, GREEN, BLUE, YELLOW = range(6)  # places in draw.PALETTE
INK = {"red": RED, "green": GREEN, "blue": BLUE, "yellow": YELLOW, "black": BLACK, "white": WHITE}
GRAYS_OF = {1: (255, 0, 0, 0, 0, 255), 2: (255, 0, 85, 85, 85, 170), 4: (255, 0, 85, 102, 68, 204)}  # the inks on a panel of grays


# ------------------------------------------------------------------ the data

def _days(who, tz: str, first: dt.date, count: int, h24: bool = False) -> dict | None:
    """{YYYY-MM-DD: [{title, ink, allDay, time, place, who: [{initial, ink}]}]}, the family's events from `first` on:
    those of the shared calendars (as the wall display shows them, less the calendars it leaves out), never those of
    the person's own calendars (a doctor's appointment, a medicine), however the board's owner may see them. None
    when ioCalendar does not answer."""
    from iostart import layout, widgets
    try:
        zone = trmnl.zone(tz)
        got = widgets.fetch(who, "iocalendar", "/api/suite/tile", {"tz": str(zone), "kind": f"days:{first.isoformat()}:{min(45, count)}"})
    except Exception:  # noqa: BLE001  widgets.Unavailable, or the app not there: the board shows the month without events
        return None
    lay = layout.get(who.state.user["id"]) or {}
    out = {}
    for d in got.get("days") or []:
        items = [wall._event(o, zone) for o in wall._shown([o for o in d.get("items") or [] if not o.get("own")], lay)]
        if not items:
            continue
        items.sort(key=lambda o: (0 if o.get("allDay") or o.get("s") is None else 1, o.get("s") or 0))
        out[str(d.get("date"))[:10]] = [{"title": str(o.get("title") or "(no title)")[:80], "ink": trmnl.ink(o.get("color")),
                                         "allDay": bool(o.get("allDay")), "place": str(o.get("place") or "")[:50],
                                         "time": "" if o.get("allDay") or o.get("s") is None else trmnl.clock(dt.datetime.fromtimestamp(o["s"], zone), h24),
                                         "who": [{"initial": (w["name"].strip()[:1] or "?").upper(), "ink": trmnl.ink(w.get("color")) or "black"}
                                                 for w in o.get("who") or []][:4]}
                                        for o in items]
    return out


def _hm(v, z, h24: bool) -> str:
    try:
        t = dt.datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return ""
    return trmnl.clock(t.astimezone(z) if t.tzinfo else t, h24)


def _hour(t: dt.datetime, h24: bool) -> str:
    """An hour as the weather's row has room for: 7 AM, 12 PM; 07, 19."""
    return f"{t.hour:02d}" if h24 else f"{t.hour % 12 or 12} {'AM' if t.hour < 12 else 'PM'}"


def _weather(user, z, now, h24) -> dict | None:
    """The start page's weather, all of it a card can show: now (temperature, what it is like, feels like, wind,
    humidity, UV, sunrise and sunset, air quality), the next twelve hours, five days (temperatures as numbers, for
    the bars), the forecast's headline and a warning in force. None when the weather is not set up or not answering."""
    units = wall.units_of(user)
    imperial = units == "imperial"
    w = wall._weather(z, units)
    if w is None:
        return None
    try:
        cur = weather.current()
    except weather.WeatherError:
        cur = {}
    c, u = cur.get("current") or {}, units if units in ("metric", "imperial") else "metric"
    feels, wind = (c.get("feels") or {}).get(u), (c.get("wind") or {}).get(u)
    fdays = (cur.get("forecast") or {}).get("days") or []
    first = next((d for d in fdays if d.get("date") == now.date().isoformat()), fdays[0] if fdays else {})
    air = first.get("air") or {}
    pollen = max(first.get("pollen") or [], key=lambda p: p.get("level") or 0, default=None)
    warn = next(iter(((cur.get("warnings") or {}).get("items") or [])), None)
    hours = []
    for h in (w.get("hours") or [])[:12]:
        if h.get("temp") is None:
            continue
        hours.append({"time": _hour(dt.datetime.fromtimestamp(h["t"], z), h24), "temp": h["temp"], "icon": trmnl._glyph(h.get("icon")),
                      "rain": h.get("rain") or 0})
    days = []
    for d in w.get("days") or []:
        try:
            day = dt.date.fromisoformat(str(d.get("date")))
        except ValueError:
            continue
        if day < now.date() or d.get("max") is None or d.get("min") is None:
            continue
        days.append({"day": "Today" if day == now.date() else day.strftime("%a"), "icon": trmnl._glyph(d.get("icon")), "text": (d.get("text") or "")[:40],
                     "hi": d["max"], "lo": d["min"], "rain": d.get("rain") or 0})
    today = days[0] if days and days[0]["day"] == "Today" else None
    r = w.get("rain") or {}
    note = ""
    if r.get("from"):
        note = f"{r.get('what') or 'Rain'} from {trmnl.clock(dt.datetime.fromtimestamp(r['from'], z), h24)}"
    elif r and "until" in r:
        note = f"{r.get('what') or 'Rain'} until {trmnl.clock(dt.datetime.fromtimestamp(r['until'], z), h24)}" if r.get("until") else f"{r.get('what') or 'Rain'} all afternoon"
    return {"place": trmnl.short_place(w.get("place")), "temp": w.get("temp"), "text": w.get("text") or "", "icon": trmnl._glyph(w.get("icon")),
            "warmth": trmnl.warmth(w.get("temp"), imperial),
            "hi": today["hi"] if today else None, "lo": today["lo"] if today else None,
            "feels": round(feels) if feels is not None else None,
            "wind": f"{round(wind)} {'mph' if imperial else 'km/h'}" if wind is not None else "",
            "humidity": f"{round(c['humidity'])}%" if c.get("humidity") is not None else "",
            "uv": round(c["uv"]) if c.get("uv") is not None else None,
            "sunrise": _hm(first.get("sunrise"), z, h24), "sunset": _hm(first.get("sunset"), z, h24),
            "air": str(air.get("category") or ""), "air_level": air.get("level") or 0,
            "pollen": f"{pollen['name']} {str(pollen.get('category') or '').lower()}".strip() if pollen and (pollen.get("level") or 0) >= 3 else "",
            "note": note, "headline": str((cur.get("forecast") or {}).get("headline") or "")[:160],
            "warning": str(warn.get("event") or "")[:60] if warn else "",
            "hours": hours, "days": days[:5], "imperial": imperial}


def _headlines(user) -> list | None:
    """The start page's headlines card: [{title, feed}], the newest unread, or None when no feed is on it."""
    from iostart import news
    try:
        got = news.card(user["id"], 8)
    except Exception:  # noqa: BLE001
        return None
    items = [{"title": " ".join(str(x.get("title") or "").split())[:160], "feed": str(x.get("feed") or "")[:40]} for x in got.get("items") or []]
    return items or None


def _tasks(who, tz: str, z, now, h24) -> dict | None:
    """{items: [{title, when, late, ink}], overdue, birthdays: [line]}: today's tasks and the week's birthdays."""
    t = trmnl._ask(who, "iotask", tz=tz, n=10)
    b = trmnl._ask(who, "iocontact", tz=tz)
    if t is None and b is None:
        return None
    today = now.date()
    births = []
    for x in (b or {}).get("items") or []:
        if x.get("in") is None or not 0 <= x["in"] <= 6:
            continue
        born = (x.get("label") or "birthday") == "birthday"
        what = (f"turns {x['turns']}" if born else f"{x['turns']} years") if x.get("turns") else ("birthday" if born else str(x.get("label")))
        births.append({"text": f"{x.get('name')} {what}", "when": trmnl.day_name(today + dt.timedelta(days=x["in"]), today)})
    return {"items": trmnl._tasks((t or {}).get("today"), z, h24), "overdue": (t or {}).get("overdue") or 0,
            "more": (t or {}).get("more") or 0, "birthdays": births[:3], "tasks": t is not None}


def data(who, tz: str = "", h24: bool = False, now: dt.datetime | None = None) -> dict:
    """What the board shows, as the person `who` (trmnl.push.asker) may see it: the month from its first Monday,
    and each card's data (None when it is not there)."""
    z = trmnl.zone(tz)
    now = (now or dt.datetime.now(z)).astimezone(z)
    today = now.date()
    first = today.replace(day=1)
    start = first - dt.timedelta(days=first.weekday())  # the week starts on Monday
    last = (first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)) - dt.timedelta(days=1)
    weeks = ((last - start).days // 7) + 1
    count = max(weeks * 7, (today - start).days + 7)  # the month's grid, and the week ahead when it runs into the next month
    user = who.state.user
    out = {"month": now.strftime("%B"), "year": now.year, "month_n": now.month, "today": today.isoformat(), "start": start.isoformat(), "weeks": weeks,
           "updated": trmnl.clock(now, h24), "days": _days(who, str(z), start, count, h24)}
    try:
        out["weather"] = _weather(user, z, now, h24)
    except Exception:  # noqa: BLE001  the rest of the board without it
        out["weather"] = None
    out["tasks"] = _tasks(who, str(z), z, now, h24)
    out["headlines"] = _headlines(user)
    return out


# ------------------------------------------------------------------ drawing

@functools.lru_cache(maxsize=1)
def _wx() -> tuple:
    """The weather's glyphs in inks (the start page's, as the markup has them: common.liquid's wx_all_ink), as SVG data: addresses."""
    text = open(os.path.join(trmnl.MARKUP_DIR, "common.liquid"), encoding="utf-8").read()
    m = re.search(r"capture wx_all_ink -%}(.*?){%- endcapture", text, re.S)
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
    return tuple("data:image/svg+xml;base64," + base64.b64encode((head + g + "</svg>").encode()).decode() for g in m.group(1).split("|"))


def _font(size: float, weight: int = 500):
    return trmnldraw._font("Inter", max(8, round(size)), weight, min(32, size))


class Canvas:
    """A picture in the panel's inks (a P image of draw.PALETTE): shapes and text, each in one ink, with no soft edges
    (an edge of a letter is ink or paper, never a colour between). Lengths are in the 1200 x 1600 it was laid out
    for (times k)."""

    def __init__(self, w: int, h: int, k: float):
        self.img = Image.new("P", (w, h), WHITE)
        self.img.putpalette([c for rgb in trmnldraw.PALETTE for c in rgb])
        self.d = ImageDraw.Draw(self.img)
        self.k = k

    def px(self, v: float) -> int:
        return max(1, round(v * self.k))

    def box(self, xy, ink: int, r: float = 0, line: bool = False, width: float = 0, corners=None) -> None:
        """A rectangle, xy in layout units: filled, or its outline `width` thick; rounded by r."""
        x0, y0, x1, y1 = (round(v * self.k) for v in xy)
        kw = {"fill": None if line else ink, "outline": ink if line else None, "width": self.px(width) if line else 0}
        if r:
            self.d.rounded_rectangle((x0, y0, x1, y1), radius=self.px(r), corners=corners, **kw)
        else:
            self.d.rectangle((x0, y0, x1, y1), **kw)

    def mask(self, m: Image.Image, at, ink: int, cut: int = 112) -> None:
        """A soft mask (L) laid down as ink where it is darker than `cut`, at (x, y) in pixels."""
        self.img.paste(ink, (round(at[0]), round(at[1])), m.point(lambda v: 255 if v >= cut else 0))

    def text(self, x: float, y: float, s: str, size: float, weight: int = 500, ink: int = BLACK, w: float = 0, anchor: str = "la",
             spacing: float = 0) -> float:
        """Text at x, y (as `anchor` says: PIL's anchors), cut short with an ellipsis to fit w. Returns its width."""
        f = _font(size * self.k, weight)
        s = fit(s, f, w * self.k if w else 0, spacing * self.k)
        if not s:
            return 0
        if not spacing:
            self._glyphs(x * self.k, y * self.k, s, f, ink, anchor)
            return f.getlength(s) / self.k
        # letter-spaced (the small capitals of a title): each letter where the font would set it (its kerning kept), and a little more
        at = [f.getlength(s[:i]) + spacing * self.k * i for i in range(len(s))]
        adv = f.getlength(s) + spacing * self.k * (len(s) - 1)
        x0 = x * self.k - (adv if anchor[0] == "r" else adv / 2 if anchor[0] == "m" else 0)
        for ch, a in zip(s, at):
            self._glyphs(x0 + a, y * self.k, ch, f, ink, "l" + anchor[1])
        return adv / self.k

    def _glyphs(self, x, y, s, f, ink, anchor):
        left, top, right, bottom = f.getbbox(s, anchor=anchor)
        if right <= left or bottom <= top:
            return
        m = Image.new("L", (right - left + 2, bottom - top + 2), 0)
        ImageDraw.Draw(m).text((1 - left, 1 - top), s, font=f, fill=255, anchor=anchor)
        self.mask(m, (round(x) + left - 1, round(y) + top - 1), ink)

    def soft(self, xy, draw_fn, ink: int) -> None:
        """A shape drawn four times as large and brought down (round edges and slanted lines that stay smooth):
        draw_fn(ImageDraw, scale from layout units to the large mask's pixels, (x0, y0) of the box in layout units)."""
        x0, y0, x1, y1 = (round(v * self.k) for v in xy)
        s = 4
        m = Image.new("L", (max(1, x1 - x0) * s, max(1, y1 - y0) * s), 0)
        draw_fn(ImageDraw.Draw(m), self.k * s, (x0 / self.k, y0 / self.k))
        self.mask(m.resize((max(1, x1 - x0), max(1, y1 - y0)), Image.BOX), (x0, y0), ink, cut=128)

    def glyph(self, i: int, x: float, y: float, size: float) -> None:
        """Weather glyph i (trmnl.WX) at x, y, size x size (layout units)."""
        src = _wx()[i % len(_wx())]
        s = round(size * self.k)
        for tone, m in trmnldraw.glyph_inks(src, s, s):
            self.mask(m, (x * self.k, y * self.k), INK.get(tone, BLACK), cut=128)


def fit(s: str, f, w: float, spacing: float = 0) -> str:
    """s, or as much of it as fits w pixels with an ellipsis."""
    s = str(s or "")
    if not w:
        return s
    length = lambda t: f.getlength(t) + spacing * max(0, len(t) - 1)  # noqa: E731
    if length(s) <= w:
        return s
    while s and length(s.rstrip() + "…") > w:
        s = s[:-1]
    return s.rstrip(" ,·-") + "…" if s else ""


def wrap(s: str, f, w: float, lines: int) -> list:
    """s in at most `lines` lines of w pixels, the last cut short with an ellipsis."""
    words, out = str(s or "").split(), []
    while words and len(out) < lines:
        line = words.pop(0)
        while words and f.getlength(line + " " + words[0]) <= w:
            line += " " + words.pop(0)
        out.append(line)
    if words and out:
        out[-1] = fit(out[-1] + " " + " ".join(words), f, w)
    return [fit(x, f, w) for x in out]


def draw(d: dict, width: int, height: int, bits=1) -> Image.Image:
    """The board at width x height: standing (the calendar on top, the weather under it, today's tasks and the
    headlines side by side at the foot) or lying (the calendar on the left, the cards in a column on the right).
    bits: "color" for a panel of inks (a P image of draw.PALETTE), else the grays of a panel of 1, 2 or 4 bits (L)."""
    upright = height >= width
    k = (width if upright else height) / 1200
    c = Canvas(width, height, k)
    W, H = width / k, height / k  # the picture in layout units
    m, gap = 12, 12  # edge to edge: the panel's own frame is the border
    side = [x for x in ("tasks", "headlines") if d.get(x)]
    week = d.get("days") is not None
    wx = bool(d.get("weather"))
    boxes = []
    if upright:
        y = H - m
        if week or side:  # the foot: the week ahead on the left, today's tasks over the headlines on the right
            fh = 388
            if week and side:
                ww = (W - 2 * m - gap) * 0.54
                boxes.append(("week", (m, y - fh, m + ww, y)))
                rx = m + ww + gap
            else:
                rx = m
            if side:
                each = (fh - gap * (len(side) - 1)) / len(side)
                boxes += [(key, (rx, y - fh + i * (each + gap), W - m, y - fh + i * (each + gap) + each)) for i, key in enumerate(side)]
            elif week:
                boxes.append(("week", (m, y - fh, W - m, y)))
            y -= fh + gap
        if wx:
            boxes.append(("weather", (m, y - 392, W - m, y)))
            y -= 392 + gap
        cal = (m + 14, m + 8, W - m - 14, y - 4)
    else:  # lying: the weather across the foot, the week ahead, today's tasks and the headlines in a column right of the calendar
        y = H - m
        if wx:
            boxes.append(("weather", (m, y - 392, W - m, y)))
            y -= 392 + gap
        col = (["week"] if week else []) + side
        sw = 560 if col else -gap
        cal = (m + 14, m + 8, W - m - sw - gap, y - 4)
        x0, top = W - m - sw, m
        weights = {"week": 2, "tasks": 1, "headlines": 1}
        room = y - top - gap * (len(col) - 1)
        for key in col:
            h = room * weights[key] / sum(weights[x] for x in col)
            boxes.append((key, (x0, top, W - m, top + h)))
            top += h + gap
    _calendar(c, d, cal)
    for key, box in boxes:
        CARD[key](c, d, box)
    img = c.img
    if bits != "color":
        lut = GRAYS_OF.get(bits, GRAYS_OF[1])
        img = Image.frombytes("L", img.size, img.tobytes()).point(list(lut) + [255] * (256 - len(lut)))
    return img


def _header(c: Canvas, box, s: str, ink: int, text_ink: int = WHITE, right: str = "") -> float:
    """A card's header: a band of its ink across its top, its title in letter-spaced capitals. Returns the band's foot."""
    x0, y0, x1, _ = box
    c.box((x0, y0, x1, y0 + 46), ink, r=16, corners=(True, True, False, False))
    c.text(x0 + 22, y0 + 23, s.upper(), 19, 750, text_ink, anchor="lm", w=(x1 - x0) * 0.6, spacing=1.8)
    if right:
        c.text(x1 - 22, y0 + 23, right.upper(), 17, 700, text_ink, anchor="rm", w=(x1 - x0) * 0.38, spacing=1.4)
    return y0 + 46


# ---- the calendar

def _calendar(c: Canvas, d: dict, box) -> None:
    x0, y0, x1, y1 = box
    w = x1 - x0
    # the heading: the month in black, its year in red (as a printed wall calendar)
    mw = c.text(x0, y0, d["month"].upper(), 66, 820)
    c.text(x0 + mw + 18, y0, str(d["year"]), 66, 300, RED)
    c.text(x1, y0 + 24, f"Updated {d['updated']}", 18, 520, BLACK, anchor="ra")
    if d.get("days") is None:
        c.text(x1, y0 + 50, "ioCalendar does not answer", 18, 650, RED, anchor="ra")
    gap = 6
    cw = (w - 6 * gap) / 7
    band = y0 + 88
    c.box((x0, band, x1, band + 40), BLUE, r=12)  # the days of the week on a band of blue, the weekend's in yellow
    for i, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
        c.text(x0 + i * (cw + gap) + cw / 2, band + 20, name.upper(), 19, 750, YELLOW if i >= 5 else WHITE, anchor="mm", spacing=2)
    top = band + 48
    weeks = d["weeks"]
    rh = (y1 - top - (weeks - 1) * gap) / weeks
    start = dt.date.fromisoformat(d["start"])
    today = dt.date.fromisoformat(d["today"])
    days = d.get("days") or {}
    for wk in range(1, weeks):  # a thin rule between the weeks
        ry = top + wk * (rh + gap) - gap / 2
        c.box((x0, ry - 0.75, x1, ry + 0.75), BLACK)
    for i in range(weeks * 7):
        day = start + dt.timedelta(days=i)
        cx, cy = x0 + (i % 7) * (cw + gap), top + (i // 7) * (rh + gap)
        inside = day.month == d["month_n"]
        weekend = i % 7 >= 5
        if day == today:
            c.box((cx, cy + 2, cx + cw, cy + rh - 2), RED, r=10, line=True, width=3.5)
            c.box((cx + 6, cy + 5, cx + 50, cy + 39), RED, r=8)
            c.text(cx + 28, cy + 22, str(day.day), 26, 800, WHITE, anchor="mm")
        elif inside:
            c.text(cx + 10, cy + 22, str(day.day), 26, 780, RED if weekend else BLACK, anchor="lm")
        else:  # the next month's or the last one's: lighter and smaller, no gray
            c.text(cx + 10, cy + 22, str(day.day), 21, 300, BLACK, anchor="lm")
        evs = days.get(day.isoformat()) or []
        _cell_events(c, evs, cx, cy + 42, cw, cy + rh - 2, inside)
        if len(evs) > _fits(evs, rh - 44):  # how many more there are, beside the date (the week ahead has them whole)
            c.text(cx + cw - 9, cy + 22, f"+{len(evs) - _fits(evs, rh - 44)}", 18, 750, BLUE, anchor="rm")


CELL_FIRST, CELL_MORE = 24, 20.5  # an event's first line in a day's cell, and each line its title wraps onto
CELL_SIZE = 18


def _fits(evs: list, room: float) -> int:
    """How many of a day's events have a line of their own in `room`."""
    return min(len(evs), max(0, int(room // CELL_FIRST)))


def _cell_events(c: Canvas, evs: list, cx, top, cw, bottom, inside: bool) -> None:
    """A day's events in its cell: as many as have a line, and with room left over, the titles cut short wrap onto a
    second line (a third when there is still room), the earliest first."""
    n = _fits(evs, bottom - top)
    shown = evs[:n]
    tw = cw - 21
    lines = []
    for e in shown:
        f = _font(CELL_SIZE * c.k, 650 if e["allDay"] else 560 if inside else 380)
        lines.append((f, wrap(e["title"], f, (tw - (4 if e["allDay"] else 0)) * c.k, 3)))
    used = [1] * len(shown)
    spare = (bottom - top) - n * CELL_FIRST
    for want in (2, 3):
        for i, (f, ln) in enumerate(lines):
            if len(ln) >= want and used[i] == want - 1 and spare >= CELL_MORE:
                used[i] += 1
                spare -= CELL_MORE
    ey = top
    for e, (f, ln), k in zip(shown, lines, used):
        ink = INK.get(e["ink"], BLACK)
        text = ln[:k] if k == len(ln) else ln[:k - 1] + [fit(" ".join(ln[k - 1:]), f, (tw - (4 if e["allDay"] else 0)) * c.k)]
        h = CELL_FIRST + (k - 1) * CELL_MORE
        if e["allDay"]:  # an all-day event: a bar of its ink, the words on it
            c.box((cx + 5, ey, cx + cw - 5, ey + h - 3), ink, r=5)
        else:  # a bar of its calendar's ink to the left
            c.box((cx + 6, ey + 1, cx + 10, ey + h - 5), ink)
        tx = cx + (12 if e["allDay"] else 16)
        for m, t in enumerate(text):
            c.text(tx, ey + 10.5 + m * CELL_MORE, t, CELL_SIZE, 650 if e["allDay"] else 560 if inside else 380,
                   (BLACK if ink == YELLOW else WHITE) if e["allDay"] else BLACK, anchor="lm")
        ey += h


# ---- the weather

def _deg(v) -> str:
    return "" if v is None else f"{v}°"


def _warm(v, imperial: bool) -> int:
    """A temperature's ink: blue when cold, red when warm, black between (trmnl.warmth)."""
    return INK.get(trmnl.warmth(v, imperial), BLACK)


def _weather_card(c: Canvas, d: dict, box) -> None:
    w = d["weather"]
    x0, y0, x1, y1 = box
    imp = w.get("imperial")
    c.box(box, BLUE, r=18, line=True, width=3.5)
    # now: a block of blue, the temperature in white, the place and feels like in yellow
    nw = 330 if x1 - x0 > 900 else (x1 - x0) * 0.4
    c.box((x0, y0, x0 + nw, y1), BLUE, r=18, corners=(True, False, False, True))
    px = x0 + 26
    c.text(px, y0 + 24, (w.get("place") or "Weather").upper(), 18, 750, YELLOW, w=nw - 52, spacing=1.6)
    c.glyph(w.get("icon", 2), px - 6, y0 + 52, 104)
    c.text(px + 106, y0 + 104, _deg(w.get("temp")), 96, 600, WHITE, anchor="lm")
    c.text(px, y0 + 172, w.get("text") or "", 27, 700, WHITE, w=nw - 52)
    hl = "   ".join(x for x in (f"H {_deg(w['hi'])}" if w.get("hi") is not None else "", f"L {_deg(w['lo'])}" if w.get("lo") is not None else "") if x)
    c.text(px, y0 + 210, hl, 24, 600, WHITE, w=nw - 52)
    if w.get("feels") is not None:
        c.text(px, y0 + 244, f"Feels like {_deg(w['feels'])}", 22, 650, YELLOW, w=nw - 52)
    # what to know today: a warning in force (red), rain or snow coming, the forecast's headline
    say = [(w["warning"], RED)] if w.get("warning") else []
    say += [(w["note"], YELLOW)] if w.get("note") else []
    ly = y0 + 290
    if say:
        for s, ink in say[:2]:
            f = _font(20 * c.k, 750)
            tw = min(f.getlength(s) / c.k, nw - 52 - 24)
            c.box((px, ly, px + tw + 24, ly + 34), ink, r=17)
            c.text(px + 12, ly + 17, s, 20, 750, WHITE if ink == RED else BLACK, anchor="lm", w=nw - 52 - 24)
            ly += 44
    if w.get("headline") and ly < y1 - 60:
        f = _font(20 * c.k, 560)
        for ln in wrap(w["headline"], f, (nw - 52) * c.k, max(1, int((y1 - 24 - ly) // 27))):
            c.text(px, ly + 2, ln, 20, 560, WHITE)
            ly += 27
    # the right: the facts of now, the next hours as a curve, the coming days
    rx0, rx1 = x0 + nw + 28, x1 - 26
    facts = [("Wind", w.get("wind"), BLACK), ("Humidity", w.get("humidity"), BLACK),
             ("UV index", "" if w.get("uv") is None else f"{w['uv']} {_uv_word(w['uv'])}", RED if (w.get("uv") or 0) >= 6 else BLACK),
             ("Sunrise", w.get("sunrise"), BLACK), ("Sunset", w.get("sunset"), BLACK),
             ("Air", w.get("air"), RED if (w.get("air_level") or 0) >= 3 else GREEN if w.get("air") else BLACK),
             ("Pollen", w.get("pollen"), RED)]
    facts = [f for f in facts if f[1]][:6]
    if facts:
        fw = (rx1 - rx0) / len(facts)
        for i, (label, v, ink) in enumerate(facts):
            fx = rx0 + i * fw
            c.text(fx, y0 + 24, label.upper(), 15, 750, BLUE, w=fw - 8, spacing=1.2)
            c.text(fx, y0 + 46, v, 23, 700, ink, w=fw - 8)
        c.box((rx0, y0 + 88, rx1, y0 + 89.5), BLUE)
    hours = w.get("hours") or []
    top = y0 + 104
    if hours:
        _hours(c, hours, rx0, top, rx1, top + 152, imp)
    days = w.get("days") or []
    if days:
        c.box((rx0, top + 164, rx1, top + 165.5), BLUE)
        _days_row(c, days, rx0, top + 176, rx1, y1 - 12, imp)


def _uv_word(v) -> str:
    return "low" if v <= 2 else "moderate" if v <= 5 else "high" if v <= 7 else "very high" if v <= 10 else "extreme"


def _hours(c: Canvas, hours: list, x0, y0, x1, y1, imp) -> None:
    """The next hours: each one's time and glyph, its temperature on a curve (red), the chance of rain under it in blue."""
    n = len(hours)
    cw = (x1 - x0) / n
    temps = [h["temp"] for h in hours]
    hi, lo = max(temps), min(temps)
    cy0, cy1 = y0 + 94, y0 + 116  # the curve's band
    ys = [cy0 + (cy1 - cy0) * ((hi - t) / (hi - lo) if hi > lo else 0.5) for t in temps]
    xs = [x0 + cw * i + cw / 2 for i in range(n)]
    for i, h in enumerate(hours):
        c.text(xs[i], y0 + 2, h["time"], 16, 650, BLACK, anchor="ma")
        c.glyph(h["icon"], xs[i] - 17, y0 + 22, 34)
    def curve(dr, s, at):  # noqa: E306
        pts = [((x - at[0]) * s, (y - at[1]) * s) for x, y in zip(xs, ys)]
        dr.line(pts, fill=255, width=round(3.2 * s), joint="curve")
        for x, y in pts:
            dr.ellipse((x - 6 * s, y - 6 * s, x + 6 * s, y + 6 * s), fill=255)
    c.soft((x0, cy0 - 10, x1, cy1 + 10), curve, RED)
    for i, h in enumerate(hours):
        c.text(xs[i], ys[i] - 12, _deg(h["temp"]), 19, 700, _warm(h["temp"], imp) if _warm(h["temp"], imp) != RED else BLACK, anchor="md")
        if h["rain"] >= 20:  # the chance of rain: a blue bar as tall as it is likely, and its number
            bh = 22 * h["rain"] / 100
            c.box((xs[i] - 11, y1 - bh, xs[i] + 11, y1), BLUE, r=3)
            c.text(xs[i], y1 - bh - 3, f"{h['rain']}%", 14, 700, BLUE, anchor="md")


def _days_row(c: Canvas, days: list, x0, y0, x1, y1, imp) -> None:
    """The coming days, each a column: its name and its chance of rain, its glyph, its high over its low, and what
    it will be like in words (blue when rain is likely)."""
    n = len(days)
    cw = (x1 - x0) / n
    for i, x in enumerate(days):
        cx = x0 + i * cw
        c.text(cx + 4, y0, x["day"].upper(), 17, 780, RED if x["day"] == "Today" else BLACK, spacing=1.4)
        if x.get("rain", 0) >= 30:  # its chance of rain, beside its name
            c.text(cx + cw - 16, y0, f"{x['rain']}%", 16, 750, BLUE, anchor="ra")
        c.glyph(x["icon"], cx, y0 + 24, 46)
        c.text(cx + 54, y0 + 25, _deg(x["hi"]), 23, 750, BLACK)
        c.text(cx + 54, y0 + 51, _deg(x["lo"]), 20, 450, BLACK)
        if x.get("text") and y0 + 84 <= y1:  # what the day will be like, in words
            f = _font(17 * c.k, 600)
            for n, ln in enumerate(wrap(x["text"], f, (cw - 14) * c.k, 1 if y0 + 108 > y1 else 2)):
                c.text(cx + 4, y0 + 78 + n * 21, ln, 17, 600, BLUE if x.get("rain", 0) >= 50 else BLACK)


# ---- the foot

def _tasks_card(c: Canvas, d: dict, box) -> None:
    """Today's tasks (the late ones in red) and the week's birthdays."""
    t = d["tasks"]
    x0, y0, x1, y1 = box
    c.box(box, RED, r=18, line=True, width=3.5)
    y = _header(c, box, "Today", RED, right=f"{t['overdue']} late" if t.get("overdue") else "") + 16
    ix0, ix1 = x0 + 22, x1 - 22
    line = 33
    rows = list(t["items"])
    if not rows and t.get("tasks"):
        c.text(ix0, y + 2, "Nothing due today", 22, 600, GREEN)
        y += line
    births = t.get("birthdays") or []
    for it in rows:
        if y + line > y1 - 12 - len(births) * line:
            break
        ink = RED if it["late"] else INK.get(it.get("ink") or "", BLACK)
        c.box((ix0, y + 5, ix0 + 19, y + 24), ink, r=4, line=True, width=3)
        when = it.get("when") or ""
        ww = c.text(ix1, y + 2, when, 20, 750, RED if it["late"] else BLUE, anchor="ra") if when else 0
        c.text(ix0 + 32, y + 2, it["title"], 22, 580, BLACK, w=ix1 - ix0 - 32 - ww - 10)
        y += line
    for b in births:
        if y + line > y1 - 8:
            break
        c.box((ix0 - 2, y + 2, ix0 + 21, y + 28), YELLOW, r=6)
        c.text(ix0 + 9.5, y + 15, "★", 17, 700, RED, anchor="mm")
        ww = c.text(ix1, y + 2, b["when"], 20, 750, RED, anchor="ra")
        c.text(ix0 + 32, y + 2, b["text"], 22, 650, BLACK, w=ix1 - ix0 - 32 - ww - 10)
        y += line


def _headlines_card(c: Canvas, d: dict, box) -> None:
    """The feeds' newest headlines, white on a black card, each feed's name in yellow."""
    x0, y0, x1, y1 = box
    c.box(box, BLACK, r=18)
    c.text(x0 + 22, y0 + 28, "HEADLINES", 19, 750, YELLOW, anchor="lm", spacing=1.8)
    y = y0 + 56
    f = _font(22 * c.k, 620)
    for it in d["headlines"]:
        lines = wrap(it["title"], f, (x1 - x0 - 62) * c.k, 2)
        if y + len(lines) * 28 + 22 > y1 - 6:
            lines = wrap(it["title"], f, (x1 - x0 - 62) * c.k, 1)  # the last that fits, on one line
            if y + 28 + 22 > y1 - 6:
                break
        c.box((x0 + 22, y + 6, x0 + 30, y + 14), RED)
        for ln in lines:
            c.text(x0 + 40, y, ln, 22, 620, WHITE)
            y += 28
        if it["feed"]:
            c.text(x0 + 40, y, it["feed"].upper(), 14, 750, YELLOW, w=x1 - x0 - 62, spacing=1.3)
        y += 28


def _week_card(c: Canvas, d: dict, box) -> None:
    """The coming seven days, today first: each day's events with their time and whole title (the calendar's cells
    cut them short), a day's name on a band of green."""
    x0, y0, x1, y1 = box
    c.box(box, GREEN, r=18, line=True, width=3.5)
    y = _header(c, box, "The week ahead", GREEN) + 12
    ix0, ix1 = x0 + 20, x1 - 20
    today = dt.date.fromisoformat(d["today"])
    days = d.get("days") or {}
    line = 30
    tf = 122  # the times' column
    for n in range(7):
        day = today + dt.timedelta(days=n)
        evs = days.get(day.isoformat()) or []
        if not evs:
            continue
        if y + 30 + line * min(2, len(evs)) > y1 - 8:  # a day starts only where two of its lines fit (or its one)
            break
        label = "Today" if n == 0 else "Tomorrow" if n == 1 else day.strftime("%A")
        c.text(ix0, y + 13, label.upper(), 17, 800, RED if n == 0 else GREEN, anchor="lm", spacing=1.4)
        c.text(ix1, y + 13, f"{day.strftime('%b')} {day.day}", 17, 650, BLACK, anchor="rm")
        y += 30
        for i, e in enumerate(evs):
            if i < len(evs) - 1 and y + 2 * line > y1 - 8:  # the last line that fits, and more to come: how many
                c.text(ix0 + tf, y + line / 2, f"+{len(evs) - i} more", 19, 700, BLUE, anchor="lm")
                y += line
                break
            ink = INK.get(e["ink"], BLACK)
            c.box((ix0, y + 4, ix0 + 5, y + line - 5), ink)
            c.text(ix0 + 14, y + line / 2, e.get("time") or "All day", 19, 750, BLUE, anchor="lm", w=tf - 18)
            pw = 0
            for wi, wh in enumerate(reversed(e.get("who") or [])):  # whose it is: each person's badge, their initial on their colour
                bx = ix1 - pw - 13
                ink = INK.get(wh["ink"], BLACK)
                c.soft((bx - 13, y + line / 2 - 13, bx + 13, y + line / 2 + 13), lambda dr, sc, at: dr.ellipse((0, 0, 26 * sc, 26 * sc), fill=255), ink)
                c.text(bx, y + line / 2 + 0.5, wh["initial"], 15, 800, BLACK if ink == YELLOW else WHITE, anchor="mm")
                pw += 30
            if pw:
                pw += 4
            if e.get("place"):
                pw += c.text(ix1 - pw, y + line / 2, e["place"], 17, 450, BLACK, anchor="rm", w=(ix1 - ix0 - tf) * 0.3) + 12
            c.text(ix0 + tf, y + line / 2, e["title"], 21, 620, BLACK, anchor="lm", w=ix1 - ix0 - tf - pw)
            y += line
        y += 6
    if not any(days.get((today + dt.timedelta(days=n)).isoformat()) for n in range(7)):
        c.text(ix0, y + 12, "Nothing planned this week", 21, 600, GREEN)


CARD = {"weather": _weather_card, "headlines": _headlines_card, "tasks": _tasks_card, "week": _week_card}
