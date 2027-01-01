"""The Samsung EM32DX's app, kept for the panel to fetch (iostart/tesserae/em32dx.py): an admin sends the two files, or
the package alone from the page, and the panel's launcher fetches them without a sign-in, whole and with their length."""
import io
import json
import zipfile

import pytest

from iostart.tesserae import api, config, em32dx
from iostart.tesserae import client as tesserae

ABOUT = """<?xml version="1.0" encoding="UTF-8"?>
<widget xmlns="http://www.w3.org/ns/widgets" xmlns:tizen="http://tizen.org/ns/widgets"
        id="http://partridge.works/tesserae/em32dx"{version} viewmodes="maximized">
  <tizen:application id="{app}.Tesserae" package="{app}" required_version="8.0"/>
  <name>Tesserae</name>
</widget>
"""


def package(signed: bool = True, extra: bytes = b"", version: str = "0.1.7", app: str = "TessEM32dx") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("config.xml", ABOUT.format(version=f' version="{version}"' if version else "", app=app))
        z.writestr("index.html", b"<html></html>" + extra)
        if signed:
            z.writestr("author-signature.xml", "a")
            z.writestr("signature1.xml", "d")
    return out.getvalue()


def description(size: int, version: str = "0.1.7", widget: str = "TessEM32dx") -> bytes:
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<widget>\n  <ver>{version}</ver>\n  <size>{size}</size>\n'
            f"  <widgetname>{widget}</widgetname>\n  <webtype>tizen</webtype>\n</widget>\n").encode()


@pytest.fixture()
def home(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    return tmp_path


def test_nothing_is_given_out_before_both_files_are_there(client, home):
    d = client.get("/api/tesserae/em32dx").json()
    assert d.pop("address") in (None, api.panel_address())
    assert d == {"published": False, "version": "", "size": 0, "at": None, "path": "/em32dx/install"}
    assert client.get("/em32dx/install/sssp_config.xml").status_code == 404
    wgt = package()
    # the description cannot come before the package it describes
    r = client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(wgt)))
    assert r.status_code == 409 and "TessEM32dx.wgt first" in r.json()["detail"]
    assert client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=wgt).json()["published"] is False
    assert client.get("/em32dx/install/TessEM32dx.wgt").status_code == 404   # the panel is told of nothing yet
    assert client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(wgt) + 1)).status_code == 409


def test_the_panel_fetches_what_an_admin_sent_without_a_sign_in(client, home):
    wgt = package()
    assert client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=wgt).status_code == 200
    d = client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(wgt))).json()
    assert d["published"] is True and d["version"] == "0.1.7" and d["size"] == len(wgt) and d["at"]
    client.cookies.clear()   # the panel: nobody signed in
    assert client.get("/api/tesserae/em32dx").status_code == 401
    r = client.get("/em32dx/install/TessEM32dx.wgt")
    assert r.status_code == 200 and r.content == wgt
    assert r.headers["content-length"] == str(len(wgt)) and r.headers["content-type"] == "application/widget"
    assert r.headers["cache-control"] == "no-store" and "transfer-encoding" not in r.headers
    r = client.get("/em32dx/install/sssp_config.xml")
    assert r.status_code == 200 and r.content == description(len(wgt)) and r.headers["content-length"] == str(len(r.content))
    r = client.head("/em32dx/install/TessEM32dx.wgt")   # a launcher that asks for the length first
    assert r.status_code == 200 and r.headers["content-length"] == str(len(wgt)) and r.content == b""
    assert client.get("/em32dx/install/other.txt").status_code == 404
    assert client.get("/em32dx/install/TessEM32dx.wgt.new").status_code == 404
    # and nobody but an admin changes them
    assert client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=package()).status_code == 401


def test_a_newer_one_replaces_it_and_the_panel_never_sees_half(client, home):
    old = package()
    client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=old)
    client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(old)))
    new = package(extra=b"<!-- 0.1.8 -->")
    assert client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=new).json()["published"] is False
    assert client.get("/em32dx/install/sssp_config.xml").status_code == 404   # between the two: nothing, not a mix
    d = client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(new), "0.1.8")).json()
    assert d["published"] is True and d["version"] == "0.1.8"
    assert client.get("/em32dx/install/TessEM32dx.wgt").content == new
    assert sorted(p.name for p in em32dx.folder().iterdir()) == ["TessEM32dx.wgt", "sssp_config.xml"]


def test_what_is_not_the_panels_app_is_refused(client, home):
    for name, body, said in (("TessEM32dx.wgt", b"not a zip", "not a .wgt"),
                             ("TessEM32dx.wgt", package(signed=False), "not signed"),
                             ("sssp_config.xml", b"<widget></widget>", "not the sssp_config.xml"),
                             ("sssp_config.xml", description(10, widget="Another"), "not the sssp_config.xml"),
                             ("other.txt", b"x", "Only TessEM32dx.wgt")):
        r = client.put(f"/api/tesserae/em32dx/{name}", content=body)
        assert r.status_code == 400 and said in r.json()["detail"], (name, r.text)
    assert not em32dx.folder().exists()
    assert client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=b"\0" * (17 << 20)).status_code == 413


def test_a_script_sends_it_with_an_app_password(client, home):
    pw = client.post("/api/auth/app-passwords", json={"label": "em32dx installer"}).json()["password"]
    client.cookies.clear()
    wgt = package()
    assert client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=wgt, auth=("alex", pw)).status_code == 200
    r = client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(wgt)), auth=("alex", pw))
    assert r.status_code == 200 and r.json()["published"] is True


def test_the_page_sends_the_package_alone(client, home):
    wgt = package(version="0.1.8")
    d = client.post("/api/tesserae/em32dx/publish", content=wgt).json()
    assert d["published"] is True and d["version"] == "0.1.8" and d["size"] == len(wgt) and d["at"]
    client.cookies.clear()   # the panel
    assert client.get("/em32dx/install/TessEM32dx.wgt").content == wgt
    # the description is the one the app's own tools/package.sh writes
    assert client.get("/em32dx/install/sssp_config.xml").content == description(len(wgt), "0.1.8")
    assert client.post("/api/tesserae/em32dx/publish", content=package(version="0.1.9")).status_code == 401
    assert sorted(p.name for p in em32dx.folder().iterdir()) == ["TessEM32dx.wgt", "sssp_config.xml"]


def test_a_package_sent_alone_replaces_the_one_before(client, home):
    old = package()
    client.put("/api/tesserae/em32dx/TessEM32dx.wgt", content=old)
    client.put("/api/tesserae/em32dx/sssp_config.xml", content=description(len(old)))
    new = package(extra=b"<!-- more -->", version="0.2.0")
    d = client.post("/api/tesserae/em32dx/publish", content=new).json()
    assert d["published"] is True and d["version"] == "0.2.0" and d["size"] == len(new)
    assert client.get("/em32dx/install/TessEM32dx.wgt").content == new
    assert client.get("/em32dx/install/sssp_config.xml").content == description(len(new), "0.2.0")


def test_a_package_sent_alone_that_is_not_the_panels_app_is_refused(client, home):
    for body, said in ((b"not a zip", "not a .wgt"), (package(signed=False), "not signed"), (package(app="Another"), "another app"),
                       (package(version=""), "does not say its version"), (package(version="next"), "does not say its version")):
        r = client.post("/api/tesserae/em32dx/publish", content=body)
        assert r.status_code == 400 and said in r.json()["detail"], r.text
    assert not em32dx.folder().exists()
    assert client.post("/api/tesserae/em32dx/publish", content=b"\0" * (17 << 20)).status_code == 413


def test_the_page_is_told_of_the_app_and_of_the_panel(client, home, monkeypatch):
    client.post("/api/tesserae/em32dx/publish", content=package(version="0.1.8"))
    o = client.get("/api/tesserae/overview").json()
    assert o["panel"]["published"] is True and o["panel"]["version"] == "0.1.8" and o["panel"]["path"] == "/em32dx/install"
    assert o["panel"]["address"] == api.panel_address() == client.get("/api/tesserae/em32dx").json()["address"]
    at = api.panel_address()
    assert at is None or (at.startswith("http://") and at.endswith("/em32dx/install") and ":80/" not in at)
    # a Samsung panel among Tesserae's screens says which version it runs and how its battery is; another screen is as before
    asked = []
    card = {"pct": 83, "current": {"pct": 84, "received_at": 1798765432.5, "battery_mv": None}}
    monkeypatch.setattr(tesserae, "page", lambda path: (asked.append(path), json.dumps(card))[1])
    d = api._screen({"id": "hall panel", "name": "Hall", "kind": "samsung_em32dx", "w": 1440, "h": 2560, "firmware_version": "0.1.7"})
    assert d == {"id": "hall panel", "name": "Hall", "width": 1440, "height": 2560, "kind": "samsung_em32dx", "app": "0.1.7", "battery": 84, "seen": 1798765432}
    assert asked == ["/devices/battery/hall%20panel/card.json?hours=1"]
    assert api._screen({"id": "kitchen", "name": "Kitchen", "kind": "esp32_client", "w": 800, "h": 480}) == {
        "id": "kitchen", "name": "Kitchen", "width": 800, "height": 480, "kind": "esp32_client"} and len(asked) == 1
    # a Tesserae that has no such page, or a panel that has said nothing: the screen without them

    def away(path):
        raise tesserae.Away("Tesserae answered 404 at " + path)
    monkeypatch.setattr(tesserae, "page", away)
    d = api._screen({"id": "hall", "kind": "samsung_em32dx"})
    assert d == {"id": "hall", "name": "hall", "width": None, "height": None, "kind": "samsung_em32dx", "app": ""}
    for said in ("<html>sign in</html>", "[]", json.dumps({"error": "no battery data for this device"}), json.dumps({"current": {"pct": True, "received_at": "x"}})):
        monkeypatch.setattr(tesserae, "page", lambda path, said=said: said)
        assert "battery" not in api._screen({"id": "hall", "kind": "samsung_em32dx"}) and "seen" not in api._screen({"id": "hall", "kind": "samsung_em32dx"})
