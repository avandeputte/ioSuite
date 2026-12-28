"""The TRMNL server inside the start page (iostart/trmnl/server.py): what a device running TRMNL's firmware asks, whose
screens it gets, and what its owner sets in Settings › TRMNL. The apps are stood in for as in tests/test_trmnl.py."""
import io
import os

import pytest
from PIL import Image

from iosuite_shared import apppasswords, credentials, users

from iostart.trmnl import draw as trmnldraw, server as trmnlserver

TZ = "America/New_York"
MAC = "AA:BB:CC:00:11:22"
X = {"Model": "x", "Width": "1872", "Height": "1404"}  # the larger TRMNL


def device(mac=MAC, key=None, **more):
    h = {"ID": mac, "FW-Version": "1.6.9", "Model": "og", "Width": "800", "Height": "480", "RSSI": "-61", "Battery-Voltage": "3.9", "Refresh-Rate": "900"}
    if key:
        h["Access-Token"] = key
    return {**h, **more}


def picture(client, url, headers=None) -> Image.Image:
    r = client.get(url, headers=headers or {})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png", r.text
    return Image.open(io.BytesIO(r.content))


def grays(img) -> int:
    return len(img.convert("L").getcolors())


@pytest.fixture()
def paired(client, apps_answer):
    """A device that asked for its key and that alex took: (the device's client, its key, its id)."""
    out = client.__class__(client.app)  # the device: no cookie of anyone's
    s = out.get("/api/setup", headers=device()).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    client.put("/api/trmnl", json={"tz": TZ})
    return out, s["api_key"], d["id"]


def test_a_new_device_waits_with_a_code(client):
    out = client.__class__(client.app)
    assert out.get("/api/trmnl").status_code == 401  # sign-in is required: only what a device asks is open
    r = out.get("/api/setup", headers=device())
    s = r.json()
    assert r.status_code == 200 and s["status"] == 200 and len(s["api_key"]) >= 16 and len(s["friendly_id"]) == 6
    assert s["image_url"].startswith("http://testserver/api/trmnl/image/")
    assert picture(out, s["image_url"]).size == (800, 480)
    # its key is with the suite's keys and tokens, not in the table
    row = trmnlserver._by_mac(MAC)
    assert credentials.get("iostart", f"trmnl_device_{row['id']}") == s["api_key"] and s["api_key"] not in str(row)
    # it asks what to show: the code again, and it looks again soon
    d = out.get("/api/display", headers=device(key=s["api_key"])).json()
    assert d["status"] == 0 and d["refresh_rate"] == trmnlserver.PENDING_EVERY and d["filename"].startswith("screen-")
    assert out.get("/api/display", headers=device(key=s["api_key"])).json()["filename"] == d["filename"]  # the same picture: not fetched again
    assert out.get("/api/display", headers=device(key="x" * 20)).status_code == 404  # only its own key, even while it is nobody's
    assert out.get("/api/setup", headers={"ID": "nonsense"}).status_code == 404
    assert out.get("/api/display", headers=device(mac="AA:BB:CC:00:11:33")).status_code == 404  # never asked /api/setup, no key
    assert client.get("/api/trmnl").json()["devices"] == []  # nobody's: nobody sees it


def test_a_code_goes_with_the_key_of_the_device_that_shows_it(client):
    """A MAC address is no secret: someone else asking /api/setup with it must not end up with the key of a device
    another person then claims by the code on its screen."""
    out = client.__class__(client.app)
    first = out.get("/api/setup", headers=device()).json()
    second = out.get("/api/setup", headers=device()).json()  # asked again (by the device after a reset, or by someone else)
    assert second["api_key"] != first["api_key"] and second["friendly_id"] != first["friendly_id"]
    assert out.get("/api/display", headers=device(key=first["api_key"])).status_code == 404
    assert client.post("/api/trmnl/devices", json={"code": first["friendly_id"]}).status_code == 404  # the code the first one shows is void
    assert client.post("/api/trmnl/devices", json={"code": second["friendly_id"]}).status_code == 200
    assert out.get("/api/display", headers=device(key=second["api_key"])).json()["filename"].startswith("plugin-")
    # a device set up elsewhere brings its key: taken in as waiting, and only that key counts after
    moved = device(mac="AA:BB:CC:00:11:44", key="k" * 24)
    assert out.get("/api/display", headers=moved).json()["filename"].startswith("screen-")
    assert out.get("/api/display", headers=device(mac="AA:BB:CC:00:11:44", key="j" * 24)).status_code == 404
    assert out.get("/api/display", headers=device(mac="AA:BB:CC:00:11:45", key="short")).status_code == 404


def test_other_screens(client, apps_answer):
    """A device that is not a TRMNL but runs its firmware: its own width and height, black and white."""
    out = client.__class__(client.app)
    other = device(mac="AA:BB:CC:00:11:55", Model="m5_papers3", Width="960", Height="540")
    s = out.get("/api/setup", headers=other).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    assert d["model"] == "M5PaperS3" and (d["width"], d["height"]) == (960, 540)
    a = out.get("/api/display", headers={**other, "Access-Token": s["api_key"]}).json()
    assert picture(out, a["image_url"]).size == (960, 540)
    if os.environ.get("TRMNL_DUMP"):
        open(os.environ["TRMNL_DUMP"] + "/m5.png", "wb").write(out.get(a["image_url"]).content)


def test_waiting_devices_are_capped(client):
    from iostart import db
    out = client.__class__(client.app)
    for i in range(trmnlserver.PENDING_MAX + 4):
        assert out.get("/api/setup", headers=device(mac=f"AA:BB:CC:00:22:{i:02X}")).status_code == 200
    assert db.one("SELECT count(*) AS n FROM prt_trmnl_devices")["n"] == trmnlserver.PENDING_MAX
    assert len([k for k in credentials.listing("iostart") if k["name"].startswith("trmnl_device_")]) == trmnlserver.PENDING_MAX


def test_claim_and_show(client, paired):
    out, key, dev = paired
    alex = users.find("alex")
    s = client.get("/api/trmnl").json()
    d = s["devices"][0]
    assert d["id"] == dev and d["mac"] == MAC and d["model"] == "TRMNL" and d["battery"] == 82 and d["rssi"] == -61 and d["firmware"] == "1.6.9"
    assert [p["screens"] for p in d["playlist"]] == [[k] for k in ("today", "calendar", "tasks", "docs", "health", "money")]
    assert {x["key"] for x in s["layouts"]} == set(trmnldraw.LAYOUTS) and s["refreshes"][0] == 60
    assert [p["label"] for p in apppasswords.list_for(alex["id"], "iostart")] == ["TRMNL"]  # what its screens are read with
    assert client.post("/api/trmnl/devices", json={"code": "ZZZZZZ"}).status_code == 404
    # the playlist, one entry after the other; an unchanged picture keeps its name
    seen = []
    for _ in range(7):
        a = out.get("/api/display", headers=device(key=key, **{"Battery-Voltage": "3.6"})).json()
        assert a["status"] == 0 and a["refresh_rate"] == 900 and a["filename"].startswith("plugin-") and a["special_function"] == "sleep"
        seen.append(a["filename"])
        img = picture(out, a["image_url"], {"ID": MAC, "Access-Token": key})
        assert img.size == (800, 480) and img.mode == "1"
    assert len(set(seen[:6])) == 6 and seen[6] == seen[0]
    assert client.get("/api/trmnl").json()["devices"][0]["battery"] == 55
    # a picture's address is good for the answer that named it
    assert out.get(a["image_url"]).status_code == 200
    b = out.get("/api/display", headers=device(key=key)).json()
    assert out.get(a["image_url"]).status_code == 404 and out.get(b["image_url"]).status_code == 200
    trmnlserver._images.clear()  # a restart between the answer and the download: drawn again
    assert out.get(b["image_url"]).status_code == 200
    # the wrong key shows nothing of alex's
    assert out.get("/api/display", headers=device(key="y" * 20)).status_code == 404
    assert out.get("/api/display", headers=device()).status_code == 404


def test_what_changed_gets_a_new_name(client, paired, apps_answer):
    from iostart import wall, widgets
    out, key, dev = paired
    table = apps_answer[0]
    client.put(f"/api/trmnl/devices/{dev}", json={"playlist": [{"layout": "full", "screens": ["money"]}]})
    a = out.get("/api/display", headers=device(key=key)).json()
    assert out.get("/api/display", headers=device(key=key)).json()["filename"] == a["filename"]
    table[("iomoney", "/api/bills")]["items"][0]["merchant"] = "National Grid"
    widgets.forget(), wall.forget()
    b = out.get("/api/display", headers=device(key=key)).json()
    assert b["filename"] != a["filename"] and b["filename"][:14] == a["filename"][:14]  # the same place of the playlist, drawn later


def test_a_device_that_stays_awake_is_told_when_its_screen_changes(client, paired, apps_answer):
    """/api/trmnl/wait: held open between two looks, answered with the picture when the screen the device is at
    changed, and at once when its owner set its playlist anew; never moves the playlist on."""
    from iostart import wall, widgets
    out, key, dev = paired
    table = apps_answer[0]
    client.put(f"/api/trmnl/devices/{dev}", json={"playlist": [{"layout": "full", "screens": ["money"]}, {"layout": "full", "screens": ["today"]}]})
    a = out.get("/api/display", headers=device(key=key)).json()
    wait = lambda have, t=1: out.get("/api/trmnl/wait", params={"have": have, "timeout": t}, headers=device(key=key))  # noqa: E731
    assert wait(a["filename"]).json() == {"status": 200, "changed": False}  # nothing changed: the time ran out
    table[("iomoney", "/api/bills")]["items"][0]["merchant"] = "National Grid"
    widgets.forget(), wall.forget()
    b = wait(a["filename"], 30).json()
    assert b["changed"] is True and b["filename"] != a["filename"] and b["filename"][:14] == a["filename"][:14]  # the same entry, drawn anew
    assert picture(out, b["image_url"]).size == (800, 480)
    assert wait(b["filename"]).json()["changed"] is False
    assert trmnlserver.get(dev)["state"]["at"] == 0  # the playlist stayed where it was
    assert out.get("/api/display", headers=device(key=key)).json()["filename"].startswith("plugin-")  # the next look: the second entry
    assert trmnlserver.get(dev)["state"]["at"] == 1
    # its owner sets another playlist: the device shows it without waiting for its next look
    c = out.get("/api/display", headers=device(key=key)).json()
    client.put(f"/api/trmnl/devices/{dev}", json={"playlist": [{"layout": "full", "screens": ["tasks"]}]})
    e = wait(c["filename"], 30).json()
    assert e["changed"] is True and e["filename"] != c["filename"] and trmnlserver.get(dev)["state"]["at"] == 0
    assert wait(e["filename"]).json()["changed"] is False
    # only the device's own key; one nobody took has nothing to wait for
    assert out.get("/api/trmnl/wait", headers=device(key="y" * 20)).status_code == 404
    other = out.get("/api/setup", headers=device(mac="AA:BB:CC:00:11:77")).json()
    assert out.get("/api/trmnl/wait", headers=device(mac="AA:BB:CC:00:11:77", key=other["api_key"])).status_code == 404
    # quiet hours: its screen is left alone
    client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": "00:00", "to": "23:59"}})
    table[("iotask", "/api/lists")]["items"][0]["color"] = "#000000"
    assert wait(e["filename"]).json()["changed"] is False


def test_settings(client, paired):
    out, key, dev = paired
    r = client.put(f"/api/trmnl/devices/{dev}", json={"name": " Kitchen ", "refresh": 1800, "bits": 2,
                                                       "playlist": [{"layout": "1Lx1R", "screens": ["today", "tasks"]}, {"layout": "2x2", "screens": ["calendar", "tasks", "docs", "money"]}]})
    d = r.json()
    assert r.status_code == 200 and d["name"] == "Kitchen" and d["refresh"] == 1800 and d["bits"] == 2 and len(d["playlist"]) == 2
    a = out.get("/api/display", headers=device(key=key)).json()
    assert a["refresh_rate"] == 1800 and a["filename"].startswith("mashup-")
    img = picture(out, a["image_url"])
    assert img.size == (800, 480) and grays(img) == 4
    for bad in ({"refresh": 7}, {"bits": 4}, {"playlist": []}, {"playlist": [{"layout": "1Lx1R", "screens": ["today"]}]},
                {"playlist": [{"layout": "full", "screens": ["nothing"]}]}, {"playlist": [{"layout": "wide", "screens": ["today"]}]}):
        assert client.put(f"/api/trmnl/devices/{dev}", json=bad).status_code == 400, bad
    for at in (0, 1):
        assert picture(client, f"/api/trmnl/devices/{dev}/preview.png?at={at}").size == (800, 480)
    assert picture(client, f"/api/trmnl/devices/{dev}/preview.png?layout=2Tx1B&screens=health,money,today").size == (800, 480)  # while it is edited
    assert client.get(f"/api/trmnl/devices/{dev}/preview.png?layout=full&screens=today,tasks").status_code == 404


def test_a_bigger_screen(client, apps_answer):
    out = client.__class__(client.app)
    x = device(**X, **{"Percent-Charged": "64"})
    s = out.get("/api/setup", headers=x).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"].lower()}).json()
    assert d["model"] == "TRMNL X" and d["bits"] == 4 and d["canBits"] == [4, 2, 1] and d["battery"] == 64
    a = out.get("/api/display", headers={**x, "Access-Token": s["api_key"]}).json()
    img = picture(out, a["image_url"])
    assert img.size == (1872, 1404) and 4 < grays(img) <= 16


def test_a_screen_in_color(client, apps_answer):
    """The reTerminal E1004: a panel of six inks standing 1200 x 1600, which turns a picture lying down; it gets its
    screens in their colours, in a PNG of its palette, or in black and white if its owner says so."""
    out = client.__class__(client.app)
    e = device(Model="reterminal_e1004", Width="1200", Height="1600")
    s = out.get("/api/setup", headers=e).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    assert d["model"] == "reTerminal E1004" and (d["width"], d["height"]) == (1600, 1200) and d["bits"] == "color" and d["canBits"] == ["color", 1]
    client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "full", "screens": ["health"]}]})
    img = picture(out, out.get("/api/display", headers={**e, "Access-Token": s["api_key"]}).json()["image_url"])
    assert img.size == (1600, 1200) and img.mode == "P"
    assert {rgb for _, rgb in img.convert("RGB").getcolors(16)} <= set(trmnldraw.PALETTE) and len(img.convert("RGB").getcolors(16)) >= 4  # the rings
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"bits": 1}).json()["bits"] == 1
    img = picture(client, f"/api/trmnl/devices/{d['id']}/preview.png")
    assert img.size == (1600, 1200) and grays(img) == 2
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"bits": 4}).status_code == 400
    small = device(mac="AA:BB:CC:00:11:33")  # a TRMNL has no colours
    s = out.get("/api/setup", headers=small).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    r = client.put(f"/api/trmnl/devices/{d['id']}", json={"bits": "color"})
    assert r.status_code == 400 and "color" in r.text


def test_a_device_hung_upright(client, apps_answer):
    """A device hung on its side: its screens drawn standing (the markup's portrait layout), sent as the panel lies,
    turned against the way the device was turned; the preview shows it standing."""
    out = client.__class__(client.app)
    e = device(Model="reterminal_e1004", Width="1200", Height="1600")
    s = out.get("/api/setup", headers=e).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    assert d["turn"] == ""
    client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "full", "screens": ["health"]}]})
    lying = out.get("/api/display", headers={**e, "Access-Token": s["api_key"]}).json()
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"turn": "right"}).json()["turn"] == "right"
    upright = picture(client, f"/api/trmnl/devices/{d['id']}/preview.png")
    assert upright.size == (1200, 1600) and upright.mode == "P"
    a = out.get("/api/display", headers={**e, "Access-Token": s["api_key"]}).json()
    assert a["filename"] != lying["filename"]  # a new picture: the device draws it
    sent = picture(out, a["image_url"])
    assert sent.size == (1600, 1200) and sent.mode == "P"
    assert trmnldraw.same(sent.transpose(Image.Transpose.ROTATE_270), upright) < 0.01  # top to the right (its time may be a minute on)
    client.put(f"/api/trmnl/devices/{d['id']}", json={"turn": "left"})
    sent = picture(out, out.get("/api/display", headers={**e, "Access-Token": s["api_key"]}).json()["image_url"])
    assert trmnldraw.same(sent.transpose(Image.Transpose.ROTATE_90), upright) < 0.01
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"turn": "down"}).status_code == 400
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"turn": ""}).json()["turn"] == ""
    assert picture(client, f"/api/trmnl/devices/{d['id']}/preview.png").size == (1600, 1200)
    small = device(mac="AA:BB:CC:00:11:44")  # a black-and-white TRMNL upright: its grays survive the turn
    s = out.get("/api/setup", headers=small).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    client.put(f"/api/trmnl/devices/{d['id']}", json={"turn": "right", "bits": 2})
    sent = picture(out, out.get("/api/display", headers={**small, "Access-Token": s["api_key"]}).json()["image_url"])
    assert sent.size == (800, 480) and grays(sent) <= 4


def test_the_month_board(client, apps_answer):
    """The month board: a screen of this server alone for a large screen, drawn in the panel's inks, the month's
    events from ioCalendar in it; refused on a small screen and in a mashup."""
    from iostart.trmnl import board
    from iostart.trmnl import push as trmnlpush
    out = client.__class__(client.app)
    e = device(Model="reterminal_e1004", Width="1200", Height="1600")
    s = out.get("/api/setup", headers=e).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    client.put("/api/trmnl", json={"tz": TZ})
    st = client.get("/api/trmnl").json()
    assert any(x["key"] == "board" and x["full"] and x["large"] for x in st["deviceScreens"])
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "1Lx1R", "screens": ["board", "today"]}]}).status_code == 400
    r = client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "full", "screens": ["board"]}], "turn": "right"}).json()
    assert r["playlist"] == [{"layout": "full", "screens": ["board"]}]
    img = picture(out, out.get("/api/display", headers={**e, "Access-Token": s["api_key"]}).json()["image_url"])
    assert img.size == (1600, 1200) and img.mode == "P"  # as the panel lies
    assert {rgb for _, rgb in img.convert("RGB").getcolors(16)} <= set(trmnldraw.PALETTE)
    assert picture(client, f"/api/trmnl/devices/{d['id']}/preview.png").size == (1200, 1600)
    # what it read: this month from its first Monday, with the family's events of the apps' stand-ins, their times
    # (not those of alex's own calendar), today's tasks
    from iostart import wall
    table = apps_answer[0]
    table[("iocalendar", "/api/calendars")] = {"items": [{"id": 1, "color": "#963522"}, {"id": 2, "color": "#2266aa", "mine": True}]}
    family = table[("iocalendar", "/api/occurrences")]
    table[("iocalendar", "/api/occurrences")] = lambda p: {"items": family(p)["items"] + [
        {"calendarId": 2, "title": "Mounjaro", "start": p["start"], "end": p["start"], "allDay": False, "location": ""}]}
    wall.forget()
    got = board.data(trmnlpush.asker(users.find("alex")["id"]), TZ)
    evs = [e for x in got["days"].values() for e in x]
    assert any(e["title"] in ("Dinner", "Dentist") and e["time"] for e in evs) and not any(e["title"] == "Mounjaro" for e in evs)
    assert got["start"] <= got["today"] and got["tasks"]["items"] and got["tasks"]["birthdays"]
    # until alex puts that calendar on walls and e-ink screens (Customize): then it is on the board, as alex's
    assert client.put("/api/me/layout", json={"wallCalendarsOn": [2]}).status_code == 200
    evs = [e for x in board.data(trmnlpush.asker(users.find("alex")["id"]), TZ)["days"].values() for e in x]
    assert any(e["title"] == "Mounjaro" and e["who"] for e in evs)
    assert client.put("/api/me/layout", json={"wallCalendarsOn": []}).status_code == 200
    # or on this screen alone: its own choice of calendars (its section of Settings › TRMNL), where the person's
    # other screens keep theirs
    from iostart import trmnl
    from iostart.trmnl import server as trmnlserver
    assert [x["calendars"] for x in client.get("/api/trmnl").json()["devices"] if x["id"] == d["id"]] == [None]
    r = client.put(f"/api/trmnl/devices/{d['id']}", json={"calendars": {"off": [], "on": [2, 2]}})
    assert r.status_code == 200 and r.json()["calendars"] == {"off": [], "on": [2]}
    here = lambda: [e["title"] for x in board.data(trmnlserver._asker(trmnlserver.get(d["id"])), TZ)["days"].values() for e in x]  # noqa: E731
    assert "Mounjaro" in here()
    assert "Mounjaro" in str(trmnl.build(trmnlserver._asker(trmnlserver.get(d["id"])), "calendar", TZ))  # its other screens too
    assert "Mounjaro" not in str(trmnl.build(trmnlpush.asker(users.find("alex")["id"]), "calendar", TZ))  # not the person's other screens
    assert picture(client, f"/api/trmnl/devices/{d['id']}/preview.png").size == (1200, 1600)
    for bad in ({"on": ["Personal"]}, [2], {"off": [0]}, "all"):
        assert client.put(f"/api/trmnl/devices/{d['id']}", json={"calendars": bad}).status_code == 400, bad
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"calendars": None}).json()["calendars"] is None
    assert "Mounjaro" not in here() and "calendars" not in trmnlserver.get(d["id"])["settings"]
    assert client.get("/api/wall/devices").json() == {"devices": []}  # an e-ink screen is not among the wall displays
    small = device(mac="AA:BB:CC:00:11:33")
    s = out.get("/api/setup", headers=small).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    r = client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "full", "screens": ["board"]}]})
    assert r.status_code == 400 and "large screen" in r.text


def test_only_its_owner(client, paired):
    from iosuite_shared import testing
    out, key, dev = paired
    testing.add_account(client, {"name": "kid", "password": "secret123", "role": "viewer"})
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"name": "kid", "password": "secret123"})
    assert client.get("/api/trmnl").json()["devices"] == []
    assert client.put(f"/api/trmnl/devices/{dev}", json={"name": "Mine"}).status_code == 404
    assert client.get(f"/api/trmnl/devices/{dev}/preview.png").status_code == 404
    assert client.delete(f"/api/trmnl/devices/{dev}").status_code == 404
    assert client.post("/api/trmnl/devices", json={"code": trmnlserver.get(dev)["code"]}).status_code == 404  # taken


def test_pair_again(client, paired):
    out, key, dev = paired
    # a reset device asks for a key again: refused, anyone on the network could ask with its MAC address
    r = out.get("/api/setup", headers=device())
    assert r.status_code == 404 and r.json()["status"] == 404 and "Pair again" in r.json()["message"]
    assert client.put(f"/api/trmnl/devices/{dev}", json={"pair": True}).json()["pairing"] is True
    s = out.get("/api/setup", headers=device()).json()
    assert s["status"] == 200 and s["api_key"] != key
    assert out.get("/api/display", headers=device(key=key)).status_code == 404  # the old key is gone
    assert out.get("/api/display", headers=device(key=s["api_key"])).json()["filename"].startswith("plugin-")  # and it is still alex's
    assert client.get("/api/trmnl").json()["devices"][0]["pairing"] is False  # once
    assert out.get("/api/setup", headers=device()).status_code == 404


def test_log(client, paired):
    out, key, dev = paired
    body = {"logs": [{"creation_timestamp": 1763500000, "log_message": "Wi-Fi connect failed", "device_status_stamp": {"wifi_rssi_level": -80}}]}
    assert out.post("/api/log", headers=device(key=key), json=body).json() == {"status": 200}
    assert out.post("/api/log", headers=device(key="z" * 20), json=body).status_code == 404
    assert client.get("/api/trmnl").json()["devices"][0]["log"] == [{"at": 1763500000, "text": "Wi-Fi connect failed"}]
    for i in range(30):
        out.post("/api/log", headers=device(key=key), json={"logs": [{"log_message": f"line {i}"}]})
    assert len(client.get("/api/trmnl").json()["devices"][0]["log"]) == trmnlserver.LOG_KEEP
    assert out.get("/api/log").status_code == 401  # the server's own log stays the admins'


def test_the_app_password_revoked(client, paired):
    out, key, dev = paired
    alex = users.find("alex")
    client.delete(f"/api/auth/app-passwords/{apppasswords.list_for(alex['id'], 'iostart')[0]['id']}")
    apppasswords.forget()
    a = out.get("/api/display", headers=device(key=key)).json()  # the screen says so, where its owner looks
    assert a["status"] == 0 and picture(out, a["image_url"]).size == (800, 480)
    assert client.get(f"/api/trmnl/devices/{dev}/preview.png?layout=full&screens=today").status_code == 400
    client.put(f"/api/trmnl/devices/{dev}", json={"name": "Hall"})  # saving it makes a new one
    assert [p["label"] for p in apppasswords.list_for(alex["id"], "iostart")] == ["TRMNL"]
    assert out.get("/api/display", headers=device(key=key)).json()["filename"].startswith("plugin-")


def test_remove(client, paired):
    out, key, dev = paired
    alex = users.find("alex")
    assert client.delete(f"/api/trmnl/devices/{dev}").json() == {"ok": True}
    assert client.get("/api/trmnl").json()["devices"] == [] and not credentials.get("iostart", f"trmnl_device_{dev}")
    assert apppasswords.list_for(alex["id"], "iostart") == []  # nothing reads with it any more
    a = out.get("/api/display", headers=device(key=key)).json()  # it is nobody's again: a code
    assert a["filename"].startswith("screen-") and a["refresh_rate"] == trmnlserver.PENDING_EVERY


def test_the_app_password_stays_while_something_reads_with_it(client, paired, monkeypatch):
    from iosuite_shared import outbound
    from iostart.trmnl import push as trmnlpush
    out, key, dev = paired
    alex = users.find("alex")
    monkeypatch.setattr(outbound, "check", lambda url, allowed=None: "203.0.113.5")
    hook = "https://trmnl.com/api/custom_plugins/0a1b2c3d-0000-4000-8000-123456789abc"
    client.put("/api/trmnl", json={"hooks": {"tasks": hook}})
    client.put("/api/trmnl", json={"hooks": {"tasks": ""}})
    assert len(apppasswords.list_for(alex["id"], "iostart")) == 1  # the device still reads with it
    client.put("/api/trmnl", json={"hooks": {"tasks": hook}})
    client.delete(f"/api/trmnl/devices/{dev}")
    assert len(apppasswords.list_for(alex["id"], "iostart")) == 1 and trmnlpush.hooks(alex["id"])  # the push still does


def test_deleting_a_person_takes_their_devices(client, paired):
    from iostart import persondata
    out, key, dev = paired
    alex = users.find("alex")
    assert {x["what"]: x["count"] for x in persondata.of(alex["id"], False)}["TRMNL devices"] == 1
    persondata.of(alex["id"], True)
    assert trmnlserver.get(dev) is None and not credentials.get("iostart", f"trmnl_device_{dev}")
    assert apppasswords.list_for(alex["id"], "iostart") == []


def test_the_address_for_a_device(monkeypatch):
    from iosuite_shared import suite
    from iostart import config
    monkeypatch.setattr(config, "PUBLIC_URL", "https://start.example.com/")
    monkeypatch.setattr(suite, "local_url", lambda app=None, door="web", **k: "http://192.168.1.20:8630")
    assert trmnlserver.address() == "https://start.example.com"  # the name people know, not an IP address that can change
    assert trmnlserver.local_address() == "http://192.168.1.20:8630"
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    assert trmnlserver.address() == "http://192.168.1.20:8630"
    monkeypatch.setattr(suite, "local_url", lambda app=None, door="web", **k: "http://127.0.0.1:8630")
    assert trmnlserver.address() is None  # on this machine only: a device cannot reach it
    monkeypatch.setattr(suite, "local_url", lambda app=None, door="web", **k: None)
    assert trmnlserver.address() is None


def _hhmm(hours: float) -> str:
    """The time of day `hours` from now in the tests' zone, as HH:MM."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    return (dt.datetime.now(ZoneInfo(TZ)) + dt.timedelta(hours=hours)).strftime("%H:%M")


def test_quiet_hours(client, paired):
    """TRMNL's "sleep mode": in the quiet hours the device is told to sleep until they end, and keeps its picture."""
    out, key, dev = paired
    look = lambda why="timer": out.get("/api/display", headers=device(key=key, **{"Update-Source": why})).json()  # noqa: E731
    client.put(f"/api/trmnl/devices/{dev}", json={"playlist": [{"layout": "full", "screens": [k]} for k in ("today", "tasks", "calendar")]})
    first = look()
    assert first["refresh_rate"] == 900 and client.get("/api/trmnl").json()["devices"][0]["quiet"] is None
    r = client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(-1), "to": _hhmm(2)}})
    assert r.status_code == 200 and r.json()["quiet"]["show"] == "sleep" and r.json()["quietNow"] is True
    # a sleep screen, as TRMNL's own sleep mode: the same picture all night
    n = look()
    assert n["filename"].startswith("screen-") and look()["filename"] == n["filename"] and 7000 < n["refresh_rate"] <= 7300
    assert grays(picture(out, look()["image_url"])) == 2
    # or the screen as it was
    assert client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(-1), "to": _hhmm(2), "show": "last"}}).json()["quiet"]["show"] == "last"
    d = look()
    assert 7000 < d["refresh_rate"] <= 7300 and d["filename"] == first["filename"]  # asleep until the quiet ends, its screen as it was
    assert look()["filename"] == first["filename"]
    assert picture(out, d["image_url"]).size == (800, 480)
    # a press of its button on a screen of the playlist moves on to the next, quiet or not, and it sleeps on until the morning
    b = look("button")
    assert b["filename"].startswith("plugin-") and b["filename"].split("-")[1] != first["filename"].split("-")[1] and 7000 < b["refresh_rate"] <= 7300
    c = look("button")
    assert c["filename"].startswith("plugin-") and c["filename"].split("-")[1] != b["filename"].split("-")[1] and 7000 < c["refresh_rate"] <= 7300
    # from the sleep screen a press shows the screen it is at
    client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(-1), "to": _hhmm(2)}})
    assert look()["filename"].startswith("screen-")
    assert look("button")["filename"].split("-")[1] == c["filename"].split("-")[1]
    assert client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(-1), "to": _hhmm(2), "show": "notice"}}).status_code == 400
    # outside them, and without them, the playlist goes on where it was
    assert client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(3), "to": _hhmm(5)}}).json()["quietNow"] is False
    after = look()
    assert after["refresh_rate"] == 900 and after["filename"].startswith("plugin-") and after["filename"].split("-")[1] != c["filename"].split("-")[1]
    assert client.put(f"/api/trmnl/devices/{dev}", json={"quiet": None}).json()["quiet"] is None
    for bad in ({"from": "22:00"}, {"from": "25:00", "to": "07:00"}, {"from": "07:00", "to": "07:00"}, {"from": "22:00", "to": "07:00", "show": "loud"}, "night"):
        assert client.put(f"/api/trmnl/devices/{dev}", json={"quiet": bad}).status_code == 400, bad


def test_when_the_quiet_ends():
    import datetime as dt
    from zoneinfo import ZoneInfo
    z = ZoneInfo("UTC")
    d = {"owner": None, "settings": {"quiet": {"from": "22:00", "to": "07:00"}}}
    at = lambda h, m=0: dt.datetime(2026, 11, 19, h, m, tzinfo=z)  # noqa: E731
    assert trmnlserver.quiet_left(d, at(23, 30)) == 7.5 * 3600 + 30   # through midnight
    assert trmnlserver.quiet_left(d, at(6)) == 3600 + 30              # the quiet that began yesterday
    assert trmnlserver.quiet_left(d, at(7)) is None and trmnlserver.quiet_left(d, at(12)) is None and trmnlserver.quiet_left(d, at(21, 59)) is None
    assert trmnlserver.quiet_left(d, at(12), ahead=True) == 19 * 3600 + 30  # the button's sleep: until tomorrow morning
    day = {"owner": None, "settings": {"quiet": {"from": "13:00", "to": "15:00"}}}  # a nap
    assert trmnlserver.quiet_left(day, at(14)) == 3600 + 30 and trmnlserver.quiet_left(day, at(15)) is None and trmnlserver.quiet_left(day, at(12)) is None
    assert trmnlserver.quiet_left(day, at(16), ahead=True) == 23 * 3600 + 30
    assert trmnlserver.quiet_left({"owner": None, "settings": {}}, at(23)) is None


def test_the_button(client, paired, monkeypatch):
    """The firmware's special functions: the answer names the one a double press runs; asked with a
    special_function header (true: the one set; a name: the TRMNL X's menu), it carries the action the firmware
    checks for."""
    out, key, dev = paired
    told = []
    monkeypatch.setattr(trmnlserver.push, "notify", lambda uid, kind, title, body="", **kw: told.append((kind, title, kw.get("url"))) or 1)
    ask = lambda fn=None: out.get("/api/display", headers=device(key=key, **({"special_function": fn} if fn else {}))).json()  # noqa: E731
    which = lambda d: d["filename"].split("-")[1]  # noqa: E731
    client.put(f"/api/trmnl/devices/{dev}", json={"playlist": [{"layout": "full", "screens": [k]} for k in ("today", "tasks", "calendar")]})
    one = ask()
    assert one["special_function"] == "sleep" and "action" not in one and client.get("/api/trmnl").json()["buttons"][0] == "sleep"
    # sleep (the default): the sleep screen, for eight hours, or until the quiet hours end when there are some
    s = ask("true")
    assert s["action"] == "sleep" and s["refresh_rate"] == trmnlserver.SLEEP_FOR and s["filename"].startswith("screen-")
    client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(3), "to": _hhmm(5)}})
    assert 17900 < ask("sleep")["refresh_rate"] <= 18100
    client.put(f"/api/trmnl/devices/{dev}", json={"quiet": {"from": _hhmm(3), "to": _hhmm(5), "show": "last"}})  # the quiet hours keep the last picture: so does it
    s = ask("sleep")
    assert s["filename"] == ask("sleep")["filename"] and not s["filename"].startswith("screen-")
    client.put(f"/api/trmnl/devices/{dev}", json={"quiet": None})
    # identify: which screen this is, by its name
    assert client.put(f"/api/trmnl/devices/{dev}", json={"button": "identify", "name": "Kitchen"}).json()["button"] == "identify"
    i = ask("true")
    assert i["special_function"] == "identify" and i["action"] == "identify" and i["filename"].startswith("screen-")
    assert picture(out, i["image_url"]).size == (800, 480) and ask("identify")["filename"] != i["filename"]  # drawn again every time
    two = ask()
    assert which(two) not in (which(one), which(i))  # the playlist went on from where it was
    # by name, whatever the button is set to: start again, one back, hold
    r = ask("restart_playlist")
    assert r["action"] == "restart_playlist" and which(r) == which(one)
    ask()
    assert ask("rewind")["action"] == "rewind" and which(ask()) == which(two)  # the device showed the one before; the next is the one it was at
    h = ask("guest_mode")
    assert h["action"] == "guest_mode" and which(h) == which(two) and client.get("/api/trmnl").json()["devices"][0]["hold"] is True
    assert which(ask()) == which(two) and which(ask()) == which(two)  # held: it stays
    assert ask("toggle_hold")["action"] == "guest_mode" and client.get("/api/trmnl").json()["devices"][0]["hold"] is False
    assert which(ask()) != which(two)
    assert client.put(f"/api/trmnl/devices/{dev}", json={"hold": True}).json()["hold"] is True  # or from Settings
    assert client.put(f"/api/trmnl/devices/{dev}", json={"hold": False}).json()["hold"] is False
    # send to me: a notification that opens the picture; add Wi-Fi: the device does that itself
    assert ask("send_to_me")["action"] == "send_to_me" and told and told[-1][0] == "trmnl" and told[-1][1].startswith("Kitchen: ")
    assert f"api/trmnl/devices/{dev}/preview.png" in (told[-1][2] or f"api/trmnl/devices/{dev}/preview.png")
    assert ask("add_wifi")["action"] == "add_wifi"
    # none: nothing is armed, and a press is an ordinary look
    client.put(f"/api/trmnl/devices/{dev}", json={"button": "none"})
    n = ask("true")
    assert n["special_function"] == "none" and "action" not in n
    assert client.put(f"/api/trmnl/devices/{dev}", json={"button": "fireworks"}).status_code == 400
    assert "action" not in ask("fireworks")  # a function this server does not know: an ordinary look


def test_the_rest_of_what_the_firmware_reads(client, paired, monkeypatch):
    out, key, dev = paired
    told = []
    monkeypatch.setattr(trmnlserver.push, "notify", lambda uid, kind, title, body="", **kw: told.append(title) or 1)
    ask = lambda **h: out.get("/api/display", headers=device(key=key, **h)).json()  # noqa: E731
    d = ask()
    assert d["maximum_compatibility"] is False and d["verbose_logging"] == "info" and d["reset_firmware"] is False and d["update_firmware"] is False
    r = client.put(f"/api/trmnl/devices/{dev}", json={"clean": True, "verbose": True, "refresh": 86400}).json()
    assert r["clean"] is True and r["verbose"] is True and r["refresh"] == 86400
    d = ask()
    assert d["maximum_compatibility"] is True and d["verbose_logging"] == "debug" and d["refresh_rate"] == 86400
    # what it shows now, for a client that only looks: the same picture, and the playlist stays
    c = out.get("/api/current_screen", headers=device(key=key))
    assert c.status_code == 200 and c.json()["status"] == 200 and c.json()["filename"] == d["filename"]
    assert out.get("/api/current_screen", headers=device(key=key)).json()["filename"] == d["filename"]
    assert picture(out, c.json()["image_url"]).size == (800, 480)
    assert out.get("/api/current_screen", headers=device(key="x" * 20)).status_code == 404
    # charging, and a battery that runs low: told once, and again only after it was charged
    ask(**{"Battery-Charging": "1", "USB-Connected": "true"})
    assert client.get("/api/trmnl").json()["devices"][0]["charging"] is True and not told
    ask(**{"Battery-Voltage": "3.1", "Battery-Charging": "0"})
    ask(**{"Battery-Voltage": "3.08", "Battery-Charging": "0"})
    assert len(told) == 1 and "battery at 9%" in told[0]
    ask(**{"Battery-Voltage": "4.0", "Battery-Charging": "0"})
    ask(**{"Battery-Voltage": "3.1", "Battery-Charging": "0"})
    assert len(told) == 2
    # reset: once, at its next look; it may then come back for a new key
    assert client.put(f"/api/trmnl/devices/{dev}", json={"reset": True}).json()["resetting"] is True
    assert ask()["reset_firmware"] is True and ask()["reset_firmware"] is False
    after = client.get("/api/trmnl").json()["devices"][0]
    assert after["resetting"] is False and after["pairing"] is True
    again = out.get("/api/setup", headers=device())
    assert again.status_code == 200 and again.json()["api_key"] != key


def test_pictures_to_look_at(client, apps_answer):
    """TRMNL_DUMP=<folder>: what devices get, written there to look at (the README's pictures)."""
    where = os.environ.get("TRMNL_DUMP")
    if not where:
        pytest.skip("TRMNL_DUMP=<folder> writes what a device gets, to look at")
    out = client.__class__(client.app)
    s = out.get("/api/setup", headers=device()).json()
    open(f"{where}/waiting.png", "wb").write(out.get(s["image_url"]).content)
    small = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    big = client.post("/api/trmnl/devices", json={"code": out.get("/api/setup", headers=device(mac="AA:BB:CC:00:11:99", **X)).json()["friendly_id"]}).json()
    client.put("/api/trmnl", json={"tz": TZ})
    for layout, screens in (("full", "today"), ("1Lx1R", "today,tasks"), ("2x2", "calendar,tasks,docs,money"), ("1Tx2B", "calendar,health,money"), ("1Lx2R", "today,docs,health")):
        for bits, dev in ((1, small), (2, small), (4, big)):
            client.put(f"/api/trmnl/devices/{dev['id']}", json={"bits": bits})
            r = client.get(f"/api/trmnl/devices/{dev['id']}/preview.png?layout={layout}&screens={screens}")
            open(f"{where}/{layout}-{dev['model'].replace(' ', '')}-{bits}.png", "wb").write(r.content)
    alex = users.find("alex")
    client.delete(f"/api/auth/app-passwords/{apppasswords.list_for(alex['id'], 'iostart')[0]['id']}")
    apppasswords.forget()
    a = out.get("/api/display", headers=device(key=s["api_key"])).json()
    open(f"{where}/revoked.png", "wb").write(out.get(a["image_url"]).content)


def test_photos_in_turn(client, paired, monkeypatch):
    """A playlist entry may be a photo of ioPix's, filling the display: from the device's own album, else the wall
    display's choice; a new one at each turn, the ones shown lately not again while others are there."""
    from iostart import widgets
    out, key, dev = paired
    asked, drawn = [], []
    def tile(who, app, tz="", kind="", n=0, q=""):  # noqa: E306
        asked.append(kind)
        return {"items": [{"id": 7, "w": 400, "h": 300}, {"id": 8, "w": 400, "h": 300}, {"id": 9, "w": 300, "h": 400}]}
    def image(who, app, kind, pid, p=""):  # noqa: E306
        drawn.append(pid)
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), (200, 120, 40)).save(buf, "JPEG")
        return buf.getvalue(), "image/jpeg"
    monkeypatch.setattr(widgets, "get", tile)
    monkeypatch.setattr(widgets, "image", image)
    st = client.get("/api/trmnl").json()
    assert any(s["key"] == "photos" and s["full"] for s in st["deviceScreens"])
    for bad in ({"playlist": [{"layout": "1Lx1R", "screens": ["photos", "today"]}]}, {"photos": "off"}, {"photos": "album:x y"}):
        assert client.put(f"/api/trmnl/devices/{dev}", json=bad).status_code == 400, bad
    d = client.put(f"/api/trmnl/devices/{dev}", json={"playlist": [{"layout": "full", "screens": ["photos"]}], "photos": "album:12"}).json()
    assert d["playlist"] == [{"layout": "full", "screens": ["photos"]}] and d["photos"] == "album:12"
    img = picture(out, out.get("/api/display", headers=device(key=key)).json()["image_url"])
    assert img.size == (800, 480) and grays(img) == 2 and asked == ["album:12"] and drawn[-1] in ("7", "8")  # lying down, as the panel
    first = drawn[-1]
    picture(out, out.get("/api/display", headers=device(key=key)).json()["image_url"])
    assert drawn[-1] in ("7", "8") and drawn[-1] != first  # the next look, at once, the only entry: the other one of the panel's shape
    picture(out, out.get("/api/display", headers=device(key=key, **{"Update-Source": "button"})).json()["image_url"])
    assert drawn[-1] == "9"  # a press too: the one not shown yet, though it stands
    assert client.put(f"/api/trmnl/devices/{dev}", json={"photos": "smart:3"}).json()["photos"] == "smart:3"  # an ioPix smart album
    picture(client, f"/api/trmnl/devices/{dev}/preview.png")
    assert asked[-1] == "smart:3"
    assert client.put(f"/api/trmnl/devices/{dev}", json={"photos": ""}).json()["photos"] == ""
    picture(client, f"/api/trmnl/devices/{dev}/preview.png")
    assert asked[-1] == "rediscover"  # as the wall display
    monkeypatch.setattr(widgets, "get", lambda *a, **k: {"items": []})
    trmnlserver.db.ex("UPDATE prt_trmnl_devices SET state = JSON_REMOVE(state, '$.photo') WHERE id = %s", (dev,))
    assert picture(client, f"/api/trmnl/devices/{dev}/preview.png").size == (800, 480)  # a notice: none to show


def test_a_photo_each_way(client, apps_answer, monkeypatch):
    """How a photo is matched to a colour panel's inks is the device's choice: one of the looks, or all of them side by side."""
    from iostart import widgets
    out = client.__class__(client.app)
    e = device(Model="reterminal_e1002")
    s = out.get("/api/setup", headers=e).json()
    d = client.post("/api/trmnl/devices", json={"code": s["friendly_id"]}).json()
    buf = io.BytesIO()
    Image.linear_gradient("L").resize((400, 300)).convert("RGB").save(buf, "JPEG")
    monkeypatch.setattr(widgets, "get", lambda *a, **k: {"items": [{"id": 7, "w": 400, "h": 300}]})
    monkeypatch.setattr(widgets, "image", lambda *a, **k: (buf.getvalue(), "image/jpeg"))
    r = client.put(f"/api/trmnl/devices/{d['id']}", json={"playlist": [{"layout": "full", "screens": ["photos"]}], "photoLook": "compare"}).json()
    assert r["photoLook"] == "compare" and r["bits"] == "color"
    img = picture(client, f"/api/trmnl/devices/{d['id']}/preview.png")
    assert img.size == (800, 480) and img.mode == "P"
    rgb = img.convert("RGB")
    looks = len(trmnldraw.LOOKS)
    parts = [rgb.crop((n * (800 // looks) + 40, 60, (n + 1) * (800 // looks) - 6, 480)).tobytes() for n in range(looks)]
    assert looks == 4 and len(set(parts)) == looks  # each look of the same cut
    seen = {img.tobytes()}
    for look in trmnldraw.LOOKS:  # each of them alone, the device's choice
        assert client.put(f"/api/trmnl/devices/{d['id']}", json={"photoLook": look}).json()["photoLook"] == look
        seen.add(picture(client, f"/api/trmnl/devices/{d['id']}/preview.png").tobytes())
    assert len(seen) == 1 + looks
    assert client.put(f"/api/trmnl/devices/{d['id']}", json={"photoLook": "sepia"}).status_code == 400
