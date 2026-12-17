"""A library of one's own beside the family's: every account has one, started the first time it is opened
(`X-Library: mine`). Its owner adds to it and changes it whatever their role; nobody else reads it, an admin
included; the family's library stays the editors' and admins' to change."""
import shutil
from pathlib import Path

import pytest

from helpers import _cleanup, _dated, _src, library, login, wait_for
from iopix import config, libraries, users
from iopix.data import index
from iopix.library import personal
from iosuite_shared import users as shared_users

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


def _family_row(pid):
    con = library()
    try:
        return con.execute("SELECT r.owner_id, r.path, f.path, p.name, p.rating, p.caption, p.status FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id "
                           "JOIN pix_roots r ON r.id = f.root_id WHERE p.id = ?", (pid,)).fetchone()
    finally:
        con.close()


def _tags_of(pid) -> set:
    con = library()
    try:
        return {r[0] for r in con.execute("SELECT t.name FROM pix_photo_tags pt JOIN pix_tags t ON t.id = pt.tag_id WHERE pt.photo_id = ?", (pid,))}
    finally:
        con.close()


def test_an_editor_gives_a_photo_to_the_family(client, people, lib, tmp_path):
    """Copy: the family gets the photo with what the library holds about it, without what is the giver's alone.
    Move: the original leaves the giver's library for its trash."""
    _as(client, "ed")
    one = _add(client, lib, tmp_path)
    pid = one["id"]
    assert client.post("/api/tags/op", json={"op": "add", "name": "zz-eds-own"}, headers=MINE).status_code == 200
    con = library()
    try:
        own_tag = con.execute("SELECT id FROM pix_tags WHERE name = 'zz-eds-own'").fetchone()[0]
        family_tag, family_name = con.execute("SELECT id, name FROM pix_tags WHERE owner_id = 0 AND person = 0 AND parent_id != 0 ORDER BY id LIMIT 1").fetchone()
    finally:
        con.close()
    assert wait_for(lambda: "zz-eds-own" in client.get("/api/meta", headers=MINE).text, 15)
    r = client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 5, "caption": "for everyone", "add_tags": [own_tag, family_tag]}}, headers=MINE)
    assert r.status_code == 200, r.text
    top = None
    try:
        assert client.post("/api/family/give", json={"ids": [pid], "mode": "copy"}).status_code == 400, "asked from one's own library"
        r = client.post("/api/family/give", json={"ids": [pid], "mode": "copy"}, headers=MINE)
        assert r.status_code == 200, r.text
        out = r.json()
        assert [g["id"] for g in out["given"]] == [pid] and not out["failed"] and not out["trashed"], out
        copy = out["given"][0]["copy"]
        owner, root, rel, name, rating, caption, status = _family_row(copy)
        top = "/" + rel.strip("/").split("/")[0]
        assert owner == 0 and root == str(lib["root"]) and (rating, caption, status) == (5, "for everyone", 1)
        path = Path(root) / rel.strip("/") / name
        assert path.is_file() and b"zz-eds-own" not in path.read_bytes(), "the copy, and nothing of the giver's own written into it"
        assert _tags_of(copy) == {family_name}, "the family's tag goes along, the giver's own stays behind"
        assert _tags_of(pid) == {family_name, "zz-eds-own"} and Path(one["path"]).is_file(), "the original is as it was"
        side = Path(str(path) + ".xmp")
        assert side.is_file() and "zz-eds-own" not in side.read_text(errors="replace") and "for everyone" in side.read_text(errors="replace")
        assert wait_for(lambda: copy in _ids(client)), "the family's pages have it"
        assert copy not in _ids(client, MINE)
        again = client.post("/api/family/give", json={"ids": [pid], "mode": "copy"}, headers=MINE).json()
        assert again["given"] == [] and again["skipped"][0]["duplicate_of"] == copy, again
        # move: another photo
        two = _add(client, lib, tmp_path, name="two.jpg", stamp="2001:05:06 11:00:00")
        moved = client.post("/api/family/give", json={"ids": [two["id"]], "mode": "move"}, headers=MINE).json()
        assert [g["id"] for g in moved["given"]] == [two["id"]] and moved["trashed"] == [two["id"]], moved
        assert not Path(two["path"]).exists() and _family_row(moved["given"][0]["copy"])[0] == 0
        assert wait_for(lambda: _ids(client, MINE) == [pid])
        assert [t["id"] for t in client.get("/api/trash", headers=MINE).json()["items"]] == [two["id"]], "the original waits in their own trash"
    finally:
        if top:
            _cleanup(client, lib, [top])


def test_a_viewer_offers_and_a_parent_answers(client, people, lib, tmp_path):
    _as(client, "vi")
    a = _add(client, lib, tmp_path, name="a.jpg", stamp="2002:03:04 10:00:00")
    b = _add(client, lib, tmp_path, name="b.jpg", stamp="2002:03:05 10:00:00")
    top = None
    try:
        r = client.post("/api/family/give", json={"ids": [a["id"], b["id"]], "mode": "copy"}, headers=MINE)
        assert r.status_code == 200 and sorted(r.json()["offered"]) == sorted([a["id"], b["id"]]), r.text
        assert _family_row(a["id"])[0] == people["vi"]["id"], "nothing moved: it waits"
        mine = client.get("/api/offers/mine", headers=MINE).json()["offers"]
        assert {o["photo"] for o in mine} == {a["id"], b["id"]} and {o["state"] for o in mine} == {"pending"}
        assert client.get("/api/offers").status_code == 403, "a viewer does not see what others offer"
        assert client.post(f"/api/offers/{mine[0]['id']}/accept").status_code == 403
        # an editor sees them, with a picture, and nothing else of that library
        _as(client, "ed")
        assert client.get("/api/status").json()["offers"] == 2
        waiting = client.get("/api/offers").json()["offers"]
        assert [(o["photo"], o["ownerName"], o["mode"]) for o in waiting] == [(a["id"], "vi", "copy"), (b["id"], "vi", "copy")], waiting
        oa, ob = waiting[0]["id"], waiting[1]["id"]
        assert client.get(f"/api/offers/{oa}/image").status_code == 200 and client.get(f"/api/offers/{oa}/image?size=p").status_code == 200
        assert client.get(f"/thumb/{a['id']}").status_code == 404 and client.get(f"/orig/{a['id']}").status_code == 404, "only through the offer"
        r = client.post(f"/api/offers/{oa}/accept")
        assert r.status_code == 200 and r.json()["state"] == "accepted", r.text
        copy = r.json()["given"][0]["copy"]
        top = "/" + _family_row(copy)[2].strip("/").split("/")[0]
        assert _family_row(copy)[0] == 0 and Path(a["path"]).is_file(), "a copy: the original stays its owner's"
        assert client.post(f"/api/offers/{ob}/decline").json()["state"] == "declined"
        assert client.get(f"/api/offers/{ob}/image").status_code == 404, "answered: no longer shown"
        assert client.get("/api/offers").json()["offers"] == [] and client.get("/api/status").json()["offers"] == 0
        assert client.post(f"/api/offers/{oa}/accept").status_code == 409, "answered once"
        # the owner sees the answers, and clears them
        _as(client, "vi")
        mine = {o["photo"]: o for o in client.get("/api/offers/mine", headers=MINE).json()["offers"]}
        assert mine[a["id"]]["state"] == "accepted" and mine[a["id"]]["by"] == "ed" and mine[b["id"]]["state"] == "declined"
        assert client.post("/api/offers/withdraw", json={"ids": [o["id"] for o in mine.values()]}, headers=MINE).json()["withdrawn"] == 2
        assert client.get("/api/offers/mine", headers=MINE).json()["offers"] == []
    finally:
        if top:
            _cleanup(client, lib, [top])


def test_admins_see_where_each_library_is_and_nothing_of_what_is_in_it(client, people, lib, tmp_path):
    _as(client, "vi")
    one = _add(client, lib, tmp_path)
    assert client.get("/api/libraries").status_code == 403
    _as(client, "alex")
    d = client.get("/api/libraries").json()
    assert d["home"] == str(personal.home())
    assert [(x["name"], x["photos"], x["exists"], x["account"]) for x in d["libraries"]] == [("vi", 1, True, True)], d
    assert d["libraries"][0]["bytes"] == Path(one["path"]).stat().st_size and "mine.jpg" not in str(d)
    owner = people["vi"]["id"]
    assert client.delete(f"/api/libraries/{owner}").status_code == 409, "the account is still there"
    # point it at another place: the folder moved by hand
    moved = tmp_path / "vi-on-a-share"
    shutil.move(str(Path(personal.home()) / "vi"), moved)
    assert client.post(f"/api/libraries/{owner}", json={"path": str(tmp_path / "nowhere")}).status_code == 400
    assert client.post(f"/api/libraries/{owner}", json={"path": str(lib["root"])}).status_code == 400, "never inside the family's photos"
    r = client.post(f"/api/libraries/{owner}", json={"path": str(moved)})
    assert r.status_code == 200, r.text
    assert client.get("/api/libraries").json()["libraries"][0]["path"] == str(moved)
    _as(client, "vi")
    assert wait_for(lambda: client.get(f"/orig/{one['id']}").status_code == 200, 15), "read from where it is now"
    # the account goes: its library can be taken out of ioPix, the files stay
    _as(client, "alex")
    shared_users.delete(owner)
    gone = client.get("/api/libraries").json()["libraries"]
    assert [(x["name"], x["account"], x["photos"]) for x in gone] == [(None, False, 1)], gone
    r = client.delete(f"/api/libraries/{owner}")
    assert r.status_code == 200 and r.json() == {"path": str(moved), "photos": 1}, r.text
    assert client.get("/api/libraries").json()["libraries"] == [] and (moved / "2001" / "mine.jpg").is_file(), "the files stay on the server"
    assert client.delete(f"/api/libraries/{owner}").status_code == 404
    con = library()
    try:
        assert con.execute("SELECT count(*) FROM pix_photos WHERE id = ?", (one["id"],)).fetchone()[0] == 0
    finally:
        con.close()


def test_anyone_with_an_account_shares_photos_in(client, people, lib, tmp_path):
    """The share sheet's files are of no library yet: a viewer's are staged too, and imported into their own."""
    photo = _dated(lib, tmp_path, "2002:03:04 10:00:00")
    files = [("files", ("shared.jpg", photo.read_bytes(), "image/jpeg"))]
    client.cookies.clear()
    r = client.post("/share", files=files, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "./#/import?error=signin", "a visitor is asked to sign in"
    _as(client, "vi")
    r = client.post("/share", files=files, follow_redirects=False)
    assert r.status_code == 303 and "staged=" in r.headers["location"], r.headers.get("location")
    token = r.headers["location"].split("staged=")[1]
    assert client.get(f"/api/import/{token}").status_code == 403, "the family's library is not a viewer's to import into"
    plan = client.get(f"/api/import/{token}", headers=MINE)
    assert plan.status_code == 200 and plan.json()["new"] == 1, plan.text
    r = client.post(f"/api/import/{token}/run", json={"layout": "year"}, headers=MINE)
    assert r.status_code == 200 and len(r.json()["added"]) == 1, r.text
    assert str(r.json()["added"][0]["path"]).startswith(str(Path(personal.home()) / "vi"))


def test_what_cannot_be_given_says_why(client, people, lib, tmp_path):
    """The file the family has already is not given a second time, a photo whose file is gone is not given at all,
    and a request that names no photo of that library, or no way of giving, is refused."""
    _as(client, "ed")
    index.ensure_fresh()
    con = index.open_index()
    theirs, src = con.execute("SELECT id, path FROM photos WHERE video = 0 ORDER BY id LIMIT 1").fetchone()
    con.close()
    r = client.post("/api/import", data={"pattern": "{yyyy}"}, files=[("files", ("same.jpg", Path(src).read_bytes(), "image/jpeg"))], headers=MINE)
    assert r.status_code == 200 and len(r.json()["added"]) == 1, r.text  # not a duplicate in a library of one's own
    same = r.json()["added"][0]["id"]
    lost = _add(client, lib, tmp_path, name="lost.jpg", stamp="2003:04:05 10:00:00")
    Path(lost["path"]).unlink()
    out = client.post("/api/family/give", json={"ids": [same, lost["id"]], "mode": "move"}, headers=MINE)
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["given"] == [] and out["trashed"] == [], "nothing was given, so nothing left this library"
    assert [(s["id"], s["reason"]) for s in out["skipped"]] == [(same, "already in the family's library")] and out["skipped"][0]["duplicate_of"] in _ids(client)
    assert [(f["id"], f["error"]) for f in out["failed"]] == [(lost["id"], "the file is not on disk")], out
    assert same in _ids(client, MINE), "what was skipped stays where it was"
    assert client.post("/api/family/give", json={"ids": [same], "mode": "lend"}, headers=MINE).status_code == 400
    assert client.post("/api/family/give", json={"ids": [], "mode": "copy"}, headers=MINE).status_code == 400
    assert client.post("/api/family/give", json={"ids": [theirs], "mode": "copy"}, headers=MINE).status_code == 400, "the family's own photo is not one of this library's"


def test_an_offer_goes_with_its_photo(client, people, lib, tmp_path):
    """An offer does not outlive its photo: deleted for good, the offer is gone at once; in the trash, it leaves the
    editors' list. One that cannot be taken (its file is gone) still waits, with the reason said."""
    _as(client, "vi")
    a = _add(client, lib, tmp_path, name="a.jpg", stamp="2004:03:04 10:00:00")
    b = _add(client, lib, tmp_path, name="b.jpg", stamp="2004:03:05 10:00:00")
    c = _add(client, lib, tmp_path, name="c.jpg", stamp="2004:03:06 10:00:00")
    ids = [a["id"], b["id"], c["id"]]
    assert sorted(client.post("/api/family/give", json={"ids": ids, "mode": "copy"}, headers=MINE).json()["offered"]) == sorted(ids)
    assert client.post("/api/family/give", json={"ids": [a["id"]], "mode": "move"}, headers=MINE).json()["offered"] == [a["id"]]
    mine = client.get("/api/offers/mine", headers=MINE).json()["offers"]
    assert len(mine) == 3 and {o["photo"]: o["mode"] for o in mine}[a["id"]] == "move", "offered again, a photo keeps its one offer"
    assert client.get("/api/status", headers=MINE).json()["offers"] == 3
    _as(client, "ed")
    assert client.get("/api/status").json()["offers"] == 3
    _as(client, "vi")
    assert client.post("/api/photos/trash", json={"ids": [a["id"]]}, headers=MINE).json()["trashed"] == [a["id"]]
    assert client.post("/api/trash/empty", json={"ids": [a["id"]]}, headers=MINE).json()["deleted"] == 1
    assert client.get("/api/status", headers=MINE).json()["offers"] == 2, "deleted for good: its offer went with it"
    assert client.post("/api/photos/trash", json={"ids": [b["id"]]}, headers=MINE).json()["trashed"] == [b["id"]]
    assert wait_for(lambda: b["id"] not in _ids(client, MINE))
    Path(c["path"]).unlink()
    _as(client, "ed")
    waiting = client.get("/api/offers").json()["offers"]
    assert [o["photo"] for o in waiting] == [c["id"]], "a photo in its owner's trash is not on offer"
    assert client.get("/api/status").json()["offers"] == 1
    r = client.post(f"/api/offers/{waiting[0]['id']}/accept")
    assert r.status_code == 200 and r.json()["state"] == "pending" and r.json()["failed"][0]["error"] == "the file is not on disk", r.text
    assert [o["photo"] for o in client.get("/api/offers").json()["offers"]] == [c["id"]], "it still waits"
    assert client.get(f"/api/offers/{waiting[0]['id']}/image").status_code == 404, "no picture of a file that is gone"
    assert client.post("/api/offers/999999/decline").status_code == 409


def test_an_album_of_ones_own_is_not_shared(client, people, lib, tmp_path):
    """Albums of a library of one's own are their owner's alone, whatever the owner may do in the family's library;
    the refusal says so, in that library's words."""
    _as(client, "ed")
    one = _add(client, lib, tmp_path)
    r = client.post("/api/ualbums", json={"name": "zz mine", "shared": True}, headers=MINE)
    assert r.status_code == 403 and "yours alone" in r.json()["detail"], r.text
    r = client.post("/api/ualbums", json={"name": "zz mine", "ids": [one["id"]]}, headers=MINE)
    assert r.status_code == 200, r.text
    album = r.json()["id"]
    try:
        r = client.post(f"/api/ualbums/{album}", json={"shared": True}, headers=MINE)
        assert r.status_code == 403 and "yours alone" in r.json()["detail"], r.text
    finally:
        assert client.post(f"/api/ualbums/{album}", json={"delete": True}, headers=MINE).status_code == 200
