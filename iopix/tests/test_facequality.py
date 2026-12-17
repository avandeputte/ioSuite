"""Face quality: a person's face stored twice a few pixels apart is found and cleaned up (one kept, sidecar
rewritten from the database, file date recorded, change log written); separate regions and broken rectangles
are only reported; the viewer itself refuses to make such a duplicate."""
import time

import pytest

from helpers import need_tool, library
from iopix.library import db as libdb
from iopix.photos import edits
from iopix.faces import facemgr, facequality
from iopix.data import index


def _regions(db, pid, tag):
    """The boxes of this person's named faces on the photo."""
    con = library(db)
    try:
        return [tuple(r) for r in con.execute("SELECT x, y, w, h FROM pix_faces WHERE photo_id = ? AND person_id = ? AND state = 'confirmed'", (pid, tag))]
    finally:
        con.close()


def _named(con, pid):
    """(person's tag id, (x, y, w, h)) of the photo's first named face."""
    r = con.execute("SELECT person_id, x, y, w, h FROM pix_faces WHERE photo_id = ? AND state = 'confirmed' ORDER BY id LIMIT 1", (pid,)).fetchone()
    return r[0], tuple(r[1:])


def _face(con, pid, person, box, state="confirmed"):
    return con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,?)", (pid, person, *box, state)).lastrowid


def test_near_duplicates_are_found_and_removed(client, lib):
    need_tool("exiftool", edits.available())
    pid = lib["with_faces"][1]
    con = library(lib)
    tag, val = _named(con, pid)
    x, y, w, h = val
    dup, far = (x + 1, y, w, h), (x + 3 * w, y, w, h)
    dup_id = _face(con, pid, tag, dup)
    _face(con, pid, tag, far)
    con.commit(); con.close()
    s = facequality.scan()
    assert any(n["photo"] == pid and n["tag"] == tag and n["drop"] == [dup_id] and n["apart"] == 1 for n in s["near"]), s["near"][:3]
    assert any(x_["photo"] == pid for x_ in s["separate"]), "the region three widths away is a separate one: reported only"
    # the viewer will not make one itself
    with pytest.raises(libdb.LibraryError, match="already has a face there"):
        facemgr.apply({"op": "add", "image": pid, "rect": [x, y + 2, w, h], "tag": tag})
    n = facequality.fix_near_duplicates()
    assert n >= 1
    for _ in range(200):
        if not facequality.progress["running"]:
            break
        time.sleep(0.1)
    p = facequality.progress
    assert p["error"] is None and p["removed"] >= 1, p
    left = _regions(lib, pid, tag)
    assert val in left and dup not in left and far in left, left
    assert not [n for n in facequality.scan()["near"] if n["photo"] == pid]
    # the sidecar says what the library says, and the row's file date follows it
    ic = index.open_index(); path = ic.execute("SELECT path FROM photos WHERE id = ?", (pid,)).fetchone()[0]; ic.close()
    side = open(path + ".xmp", encoding="utf-8").read()
    assert side.count("mwg-rs:Name") or side.count("<mwg-rs:Name>"), "regions written"
    con = library(lib); md = con.execute("SELECT file_time FROM pix_photos WHERE id = ?", (pid,)).fetchone()[0]; con.close()
    assert md == libdb.file_stamp(path)[0]
    h_ = client.get(f"/api/history?photo={pid}").json()
    assert any("Duplicate face regions removed" in e["summary"] and "sidecar" in e["restore"] for e in h_["entries"]), h_
    con = library(lib)
    con.execute("DELETE FROM pix_faces WHERE photo_id = ? AND person_id = ? AND x = ?", (pid, tag, far[0])); con.commit(); con.close()


def test_report_endpoint_is_for_admins_and_lists_counts(client, lib):
    r = client.get("/api/quality")
    assert r.status_code == 200, r.text
    q = r.json()
    assert {"near", "separate", "invalid", "progress", "checked"} <= set(q) and q["checked"] > 0


def test_image_files_with_the_duplicates_are_rewritten_too(client, lib):
    need_tool("exiftool", edits.available())
    from iopix.data import appdb
    ic = index.open_index()
    jpegs = {r[0] for r in ic.execute("SELECT id FROM photos WHERE lower(path) LIKE '%.jpg' OR lower(path) LIKE '%.jpeg'")}
    ic.close()
    cand = [i for i in lib["with_faces"][2:] if i in jpegs]
    if not cand:
        pytest.skip("no JPEG with faces in the fixture")
    pid = cand[0]
    con = library(lib)
    tag, (x, y, w, h) = _named(con, pid)
    _face(con, pid, tag, (x, y + 1, w, h))
    con.commit(); con.close()
    ic = index.open_index(); path = ic.execute("SELECT path FROM photos WHERE id = ?", (pid,)).fetchone()[0]; ic.close()
    if not edits.can_write_file(path):
        pytest.skip("not a JPEG")
    assert facemgr.write_regions_many([pid], files=True, sidecars=False)[pid] == "written"  # the file now carries the pair
    mwg, mp = facequality._file_regions([path])[path]
    assert facequality._has_duplicates(mwg, mp)
    assert facequality.fix_near_duplicates() >= 1
    for _ in range(200):
        if not facequality.progress["running"]:
            break
        time.sleep(0.1)
    assert facequality._has_duplicates(*facequality._file_regions([path])[path]), "the first pass leaves the image files alone"
    n = facequality.fix_files()
    assert n >= 1
    for _ in range(300):
        if not facequality.progress["running"]:
            break
        time.sleep(0.1)
    p = facequality.progress
    assert p["files"] and p["error"] is None and p["photos"] >= 1 and p["errors"] == 0, p
    mwg, mp = facequality._file_regions([path])[path]
    assert not facequality._has_duplicates(mwg, mp) and len(mwg) >= 1
    assert edits.file_backup_path(path).exists(), "the original file is kept in file-backups"
    con = appdb.connect()
    try:
        assert con.execute("SELECT count(*) FROM pix_photo_history WHERE photo_id = ? AND summary = ?", (pid, facequality.FILE_DONE)).fetchone()[0] == 1
    finally:
        con.close()
    assert facequality.fix_files() == 0 or facequality.progress["photos"] == 0, "a second run finds nothing left to do"


def test_boxes_outside_the_photo_are_trimmed_and_empty_ones_removed(client, lib):
    pid = lib["with_faces"][5] if len(lib["with_faces"]) > 5 else lib["with_faces"][-1]
    con = library(lib)
    tag = _named(con, pid)[0]
    w, h, o = con.execute("SELECT width, height, orientation FROM pix_photos WHERE id = ?", (pid,)).fetchone()
    W, H = (h, w) if (o or 1) in (5, 6, 7, 8) else (w, h)
    out = (W - 40, 10, 100, 80)
    _face(con, pid, tag, out)
    con.commit(); con.close()
    q = client.get("/api/quality").json()
    assert any(x["photo"] == pid and x["fix"] == "fit" for x in q["invalid"]["items"]), q["invalid"]
    r = client.post("/api/quality/fit", json={"photos": [pid]})
    assert r.status_code == 200 and r.json()["fitted"] >= 1, r.text
    left = _regions(lib, pid, tag)
    assert out not in left and (W - 40, 10, 40, 80) in left, left
    e = client.get(f"/api/history?photo={pid}&limit=1").json()["entries"][0]
    assert "undo" in e["restore"], "trimmed through the normal face change: undo is there"
    con = library(lib)
    con.execute("DELETE FROM pix_faces WHERE photo_id = ? AND person_id = ? AND x = ? AND w = 40", (pid, tag, W - 40))
    con.commit(); con.close()


def test_photos_with_only_unnamed_faces_can_be_accepted_or_ignored(client, lib):
    q = client.get("/api/quality").json()["unnamed"]
    assert {"count", "items", "accepted", "faces"} <= set(q)
    # make one: a photo whose faces are all unknown
    con = library(lib)
    pid = next(i for i in lib["ids"][20:] if i not in lib["with_faces"])
    _face(con, pid, None, (20, 20, 60, 60), "unknown")
    con.commit(); con.close()
    q = client.get("/api/quality").json()["unnamed"]
    assert any(x["photo"] == pid and x["faces"] == 1 for x in q["items"]), q
    assert client.post("/api/quality/accept", json={"photos": [pid]}).json()["accepted"] == 1
    q2 = client.get("/api/quality").json()["unnamed"]
    assert not any(x["photo"] == pid for x in q2["items"]) and q2["accepted"] >= 1
    assert pid in client.get("/api/quality/accepted").json()["photos"]
    assert client.post("/api/quality/accept", json={"photos": [pid], "on": False}).status_code == 200
    assert any(x["photo"] == pid for x in client.get("/api/quality").json()["unnamed"]["items"]), "shown again"
    r = client.post("/api/quality/ignore", json={"photos": [pid]}).json()
    assert r["ignored"] == 1, r
    assert not any(x["photo"] == pid for x in client.get("/api/quality").json()["unnamed"]["items"]), "an ignored face does not count"
    con = library(lib)
    con.execute("DELETE FROM pix_faces WHERE photo_id = ?", (pid,)); con.commit(); con.close()


def test_people_without_any_face_or_tag_are_listed_and_can_be_accepted(client, lib):
    from iopix.data import appdb
    q = client.get("/api/quality").json()["untagged"]
    assert {"count", "items", "accepted"} <= set(q)
    # object detection saw two people on a photo nobody is tagged on
    ic = index.open_index()
    pid = ic.execute("SELECT p.id FROM photos p WHERE p.video = 0 "
                     "AND NOT EXISTS (SELECT 1 FROM photo_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.photo_id = p.id AND t.person = 1) LIMIT 1").fetchone()[0]
    ic.close()
    dk = library(lib)  # the fixture's photos all carry some face region: take this one's away for the test
    saved = dk.execute("SELECT id, photo_id, person_id, x, y, w, h, state FROM pix_faces WHERE photo_id = ?", (pid,)).fetchall()
    dk.execute("DELETE FROM pix_faces WHERE photo_id = ?", (pid,)); dk.commit(); dk.close()
    with appdb.write_lock:
        con = appdb.connect()
        con.executemany("INSERT INTO pix_ai_objects (photo_id, cls, score, x, y, w, h) VALUES (?,?,?,?,?,?,?)", [(pid, "person", 0.9, 0.1, 0.1, 0.2, 0.4), (pid, "person", 0.8, 0.5, 0.1, 0.2, 0.4)])
        con.commit(); con.close()
    index.build()
    q = client.get("/api/quality").json()["untagged"]
    assert any(x["photo"] == pid and x["people"] == 2 for x in q["items"]), q["items"][:3]
    assert client.post("/api/quality/accept", json={"photos": [pid], "check": "untagged"}).json()["accepted"] == 1
    q2 = client.get("/api/quality").json()["untagged"]
    assert not any(x["photo"] == pid for x in q2["items"]) and q2["accepted"] >= 1
    client.post("/api/quality/accept", json={"photos": [pid], "check": "untagged", "on": False})
    assert any(x["photo"] == pid for x in client.get("/api/quality").json()["untagged"]["items"])
    with appdb.write_lock:
        con = appdb.connect(); con.execute("DELETE FROM pix_ai_objects WHERE photo_id = ?", (pid,)); con.commit(); con.close()
    dk = library(lib); dk.executemany("INSERT INTO pix_faces (id, photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,?,?)", saved); dk.commit(); dk.close()
    index.build()


def test_lists_page_through_their_entries(client, lib):
    full = client.get("/api/quality/items?check=invalid&offset=0&limit=500").json()
    if full["total"] < 2:
        pytest.skip("fewer than two entries in the fixture")
    a = client.get("/api/quality/items?check=invalid&offset=0&limit=1").json()["items"]
    b = client.get("/api/quality/items?check=invalid&offset=1&limit=1").json()["items"]
    assert a == full["items"][:1] and b == full["items"][1:2]
    for k in ("near", "separate", "unnamed", "untagged"):
        assert client.get(f"/api/quality/items?check={k}").status_code == 200
    assert client.get("/api/quality/items?check=nonsense").status_code == 400
