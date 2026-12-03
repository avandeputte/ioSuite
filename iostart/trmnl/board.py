"""The month board: a TRMNL screen of this server alone, made for a large colour panel hung upright (the Inky
Impression 13.3 or the reTerminal E1004 on its side): the month's calendar on top, and four cards below it, the way a
family's wall calendar with notes pinned under it looks.

    +--------------------------------+
    | DECEMBER 2026     updated 6:10 |
    | Mon Tue Wed Thu Fri Sat Sun    |
    | [1] [2] [3] ...  each day with |
    |     its events, today in red   |
    +---------------+----------------+
    | Weather       | Headlines      |
    +---------------+----------------+
    | Home          | Photo          |
    +---------------+----------------+

The cards, in this order of preference, as the person has them: the weather (the start page's own), Home Assistant
(the thermostats as dials, else what is shown on the wall display), the feeds' headlines (the start page's
headlines card), and a photo of ioPix's (from the device's photo choice, else the wall display's). Any that is not
there gives its place to today's tasks and the week's birthdays. Nothing of ioMoney's: a wall is read by guests too.

It is drawn here in Pillow, straight in the panel's inks (white, black, red, green, blue, yellow; draw.PALETTE),
rather than as TRMNL markup: a month's grid of small cells, dials and rounded cards are more than the framework's
classes lay out, and a dithered screenshot would turn the pastels of such a board into grain. So every colour is one
ink, solid: cards are white with a frame and a title in their ink, the headlines card is black (as the dark card of
such boards), today's date is a red square, an event's calendar colour is its bar's ink (trmnl.ink), and the few
grays (the next month's dates, a dial's track) are a fine pattern of black dots, which a panel of 150 dots an inch
shows as gray from a step away. On a panel of grays the inks become black (yellow, white).

Two halves: data() reads the person's suite (as the device's owner, with their TRMNL app password, like every
screen), draw() lays it out for any size, standing or lying (made for 1200 x 1600; at least 1000 pixels the long way).
"""
import base64
import datetime as dt
import functools
import os
import re

from PIL import Image, ImageDraw

from iostart import trmnl, wall
from iostart.trmnl import draw as trmnldraw

KEY = "board"
NAME = "Month board"
ABOUT = "The month's calendar on top, with the weather, Home Assistant, headlines and a photo below (a large screen)"
MIN_SIDE = 1000  # pixels the long way: on a smaller screen its cells would hold no words
CARDS = ("weather", "home", "headlines", "photo")  # in their places: top left, bottom left, top right, bottom right
INSTEAD = "tasks"  # what takes the place of a card that is not there
PHOTO_TURN = 3600  # seconds the board keeps its photo (each new one is a full redraw of a colour panel)

WHITE, BLACK, RED, GREEN, BLUE, YELLOW = range(6)  # places in draw.PALETTE
INK = {"red": RED, "green": GREEN, "blue": BLUE, "yellow": YELLOW, "black": BLACK, "white": WHITE}
GRAYS_OF = {1: (255, 0, 0, 0, 0, 255), 2: (255, 0, 85, 85, 85, 170), 4: (255, 0, 85, 102, 68, 204)}  # the inks on a panel of grays


# ------------------------------------------------------------------ the data

def _days(who, tz: str, first: dt.date, count: int) -> dict | None:
    """{YYYY-MM-DD: [{title, ink, allDay}]}, the calendar's events from `first` on (wall.days: the calendars the
    wall display shows), or None when ioCalendar does not answer."""
    try:
        got = wall.days(who, tz, first.isoformat(), count)
    except Exception:  # noqa: BLE001  widgets.Unavailable, or the app not there: the board shows the month without events
        return None
    out = {}
    for d in got.get("days") or []:
        items = d.get("items") or []
        items = sorted(items, key=lambda o: (0 if o.get("allDay") or o.get("s") is None else 1, o.get("s") or 0))
        out[str(d.get("date"))[:10]] = [{"title": str(o.get("title") or "(no title)")[:60], "ink": trmnl.ink(o.get("color")),
                                         "allDay": bool(o.get("allDay"))} for o in items]
    return out


def _home(user) -> dict | None:
    """{climate: [{name, now, target, action}], items: [{name, text, on}]} from Home Assistant: what the person put on
    the wall display (else on the start page's Home card), thermostats first. None without Home Assistant."""
    from iostart import homeassistant as ha
    try:
        d = ha.home()
    except Exception:  # noqa: BLE001
        return None
    if not d.get("enabled") or d.get("error"):
        return None
    on = set(d.get("wall") or [])
    items = [it for it in d.get("items") or [] if it["id"] in on] or list(d.get("items") or [])
    climate, rest = [], []
    for it in items:
        c = it.get("climate") or it.get("heater")
        if c and c.get("current") is not None and it.get("state") != "unavailable":
            climate.append({"name": str(it.get("name") or "")[:30], "now": c.get("current"), "target": c.get("target"),
                            "action": str(c.get("action") or it.get("state") or "")})
        elif it.get("state") not in ("missing",):
            rest.append({"name": str(it.get("name") or "")[:40], "text": str(it.get("text") or it.get("state") or "")[:30], "on": it.get("on")})
    if not climate and not rest:
        return None
    alerts = [f"{a.get('name')}: {a.get('text')}" for a in (d.get("alerts") or [])[:2]]
    return {"name": str(d.get("name") or "Home")[:30], "climate": climate[:2], "items": rest[:8], "alerts": alerts}


def _headlines(user) -> list | None:
    """The start page's headlines card: [{title, feed}], the newest unread, or None when no feed is on it."""
    from iostart import news
    try:
        got = news.card(user["id"], 6)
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
        births.append(f"{x.get('name')} {what} · {trmnl.day_name(today + dt.timedelta(days=x['in']), today)}")
    return {"items": trmnl._tasks((t or {}).get("today"), z, h24), "overdue": (t or {}).get("overdue") or 0,
            "more": (t or {}).get("more") or 0, "birthdays": births[:3], "tasks": t is not None}


def _photo(who, tz: str, kind: str, keep: dict | None, now: float) -> dict | None:
    """{id, caption, at}: the photo the board shows, kept PHOTO_TURN seconds (keep: the one it had); a wide one first."""
    if keep and keep.get("kind") == kind and now - keep.get("at", 0) < PHOTO_TURN:
        return keep
    tile = trmnl._ask(who, "iopix", tz=tz, kind=kind, n=24) or {}
    items = [x for x in tile.get("items") or [] if x.get("id") is not None]
    if not items:
        return None
    wide = [x for x in items if not (x.get("w") and x.get("h")) or x["w"] > x["h"]] or items
    seen = str((keep or {}).get("id"))
    pick = next((x for x in wide if str(x["id"]) != seen), wide[0]) if len(wide) == 1 else _choice([x for x in wide if str(x["id"]) != seen] or wide)
    y, ago = pick.get("year"), pick.get("yearsAgo")
    caption = (f"{y} · {ago} year{'s' if ago != 1 else ''} ago" if y and ago else str(y) if y else "")
    return {"id": str(pick["id"]), "caption": caption, "kind": kind, "at": now}


def _choice(items):
    import secrets
    return secrets.choice(items)


def data(who, tz: str = "", h24: bool = False, now: dt.datetime | None = None, photos: str = "", keep: dict | None = None) -> dict:
    """What the board shows, as the person `who` (trmnl.push.asker) may see it: the month from its first Monday,
    and each card's data (None when it is not there). photos: which of ioPix's (server.photo_source); keep: the
    photo it showed (kept for PHOTO_TURN)."""
    import time
    z = trmnl.zone(tz)
    now = (now or dt.datetime.now(z)).astimezone(z)
    today = now.date()
    first = today.replace(day=1)
    start = first - dt.timedelta(days=first.weekday())  # the week starts on Monday
    last = (first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)) - dt.timedelta(days=1)
    weeks = ((last - start).days // 7) + 1
    user = who.state.user
    out = {"month": now.strftime("%B"), "year": now.year, "month_n": now.month, "today": today.isoformat(), "start": start.isoformat(), "weeks": weeks,
           "updated": trmnl.clock(now, h24), "days": _days(who, str(z), start, weeks * 7)}
    try:
        w = trmnl._forecast(who, z, now, h24)
    except Exception:  # noqa: BLE001
        w = None
    out["weather"] = w if w and not w.get("missing") else None
    out["home"] = _home(user)
    out["headlines"] = _headlines(user)
    out["tasks"] = _tasks(who, str(z), z, now, h24)
    out["photo"] = _photo(who, str(z), photos, keep, time.time()) if photos else None
    return out


def cards(d: dict) -> list:
    """The four cards in their places: CARDS as they are there, INSTEAD (once) for the first that is not."""
    out, instead = [], d.get(INSTEAD) is not None
    for k in CARDS:
        if d.get(k):
            out.append(k)
        elif instead:
            out.append(INSTEAD)
            instead = False
        else:
            out.append(None)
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
    (an edge of a letter is ink or paper, never a colour between)."""

    def __init__(self, w: int, h: int, k: float):
        self.img = Image.new("P", (w, h), WHITE)
        self.img.putpalette([c for rgb in trmnldraw.PALETTE for c in rgb])
        self.d = ImageDraw.Draw(self.img)
        self.k = k  # pixels of this picture to one of the 1200 x 1600 it was laid out for

    def px(self, v: float) -> int:
        return max(1, round(v * self.k))

    def box(self, xy, ink: int, r: float = 0, line: int = 0, width: float = 0) -> None:
        x0, y0, x1, y1 = (round(v) for v in xy)
        if r:
            self.d.rounded_rectangle((x0, y0, x1, y1), radius=self.px(r), fill=None if line else ink, outline=ink if line else None,
                                     width=self.px(width) if line else 0)
        else:
            self.d.rectangle((x0, y0, x1, y1), fill=None if line else ink, outline=ink if line else None, width=self.px(width) if line else 0)

    def dots(self, xy, ink: int = BLACK, every: int = 3) -> None:
        """A light gray: one dot in every `every` x `every` pixels."""
        x0, y0, x1, y1 = (round(v) for v in xy)
        for y in range(y0 - y0 % every, y1, every):
            for x in range(x0 - x0 % every + (every // 2 if (y // every) % 2 else 0), x1, every):
                if x0 <= x < x1 and y0 <= y < y1:
                    self.img.putpixel((x, y), ink)

    def mask(self, m: Image.Image, at, ink: int, gray: bool = False, cut: int = 112) -> None:
        """A soft mask (L) laid down as ink where it is darker than `cut`; gray: every other pixel (a checker)."""
        hard = m.point(lambda v: 255 if v >= cut else 0)
        if gray:
            check = Image.new("L", m.size, 0)
            px = check.load()
            for y in range(m.size[1]):
                for x in range((y + at[1] + at[0]) % 2, m.size[0], 2):
                    px[x, y] = 255
            hard = Image.composite(hard, Image.new("L", m.size, 0), check)
        self.img.paste(ink, (round(at[0]), round(at[1])), hard)

    def text(self, x: float, y: float, s: str, size: float, weight: int = 500, ink: int = BLACK, w: float = 0, anchor: str = "la",
             gray: bool = False, spacing: float = 0) -> float:
        """Text at x, y (its top left, or as `anchor` says: PIL's anchors), cut short with an ellipsis to fit w. Returns its width."""
        f = _font(size * self.k, weight)
        s = fit(s, f, w * self.k if w else 0, spacing * self.k)
        if not s:
            return 0
        if spacing:  # letter-spaced (the small capitals of a card's title): letter by letter
            adv = sum(f.getlength(c) for c in s) + spacing * self.k * (len(s) - 1)
            if anchor[0] == "r":
                x -= adv / self.k
            elif anchor[0] == "m":
                x -= adv / self.k / 2
            cx = x * self.k
            for c in s:
                self._glyphs(cx, y * self.k, c, f, ink, "l" + anchor[1], gray)
                cx += f.getlength(c) + spacing * self.k
            return adv / self.k
        self._glyphs(x * self.k, y * self.k, s, f, ink, anchor, gray)
        return f.getlength(s) / self.k

    def _glyphs(self, x, y, s, f, ink, anchor, gray):
        l, t, r, b = f.getbbox(s, anchor=anchor)
        if r <= l or b <= t:
            return
        m = Image.new("L", (r - l + 2, b - t + 2), 0)
        ImageDraw.Draw(m).text((1 - l, 1 - t), s, font=f, fill=255, anchor=anchor)
        self.mask(m, (round(x) + l - 1, round(y) + t - 1), ink, gray)

    def soft(self, xy, draw_fn, ink: int) -> None:
        """A shape drawn four times as large and brought down (round edges that stay round): draw_fn(ImageDraw, scale)."""
        x0, y0, x1, y1 = (round(v) for v in xy)
        k = 4
        m = Image.new("L", ((x1 - x0) * k, (y1 - y0) * k), 0)
        draw_fn(ImageDraw.Draw(m), k)
        self.mask(m.resize((x1 - x0, y1 - y0), Image.BOX), (x0, y0), ink, cut=128)

    def glyph(self, i: int, x: float, y: float, size: float) -> None:
        """Weather glyph i (trmnl.WX) at x, y (pixels of the picture), size x size."""
        src = _wx()[i % len(_wx())]
        s = round(size)
        for tone, m in trmnldraw.glyph_inks(src, s, s):
            self.mask(m, (x, y), INK.get(tone, BLACK), cut=128)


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


def draw(d: dict, width: int, height: int, bits=1, photo: Image.Image | None = None, look: str = "bright") -> Image.Image:
    """The board at width x height: standing (calendar on top, the cards two by two below) or lying (calendar left,
    the cards in a column on the right). bits: "color" for a panel of inks (a P image of draw.PALETTE), else the
    grays of a panel of 1, 2 or 4 bits (an L image). photo: the photo card's picture (PIL), when there is one."""
    inks = bits == "color"
    upright = height >= width
    k = (width if upright else height) / 1200
    c = Canvas(width, height, k)
    m = 36 * k
    places = [x for x in cards(d) if x]  # the cards there are: the calendar takes the room of those that are not
    n, gap = len(places), 22 * k
    if upright:
        row = (height * 0.4 - m - 2 * gap) / 2  # a card's height, two rows of them under the calendar
        bottom = height - m - (0 if not n else (row + gap) * (2 if n >= 3 else 1))
        cal = (m, m * 0.8, width - m, bottom - gap)
        cw = (width - 2 * m - gap) / 2
        left, right, top = (m, m + cw), (m + cw + gap, width - m), bottom
        if n >= 3:  # two by two; of three, the last stands alone on the right, as tall as two
            boxes = [(*left[:1], top, left[1], top + row), (left[0], top + row + gap, left[1], top + 2 * row + gap)]
            boxes += [(right[0], top, right[1], top + row), (right[0], top + row + gap, right[1], top + 2 * row + gap)] if n == 4 \
                else [(right[0], top, right[1], top + 2 * row + gap)]
        elif n == 2:
            boxes = [(left[0], top, left[1], top + row), (right[0], top, right[1], top + row)]
        else:
            boxes = [(m, top, width - m, top + row)]
    else:
        side = 520 * k if n else -gap
        cal = (m, m * 0.8, width - m - side - gap, height - m)
        x0 = cal[2] + gap
        ch = (height - 2 * m - (n - 1) * gap) / max(1, n)
        boxes = [(x0, m + i * (ch + gap), width - m, m + i * (ch + gap) + ch) for i in range(n)]
    _calendar(c, d, cal)
    pic_box = None
    for key, box in zip(places, boxes):
        if key == "photo":
            pic_box = box
        else:
            CARD[key](c, d, box)
    img = c.img
    if not inks:
        lut = GRAYS_OF.get(bits, GRAYS_OF[1])
        img = Image.frombytes("L", img.size, img.tobytes()).point(list(lut) + [255] * (256 - len(lut)))
    if pic_box:
        _photo_card(img, c, d, pic_box, photo, bits, look)
    return img


def _title(c: Canvas, x: float, y: float, s: str, ink: int, w: float = 0, right: str = "", right_ink: int = None) -> None:
    """A card's title: small letter-spaced capitals in its ink, and something short on the right."""
    c.text(x, y, s.upper(), 19, 700, ink, w=w * 0.62 if right else w, spacing=1.6)
    if right:
        c.text(x + w, y, right.upper(), 17, 650, ink if right_ink is None else right_ink, anchor="ra", w=w * 0.36, spacing=1.6)


def _frame(c: Canvas, box, ink: int, fill: int = WHITE) -> tuple:
    """A card: rounded, white with a frame in its ink (or filled). Returns its inside (x0, y0, x1, y1), in layout units."""
    x0, y0, x1, y1 = box
    if fill != WHITE:
        c.box(box, fill, r=20)
    else:
        c.box(box, ink, r=20, line=True, width=3.2)
    k = c.k
    return x0 / k + 26, y0 / k + 22, x1 / k - 26, y1 / k - 20


# ---- the calendar

def _calendar(c: Canvas, d: dict, box) -> None:
    k = c.k
    x0, y0, x1, y1 = (v / k for v in box)
    w = x1 - x0
    # the heading: the month in black, its year in red, a red rule under it (as a printed wall calendar)
    mw = c.text(x0, y0 + 4, d["month"].upper(), 74, 800, BLACK, spacing=1)
    c.text(x0 + mw + 22, y0 + 4, str(d["year"]), 74, 300, RED)
    c.text(x1, y0 + 30, f"Updated {d['updated']}", 19, 600, BLACK, anchor="ra", spacing=1.2, gray=True)
    if d.get("days") is None:
        c.text(x1, y0 + 58, "ioCalendar does not answer", 19, 600, RED, anchor="ra")
    rule = y0 + 106
    c.box((x0 * k, rule * k, x1 * k, (rule + 4) * k), RED)
    gap = 6
    cw = (w - 6 * gap) / 7
    head = rule + 18
    for i, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
        c.text(x0 + i * (cw + gap) + cw / 2, head, name.upper(), 19, 700, BLUE if i >= 5 else BLACK, anchor="ma", spacing=2)
    top = head + 38
    weeks = d["weeks"]
    rh = (y1 - top - (weeks - 1) * gap) / weeks
    start = dt.date.fromisoformat(d["start"])
    today = dt.date.fromisoformat(d["today"])
    days = d.get("days") or {}
    line = 27.5
    for i in range(weeks * 7):
        day = start + dt.timedelta(days=i)
        cx, cy = x0 + (i % 7) * (cw + gap), top + (i // 7) * (rh + gap)
        inside = day.month == d["month_n"]
        if i % 7 >= 5 and inside:  # the weekend's days lightly gray, as the sample's shaded cells
            c.dots((cx * k, cy * k, (cx + cw) * k, (cy + rh) * k), BLACK, max(3, round(4 * k)))
        if day == today:
            c.box((cx * k, cy * k, (cx + cw) * k, (cy + rh) * k), RED, r=10, line=True, width=3.5)
            c.box(((cx + 7) * k, (cy + 7) * k, (cx + 51) * k, (cy + 47) * k), RED, r=7)
            c.text(cx + 29, cy + 27, str(day.day), 28, 800, WHITE, anchor="mm")
        else:
            c.text(cx + 12, cy + 27, str(day.day), 28, 750 if inside else 600, BLACK, anchor="lm", gray=not inside)
        evs = days.get(day.isoformat()) or []
        room = max(0, int((rh - 56) // line))
        shown = evs if len(evs) <= room else evs[:max(0, room - 1)]
        ey = cy + 56
        for e in shown:
            ink = INK.get(e["ink"], BLACK)
            if e["allDay"]:  # an all-day event: a bar of its ink, the words on it
                c.box(((cx + 6) * k, (ey - 1) * k, (cx + cw - 6) * k, (ey + line - 4) * k), ink, r=5)
                c.text(cx + 13, ey + line / 2 - 2.5, e["title"], 19.5, 650, BLACK if ink == YELLOW else WHITE, anchor="lm", w=cw - 22)
            else:  # a thin bar of its calendar's ink to the left, as the sample has it
                c.box(((cx + 8) * k, ey * k, (cx + 12) * k, (ey + line - 6) * k), ink)
                c.text(cx + 19, ey + line / 2 - 2.5, e["title"], 19.5, 560, BLACK, anchor="lm", w=cw - 24, gray=not inside)
            ey += line
        if len(evs) > len(shown):
            c.text(cx + 19, ey + line / 2 - 2.5, f"+{len(evs) - len(shown)} more", 18, 650, BLACK, anchor="lm", w=cw - 24, gray=True)


# ---- the cards

def _weather_card(c: Canvas, d: dict, box) -> None:
    w = d["weather"]
    x0, y0, x1, y1 = _frame(c, box, BLUE)
    k = c.k
    _title(c, x0, y0, "Weather", BLUE, x1 - x0, w.get("place") or "")
    # now: the glyph, the temperature in its warmth's ink, what it is like
    gy = y0 + 34
    c.glyph(w.get("icon", 2), x0 * k, gy * k, 96 * k)
    temp_ink = INK.get(w.get("ink") or "", BLACK)
    tw = c.text(x0 + 108, gy + 48, w.get("temp") or "", 84, 650, temp_ink, anchor="lm")
    tx = x0 + 108 + tw + 16
    c.text(tx, gy + 6, w.get("text") or "", 25, 680, BLACK, w=x1 - tx)
    hl = " ".join(x for x in (f"H {w['hi']}" if w.get("hi") else "", f"L {w['lo']}" if w.get("lo") else "") if x)
    c.text(tx, gy + 38, hl, 23, 560, BLACK, w=x1 - tx)
    if w.get("note") or w.get("rain"):
        c.text(tx, gy + 68, w.get("note") or f"Rain {w['rain']}", 21, 680, BLUE, w=x1 - tx)
    # the coming days: name, glyph, high and low
    days = [x for x in w.get("days") or [] if x.get("day") != "Today"][:4]
    if not days:
        return
    top = gy + 112
    if y1 - top < 64:
        return
    dw = (x1 - x0) / len(days)
    c.box((x0 * k, (top - 8) * k, x1 * k, (top - 6) * k), BLACK)
    small = min(50, y1 - top - 34)
    for i, x in enumerate(days):
        cx = x0 + i * dw
        c.text(cx + 4, top + 2, x["day"].upper(), 18, 750, BLACK, spacing=1.4)
        c.glyph(x.get("icon", 2), (cx + 2) * k, (top + 28) * k, small * k)
        c.text(cx + small + 10, top + 28, x.get("hi") or "", 23, 700, BLACK, w=dw - small - 12)
        c.text(cx + small + 10, top + 54, x.get("lo") or "", 21, 560, BLACK, w=dw - small - 12, gray=True)


def _gauge(c: Canvas, cx: float, cy: float, r: float, g: dict, unit_low: float, unit_high: float) -> None:
    """A thermostat as a dial: three quarters of a circle, its track gray, the part up to the room's temperature in
    the ink of what it does (red heating, blue cooling, black else), a tick at its target."""
    k = c.k
    now, target = g.get("now"), g.get("target")
    act = (g.get("action") or "").lower()
    ink = RED if act.startswith("heat") else BLUE if act.startswith("cool") else BLACK
    lo, hi = unit_low, unit_high
    frac = lambda v: max(0.0, min(1.0, (v - lo) / (hi - lo)))  # noqa: E731
    width = 16
    box = ((cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k)

    def track(dr, s):
        dr.arc((width * k * s / 2, width * k * s / 2, (2 * r - width / 2) * k * s, (2 * r - width / 2) * k * s), 135, 405, fill=255, width=round(width * k * s))
    # the track: dots of gray (a soft mask, laid down through a sparse pattern)
    tk = 4
    m = Image.new("L", (round(2 * r * k) * tk, round(2 * r * k) * tk), 0)
    track(ImageDraw.Draw(m), tk)
    m = m.resize((round(2 * r * k), round(2 * r * k)), Image.BOX).point(lambda v: 255 if v >= 128 else 0)
    pat = Image.new("L", m.size, 0)
    px = pat.load()
    for y in range(0, m.size[1]):
        for x in range(y % 2, m.size[0], 2):
            px[x, y] = 255
    c.img.paste(BLACK, (round(box[0]), round(box[1])), Image.composite(m, Image.new("L", m.size, 0), pat))
    if now is not None:
        end = 135 + 270 * frac(now)

        def part(dr, s):
            dr.arc((width * k * s / 2, width * k * s / 2, (2 * r - width / 2) * k * s, (2 * r - width / 2) * k * s), 135, end, fill=255, width=round(width * k * s))
        c.soft(box, part, ink)
    if target is not None:
        import math
        a = math.radians(135 + 270 * frac(target))
        r0, r1 = r - width - 8, r + 4

        def tick(dr, s):
            ox, oy = r * k * s, r * k * s
            dr.line((ox + math.cos(a) * r0 * k * s, oy + math.sin(a) * r0 * k * s, ox + math.cos(a) * r1 * k * s, oy + math.sin(a) * r1 * k * s),
                    fill=255, width=round(6 * k * s))
        c.soft(box, tick, BLACK)
    c.text(cx + 4, cy - 6, f"{now:g}°" if isinstance(now, (int, float)) else "–", 44, 650, BLACK, anchor="mm")
    if target is not None:
        c.text(cx, cy + 30, f"to {target:g}°", 19, 700, ink, anchor="mm")
    if act:
        c.text(cx, cy + r - 4, act.upper(), 15, 750, ink, anchor="mm", spacing=1.2)


def _home_card(c: Canvas, d: dict, box) -> None:
    h = d["home"]
    x0, y0, x1, y1 = _frame(c, box, GREEN)
    _title(c, x0, y0, h["name"], GREEN, x1 - x0, f"{len(h['climate'])} zone{'s' if len(h['climate']) != 1 else ''}" if h["climate"] else "")
    top = y0 + 38
    gauges = h["climate"]
    lx = x0
    if gauges:
        temps = [v for g in gauges for v in (g.get("now"), g.get("target")) if isinstance(v, (int, float))]
        imperial = max(temps, default=20) > 45
        lo, hi = (50, 90) if imperial else (10, 30)
        lo, hi = min([lo] + temps) - 1, max([hi] + temps) + 1
        each = (x1 - x0) / (2 if len(gauges) == 2 or h["items"] else 1)
        r = min(each / 2 - 18, (y1 - top - 28) / 2, 96)
        for i, g in enumerate(gauges):
            cx = x0 + each * i + each / 2
            c.text(cx, top + 2, g["name"].upper(), 17, 700, BLACK, anchor="ma", w=each - 8, spacing=1.4)
            _gauge(c, cx, top + 28 + r, r, g, lo, hi)
        if len(gauges) == 2:
            return
        lx = x0 + each + 10
    _list(c, h["items"] + [{"name": a, "text": "", "on": None, "alert": True} for a in h["alerts"]], lx, top, x1, y1)


def _list(c: Canvas, items: list, x0, y0, x1, y1) -> None:
    """Home Assistant's other things: name on the left, its state on the right, in one or two columns."""
    line = 34
    rows = max(1, int((y1 - y0) // line))
    cols = 2 if len(items) > rows and x1 - x0 > 420 else 1
    cw = (x1 - x0 - (cols - 1) * 24) / cols
    for i, it in enumerate(items[:rows * cols]):
        cx, cy = x0 + (i // rows) * (cw + 24), y0 + (i % rows) * line
        if it.get("alert"):
            c.text(cx, cy + 4, it["name"], 21, 650, RED, w=cw)
            continue
        dot = GREEN if it.get("on") else BLACK
        k = c.k
        if it.get("on") is not None:
            c.soft(((cx) * k, (cy + 9) * k, (cx + 13) * k, (cy + 22) * k), lambda dr, s: dr.ellipse((0, 0, 13 * k * s, 13 * k * s), fill=255), dot)
        tx = cx + (20 if it.get("on") is not None else 0)
        sw = c.text(cx + cw, cy + 4, it["text"], 21, 700, BLACK, anchor="ra", w=cw * 0.45)
        c.text(tx, cy + 4, it["name"], 21, 520, BLACK, w=cw - (tx - cx) - sw - 12)


def _headlines_card(c: Canvas, d: dict, box) -> None:
    """The feeds' newest headlines, white on a black card (the dark card of such boards), each feed's name in yellow."""
    x0, y0, x1, y1 = _frame(c, box, BLACK, fill=BLACK)
    _title(c, x0, y0, "Headlines", YELLOW, x1 - x0)
    y = y0 + 40
    f = _font(23 * c.k, 620)
    for it in d["headlines"]:
        lines = wrap(it["title"], f, (x1 - x0 - 22) * c.k, 2)
        if y + len(lines) * 29 + 24 > y1 + 6:
            lines = wrap(it["title"], f, (x1 - x0 - 22) * c.k, 1)  # the last that fits, on one line
            if y + 29 + 24 > y1 + 6:
                break
        c.box((x0 * c.k, (y + 5) * c.k, (x0 + 8) * c.k, (y + 13) * c.k), RED)
        for ln in lines:
            c.text(x0 + 22, y, ln, 23, 620, WHITE)
            y += 29
        if it["feed"]:
            c.text(x0 + 22, y, it["feed"].upper(), 15, 700, YELLOW, w=x1 - x0 - 22, spacing=1.4)
        y += 30


def _tasks_card(c: Canvas, d: dict, box) -> None:
    """Today's tasks (the late ones in red) and the week's birthdays."""
    t = d["tasks"]
    x0, y0, x1, y1 = _frame(c, box, RED)
    _title(c, x0, y0, "Today", RED, x1 - x0, f"{t['overdue']} late" if t.get("overdue") else "")
    y = y0 + 40
    line = 33
    k = c.k
    rows = list(t["items"])
    if not rows and t.get("tasks"):
        c.text(x0, y + 2, "Nothing due today", 22, 560, BLACK, gray=True)
        y += line
    for it in rows:
        if y + line > y1 - (len(t["birthdays"]) * line if t["birthdays"] else 0) + 4:
            break
        ink = RED if it["late"] else INK.get(it.get("ink") or "", BLACK)
        c.box((x0 * k, (y + 5) * k, (x0 + 19) * k, (y + 24) * k), ink, r=4, line=True, width=3)
        when = it.get("when") or ""
        ww = c.text(x1, y + 2, when, 20, 700, RED if it["late"] else BLACK, anchor="ra") if when else 0
        c.text(x0 + 32, y + 2, it["title"], 22, 560, BLACK, w=x1 - x0 - 32 - ww - 10)
        y += line
    for b in t["birthdays"]:
        if y + line > y1 + 4:
            break
        c.soft((x0 * k, (y + 6) * k, (x0 + 19) * k, (y + 25) * k), lambda dr, s: dr.ellipse((0, 0, 19 * k * s, 19 * k * s), fill=255), YELLOW)
        c.text(x0 + 32, y + 2, b, 22, 600, BLACK, w=x1 - x0 - 32)
        y += line


def _photo_card(img: Image.Image, c: Canvas, d: dict, box, photo, bits, look) -> None:
    """The photo filling its card, rounded, dithered to the panel's inks (or grays), its year on a black band."""
    x0, y0, x1, y1 = (round(v) for v in box)
    w, h = x1 - x0, y1 - y0
    inks = bits == "color"
    rounded = Image.new("L", (w, h), 0)
    ImageDraw.Draw(rounded).rounded_rectangle((0, 0, w - 1, h - 1), radius=c.px(20), fill=255)
    if photo is None:
        c.box(box, BLACK, r=20, line=True, width=3.2)
        return
    try:
        pic = trmnldraw.photo(photo, w, h, 1 if inks else bits, inks, look if look in trmnldraw.LOOKS else "bright")
    except Exception:  # noqa: BLE001  a file Pillow cannot read: an empty frame
        c.box(box, BLACK, r=20, line=True, width=3.2)
        return
    if inks:
        img.paste(pic, (x0, y0), rounded)
    else:
        img.paste(pic.convert("L"), (x0, y0), rounded)
    cap = (d.get("photo") or {}).get("caption")
    if cap:
        f = _font(19 * c.k, 700)
        tw = f.getlength(cap.upper()) + 1.4 * c.k * len(cap)
        bh = round(38 * c.k)
        bx0, by0 = x0 + round(14 * c.k), y1 - bh - round(14 * c.k)
        band = Image.new("L", (round(tw + 28 * c.k), bh), 0)
        ImageDraw.Draw(band).rounded_rectangle((0, 0, band.size[0] - 1, bh - 1), radius=round(10 * c.k), fill=255)
        img.paste(BLACK if inks else 0, (bx0, by0), band)
        tc = Canvas.__new__(Canvas)  # the band's words, in white, on the picture itself
        tc.img, tc.d, tc.k = img, ImageDraw.Draw(img), c.k
        tc.text((bx0 + 14 * c.k) / c.k, (by0 + bh / 2) / c.k, cap.upper(), 19, 700, WHITE if inks else 255, anchor="lm", spacing=1.4)


CARD = {"weather": _weather_card, "home": _home_card, "headlines": _headlines_card, "tasks": _tasks_card}
