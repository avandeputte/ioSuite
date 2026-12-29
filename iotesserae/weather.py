"""The suite's weather in Tesserae: the start page's weather (its place, its source), answered as the service
Tesserae's own weather widgets ask.

Tesserae's four weather widgets (weather_now, weather_forecast, weather_hourly, weather_now_scenic) each fetch
Open-Meteo's forecast themselves, at an address written in their code, and the widgets built on them (the catalog's
Month Ahead reads weather_forecast) show what they got. So, for the Tesserae this machine runs:

    answer(query)   the start page's weather (GET /api/weather there, as the suite's reader) in the shape of
                    Open-Meteo's /v1/forecast: the parts those widgets read, in the units they ask for
    point()         before Tesserae starts, that one address in those four widgets is this app's own
                    (http://127.0.0.1:<the copy's port>/tesserae/api/weather/<key>/v1/forecast), and where a
                    widget's plugin.json says which hosts it may call, this machine in Open-Meteo's place; or all
                    of it Open-Meteo's again when the setting is off. The files as Tesserae shipped them are kept
                    beside the program, so the change is undone exactly

The place and the units' source are the start page's: the place set on a widget is not used (one must still be set,
Tesserae's widgets ask for it). The start page has five days and the next twelve hours; a widget that asks for more
gets those. A widget from the catalog that fetches a weather service itself keeps its own.
"""
import datetime as dt
import ipaddress
import logging
import secrets
import threading
import time
from urllib.parse import urlsplit

from iosuite_shared import config as shared, links, serve, suite

from iotesserae import config, keys, program

log = logging.getLogger("iotesserae.weather")
PROVIDER = "iostart"
THEIRS = "https://api.open-meteo.com/v1/forecast"   # as written in Tesserae's weather widgets
WIDGETS = ("weather_now", "weather_forecast", "weather_hourly", "weather_now_scenic")
KEEP_S = 120   # the start page keeps its own answers for minutes: this only spares it a call per widget of a dashboard
_lock = threading.Lock()
_kept = {"at": 0.0, "data": None}
_pointed = {"on": False, "files": [], "missing": [], "error": ""}

# AccuWeather's icon numbers (the start page's source) as the WMO weather codes Open-Meteo gives: only codes all four
# of Tesserae's widgets have a picture for (flurries are light snow, sleet and freezing rain are rain)
WMO = {1: 0, 2: 1, 3: 2, 4: 2, 5: 2, 6: 3, 7: 3, 8: 3, 11: 45, 12: 80, 13: 80, 14: 80, 15: 95, 16: 95, 17: 95, 18: 63,
       19: 71, 20: 71, 21: 71, 22: 73, 23: 73, 24: 73, 25: 63, 26: 63, 29: 73, 30: 0, 31: 0, 32: 1,
       33: 0, 34: 1, 35: 2, 36: 2, 37: 2, 38: 3, 39: 80, 40: 80, 41: 95, 42: 95, 43: 71, 44: 73}


class Unavailable(Exception):
    """The suite's weather cannot be given; str() says why."""


def key() -> str:
    """The secret in the address Tesserae asks at (made once, kept with the suite's keys and tokens)."""
    k = keys.get(keys.WEATHER)
    if not k:
        k = secrets.token_urlsafe(18)
        keys.put(keys.WEATHER, k)
    return k


def _here() -> str | None:
    """This app at this machine's own loopback address, when the copy listens there (on every address, or on
    loopback itself): Tesserae runs beside it, in a container too."""
    port, folder = shared.PORT, suite.folder_of(config.APP)
    if not port or not folder:
        return None
    for h in serve.hosts(shared.HOST):
        h = h.strip("[]")
        try:
            ip = ipaddress.ip_address("127.0.0.1" if h.lower() == "localhost" else h)
        except ValueError:
            continue
        if ip.is_unspecified or ip.is_loopback:
            return f"http://{'[::1]' if ip.version == 6 else '127.0.0.1'}:{port}/{folder}"
    return None


def address() -> str | None:
    """Where the Tesserae this machine runs asks: this app on this machine's own address, else as the suite's other
    apps would call it over the network (a copy that listens on one address of the network only)."""
    try:
        base = _here() or next(iter(links.addresses(config.APP, here=False)), None) or suite.local_url(config.APP)
    except Exception as e:  # noqa: BLE001  the shared database is away
        log.warning("weather: %s", e)
        base = None
    return f"{base.rstrip('/')}/api/weather/{key()}/v1/forecast" if base else None


# ---------------------------------------------------------------- the start page's weather, as Open-Meteo answers

def source() -> dict:
    """The start page's weather as its page gets it ({enabled, units, location, current, forecast, hourly})."""
    with _lock:
        if _kept["data"] is not None and time.time() - _kept["at"] < KEEP_S:
            return _kept["data"]
    if not links.available(PROVIDER):
        raise Unavailable("The start page is not one of this suite's apps")
    try:
        w = links.json(config.APP, PROVIDER, "/api/weather")
    except Exception as e:  # noqa: BLE001  it is away, or answered something else
        raise Unavailable(f"The start page does not answer ({e})") from None
    if not isinstance(w, dict) or not w.get("enabled"):
        raise Unavailable("The start page has no weather yet (its Settings › Weather: a place and a key)")
    with _lock:
        _kept.update(at=time.time(), data=w)
    return w


def forget() -> None:
    with _lock:
        _kept.update(at=0.0, data=None)


def _local(stamp) -> str | None:
    """An ISO time with its offset as Open-Meteo writes a local time: 2026-06-03T06:45."""
    try:
        return dt.datetime.fromisoformat(str(stamp)).strftime("%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None


def _offset(*stamps) -> int | None:
    for s in stamps:
        try:
            off = dt.datetime.fromisoformat(str(s)).utcoffset()
        except (TypeError, ValueError):
            continue
        if off is not None:
            return int(off.total_seconds())
    return None


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def ahead(hours: list) -> list:
    """The hours that are not over: the start page asks its source for the next twelve only every hour and a half,
    so the first of what it keeps can be an hour that has passed. An hour whose time cannot be read is kept."""
    now = _now()
    out = []
    for h in hours or []:
        try:
            t = dt.datetime.fromisoformat(str(h.get("t")))
            if t.tzinfo is not None and t + dt.timedelta(hours=1) <= now:
                continue
        except (AttributeError, TypeError, ValueError):
            pass
        out.append(h)
    return out


def _f(c) -> float | None:
    return None if c is None else round(c * 9 / 5 + 32, 1)


def _code(icon) -> int | None:
    return WMO.get(icon) if isinstance(icon, int) else None


def answer(query: dict) -> dict:
    """Open-Meteo's /v1/forecast for the start page's place: current, daily and hourly, each with the variables
    Tesserae's widgets read. `query`: the request's own (temperature_unit, wind_speed_unit, forecast_days, latitude,
    longitude: the last two are given back, not used)."""
    w = source()
    imperial = str(query.get("temperature_unit") or "").lower() == "fahrenheit"
    mph = str(query.get("wind_speed_unit") or "").lower() == "mph"
    deg = (lambda c: _f(c)) if imperial else (lambda c: c)
    cur, days, hours = w.get("current") or {}, (w.get("forecast") or {}).get("days") or [], ahead(w.get("hourly"))
    try:
        days = days[:max(1, min(16, int(query.get("forecast_days") or 7)))]
    except (TypeError, ValueError):
        pass
    unit = "imperial" if imperial else "metric"
    speed = "imperial" if mph else "metric"
    offset = _offset(cur.get("observed"), *(h.get("t") for h in hours), *(d.get("sunrise") for d in days))
    now = _local(cur.get("observed"))
    if now is None and offset is not None:
        now = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M")
    vis = cur.get("visibility")
    first = _local(hours[0].get("t")) if hours else None
    if now and first and now[:13] < first[:13] and (cur.get("temp") or {}).get("metric") is not None:
        # the start page's hours begin with the next one: the hour it is, as observed, comes first
        hours = [{"t": now[:13] + ":00", "temp": cur["temp"]["metric"], "icon": cur.get("icon"),
                  "rain": hours[0].get("rain")}, *hours]
    out = {
        "latitude": _num(query.get("latitude")), "longitude": _num(query.get("longitude")),
        "generationtime_ms": 0.0, "utc_offset_seconds": offset or 0, "timezone": _zone(offset), "timezone_abbreviation": "",
        "current": {
            "time": now, "interval": 900,
            "temperature_2m": (cur.get("temp") or {}).get(unit), "apparent_temperature": (cur.get("feels") or {}).get(unit),
            "weather_code": _code(cur.get("icon")), "is_day": 1 if cur.get("isDay", True) else 0,
            "relative_humidity_2m": cur.get("humidity"), "uv_index": cur.get("uv"),
            "wind_speed_10m": (cur.get("wind") or {}).get(speed), "wind_gusts_10m": (cur.get("gust") or {}).get(speed),
            "wind_direction_10m": cur.get("windFrom"), "dew_point_2m": (cur.get("dew") or {}).get(unit),
            "pressure_msl": cur.get("pressure"), "cloud_cover": cur.get("cloud"),
            "visibility": None if vis is None else round(vis * 1000),
        },
        "daily": {
            "time": [d.get("date") for d in days],
            "temperature_2m_max": [deg(d.get("max")) for d in days], "temperature_2m_min": [deg(d.get("min")) for d in days],
            "weather_code": [_code(d.get("icon")) for d in days],
            "precipitation_probability_max": [d.get("rain") for d in days],
            "sunrise": [_local(d.get("sunrise")) for d in days], "sunset": [_local(d.get("sunset")) for d in days],
            "uv_index_max": [cur.get("uv") if i == 0 else None for i in range(len(days))],
        },
        "hourly": {
            "time": [_local(h.get("t")) for h in hours],
            "temperature_2m": [deg(h.get("temp")) for h in hours],
            "precipitation_probability": [h.get("rain") for h in hours],
            "weather_code": [_code(h.get("icon")) for h in hours],
        },
    }
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _zone(offset):
    """A zone name for the place, which Tesserae's clocks go by: the suite's own when its offset now is the place's
    (the usual case: the house), else the fixed one of a whole-hour offset, else none (the offset is given too)."""
    if offset is None:
        return None
    if config.TZ:
        try:
            from zoneinfo import ZoneInfo
            here = dt.datetime.now(ZoneInfo(config.TZ)).utcoffset()
            if here is not None and int(here.total_seconds()) == offset:
                return config.TZ
        except Exception:  # noqa: BLE001  a name this machine does not know
            pass
    if offset % 3600 == 0 and abs(offset) <= 12 * 3600:
        return "Etc/GMT" + (f"{-offset // 3600:+d}" if offset else "")   # POSIX signs: Etc/GMT+5 is five hours behind UTC
    return None


# ---------------------------------------------------------------- the address in Tesserae's four widgets

GRANT = "network:api.open-meteo.com"   # in the plugin.json of the widgets that say which hosts they call


def _as_shipped(widget: str, name: str):
    return program.folder() / "as-shipped" / widget / name


def _shipped(widget: str) -> dict | None:
    """The widget's two files as Tesserae shipped them ({name: text}), kept beside the program the first time (the
    files are then still Tesserae's own), or None when they are not as this version of the suite knows them: the
    address once in its server.py, and Open-Meteo's host where its plugin.json says which hosts it calls."""
    here = program.source() / "plugins" / widget
    out = {}
    for name in ("server.py", "plugin.json"):
        kept = _as_shipped(widget, name)
        out[name] = (kept if kept.exists() else here / name).read_text(encoding="utf-8")
    declares = '"requires"' in out["plugin.json"]
    if out["server.py"].count(THEIRS) != 1 or (declares and out["plugin.json"].count(GRANT) != 1):
        return None
    for name, text in out.items():
        kept = _as_shipped(widget, name)
        if not kept.exists():
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(text, encoding="utf-8")
    return out


def point(on: bool = None) -> dict:
    """Make Tesserae's weather widgets ask here (`on`, the setting WEATHER by default) or Open-Meteo again. Done
    before Tesserae starts: a running one has read its files already. Returns, and keeps for state(), {on, files:
    the widgets changed, missing: the ones whose files are not as this version of the suite knows them, error}."""
    on = config.WEATHER if on is None else on
    to = address() if on else None
    out = {"on": bool(on and to), "files": [], "missing": [], "error": ""}
    if on and not to:
        out["error"] = "This copy has no address of its own to give Tesserae (its port)"
    host = urlsplit(to).hostname if to else ""
    for widget in WIDGETS:
        try:
            shipped = _shipped(widget)
            if shipped is None:
                out["missing"].append(widget)
                continue
            want = {"server.py": shipped["server.py"].replace(THEIRS, to), "plugin.json": shipped["plugin.json"].replace(GRANT, f"network:{host}")} if to else shipped
            changed = False
            for name, text in want.items():
                f = program.source() / "plugins" / widget / name
                if f.read_text(encoding="utf-8") != text:
                    f.write_text(text, encoding="utf-8")
                    changed = True
            if changed:
                _drop_kept_answers(widget)
            if to:
                out["files"].append(widget)
        except OSError as e:
            out["missing"].append(widget)
            log.warning("weather: %s: %s", widget, e)
    if out["missing"]:
        log.warning("weather: Tesserae's %s not as this version of the suite knows them: they keep their own source", ", ".join(out["missing"]))
    elif out["on"]:
        log.info("weather: Tesserae's weather widgets ask the suite")
    _pointed.update(out)
    return out


def _drop_kept_answers(widget: str) -> None:
    """The widget keeps each place's answer for ten minutes: one from the other source is not shown after a change."""
    for f in (config.HOME / "data" / "plugins" / widget).glob("*.json"):
        try:
            f.unlink()
        except OSError:
            pass


def state() -> dict:
    """For the app's page: whether Tesserae's widgets ask the suite, and whether the start page has weather to give."""
    out = {"wanted": bool(config.WEATHER), **_pointed, "place": "", "problem": ""}
    if out["on"]:
        try:
            out["place"] = source().get("location") or ""
        except Unavailable as e:
            out["problem"] = str(e)
    return out
