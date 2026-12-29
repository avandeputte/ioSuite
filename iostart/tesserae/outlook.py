"""The start page's weather for the suite's weather widget in Tesserae (widgets_src/iosuite_weather):

    {place, units, now: {temp, feels, wind, windUnit, gust, humidity, uv, cond, code},
     today: {hi, lo, cond, code, rain, sunrise, sunset, air}, days: [{date, day, code, cond, hi, lo, rain}],
     hours: [{at, code, temp, rain}], warnings: [{event, severity}], headline, error}

Everything is in the start page's units, rounded as a wall shows it. `code` is a WMO weather code (iostart/tesserae/
weather.py: WMO), which is what the widget draws its icons from. Times are short local ones (6:45a, 3p).
"""
from __future__ import annotations

import datetime as dt

from iostart.tesserae import weather

DAYS, HOURS = 5, 12


def _clock(stamp, minutes: bool = True) -> str:
    try:
        t = dt.datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return ""
    h = t.hour % 12 or 12
    return f"{h}{f':{t.minute:02d}' if minutes and t.minute else ''}{'a' if t.hour < 12 else 'p'}"


def _whole(v):
    return None if not isinstance(v, (int, float)) or isinstance(v, bool) else round(v)


def build() -> dict:
    try:
        w = weather.source()
    except weather.Unavailable as e:
        return {"error": str(e), "place": "", "units": "metric", "now": None, "today": None, "days": [], "hours": [], "warnings": [],
                "headline": ""}
    imperial = w.get("units") == "imperial"
    unit = "imperial" if imperial else "metric"
    deg = (lambda c: None if _whole(c) is None else round(c * 9 / 5 + 32)) if imperial else _whole
    cur = w.get("current") or {}
    forecast = w.get("forecast") or {}
    days = []
    for d in (forecast.get("days") or [])[:DAYS]:
        try:
            day = dt.date.fromisoformat(str(d.get("date")))
        except ValueError:
            continue
        days.append({"date": day.isoformat(), "day": day.strftime("%a"), "code": weather.WMO.get(d.get("icon")), "cond": d.get("text") or "",
                     "hi": deg(d.get("max")), "lo": deg(d.get("min")), "rain": _whole(d.get("rain")),
                     "sunrise": _clock(d.get("sunrise")), "sunset": _clock(d.get("sunset")),
                     "air": ((d.get("air") or {}).get("category") or "")})
    first = days[0] if days else None
    today = first and {k: first[k] for k in ("hi", "lo", "cond", "code", "rain", "sunrise", "sunset", "air")}
    hours = [{"at": _clock(h.get("t"), minutes=False), "code": weather.WMO.get(h.get("icon")), "temp": deg(h.get("temp")),
              "rain": _whole(h.get("rain"))} for h in weather.ahead([h for h in w.get("hourly") or [] if isinstance(h, dict)])[:HOURS]]
    one = lambda k: _whole((cur.get(k) or {}).get(unit))  # noqa: E731
    now = {"temp": one("temp"), "feels": one("feels"), "wind": one("wind"), "gust": one("gust"), "windUnit": "mph" if imperial else "km/h",
           "humidity": _whole(cur.get("humidity")), "uv": _whole(cur.get("uv")), "cond": cur.get("text") or "",
           "code": weather.WMO.get(cur.get("icon"))} if cur else None
    warnings = [{"event": str(x.get("event") or "Weather warning"), "severity": str(x.get("severity") or "")}
                for x in ((w.get("warnings") or {}).get("items") or []) if isinstance(x, dict)][:3]
    return {"place": w.get("location") or "", "units": unit, "now": now, "today": today,
            "days": [{k: d[k] for k in ("date", "day", "code", "cond", "hi", "lo", "rain")} for d in days], "hours": hours,
            "warnings": warnings, "headline": forecast.get("headline") or "", "error": w.get("error") or ""}
