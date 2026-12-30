"""The wall display on a device of its own (devices/tab5-wall: an M5Stack Tab5 on the wall): what the page's #/wall
shows, in one compact answer a small computer can read, its photos made to the size of its screen, and its sign-in.

The device has no browser. It signs in with an ioStart app password of its own (scope '', revocable in Settings ›
Account like any other), which it gets in one of two ways:
- pairing: it asks for a code (POST /api/wall/pair), shows it with a QR code of the page that approves it
  (#/pair/<code>), and asks every few seconds whether someone signed in has approved it (GET /api/wall/pair/<token>);
  the approval makes the app password for that person and hands it over once;
- or it sends a name and the account's password once as HTTP Basic to /api/auth/app-passwords (iosuite_shared), as
  any client can, and keeps only the app password it gets back.

Everything else is the viewer's own: the feed asks the apps with the device's app password, which every app takes as
the same person (iosuite_shared.apppasswords.HUB), so it sees what that person sees and nothing more.
"""
import concurrent.futures
import datetime as dt
import io
import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path
from zoneinfo import ZoneInfo

from iosuite_shared import apppasswords, family, zones
from iosuite_shared.errors import Invalid

from iostart import apps, config, db, homeassistant as ha, layout, weather, widgets

FEED_VERSION = 1

# ------------------------------------------------------------------ pairing

PAIR_TTL = 10 * 60      # seconds a code may be approved
PAIR_MAX = 32           # codes waiting at once (a public endpoint: no more than this, the oldest go first)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
_pairs: dict = {}       # token -> {code, label, at, user, password}
_lock = threading.Lock()


class PairError(Exception):
    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status = status


def _code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))


def _clean_label(label) -> str:
    t = re.sub(r"\s+", " ", str(label or "")).strip()[:60]
    return t or "Wall display"


def _expire(now: float) -> None:
    for t in [t for t, p in _pairs.items() if now - p["at"] > PAIR_TTL]:
        _pairs.pop(t, None)


def pair_start(label: str, base: str) -> dict:
    """A new code for a device: {code, token, approveUrl, expires, every}. base: the address people open the start
    page at (PUBLIC_URL, else the one the device asked), for the QR code."""
    now = time.time()
    with _lock:
        _expire(now)
        while len(_pairs) >= PAIR_MAX:
            _pairs.pop(min(_pairs, key=lambda t: _pairs[t]["at"]))
        token = secrets.token_urlsafe(24)
        code = _code()
        while any(p["code"] == code for p in _pairs.values()):
            code = _code()
        _pairs[token] = {"code": code, "label": _clean_label(label), "at": now, "user": None, "password": None}
    return {"code": code, "token": token, "approveUrl": f"{base.rstrip('/')}/#/pair/{code}", "expires": PAIR_TTL, "every": 3}


def _by_code(code: str):
    c = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
    for t, p in _pairs.items():
        if p["code"] == c:
            return t, p
    return None, None


def pair_info(code: str) -> dict:
    """What the approval page shows: {code, label, age}. 404 for a code that is not waiting."""
    with _lock:
        _expire(time.time())
        _, p = _by_code(code)
        if not p or p["user"]:
            raise PairError(404, "No wall display is waiting for this code (it lasts ten minutes)")
        return {"code": p["code"], "label": p["label"], "age": int(time.time() - p["at"])}


def pair_approve(code: str, user: dict) -> dict:
    """The signed-in person lets the device in: an app password of theirs (no limit, labelled with the device's name),
    kept until the device fetches it."""
    if user.get("passwordless"):
        raise PairError(403, "A one-click account cannot have app passwords; give the account a password first")
    with _lock:
        _expire(time.time())
        _, p = _by_code(code)
        if not p or p["user"]:
            raise PairError(404, "No wall display is waiting for this code (it lasts ten minutes)")
        p["user"] = user["id"]
    pw = apppasswords.create(user["id"], apppasswords.HUB, p["label"], "")
    with _lock:
        p["password"], p["name"] = pw, user.get("name")
        p["at"] = time.time()  # the device has a few minutes from now to pick it up
    return {"ok": True, "label": p["label"]}


def pair_poll(token: str):
    """None while it waits; {password, name} once approved (handed over once); PairError 404 when unknown or expired."""
    with _lock:
        _expire(time.time())
        p = _pairs.get(str(token or ""))
        if not p:
            raise PairError(404, "This code has expired; ask for a new one")
        if not p["password"]:
            return None
        _pairs.pop(token, None)
        return {"password": p["password"], "name": p.get("name")}


def forget() -> None:
    with _lock:
        _pairs.clear()
        _known.clear()
    _photos.clear()


# ------------------------------------------------------------------ the time zone

def server_zone() -> str:
    """The server's own time zone name (TZ, /etc/localtime's link, /etc/timezone), UTC when none is found: the
    suite's (iosuite_shared.zones)."""
    return next((z for z in zones._named() if _zone_ok(z)), "UTC")


def _zone_ok(z: str) -> bool:
    """A zone's name, and one that is safe to hand a device (it goes into a file name and a setting there)."""
    return bool(z) and bool(re.fullmatch(r"[A-Za-z0-9_+\-/]{1,64}", z)) and zones.valid(z)


def posix_tz(name: str) -> str:
    """The POSIX TZ string of an IANA zone ("EST5EDT,M3.2.0,M11.1.0"), for the device's C library: the last line of
    its TZif file (version 2 and later carry it). "UTC0" when it cannot be read."""
    import zoneinfo
    for root in zoneinfo.TZPATH:
        f = Path(root) / name
        try:
            data = f.read_bytes()
        except OSError:
            continue
        if data[:4] == b"TZif" and data[4:5] in (b"2", b"3", b"4"):
            tail = data.rstrip(b"\n").rsplit(b"\n", 1)
            if len(tail) == 2 and re.fullmatch(rb"[A-Za-z0-9<>+\-,./:]{1,60}", tail[1]):
                return tail[1].decode()
        break
    try:  # tzdata's copy (no system zoneinfo, e.g. some containers)
        from importlib import resources
        data = resources.files("tzdata.zoneinfo").joinpath(*name.split("/")).read_bytes()
        tail = data.rstrip(b"\n").rsplit(b"\n", 1)
        if len(tail) == 2 and re.fullmatch(rb"[A-Za-z0-9<>+\-,./:]{1,60}", tail[1]):
            return tail[1].decode()
    except Exception:  # noqa: BLE001
        pass
    return "UTC0"


# ------------------------------------------------------------------ the feed

def _epoch(v, zone) -> int | None:
    try:
        d = dt.datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None
    return int((d if d.tzinfo else d.replace(tzinfo=zone)).timestamp())


def short_place(loc) -> str:
    """What comes before the first comma ("Nan Xiang Dumpling, 38-12 Prince St, …"), as the page's agenda shows it."""
    t = re.sub(r"\s+", " ", str(loc or "")).strip()
    return (t.split(",")[0] or "").strip() or t


def _me(user: dict) -> dict | None:
    """The person the device is signed in as, as an event's `who` names a member of the family: {name, color}."""
    m = family.get(user["id"])
    return {"name": str(m.get("displayName") or m.get("name") or "")[:40], "color": m.get("color") or None} if m and m.get("inFamily") else None


def _event(o: dict, zone, me: dict | None = None) -> dict:
    out = {"title": str(o.get("title") or "(no title)")[:120], "allDay": bool(o.get("allDay")), "color": o.get("color") or None,
           "place": short_place(o.get("location"))[:80], "location": str(o.get("location") or "")[:200]}
    # what a tap on the event adds, where ioCalendar has any: who of the family it is for, the other people on it, its
    # calendar, its notes
    who = [{"name": str(w.get("name") or "")[:40], "color": w.get("color") or None} for w in o.get("who") or [] if isinstance(w, dict) and w.get("name")][:8]
    # a wall is read by the whole family, signed in as one of them: an event on a calendar of that person's own that
    # they put on it, tagged with no one, is theirs ("PTO" is Alex's, not the family's)
    if not who and o.get("own") and me and me["name"]:
        who = [me]
    more = {"who": who, "people": [str(p)[:60] for p in o.get("people") or []][:8], "calendar": str(o.get("calendar") or "")[:60],
            "notes": re.sub(r"[ \t]+", " ", str(o.get("notes") or "")).strip()[:400], "recurring": bool(o.get("recurring"))}
    out.update({k: v for k, v in more.items() if v})
    if out["allDay"]:
        out["day"] = str(o.get("start") or "")[:10]
        out["endDay"] = str(o.get("end") or "")[:10] or None
    else:
        out["s"], out["e"] = _epoch(o.get("start"), zone), _epoch(o.get("end"), zone)
    return out


def _shown(items, lay: dict) -> list:
    """The events a wall display shows: it hangs where everyone and every guest reads it, so
    the person it is signed in as says which calendars are on it (Customize; calendars_of: for all their devices, or
    for this one). The family's calendars are, but for those left out (wallCalendarsOff); a calendar of that person's
    own (own) is not, but for those put on it all the same (wallCalendarsOn)."""
    off, on = set(lay.get("wallCalendarsOff") or []), set(lay.get("wallCalendarsOn") or [])
    return [o for o in items or [] if (o.get("calendarId") in on if o.get("own") else o.get("calendarId") not in off)]


# ------------------------------------------------------------------ which calendars, device by device
# The person's choice of calendars (their setup's wallCalendarsOff and wallCalendarsOn, Customize › Wall) counts on
# every wall display of theirs. One device can have its own instead: {off: [family calendars left
# out], on: [calendars of their own shown]}, kept and set where the device is:
# - a wall display of its own, with the app password it signed in with (the state "user:<id>:walls": {app password
#   id: {calendars?}}, which also says which of the person's app passwords are wall displays: those that asked the
#   feed); set in Customize › Wall, under the person's choice (devices, set_device).
# The wall page of a browser has the setup of that browser ("This device only" in Customize). Not in the setup: that
# is handed from person to person and is the family's starting point, and a device is one person's.
CALENDARS_MOST = 200
_known: set = set()     # (person, app password) already written down as a wall display


def _walls_key(uid: int) -> str:
    return f"user:{int(uid)}:walls"


def _displays(uid: int) -> dict:
    v = layout._read(_walls_key(uid))
    return {k: x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}


def choice(v) -> dict | None:
    """A device's own choice of calendars as it is kept: None (as the person's), or {off, on}."""
    if v is None:
        return None
    ok = isinstance(v, dict) and not set(v) - {"off", "on"} and all(
        isinstance(v.get(k) or [], list) and len(v.get(k) or []) <= CALENDARS_MOST
        and all(type(i) is int and 0 < i < 2 ** 53 for i in v.get(k) or []) for k in ("off", "on"))
    if not ok:
        raise Invalid("calendars: nothing (as in Customize), or {off, on}: the ioCalendar calendar ids left out, and those of your own shown")
    return {k: sorted(set(v.get(k) or [])) for k in ("off", "on")}


def seen(user: dict) -> None:
    """A device that signed in with an app password asked the wall's feed: it is a wall display of its own, and is
    listed as one from now on (devices)."""
    pw = user.get("app_password")
    if not pw or (user["id"], pw["id"]) in _known:
        return
    with _lock:
        kept = _displays(user["id"])
        if str(pw["id"]) not in kept:
            # the ones whose app password was revoked since go as the list is written
            live = {str(p["id"]) for p in apppasswords.list_for(user["id"], apppasswords.HUB)}
            kept = {k: x for k, x in kept.items() if k in live} | {str(pw["id"]): {}}
            db.set_state(_walls_key(user["id"]), json.dumps(kept))
        _known.add((user["id"], pw["id"]))


def calendars_of(request) -> dict:
    """Which calendars the device that asks shows, as _shown reads it ({wallCalendarsOff, wallCalendarsOn}): its own
    choice when it has one, else the person's setup."""
    user = request.state.user
    own = None
    pw = user.get("app_password")
    if pw:
        own = (_displays(user["id"]).get(str(pw["id"])) or {}).get("calendars")
    if isinstance(own, dict):
        return {"wallCalendarsOff": own.get("off") or [], "wallCalendarsOn": own.get("on") or []}
    return layout.get(user["id"]) or {}


def devices(user: dict) -> list:
    """The person's wall displays of their own, each with its choices: [{id (its app password's), name,
    calendars: None (as the person's) or {off, on}, photos: None (as the person's) or as the setup's wallPhotos}]."""
    kept = _displays(user["id"])
    return [{"id": p["id"], "name": p["label"], "calendars": kept[str(p["id"])].get("calendars"), "photos": kept[str(p["id"])].get("photos")}
            for p in apppasswords.list_for(user["id"], apppasswords.HUB) if str(p["id"]) in kept]


def set_device(user: dict, pid: int, body: dict) -> dict:
    """Body: {calendars: null (as the person's) or {off, on}} and/or {photos: null (as the person's) or as the
    setup's wallPhotos}: that wall display's own choices; one not named stays. The list again."""
    body = body if isinstance(body, dict) else {}
    new = {}
    if "calendars" in body:
        new["calendars"] = choice(body["calendars"])
    if "photos" in body:
        try:
            new["photos"] = layout._wall_photos(body["photos"], True)
        except layout.Invalid as e:
            raise Invalid(str(e).replace("wallPhotos", "photos").replace("as the photo strip", "as in Customize"))
    with _lock:
        kept = _displays(user["id"])
        live = {str(p["id"]) for p in apppasswords.list_for(user["id"], apppasswords.HUB)}
        if str(pid) not in kept or str(pid) not in live:
            raise PairError(404, "No such wall display of yours")
        own = {k: x for k, x in (kept[str(pid)] | new).items() if x is not None}
        kept = {k: x for k, x in kept.items() if k in live} | {str(pid): own}
        db.set_state(_walls_key(user["id"]), json.dumps(kept))
    return {"devices": devices(user)}


def _own_photos(user: dict):
    """The photos of the device that asks, when it is a wall display with a choice of its own."""
    pw = user.get("app_password")
    return (_displays(user["id"]).get(str(pw["id"])) or {}).get("photos") if pw else None


def photos(request) -> dict:
    """What a wall display's photos can come from, for choosing on the display itself: {photos: its own choice (as
    the setup's wallPhotos) or None, person: what it shows without one (the person's, Customize), albums: [{id,
    name, n}], smart: [{id, name}] (ioPix's, as the person sees them)}."""
    user = request.state.user
    got = widgets.fetch(request, "iopix", "/api/suite/tile", {"kind": "albums"})
    return {"photos": _own_photos(user), "person": photo_kind(layout.get(user["id"]) or {}),
            "albums": got.get("albums") or [], "smart": got.get("smart") or []}


def set_photos(request, body: dict) -> dict:
    """Body: {photos: null (as the person's) or as the setup's wallPhotos}: the choice of the wall display that
    asks, which is one once it signed in with an app password of its own. What it can choose from, again."""
    user = request.state.user
    pw = user.get("app_password")
    if not pw:
        raise PairError(403, "Only a wall display of its own has photos of its own: yours are in Customize")
    seen(user)
    set_device(user, pw["id"], {"photos": (body or {}).get("photos")})
    return photos(request)


def _temp(v, imperial: bool):
    if v is None:
        return None
    return round(v * 9 / 5 + 32) if imperial else round(v)


def units_of(user: dict | None) -> str:
    """metric or imperial: the person's own choice (Customize), else what the weather is set up with."""
    own = layout.get(user["id"]).get("units") if user and user.get("id") else None
    return own or weather.settings()["units"]


def _weather(zone, units: str | None = None) -> dict | None:
    try:
        w = weather.current()
    except weather.WeatherError:
        return None
    if not w.get("enabled") or not w.get("current"):
        return None
    imp = (units or w.get("units")) == "imperial"
    u = "imperial" if imp else "metric"
    c = w["current"]
    hours = []
    now = time.time()
    for x in w.get("hourly") or []:
        t = _epoch(x.get("t"), zone)
        if t is None or t + 3600 <= now:
            continue
        hours.append({"t": t, "temp": _temp(x.get("temp"), imp), "icon": x.get("icon"), "rain": x.get("rain"),
                      "wet": bool(x.get("wet") or (x.get("rain") or 0) >= 50), "kind": x.get("kind") or None})
    days = [{"date": d.get("date"), "max": _temp(d.get("max"), imp), "min": _temp(d.get("min"), imp), "icon": d.get("icon"),
             "rain": d.get("rain"), "text": d.get("text")} for d in ((w.get("forecast") or {}).get("days") or [])]
    rain = None
    if hours:
        what = {"Rain": "Rain", "Snow": "Snow", "Ice": "Ice", "Mixed": "Sleet"}
        if hours[0]["wet"]:
            dry = next((x for x in hours if not x["wet"]), None)
            rain = {"what": what.get(hours[0]["kind"], "Rain"), "until": dry["t"] if dry else None}
        else:
            wet = next((x for x in hours if x["wet"]), None)
            rain = {"what": what.get(wet["kind"], "Rain"), "from": wet["t"]} if wet else None
    temp = (c.get("temp") or {}).get(u)
    return {"temp": round(temp) if temp is not None else None, "text": c.get("text"), "icon": c.get("icon"),
            "day": c.get("isDay") is not False, "place": w.get("location"), "stale": bool(w.get("stale")),
            "hours": hours[:12], "days": days[:5], "rain": rain, "at": weather.point()}


HA_TAP = {"light": "toggle", "switch": "toggle", "fan": "toggle", "input_boolean": "toggle", "humidifier": "toggle",
          "siren": "toggle", "automation": "toggle", "media_player": "toggle", "cover": "toggle", "lock": "toggle",
          "scene": "on", "script": "on", "button": "on", "input_button": "on"}


def _home(user: dict) -> dict | None:
    d = ha.home()
    if not d.get("enabled"):
        return None
    may = user.get("role") in ("editor", "admin")
    on = set(d.get("wall") or [])
    items = []
    for it in d.get("items") or []:
        if it["id"] not in on:
            continue
        tap = HA_TAP.get(it.get("domain")) if may and it.get("control") and it.get("state") != "unavailable" else None
        items.append({"id": it["id"], "name": it.get("name"), "text": it.get("text") or it.get("state"), "on": it.get("on"),
                      "domain": it.get("domain"), "tap": tap})
    return {"items": items[:12], "alerts": [{"name": a.get("name"), "text": a.get("text")} for a in (d.get("alerts") or [])[:3]],
            "error": d.get("error")}


def days(request, tz: str = "", start: str = "", count: int = 42) -> dict:
    """The calendar from one day on, for a month's grid: {days: [{date, items: [event as in the feed]}], more}; days
    with nothing on are left out. start: YYYY-MM-DD (else today in the zone); count: how many days, up to 45."""
    user = request.state.user
    zone_name = tz if _zone_ok(tz) else server_zone()
    zone = ZoneInfo(zone_name)
    try:
        first = dt.date.fromisoformat(start)
    except ValueError:
        first = dt.datetime.now(zone).date()
    count = max(1, min(int(count or 42), 45))
    got = widgets.fetch(request, "iocalendar", "/api/suite/tile", {"tz": zone_name, "kind": f"days:{first.isoformat()}:{count}"})
    me = _me(user)
    cal = calendars_of(request)
    out = [{"date": d.get("date"), "items": [_event(o, zone, me) for o in _shown(d.get("items"), cal)]} for d in got.get("days") or []]
    return {"days": [d for d in out if d["items"]], "more": got.get("more") or 0}


WEEK_EVENTS = 12   # as many events of the coming week as a wall's feed carries

def photo_kind(lay: dict, own: str | None = None) -> str:
    """Which photos: the display's own choice, else the person's for walls (wallPhotos: rediscover, onthisday,
    favorites, or albums and smart albums: album:<id>, smart:<id>, joined by commas), else the photo strip's (layout,
    else the home page's default); "off" still shows photos on the wall (rediscover)."""
    k = own or lay.get("wallPhotos") or lay.get("strip") or apps.photo_strip()
    k = str(k or "rediscover")
    if k == "off" or not layout.WALL_PHOTOS.fullmatch(k):
        return "rediscover"
    return k


def feed(request, tz: str = "") -> dict:
    """Everything the device draws, in one answer. Each part is None when its app is not there, not set up, or did not
    answer (errors says which and why), so one app down never blanks the wall."""
    user = request.state.user
    zone_name = tz if _zone_ok(tz) else server_zone()
    zone = ZoneInfo(zone_name)
    lay = layout.get(user["id"]) or {}
    cal = calendars_of(request)  # which calendars: this device's own choice, else the person's (lay)
    has = {t["key"] for t in apps.tiles(user)}
    pix = "iopix" in has
    bg = lay.get("wallBg") or ("photos" if pix else "sky")
    if bg == "photos" and not pix:
        bg = "sky"
    units = lay.get("units") or weather.settings()["units"]
    jobs = {}
    if "iocalendar" in has:
        jobs["today"] = lambda: widgets.fetch(request, "iocalendar", "/api/suite/tile", {"tz": zone_name, "n": 12})
        # the coming seven days, whole: what a wall leaves out must not take the place of what it shows (WEEK_EVENTS)
        tomorrow = dt.datetime.now(zone).date() + dt.timedelta(days=1)
        jobs["week"] = lambda: widgets.fetch(request, "iocalendar", "/api/suite/tile", {"tz": zone_name, "kind": f"days:{tomorrow.isoformat()}:7"})
    if "iocontact" in has:
        jobs["birthdays"] = lambda: widgets.fetch(request, "iocontact", "/api/suite/tile", {"tz": zone_name})
    if "iotask" in has:
        jobs["tasks"] = lambda: widgets.fetch(request, "iotask", "/api/suite/tile", {"tz": zone_name, "n": 8})
    if pix and bg == "photos":
        jobs["photos"] = lambda: widgets.fetch(request, "iopix", "/api/suite/tile", {"tz": zone_name, "kind": photo_kind(lay, _own_photos(user)), "n": 24})
    jobs["weather"] = lambda: _weather(zone, units)
    jobs["home"] = lambda: _home(user)
    got, errors = {}, {}
    me = _me(user)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        futs = {k: ex.submit(f) for k, f in jobs.items()}
        for k, f in futs.items():
            try:
                got[k] = f.result(timeout=widgets.TIMEOUT * 3 + 2)
            except widgets.Unavailable as e:
                errors[k] = str(e)
            except Exception as e:  # noqa: BLE001  one part failing leaves the rest
                errors[k] = type(e).__name__
    out = {"v": FEED_VERSION, "now": int(time.time()), "zone": {"name": zone_name, "posix": posix_tz(zone_name)},
           "units": units, "bg": bg, "every": lay.get("wallEvery") or layout.WALL_EVERY[1],
           "user": {"name": user.get("name"), "role": user.get("role")},
           "weather": got.get("weather"), "home": got.get("home"), "birthdays": None, "today": None, "todayMore": 0,
           "next": None, "days": None, "tasks": None, "photos": None, "errors": errors,
           "can": {"addTask": "iotask" in has, "addEvent": "iocalendar" in has and user.get("role") != "viewer",
                   "favorite": pix, "home": user.get("role") in ("editor", "admin"),
                   "ask": ha.assist_on()}}
    if got.get("birthdays"):
        out["birthdays"] = [{"name": b.get("name"), "in": b.get("in"), "label": b.get("label") or "birthday", "turns": b.get("turns")}
                            for b in got["birthdays"].get("items", []) if b.get("in") is not None and b["in"] <= 6][:6]
    if got.get("today"):
        t = got["today"]
        out["today"] = [_event(o, zone, me) for o in _shown(t.get("today"), cal)]
        out["todayMore"] = t.get("more") or 0
        out["next"] = _event(t["next"], zone, me) if _shown([t["next"]] if t.get("next") else [], cal) else None
    if got.get("week"):
        left = WEEK_EVENTS
        days_ = []
        for d in got["week"].get("days") or []:
            items = [_event(o, zone, me) for o in _shown(d.get("items"), cal)][:left]
            left -= len(items)
            if items:
                days_.append({"date": d.get("date"), "items": items})
        out["days"] = days_
        # a day with only events the wall leaves out has nothing more on it: what comes next is then the week's first
        if out["today"] == [] and out["next"] is None and days_:
            out["next"] = days_[0]["items"][0]
    if got.get("tasks"):
        t = got["tasks"]
        out["tasks"] = {"items": [{"id": x.get("id"), "title": str(x.get("title") or "")[:120], "late": bool(x.get("late")),
                                   "color": x.get("color"), "due": x.get("due"), "allDay": bool(x.get("allDay"))} for x in t.get("today") or []],
                        "more": t.get("more") or 0, "overdue": t.get("overdue") or 0}
    if got.get("photos"):
        p = got["photos"]
        items = p.get("items") or []
        # landscape ones first: the Tab5 hangs landscape
        items = sorted(items, key=lambda it: 0 if not (it.get("w") and it.get("h")) or it["w"] >= it["h"] else 1)
        out["photos"] = [{"id": str(it.get("id")), "year": it.get("year"), "yearsAgo": it.get("yearsAgo") if p.get("kind") == "onthisday" else None}
                         for it in items if it.get("id") is not None]
    return out


# ------------------------------------------------------------------ the photos, at the device's size

PHOTO_MAX = (1920, 1200)
_photos: "OrderedDict[tuple, bytes]" = OrderedDict()  # (photo id, w, h) -> JPEG, the last few
PHOTO_CACHE = 16
_plock = threading.Lock()


def photo(request, photo_id: str, w: int, h: int) -> bytes:
    """An ioPix photo cut to fill w × h (as the page's wall does: object-fit cover), as a baseline JPEG the device's
    decoder takes (no progressive, 4:2:0). The few last ones are kept, so a device that asks again is not slow."""
    w = max(64, min(int(w or 1280), PHOTO_MAX[0]))
    h = max(64, min(int(h or 720), PHOTO_MAX[1]))
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", photo_id or ""):
        raise widgets.Unavailable(404, "No such photo")
    key = (photo_id, w, h)
    with _plock:
        if key in _photos:
            _photos.move_to_end(key)
            return _photos[key]
    body, _ = widgets.image(request, "iopix", "photo", photo_id, "preview")
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(body))
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        im = ImageOps.fit(im, (w, h), Image.LANCZOS, centering=(0.5, 0.42))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82, progressive=False, optimize=False, subsampling=2)
    except Exception as e:  # noqa: BLE001  a file Pillow cannot read
        raise widgets.Unavailable(502, f"The photo could not be read ({type(e).__name__})")
    out = buf.getvalue()
    with _plock:
        _photos[key] = out
        while len(_photos) > PHOTO_CACHE:
            _photos.popitem(last=False)
    return out


# ------------------------------------------------------------------ the taps that change something

def task_done(request, task_id: str) -> dict:
    """Ticks off a task in ioTask, as the viewer."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(task_id)):
        raise widgets.Unavailable(404, "No such task")
    return widgets.fetch(request, "iotask", f"/api/tasks/{task_id}/complete", body={}) or {"ok": True}


def favorite(request, photo_id: str, on: bool) -> dict:
    """Adds a photo to (or takes it from) the viewer's ioPix favorites."""
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", photo_id or ""):
        raise widgets.Unavailable(404, "No such photo")
    pid = int(photo_id) if photo_id.isdigit() else photo_id
    widgets.fetch(request, "iopix", "/api/favorites", body={"ids": [pid], "on": bool(on)})
    return {"ok": True, "on": bool(on)}


def base_url(request) -> str:
    """Where people open the start page: its address for the pages (iosuite_shared.doors), whichever door the device
    asked at."""
    from iosuite_shared import doors
    return doors.base(doors.WEB, request, config.APP)

