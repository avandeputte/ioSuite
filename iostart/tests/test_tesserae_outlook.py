"""The start page's weather for the suite's weather widget in Tesserae, at an address only Tesserae has."""
import io
import json
import tarfile

import pytest

from iosuite_shared import links

from iostart.tesserae import config, outlook, weather, widgets

from .test_tesserae_weather import START


@pytest.fixture()
def start(client, monkeypatch):
    """The start page, as the suite's reader gets its weather."""
    monkeypatch.setattr(config, "TZ", "")
    monkeypatch.setattr(links, "available", lambda provider: provider == "iostart")
    monkeypatch.setattr(links, "json", lambda reader, provider, path, **kw: START)
    weather.forget()
    yield
    weather.forget()


def test_today_the_hours_and_the_days_in_the_start_pages_units(start):
    w = outlook.build()
    assert w["place"] == "Brooklyn" and w["units"] == "imperial" and w["headline"] == "Rain on Friday" and w["error"] == ""
    assert w["now"] == {"temp": 68, "feels": 70, "wind": 12, "gust": 21, "windUnit": "mph", "humidity": 48, "uv": 5,
                        "cond": "Mostly sunny", "code": 1}
    assert w["today"] == {"hi": 75, "lo": 57, "cond": "", "code": 1, "rain": 10, "sunrise": "5:26a", "sunset": "8:22p", "air": ""}
    assert [(d["day"], d["hi"], d["lo"], d["rain"], d["code"]) for d in w["days"]] == [("Wed", 75, 57, 10, 1), ("Thu", 80, 59, 25, 3), ("Fri", 66, 55, 90, 63)]
    assert w["hours"] == [{"at": "3p", "code": 1, "temp": 70, "rain": 5}, {"at": "4p", "code": 95, "temp": 68, "rain": 60},
                          {"at": "5p", "code": None, "temp": 65, "rain": 40}]
    assert w["warnings"] == []


def test_metric_and_the_warnings(start, monkeypatch):
    there = {**START, "units": "metric", "warnings": {"items": [{"event": "Winter Storm Watch", "severity": "Severe", "text": "long"}]}}
    monkeypatch.setattr(links, "json", lambda reader, provider, path, **kw: there)
    weather.forget()
    w = outlook.build()
    assert w["today"]["hi"] == 24 and w["now"]["temp"] == 20 and w["now"]["windUnit"] == "km/h" and w["hours"][0]["temp"] == 21
    assert w["warnings"] == [{"event": "Winter Storm Watch", "severity": "Severe"}]


def test_without_weather_on_the_start_page_it_says_so(client, monkeypatch):
    monkeypatch.setattr(links, "available", lambda provider: False)
    weather.forget()
    w = outlook.build()
    assert "start page" in w["error"] and w["today"] is None and w["days"] == [] and w["hours"] == []


def test_the_address_has_the_suites_key(client, start):
    assert client.get("/api/tesserae/widget/nope/weather").status_code == 404
    client.cookies.clear()                      # Tesserae has no sign-in to give
    r = client.get(f"/api/tesserae/widget/{weather.key()}/weather")
    assert r.status_code == 200 and r.json()["today"]["hi"] == 75


def test_the_widget_as_tesserae_takes_it():
    assert "iosuite_weather" in widgets.NAMES
    with tarfile.open(fileobj=io.BytesIO(widgets.archive("iosuite_weather", {"url": "http://127.0.0.1:1/x"})), mode="r:gz") as tar:
        names = set(tar.getnames())
        manifest = json.load(tar.extractfile("iosuite_weather/plugin.json"))
    assert {"iosuite_weather/plugin.json", "iosuite_weather/server.py", "iosuite_weather/client.js", "iosuite_weather/link.json",
            "iosuite_weather/static/fonts/archivo-normal-500_900.woff2"} <= names
    assert manifest["render"]["dither"] == "none" and {o["name"]: o["default"] for o in manifest["cell_options"]}["current"] is False


def test_an_hour_that_is_over_is_not_shown(start, monkeypatch):
    """The start page keeps its hours for an hour and a half: at 4:29 the hour of 3 o'clock is gone, 4 o'clock is on."""
    import datetime as dt
    from iostart.tesserae import weather
    monkeypatch.setattr(weather, "_now", lambda: dt.datetime(2026, 6, 3, 20, 29, tzinfo=dt.timezone.utc))
    assert [h["at"] for h in outlook.build()["hours"]] == ["4p", "5p"]
    kept = weather.ahead([{"t": "2026-06-03T15:00:00-04:00"}, {"t": "2026-06-03T16:00:00-04:00"}, {"t": "?"}, {}])
    assert kept == [{"t": "2026-06-03T16:00:00-04:00"}, {"t": "?"}, {}]   # one whose time cannot be read is kept
