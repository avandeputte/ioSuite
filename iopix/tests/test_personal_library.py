"""A library of one's own beside the family's: every account has one, started the first time it is opened
(`X-Library: mine`). Its owner adds to it and changes it whatever their role; nobody else reads it, an admin
included; the family's library stays the editors' and admins' to change."""
import shutil
from pathlib import Path

import pytest

from helpers import _dated, _src, library, login, wait_for
from iopix import config, libraries, users
from iopix.data import index
from iopix.library import personal

MINE = {"X-Library": "mine"}


def _forget():
    """Take the test accounts' libraries away again: what ioPix knows of them, and their folders."""
    for owner in personal.owners():
        personal.remove(owner)
    shutil.rmtree(personal.home(), ignore_errors=True)


@pytest.fixture
def people(client, fresh):
    """An admin, an editor and a viewer; their libraries are taken away again afterwards."""
    _forget()
    out = {n: users.create(n, f"{n}-password", role) for n, role in (("alex", "admin"), ("ed", "editor"), ("vi", "viewer"))}
    yield out
    client.cookies.clear()
    _forget()


def _as(client, name):
    return login(client, name, f"{name}-password")


def _ids(client, headers=None) -> list:
    r = client.get("/api/photos", headers=headers or {})
    assert r.status_code == 200, r.text
    d = r.json()
    return list(d["id"]) if isinstance(d.get("id"), list) else [p["id"] for p in d.get("items", d.get("photos", []))]


def _add(client, lib, tmp_path, name="mine.jpg", stamp="2001:02:03 10:00:00") -> dict:
    """Import one photo into the library of whoever is signed in; what the import says of it."""
    p = _dated(lib, tmp_path, stamp)
    r = client.post("/api/import", data={"pattern": "{yyyy}"}, files=[("files", (name, p.read_bytes(), "image/jpeg"))], headers=MINE)
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert len(added) == 1, r.text
    return added[0]


def test_a_library_of_ones_own_is_started_when_first_opened(client, people, lib, tmp_path):
    client.cookies.clear()
    assert client.get("/api/photos", headers=MINE).status_code == 401, "a visitor has no library of their own"
    _as(client, "vi")
    family = client.get("/api/status").json()
    assert family["library"] == "family" and family["editing"] is False and family["ownLibrary"] is True and family["familyEditing"] is False
    mine = client.get("/api/status", headers=MINE).json()
    assert mine["library"] == "mine" and mine["editing"] is True, "a viewer keeps their own library"
    assert mine["index"] != family["index"], "each library has a version of its own"
    assert _ids(client, MINE) == [] and len(_ids(client)) == len(lib["ids"])
    home = Path(personal.home()) / "vi"
    assert home.is_dir(), "their folder on the server, apart from the family's"
    assert not str(home).startswith(str(lib["root"]))

    one = _add(client, lib, tmp_path)
    assert Path(one["path"]).is_file() and str(one["path"]).startswith(str(home)) and one["folder"] == "/2001"
    assert _ids(client, MINE) == [one["id"]]
    assert one["id"] not in _ids(client), "the family's library does not have it"
    # the same file again: already there, in this library
    again = client.post("/api/import", data={"pattern": "{yyyy}"}, files=[("files", ("again.jpg", Path(one["path"]).read_bytes(), "image/jpeg"))], headers=MINE).json()
    assert again["added"] == [] and again["skipped"][0]["duplicate_of"] == one["id"]


def test_nobody_else_reads_it(client, people, lib, tmp_path):
    _as(client, "vi")
    one = _add(client, lib, tmp_path)
    pid = one["id"]
    for path in (f"/thumb/{pid}", f"/preview/{pid}", f"/orig/{pid}"):
        assert client.get(path).status_code == 200, f"{path}: one's own photo, in a page of either library (an image address names no library)"
    assert client.get(f"/api/photo/{pid}", headers=MINE).status_code == 200
    assert client.get(f"/api/photo/{pid}").status_code == 404, "what a page asks about a photo is asked of the library it shows"
    for who in ("ed", "alex", None):
        if who:
            _as(client, who)
        else:
            client.cookies.clear()
        for path in (f"/thumb/{pid}", f"/preview/{pid}", f"/orig/{pid}", f"/api/photo/{pid}", f"/api/metadata/{pid}"):
            assert client.get(path).status_code in (401, 403, 404), f"{who}: {path}"
        assert pid not in _ids(client)
        if who:
            assert pid not in _ids(client, MINE), "their own library is another one"
            for headers in ({}, MINE):
                r = client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 5}}, headers=headers)
                assert r.status_code in (403, 404) or pid not in [x for x in r.json().get("applied", [])], f"{who}: {r.text}"
                r = client.post("/api/photos/trash", json={"ids": [pid]}, headers=headers)
                assert r.status_code in (400, 403, 404), f"{who}: {r.text}"
    con = library()
    try:
        assert con.execute("SELECT rating, status FROM pix_photos WHERE id = ?", (pid,)).fetchone() in ((0, 1), (None, 1), (-1, 1))
    finally:
        con.close()
    assert Path(one["path"]).is_file()


def test_its_owner_changes_it_and_the_family_library_stays_the_editors(client, people, lib, tmp_path):
    _as(client, "vi")
    one = _add(client, lib, tmp_path)
    pid, family_photo = one["id"], _src(lib)[1]
    r = client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 4, "caption": "ours"}}, headers=MINE)
    assert r.status_code == 200, r.text
    con = library()
    try:
        assert con.execute("SELECT rating, caption FROM pix_photos WHERE id = ?", (pid,)).fetchone() == (4, "ours")
    finally:
        con.close()
    assert client.post("/api/edit", json={"ids": [family_photo], "changes": {"rating": 1}}).status_code == 403, "a viewer does not change the family's photos"
    r = client.post("/api/edit", json={"ids": [family_photo], "changes": {"rating": 1}}, headers=MINE)
    assert r.status_code in (400, 404) or family_photo not in r.json().get("applied", []), "nor through their own library"
    con = library()
    try:
        assert con.execute("SELECT rating FROM pix_photos WHERE id = ?", (family_photo,)).fetchone()[0] != 1
    finally:
        con.close()
    # the change log is the library's own
    mine_log = client.get("/api/history", headers=MINE)
    assert mine_log.status_code == 200 and any(pid in (e.get("ids") or [e.get("photo")]) or e.get("photo") == pid or pid in str(e) for e in mine_log.json()["entries"]), mine_log.text
    _as(client, "alex")
    assert str(one["path"]) not in client.get("/api/history").text and "mine.jpg" not in client.get("/api/history").text
    # trash and back, in their own library
    _as(client, "vi")
    r = client.post("/api/photos/trash", json={"ids": [pid]}, headers=MINE)
    assert r.status_code == 200, r.text
    assert wait_for(lambda: _ids(client, MINE) == []), "the index catches up in the background"
    mine_trash = client.get("/api/trash", headers=MINE).json()
    assert [t["id"] for t in mine_trash["items"]] == [pid], mine_trash
    _as(client, "alex")
    assert pid not in [t["id"] for t in client.get("/api/trash").json()["items"]]
    assert client.post("/api/trash/restore", json={"ids": [pid]}).json().get("restored") in ([], None), "not the family's to restore"
    _as(client, "vi")
    assert client.post("/api/trash/restore", json={"ids": [pid]}, headers=MINE).json()["restored"] == [pid]
    assert wait_for(lambda: _ids(client, MINE) == [pid])


def test_tags_of_ones_own_beside_the_familys(client, people, lib, tmp_path):
    _as(client, "vi")
    one = _add(client, lib, tmp_path)
    pid = one["id"]
    r = client.post("/api/tags/op", json={"op": "add", "name": "zz-secret"}, headers=MINE)
    assert r.status_code == 200, r.text
    con = library()
    try:
        tid, owner = con.execute("SELECT id, owner_id FROM pix_tags WHERE name = 'zz-secret'").fetchone()
        family_tag = con.execute("SELECT id FROM pix_tags WHERE owner_id = 0 AND person = 0 AND parent_id != 0 ORDER BY id LIMIT 1").fetchone()[0]
    finally:
        con.close()
    assert owner == people["vi"]["id"], "the tag is theirs"
    assert wait_for(lambda: "zz-secret" in client.get("/api/meta", headers=MINE).text, 15), "their own library's index takes the tag in"
    r = client.post("/api/edit", json={"ids": [pid], "changes": {"add_tags": [tid, family_tag]}}, headers=MINE)
    assert r.status_code == 200, r.text
    with libraries.use(people["vi"]["id"]):
        icon = index.open_index()
        try:
            assert {r[0]: r[1] for r in icon.execute("SELECT t.id, t.own FROM photo_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.photo_id = ?", (pid,))} == {tid: 1, family_tag: 0}
        finally:
            icon.close()
    # the family's tags are not theirs to change, from either library
    for headers in ({}, MINE):
        r = client.post("/api/tags/op", json={"op": "rename", "id": family_tag, "name": "zz-renamed"}, headers=headers)
        assert r.status_code in (403, 409), r.text
    # nobody else sees the tag, in the family's library or in their own
    for who in ("ed", "alex"):
        _as(client, who)
        for headers in ({}, MINE):
            assert "zz-secret" not in client.get("/api/meta", headers=headers).text
            r = client.post("/api/tags/op", json={"op": "delete", "id": tid}, headers=headers)
            assert r.status_code in (403, 404, 409), f"{who}: {r.text}"
    con = library()
    try:
        assert con.execute("SELECT count(*) FROM pix_tags WHERE id = ?", (tid,)).fetchone()[0] == 1
    finally:
        con.close()
    assert config.DATA_DIR  # (the scratch data folder: everything above lives under it)
