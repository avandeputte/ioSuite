"""The wall display on a device (iostart/wall.py): its pairing, its feed, its photos and its taps. The apps are stood in for
by their own providers over a table (conftest.via_providers); no network."""
import datetime as dt
import io

import pytest
from zoneinfo import ZoneInfo

from iosuite_shared import apppasswords, users

from iostart import wall, widgets
from conftest import via_providers


@pytest.fixture()
def apps_answer(monkeypatch):
    table, asked, sent = {}, [], []
    monkeypatch.setattr(widgets, "fetch", via_providers(table, asked, sent))
    wall.forget()
    return table, asked, sent


def _pair(client, label="Kitchen wall"):
    c = client.post("/api/wall/pair", json={"label": label})
    assert c.status_code == 200, c.text
    return c.json()


def test_pairing(client):
    p = _pair(client)
    assert len(p["code"]) == 8 and p["approveUrl"].endswith(f"/#/pair/{p['code']}") and p["every"] == 3
    # nobody approved yet: the device waits; the code is not found by the poll's own token by mistake
    cookies = dict(client.cookies)
    client.cookies.clear()
    assert client.get(f"/api/wall/pair/{p['token']}").status_code == 202
    assert client.get("/api/wall/pair/code/" + p["code"]).status_code == 401  # approving takes a signed-in person
    assert client.get("/api/wall/pair/nonsense").status_code == 404
    client.cookies.update(cookies)
    info = client.get("/api/wall/pair/code/" + p["code"].lower()).json()  # typed in lower case, with a dash: still it
    assert info["label"] == "Kitchen wall"
    assert client.post(f"/api/wall/pair/code/{p['code'][:4]}-{p['code'][4:]}").json() == {"ok": True, "label": "Kitchen wall"}
    assert client.post(f"/api/wall/pair/code/{p['code']}").status_code == 404  # once
    client.cookies.clear()
    got = client.get(f"/api/wall/pair/{p['token']}").json()
    assert got["name"] == "alex" and got["password"].startswith("iostart-")
    assert client.get(f"/api/wall/pair/{p['token']}").status_code == 404  # handed over once
    # the password signs the device in as alex, and Settings › Account lists it under the device's name
    h = {"Authorization": f"Bearer {got['password']}"}
    assert client.get("/api/me/layout", headers=h).status_code == 200
    alex = users.find("alex")
    assert [x["label"] for x in apppasswords.list_for(alex["id"], "iostart")] == ["Kitchen wall"]


def test_pairing_limits(client, monkeypatch):
    for _ in range(wall.PAIR_MAX + 5):
        _pair(client)
    assert len(wall._pairs) == wall.PAIR_MAX
    p = _pair(client, "  ")
    assert wall._pairs[p["token"]]["label"] == "Wall display"
    monkeypatch.setattr(wall.time, "time", lambda: 10 ** 10)
    assert client.get(f"/api/wall/pair/{p['token']}").status_code == 404  # expired


def test_posix_tz():
    assert wall.posix_tz("America/New_York") == "EST5EDT,M3.2.0,M11.1.0"
    assert wall.posix_tz("Europe/Brussels") == "CET-1CEST,M3.5.0,M10.5.0/3"
    assert wall.posix_tz("UTC") in ("UTC0", "<UTC>0")
    assert wall.server_zone()


def test_feed(client, apps_answer):
    table, asked, _ = apps_answer
    zone = dt.timezone(dt.timedelta(hours=-5))
    now = dt.datetime.now(dt.timezone.utc).astimezone(zone)
    soon = now + dt.timedelta(hours=1)
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 1, "color": "#963522"}]}
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [
        {"calendarId": 1, "title": "Dinner", "start": soon.isoformat(), "end": (soon + dt.timedelta(hours=2)).isoformat(), "allDay": False,
         "location": "Nan Xiang Dumpling, 38-12 Prince St, Flushing"}]}
    table[("iotask", "/api/lists")] = {"items": [{"id": 3, "color": "#2266aa"}]}
    table[("iotask", "/api/tasks")] = lambda p: {"items": [{"id": 41, "title": "Take out the bins", "due": now.date().isoformat(), "dueAllDay": True, "listId": 3}]
                                                if p.get("due") == "today" else []}
    table[("iocontact", "/api/upcoming")] = {"items": [{"contactId": 5, "fn": "Ava", "label": "birthday", "turns": 9, "inDays": 1, "date": "x"},
                                                       {"contactId": 6, "fn": "Far", "label": "birthday", "inDays": 20, "date": "y"}]}
    table[("iopix", "/api/random")] = {"id": [7, 8], "ts": [None, None], "w": [600, 1600], "h": [900, 900]}
    d = client.get("/api/wall/feed?tz=America/New_York").json()
    assert d["v"] == 1 and d["zone"] == {"name": "America/New_York", "posix": "EST5EDT,M3.2.0,M11.1.0"}
    assert d["bg"] == "photos" and d["every"] == 60 and d["user"]["name"] == "alex"
    ev = d["today"][0]
    assert ev["title"] == "Dinner" and ev["place"] == "Nan Xiang Dumpling" and ev["s"] == int(soon.timestamp()) and ev["color"] == "#963522"
    assert "who" not in ev and "notes" not in ev  # nothing more to say of it
    assert d["tasks"]["items"] == [{"id": 41, "title": "Take out the bins", "late": False, "color": "#2266aa", "due": now.date().isoformat(), "allDay": True}]
    assert d["birthdays"] == [{"name": "Ava", "in": 1, "label": "birthday", "turns": 9}]  # the next week only
    assert [p["id"] for p in d["photos"]] == ["8", "7"]  # landscape first
    assert d["weather"] is None and d["home"] is None  # neither set up
    assert d["can"] == {"addTask": True, "addEvent": True, "favorite": True, "home": True, "ask": False}
    assert all(p.get("tz") == "America/New_York" for _, path, p, _ in asked if path == "/api/tasks")
    # an app that does not answer leaves the rest
    del table[("iotask", "/api/tasks")]
    d = client.get("/api/wall/feed").json()
    assert d["tasks"] is None and "tasks" in d["errors"] and d["today"][0]["title"] == "Dinner"


def test_feed_weather_in_the_person_s_units(client, apps_answer, monkeypatch):
    from iostart import weather
    monkeypatch.setattr(weather, "current", lambda: {
        "enabled": True, "units": "metric", "location": "Home", "current": {"temp": {"metric": 20.2, "imperial": 68.4}, "text": "Sunny"},
        "hourly": [], "forecast": {"days": [{"date": "2026-11-22", "max": 20, "min": 10}]}})
    d = client.get("/api/wall/feed").json()
    assert d["units"] == "metric" and d["weather"]["temp"] == 20 and d["weather"]["days"][0]["max"] == 20
    assert client.put("/api/me/layout", json={"units": "imperial"}).status_code == 200  # Customize: the weather in °F
    d = client.get("/api/wall/feed").json()
    assert d["units"] == "imperial" and d["weather"]["temp"] == 68 and d["weather"]["days"][0] == {
        "date": "2026-11-22", "max": 68, "min": 50, "icon": None, "rain": None, "text": None}
    assert wall.units_of({"id": users.find("alex")["id"]}) == "imperial" and wall.units_of(None) == "metric"


def test_feed_background_and_photo_kind(client, apps_answer):
    table, asked, _ = apps_answer
    table[("iopix", "/api/random")] = {"id": [], "ts": []}
    assert client.put("/api/me/layout", json={"wallBg": "black"}).status_code == 200
    d = client.get("/api/wall/feed").json()
    assert d["bg"] == "black" and d["photos"] is None and not any(k == "iopix" for k, *_ in asked)
    assert wall.photo_kind({"strip": "off"}) == "rediscover" and wall.photo_kind({"wallPhotos": "album:12"}) == "album:12"
    assert wall.photo_kind({"wallPhotos": "x;y"}) == "rediscover"
    assert wall.photo_kind({"wallPhotos": "album:12,smart:3"}) == "album:12,smart:3"
    assert wall.photo_kind({"wallPhotos": "album:12"}, "favorites") == "favorites"  # the display's own before the person's


def test_one_device_shows_photos_of_its_own(client, apps_answer):
    """The person's choice of photos (Customize, wallPhotos: one kind, or several albums and smart albums) counts on
    all their wall displays, until one of them picks its own, on the display itself: that display alone then asks
    ioPix for those, and gives the choice back by picking nothing."""
    table, asked, _ = apps_answer
    table[("iopix", "/api/state")] = {"albums": [{"id": 4, "name": "Summer", "n": 31}, {"id": 7, "name": "Art", "n": 9}],
                                      "searches": [{"id": 9, "name": "Garden"}]}
    table[("iopix", "/api/random")] = lambda p: {"id": [int(p.get("ualbum") or p.get("search") or 1) * 10 + i for i in range(3)], "ts": [0, 0, 0]}

    def display(label):
        p = _pair(client, label)
        assert client.post(f"/api/wall/pair/code/{p['code']}").status_code == 200
        return {"Authorization": f"Bearer {client.get('/api/wall/pair/' + p['token']).json()['password']}"}
    kitchen, office = display("Kitchen wall"), display("Office wall")
    cookies = dict(client.cookies)

    def as_device(h, method, path, **kw):
        client.cookies.clear()  # as the device: its app password alone
        try:
            return client.request(method, path, headers=h, **kw)
        finally:
            client.cookies.update(cookies)

    def shows(h):
        return sorted(int(p["id"]) // 10 for p in as_device(h, "GET", "/api/wall/feed").json()["photos"])
    assert client.put("/api/me/layout", json={"wallPhotos": "album:4,smart:9"}).status_code == 200
    assert shows(kitchen) == [4, 4, 4, 9, 9, 9] and shows(office) == [4, 4, 4, 9, 9, 9]
    # what the display can choose from, and what it shows while it has no choice of its own
    d = as_device(office, "GET", "/api/wall/photos").json()
    assert d == {"photos": None, "person": "album:4,smart:9", "albums": [{"id": 4, "name": "Summer", "n": 31}, {"id": 7, "name": "Art", "n": 9}],
                 "smart": [{"id": 9, "name": "Garden"}]}
    r = as_device(office, "PUT", "/api/wall/photos", json={"photos": "album:7,album:7"})
    assert r.status_code == 200 and r.json()["photos"] == "album:7" and r.json()["person"] == "album:4,smart:9"
    assert shows(office) == [7, 7, 7] and shows(kitchen) == [4, 4, 4, 9, 9, 9]
    devs = client.get("/api/wall/devices").json()["devices"]
    assert [(v["name"], v["photos"], v["calendars"]) for v in devs] == [("Kitchen wall", None, None), ("Office wall", "album:7", None)]
    # the person's change does not reach it; its calendars and its photos are set apart
    assert client.put("/api/me/layout", json={"wallPhotos": "favorites"}).status_code == 200
    assert client.put(f"/api/wall/devices/{devs[1]['id']}", json={"calendars": {"off": [3], "on": []}}).json()["devices"][1]["photos"] == "album:7"
    assert shows(office) == [7, 7, 7]
    assert client.put(f"/api/wall/devices/{devs[1]['id']}", json={"photos": "smart:9"}).json()["devices"][1] == {
        "id": devs[1]["id"], "name": "Office wall", "calendars": {"off": [3], "on": []}, "photos": "smart:9"}
    assert shows(office) == [9, 9, 9]
    for bad in ("album:x", "everything", 4, ["album:4"], "album:4,favorites"):
        assert as_device(office, "PUT", "/api/wall/photos", json={"photos": bad}).status_code == 400, bad
    # nothing picked: as the person's again; a browser has no photos of its own to set
    assert as_device(office, "PUT", "/api/wall/photos", json={"photos": None}).json()["photos"] is None
    assert client.get("/api/wall/devices").json()["devices"][1]["calendars"] == {"off": [3], "on": []}
    assert client.put("/api/wall/photos", json={"photos": "album:4"}).status_code == 403
    assert client.get("/api/wall/photos").json()["photos"] is None


def test_photo_cut_to_the_screen(client, apps_answer, monkeypatch):
    from PIL import Image
    src = io.BytesIO()
    Image.new("RGB", (2560, 1920), (200, 30, 30)).save(src, "JPEG", progressive=True)
    calls = []

    def image(request, key, kind, item_id, p=""):
        calls.append((key, kind, item_id, p))
        return src.getvalue(), "image/jpeg"
    monkeypatch.setattr(widgets, "image", image)
    r = client.get("/api/wall/photo/42.jpg?w=1280&h=720")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    im = Image.open(io.BytesIO(r.content))
    assert im.size == (1280, 720) and not im.info.get("progressive") and not im.info.get("progression")
    assert calls == [("iopix", "photo", "42", "preview")]
    client.get("/api/wall/photo/42.jpg?w=1280&h=720")
    assert len(calls) == 1  # kept
    assert Image.open(io.BytesIO(client.get("/api/wall/photo/42.jpg?w=99999&h=99999").content)).size == wall.PHOTO_MAX
    assert client.get("/api/wall/photo/..%2Fx.jpg").status_code == 404


def test_taps(client, apps_answer):
    table, _, sent = apps_answer
    table[("iotask", "/api/tasks/41/complete")] = {"ok": True}
    table[("iopix", "/api/favorites")] = {"ok": True}
    assert client.post("/api/wall/tasks/41/done").status_code == 200
    assert client.post("/api/wall/photos/8/favorite", json={"on": True}).json() == {"ok": True, "on": True}
    assert client.post("/api/wall/photos/8/favorite", json={"on": False}).json()["on"] is False
    assert sent == [("iotask", "/api/tasks/41/complete", {}), ("iopix", "/api/favorites", {"ids": [8], "on": True}),
                    ("iopix", "/api/favorites", {"ids": [8], "on": False})]
    assert client.post("/api/wall/tasks/a%20b/done").status_code == 404


def test_feed_event_details(client, apps_answer):
    """What a tap on an event shows: who of the family it is for, the other people, its calendar, its notes."""
    table, asked, _ = apps_answer
    soon = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 1, "color": "#963522", "name": "Family"}]}
    table[("iocalendar", "/api/members")] = {"items": [{"id": 7, "name": "ava", "displayName": "Ava", "color": "#2266aa"},
                                                       {"id": 8, "name": "theo", "displayName": "Theo", "color": "#33aa55"}]}
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [
        {"calendarId": 1, "title": "Swimming", "start": soon.isoformat(), "end": (soon + dt.timedelta(hours=1)).isoformat(), "allDay": False,
         "location": "", "members": [8, 7, 99], "people": ["Coach Kim"], "notes": "Bring   goggles\nand a towel", "recurring": True}]}
    ev = client.get("/api/wall/feed?tz=America/New_York").json()["today"][0]
    assert ev["who"] == [{"name": "Theo", "color": "#33aa55"}, {"name": "Ava", "color": "#2266aa"}]
    assert ev["people"] == ["Coach Kim"] and ev["calendar"] == "Family" and ev["recurring"] is True
    assert ev["notes"] == "Bring goggles\nand a towel"
    assert any(path == "/api/occurrences" and p.get("notes") == 1 for _, path, p, _ in asked)


def test_days_for_a_month(client, apps_answer):
    """A month's grid asks for its six weeks at once: the events by day, each as the feed has them."""
    table, asked, _ = apps_answer
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 2, "color": "#2266aa", "name": "Family", "mine": False}]}
    table[("iocalendar", "/api/members")] = {"items": [{"id": 7, "name": "ava", "displayName": "Ava", "color": "#2266aa"}]}
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [
        {"calendarId": 2, "title": "Trip", "start": "2027-01-04", "end": "2027-01-07", "allDay": True, "location": "", "members": [7]},
        {"calendarId": 2, "title": "Dentist", "start": "2027-01-12T09:30:00-05:00", "end": "2027-01-12T10:00:00-05:00", "allDay": False, "location": "12 Main St, Town"}]}
    d = client.get("/api/wall/days?tz=America/New_York&start=2026-12-27&days=42").json()
    assert [x["date"] for x in d["days"]] == ["2027-01-04", "2027-01-12"] and d["more"] == 0
    trip, dentist = d["days"][0]["items"][0], d["days"][1]["items"][0]
    assert trip["allDay"] and trip["day"] == "2027-01-04" and trip["endDay"] == "2027-01-07" and trip["who"][0]["name"] == "Ava"
    assert dentist["place"] == "12 Main St" and dentist["s"] and not dentist["allDay"]
    start = next(p["start"] for _, path, p, _ in asked if path == "/api/occurrences")
    assert start.startswith("2026-12-27T00:00:00")
    assert client.get("/api/wall/days?start=nonsense&days=999").status_code == 200


def test_calendars_left_off_the_wall(client, apps_answer):
    """A wall hangs where everyone reads it: the family's calendars the person left out in Customize are in neither
    the feed nor the month, and a day with nothing else on is not there at all."""
    table, _, _ = apps_answer
    soon = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=30)
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 1, "color": "#963522", "name": "Family", "mine": False},
                                                         {"id": 2, "color": "#2266aa", "name": "School", "mine": False}]}
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [
        {"calendarId": 1, "title": "Dinner", "start": soon.isoformat(), "end": (soon + dt.timedelta(hours=1)).isoformat(), "allDay": False, "location": ""},
        {"calendarId": 2, "title": "Appointment", "start": soon.isoformat(), "end": (soon + dt.timedelta(hours=1)).isoformat(), "allDay": False, "location": ""}]}
    titles = lambda d: [o["title"] for o in d["today"]]  # noqa: E731
    assert titles(client.get("/api/wall/feed").json()) == ["Dinner", "Appointment"]
    cals = client.get("/api/widgets/iocalendar?kind=calendars").json()["calendars"]
    assert cals == [{"id": 1, "name": "Family", "color": "#963522", "mine": False}, {"id": 2, "name": "School", "color": "#2266aa", "mine": False}]
    assert client.put("/api/me/layout", json={"wallCalendarsOff": [2]}).json()["wallCalendarsOff"] == [2]
    assert titles(client.get("/api/wall/feed").json()) == ["Dinner"]
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [
        {"calendarId": 1, "title": "Trip", "start": "2027-01-04", "end": "2027-01-05", "allDay": True, "location": ""},
        {"calendarId": 2, "title": "Appointment", "start": "2027-01-12T09:30:00-05:00", "end": "2027-01-12T10:00:00-05:00", "allDay": False, "location": ""}]}
    d = client.get("/api/wall/days?tz=America/New_York&start=2026-12-27&days=42").json()
    assert [(x["date"], [o["title"] for o in x["items"]]) for x in d["days"]] == [("2027-01-04", ["Trip"])]
    for bad in (["School"], [0], [True], 2, [2.5]):
        assert client.put("/api/me/layout", json={"wallCalendarsOff": bad}).status_code == 400, bad


def test_a_wall_has_the_familys_calendars_and_ones_own_only_when_put_there(client, apps_answer):
    """The wall is read by everyone who walks by: an event on a calendar of the person it is signed in as is on
    neither the feed nor the month, whoever it is tagged with, until that person puts the calendar there (the
    layout's wallCalendarsOn), and then an event tagged with no one is theirs; one on a shared calendar is there,
    with the tag it has. And what is left out takes no room: the week still carries its events, and what comes next
    is the family's."""
    table, _, _ = apps_answer
    zone = ZoneInfo("America/New_York")
    now = dt.datetime.now(zone)
    soon = now + dt.timedelta(minutes=30)
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 1, "color": "#963522", "name": "Family", "mine": False},
                                                         {"id": 2, "color": "#2266aa", "name": "Personal", "mine": True}]}
    table[("iocalendar", "/api/members")] = {"items": [{"id": 7, "name": "ava", "displayName": "Ava", "color": "#2266aa"}]}
    ev = lambda cal, title, at=soon, **more: {"calendarId": cal, "title": title, "start": at.isoformat(), "end": (at + dt.timedelta(hours=1)).isoformat(),  # noqa: E731
                                              "allDay": False, "location": "", **more}
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [ev(2, "PTO"), ev(1, "Dinner"), ev(2, "Review", members=[7]), ev(1, "Recital", members=[7])]}
    d = client.get("/api/wall/feed?tz=America/New_York").json()
    by = {e["title"]: e for e in d["today"]}
    assert sorted(by) == ["Dinner", "Recital"]
    assert "who" not in by["Dinner"] and by["Recital"]["who"] == [{"name": "Ava", "color": "#2266aa"}]
    assert all("own" not in e for e in d["today"])
    m = client.get(f"/api/wall/days?tz=America/New_York&start={now.date().isoformat()}&days=7").json()
    assert sorted(o["title"] for x in m["days"] for o in x["items"]) == ["Dinner", "Recital"]
    eink = lambda: sorted(e["title"] for e in client.get("/api/trmnl/calendar?tz=America/New_York").json()["days"][0]["events"])  # noqa: E731
    assert eink() == ["Dinner", "Recital"]  # a view beside the wall reads the same

    # a week full of one's own: the family's event after them is still there, and it is what comes next
    day = lambda n: (now + dt.timedelta(days=n)).replace(hour=12, minute=0, second=0, microsecond=0)  # noqa: E731
    week = [ev(2, f"Meeting {i}", day(1 + i % 3)) for i in range(20)] + [ev(1, "Game", day(4))]

    def occurrences(p):
        a, b = dt.datetime.fromisoformat(p["start"]), dt.datetime.fromisoformat(p["end"])
        return {"items": [o for o in [ev(2, "Standup")] + week if a <= dt.datetime.fromisoformat(o["start"]) < b]}
    table[("iocalendar", "/api/occurrences")] = occurrences
    d = client.get("/api/wall/feed?tz=America/New_York").json()
    assert d["today"] == [] and [(x["date"], [o["title"] for o in x["items"]]) for x in d["days"]] == [(day(4).date().isoformat(), ["Game"])]
    assert d["next"]["title"] == "Game"

    # the person's own calendar, put on the wall in Customize: its events are there, and say whose they are
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [ev(2, "PTO"), ev(1, "Dinner"), ev(2, "Review", members=[7])]}
    assert client.put("/api/me/layout", json={"wallCalendarsOn": [2]}).json()["wallCalendarsOn"] == [2]
    by = {e["title"]: e for e in client.get("/api/wall/feed?tz=America/New_York").json()["today"]}
    assert sorted(by) == ["Dinner", "PTO", "Review"] and "who" not in by["Dinner"]
    assert [w["name"].lower() for w in by["PTO"]["who"]] == ["alex"] and by["Review"]["who"] == [{"name": "Ava", "color": "#2266aa"}]
    m = client.get(f"/api/wall/days?tz=America/New_York&start={now.date().isoformat()}&days=7").json()
    assert sorted(o["title"] for x in m["days"] for o in x["items"]) == ["Dinner", "PTO", "Review"]
    assert eink() == ["Dinner", "PTO", "Review"]
    # a family calendar's id among them puts nothing more there, and one left out stays out
    assert client.put("/api/me/layout", json={"wallCalendarsOn": [1, 2], "wallCalendarsOff": [1]}).status_code == 200
    assert sorted(e["title"] for e in client.get("/api/wall/feed?tz=America/New_York").json()["today"]) == ["PTO", "Review"]
    for bad in (["Personal"], [0], [True], 2, [2.5]):
        assert client.put("/api/me/layout", json={"wallCalendarsOn": bad}).status_code == 400, bad


def test_one_device_shows_calendars_of_its_own(client, apps_answer):
    """The person's choice of calendars counts on all their wall displays, until one of them has its own: a wall
    display is known by the app password it signed in with once it has asked the feed, its own choice ({off, on})
    takes the place of the person's on that display alone (the feed and the month), and nothing gives it back to
    the person's."""
    table, _, _ = apps_answer
    zone = ZoneInfo("America/New_York")
    now = dt.datetime.now(zone)
    soon = now + dt.timedelta(minutes=30)
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 1, "color": "#963522", "name": "Family", "mine": False},
                                                         {"id": 2, "color": "#2266aa", "name": "Personal", "mine": True},
                                                         {"id": 3, "color": "#2a7a4b", "name": "School", "mine": False}]}
    ev = lambda cal, title: {"calendarId": cal, "title": title, "start": soon.isoformat(), "end": (soon + dt.timedelta(hours=1)).isoformat(),  # noqa: E731
                             "allDay": False, "location": ""}
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": [ev(1, "Dinner"), ev(2, "PTO"), ev(3, "Recital")]}

    def display(label):
        p = _pair(client, label)
        assert client.post(f"/api/wall/pair/code/{p['code']}").status_code == 200
        return {"Authorization": f"Bearer {client.get('/api/wall/pair/' + p['token']).json()['password']}"}
    kitchen, office = display("Kitchen wall"), display("Office wall")
    cookies = dict(client.cookies)

    def shows(h):
        client.cookies.clear()  # as the device: its app password alone
        try:
            d = client.get("/api/wall/feed?tz=America/New_York", headers=h).json()
            m = client.get(f"/api/wall/days?tz=America/New_York&start={now.date().isoformat()}&days=7", headers=h).json()
        finally:
            client.cookies.update(cookies)
        assert sorted(e["title"] for e in d["today"]) == sorted(o["title"] for x in m["days"] for o in x["items"])
        return sorted(e["title"] for e in d["today"])
    # a display is listed once it has asked its feed; an app password that never did is not one
    assert client.get("/api/wall/devices").json() == {"devices": []}
    assert shows(kitchen) == ["Dinner", "Recital"] and shows(office) == ["Dinner", "Recital"]
    devs = client.get("/api/wall/devices").json()["devices"]
    assert [(d["name"], d["calendars"]) for d in devs] == [("Kitchen wall", None), ("Office wall", None)]
    # the office's own: without the school's, with alex's own calendar
    r = client.put(f"/api/wall/devices/{devs[1]['id']}", json={"calendars": {"off": [3], "on": [2, 2]}})
    assert r.status_code == 200 and r.json()["devices"][1]["calendars"] == {"off": [3], "on": [2]}
    assert shows(office) == ["Dinner", "PTO"] and shows(kitchen) == ["Dinner", "Recital"]
    # what the person changes for all their devices does not reach it; the kitchen's follows
    assert client.put("/api/me/layout", json={"wallCalendarsOff": [1]}).status_code == 200
    assert shows(office) == ["Dinner", "PTO"] and shows(kitchen) == ["Recital"]
    assert [e["title"] for e in client.get("/api/wall/feed?tz=America/New_York").json()["today"]] == ["Recital"]  # a browser: the person's
    # everything of the family's and nothing of one's own is a choice too
    assert client.put(f"/api/wall/devices/{devs[1]['id']}", json={"calendars": {"off": [], "on": []}}).status_code == 200
    assert shows(office) == ["Dinner", "Recital"]
    assert client.put(f"/api/wall/devices/{devs[1]['id']}", json={"calendars": None}).json()["devices"][1]["calendars"] is None
    assert shows(office) == ["Recital"]
    for bad in ({"off": ["School"]}, {"on": [0]}, {"off": [True]}, [3], "all", {"off": [3], "other": []}, {"on": 2}):
        assert client.put(f"/api/wall/devices/{devs[1]['id']}", json={"calendars": bad}).status_code == 400, bad
    # only one's own devices, and only while their app password is there
    for no in ("999999", "0"):
        assert client.put(f"/api/wall/devices/{no}", json={"calendars": None}).status_code == 404, no
    assert client.put("/api/wall/devices/kitchen", json={"calendars": None}).status_code == 422
    alex = users.find("alex")
    apppasswords.delete(alex["id"], devs[1]["id"])
    assert [d["name"] for d in client.get("/api/wall/devices").json()["devices"]] == ["Kitchen wall"]
    assert client.put(f"/api/wall/devices/{devs[1]['id']}", json={"calendars": None}).status_code == 404


def test_page_ticks_a_task(client, apps_answer):
    """The start page's own tick: done, then taken back with the step ioTask gave (a repeating task moved on)."""
    table, _, sent = apps_answer
    table[("iotask", "/api/tasks/41/complete")] = {"id": 41, "moved": True, "undo": "s-7"}
    table[("iotask", "/api/undo/s-7")] = {"undone": 1, "undo": "s-8"}
    r = client.post("/api/widgets/iotask/tasks/41/done", json={"timezone": "America/New_York"})
    assert r.status_code == 200 and r.json() == {"ok": True, "moved": True, "undo": "s-7"}
    assert client.post("/api/widgets/iotask/tasks/41/done", json={"done": False, "undo": "s-7"}).json()["undo"] == "s-8"
    assert client.post("/api/widgets/iotask/tasks/41/done", json={"done": False}).status_code == 200  # no step: opened again
    assert sent == [("iotask", "/api/tasks/41/complete", {"done": True, "tz": "America/New_York"}), ("iotask", "/api/undo/s-7", {}),
                    ("iotask", "/api/tasks/41/complete", {"done": False})]
    assert client.post("/api/widgets/iotask/tasks/4x/done", json={}).status_code == 404
    assert client.post("/api/widgets/iotask/tasks/41/done", json={"done": False, "undo": "../x"}).status_code == 400
