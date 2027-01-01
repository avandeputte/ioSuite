"""The Samsung EM32DX's app, kept for the panel to fetch (iostart/tesserae/em32dx.py): an admin sends the two files,
the panel's launcher fetches them without a sign-in, whole and with their length."""
import io
import zipfile

import pytest

from iostart.tesserae import config, em32dx


def package(signed: bool = True, extra: bytes = b"") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("config.xml", "<widget/>")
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
    assert client.get("/api/tesserae/em32dx").json() == {"published": False, "version": "", "size": 0, "at": None, "path": "/em32dx/install"}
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
