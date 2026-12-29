"""The views beside the wall (iostart/views.py): each one's data, already worded, as the wall displays ask it
(GET /api/trmnl/<view>), and which views a person has (GET /api/trmnl)."""
import datetime as dt
import json
from zoneinfo import ZoneInfo

from iostart import views, weather

TZ = "America/New_York"


def test_wording():
    d = dt.datetime(2026, 11, 19, 18, 0)
    assert views.clock(d, False) == "6 PM" and views.clock(d.replace(minute=5), False) == "6:05 PM" and views.clock(d, True) == "18:00"
    assert views.clock(d.replace(hour=0), False) == "12 AM"
    assert views.in_days(0) == "today" and views.in_days(1) == "tomorrow" and views.in_days(12) == "in 12 days" and views.in_days(-7) == "7 days ago"
    assert views.money(-2450, "USD") == "-$2,450.00" and views.money(9.5, "CHF") == "9.50 CHF"
    assert views.minutes(431) == "7 h 11 min" and views.minutes(45) == "45 min"
    assert [views.short(v) for v in (85.4, -701, 1000, 1234, 2450, 9960, 12000)] == ["85", "701", "1k", "1.2k", "2.5k", "10k", "12k"]
    # a calendar's or a list's colour as the ink of a colour screen nearest it; grays have none
    assert [views.ink(c) for c in ("#e53935", "#fb8c00", "#fdd835", "#7cb342", "#00897b", "#1e88e5", "#8e24aa", "#d81b60")] == [
        "red", "red", "yellow", "green", "blue", "blue", "blue", "red"]
    assert [views.ink(c) for c in ("#9e9e9e", "#000000", "#ffffff", None, "", "red", "#12")] == [""] * 7


def test_views(client, apps_answer):
    today = client.get(f"/api/trmnl/today?tz={TZ}").json()
    assert today["screen"] == "today" and today["weekday"] and today["updated"]
    first, ahead = today["list"][0], today["list"][1:]
    assert first["label"] == "Today \u00b7 1 late" and first["more"] == 0
    # the order of the start page's Today card: what is late, then what has an hour, then the tasks without one
    assert [(r["title"], r["when"]) for r in first["rows"]][0] == ("Pay the water bill", "Late") and first["rows"][0]["late"]
    assert first["rows"][1]["title"] == "Dinner" and first["rows"][1]["when"].endswith(("AM", "PM")) and first["rows"][1]["note"] == "@ Nan Xiang Dumpling"
    assert first["rows"][2] == {"title": "Take out the bins", "when": "To do", "note": "", "late": False, "ink": "blue"}
    # the coming days, each under its name: ioContact's birthday first, the events, ioTask's coming week on its day
    assert ahead[0]["label"].startswith("Tomorrow \u00b7 ")
    assert [(r["title"], r["when"], r["note"]) for r in ahead[0]["rows"]] == [("Ava", "Birthday", "\u00b7 turns 9"), ("Dentist", "9:30 AM", "")]
    assert ("Book flights", "To do") in [(r["title"], r["when"]) for g in ahead for r in g["rows"]]
    assert today["none"] == "Nothing planned or due today" and today["weather"] is None
    assert client.get(f"/api/trmnl/today?tz={TZ}&clock=24").json()["list"][1]["rows"][1]["when"] == "09:30"
    cal = client.get(f"/api/trmnl/calendar?tz={TZ}").json()
    assert cal["days"][0]["label"] == "Today" and cal["days"][1]["label"] == "Tomorrow" and cal["days"][1]["events"][0]["title"] == "Dentist"
    tasks = client.get(f"/api/trmnl/tasks?tz={TZ}").json()
    assert len(tasks["tasks"]) == 2 and tasks["overdue"] == 1
    docs = client.get(f"/api/trmnl/docs?tz={TZ}").json()
    assert docs["items"][0] == {"title": "Morgan's passport", "kind": "Passport", "who": "", "when": "Expired 7 days ago",
                                "date": docs["items"][0]["date"], "expired": True, "ink": "red"}
    assert docs["items"][1]["when"] == "Expires in 12 days" and docs["expired"] == 1 and docs["items"][1]["ink"] == "yellow"  # within a month
    health = client.get(f"/api/trmnl/health?tz={TZ}").json()
    assert health["steps"] == "1,000" and health["sleep"] == "7 h 11 min" and len(health["week"]) == 7
    assert health["rings"][0] == {"name": "Move", "ink": "red", "value": "180", "goal": "500", "unit": "kcal", "pct": 36}
    money = client.get(f"/api/trmnl/money?tz={TZ}").json()
    assert money["bills"] == [{"day": "Today", "name": "Con Edison", "amount": "$142.17"}] and money["behind"] == ["Chase"]
    # the graph: the week from today, what falls due each day against the heaviest day
    assert len(money["days"]) == 7 and money["days"][0] == {"day": dt.datetime.now(ZoneInfo(TZ)).strftime("%a"), "amount": "142", "pct": 100}
    assert all(d == {"day": d["day"], "amount": "", "pct": 0} for d in money["days"][1:])
    for d in (today, cal, tasks, docs, health, money):
        assert len(json.dumps(d).encode()) <= views.LIMIT
    assert client.get("/api/trmnl/nothing").status_code == 404


def test_a_view_with_an_app_away(client, apps_answer):
    table, _, _ = apps_answer
    del table[("iodocs", "/api/documents")]
    d = client.get("/api/trmnl/docs").json()
    assert d["items"] == [] and d["missing"]


def test_a_display_signs_in_with_an_app_password(client, apps_answer):
    pw = client.post("/api/auth/app-passwords", json={"label": "Wall"}).json()["password"]
    client.cookies.clear()
    assert client.get("/api/trmnl/tasks").status_code == 401
    r = client.get(f"/api/trmnl/tasks?tz={TZ}", headers={"Authorization": f"Bearer {pw}"})
    assert r.status_code == 200 and r.json()["tasks"][0]["title"] == "Take out the bins"


def test_weather_view(client, apps_answer, monkeypatch):
    """The start page's own weather as a screen: listed once the weather is set up, and until then it says where to."""
    from iostart.tests.test_widgets import _fake_accuweather
    off = client.get(f"/api/trmnl/weather?tz={TZ}").json()
    assert off["screen"] == "weather" and "Settings › Weather" in off["missing"] and off["hours"] == [] and off["days"] == []
    assert "weather" not in {x["key"] for x in client.get("/api/trmnl").json()["screens"]}
    fake = _fake_accuweather([])
    today = dt.datetime.now(dt.timezone.utc).astimezone(__import__("zoneinfo").ZoneInfo(TZ)).replace(minute=0, second=0, microsecond=0)

    def get(path, **params):  # the same answers, dated today so that they are still ahead
        a = fake(path, **params)
        if "daily" in path:
            a["DailyForecasts"] = [{**a["DailyForecasts"][0], "Date": (today + dt.timedelta(days=i)).isoformat(),
                                    "Day": {"Icon": 12 if i else 2, "IconPhrase": "Showers" if i else "Mostly sunny", "PrecipitationProbability": 60 if i else 5}} for i in range(5)]
        if "hourly" in path:
            a = [{**a[0], "DateTime": (today + dt.timedelta(hours=i + 1)).isoformat(), "Temperature": {"Value": 14.0 - i}} for i in range(12)]
        return a
    monkeypatch.setattr(weather, "_get", get)
    client.post("/api/weather/settings", json={"key": "abc", "units": "imperial", "locationKey": "349727", "locationName": "New York, United States"})
    assert "weather" in {x["key"] for x in client.get("/api/trmnl").json()["screens"]}
    w = client.get(f"/api/trmnl/weather?tz={TZ}").json()
    assert "missing" not in w and w["place"] == "New York" and w["temp"] == "68°" and w["text"] == "Sunny" and w["feels"] == "70°"
    assert w["icon"] == views.WX.index("sun") and w["wind"] == "6 mph" and w["humidity"] == "40%" and w["uv"] == "3"
    assert w["hi"] == "64°" and w["lo"] == "50°" and w["rain"] == "" and w["note"].startswith("Rain ")
    assert len(w["hours"]) == 8 and w["hours"][0]["icon"] == views.WX.index("rain") and w["hours"][0]["rain"] == "70%" and w["hours"][0]["time"].endswith(("AM", "PM"))
    ys = [h["y"] for h in w["hours"]]  # the curve: from the warmest hour (0) down to the coolest (100)
    assert ys[0] == 0 and ys[-1] == 100 and ys == sorted(ys)
    assert [d["day"] for d in w["days"]][0] == "Today" and len(w["days"]) == 5 and w["days"][0]["rain"] == "" and w["days"][1] | {"day": ""} == {
        "day": "", "icon": views.WX.index("rain"), "text": "Showers", "hi": "64°", "lo": "50°", "rain": "60%"}
    assert w["ink"] == "" and [h["ink"] for h in w["hours"]][:2] == ["", ""]  # neither cold nor hot: black on a colour screen
    assert [views.warmth(v, True) for v in (49, 50, 76, 77)] == ["blue", "", "", "red"] and [views.warmth(v, False) for v in (9, 10, 25, None)] == ["blue", "", "red", ""]
    assert len(json.dumps(views.fit(w)).encode()) <= views.LIMIT


def test_today_lists_what_the_card_lists(monkeypatch):
    """The Today screen from the wall's feed: a birthday from ioContact and ioCalendar's all-day event for it are one line,
    a task with an hour goes among the events by the hour, nothing today or this week shows the next event."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    z = ZoneInfo(TZ)
    now = dt.datetime(2026, 11, 19, 8, 5, tzinfo=z)
    at = lambda d, h, m=0: int(dt.datetime(2026, 11, d, h, m, tzinfo=z).timestamp())  # noqa: E731
    feed = {"today": [{"title": "Riley's dentist", "allDay": False, "s": at(19, 9, 30), "place": "Bayside Dental", "color": "#1e88e5"},
                      {"title": "Theo: no school", "allDay": True, "day": "2026-11-19", "place": ""}],
            "todayMore": 0, "next": None,
            "days": [{"date": "2026-11-21", "items": [{"title": "Grandma Joan's birthday", "allDay": True, "day": "2026-11-21", "place": ""},
                                                      {"title": "Soccer", "allDay": False, "s": at(21, 10), "place": ""}]}],
            "tasks": {"items": [{"title": "Sign the form", "due": "2026-11-19T15:00:00-05:00"}, {"title": "Call the plumber"}], "more": 2, "overdue": 0},
            "birthdays": [{"name": "Grandma Joan", "in": 2, "label": "birthday", "turns": 80}, {"name": "Ann & Rob", "in": 0, "label": "anniversary", "turns": 25}]}
    monkeypatch.setattr(views.wall, "feed", lambda request, tz="": feed)
    monkeypatch.setattr(views, "_ask", lambda request, key, **kw: {"week": [{"title": "Book flights", "due": "2026-11-24", "allDay": True}]})
    d = views._today(None, z, now, False)
    first = d["list"][0]
    assert first["label"] == "Today" and first["more"] == 2
    assert [(r["title"], r["when"]) for r in first["rows"]] == [("Ann & Rob", "Anniversary"), ("Theo: no school", "All day"), ("Riley's dentist", "9:30 AM"),
                                                                 ("Sign the form", "Due 3 PM"), ("Call the plumber", "To do")]
    assert [r["ink"] for r in first["rows"]] == ["red", "", "blue", "", ""]  # a date red, the calendar's colour, for a colour screen
    assert [g["label"] for g in d["list"][1:]] == ["Saturday \u00b7 Nov 21", "Tuesday \u00b7 Nov 24"]
    assert [(r["title"], r["note"]) for r in d["list"][1]["rows"]] == [("Grandma Joan", "\u00b7 turns 80"), ("Soccer", "")]
    feed.update(today=[], days=[], tasks={"items": [], "more": 0, "overdue": 0}, birthdays=[],
                next={"title": "Car service", "allDay": False, "s": at(30, 8), "place": ""})
    monkeypatch.setattr(views, "_ask", lambda request, key, **kw: {"week": []})
    d = views._today(None, z, now, False)
    assert len(d["list"]) == 1 and d["list"][0]["rows"][0]["title"] == "Car service" and d["list"][0]["rows"][0]["when"] == "Next"


def test_fit_under_the_limit():
    d = {"screen": "tasks", "tasks": [{"title": "x" * 70, "when": ""} for _ in range(200)], "more": 0}
    out = views.fit(d)
    assert len(json.dumps(out).encode()) <= views.LIMIT and out["more"] == 200 - len(out["tasks"])
    rows = lambda n: [{"title": "y" * 70, "when": "To do", "note": "", "late": False} for _ in range(n)]  # noqa: E731
    d = {"screen": "today", "list": [{"label": "Today", "rows": rows(30), "more": 0}, {"label": "Tomorrow", "rows": rows(30), "more": 0},
                                     {"label": "Saturday", "rows": rows(30), "more": 0}]}
    out = views.fit(d)  # the furthest days give way first, today's own lines never
    assert len(json.dumps(out).encode()) <= views.LIMIT and len(out["list"][0]["rows"]) == 30 and len(out["list"]) == 2 and 0 < len(out["list"][1]["rows"]) < 30


def test_nothing_of_trmnl_is_left(client):
    """The views are all that answers under the old name: no device server, no plugin files, no settings."""
    assert set(client.get("/api/trmnl").json()) == {"screens"}
    for path in ("/api/display", "/api/setup", "/api/current_screen", "/api/trmnl/today/plugin.zip", "/api/trmnl/devices/1/preview.png", "/api/trmnl/tesserae"):
        assert client.get(path).status_code in (404, 405), path
    assert client.put("/api/trmnl", json={"tz": "UTC"}).status_code == 405
