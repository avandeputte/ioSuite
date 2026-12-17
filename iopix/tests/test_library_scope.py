"""Nothing of a library of one's own reaches anybody else, and nothing anybody else sends reaches into it.

One person (vi) keeps a photo, a folder, a tag, a person, a face, an album and a saved search of their own, all with
numbers and names found nowhere else. Then every read route of the app is asked, as the family's admin and as another
person from their own library, with and without those numbers: no answer may name any of them. And every route that
changes something is sent those numbers: nothing of vi's may change, and nothing of the family's may take them in.

A new route is swept as soon as it exists (reads), or has to be listed here (changes): with the numbers it is sent,
or among the ones that name nothing of a library. `iopix/library/scope.py` is what a route checks its numbers with."""
import hashlib
import json
import re
import shutil
import time
from pathlib import Path

import pytest

from helpers import _dated, _src, library, login, wait_for
from iopix import libraries, users
from iopix.data import index
from iopix.library import personal

MINE = {"X-Library": "mine"}
SECRET = "zzvisecret"
# where vi's rows start: numbers no other row of the scratch library has, so that one of them in an answer is a leak
FIRST = {"pix_roots": 550055, "pix_folders": 880088, "pix_photos": 770077, "pix_tags": 990099, "pix_faces": 660066,
         "pix_albums": 440044, "pix_saved_searches": 330033}
LEAK = re.compile(rf"{SECRET}|(?<![\d.])(?:88008\d|77007\d|99009\d|99010\d|66006\d|44004\d|33003\d)(?!\d)")
TABLE = json.loads((Path(__file__).parent / "access_table.json").read_text())


def _counters(first: bool):
    con = library()
    try:
        for table, n in FIRST.items():
            con.execute(f"ALTER TABLE {table} AUTO_INCREMENT = {n if first else 1}")  # 1: back to just after the last row
    finally:
        con.close()


def _forget():
    for owner in personal.owners():
        personal.remove(owner)
    shutil.rmtree(personal.home(), ignore_errors=True)
    con = library()
    try:
        for table in _photo_tables(con):
            con.execute(f"DELETE FROM {table} WHERE photo_id >= ?", (FIRST["pix_photos"],))
        con.execute("DELETE FROM pix_ai_similar_photos WHERE similar_photo_id >= ?", (FIRST["pix_photos"],))
        con.execute("DELETE FROM pix_date_hints WHERE album_id >= ?", (FIRST["pix_folders"],))
        con.execute("DELETE FROM pix_albums WHERE id >= ?", (FIRST["pix_albums"],))
        con.execute("DELETE FROM pix_saved_searches WHERE id >= ?", (FIRST["pix_saved_searches"],))
    finally:
        con.close()


def _photo_tables(con) -> list:
    """ioPix's own tables that keep something about a photo by its number (not the library's)."""
    return [r[0] for r in con.execute("SELECT table_name FROM information_schema.columns WHERE table_schema = DATABASE() AND column_name = 'photo_id' "
                                      "AND table_name LIKE 'pix\\_%' AND table_name NOT LIKE 'pix\\_photo\\_%' AND table_name NOT IN ('pix_faces', 'pix_trash')")]


# what the analysis jobs would have found about vi's photo: a row in each of their tables, so that a list made from one
# of those tables shows the photo unless the list keeps to its library
_FOUND = {
    "pix_ai_scans": {"job": "quality", "stamp": "1", "detail": SECRET},
    "pix_ai_quality": {"sharp": 1.0, "bright": 0.5, "clip_lo": 0.0, "clip_hi": 0.0},
    "pix_ai_text": {"text": f"{SECRET} written on a wall"},
    "pix_ai_face_count": {"nfaces": 3, "faceq": 0.9},
    "pix_ai_objects": {"cls": "dog", "score": 0.99, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
    "pix_ai_descriptions": {"text": f"{SECRET} described"},
    "pix_ai_looks": {"aesthetic": 9.9, "focus": 0.9, "eyes_checked": 1, "eyes_closed": 1},
    "pix_ai_face_ages": {"x": 10, "y": 10, "w": 40, "h": 40, "age": 7.0},
    "pix_ai_jerseys": {"px": 10, "py": 10, "pw": 40, "ph": 40, "number": "7", "score": 0.99, "hue": 10, "sat": 50, "val": 50},
    "pix_ai_rotation": {"turn": 90, "score": 0.99, "stamp": "1"},
    "pix_quality_accepted": {"check_name": "nolocation", "signature": "", "user_name": "vi", "created_at": 1},
    "pix_dismissed_suggestions": {"kind": "jersey", "tag_id": 1, "user_name": "vi", "created_at": 1},
}


@pytest.fixture
def theirs(client, fresh, lib, tmp_path):
    """vi's library with one of everything; {photo, trashed, folder, tag, person, face, album, search, entry, path,
    family: {photo, folder, tag}}. Taken away again afterwards."""
    _forget()
    people = {n: users.create(n, f"{n}-password", role) for n, role in (("alex", "admin"), ("ed", "editor"), ("vi", "viewer"))}
    _counters(True)
    try:
        login(client, "vi", "vi-password")
        assert client.get("/api/status", headers=MINE).json()["library"] == "mine"
        src = _dated(lib, tmp_path, "2001:02:03 10:00:00")
        added = []
        for i, name in enumerate((f"{SECRET}.jpg", f"{SECRET}-gone.jpg")):
            r = client.post("/api/import", data={"pattern": "{yyyy}"}, files=[("files", (name, src.read_bytes() + bytes([i]), "image/jpeg"))], headers=MINE)
            assert r.status_code == 200 and len(r.json()["added"]) == 1, r.text
            added.append(r.json()["added"][0])
        photo, gone = added[0]["id"], added[1]["id"]
        assert photo == FIRST["pix_photos"], "vi's rows carry the numbers this test looks for"
        ok = lambda r: (r.status_code == 200) or pytest.fail(r.text)  # noqa: E731
        ok(client.post("/api/tags/op", json={"op": "add", "parent": 0, "name": f"{SECRET}-tag"}, headers=MINE))
        con = library()
        try:
            people_tag = con.execute("SELECT id FROM pix_tags WHERE name = 'People' AND parent_id = 0 AND owner_id = 0").fetchone()[0]
        finally:
            con.close()
        ok(client.post("/api/faces/person", json={"name": f"{SECRET}-person", "parent": people_tag}, headers=MINE))
        con = library()
        try:
            tag = con.execute("SELECT id FROM pix_tags WHERE name = ?", (f"{SECRET}-tag",)).fetchone()[0]
            person = con.execute("SELECT id FROM pix_tags WHERE name = ?", (f"{SECRET}-person",)).fetchone()[0]
            folder = con.execute("SELECT folder_id FROM pix_photos WHERE id = ?", (photo,)).fetchone()[0]
        finally:
            con.close()
        assert wait_for(lambda: tag in {t["id"] for t in client.get("/api/meta", headers=MINE).json()["tags"]}), "the new tags are in vi's index"
        ok(client.post("/api/edit", json={"ids": [photo], "changes": {"title": f"{SECRET} title", "caption": f"{SECRET} caption", "rating": 3, "add_tags": [tag]}}, headers=MINE))
        ok(client.post("/api/faces/op", json={"op": "add", "image": photo, "rect": [10, 10, 40, 40], "tag": person}, headers=MINE))
        ok(client.post("/api/favorites", json={"ids": [photo], "on": True}, headers=MINE))
        ok(client.post("/api/ualbums", json={"name": f"{SECRET}-album", "ids": [photo], "shared": False}, headers=MINE))
        ok(client.post("/api/photos/trash", json={"ids": [gone]}, headers=MINE))
        con = library()
        try:
            con.execute("INSERT INTO pix_saved_searches (name, query, created_at, library_id) VALUES (?, ?, 1, ?)", (f"{SECRET}-search", f"tag={tag}", people["vi"]["id"]))
            face = con.execute("SELECT id FROM pix_faces WHERE photo_id = ?", (photo,)).fetchone()[0]
            album = con.execute("SELECT id FROM pix_albums WHERE name = ?", (f"{SECRET}-album",)).fetchone()[0]
            search = con.execute("SELECT id FROM pix_saved_searches WHERE name = ?", (f"{SECRET}-search",)).fetchone()[0]
            entry = con.execute("SELECT max(id) FROM pix_photo_history WHERE photo_id = ?", (photo,)).fetchone()[0]
            path = con.execute("SELECT r.path, f.path, p.name FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id JOIN pix_roots r ON r.id = f.root_id WHERE p.id = ?", (photo,)).fetchone()
            for table, row in _FOUND.items():
                cols = ["photo_id", *row]
                con.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", (photo, *row.values()))
            family_photo = _src(lib)[1]
            con.execute("INSERT INTO pix_ai_similar_photos (photo_id, similar_photo_id, score) VALUES (?, ?, 0.99)", (family_photo, photo))
            con.execute("INSERT INTO pix_date_hints (album_id, not_before, not_after, user_name, updated_at) VALUES (?, 1999, NULL, 'vi', 1)", (folder,))
            family_folder = con.execute("SELECT folder_id FROM pix_photos WHERE id = ?", (family_photo,)).fetchone()[0]
            family_tag = con.execute("SELECT id FROM pix_tags WHERE owner_id = 0 AND person = 0 AND parent_id != 0 ORDER BY id LIMIT 1").fetchone()[0]
        finally:
            con.close()
        assert wait_for(lambda: client.get("/api/photos", headers=MINE).json()["id"] == [photo]), "one photo left, the other in vi's trash"
        for library_ in (libraries.FAMILY, people["vi"]["id"]):  # both indexes as they are with what the jobs "found"
            with libraries.use(library_):
                index.build()
        yield {"photo": photo, "trashed": gone, "folder": folder, "tag": tag, "person": person, "face": face, "album": album, "search": search,
               "entry": entry, "path": Path(path[0]) / path[1].strip("/") / path[2], "people": people,
               "family": {"photo": family_photo, "folder": family_folder, "tag": family_tag}}
    finally:
        client.cookies.clear()
        _forget()
        _counters(False)
        index.build()


# ---- reads ---------------------------------------------------------------------------------------------------------

# not asked: the suite's own routes (accounts, the sign-in pages: nothing of a library), streams, and the two that
# ask a service outside about a place somebody typed (nothing of a library either)
_NOT_READ = ("/api/auth", "/api/suite-admin", "/api/app-settings", "/api/live", "/api/related", "/api/suite", "/mcp", "/static", "/docs", "/openapi", "/redoc",
             "/api/geocode", "/api/elevation")


def _read_routes():
    from iopix.main import app
    from iosuite_shared import testing
    seen = set()
    for methods, path, _r in testing.api_routes(app):
        if "GET" in methods and not path.startswith(_NOT_READ) and path not in seen:
            seen.add(path)
            yield path


def _filled(path: str, t: dict) -> str:
    values = {"photo_id": t["photo"], "tag_id": t["person"], "album_id": t["folder"], "offer_id": 1, "entry_id": t["entry"], "search_id": t["search"],
              "owner": t["people"]["vi"]["id"], "root_id": FIRST["pix_roots"], "token": "nosuchtoken", "job": "nosuchjob", "group_id": 1,
              "x": 10, "y": 10, "w": 40, "h": 40}
    return re.sub(r"{(\w+)}", lambda m: str(values[m.group(1)]), path)


def _sweep_reads(client, t: dict, headers: dict, who: str) -> list:
    """Every read route, bare and with vi's numbers and names in the query; the answers that leak."""
    named = (f"ids={t['photo']},{t['trashed']}&id={t['photo']}&photo={t['photo']}&tag={t['tag']}&person={t['person']}&album={t['folder']}&folder={t['folder']}"
             f"&ualbum={t['album']}&q={SECRET}&name={SECRET}&text={SECRET}&near={t['photo']}&like={t['photo']}&limit=500")
    extra = [f"/api/photos?{k}={v}" for k, v in (("ids", t["photo"]), ("tag", t["tag"]), ("tag", t["person"]), ("album", t["folder"]), ("ualbum", t["album"]), ("q", SECRET),
                                                ("text", SECRET), ("fav", 1), ("rating", 3), ("year", 2001), ("similar", t["photo"]))]
    extra += [f"/api/history?photo={t['photo']}", f"/api/history?q={SECRET}", f"/api/facets?tag={t['tag']}", f"/api/map?ids={t['photo']}", "/api/faces/queue?tab=unknown",
              f"/api/faces/queue?tab=person&tag={t['person']}", "/api/quality/items?check=nolocation", f"/api/trash/thumb?id={t['trashed']}", f"/api/zip?ids={t['photo']}"]
    leaks = []
    for path in [*sorted(_read_routes()), *extra]:
        url = _filled(path, t)
        for u in ({url} if "?" in url else {url, f"{url}?{named}"}):
            r = client.get(u, headers=headers)
            kind = r.headers.get("content-type", "")
            if r.status_code >= 500:
                leaks.append(f"{who}: {u} -> {r.status_code} {r.text[:200]}")
            elif kind.startswith(("image/", "video/", "application/zip")):
                if r.status_code == 200 and re.search(rf"/({t['photo']}|{t['trashed']})\b|id=({t['photo']}|{t['trashed']})\b", u):
                    leaks.append(f"{who}: {u} serves the picture")
            elif (m := LEAK.search(r.text)):
                leaks.append(f"{who}: {u} -> …{r.text[max(0, m.start() - 80):m.end() + 40]}…")
    return leaks


def test_no_read_route_tells_anybody_else(client, theirs):
    t = theirs
    # (the sweep can see: vi's own pages do name all of it)
    login(client, "vi", "vi-password")
    assert SECRET in client.get("/api/meta", headers=MINE).text and str(t["photo"]) in client.get("/api/photos", headers=MINE).text
    assert client.get(f"/api/photo/{t['photo']}", headers=MINE).json()["caption"] == f"{SECRET} caption"
    leaks = []
    for who, headers in (("alex", {}), ("alex", MINE), ("ed", {}), ("ed", MINE)):
        login(client, who, f"{who}-password")
        leaks += _sweep_reads(client, t, headers, f"{who}{' (their own library)' if headers else ''}")
    client.cookies.clear()
    leaks += _sweep_reads(client, t, {}, "a visitor")
    login(client, "vi", "vi-password")  # vi too, on the family's pages: those show the family's library alone
    leaks += [x for x in _sweep_reads(client, t, {}, "vi (the family's library)") if "serves the picture" not in x]  # (an image address names no library: their own photo is theirs anywhere)
    assert not leaks, f"{len(leaks)} answers name something of vi's library:\n" + "\n".join(leaks[:40])


# ---- changes -------------------------------------------------------------------------------------------------------

def _changes(t: dict) -> list:
    """(method, path, body) for every route that changes something by a photo's, folder's, tag's, face's, album's or
    saved search's number: with vi's numbers, and the family's where one could be tied to one of vi's."""
    p, gone, fo, tag, per, alb = t["photo"], t["trashed"], t["folder"], t["tag"], t["person"], t["album"]
    f = t["family"]
    rect = [10, 10, 40, 40]
    post = lambda path, body=None: ("POST", path, body if body is not None else {})  # noqa: E731
    return [
        post("/api/consistency/sync", {"ids": [p], "source": "db", "targets": ["sidecar"], "fields": ["rating", "caption"]}),
        post("/api/datehints", {"album": fo, "not_before": 1990, "not_after": None}),
        post("/api/duplicates/keep", {"sets": [{"keep": f["photo"], "drop": [p]}]}),
        post("/api/duplicates/keep", {"sets": [{"keep": p, "drop": [f["photo"]]}]}),
        post("/api/edit", {"ids": [p], "changes": {"rating": 1, "caption": "changed by someone else"}}),
        post("/api/edit", {"ids": [f["photo"]], "changes": {"add_tags": [tag]}}),
        post("/api/faces/batch", {"ops": [{"op": "remove", "image": p, "rect": rect}, {"op": "name", "image": p, "rect": rect, "tag": f["tag"]},
                                          {"op": "add", "image": f["photo"], "rect": rect, "tag": per}, {"op": "tagonly", "image": f["photo"], "tag": per}]}),
        post("/api/faces/detect", {"ids": [p]}),
        post("/api/faces/op", {"op": "remove", "image": p, "rect": rect}),
        post("/api/faces/op", {"op": "ignore", "image": p, "rect": rect}),
        post("/api/faces/op", {"op": "add", "image": f["photo"], "rect": rect, "tag": per}),
        post("/api/faces/person", {"name": "somebody", "parent": per}),
        post("/api/family/give", {"ids": [p], "mode": "move"}),
        post("/api/favorites", {"ids": [p], "on": True}),
        post("/api/filecheck/keep", {"ids": [p]}),
        post("/api/filecheck/repair", {"ids": [p]}),
        post("/api/folders", {"parent": fo, "name": "inside"}),
        post(f"/api/folders/{fo}/move", {"parent": f["folder"]}),
        post(f"/api/folders/{f['folder']}/move", {"parent": fo}),
        post(f"/api/folders/{fo}/properties", {"caption": "changed by someone else", "icon": p}),
        post(f"/api/folders/{f['folder']}/properties", {"icon": p}),
        post(f"/api/folders/{fo}/rename", {"name": "renamed"}),
        ("UPLOAD", f"/api/folders/{fo}/upload", None),
        post("/api/gpx/apply", {"token": "nosuchtoken", "ids": [p]}),
        post(f"/api/history/{t['entry']}/restore", {"kind": "undo"}),
        post("/api/location/landmark", {"id": p}),
        post(f"/api/metadata/{p}", {"changes": [{"group": "XMP-dc", "tag": "Title", "value": "changed by someone else"}]}),
        post(f"/api/metadata/{p}/reread"),
        post("/api/people/birth", {"tag": per, "year": 2000}),
        post("/api/people/groups/{group}", {"members": [per]}),
        post("/api/photos/adjust", {"id": p, "exposure": 0.2}),
        post("/api/photos/crop", {"id": p, "rect": [0, 0, 16, 16]}),
        post("/api/photos/delete", {"ids": [p, gone], "confirm": True}),
        post("/api/photos/move", {"ids": [p], "album": f["folder"]}),
        post("/api/photos/move", {"ids": [f["photo"]], "album": fo}),
        post("/api/photos/rename", {"id": p, "name": "renamed.jpg"}),
        post("/api/photos/rename-pattern", {"ids": [p], "pattern": "date"}),
        post("/api/photos/transform", {"ids": [p], "op": "right"}),
        post("/api/photos/trash", {"ids": [p]}),
        post("/api/quality/accept", {"photos": [p], "check": "nolocation", "on": True}),
        post("/api/quality/fit", {"photos": [p]}),
        post("/api/quality/ignore", {"photos": [p]}),
        post("/api/rotation/dismiss", {"photos": [p], "on": True}),
        post(f"/api/searches/{t['search']}", {"name": "renamed"}),
        post(f"/api/searches/{t['search']}", {"delete": True}),
        post("/api/suggestions/dismiss", {"kind": "jersey", "pairs": [[p, f["tag"]], [f["photo"], per]]}),
        post("/api/tags/op", {"op": "rename", "id": tag, "name": "renamed"}),
        post("/api/tags/op", {"op": "move", "id": tag, "parent": f["tag"]}),
        post("/api/tags/op", {"op": "move", "id": f["tag"], "parent": tag}),
        post("/api/tags/op", {"op": "add", "parent": tag, "name": "inside"}),
        post("/api/tags/op", {"op": "merge", "id": per, "into": f["tag"]}),
        post("/api/tags/op", {"op": "notperson", "id": per}),
        post("/api/tags/op", {"op": "icon", "id": f["tag"], "photo": p}),
        post("/api/tags/op", {"op": "delete", "id": tag}),
        post("/api/tags/recent", {"ids": [tag]}),
        post("/api/trash/empty", {"ids": [gone]}),
        post("/api/trash/restore", {"ids": [gone]}),
        post(f"/api/ualbums/{alb}", {"ids": [f["photo"]], "on": True}),
        post(f"/api/ualbums/{alb}", {"name": "renamed", "delete": True}),
        post("/api/ualbums/{mine}", {"ids": [p], "on": True}),
        ("FORM", "/api/zip", {"ids": str(p)}),
        ("FORM", "/api/zip/plan", {"ids": str(p)}),
        post(f"/api/roots/{FIRST['pix_roots']}", {"path": "/tmp"}),
        ("DELETE", f"/api/roots/{FIRST['pix_roots']}", None),
    ]


# routes that change something without naming a photo, folder, tag, face, album or saved search of a library (the
# server's settings and jobs, one's own account, a new import, which makes new rows), or whose numbers are an account's
# or the admin's list of libraries (tested where they are: test_personal_library.py)
_NAMES_NOTHING = (
    "/api/auth/", "POST /api/analysis/run", "POST /api/backup", "POST /api/consistency/scan", "POST /api/database/retry", "POST /api/filecheck/run",
    "POST /api/gpx/preview", "POST /api/import", "POST /api/import/", "POST /api/models/", "POST /api/neardups", "POST /api/quality/fix", "POST /api/roots", "POST /api/scan",
    "POST /api/searches", "POST /api/settings", "POST /api/tools", "POST /api/ualbums", "POST /share", "POST /api/people/groups", "POST /api/people/groups/order",
    "DELETE /api/people/groups/{group_id}", "POST /api/libraries/{owner}", "DELETE /api/libraries/{owner}", "POST /api/offers/",
)


def test_every_route_that_changes_something_is_swept(theirs):
    swept = set()
    for method, path, _body in _changes(theirs):
        template = re.sub(r"/(?:\d+|{\w+})(?=/|$)", "/{}", path)
        swept.add(("POST" if method in ("UPLOAD", "FORM") else method, template))
    missing = []
    for key in TABLE:
        method, path = key.split(" ", 1)
        if method == "GET":
            continue
        if any(key == n or (n.endswith("/") and n in key) for n in _NAMES_NOTHING):
            continue
        if (method, re.sub(r"/{\w+}(?=/|$)", "/{}", path)) not in swept:
            missing.append(key)
    assert not missing, "routes that change something and are neither swept with another library's numbers (_changes) nor listed as naming none (_NAMES_NOTHING):\n" + "\n".join(missing)


def _state(t: dict) -> dict:
    """Everything of vi's, and what of the family's could have been tied to it."""
    con = library()
    try:
        q = lambda sql, *a: [tuple(r) for r in con.execute(sql, a).fetchall()]  # noqa: E731
        mine = (t["photo"], t["trashed"])
        out = {
            "photos": q("SELECT * FROM pix_photos WHERE id IN (?, ?) ORDER BY id", *mine),
            "photo tags": q("SELECT photo_id, tag_id FROM pix_photo_tags WHERE photo_id IN (?, ?) OR tag_id IN (?, ?) ORDER BY 1, 2", *mine, t["tag"], t["person"]),
            "faces": q("SELECT * FROM pix_faces WHERE photo_id IN (?, ?) OR person_id IN (?, ?) ORDER BY id", *mine, t["tag"], t["person"]),
            "folders": q("SELECT * FROM pix_folders WHERE id >= ? ORDER BY id", FIRST["pix_folders"]),
            "tags": q("SELECT * FROM pix_tags WHERE id >= ? ORDER BY id", FIRST["pix_tags"]),
            "trash": q("SELECT photo_id FROM pix_trash WHERE photo_id IN (?, ?)", *mine),
            "album": q("SELECT id, name FROM pix_albums WHERE id = ?", t["album"]) + q("SELECT album_id, photo_id FROM pix_album_photos WHERE album_id = ? OR photo_id IN (?, ?) ORDER BY 1, 2", t["album"], *mine),
            "search": q("SELECT id, name, query FROM pix_saved_searches WHERE id = ?", t["search"]),
            "favorites": q("SELECT user_id, photo_id FROM pix_favorite_photos WHERE photo_id IN (?, ?)", *mine),
            "family photo's folder": q("SELECT folder_id FROM pix_photos WHERE id = ?", t["family"]["photo"]),
            "family folder": q("SELECT * FROM pix_folders WHERE id = ?", t["family"]["folder"]),
            "family tag": q("SELECT * FROM pix_tags WHERE id = ?", t["family"]["tag"]),
            "births": q("SELECT tag_id FROM pix_person_births WHERE tag_id IN (?, ?)", t["tag"], t["person"]),
            "group members": q("SELECT tag_id FROM pix_people_group_members WHERE tag_id IN (?, ?)", t["tag"], t["person"]),
            "date hints": q("SELECT album_id, not_before, not_after FROM pix_date_hints WHERE album_id >= ?", FIRST["pix_folders"]),
            "roots": q("SELECT id, path, owner_id FROM pix_roots ORDER BY id"),
            "rows": {table: q(f"SELECT count(*) FROM {table}")[0][0] for table in sorted(r[0] for r in q("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name LIKE 'pix\\_%'"))
                     if table not in ("pix_state", "pix_library_info", "pix_metadata_check")},
        }
    finally:
        con.close()
    path = t["path"]
    out["file"] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    side = Path(str(path) + ".xmp")
    out["sidecar"] = hashlib.sha256(side.read_bytes()).hexdigest() if side.is_file() else None
    out["files"] = sorted(str(x.relative_to(path.parents[1])) for x in path.parents[1].rglob("*") if x.is_file() and ".trash" not in x.parts)
    return out


def _send(client, lib, method: str, path: str, body, headers: dict):
    if method == "UPLOAD":
        return client.post(path, files=[("files", ("from-someone-else.jpg", _src(lib)[0].read_bytes(), "image/jpeg"))], headers=headers)
    if method == "FORM":
        return client.post(path, data=body, headers=headers)
    if method == "DELETE":
        return client.delete(path, headers=headers)
    return client.post(path, json=body, headers=headers)


def _settled(t: dict) -> dict:
    """The state once what vi did has landed (a sidecar written after the answer, the queues behind it empty)."""
    last = _state(t)
    for _ in range(40):
        time.sleep(0.4)
        now = _state(t)
        if now == last:
            return now
        last = now
    return last


def test_no_route_reaches_into_somebody_elses_library(client, theirs, lib):
    t = theirs
    login(client, "alex", "alex-password")
    group = client.post("/api/people/groups", json={"name": "A group of the family's"}).json()["id"]
    album = client.post("/api/ualbums", json={"name": "An album of the admin's", "ids": [t["family"]["photo"]]}).json()["id"]
    for who in ("alex", "ed"):  # their own libraries are there already (the first request for one starts it)
        login(client, who, f"{who}-password")
        assert client.get("/api/status", headers=MINE).json()["library"] == "mine"
    before = _settled(t)
    assert before["file"] and before["sidecar"] and before["trash"] == [(t["trashed"],)] and before["faces"] and len(before["tags"]) == 2
    reached = []
    for who, headers in (("alex", {}), ("alex", MINE), ("ed", {}), ("ed", MINE)):
        login(client, who, f"{who}-password")
        for method, path, body in _changes(t):
            path = path.replace("{group}", str(group)).replace("{mine}", str(album))
            r = _send(client, lib, method, path, body, headers)
            if r.status_code >= 500:
                reached.append(f"{who}{' (their own library)' if headers else ''}: {method} {path} {json.dumps(body)[:120]} -> {r.status_code} {r.text[:200]}")
                continue
            now = _state(t)
            if now != before:
                what = [k for k in before if now[k] != before[k]]
                detail = {k: v for k, v in now["rows"].items() if before["rows"][k] != v} if what == ["rows"] else {k: (before[k], now[k]) for k in what if k != "rows"}
                reached.append(f"{who}{' (their own library)' if headers else ''}: {method} {path} {json.dumps(body)[:120]} -> {r.status_code}: changed {what} {str(detail)[:400]}")
                before = now  # each route is judged by what it changed itself
    # the same requests from vi, in vi's library, do change it: what was refused above was not refused for its shape
    login(client, "vi", "vi-password")
    changed = 0
    for method, path, body in _changes(t):
        _send(client, lib, method, path.replace("{group}", str(group)).replace("{mine}", str(album)), body, MINE)
        now = _state(t)
        changed += now != before
        before = now
    login(client, "alex", "alex-password")
    client.post(f"/api/ualbums/{album}", json={"delete": True}); client.delete(f"/api/people/groups/{group}")
    assert changed >= 15, f"only {changed} of these requests changed vi's library when vi sent them: the sweep has gone stale"
    assert not reached, f"{len(reached)} requests changed something of vi's library, or tied something of the family's to it:\n" + "\n".join(reached[:40])


# ---- the assistant's tools (MCP) -----------------------------------------------------------------------------------

def _tool_calls(t: dict) -> list:
    """(tool, arguments): what reads, and what changes, by a number or a name of vi's."""
    p, tag, per, fo = t["photo"], t["tag"], t["person"], t["folder"]
    by_photo = ("get_photo", "view_photo", "inspect_file", "photo_file", "repair_video")
    listed = ("date_suggestions", "place_suggestions", "jersey_suggestions", "clothing_suggestions", "rotation_findings")
    return [
        ("library_overview", {}), ("search_photos", {"text": SECRET}), ("search_photos", {"tags": [f"{SECRET}-tag"]}), ("search_photos", {"people": [f"{SECRET}-person"]}),
        ("search_photos", {"similar_to": p}), ("search_photos", {"year": 2001, "limit": 200}), ("count_by", {"field": "tags"}), ("count_by", {"field": "people"}),
        ("count_by", {"field": "albums"}), ("list_people", {"query": SECRET}), ("list_people", {}), ("list_tags", {"query": SECRET}), ("list_tags", {"parent": f"{SECRET}-tag"}),
        ("list_albums", {"query": SECRET}), ("list_albums", {}), ("list_places", {}), ("list_app_albums", {}), ("find_duplicates", {}), ("consistency_report", {}),
        ("date_report", {"detail": True}), ("face_quality", {}),
        *[(name, {"photo_id": p}) for name in by_photo],
        *[(name, args) for name in listed for args in ({"photo_ids": [p]}, {})],
        ("edit_photos", {"photo_ids": [p], "caption": "changed by an assistant", "rating": 1}),
        ("consistency_sync", {"photo_ids": [p], "source": "db", "targets": ["sidecar"], "fields": ["caption"]}),
        ("rewrite_sidecars", {"photo_ids": [p]}),
        ("rename_folder", {"folder": str(fo), "new_name": "renamed"}), ("rename_folder", {"folder": "/2001", "new_name": "renamed"}),
        ("tag_op", {"op": "rename", "tag_id": tag, "name": "renamed"}), ("tag_op", {"op": "merge", "tag_id": per, "into": t["family"]["tag"]}), ("tag_op", {"op": "delete", "tag_id": tag}),
        ("set_date_precision", {"precision": "year", "ids": [p]}),
        ("set_date_hint", {"folder": str(fo), "not_before": 1990}), ("set_date_hint", {"folder": "/2001", "not_before": 1990}),
    ]


def test_no_tool_of_an_assistant_reads_or_changes_it(client, theirs):
    """The MCP endpoint works on the family's library whoever asks: an admin's assistant, and vi's own."""
    from iosuite_shared import mcp as shared_mcp
    t = theirs
    shared_mcp.set_for("iopix", True)
    try:
        bearer = {}
        for who in ("alex", "vi"):
            login(client, who, f"{who}-password")
            bearer[who] = "Bearer " + client.post("/api/auth/app-passwords", json={"label": "sweep"}).json()["password"]
        client.cookies.clear()
        before = _settled(t)
        told, known = [], set()
        for who in ("alex", "vi"):
            headers = {"content-type": "application/json", "accept": "application/json, text/event-stream", "authorization": bearer[who]}
            rpc = lambda method, params: client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=headers)  # noqa: E731
            listing = rpc("tools/list", {})
            assert listing.status_code == 200, listing.text[:300]
            known |= set(re.findall(r'"name":\s*"(\w+)"', listing.text))
            for name, args in _tool_calls(t):
                r = rpc("tools/call", {"name": name, "arguments": args})
                assert r.status_code == 200, (name, r.status_code, r.text[:300])
                said = r.text
                for sent in (x for v in args.values() for x in (v if isinstance(v, list) else [v])):  # an answer may repeat what it was asked
                    said = said.replace(str(sent), "")
                if (m := LEAK.search(said)):
                    told.append(f"{who}: {name} {json.dumps(args)[:100]} -> …{said[max(0, m.start() - 80):m.end() + 40]}…")
        called = {name for name, _args in _tool_calls(t)}
        assert called <= known, f"tools this sweep calls that the server no longer has: {sorted(called - known)}"
        # the ones not called name nothing of a library: the server's log and jobs, a scan or analysis of everything
        assert known - called <= {"diagnostics", "server_log", "job_queue", "consistency_scan", "run_analysis", "face_cleanup"}, \
            f"new tools: call them here with another library's numbers, or list them as naming none: {sorted(known - called)}"
        assert not told, f"{len(told)} tool answers name something of vi's library:\n" + "\n".join(told[:30])
        now = _state(t)
        assert now == before, {k: (before[k], now[k]) for k in before if now[k] != before[k] and k != "rows"} or {k: v for k, v in now["rows"].items() if before["rows"][k] != v}
    finally:
        shared_mcp.set_for("iopix", None)
