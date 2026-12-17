"""Every way ioPix changes faces, location, captions, date/time and tags leaves the library and the sidecar (and the
image file, when ioPix writes into files) saying the same thing: after each change the consistency check finds no
difference for that photo."""
import subprocess
import json
import time

import pytest

from iopix.library import db as libdb, writes
from iopix.faces import facemgr
from iopix.data import index
from iopix.photos import consistency, edits, history, tagmanager
from helpers import library, undo_edits


def _photo(lib, ext=(".jpg", ".jpeg")):
    """A photo of the scratch library whose sidecar is first made to say what the library says."""
    from iopix.photos import importer
    con = library(lib)
    try:
        rows = con.execute("SELECT id, name FROM Images WHERE status = 1 AND category = 1 ORDER BY id DESC").fetchall()
    finally:
        con.close()
    pid = next(i for i, n in rows if n.lower().endswith(ext))
    p = {"id": pid, "path": dict(writes.photo_paths([pid]))[pid]}
    edits.prepare(p["path"])
    importer.sidecars_from_db([pid])
    return p


def _diff(p):
    """The fields on which the library and the sidecar disagree for this photo (ioPix does not write into image files
    in these tests, so the file keeps what it had)."""
    r = consistency.compare([{**p, "name": ""}])[0]
    return {f: (v["db"], v["sidecar"]) for f, v in r["fields"].items()
            if v["db"] is not None and v["sidecar"] is not None and not consistency.same_value(f, v["db"], v["sidecar"])}


def _read(path, *tags):
    out = subprocess.run([edits.EXIFTOOL, "-j", "-n", *tags, path], capture_output=True, text=True).stdout
    return json.loads(out)[0]


@pytest.fixture
def pid_tag(lib):
    con = library(lib)
    try:
        person = con.execute("SELECT tagid FROM TagProperties WHERE property = 'person' AND value != '' LIMIT 1").fetchone()[0]
    finally:
        con.close()
    return person


def test_caption_title_rating_tags_date_location_round_trip(client, lib):
    p = _photo(lib)
    assert _diff(p) == {}, _diff(p)
    kw = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-roundtrip-kw"})["id"]
    index.build()
    was = client.get(f"/api/photo/{p['id']}").json()
    try:
        r = client.post("/api/edit", json={"ids": [p["id"]], "changes": {"caption": "Round trip ünïcode", "title": "A title", "rating": 4,
                                                                           "add_tags": [kw], "taken": "2011-02-03T04:05:06",
                                                                           "gps": {"lat": -33.8567844, "lon": 151.213108, "alt": -12.5}}})
        assert r.status_code == 200 and r.json()["edited"] == 1, r.text
        side = _read(p["path"] + ".xmp", "-XMP-exif:GPSAltitudeRef", "-GPSAltitude", "-GPSLatitude", "-DateTimeOriginal")
        assert side["GPSAltitudeRef"] == 1 and side["GPSAltitude"] == -12.5, "below sea level stays below sea level"
        assert abs(side["GPSLatitude"] + 33.8567844) < 1e-6
        assert _diff(p) == {}, _diff(p)
        # a time shift: from the latest value, twice in a row
        for _ in range(2):
            assert client.post("/api/edit", json={"ids": [p["id"]], "changes": {"shift": 3600}}).json()["edited"] == 1
        assert client.get(f"/api/photo/{p['id']}").json()["taken"].startswith("2011-02-03T06:05:06"), "two shifts add up"
        assert _diff(p) == {}, _diff(p)
        # a caption in another language survives an edit of the caption
        subprocess.run([edits.EXIFTOOL, "-q", "-overwrite_original", "-XMP-dc:Description-de-DE=Deutsch", p["path"] + ".xmp"])
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"caption": "New caption"}})
        out = subprocess.run([edits.EXIFTOOL, "-a", "-G1", "-XMP-dc:Description*", p["path"] + ".xmp"], capture_output=True, text=True).stdout
        assert "Deutsch" in out and "New caption" in out, out
        assert _diff(p) == {}, _diff(p)
        # every edit undone from the change log, newest first: the photo is as it was, still consistent
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"caption": "to be undone", "remove_tags": [kw]}})
        assert undo_edits(client, [p["id"]]) == 5
        d = client.get(f"/api/photo/{p['id']}").json()
        assert (d["caption"], d["title"], max(d["rating"], 0), d["lat"]) == (was["caption"], was["title"], max(was["rating"], 0), was["lat"]), d
        assert not any(t["id"] == kw for t in d["tags"]) and d["taken"] == was["taken"], d
        assert _diff(p) == {}, _diff(p)
    finally:
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"remove_tags": [kw], "gps": None}})
        tagmanager.apply({"op": "delete", "id": kw}, queue=False)


def test_faces_and_person_tags_round_trip(client, lib, pid_tag):
    p = _photo(lib)
    assert _diff(p) == {}, _diff(p)
    rect = [20, 20, 80, 80]
    assert client.post("/api/faces/op", json={"op": "add", "image": p["id"], "rect": rect, "tag": pid_tag}).status_code == 200
    facemgr.write_regions_many([p["id"]])  # what the background queue does
    assert _diff(p) == {}, _diff(p)
    # renamed person: the sidecar's region name and tag list follow, and the person's name in the library too
    con = library(lib)
    old = con.execute("SELECT name FROM Tags WHERE id = ?", (pid_tag,)).fetchone()[0]
    con.close()
    tagmanager.apply({"op": "rename", "id": pid_tag, "name": old + " Zz"}, queue=False)
    try:
        facemgr.write_regions_many([p["id"]])
        side = _read(p["path"] + ".xmp", "-RegionName", "-HierarchicalSubject")
        names = side.get("RegionName") if isinstance(side.get("RegionName"), list) else [side.get("RegionName")]
        assert old + " Zz" in names, side
        con = library(lib)
        assert con.execute("SELECT value FROM TagProperties WHERE tagid = ? AND property = 'person'", (pid_tag,)).fetchone()[0] == old + " Zz"
        con.close()
        assert _diff(p) == {}, _diff(p)
    finally:
        tagmanager.apply({"op": "rename", "id": pid_tag, "name": old}, queue=False)
        facemgr.apply({"op": "remove", "image": p["id"], "rect": rect})
    assert _diff(p) == {}, _diff(p)


def test_a_sync_or_an_old_sidecar_never_takes_a_person_off(client, lib, pid_tag):
    """The bug the audit found: a sidecar that lacks a person's tag (written before the tag list was kept with the
    regions) synced to the database, or put back from the change log, removed the person and their face box."""
    p = _photo(lib)
    assert _diff(p) == {}, _diff(p)
    rect = [30, 30, 90, 90]
    facemgr.apply({"op": "add", "image": p["id"], "rect": rect, "tag": pid_tag})
    try:
        # the stale sidecar: regions but no people in the tag list
        subprocess.run([edits.EXIFTOOL, "-q", "-overwrite_original", "-XMP-lr:HierarchicalSubject=",
                        "-XMP-microsoft:LastKeywordXMP=", "-XMP-mediapro:CatalogSets=", "-XMP-dc:Subject=", p["path"] + ".xmp"])
        # store a report row so sync finds the photo
        rec = consistency.compare([{**p, "name": "x"}])[0]
        from iopix.data import appdb
        c = appdb.connect()
        c.execute("INSERT OR REPLACE INTO pix_metadata_check (photo_id, stamp, data, mismatch, has_sidecar, file_xmp, checked_at) VALUES (?,?,?,?,?,?,?)",
                  (p["id"], "x", json.dumps(rec), len(rec["mismatch"]), 1, 0, int(time.time())))
        c.commit(); c.close()
        consistency.sync([p["id"]], "sidecar", ["db"], ["tags"])
        con = library(lib)
        assert con.execute("SELECT 1 FROM ImageTags WHERE imageid = ? AND tagid = ?", (p["id"], pid_tag)).fetchone(), "the person stays"
        assert con.execute("SELECT 1 FROM ImageTagProperties WHERE imageid = ? AND tagid = ? AND property = 'tagRegion'", (p["id"], pid_tag)).fetchone(), "and the face box"
        con.close()
        _ = con
    finally:
        facemgr.apply({"op": "remove", "image": p["id"], "rect": rect})
    _ = history


def test_batched_face_changes_log_their_own_rectangles(lib, pid_tag):
    p = _photo(lib)
    assert _diff(p) == {}, _diff(p)
    a, b = [10, 10, 40, 40], [100, 100, 40, 40]
    facemgr.apply_many([{"op": "detected", "image": p["id"], "rect": a}, {"op": "detected", "image": p["id"], "rect": b}])
    try:
        facemgr.apply_many([{"op": "ignore", "image": p["id"], "rect": a}, {"op": "ignore", "image": p["id"], "rect": b}])
        rows = [e for e in history.entries(photo_id=p["id"], limit=2)["entries"]]
        rects = sorted(tuple(e["details"]["rect"]) for e in rows)
        assert rects == sorted([tuple(a), tuple(b)]), rows
    finally:
        facemgr.apply_many([{"op": "remove", "image": p["id"], "rect": a}, {"op": "remove", "image": p["id"], "rect": b}])
    _ = libdb


def test_an_approximate_position_keeps_its_accuracy_everywhere(client, lib):
    """Only the town is known: the position carries how far off it may be, in the sidecar (GPSHPositioningError), in
    the library (ImagePositions.accuracy) and in what ioPix shows; an exact position afterwards drops it."""
    p = _photo(lib)
    try:
        r = client.post("/api/edit", json={"ids": [p["id"]], "changes": {"gps": {"lat": 40.3834, "lon": -80.0459, "alt": None, "accuracy": 2000}}})
        assert r.status_code == 200 and r.json()["edited"] == 1, r.text
        side = _read(p["path"] + ".xmp", "-XMP-exif:GPSHPositioningError", "-GPSAltitude")
        assert side["GPSHPositioningError"] == 2000 and "GPSAltitude" not in side, side
        for _ in range(40):
            d = client.get(f"/api/photo/{p['id']}").json()
            if d.get("extra", {}).get("gpsAccuracy"):
                break
            time.sleep(0.25)
        assert d["extra"]["gpsAccuracy"] == 2000, "shown as approximate"
        con = library(lib)
        assert con.execute("SELECT accuracy FROM ImagePositions WHERE imageid = ?", (p["id"],)).fetchone()[0] == 2000
        con.close()
        assert _diff(p) == {}, _diff(p)
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"gps": {"lat": 40.3834, "lon": -80.0459, "alt": 300}}})
        assert "GPSHPositioningError" not in _read(p["path"] + ".xmp", "-XMP-exif:GPSHPositioningError"), "an exact position is not approximate"
    finally:
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"gps": None}})


def test_a_file_iopix_writes_into_takes_its_new_fingerprint_at_once(client, lib):
    """With "Write metadata into image files" on, an edit changes the image file itself. Its row takes the file's new
    size and fingerprint with that edit, not at the scanner's next pass: an upload of the same file a moment later is
    a copy of a photo in the library."""
    import os
    from iopix.photos import scanner
    p = _photo(lib)

    def row():
        con = library(lib)
        try:
            return con.execute("SELECT uniqueHash, fileSize FROM Images WHERE id = ?", (p["id"],)).fetchone()
        finally:
            con.close()

    def on_disk():
        return scanner.unique_hash(p["path"], scanner.hash_version()), os.path.getsize(p["path"])

    was = client.get(f"/api/photo/{p['id']}").json()["caption"]
    assert client.post("/api/settings", json={"write_files": True}).status_code == 200
    try:
        r = client.post("/api/edit", json={"ids": [p["id"]], "changes": {"caption": "Written into the file itself, with a long enough text to change its size"}})
        assert r.status_code == 200 and r.json()["edited"] == 1, r.text
        assert "Written into the file itself" in _read(p["path"], "-XMP-dc:Description")["Description"], "the file was written into"
        assert tuple(row()) == on_disk(), "the row describes the file as it is now"
    finally:
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"caption": was}})
        client.post("/api/settings", json={"write_files": False})
    assert tuple(row()) == on_disk(), "and again after the caption was put back"
