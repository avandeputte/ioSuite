"""Home Assistant (its REST API mocked: no network): the settings, the Home card's entities and their wording, the
allowlist for switching, the search, and what needs attention."""
import json

from iostart import homeassistant as ha
from iosuite_shared import db as shared_db, testing

STATES = [
    {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen", "brightness": 128}, "last_changed": "2026-11-06T04:00:00+00:00"},
    {"entity_id": "switch.heater", "state": "off", "attributes": {"friendly_name": "Heater"}},
    {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front door"}},
    {"entity_id": "binary_sensor.garage", "state": "on", "attributes": {"friendly_name": "Garage door", "device_class": "garage_door"}},
    {"entity_id": "sensor.living_temp", "state": "21.46", "attributes": {"friendly_name": "Living room temperature", "unit_of_measurement": "°C", "device_class": "temperature"}},
    {"entity_id": "sensor.remote_battery", "state": "9", "attributes": {"friendly_name": "Remote battery", "unit_of_measurement": "%", "device_class": "battery"}},
    {"entity_id": "binary_sensor.sink_leak", "state": "on", "attributes": {"friendly_name": "Sink leak", "device_class": "moisture"}},
    {"entity_id": "scene.movie", "state": "unknown", "attributes": {"friendly_name": "Movie night"}},
    {"entity_id": "person.alex", "state": "not_home", "attributes": {"friendly_name": "Alex"}},
]


def _fake_ha(calls):
    def call(method, path, body=None, base="", tok=""):
        calls.append((method, path, body))
        if path == "/api/config":
            return {"location_name": "Casa", "version": "2026.11.1"}
        if path == "/api/states":
            return [dict(s) for s in STATES]
        if path.startswith("/api/states/"):
            eid = path.split("/api/states/", 1)[1]
            st = next((s for s in STATES if s["entity_id"] == eid), None)
            return {**st, "state": "off" if st["state"] == "on" else "on"} if st else None
        if path.startswith("/api/services/"):
            return []
        if path == "/api/template":
            ids = json.loads(body["template"].split("{{ ", 1)[1].split(" | map", 1)[0])
            return json.dumps([("dev_" + e.split(".")[1]) if e in ("lock.front_door", "sensor.living_temp", "light.kitchen") else None for e in ids])
        raise AssertionError(path)
    return call


def _setup(client, monkeypatch):
    calls = []
    monkeypatch.setattr(ha, "_call", _fake_ha(calls))
    ha.forget()
    s = client.post("/api/ha/settings", json={"url": "http://ha.lan:8123/", "token": "s3cret-token"}).json()
    assert s["enabled"] and s["url"] == "http://ha.lan:8123" and s["hasToken"] and "token" not in s and "s3cret" not in str(s)
    return calls


def _a_display(client, label="Kitchen wall"):
    """A wall display paired by whoever is signed in, and a way to ask as that display (its app password alone)."""
    p = client.post("/api/wall/pair", json={"label": label}).json()
    assert client.post(f"/api/wall/pair/code/{p['code']}").status_code == 200
    h = {"Authorization": f"Bearer {client.get('/api/wall/pair/' + p['token']).json()['password']}"}

    def ask(method, path, **kw):
        kept = list(client.cookies.jar)
        client.cookies.clear()
        try:
            return client.request(method, path, headers=h, **kw)
        finally:
            client.cookies.clear()
            for c in kept:
                client.cookies.jar.set_cookie(c)
    return ask


def test_off_until_set_up(client):
    assert client.get("/api/ha").json() == {"enabled": False}
    s = client.get("/api/ha/settings").json()
    assert s["enabled"] is False and s["hasToken"] is False and s["entities"] == [] and s["builtinAlerts"] is True
    assert client.post("/api/ha/settings", json={"url": "ha.lan"}).status_code == 400  # http:// first
    assert client.post("/api/ha/test", json={}).status_code == 400
    assert client.get("/api/ha/search?q=kitchen").json() == {"items": []}


def test_test_and_card(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    t = client.post("/api/ha/test", json={}).json()
    assert t == {"ok": True, "name": "Casa", "version": "2026.11.1", "entities": len(STATES)}
    n = len(calls)
    r = client.post("/api/ha/test", json={"url": "http://elsewhere.example"})
    assert r.status_code == 400 and "Type the token again" in r.json()["detail"], "the saved token goes to the saved address only"
    assert len(calls) == n, "nothing was sent"
    ents = [{"id": "light.kitchen", "control": True}, {"id": "lock.front_door", "name": "Front", "control": True, "wall": True},
            {"id": "binary_sensor.garage", "wall": True, "alert": "on"}, {"id": "sensor.living_temp", "wall": True},
            {"id": "scene.movie", "control": True}, {"id": "person.alex"}, {"id": "light.gone"}]
    s = client.post("/api/ha/settings", json={"entities": ents}).json()
    assert [e["id"] for e in s["entities"]] == [e["id"] for e in ents] and s["entities"][1] == {"id": "lock.front_door", "name": "Front", "control": True, "wall": True, "alert": ""}
    d = client.get("/api/ha").json()
    assert d["enabled"] and d["name"] == "Casa" and d["url"] == "http://ha.lan:8123" and d["wall"] == ["lock.front_door", "binary_sensor.garage", "sensor.living_temp"]
    by = {i["id"]: i for i in d["items"]}
    assert by["light.kitchen"]["text"] == "On · 50%" and by["light.kitchen"]["on"] is True and by["light.kitchen"]["control"] is True
    assert by["lock.front_door"]["name"] == "Front" and by["lock.front_door"]["text"] == "Locked" and by["lock.front_door"]["on"] is False
    assert by["binary_sensor.garage"]["text"] == "Open" and by["binary_sensor.garage"]["control"] is False
    assert by["sensor.living_temp"]["text"] == "21.5°C" and by["scene.movie"]["text"] == "Tap to run" and by["person.alex"]["text"] == "Away"
    assert by["light.gone"]["state"] == "missing" and by["light.gone"]["control"] is False
    # the device each belongs to (for the link to its page), asked once through the template API
    assert by["lock.front_door"]["device"] == "dev_front_door" and "device" not in by["person.alex"]
    assert sum(1 for c in calls if c[1] == "/api/template") == 1
    # what needs attention: the garage (its "alert when"), and built in: the leak and the low battery
    assert [(a["id"], a["text"]) for a in d["alerts"]] == [("binary_sensor.garage", "Open"), ("binary_sensor.sink_leak", "Leak"), ("sensor.remote_battery", "Battery 9%")]
    client.post("/api/ha/settings", json={"builtinAlerts": False})
    assert [a["id"] for a in client.get("/api/ha").json()["alerts"]] == ["binary_sensor.garage"]
    # one call to Home Assistant for the states, however many pages ask within a few seconds
    n = sum(1 for c in calls if c[1] == "/api/states")
    client.get("/api/ha"); client.get("/api/ha")
    assert sum(1 for c in calls if c[1] == "/api/states") == n


def test_switching_needs_the_admins_tick(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    client.post("/api/ha/settings", json={"entities": [{"id": "light.kitchen", "control": True}, {"id": "switch.heater"}, {"id": "scene.movie", "control": True}, {"id": "lock.front_door", "control": True}]})
    r = client.post("/api/ha/light.kitchen/toggle")
    assert r.status_code == 200 and r.json()["state"] == "off", r.text
    assert ("POST", "/api/services/homeassistant/toggle", {"entity_id": "light.kitchen"}) in calls
    assert client.post("/api/ha/switch.heater/toggle").status_code == 403       # on the card, not ticked
    assert client.post("/api/ha/sensor.living_temp/toggle").status_code == 403  # not on the card
    assert client.post("/api/ha/light.kitchen/dim").status_code == 400
    assert client.post("/api/ha/scene.movie/off").status_code == 400            # a scene has no off
    assert client.post("/api/ha/scene.movie/toggle").status_code == 200
    assert ("POST", "/api/services/scene/turn_on", {"entity_id": "scene.movie"}) in calls
    assert client.post("/api/ha/lock.front_door/off").status_code == 200
    assert ("POST", "/api/services/lock/unlock", {"entity_id": "lock.front_door"}) in calls
    assert [i["control"] for i in client.get("/api/ha").json()["items"]] == [True, False, True, True]
    # an editor switches the ticked ones too; a viewer reads the states and switches nothing
    testing.add_account(client, {"name": "mum", "password": "secret123", "role": "editor"})
    testing.add_account(client, {"name": "kid", "password": "secret123", "role": "viewer"})
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"name": "mum", "password": "secret123"}).status_code == 200
    assert client.post("/api/ha/light.kitchen/toggle").status_code == 200
    assert client.get("/api/ha").json()["items"][0]["control"] is True
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"name": "kid", "password": "secret123"}).status_code == 200
    d = client.get("/api/ha").json()
    assert d["enabled"] is True and d["items"][0]["state"] and not any(i["control"] for i in d["items"])
    n = len(calls)
    assert client.post("/api/ha/light.kitchen/toggle").status_code == 403
    assert client.post("/api/ha/lock.front_door/off").status_code == 403
    assert client.post("/api/ha/light.kitchen/set", json={"temperature": 20}).status_code == 403
    assert len(calls) == n, "nothing reached Home Assistant"
    with client.stream("GET", "/api/ha/events?once=1") as r:  # the stream is the viewer's copy as well
        line = next(l for l in r.iter_lines() if l.startswith("data: "))
        assert not any(i["control"] for i in json.loads(line[6:])["items"])
    assert client.get("/api/ha/settings").status_code == 403
    assert client.post("/api/ha/settings", json={"entities": []}).status_code == 403
    assert client.post("/api/ha/test", json={}).status_code == 403


def test_search(client, monkeypatch):
    _setup(client, monkeypatch)
    client.post("/api/ha/settings", json={"entities": [{"id": "lock.front_door", "control": True}]})
    found = client.get("/api/ha/search?q=door").json()["items"]
    assert [f["id"] for f in found] == ["lock.front_door", "binary_sensor.garage"]  # the card's first, then by name
    assert found[0]["control"] is True and found[0]["chosen"] is True and found[1]["control"] is False
    assert found[0]["device"] == "dev_front_door" and "device" not in found[1]
    assert [f["id"] for f in client.get("/api/ha/search?q=living temp").json()["items"]] == ["sensor.living_temp"]
    assert client.get("/api/ha/search?q=").json()["items"] == []


def test_rooms_and_a_wall_displays_own_page(client, monkeypatch):
    """A room is an area of Home Assistant, with what Home Assistant has in it: no second list. A wall display has a
    Home page of its own: rooms whole, single things from any room or from none, and what it leaves out. A tap
    switches what an admin chose for a display, by its kind or on the admin's word, and nothing else."""
    calls = []
    monkeypatch.setattr(ha, "_call", _fake_ha(calls))
    asked = []

    def registries():
        asked.append(1)
        return [[{"area_id": "living_room", "name": "Living room"}, {"area_id": "attic", "name": "Attic"}, {"area_id": "hall", "name": "Hall"}],
                [{"id": "dev_lock", "area_id": "living_room"}],
                [{"entity_id": "light.kitchen", "area_id": "living_room"}, {"entity_id": "sensor.living_temp", "area_id": "living_room"},
                 {"entity_id": "lock.front_door", "device_id": "dev_lock"},                                      # in its device's area
                 {"entity_id": "scene.movie", "area_id": "living_room", "hidden_by": "user"},                   # hidden in Home Assistant
                 {"entity_id": "switch.heater", "area_id": "living_room", "entity_category": "config"},        # kept aside there
                 {"entity_id": "binary_sensor.garage", "area_id": "hall"}, {"entity_id": "sensor.remote_battery", "area_id": "hall"},
                 {"entity_id": "light.not_there", "area_id": "living_room"}, {"entity_id": "light.elsewhere"},
                 {"entity_id": "binary_sensor.sink_leak"}]]                                                      # in no area; a person is not in the registry at all
    monkeypatch.setattr(ha, "_registries", registries)
    ha.forget(devices=True)
    assert client.get("/api/ha/rooms").json() == {"enabled": False, "rooms": [], "canEdit": False}
    client.post("/api/ha/settings", json={"url": "http://ha.lan:8123/", "token": "s3cret-token"})
    # the rooms, each with how many things it shows as its own
    assert client.get("/api/ha/rooms").json() == {"enabled": True, "canEdit": True, "rooms": [
        {"id": "attic", "name": "Attic", "count": 0}, {"id": "hall", "name": "Hall", "count": 1}, {"id": "living_room", "name": "Living room", "count": 3}]}
    assert len(asked) == 1 and client.get("/api/ha/rooms").status_code == 200 and len(asked) == 1  # the registries are kept a while
    # a room as it is by itself: what is switched before what is only read; nothing is switched before an admin chose it for a display
    d = client.get("/api/ha/rooms/living_room").json()
    assert d["enabled"] and d["name"] == "Living room"
    assert [(i["id"], i["control"], i["tap"], i["canTap"]) for i in d["items"]] == [
        ("light.kitchen", False, True, True), ("lock.front_door", False, False, True), ("sensor.living_temp", False, False, False),
        ("switch.heater", False, False, True)]
    assert d["items"][0]["light"]["brightness"] == 50 and d["items"][0]["light"]["dims"] is True and d["items"][2]["text"] == "21.5°C"
    # what Home Assistant keeps aside is shown with its device and is no tile; a device's things say which device
    assert [i.get("aside", False) for i in d["items"]] == [False, False, False, True] and d["items"][1]["device"] == "dev_lock"
    assert client.get("/api/ha/rooms/nowhere").status_code == 404
    # for an admin to pick from: what a room leaves out too, and what is in no room
    assert [(i["id"], i["own"]) for i in client.get("/api/ha/rooms/hall").json()["items"]] == [("binary_sensor.garage", True)]
    assert [(i["id"], i["own"]) for i in client.get("/api/ha/rooms/hall?edit=1").json()["items"]] == [("binary_sensor.garage", True), ("sensor.remote_battery", False)]
    assert [(i["id"], i["own"]) for i in client.get("/api/ha/rooms/-?edit=1").json()["items"]] == [("binary_sensor.sink_leak", True), ("person.alex", False)]
    assert client.post("/api/ha/light.kitchen/toggle").status_code == 403
    # by its kind: a script picked for a display is run by a tap, a lock or a cover is only shown, a device's own setting too
    assert ha._tap("script.good_night", False) and not ha._tap("lock.back_door", False) and not ha._tap("cover.blind", False) and not ha._tap("switch.child_lock", True)
    # a display is known by the app password it signed in with; a browser has no Home page of its own
    assert client.get("/api/ha/display").status_code == 400 and client.put("/api/ha/display", json={"rooms": ["living_room"]}).status_code == 400
    wall = _a_display(client)
    assert wall("GET", "/api/ha/display").json() == {"enabled": True, "live": False, "rooms": [], "things": [], "not": [], "items": []}
    assert wall("PUT", "/api/ha/display", json={"rooms": "living_room"}).status_code == 400
    assert wall("PUT", "/api/ha/display", json={"things": ["Light Kitchen"]}).status_code == 400
    # the living room whole but for its lock, the garage door of the hall, and a person, who is in no room: kept as it
    # counts (a room that is not there, a thing its room shows anyway, a thing that is not there, a thing never shown)
    d = wall("PUT", "/api/ha/display", json={"rooms": ["living_room", "nowhere"], "things": ["binary_sensor.garage", "light.kitchen", "person.alex", "light.gone"],
                                             "not": ["lock.front_door", "sensor.remote_battery"]}).json()
    assert (d["rooms"], d["things"], d["not"]) == (["living_room"], ["binary_sensor.garage", "person.alex"], ["lock.front_door"])
    assert [(i["id"], i["room"], i["area"], i["control"]) for i in d["items"]] == [
        ("light.kitchen", "Living room", "living_room", True), ("sensor.living_temp", "Living room", "living_room", False),
        ("switch.heater", "Living room", "living_room", False), ("binary_sensor.garage", "Hall", "hall", False), ("person.alex", "", "-", False)]
    assert d["items"][2]["aside"] is True and wall("GET", "/api/ha/display").json() == d
    assert client.get("/api/ha").json()["items"] == []  # the card has none of it
    # an admin chose it for a display: the light is switched by a tap; the lock is not on it, a device's setting is only shown
    assert client.post("/api/ha/light.kitchen/toggle").status_code == 200
    assert client.post("/api/ha/lock.front_door/off").status_code == 403 and client.post("/api/ha/switch.heater/toggle").status_code == 403
    assert client.post("/api/ha/light.kitchen/set", json={"brightness": 30}).status_code == 200
    assert ("POST", "/api/services/light/turn_on", {"entity_id": "light.kitchen", "brightness_pct": 30}) in calls
    assert client.post("/api/ha/light.kitchen/set", json={"brightness": 0}).status_code == 400
    assert client.get("/api/ha/rooms/living_room").json()["items"][0]["control"] is True
    # the admin's word: the lock and the heater by a tap (a word that says what the kind does is not kept); a sensor has nothing to tap
    assert client.put("/api/ha/taps", json={"sensor.living_temp": True}).status_code == 400 and client.put("/api/ha/taps", json={"lock.front_door": "yes"}).status_code == 400
    assert client.put("/api/ha/taps", json={"lock.front_door": True, "switch.heater": True, "light.kitchen": True}).json() == {"taps": {"lock.front_door": True, "switch.heater": True}}
    assert client.post("/api/ha/switch.heater/toggle").status_code == 200
    assert client.post("/api/ha/lock.front_door/off").status_code == 403   # still on no display
    d = wall("PUT", "/api/ha/display", json={"rooms": ["living_room"], "things": ["binary_sensor.garage"]}).json()
    assert [(i["id"], i["control"]) for i in d["items"]] == [("light.kitchen", True), ("lock.front_door", True), ("sensor.living_temp", False), ("switch.heater", True),
                                                             ("binary_sensor.garage", False)]
    assert client.post("/api/ha/lock.front_door/off").status_code == 200
    assert client.put("/api/ha/taps", json={"light.kitchen": False}).json()["taps"]["light.kitchen"] is False
    assert client.post("/api/ha/light.kitchen/toggle").status_code == 403 and wall("GET", "/api/ha/display").json()["items"][0]["control"] is False
    assert client.put("/api/ha/taps", json={"light.kitchen": None}).json() == {"taps": {"lock.front_door": True, "switch.heater": True}}
    # a viewer's display: what the rooms show by themselves to choose from, nothing switched, and none of the admin's part
    testing.add_account(client, {"name": "kid", "password": "secret123", "role": "viewer"})
    testing.add_account(client, {"name": "pat", "password": "secret123", "role": "editor"})
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"name": "kid", "password": "secret123"}).status_code == 200
    got = client.get("/api/ha/rooms").json()
    assert got["canEdit"] is False and [r["id"] for r in got["rooms"]] == ["attic", "hall", "living_room"]
    kids = _a_display(client, "Kid's room")
    d = kids("PUT", "/api/ha/display", json={"rooms": ["living_room"], "things": ["binary_sensor.garage", "person.alex", "sensor.remote_battery"]}).json()
    assert d["things"] == ["binary_sensor.garage"] and len(d["items"]) == 5 and not any(i["control"] for i in d["items"])
    assert client.post("/api/ha/lock.front_door/off").status_code == 403
    assert client.get("/api/ha/rooms/living_room?edit=1").status_code == 403 and client.get("/api/ha/rooms/-").status_code == 403
    assert client.put("/api/ha/taps", json={"lock.front_door": False}).status_code == 403
    # an editor's display switches what an admin chose for a display, and an editor's own choice lets nothing be switched
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"name": "pat", "password": "secret123"}).status_code == 200
    pats = _a_display(client, "Pat's desk")
    d = pats("PUT", "/api/ha/display", json={"rooms": ["living_room"]}).json()
    assert [(i["id"], i["control"]) for i in d["items"]][:2] == [("light.kitchen", True), ("lock.front_door", True)]
    assert pats("POST", "/api/ha/light.kitchen/toggle").status_code == 200
    # the admin's display is revoked: its choice goes with its app password, and nothing is switched any more
    pid = next(r["id"] for r in shared_db.q("SELECT id FROM ios_app_passwords WHERE label = %s", ("Kitchen wall",)))
    shared_db.ex("DELETE FROM ios_app_passwords WHERE id = %s", (pid,))
    ha.reload()
    assert not any(i["control"] for i in pats("GET", "/api/ha/display").json()["items"])
    assert pats("POST", "/api/ha/light.kitchen/toggle").status_code == 403


def test_a_media_player(client, monkeypatch):
    """What plays, its picture through this server, and play, pause, skip and volume as the player offers them."""
    calls = []
    st = {"entity_id": "media_player.den", "state": "playing", "attributes": {
        "friendly_name": "Den", "media_title": "So What", "media_artist": "Miles Davis", "media_album_name": "Kind of Blue", "volume_level": 0.4,
        "entity_picture": "/api/media_player_proxy/media_player.den?token=t&cache=c", "supported_features": 1 | 4 | 32 | 16384}}

    def call(method, path, body=None, base="", tok=""):
        calls.append((method, path, body))
        return [dict(st)] if path == "/api/states" else [] if path.startswith("/api/services/") else dict(st) if path.startswith("/api/states/") else None
    monkeypatch.setattr(ha, "_call", call)
    monkeypatch.setattr(ha, "_raw", lambda path: (b"\x89PNG", "image/png; charset=binary") if path.startswith("/api/media_player_proxy/") else (b"<html>", "text/html"))
    ha.forget(devices=True)
    client.post("/api/ha/settings", json={"url": "http://ha.lan:8123/", "token": "s3cret-token", "entities": [{"id": "media_player.den", "control": True}]})
    m = client.get("/api/ha").json()["items"][0]["media"]
    assert m["title"] == "So What" and m["artist"] == "Miles Davis" and m["album"] == "Kind of Blue" and m["volume"] == 40
    assert (m["canPause"], m["canPlay"], m["canNext"], m["canPrevious"], m["canVolume"]) == (True, True, True, False, True)
    assert m["picture"].startswith("api/ha/media_player.den/picture?v=") and "token" not in m["picture"]
    r = client.get("/" + m["picture"])
    assert r.status_code == 200 and r.content == b"\x89PNG" and r.headers["content-type"] == "image/png"
    assert client.get("/api/ha/light.kitchen/picture").status_code == 404
    assert client.post("/api/ha/media_player.den/set", json={"action": "next"}).status_code == 200
    assert ("POST", "/api/services/media_player/media_next_track", {"entity_id": "media_player.den"}) in calls
    assert client.post("/api/ha/media_player.den/set", json={"action": "previous"}).status_code == 400   # it has none
    assert client.post("/api/ha/media_player.den/set", json={"volume": 55}).status_code == 200
    assert ("POST", "/api/services/media_player/volume_set", {"entity_id": "media_player.den", "volume_level": 0.55}) in calls
    assert client.post("/api/ha/media_player.den/set", json={"volume": 101}).status_code == 400
    st["attributes"]["entity_picture"] = "https://images.example.com/cover.jpg"   # one anyone may fetch: named as it is
    ha.forget()
    assert client.get("/api/ha").json()["items"][0]["media"]["picture"] == "https://images.example.com/cover.jpg"
    assert client.get("/api/ha/media_player.den/picture").status_code == 404        # this server fetches nothing from elsewhere


def test_a_purifier_and_what_else_is_set(client, monkeypatch):
    """A wall display's panels: an air purifier (a fan) with its speed, its modes and its swing, and its own settings and
    filter beside it; a thermostat's swing and humidity; a light's white and color; a vacuum; a select and a number.
    Each checked against what the entity offers, and only where a tap is let in."""
    calls = []
    states = {s["entity_id"]: s for s in [
        {"entity_id": "fan.purifier", "state": "on", "attributes": {"friendly_name": "Purifier", "supported_features": 1 | 2 | 8 | 16 | 32, "percentage": 33,
                                                                    "percentage_step": 33.333, "preset_mode": "auto", "preset_modes": ["auto", "sleep"], "oscillating": False}},
        {"entity_id": "switch.purifier_child_lock", "state": "off", "attributes": {"friendly_name": "Purifier child lock"}},
        {"entity_id": "select.purifier_display", "state": "dim", "attributes": {"friendly_name": "Purifier display", "options": ["off", "dim", "bright"]}},
        {"entity_id": "sensor.purifier_filter", "state": "71", "attributes": {"friendly_name": "Purifier filter life", "unit_of_measurement": "%"}},
        {"entity_id": "sensor.purifier_signal", "state": "-60", "attributes": {"friendly_name": "Purifier signal", "unit_of_measurement": "dBm", "device_class": "signal_strength"}},
        {"entity_id": "sensor.purifier_pm25", "state": "4", "attributes": {"friendly_name": "Purifier PM2.5", "unit_of_measurement": "µg/m³", "device_class": "pm25"}},
        {"entity_id": "climate.den", "state": "cool", "attributes": {"friendly_name": "Den", "supported_features": 1 | 4 | 8 | 32, "temperature": 22, "hvac_modes": ["off", "cool"],
                                                                     "swing_mode": "off", "swing_modes": ["off", "vertical"], "humidity": 45, "min_humidity": 35, "max_humidity": 60}},
        {"entity_id": "light.lamp", "state": "on", "attributes": {"friendly_name": "Lamp", "supported_color_modes": ["color_temp", "hs"], "brightness": 255, "color_temp_kelvin": 2700,
                                                                  "min_color_temp_kelvin": 2200, "max_color_temp_kelvin": 6500, "rgb_color": [255, 180, 107],
                                                                  "supported_features": 4, "effect_list": ["none", "candle"]}},
        {"entity_id": "vacuum.robot", "state": "docked", "attributes": {"friendly_name": "Robot", "supported_features": 4 | 8 | 16 | 32 | 512 | 8192, "fan_speed": "standard",
                                                                        "fan_speed_list": ["quiet", "standard", "max"]}},
        {"entity_id": "input_number.volume_limit", "state": "40.0", "attributes": {"friendly_name": "Volume limit", "min": 0, "max": 80, "step": 5}},
        {"entity_id": "humidifier.den", "state": "on", "attributes": {"friendly_name": "Humidifier", "supported_features": 1, "humidity": 45, "min_humidity": 30, "max_humidity": 70,
                                                                      "mode": "normal", "available_modes": ["normal", "eco"]}},
    ]}

    def call(method, path, body=None, base="", tok=""):
        calls.append((method, path, body))
        if path == "/api/config":
            return {"location_name": "Casa", "version": "2026.11.1"}
        if path == "/api/states":
            return list(states.values())
        if path.startswith("/api/states/"):
            return states.get(path.split("/api/states/", 1)[1])
        if path.startswith("/api/services/"):
            return [states[body["entity_id"]]]
        raise AssertionError(path)
    monkeypatch.setattr(ha, "_call", call)
    monkeypatch.setattr(ha, "_registries", lambda: [
        [{"area_id": "den", "name": "Den"}], [{"id": "dev_purifier", "area_id": "den"}],
        [{"entity_id": "fan.purifier", "device_id": "dev_purifier"}, {"entity_id": "sensor.purifier_pm25", "device_id": "dev_purifier"},
         {"entity_id": "switch.purifier_child_lock", "device_id": "dev_purifier", "entity_category": "config"},
         {"entity_id": "select.purifier_display", "device_id": "dev_purifier", "entity_category": "config"},
         {"entity_id": "sensor.purifier_filter", "device_id": "dev_purifier", "entity_category": "diagnostic"},
         {"entity_id": "sensor.purifier_signal", "device_id": "dev_purifier", "entity_category": "diagnostic"}] +
        [{"entity_id": e, "area_id": "den"} for e in ("climate.den", "light.lamp", "vacuum.robot", "input_number.volume_limit", "humidifier.den")]])
    monkeypatch.setattr(ha.time, "sleep", lambda s: None)
    ha.forget(devices=True)
    client.post("/api/ha/settings", json={"url": "http://ha.lan:8123", "token": "s3cret-token"})
    assert client.get("/api/ha/rooms").json()["rooms"] == [{"id": "den", "name": "Den", "count": 7}]   # its own things: not the purifier's settings
    wall = _a_display(client)
    by = {i["id"]: i for i in wall("PUT", "/api/ha/display", json={"rooms": ["den"]}).json()["items"]}
    assert "sensor.purifier_signal" not in by    # a signal strength is nobody's business on a wall
    assert by["fan.purifier"]["fan"] == {"speed": 33, "step": 33.333, "canSpeed": True, "oscillating": False, "canOscillate": True, "direction": None, "canDirection": False,
                                         "preset": "auto", "presets": ["auto", "sleep"]}
    assert by["fan.purifier"]["text"] == "On · Auto" and by["fan.purifier"]["device"] == "dev_purifier" and by["fan.purifier"]["control"] and "aside" not in by["fan.purifier"]
    # the purifier's own settings and its filter: with it (the same device), shown, and not set until the admin says so
    for eid in ("switch.purifier_child_lock", "select.purifier_display", "sensor.purifier_filter"):
        assert by[eid]["aside"] is True and by[eid]["device"] == "dev_purifier" and by[eid]["control"] is False, eid
    assert by["select.purifier_display"]["select"] == {"option": "dim", "options": ["off", "dim", "bright"]} and by["sensor.purifier_filter"]["text"] == "71%"
    assert "aside" not in by["sensor.purifier_pm25"] and by["sensor.purifier_pm25"]["device"] == "dev_purifier"
    assert client.post("/api/ha/select.purifier_display/set", json={"option": "off"}).status_code == 403
    assert client.post("/api/ha/switch.purifier_child_lock/on").status_code == 403

    def did(domain, service, **data):
        return ("POST", f"/api/services/{domain}/{service}", data) in calls
    # the purifier
    assert client.post("/api/ha/fan.purifier/set", json={"speed": 66}).status_code == 200 and did("fan", "set_percentage", entity_id="fan.purifier", percentage=66)
    assert client.post("/api/ha/fan.purifier/set", json={"speed": 0}).status_code == 200 and did("fan", "turn_off", entity_id="fan.purifier")
    assert client.post("/api/ha/fan.purifier/set", json={"speed": 101}).status_code == 400
    assert client.post("/api/ha/fan.purifier/set", json={"preset": "sleep"}).status_code == 200 and did("fan", "set_preset_mode", entity_id="fan.purifier", preset_mode="sleep")
    assert client.post("/api/ha/fan.purifier/set", json={"preset": "turbo"}).status_code == 400
    assert client.post("/api/ha/fan.purifier/set", json={"oscillating": True}).status_code == 200 and did("fan", "oscillate", entity_id="fan.purifier", oscillating=True)
    assert client.post("/api/ha/fan.purifier/set", json={"oscillating": "yes"}).status_code == 400
    assert client.post("/api/ha/fan.purifier/set", json={"direction": "reverse"}).status_code == 400   # it turns one way only
    assert client.post("/api/ha/fan.purifier/set", json={}).status_code == 400
    # the admin lets the display into its settings
    assert client.put("/api/ha/taps", json={"select.purifier_display": True, "switch.purifier_child_lock": True}).status_code == 200
    by = {i["id"]: i for i in wall("PUT", "/api/ha/display", json={"rooms": ["den"], "not": ["sensor.purifier_filter"]}).json()["items"]}
    assert by["select.purifier_display"]["control"] and by["switch.purifier_child_lock"]["control"] and "sensor.purifier_filter" not in by
    # a display with the purifier alone, not its room: its own settings and its filter come with it, the room's other things do not
    desk = _a_display(client, "Desk")
    d = desk("PUT", "/api/ha/display", json={"things": ["fan.purifier"]}).json()
    assert [(i["id"], i.get("aside", False)) for i in d["items"]] == [("fan.purifier", False), ("switch.purifier_child_lock", True), ("select.purifier_display", True),
                                                                      ("sensor.purifier_filter", True)]
    d = desk("PUT", "/api/ha/display", json={"things": ["fan.purifier"], "not": ["sensor.purifier_filter", "light.lamp"]}).json()
    assert d["not"] == ["sensor.purifier_filter"] and [i["id"] for i in d["items"]] == ["fan.purifier", "switch.purifier_child_lock", "select.purifier_display"]
    assert desk("PUT", "/api/ha/display", json={}).json()["items"] == []
    assert client.post("/api/ha/select.purifier_display/set", json={"option": "off"}).status_code == 200
    assert did("select", "select_option", entity_id="select.purifier_display", option="off")
    assert client.post("/api/ha/select.purifier_display/set", json={"option": "disco"}).status_code == 400
    assert client.post("/api/ha/switch.purifier_child_lock/on").status_code == 200
    assert client.post("/api/ha/sensor.purifier_pm25/set", json={"value": 1}).status_code == 400
    # the thermostat's swing and humidity
    c = by["climate.den"]["climate"]
    assert (c["swing"], c["swings"], c["canHumidity"], c["targetHumidity"], c["minHumidity"], c["maxHumidity"]) == ("off", ["off", "vertical"], True, 45, 35, 60)
    assert client.post("/api/ha/climate.den/set", json={"swing": "vertical"}).status_code == 200 and did("climate", "set_swing_mode", entity_id="climate.den", swing_mode="vertical")
    assert client.post("/api/ha/climate.den/set", json={"swing": "both"}).status_code == 400
    assert client.post("/api/ha/climate.den/set", json={"humidity": 50}).status_code == 200 and did("climate", "set_humidity", entity_id="climate.den", humidity=50)
    assert client.post("/api/ha/climate.den/set", json={"humidity": 90}).status_code == 400
    # the light's white, color and effect
    lt = by["light.lamp"]["light"]
    assert (lt["canKelvin"], lt["kelvin"], lt["minKelvin"], lt["maxKelvin"], lt["canColor"], lt["color"], lt["effects"]) == (True, 2700, 2200, 6500, True, [255, 180, 107], ["none", "candle"])
    assert client.post("/api/ha/light.lamp/set", json={"kelvin": 4000}).status_code == 200 and did("light", "turn_on", entity_id="light.lamp", color_temp_kelvin=4000)
    assert client.post("/api/ha/light.lamp/set", json={"kelvin": 9000}).status_code == 400
    assert client.post("/api/ha/light.lamp/set", json={"color": [0, 120, 255]}).status_code == 200 and did("light", "turn_on", entity_id="light.lamp", rgb_color=[0, 120, 255])
    assert client.post("/api/ha/light.lamp/set", json={"color": [0, 120, 256]}).status_code == 400
    assert client.post("/api/ha/light.lamp/set", json={"color": "red"}).status_code == 400
    assert client.post("/api/ha/light.lamp/set", json={"effect": "candle"}).status_code == 200 and did("light", "turn_on", entity_id="light.lamp", effect="candle")
    assert client.post("/api/ha/light.lamp/set", json={"effect": "strobe"}).status_code == 400
    # the vacuum
    assert by["vacuum.robot"]["vacuum"] == {"canStart": True, "canPause": True, "canStop": True, "canDock": True, "canLocate": True, "canSpot": False,
                                            "fan": "standard", "fans": ["quiet", "standard", "max"]}
    assert client.post("/api/ha/vacuum.robot/set", json={"action": "start"}).status_code == 200 and did("vacuum", "start", entity_id="vacuum.robot")
    assert client.post("/api/ha/vacuum.robot/set", json={"action": "dock"}).status_code == 200 and did("vacuum", "return_to_base", entity_id="vacuum.robot")
    assert client.post("/api/ha/vacuum.robot/set", json={"action": "spot"}).status_code == 400
    assert client.post("/api/ha/vacuum.robot/set", json={"fan": "max"}).status_code == 200 and did("vacuum", "set_fan_speed", entity_id="vacuum.robot", fan_speed="max")
    # a number, a humidifier
    assert by["input_number.volume_limit"]["number"] == {"value": 40.0, "min": 0, "max": 80, "step": 5, "unit": ""}
    assert client.post("/api/ha/input_number.volume_limit/set", json={"value": 55}).status_code == 200 and did("input_number", "set_value", entity_id="input_number.volume_limit", value=55.0)
    assert client.post("/api/ha/input_number.volume_limit/set", json={"value": 81}).status_code == 400
    assert client.post("/api/ha/input_number.volume_limit/set", json={"value": True}).status_code == 400
    assert by["humidifier.den"]["humidifier"] == {"target": 45, "current": None, "min": 30, "max": 70, "mode": "normal", "modes": ["normal", "eco"], "action": None}
    assert by["humidifier.den"]["text"] == "On · 45%"
    assert client.post("/api/ha/humidifier.den/set", json={"humidity": 55}).status_code == 200 and did("humidifier", "set_humidity", entity_id="humidifier.den", humidity=55)
    assert client.post("/api/ha/humidifier.den/set", json={"mode": "eco"}).status_code == 200 and did("humidifier", "set_mode", entity_id="humidifier.den", mode="eco")
    assert client.post("/api/ha/humidifier.den/set", json={"humidity": 20}).status_code == 400


def test_layout_has_the_home_card(client):
    L = client.put("/api/me/layout", json={"hidden": ["home"], "cards": ["home", "bookmarks"]}).json()
    assert L["hidden"] == ["home"] and L["cards"] == ["home", "bookmarks"]


def test_switching_waits_for_a_slow_device(client, monkeypatch):
    """A Zigbee bulb reports its new state a moment after the service call: the answer is the new state, not the old."""
    calls = []
    state = {"v": "off", "reads": 0}

    def call(method, path, body=None, base="", tok=""):
        calls.append((method, path))
        if path == "/api/states":
            return [{"entity_id": "light.slow", "state": state["v"], "attributes": {"friendly_name": "Slow"}, "last_updated": "t0"}]
        if path == "/api/states/light.slow":
            state["reads"] += 1
            if state["reads"] >= 3:   # the device answers on the third read only
                state["v"] = "on"
            return {"entity_id": "light.slow", "state": state["v"], "attributes": {"friendly_name": "Slow"}, "last_updated": "t0" if state["v"] == "off" else "t1"}
        if path.startswith("/api/services/"):
            return []   # nothing changed yet, as far as Home Assistant knows
        if path == "/api/template":
            return "[null]"
        raise AssertionError(path)
    monkeypatch.setattr(ha, "_call", call)
    monkeypatch.setattr(ha.time, "sleep", lambda s: None)
    ha.forget()
    client.post("/api/ha/settings", json={"url": "http://ha.lan:8123", "token": "s3cret-token", "entities": [{"id": "light.slow", "control": True}]})
    assert client.get("/api/ha").json()["items"][0]["text"] == "Off"
    r = client.post("/api/ha/light.slow/toggle").json()
    assert r["state"] == "on" and r["text"] == "On", r
    assert state["reads"] == 3


def test_climate_and_cover_popups(client, monkeypatch):
    """The popups' /set: a thermostat's temperature, mode, fan and preset, a cover's open / close / stop / position,
    each checked against what the entity offers and against the admin's control tick."""
    calls = []
    states = {
        "climate.living": {"entity_id": "climate.living", "state": "heat", "attributes": {"friendly_name": "Thermostat", "current_temperature": 20.5, "temperature": 21.0, "min_temp": 7, "max_temp": 30,
                                                                                          "hvac_modes": ["off", "heat", "cool", "auto"], "hvac_action": "heating", "fan_modes": ["auto", "low", "high"], "fan_mode": "auto", "preset_modes": ["home", "away"], "preset_mode": "home"}},
        "cover.garage": {"entity_id": "cover.garage", "state": "closed", "attributes": {"friendly_name": "Garage", "supported_features": 11}},   # open, close, stop; no position
        "cover.blind": {"entity_id": "cover.blind", "state": "open", "attributes": {"friendly_name": "Blind", "supported_features": 15, "current_position": 60}},
    }

    def call(method, path, body=None, base="", tok=""):
        calls.append((method, path, body))
        if path == "/api/config":
            return {"location_name": "Casa", "version": "2026.11.1", "unit_system": {"temperature": "°F"}}
        if path == "/api/states":
            return list(states.values())
        if path.startswith("/api/states/"):
            return states.get(path.split("/api/states/", 1)[1])
        if path == "/api/template":
            return "[null, null, null]"
        if path.startswith("/api/services/climate/"):
            a = states["climate.living"]["attributes"]
            a.update({k: v for k, v in body.items() if k != "entity_id"} if "temperature" in body else {})
            if "hvac_mode" in body:
                states["climate.living"]["state"] = body["hvac_mode"]
            if "fan_mode" in body:
                a["fan_mode"] = body["fan_mode"]
            return [states["climate.living"]]
        if path.startswith("/api/services/cover/"):
            st = states[body["entity_id"]]
            svc = path.rsplit("/", 1)[1]
            st["state"] = {"open_cover": "opening", "close_cover": "closing", "stop_cover": st["state"], "set_cover_position": "open"}[svc]
            if svc == "set_cover_position":
                st["attributes"]["current_position"] = body["position"]
            return [st]
        raise AssertionError(path)
    monkeypatch.setattr(ha, "_call", call)
    monkeypatch.setattr(ha.time, "sleep", lambda s: None)
    ha.forget(devices=True)
    ha._unit["v"] = ""
    client.post("/api/ha/settings", json={"url": "http://ha.lan:8123", "token": "s3cret-token",
                                           "entities": [{"id": "climate.living", "control": True}, {"id": "cover.garage", "control": True}, {"id": "cover.blind"}]})
    by = {i["id"]: i for i in client.get("/api/ha").json()["items"]}
    assert by["climate.living"]["climate"] == {"mode": "heat", "modes": ["off", "heat", "cool", "auto"], "action": "heating", "current": 20.5, "target": 21.0, "low": None, "high": None,
                                               "min": 7, "max": 30, "step": 0.5, "humidity": None, "fan": "auto", "fans": ["auto", "low", "high"], "preset": "home", "presets": ["home", "away"], "swing": None, "swings": [], "canHumidity": False, "targetHumidity": None,
                                               "minHumidity": 30, "maxHumidity": 99, "unit": "°F"}
    assert by["cover.garage"]["cover"] == {"position": None, "canOpen": True, "canClose": True, "canPosition": False, "canStop": True, "moving": False,
                                           "tilt": None, "canTilt": False}
    assert by["cover.blind"]["cover"]["canPosition"] is True and by["cover.blind"]["cover"]["position"] == 60
    # the thermostat
    r = client.post("/api/ha/climate.living/set", json={"temperature": 22.5}).json()
    assert r["climate"]["target"] == 22.5 and ("POST", "/api/services/climate/set_temperature", {"entity_id": "climate.living", "temperature": 22.5}) in calls
    assert client.post("/api/ha/climate.living/set", json={"temperature": 40}).status_code == 400
    assert client.post("/api/ha/climate.living/set", json={"mode": "dry"}).status_code == 400
    assert client.post("/api/ha/climate.living/set", json={"mode": "cool"}).json()["climate"]["mode"] == "cool"
    assert client.post("/api/ha/climate.living/set", json={"fan": "high"}).json()["climate"]["fan"] == "high"
    assert client.post("/api/ha/climate.living/set", json={"low": 18}).status_code == 400          # low and high together
    assert client.post("/api/ha/climate.living/set", json={}).status_code == 400
    # the covers
    assert client.post("/api/ha/cover.garage/set", json={"action": "open"}).json()["state"] == "opening"
    assert client.post("/api/ha/cover.garage/set", json={"action": "stop"}).status_code == 200
    assert client.post("/api/ha/cover.garage/set", json={"position": 50}).status_code == 400       # it takes none
    assert client.post("/api/ha/cover.blind/set", json={"action": "close"}).status_code == 403      # not ticked
    client.post("/api/ha/settings", json={"entities": [{"id": "climate.living", "control": True}, {"id": "cover.garage", "control": True}, {"id": "cover.blind", "control": True}]})
    assert client.post("/api/ha/cover.blind/set", json={"position": 25}).json()["cover"]["position"] == 25
    assert client.post("/api/ha/switch.heater/set", json={"action": "open"}).status_code == 400    # not a popup entity


def test_live_feed_keeps_the_copy_and_streams_the_card(client, monkeypatch):
    """The websocket feed (iostart/homeassistant/feed.py) primes the copy and folds each state_changed into it; while it is live the
    REST copy is never refetched; /api/ha/events sends the card as server-sent events."""
    calls = []
    monkeypatch.setattr(ha, "_call", _fake_ha(calls))
    ha.feed_down(); ha.forget(devices=True)
    client.post("/api/ha/settings", json={"url": "http://ha.lan:8123", "token": "s3cret-token", "entities": [{"id": "light.kitchen", "control": True}]})
    assert client.get("/api/ha").json()["items"][0]["text"] == "On · 50%" and not client.get("/api/ha").json()["live"]
    n = sum(1 for c in calls if c[1] == "/api/states")
    # the feed connects: its list is the copy from now on, and its events change it
    ha.prime([dict(s) for s in STATES])
    ha.feed.live = True
    assert ha.apply("light.kitchen", {"entity_id": "light.kitchen", "state": "off", "attributes": {"friendly_name": "Kitchen"}}) is True
    # an entity that is on no card is kept in the copy, and wakes no page
    assert ha.apply("light.new", {"entity_id": "light.new", "state": "on", "attributes": {}}) is False
    assert any(s["entity_id"] == "light.new" for s in ha.all_states())
    assert ha.apply("light.nothere", None) is False
    # one the built-in alerts watch does wake them (a leak sensor, a battery)
    leak = {"entity_id": "binary_sensor.cellar_leak", "state": "on", "attributes": {"device_class": "moisture", "friendly_name": "Cellar"}}
    assert ha.apply("binary_sensor.cellar_leak", leak) is True
    assert any(a["id"] == "binary_sensor.cellar_leak" for a in client.get("/api/ha").json()["alerts"])
    assert ha.apply("binary_sensor.cellar_leak", None) is True
    monkeypatch.setattr(ha, "STATES_TTL", 0)   # even a stale-by-the-clock copy is not refetched while live
    d = client.get("/api/ha").json()
    assert d["live"] and d["items"][0]["text"] == "Off"
    assert sum(1 for c in calls if c[1] == "/api/states") == n, "no REST fetch while the feed is live"
    assert client.get("/api/ha/settings").json()["live"] is True
    # the event stream: the first message is the card as it stands
    with client.stream("GET", "/api/ha/events?once=1") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        for line in r.iter_lines():
            if line.startswith("data: "):
                assert json.loads(line[6:])["items"][0]["text"] == "Off"
                break
    # the feed drops: back to REST
    ha.feed.live = False
    ha.feed_down()
    assert client.get("/api/ha").json()["live"] is False
    assert sum(1 for c in calls if c[1] == "/api/states") == n + 1
    # a new address retires the feed's connection
    ha.feed.live = True
    client.post("/api/ha/settings", json={"url": "http://other.lan:8123"})
    assert ha.feed.live is False


def test_event_stream_waits_without_a_thread():
    """The event streams wait on an asyncio event the feed sets from its thread (loop.call_soon_threadsafe), so a
    hundred open pages hold no threads of the pool; the wait ends on a change or the timeout."""
    import asyncio
    import threading
    import time

    async def run():
        v = ha.feed.version
        t0 = time.monotonic()
        assert await ha.feed.wait_async(v, 0.2) == v and time.monotonic() - t0 >= 0.15   # nothing moved: the timeout
        threading.Timer(0.05, ha.feed.bump).start()
        t0 = time.monotonic()
        assert await ha.feed.wait_async(v, 5) == v + 1 and time.monotonic() - t0 < 2     # woken by the feed's thread
        assert await ha.feed.wait_async(v, 5) == v + 1                                    # already moved: at once
        assert not ha.feed._waiters
    asyncio.run(run())


def test_the_card_is_built_once_and_the_settings_read_once(client, monkeypatch):
    """Many open pages ask for the card on every change: the settings come from the database once (not five queries a
    page), and the card is built once per change."""
    from iostart import db
    _setup(client, monkeypatch)
    client.post("/api/ha/settings", json={"entities": [{"id": "light.kitchen", "control": True}]})
    first = ha.home()
    asked, built = [], []
    real_q, real_describe = db.q, ha.describe
    monkeypatch.setattr(db, "q", lambda sql, args=None: (asked.append(sql), real_q(sql, args))[1])
    monkeypatch.setattr(ha, "describe", lambda *a, **kw: (built.append(1), real_describe(*a, **kw))[1])
    for _ in range(50):
        assert ha.home() is first or ha.home() == first
    assert not [s for s in asked if "prt_state" in s] and not built
    # a change of the settings shows at once
    client.post("/api/ha/settings", json={"entities": [{"id": "light.kitchen", "name": "Stove light", "control": True}]})
    assert ha.home()["items"][0]["name"] == "Stove light"


# ------------------------------------------------------------------ the voice assistant (Assist)

class _FakeWs:
    """Home Assistant's websocket as the assistant's bridge meets it: it takes the run, the sound, and answers with
    the pipeline's events."""

    def __init__(self, script):
        self.script = script      # run → the events to answer with
        self.sent, self.out, self.audio, self.closed = [], [], b"", False

    def send(self, m):
        if isinstance(m, bytes):
            assert m[:1] == b"\x07"   # every message of sound starts with the handler's byte
            if len(m) == 1:
                self.out += [{**e, "id": self.sent[-1]["id"]} for e in self.script(self.sent[-1], self.audio)[1:]]
            self.audio += m[1:]
            return
        m = json.loads(m)
        self.sent.append(m)
        if m["type"] == "assist_pipeline/pipeline/list":
            self.out.append({"id": m["id"], "type": "result", "success": True, "result": {
                "pipelines": [{"id": "01abc", "name": "Home Assistant", "language": "en", "tts_engine": "tts.piper", "tts_language": "en_US", "tts_voice": "amy"},
                              {"id": "02def", "name": "Jarvis", "language": "en", "tts_engine": None}],
                "preferred_pipeline": "01abc"}})
        else:
            events = [{**e, "id": m["id"]} for e in self.script(m, None)]
            self.out += events if m["start_stage"] == "intent" else events[:1]

    def recv(self, timeout=None):
        if not self.out:
            raise TimeoutError()
        m = self.out.pop(0)
        return json.dumps(m)

    def close(self):
        self.closed = True


def _ev(kind, data=None):
    return {"id": 1, "type": "event", "event": {"type": kind, "data": data or {}}}


def _pipeline(heard="turn off the kitchen lights", said="Turned off the light", error=None, more=False):
    def script(run, audio):
        ev = [_ev("run-start", {"conversation_id": "conv1", "runner_data": {"stt_binary_handler_id": 7, "timeout": 30}})]
        if run["start_stage"] == "stt":
            ev += [_ev("stt-start"), _ev("stt-end", {"stt_output": {"text": heard}})] if heard else []
        if error:
            return ev + [_ev("error", {"code": error, "message": "it failed"})]
        if run["end_stage"] == "stt":
            return ev + [_ev("run-end")]
        ev += [_ev("intent-start"), _ev("intent-end", {"intent_output": {"conversation_id": "conv1", "continue_conversation": more,
               "response": {"speech": {"plain": {"speech": said}}, "response_type": "action_done"}}})]
        if run["end_stage"] == "tts":
            ev += [_ev("tts-start"), _ev("tts-end", {"tts_output": {"url": "/api/tts_proxy/abc123_en-us_x.mp3", "mime_type": "audio/mpeg"}})]
        return ev + [_ev("run-end")]
    return script


def _assist(client, monkeypatch, script=None):
    from iostart.homeassistant import assist
    _setup(client, monkeypatch)
    made = []

    def connect():
        made.append(_FakeWs(script or _pipeline()))
        return made[-1]
    monkeypatch.setattr(assist, "_connect", connect)
    return made


def test_assist_typed(client, monkeypatch):
    made = _assist(client, monkeypatch)
    card = client.get("/api/ha").json()
    assert card["assist"] is True and card["assistSpeak"] is True
    r = client.post("/api/ha/assist", json={"text": "  turn off   the kitchen lights "})
    assert r.status_code == 200, r.text
    assert r.json() == {"heard": "turn off the kitchen lights", "said": "Turned off the light", "conversation": "conv1", "more": False, "audio": ""}
    run = made[0].sent[0]
    assert run["type"] == "assist_pipeline/run" and run["start_stage"] == "intent" and run["end_stage"] == "intent"
    assert run["input"] == {"text": "turn off the kitchen lights"} and "pipeline" not in run and "conversation_id" not in run
    assert made[0].closed
    # a follow-up in the same conversation, answered aloud, by the assistant picked in Settings
    assert client.post("/api/ha/settings", json={"assistPipeline": "02def"}).json()["assistPipeline"] == "02def"
    d = client.post("/api/ha/assist", json={"text": "and the hall", "conversation": "conv1", "speak": True}).json()
    assert d["audio"] == "api/ha/assist/say/abc123_en-us_x.mp3"
    run = made[1].sent[0]
    assert run["end_stage"] == "tts" and run["conversation_id"] == "conv1" and run["pipeline"] == "02def"
    assert client.post("/api/ha/assist", json={"text": " "}).status_code == 400
    assert client.post("/api/ha/settings", json={"assistPipeline": "no good!"}).status_code == 400


def test_assist_spoken(client, monkeypatch):
    made = _assist(client, monkeypatch)
    sound = bytes(range(256)) * 80   # 20,480 bytes: more than two messages
    r = client.post("/api/ha/assist/audio?rate=16000&speak=1", content=sound, headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["heard"] == "turn off the kitchen lights" and d["said"] == "Turned off the light" and d["audio"].endswith(".mp3")
    ws = made[0]
    assert ws.sent[0]["start_stage"] == "stt" and ws.sent[0]["input"] == {"sample_rate": 16000} and ws.audio == sound
    # a WAV file says its own rate and loses its header
    wav = (b"RIFF" + (36 + 8000).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little") + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
           + (8000).to_bytes(4, "little") + (16000).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little") + b"data" + (8000).to_bytes(4, "little") + b"\x01\x02" * 4000)
    assert client.post("/api/ha/assist/audio", content=wav).status_code == 200
    assert made[1].sent[0]["input"] == {"sample_rate": 8000} and made[1].audio == b"\x01\x02" * 4000
    # nothing in it, a rate Home Assistant does not take, too much
    assert client.post("/api/ha/assist/audio", content=b"\x00" * 100).status_code == 400
    assert client.post("/api/ha/assist/audio?rate=12345", content=sound).status_code == 400
    assert client.post("/api/ha/assist/audio", content=b"\x00" * 1_600_000).status_code == 413


def test_assist_after_a_wake_word(client, monkeypatch):
    """A device that listens for a wake word by itself sends the sound from the wake word on and names it: the words
    are made first, and only with the wake word among them is anything asked, of what came after it."""
    from iostart.homeassistant import assist
    sound = b"\x00\x01" * 8000
    made = _assist(client, monkeypatch, _pipeline(heard="Hey Jarvis, turn off the kitchen lights."))
    d = client.post("/api/ha/assist/audio?wake=hey%20jarvis&speak=1", content=sound).json()
    assert d["wake"] is True and d["heard"] == "turn off the kitchen lights." and d["said"] == "Turned off the light" and d["audio"].endswith(".mp3")
    stt, intent = made[0].sent
    assert (stt["start_stage"], stt["end_stage"]) == ("stt", "stt") and "conversation_id" not in stt
    assert (intent["start_stage"], intent["end_stage"]) == ("intent", "tts") and intent["input"] == {"text": "turn off the kitchen lights."}
    assert intent["conversation_id"] == "conv1" and intent["id"] != stt["id"]
    # talk the device took for the wake word: nothing is asked of Home Assistant
    made = _assist(client, monkeypatch, _pipeline(heard="and then Travis said the service was late"))
    d = client.post("/api/ha/assist/audio?wake=hey%20jarvis&speak=1", content=sound).json()
    assert d["wake"] is False and d["said"] == "" and d["audio"] == "" and d["more"] is False
    assert [m["end_stage"] for m in made[0].sent] == ["stt"]
    # the wake word and nothing after it: no words
    made = _assist(client, monkeypatch, _pipeline(heard="Hey, Jarvis."))
    assert client.post("/api/ha/assist/audio?wake=hey%20jarvis", content=sound).status_code == 422
    assert len(made[0].sent) == 1
    # without a wake phrase, as before; a wake phrase is letters, its last word long enough to tell, and goes with sound
    made = _assist(client, monkeypatch)
    assert "wake" not in client.post("/api/ha/assist/audio", content=sound).json() and len(made[0].sent) == 1
    for bad in ("hey%20j4rvis", "ok", "a%20b%20c%20d%20jarvis", "hey%20jo"):
        assert client.post(f"/api/ha/assist/audio?wake={bad}", content=sound).status_code == 400, bad
    # the word as speech-to-text may write it
    for heard, rest in (("Hey Jarvis what's the weather", "what's the weather"), ("hey jervis, lights on", "lights on"),
                        ("Okay so. Hey, Javis! Set a timer", "Set a timer"), ("Hey Jar vis stop", "stop"), ("JARVIS: stop", "stop"),
                        ("Hey Jarvis's lights on", "lights on"), ("hey jarvus", ""), ("a jarvis", "")):
        assert assist.after_wake(heard, "hey jarvis") == rest, heard
    for heard in ("Hey Travis, what's the weather", "the service is in the garage", "Davis and Harris are here", "hey", "", "jar of jam"):
        assert assist.after_wake(heard, "hey jarvis") is None, heard


def test_assist_errors_and_switch(client, monkeypatch):
    made = _assist(client, monkeypatch, _pipeline(heard="", error="stt-no-text-recognized"))
    r = client.post("/api/ha/assist/audio", content=b"\x00\x01" * 8000)
    assert r.status_code == 422 and r.json()["detail"] == "I did not catch that."
    made = _assist(client, monkeypatch, _pipeline(error="intent-failed"))
    r = client.post("/api/ha/assist", json={"text": "do the thing"})
    assert r.status_code == 502 and "could not work that out" in r.json()["detail"]
    # the assistants, for Settings
    assert client.get("/api/ha/assist/pipelines").json() == {"pipelines": [{"id": "01abc", "name": "Home Assistant", "language": "en"},
                                                                         {"id": "02def", "name": "Jarvis", "language": "en"}], "preferred": "01abc"}
    # not aloud when Settings says so, and nothing at all when switched off
    s = client.post("/api/ha/settings", json={"assistSpeak": False}).json()
    assert s["assistSpeak"] is False and s["assist"] is True
    made = _assist(client, monkeypatch)
    assert client.post("/api/ha/assist", json={"text": "hello", "speak": True}).json()["audio"] == ""
    assert made[0].sent[0]["end_stage"] == "intent"
    assert client.post("/api/ha/settings", json={"assist": False}).json()["assist"] is False
    assert client.get("/api/ha").json()["assist"] is False
    assert client.post("/api/ha/assist", json={"text": "hello"}).status_code == 403
    assert client.get("/api/ha/assist/say/abc.mp3").status_code == 403
    client.post("/api/ha/settings", json={"assist": True, "assistSpeak": True, "assistPipeline": ""})


def test_assist_say(client, monkeypatch):
    from iostart.homeassistant import assist
    from iosuite_shared import links
    _assist(client, monkeypatch)
    asked = []

    class _R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return b"ID3sound"

    def call(req, timeout=None):
        asked.append((req.full_url, req.get_header("Authorization")))
        return _R()
    monkeypatch.setattr(links, "call", call)
    r = client.get("/api/ha/assist/say/abc123_en-us_x.mp3")
    assert r.status_code == 200 and r.content == b"ID3sound" and r.headers["content-type"] == "audio/mpeg"
    assert asked == [("http://ha.lan:8123/api/tts_proxy/abc123_en-us_x.mp3", None)]   # the token stays home
    assert client.get("/api/ha/assist/say/..%2Fconfig.mp3").status_code == 404
    assert client.get("/api/ha/assist/say/abc.exe").status_code == 404
    assert assist.pcm(b"\x00" * 6400, 16000) == (b"\x00" * 6400, 16000)


def test_assist_wav_for_a_device(client, monkeypatch):
    """The wall display plays bare sound: its answer is asked of Home Assistant's text-to-speech as a WAV file."""
    made = _assist(client, monkeypatch)
    asked = []

    def call(method, path, body=None, base="", tok=""):
        asked.append((method, path, body))
        return {"url": "http://ha.lan:8123/api/tts_proxy/tok9.wav", "path": "/api/tts_proxy/tok9.wav"}
    monkeypatch.setattr(ha, "_call", call)
    r = client.post("/api/ha/assist/audio?rate=16000&speak=1&format=wav", content=b"\x01\x02" * 8000)
    assert r.status_code == 200, r.text
    assert r.json()["audio"] == "api/ha/assist/say/tok9.wav" and r.json()["said"] == "Turned off the light"
    assert made[0].sent[0]["end_stage"] == "intent"   # the pipeline's own voice (MP3) is not made
    assert asked == [("POST", "/api/tts_get_url", {"engine_id": "tts.piper", "message": "Turned off the light", "language": "en_US",
                      "options": {"preferred_format": "wav", "preferred_sample_rate": 16000, "preferred_sample_channels": 1,
                                  "preferred_sample_bytes": 2, "voice": "amy"}})]
    # an assistant without a voice: the words alone
    client.post("/api/ha/settings", json={"assistPipeline": "02def"})
    asked.clear()
    d = client.post("/api/ha/assist/audio?speak=1&format=wav", content=b"\x01\x02" * 8000).json()
    assert d["audio"] == "" and d["said"] and asked == []
    client.post("/api/ha/settings", json={"assistPipeline": ""})
