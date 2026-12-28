"""The suite's screens on panels Tesserae holds (iostart/trmnl/tesserae.py, and the two widgets the start page puts
into Tesserae: iostart/trmnl/tesserae_widgets). Tesserae is stood in for: what the start page asks of its API is
answered from memory, and when it is told to draw a dashboard, the dashboard's widget is run as Tesserae would run it,
its requests going to the start page under test."""
import base64
import importlib.util
import io
import json
import tarfile
import urllib.error

import pytest
from PIL import Image

from iosuite_shared import credentials, db as shared_db, testing

from iostart.trmnl import draw as trmnldraw, server as trmnlserver, tesserae

TZ = "America/New_York"
HERE = "http://testserver"
PANELS = [{"id": "kitchen", "name": "Kitchen frame", "w": 800, "h": 480, "mono": False, "colors": ["#000000", "#FFFFFF", "#FFFF00", "#FF0000", "#0000FF", "#00FF00"]},
          {"id": "hall", "name": "Hall", "w": 480, "h": 800, "mono": True, "colors": ["#000000", "#FFFFFF"]}]


def widget(name: str):
    """One of the two widgets' server.py, as Tesserae loads it."""
    spec = importlib.util.spec_from_file_location(f"tesserae_widget_{name}", tesserae.WIDGETS / name / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Tesserae:
    """What the start page asks of Tesserae's API, kept in memory. A push runs the dashboard's widget."""

    def __init__(self, out, tmp):
        self.out, self.tmp = out, tmp
        self.widgets, self.pages, self.asked, self.shown, self.n = {}, {}, [], {}, 0
        self.screen, self.data = widget(tesserae.SCREEN), widget(tesserae.DATA)
        for mod in (self.screen, self.data):
            mod._get = self.get

    def get(self, url, headers):
        r = self.out.get(url, headers=headers)
        if r.status_code != 200:
            raise urllib.error.HTTPError(url, r.status_code, "", {}, io.BytesIO(r.content))
        return r.content

    def draw(self, page, w=None, h=None):
        """The dashboard's one widget, run for its place: the picture it hands the page."""
        el = self.pages[page]["canvas"]["els"][0]
        got = self.screen.fetch(el["options"], {}, ctx={"cell_w": w or el["w"], "cell_h": h or el["h"], "data_dir": str(self.tmp / tesserae.SCREEN)})
        assert "src" in got, got
        return Image.open(io.BytesIO(base64.b64decode(got["src"].split(",", 1)[1]))), got["name"]

    def ask(self, method, path, body=None, raw=None, base=None, tok=None):
        self.asked.append((method, path))
        if (method, path) == ("GET", "/devices"):
            return {"devices": PANELS}
        if (method, path) == ("GET", "/widgets?origin=authored"):
            return {"widgets": [{"id": k, "version": v, "active": True} for k, v in self.widgets.items()]}
        if method == "POST" and path.startswith("/widgets/install?id="):
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
                names = tar.getnames()
                manifest = json.load(tar.extractfile(f"{path.split('=')[1]}/plugin.json"))
            assert manifest["kind"] == "widget" and f"{path.split('=')[1]}/server.py" in names and f"{path.split('=')[1]}/client.js" in names
            self.widgets[path.split("=")[1]] = manifest["version"]
            return {"ok": True}
        if (method, path) == ("POST", "/pages"):
            self.n += 1
            self.pages[f"p{self.n}"] = {"name": body["name"], "w": body["w"], "h": body["h"], "devices": []}
            return {"id": f"p{self.n}", "name": body["name"]}
        page = path.split("/")[2]
        if page not in self.pages:
            raise tesserae.Away("Tesserae: no canvas dashboard")
        if method == "PUT" and path.endswith("/canvas"):
            self.pages[page]["canvas"] = body
        elif method == "POST" and path.endswith("/devices"):
            self.pages[page]["devices"] = body["device_ids"]
        elif method == "POST" and path.endswith("/push"):
            for panel in body["device_ids"]:
                self.shown[panel] = self.draw(page)
        elif method == "DELETE":
            del self.pages[page]
        return {"ok": True}


@pytest.fixture()
def held(client, apps_answer, monkeypatch, tmp_path):
    """Tesserae stood in for and set up in Settings › TRMNL: (the stand-in, a client without anyone's cookie)."""
    out = client.__class__(client.app)
    t = Tesserae(out, tmp_path)
    monkeypatch.setattr(tesserae, "_ask", t.ask)
    monkeypatch.setattr(trmnlserver, "local_address", lambda: HERE)
    tesserae._seen.clear()
    client.put("/api/trmnl", json={"tz": TZ})
    r = client.put("/api/trmnl/tesserae", json={"url": "http://tesserae.example.com:8765/", "token": "tok-123"})
    assert r.status_code == 200, r.text
    return t, out


def test_set_up_by_an_admin(client, held):
    s = client.get("/api/trmnl/tesserae").json()
    assert s["on"] and s["url"] == "http://tesserae.example.com:8765" and s["hasToken"] and s["error"] is None and s["reach"] == HERE
    assert [(p["id"], p["width"], p["height"], p["shows"], p["device"], p["taken"]) for p in s["panels"]] == [
        ("kitchen", 800, 480, "color", None, False), ("hall", 480, 800, "bw", None, False)]
    # the token is with the suite's keys and tokens, the address with the start page's settings
    assert credentials.get("iostart", "tesserae_token") == "tok-123" and "tok-123" not in json.dumps(s)
    assert shared_db.settings_of("iostart")["TESSERAE_URL"] == "http://tesserae.example.com:8765"
    assert client.put("/api/trmnl/tesserae", json={"url": "tesserae"}).status_code == 400
    # someone who is no admin sees the panels, not the address, and sets nothing
    testing.add_account(client, {"name": "kid", "password": "secret123", "role": "viewer"})
    kid = client.__class__(client.app)
    assert kid.post("/api/auth/login", json={"name": "kid", "password": "secret123"}).status_code == 200
    k = kid.get("/api/trmnl/tesserae").json()
    assert k["on"] and k["url"] is None and k["reach"] is None and len(k["panels"]) == 2
    assert kid.put("/api/trmnl/tesserae", json={"url": ""}).status_code == 403
    # cleared: nothing is asked of Tesserae any more
    assert client.put("/api/trmnl/tesserae", json={"token": ""}).json() == {**s, "hasToken": False, "on": False, "panels": []}


def test_tesserae_away(client, held, monkeypatch):
    def away(*a, **kw):
        raise tesserae.Away("Tesserae does not answer at http://tesserae.example.com:8765: timed out")
    monkeypatch.setattr(tesserae, "_ask", away)
    s = client.get("/api/trmnl/tesserae").json()
    assert s["on"] and s["panels"] == [] and "does not answer" in s["error"]
    r = client.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"})
    assert r.status_code == 502 and "does not answer" in r.json()["detail"]
    assert client.get("/api/trmnl").json()["devices"] == []  # nothing was left half made
    tesserae.tick()  # and the look at the screens does not mind


def test_a_panel_shows_someones_screens(client, held):
    t, out = held
    r = client.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"})
    d = r.json()
    assert r.status_code == 200 and d["name"] == "Kitchen frame" and d["held"] and d["model"] == "Tesserae screen" and d["bits"] == "color", r.text
    assert (d["width"], d["height"], d["turn"]) == (800, 480, "")
    # the two widgets went into Tesserae, then a dashboard with the one widget filling it, bound to the panel
    assert t.widgets == {"iosuite_screen": tesserae._version("iosuite_screen"), "iosuite_data": tesserae._version("iosuite_data")}
    (page, p), = t.pages.items()
    el, = p["canvas"]["els"]
    assert p["name"] == "ioSuite: Kitchen frame" and p["devices"] == ["kitchen"] and (el["widget"], el["x"], el["y"], el["w"], el["h"]) == ("iosuite_screen", 0, 0, 800, 480)
    key = credentials.get("iostart", f"trmnl_device_{d['id']}")
    assert el["options"] == {"server": HERE, "device": d["mac"], "key": key, "panel": "color"} and d["mac"].startswith("02:")
    # and it was sent its first picture: the playlist's first entry, in the panel's inks, as the start page draws it
    img, name = t.shown["kitchen"]
    assert img.size == (800, 480) and img.mode == "P" and name.startswith("plugin-") and trmnlserver.get(d["id"])["state"]["at"] == 0
    mine = Image.open(io.BytesIO(client.get(f"/api/trmnl/devices/{d['id']}/preview.png?at=0").content))
    assert img.tobytes() == mine.tobytes() and img.getpalette()[:18] == [c for rgb in trmnldraw.PALETTE for c in rgb]
    # the screen is one of the person's own, the panel is theirs in the list, and nobody takes it twice
    assert [x["id"] for x in client.get("/api/trmnl").json()["devices"]] == [d["id"]]
    assert [(x["id"], x["device"]) for x in client.get("/api/trmnl/tesserae").json()["panels"]] == [("kitchen", d["id"]), ("hall", None)]
    assert client.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"}).status_code == 400
    assert client.post("/api/trmnl/tesserae/panels", json={"panel": "attic"}).status_code == 404
    testing.add_account(client, {"name": "kid", "password": "secret123", "role": "viewer"})
    kid = client.__class__(client.app)
    kid.post("/api/auth/login", json={"name": "kid", "password": "secret123"})
    assert [(x["id"], x["device"], x["taken"]) for x in kid.get("/api/trmnl/tesserae").json()["panels"]] == [("kitchen", None, True), ("hall", None, False)]
    assert kid.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"}).status_code == 400
    # the widgets are there already: not installed again for the next panel
    n = len([a for a in t.asked if a[1].startswith("/widgets/install")])
    assert kid.post("/api/trmnl/tesserae/panels", json={"panel": "hall"}).status_code == 200
    assert len([a for a in t.asked if a[1].startswith("/widgets/install")]) == n
    # removed: its dashboard goes from Tesserae, and the panel is free again
    assert client.delete(f"/api/trmnl/devices/{d['id']}").status_code == 200
    assert page not in t.pages and len(t.pages) == 1
    assert client.get("/api/trmnl/tesserae").json()["panels"][0]["device"] is None


def test_the_start_page_says_when_it_is_drawn_again(client, held, apps_answer):
    """Tesserae draws when told: at the end of the screen's turn (the playlist moves on), when what it shows changed,
    when its owner set it anew, when its quiet hours start. A drawing in between (Tesserae's own preview) moves
    nothing on."""
    from iostart import wall, widgets
    t, out = held
    table = apps_answer[0]
    d = client.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"}).json()
    client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "full", "screens": ["money"]}, {"layout": "full", "screens": ["today"]}]})
    look = lambda: tesserae._keep(trmnlserver.get(d["id"]))  # noqa: E731
    at = lambda: trmnlserver.get(d["id"])["state"]["at"]  # noqa: E731
    pushes = lambda: len([a for a in t.asked if a[1].endswith("/push")])  # noqa: E731
    assert look() == "set" and at() == 0  # its owner set its playlist
    first = t.shown["kitchen"][1]
    n = pushes()
    assert look() == "" and pushes() == n  # nothing is due
    page, = t.pages
    assert t.draw(page)[1] == first and t.draw(page)[1] == first and at() == 0  # Tesserae's own drawings: the same picture
    # what it shows changes
    tesserae._seen[d["id"]].update(check=0, pushed=0)
    table[("iomoney", "/api/bills")]["items"][0]["merchant"] = "National Grid"
    widgets.forget(), wall.forget()
    assert look() == "changed" and at() == 0 and t.shown["kitchen"][1] != first
    tesserae._seen[d["id"]].update(check=0, pushed=0)
    assert look() == ""
    # its turn is over: the next entry, once
    x = trmnlserver.get(d["id"])
    x["state"]["turned"] -= x["settings"]["refresh"]
    trmnlserver._save(x, "state")
    assert look() == "turn" and at() == 1
    assert t.draw(page)[1] == t.shown["kitchen"][1] and at() == 1
    assert look() == ""
    # held: it stays, whatever the time
    client.put(f"/api/trmnl/devices/{d['id']}", json={"hold": True})
    x = trmnlserver.get(d["id"])
    x["state"]["turned"] = 0
    trmnlserver._save(x, "state")
    assert look() == "set" and at() == 1
    client.put(f"/api/trmnl/devices/{d['id']}", json={"hold": False})
    assert look() == "turn" and at() == 0
    # quiet hours: sent once as they start (the sleep screen), then left alone
    client.put(f"/api/trmnl/devices/{d['id']}", json={"quiet": {"from": "00:00", "to": "23:59"}})
    assert look() in ("set", "quiet") and t.shown["kitchen"][1].startswith("screen-")
    x = trmnlserver.get(d["id"])
    x["state"]["turned"] = 0
    trmnlserver._save(x, "state")
    assert look() == ""
    # the job looks at every such screen, and one Tesserae cannot draw does not stop the others
    client.put(f"/api/trmnl/devices/{d['id']}", json={"quiet": None})
    del t.pages[page]
    tesserae.tick()


def test_a_place_that_stands(client, held):
    """A panel taller than wide: its screens are drawn standing, sent lying as to every panel, and the widget turns
    the picture back."""
    t, out = held
    d = client.post("/api/trmnl/tesserae/panels", json={"panel": "hall"}).json()
    assert (d["width"], d["height"], d["turn"], d["bits"]) == (800, 480, "right", 1)
    img, _ = t.shown["hall"]
    mine = Image.open(io.BytesIO(client.get(f"/api/trmnl/devices/{d['id']}/preview.png?at=0").content))
    assert img.size == (480, 800) == mine.size and img.convert("L").tobytes() == mine.convert("L").tobytes()
    # the widget moved to a place that lies: the next drawing is for that shape
    page, = t.pages
    assert t.draw(page, 800, 480)[0].size == (800, 480) and client.get("/api/trmnl").json()["devices"][0]["turn"] == ""


def test_the_widget_says_what_is_wrong(client, held, tmp_path):
    t, out = held
    ctx = {"cell_w": 800, "cell_h": 480, "data_dir": str(tmp_path / "w")}
    assert "Settings › TRMNL" in t.screen.fetch({}, {}, ctx=ctx)["error"]
    client.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"})
    page, = t.pages
    opts = t.pages[page]["canvas"]["els"][0]["options"]
    assert "Wrong key" in t.screen.fetch({**opts, "key": "x" * 20}, {}, ctx=ctx)["error"]
    good = t.screen.fetch(opts, {}, ctx=ctx)
    assert good["src"].startswith("data:image/png;base64,")
    # the start page away: the picture it gave last stays; a place that never had one says so
    def down(url, headers):
        raise OSError("connection refused")
    t.screen._get = down
    assert t.screen.fetch(opts, {}, ctx=ctx) == {"src": good["src"], "name": "kept"}
    assert "cannot be reached" in t.screen.fetch(opts, {}, ctx={**ctx, "cell_w": 400})["error"]


def test_the_screens_data_for_a_dashboard_of_its_own(client, held, tmp_path):
    """GET /api/trmnl/data/<screen>, asked as a screen the start page knows; the data widget asks as a screen the
    screen widget was set to."""
    t, out = held
    ctx = {"data_dir": str(tmp_path / tesserae.DATA)}
    assert "Add a screen" in t.data.fetch({"screen": "tasks"}, {}, ctx=ctx)["error"]
    d = client.post("/api/trmnl/tesserae/panels", json={"panel": "kitchen"}).json()
    key = credentials.get("iostart", f"trmnl_device_{d['id']}")
    r = out.get("/api/trmnl/data/tasks", headers={"ID": d["mac"], "Access-Token": key})
    assert r.status_code == 200 and r.json()["screen"] == "tasks" and sorted(x["title"] for x in r.json()["tasks"]) == ["Pay the water bill", "Take out the bins"]
    assert out.get("/api/trmnl/data/tasks", headers={"ID": d["mac"], "Access-Token": "x" * 20}).status_code == 404
    assert out.get("/api/trmnl/data/tasks").status_code == 404 and out.get("/api/trmnl/data/nothing", headers={"ID": d["mac"], "Access-Token": key}).status_code == 404
    got = t.data.fetch({"screen": "today"}, {}, ctx=ctx)
    assert got["screen"] == "today" and "error" not in got
    assert t.data.fetch({"screen": "tasks", "device": d["mac"].lower()}, {}, ctx=ctx)["tasks"]
    assert "Add a screen" in t.data.fetch({"device": "02:00:00:00:00:00"}, {}, ctx=ctx)["error"]


def test_the_suites_own_tesserae_needs_nothing_typed(client, monkeypatch):
    """Where the suite runs Tesserae itself (the app ioTesserae), the start page finds it by itself: asked on this
    machine without a token, and reached by it on this machine when the start page has no other address."""
    import http.server
    import threading
    from iosuite_shared import config as suite_config, inside, suite
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            asked.append((self.path, self.headers.get("Authorization")))
            body = json.dumps({"devices": PANELS}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        assert tesserae.own() is None and not tesserae.enabled()             # no such app in this suite
        assert client.get("/api/trmnl/tesserae").json()["own"] is False
        suite.register("iotesserae", "ioTesserae", internal_url="http://192.168.1.20:80/tesserae", admin_tool=True)
        shared_db.set_setting("TESSERAE_PORT", str(port), "iotesserae")
        # in another copy, on another machine: at that machine, with the token its app keeps
        monkeypatch.setattr(inside, "runs", lambda app: False)
        assert tesserae.own() == {"url": f"http://192.168.1.20:{port}", "token": "", "here": False} and not tesserae.enabled()
        # in this copy
        monkeypatch.setattr(inside, "runs", lambda app: app == "iotesserae")
        assert tesserae.own() == {"url": f"http://127.0.0.1:{port}", "token": "", "here": True}
        assert tesserae.enabled() and tesserae.here() and tesserae.token() == ""
        monkeypatch.setattr(trmnlserver, "local_address", lambda: None)
        monkeypatch.setattr(trmnlserver, "address", lambda: None)
        monkeypatch.setattr(suite_config, "PORT", 8080)
        s = client.get("/api/trmnl/tesserae").json()
        assert s["on"] and s["own"] and s["url"] == "" and s["error"] is None and s["reach"] == "http://127.0.0.1:8080"
        assert [p["id"] for p in s["panels"]] == ["kitchen", "hall"] and asked == [("/api/mcp/devices", None)]
        # ioTesserae told of a Tesserae elsewhere: there, with its token
        shared_db.set_setting("ADDRESS", "http://tesserae.example.com:8765/", "iotesserae")
        credentials.put("iotesserae", "token", "its-token")
        assert tesserae.own() == {"url": "http://tesserae.example.com:8765", "token": "its-token", "here": False}
        assert tesserae.reach() is None                                      # that one cannot reach this machine's own address
        # the start page's own setting names another: that one, with the start page's token
        client.put("/api/trmnl/tesserae", json={"url": f"http://127.0.0.1:{port}", "token": "tok-9"})
        assert tesserae.url() == f"http://127.0.0.1:{port}" and tesserae.token() == "tok-9" and not tesserae.here()
        s = client.get("/api/trmnl/tesserae").json()
        assert s["own"] is False and asked[-1] == ("/api/mcp/devices", "Bearer tok-9")
    finally:
        srv.shutdown()
        srv.server_close()
