"""The suite's weather in Tesserae: the start page's weather answered as Open-Meteo's forecast, at an address only
Tesserae has, and that address written into Tesserae's own weather widgets."""
import pytest

from iosuite_shared import credentials, links

from iostart.tesserae import api, config, keys, program, weather

START = {
    "enabled": True, "location": "Brooklyn", "units": "imperial",
    "current": {"text": "Mostly sunny", "icon": 2, "isDay": True, "temp": {"metric": 20.0, "imperial": 68.0},
                "feels": {"metric": 21.1, "imperial": 70.0}, "humidity": 48, "uv": 5,
                "wind": {"metric": 19.3, "imperial": 12.0}, "gust": {"metric": 33.8, "imperial": 21.0}, "windFrom": 270,
                "dew": {"metric": 8.9, "imperial": 48.0}, "pressure": 1016.3, "visibility": 16.1, "cloud": 20,
                "observed": "2026-06-03T14:20:00-04:00"},
    "forecast": {"headline": "Rain on Friday", "days": [
        {"date": "2026-06-03", "min": 14.0, "max": 24.0, "icon": 2, "rain": 10,
         "sunrise": "2026-06-03T05:26:00-04:00", "sunset": "2026-06-03T20:22:00-04:00"},
        {"date": "2026-06-04", "min": 15.0, "max": 26.5, "icon": 6, "rain": 25,
         "sunrise": "2026-06-04T05:26:00-04:00", "sunset": "2026-06-04T20:23:00-04:00"},
        {"date": "2026-06-05", "min": 13.0, "max": 19.0, "icon": 18, "rain": 90, "sunrise": None, "sunset": None}]},
    "hourly": [{"t": "2026-06-03T15:00:00-04:00", "icon": 2, "temp": 21.0, "rain": 5},
               {"t": "2026-06-03T16:00:00-04:00", "icon": 15, "temp": 20.0, "rain": 60},
               {"t": "2026-06-03T17:00:00-04:00", "icon": 99, "temp": 18.5, "rain": 40}],
}


@pytest.fixture()
def start(client, monkeypatch):
    """The start page, as the suite's reader gets its weather; `asked` counts the calls."""
    asked = []
    monkeypatch.setattr(config, "TZ", "")
    monkeypatch.setattr(links, "available", lambda provider: provider == "iostart")
    monkeypatch.setattr(links, "json", lambda reader, provider, path, **kw: asked.append((reader, provider, path)) or START)
    weather.forget()
    yield asked
    weather.forget()


def test_the_start_pages_weather_as_open_meteo_answers(start):
    a = weather.answer({"latitude": "52.52", "longitude": "13.41", "temperature_unit": "celsius", "forecast_days": "5"})
    assert start == [("iotesserae", "iostart", "/api/weather")]
    assert a["utc_offset_seconds"] == -4 * 3600 and (a["latitude"], a["longitude"]) == (52.52, 13.41)
    assert a["timezone"] == "Etc/GMT+4"         # no zone set for the suite: the place's fixed offset, for the clocks
    c = a["current"]
    assert c["time"] == "2026-06-03T14:20" and c["temperature_2m"] == 20.0 and c["apparent_temperature"] == 21.1
    assert c["weather_code"] == 1 and c["is_day"] == 1 and c["relative_humidity_2m"] == 48 and c["uv_index"] == 5
    assert c["wind_speed_10m"] == 19.3 and c["wind_gusts_10m"] == 33.8 and c["wind_direction_10m"] == 270
    assert c["dew_point_2m"] == 8.9 and c["pressure_msl"] == 1016.3 and c["cloud_cover"] == 20 and c["visibility"] == 16100
    d = a["daily"]
    assert d["time"] == ["2026-06-03", "2026-06-04", "2026-06-05"]
    assert d["temperature_2m_max"] == [24.0, 26.5, 19.0] and d["temperature_2m_min"] == [14.0, 15.0, 13.0]
    assert d["weather_code"] == [1, 3, 63] and d["precipitation_probability_max"] == [10, 25, 90]
    assert d["sunrise"] == ["2026-06-03T05:26", "2026-06-04T05:26", None] and d["sunset"][0] == "2026-06-03T20:22"
    h = a["hourly"]     # the hour it is comes first, as observed; an icon nobody knows has no code
    assert h["time"] == ["2026-06-03T14:00", "2026-06-03T15:00", "2026-06-03T16:00", "2026-06-03T17:00"]
    assert h["temperature_2m"] == [20.0, 21.0, 20.0, 18.5] and h["weather_code"] == [1, 1, 95, None]
    assert h["precipitation_probability"] == [5, 5, 60, 40]
    assert len({len(v) for v in d.values()}) == 1 and len({len(v) for v in h.values()}) == 1


def test_the_zone_is_the_suites_when_it_is_the_places(start, monkeypatch):
    import datetime as dt
    from zoneinfo import ZoneInfo
    monkeypatch.setattr(config, "TZ", "America/New_York")
    here = int(dt.datetime.now(ZoneInfo("America/New_York")).utcoffset().total_seconds())
    assert weather._zone(here) == "America/New_York" and weather._zone(3600) == "Etc/GMT-1" and weather._zone(0) == "Etc/GMT"
    assert weather._zone(19800) is None and weather._zone(None) is None      # a half-hour zone that is not the suite's


def test_in_the_units_the_widget_asks_for(start):
    a = weather.answer({"temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "forecast_days": "1"})
    assert a["current"]["temperature_2m"] == 68.0 and a["current"]["wind_speed_10m"] == 12.0 and a["current"]["dew_point_2m"] == 48.0
    assert a["daily"]["time"] == ["2026-06-03"] and a["daily"]["temperature_2m_max"] == [75.2] and a["daily"]["temperature_2m_min"] == [57.2]
    assert a["hourly"]["temperature_2m"] == [68.0, 69.8, 68.0, 65.3]
    assert weather.answer({"temperature_unit": "celsius", "wind_speed_unit": "kmh"})["current"]["wind_speed_10m"] == 19.3
    assert len(start) == 1      # a dashboard's widgets ask one after the other: the start page is asked once


def test_the_address_has_a_key_and_nothing_else_opens_it(client, start):
    k = weather.key()
    assert len(k) >= 20 and weather.key() == k and credentials.get("iotesserae", keys.WEATHER) == k
    client.cookies.clear()                  # Tesserae's widgets cannot sign in
    r = client.get(f"/api/tesserae/weather/{k}/v1/forecast?latitude=1&longitude=2&current=temperature_2m&timezone=auto")
    assert r.status_code == 200 and r.json()["current"]["temperature_2m"] == 20.0
    assert client.get("/api/tesserae/weather/not-the-key/v1/forecast").status_code == 404
    assert client.get("/api/tesserae/overview").status_code in (401, 403)


def test_without_weather_on_the_start_page_it_says_so(client, monkeypatch):
    weather.forget()
    monkeypatch.setattr(links, "available", lambda provider: True)
    monkeypatch.setattr(links, "json", lambda *a, **kw: {"enabled": False})
    r = client.get(f"/api/tesserae/weather/{weather.key()}/v1/forecast")
    assert r.status_code == 503 and r.json()["error"] is True and "start page" in r.json()["reason"]
    monkeypatch.setattr(links, "available", lambda provider: False)
    with pytest.raises(weather.Unavailable):
        weather.answer({})


SHIPPED = '''"""A weather widget of Tesserae's."""
def fetch(options, settings, *, ctx):
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={options['latitude']}"
    )
    return url
'''


DECLARES = '{"name": "Weather", "requires": [\n    "network:api.open-meteo.com"\n  ]}\n'     # two of the four say which hosts they call
PLAIN = '{"name": "Weather"}\n'


def _says(w):
    return DECLARES if w in ("weather_now", "weather_now_scenic") else PLAIN


@pytest.fixture()
def tesserae_home(client, tmp_path, monkeypatch):
    """A data folder with Tesserae's four weather widgets as it ships them, and answers they kept."""
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "WEATHER", True)
    monkeypatch.setattr(weather.shared, "HOST", "0.0.0.0")
    monkeypatch.setattr(weather.shared, "PORT", 8080)
    for w in weather.WIDGETS:
        (program.source() / "plugins" / w).mkdir(parents=True)
        (program.source() / "plugins" / w / "server.py").write_text(SHIPPED)
        (program.source() / "plugins" / w / "plugin.json").write_text(_says(w))
        (tmp_path / "data" / "plugins" / w).mkdir(parents=True)
        (tmp_path / "data" / "plugins" / w / "forecast_52.520_13.410_metric.json").write_text("{}")
    return tmp_path


def _file(w, name="server.py"):
    return (program.source() / "plugins" / w / name).read_text()


def test_tesseraes_weather_widgets_ask_the_suite_and_open_meteo_again(tesserae_home):
    out = weather.point()
    to = f"http://127.0.0.1:8080/tesserae/api/weather/{weather.key()}/v1/forecast"
    assert out == {"on": True, "files": list(weather.WIDGETS), "missing": [], "error": ""} and weather.address() == to
    for w in weather.WIDGETS:
        assert f'"{to}"' in _file(w) and weather.THEIRS not in _file(w)
        # the ones that say which hosts they call may call this machine (Tesserae refuses any other host)
        assert _file(w, "plugin.json") == _says(w).replace("network:api.open-meteo.com", "network:127.0.0.1")
        assert not list((tesserae_home / "data" / "plugins" / w).glob("*.json"))     # Open-Meteo's answers are not shown on
    # again, at every start: nothing changes, and what the widgets kept since stays
    kept = tesserae_home / "data" / "plugins" / "weather_now" / "now_1.000_2.000_metric.json"
    kept.write_text("{}")
    before = _file("weather_now")
    assert weather.point()["files"] == list(weather.WIDGETS) and _file("weather_now") == before and kept.exists()
    # a new key (the old one was read by somebody): the next start writes the new address
    keys.put(keys.WEATHER, "another-key-entirely", by="alex")
    weather.point()
    assert "another-key-entirely" in _file("weather_now") and to not in _file("weather_now")
    # the setting off: each file is as Tesserae shipped it
    assert weather.point(False) == {"on": False, "files": [], "missing": [], "error": ""}
    assert all(_file(w) == SHIPPED and _file(w, "plugin.json") == _says(w) for w in weather.WIDGETS) and not kept.exists()
    s = weather.state()
    assert s["on"] is False and s["place"] == ""


def test_where_tesserae_asks(tesserae_home, monkeypatch):
    k = weather.key()
    assert weather.address() == f"http://127.0.0.1:8080/tesserae/api/weather/{k}/v1/forecast"      # beside it, in a container too
    monkeypatch.setattr(weather.shared, "HOST", "192.168.1.20, ::1")
    assert weather.address() == f"http://[::1]:8080/tesserae/api/weather/{k}/v1/forecast"
    # a copy on one address of the network only: as the suite's other apps call it
    monkeypatch.setattr(weather.shared, "HOST", "192.168.1.20")
    monkeypatch.setattr(links, "addresses", lambda provider, door="web", here=True: [] if here else ["http://192.168.1.20:8080/tesserae"])
    assert weather.address() == f"http://192.168.1.20:8080/tesserae/api/weather/{k}/v1/forecast"
    monkeypatch.setattr(links, "addresses", lambda provider, door="web", here=True: [])
    monkeypatch.setattr(weather.suite, "local_url", lambda app, **kw: None)
    assert weather.address() is None
    out = weather.point()
    assert out["on"] is False and out["files"] == [] and "no address" in out["error"] and _file("weather_now") == SHIPPED


def test_a_widget_this_version_does_not_know_keeps_its_own_source(tesserae_home):
    other = SHIPPED.replace("https://api.open-meteo.com/v1/forecast", "https://api.example.com/v2/weather")
    (program.source() / "plugins" / "weather_hourly" / "server.py").write_text(other)
    (program.source() / "plugins" / "weather_now_scenic" / "server.py").unlink()
    # one that says which hosts it calls, and Open-Meteo's is not among them: left alone, or Tesserae would refuse its call
    (program.source() / "plugins" / "weather_now" / "plugin.json").write_text('{"requires": ["network:api.example.com"]}')
    out = weather.point()
    assert out["on"] and out["files"] == ["weather_forecast"] and out["missing"] == ["weather_now", "weather_hourly", "weather_now_scenic"]
    assert _file("weather_hourly") == other and _file("weather_now") == SHIPPED


def test_the_page_is_told(tesserae_home, start, monkeypatch):
    weather.point()
    monkeypatch.setattr(api.RUNNER, "state", lambda: {"stage": "off", "step": "", "error": "", "version": config.VERSION})
    w = api._overview()["weather"]
    assert w["wanted"] and w["on"] and w["place"] == "Brooklyn" and w["missing"] == [] and w["problem"] == ""
    # a Tesserae that runs elsewhere is not the suite's to change
    monkeypatch.setattr(api.client, "elsewhere", lambda: "http://tesserae.example.com:8765")
    assert api._overview()["weather"] is None
