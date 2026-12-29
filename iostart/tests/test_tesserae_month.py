"""The suite's month for Tesserae: ioCalendar's days and the start page's weather as the ioSuite Month Ahead widget
takes them, at an address only Tesserae has, and the widget put into Tesserae."""
import datetime as dt
import io
import json
import tarfile

import pytest

from iosuite_shared import links

from iostart.tesserae import client as tesserae, config, month, start as page, weather, widgets

from iostart.tests.tesserae_sample import START

AVA = {"name": "Ava Calloway", "initials": "AC", "color": "#e8336d"}
THEO = {"name": "Theo Calloway", "initials": "", "color": "#f57c00"}


@pytest.fixture()
def suite(client, monkeypatch):
    """ioCalendar and the start page, as the suite's reader gets them; `asked` has the paths."""
    asked = []
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    at = lambda d, hm: f"{(monday + dt.timedelta(days=d)).isoformat()}T{hm}:00"  # noqa: E731
    days = [
        {"date": at(1, "00:00")[:10], "items": [
            {"title": "Piano lesson", "start": at(1, "16:30"), "end": at(1, "17:15"), "allDay": False, "color": "#8e44d6",
             "calendar": "Family", "who": [AVA]},
            {"title": "Ava Calloway's birthday", "start": at(1, "00:00")[:10], "allDay": True, "color": "#e0426a", "calendar": "Birthdays", "who": []},
            {"title": "Breakfast", "start": at(1, "07:00"), "allDay": False, "color": "#8e44d6", "calendar": "Family", "who": []},
            {"title": "Staff day", "start": at(1, "09:00"), "allDay": False, "color": "#0b8a9e", "calendar": "School", "who": [THEO]}]},
        {"date": at(3, "00:00")[:10], "items": [
            {"title": "Coast weekend", "start": at(3, "00:00")[:10], "end": at(6, "00:00")[:10], "allDay": True,
             "color": "#8e44d6", "calendar": "Family", "who": [AVA, THEO]}]},
    ]

    def answer(reader, provider, path, **kw):
        asked.append((provider, path))
        return {"days": days, "more": 0}

    monkeypatch.setattr(config, "TZ", "")
    monkeypatch.setattr(links, "available", lambda provider: True)
    monkeypatch.setattr(links, "json", answer)
    monkeypatch.setattr(page, "weather", lambda: START)
    weather.forget()
    yield {"asked": asked, "monday": monday}
    weather.forget()


def test_the_month_has_the_events_with_who_they_are_for(suite):
    m = month.build({"weeks": "6"})
    monday = suite["monday"]
    assert len(m["days"]) == 42 and m["days"][0]["date"] == monday.isoformat() and m["days"][m["today"]]["is_today"]
    assert ("iocalendar", f"/api/suite/tile?tz=&kind=days%3A{monday.isoformat()}%3A42") in suite["asked"]
    tue = m["days"][1]["events"]
    assert (tue[0]["summary"], tue[0]["birthday"], tue[0]["all_day"]) == ("Ava Calloway", True, True)   # a cake says the rest
    tue = tue[1:]
    assert [(e["summary"], e["time"], e["birthday"]) for e in tue] == [("Breakfast", "7a", False), ("Staff day", "9a", False), ("Piano lesson", "4:30p", False)]
    assert tue[2]["who"] == [{"name": "Ava Calloway", "initials": "AC", "colour": "#e8336d"}] and tue[0]["who"] == []
    assert tue[1]["who"][0]["initials"] == "T"                  # no initials given: the first letter of the name
    coast = [[(e["summary"], e["continued"]) for e in m["days"][i]["events"]] for i in (3, 4, 5, 6)]
    assert coast == [[("Coast weekend", False)], [("Coast weekend", True)], [("Coast weekend", True)], []]


def test_a_birthday_is_the_name_alone():
    assert month._birthday("Ava Calloway's birthday") == ("Ava Calloway", True)
    assert month._birthday("Theo\u2019s Birthday (9)") == ("Theo (9)", True) and month._birthday("Grandma birthday") == ("Grandma", True)
    assert month._birthday("Birthday party at the pool") == ("Birthday party at the pool", False)
    assert month._birthday("Ava Calloway: Anniversary") == ("Ava Calloway: Anniversary", False)


def test_weeks_week_start_and_calendars_are_the_widgets_to_choose(suite):
    assert len(month.build({})["days"]) == 35 and len(month.build({"weeks": "4"})["days"]) == 28
    assert len(month.build({"weeks": "9"})["days"]) == 35 and len(month.build({"weeks": "x"})["days"]) == 35
    sunday = month.build({"week_start": "sunday"})
    assert dt.date.fromisoformat(sunday["days"][0]["date"]).weekday() == 6 and sunday["days"][0]["weekday"] == 0
    school = month.build({"calendars": " school "})
    assert [e["summary"] for d in school["days"] for e in d["events"]] == ["Staff day"]


def test_the_weather_is_the_start_pages_in_its_units(suite):
    m = month.build({})
    assert m["units"] == "imperial" and m["place"] == "Brooklyn"
    assert m["now"] == {"temp": 68, "feels": 70, "wind": 12, "windUnit": "mph", "humidity": 48, "cond": "Mostly sunny", "code": 1}
    assert m["error"] == ""


def test_without_the_calendar_or_the_weather_it_still_draws(suite, monkeypatch):
    monkeypatch.setattr(links, "available", lambda provider: False)
    monkeypatch.setattr(page, "weather", lambda: {"enabled": False})
    weather.forget()
    m = month.build({})
    assert len(m["days"]) == 35 and m["now"] is None and m["ahead"] == [] and "ioCalendar" in m["error"]
    assert all(d["events"] == [] and d["wx"] is None for d in m["days"])


def test_the_address_has_the_suites_key(client, suite):
    k = weather.key()
    client.cookies.clear()                  # a widget's server part cannot sign in
    r = client.get(f"/api/tesserae/widget/{k}/month?weeks=4")
    assert r.status_code == 200 and len(r.json()["days"]) == 28
    assert client.get("/api/tesserae/widget/not-the-key/month").status_code == 404


def test_the_widget_goes_into_tesserae_once_per_version_and_address(tmp_path, monkeypatch):
    sent, have = [], {}

    def ask(method, path, raw=None, **kw):
        if method == "GET":
            return {"widgets": [{"id": k, "version": v} for k, v in have.items()]}
        sent.append((path, raw))
        name = path.split("id=")[1]
        have[name] = widgets.version(name)
        return {"ok": True}

    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(tesserae, "ask", ask)
    monkeypatch.setattr(weather, "key", lambda: "the-key")
    monkeypatch.setattr(weather, "address", lambda: "http://127.0.0.1:8080/api/tesserae/weather/the-key/v1/forecast")
    assert widgets.install() == list(widgets.NAMES) and sent[0][0] == "/widgets/install?id=iosuite_month"
    with tarfile.open(fileobj=io.BytesIO(sent[0][1]), mode="r:gz") as tar:
        names = tar.getnames()
        to = json.load(tar.extractfile("iosuite_month/link.json"))
    assert to == {"url": "http://127.0.0.1:8080/api/tesserae/widget/the-key"}
    assert {"iosuite_month/plugin.json", "iosuite_month/server.py", "iosuite_month/client.js"} <= set(names)
    assert any(n.startswith("iosuite_month/static/fonts/") for n in names)
    assert widgets.install() == [] and len(sent) == len(widgets.NAMES)           # it is there, and asks at the same address
    monkeypatch.setattr(weather, "address", lambda: "http://127.0.0.1:9000/api/tesserae/weather/the-key/v1/forecast")
    assert widgets.install() == list(widgets.NAMES)             # another port: installed again with the new address
    have.clear()
    assert widgets.install() == list(widgets.NAMES)             # a new Tesserae has none
    monkeypatch.setattr(weather, "address", lambda: None)
    assert widgets.install() == []


def test_an_event_of_several_days_sits_in_the_same_row_on_each_of_its_days():
    long = lambda name, start, n: {"summary": name, "_at": -1, "_long": (start, -n, name.lower(), name)}  # noqa: E731
    one = lambda name: {"summary": name, "_at": -1, "_long": None}  # noqa: E731
    timed = {"summary": "Eye doctor", "_at": 960, "_long": None}
    trip, visit = long("Trip", "2027-01-06", 3), long("Visit James", "2027-01-08", 3)
    week = [[], [], [trip], [trip], [trip, one("Inspection"), visit, timed], [visit], [visit, one("Market")]]
    lanes = month._lanes(week)
    assert lanes == {trip["_long"]: 0, visit["_long"]: 1}
    rows = [[e.get("summary", "") for e in month._in_lanes(sorted(d, key=lambda e: (e["_at"], e["summary"].lower())), lanes)] for d in week]
    assert rows[4] == ["Trip", "Visit James", "Inspection", "Eye doctor"]
    assert rows[5] == ["", "Visit James"]                       # the row above is kept free
    assert rows[6] == ["", "Visit James", "Market"]             # the day's own events come below
    assert rows[2] == ["Trip"] and rows[0] == []


def test_a_recycling_night_typed_as_people_type_dates_sets_the_fortnight():
    import importlib.util
    from datetime import date
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("iosuite_month_server", Path(widgets.__file__).parent / "widgets_src" / "iosuite_month" / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    for typed in ("2026-12-21", "12/21/2026", "12/21/26", "21.12.2026", "21/12/2026", " 12-21-2026 "):
        assert server.read_date(typed) == date(2026, 12, 21), typed
    assert server.read_date("soon") is None and server.read_date("13/13/2026") is None and server.read_date("") is None
    days = [{"date": date(2026, 12, 28 + i).isoformat() if i < 4 else date(2027, 1, i - 3).isoformat()} for i in range(21)]
    out = server.build({"days": days}, {"bin_day": "1", "recycling": "fortnightly", "recycling_from": "12/21/2026"})
    bins = {d["date"]: d["bins"] for d in out["days"] if d["bins"]}
    assert bins == {"2026-12-28": ["trash"], "2027-01-04": ["trash", "recycle"], "2027-01-11": ["trash"]}
