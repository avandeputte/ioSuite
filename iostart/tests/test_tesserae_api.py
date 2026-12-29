"""The app's API with Tesserae stood in for (tests/fake.py): its sign-in, the suite's calendars as its feeds, its
management API behind the suite's sign-in."""
import pytest

from iosuite_shared import credentials, links, testing, users

from iostart.tesserae import client as tesserae, config, feeds, keys
from iostart.tests import tesserae_fake as fake


@pytest.fixture()
def t(client, monkeypatch):
    """A Tesserae on this machine, at the port the app looks at."""
    with fake.running() as running:
        monkeypatch.setattr(config, "PORT_OF_TESSERAE", running.port)
        yield running


@pytest.fixture()
def calendar(monkeypatch):
    """ioCalendar, as the suite's reader sees it: two shared calendars (a private one is never among them)."""
    cals = [{"id": 2, "name": "Family", "color": "#963522", "shared": True, "kind": "events"},
            {"id": 5, "name": "School & clubs", "color": "", "shared": True, "kind": "events"},
            {"id": 9, "name": "Personal", "color": "#0b8a9e", "shared": False, "kind": "events"}]
    monkeypatch.setattr(links, "available", lambda provider: provider == "iocalendar")
    monkeypatch.setattr(links, "json", lambda reader, provider, path, **kw: {"items": cals})
    monkeypatch.setattr(links, "addresses", lambda provider, door="web", here=True: ["http://127.0.0.1:80/calendar", "http://192.168.1.20:80/calendar"])
    return cals


def test_the_page_and_the_status(client):
    assert client.get("/").status_code == 200 and "ioTesserae" in client.get("/").text
    s = client.get("/api/status").json()
    assert s["user"]["name"] == "alex" and s["isAdmin"]
    testing.check_folder(client)


def test_every_route_says_who_may_call_it(app):
    from iostart.tesserae import auth
    testing.check_access_declared(app, auth.access.declared)


def test_a_tesserae_nobody_set_up_gets_its_password_from_the_suite(client, t):
    assert tesserae.up() and t.state.password == ""
    assert tesserae.set_up() is True
    pw = credentials.get("iotesserae", keys.PASSWORD)
    assert len(pw) >= 20 and t.state.password == pw
    assert tesserae.set_up() is False                      # it has one: nothing is made twice
    assert "Tesserae" in tesserae.page("/settings")        # signed in as its admin
    assert tesserae.signed_in() == ""
    assert client.get("/api/tesserae/password").json() == {"password": pw}
    # somebody changed it on Tesserae's own page: the suite says so, and where to type the new one
    t.state.password, _ = "another-one-entirely", t.state.sessions.clear()
    assert "Settings › Keys" in tesserae.signed_in()
    keys.put(keys.PASSWORD, "another-one-entirely", by="alex")
    assert tesserae.signed_in() == ""


def test_a_tesserae_set_up_by_somebody_else_asks_for_its_password(client, t):
    t.state.password = "set-by-its-owner"
    assert tesserae.set_up() is False and credentials.get("iotesserae", keys.PASSWORD) == ""
    with pytest.raises(tesserae.Away, match="not known to the suite"):
        tesserae.page("/plugins/calendar_core/")


def test_the_shared_calendars_as_feeds(client, t, calendar):
    tesserae.set_up()
    t.state.feeds += [{"id": "work", "name": "Work", "url": "https://example.com/work.ics"},          # somebody's own feed
                      {"id": "house", "name": "House", "source": "ha"},                               # one that is not an address
                      {"id": "other", "name": "Other suite", "url": "http://10.0.0.9/calendar/api/calendars/2/export"}]
    d = client.get("/api/tesserae/calendars").json()
    assert d["error"] == "" and [(c["id"], c["name"], c["feed"]) for c in d["calendars"]] == [(2, "Family", None), (5, "School & clubs", None)]
    d = client.post("/api/tesserae/calendars/2").json()
    assert [(c["id"], c["feed"]) for c in d["calendars"]] == [(2, "family"), (5, None)]
    f = t.state.feeds[-1]
    svc = users.service_account("iotesserae")
    assert f["url"] == "http://127.0.0.1:80/calendar/api/calendars/2/export" and f["colour"] == "#963522" and f["name"] == "Family"
    assert f["auth_mode"] == "basic" and f["username"] == svc["name"] and f["password"] == credentials.get("iotesserae", links._key("iocalendar"))
    assert users.role_of(svc, "iocalendar") == "viewer"   # it sees what a viewer sees: no private calendar
    assert client.post("/api/tesserae/calendars/2").json() == d and len(t.state.feeds) == 4   # once
    assert client.post("/api/tesserae/calendars/9").status_code == 409                       # a private one is not offered
    d = client.post("/api/tesserae/calendars").json()                                         # the rest
    assert [(c["id"], c["feed"]) for c in d["calendars"]] == [(2, "family"), (5, "school-clubs")]
    assert t.state.feeds[-1]["colour"] == "#3d5a80"                                  # a calendar without a colour
    d = client.delete("/api/tesserae/calendars/2").json()
    assert [(c["id"], c["feed"]) for c in d["calendars"]] == [(2, None), (5, "school-clubs")]
    assert [f["id"] for f in t.state.feeds] == ["work", "house", "other", "school-clubs"]   # nobody else's was touched


def test_a_tesserae_elsewhere_fetches_the_calendars_over_the_network(client, t, calendar, monkeypatch):
    monkeypatch.setattr(tesserae, "elsewhere", lambda: t.url)
    assert feeds.reach() == "http://192.168.1.20:80/calendar"
    monkeypatch.setattr(links, "addresses", lambda provider, door="web", here=True: ["http://127.0.0.1:80/calendar"])
    with pytest.raises(feeds.Unavailable, match="no address Tesserae can reach"):
        feeds.reach()


def test_the_calendars_say_why_they_cannot_be_listed(client, t, monkeypatch):
    monkeypatch.setattr(links, "available", lambda provider: False)
    assert client.get("/api/tesserae/calendars").json() == {"calendars": [], "error": "ioCalendar is not one of this suite's apps"}


def test_its_management_api_behind_the_suites_sign_in(client, t):
    r = client.post("/api/tesserae/t/pages", json={"name": "Hall", "w": 800, "h": 480})
    assert r.status_code == 200 and r.json() == {"id": "p1", "name": "Hall"}
    assert t.state.calls[-1] == ("POST", "/pages", {"name": "Hall", "w": 800, "h": 480})
    assert client.get("/api/tesserae/t/widgets?origin=authored").json()["path"] == "/widgets?origin=authored"
    png = client.get("/api/tesserae/t/pages/p1/preview.png")
    assert png.headers["content-type"] == "image/png" and png.content.startswith(b"\x89PNG")
    assert client.post("/api/tesserae/t/widgets/install?id=mine", content=b"\x1f\x8b" + b"0" * 5000, headers={"Content-Type": "application/gzip"}).status_code == 200
    assert t.state.calls[-1] == ("POST", "/widgets/install", 5002)
    r = client.get("/api/tesserae/t/nothing/here")
    assert r.status_code == 502 and "no such thing" in r.json()["detail"]
    # an app password of an admin is enough (a script, an assistant); nobody else gets through
    from iosuite_shared import apppasswords
    pw = apppasswords.create(1, "iotesserae", "a script")
    client.cookies.clear()
    assert client.get("/api/tesserae/t/devices").status_code == 401
    assert client.get("/api/tesserae/t/devices", auth=("alex", pw)).json()["devices"][0]["id"] == "kitchen"


def test_a_tesserae_elsewhere_is_asked_with_its_token(client, t, monkeypatch):
    monkeypatch.setattr(tesserae, "elsewhere", lambda: t.url)
    t.state.token = "tk-123"
    r = client.get("/api/tesserae/t/devices")
    assert r.status_code == 502 and "Settings › Keys" in r.json()["detail"]
    keys.put(keys.TOKEN, "tk-123", by="alex")
    assert client.get("/api/tesserae/t/devices").json()["devices"][0]["name"] == "Kitchen"


def test_a_tesserae_elsewhere_keeps_its_own_password(client, t, monkeypatch):
    monkeypatch.setattr(tesserae, "elsewhere", lambda: t.url)
    r = client.post("/api/tesserae/password/new")
    assert r.status_code == 502 and "on its own pages" in r.json()["detail"]


def test_only_admins(client, t):
    kid = users.create("kid", "secret123")
    users.set_role(kid["id"], "iotesserae", "viewer")
    client.cookies.clear()
    client.post("/api/auth/login", json={"name": "kid", "password": "secret123"})
    for method, path in (("GET", "/api/tesserae/overview"), ("GET", "/api/tesserae/calendars"), ("POST", "/api/tesserae/calendars"), ("POST", "/api/tesserae/restart"), ("POST", "/api/tesserae/update"),
                         ("GET", "/api/tesserae/password"), ("POST", "/api/tesserae/password/new"), ("GET", "/api/tesserae/t/devices"), ("POST", "/api/tesserae/t/pages")):
        assert client.request(method, path).status_code in (401, 403), path


def test_the_overview_without_a_tesserae(client):
    o = client.get("/api/tesserae/overview").json()
    assert o["stage"] == "off" and o["screens"] is None and o["version"] == config.VERSION and o["elsewhere"] is False
    assert o["port"] == config.PORT_OF_TESSERAE and o["password"] is False


def test_a_newer_tesserae_is_offered_and_asked_for(client, monkeypatch):
    from iostart.tesserae import program
    from iostart.tesserae.runner import RUNNER
    o = client.get("/api/tesserae/overview").json()
    assert o["newest"] is None and o["updating"] == ""
    r = client.post("/api/tesserae/update")                       # GitHub did not say
    assert r.status_code >= 400 and "could not be read" in r.text
    monkeypatch.setattr(program, "_newest", lambda: "99.1.0")
    asked = []
    monkeypatch.setattr(RUNNER, "update", asked.append)
    assert client.post("/api/tesserae/update").json()["newest"] == "99.1.0" and asked == ["99.1.0"]
    o = client.get("/api/tesserae/overview").json()
    assert o["newest"] == "99.1.0" and o["newestUrl"].endswith("/releases/tag/v99.1.0")
    monkeypatch.setattr(program, "_newest", lambda: config.VERSION)      # the one that runs is the newest
    assert client.post("/api/tesserae/update").json()["newest"] is None and asked == ["99.1.0"]
    assert client.get("/api/tesserae/overview").json()["newest"] is None
