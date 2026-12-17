"""The file scanner: a file's fingerprint, full rows for uploads, and the scan of the library's folders finding new,
changed and vanished files and folders, with the guard against an unmounted disk."""
import shutil
import subprocess
from pathlib import Path

import pytest

from iopix.photos import edits, scanner
from iopix.data import index
from helpers import library


def _db(lib):
    return library(lib)


def _path(lib, rel, name):
    return Path(lib["root"]) / rel.strip("/") / name


def _photo_with(lib, where: str):
    """(id, path, album id) of a JPEG in the library whose file is unchanged since it was taken in (same size)."""
    con = _db(lib)
    try:
        for iid, rel, name, size, album in con.execute(
                "SELECT i.id, a.path, i.name, i.file_size, i.folder_id FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id "
                f"WHERE i.status = 1 AND i.category = 1 AND (i.name LIKE '%.jpg' OR i.name LIKE '%.JPG' OR i.name LIKE '%.jpeg') AND {where} ORDER BY i.id"):
            p = _path(lib, rel, name)
            if p.exists() and p.stat().st_size == size:
                return iid, p, album
    finally:
        con.close()
    pytest.skip("no suitable photo in the fixture")


def _forget(lib, ids, files=()):
    con = _db(lib)
    for t in ("pix_photo_camera", "pix_photo_positions", "pix_photo_credits", "pix_photo_tags", "pix_faces", "pix_photo_video", "pix_photo_properties"):
        con.executemany(f"DELETE FROM {t} WHERE photo_id = ?", [(i,) for i in ids])
    con.executemany("DELETE FROM pix_photos WHERE id = ?", [(i,) for i in ids])
    con.commit(); con.close()
    for f in files:
        Path(f).unlink(missing_ok=True); Path(str(f) + ".xmp").unlink(missing_ok=True)
    index.build()


def test_the_fingerprint_reads_the_start_of_a_file_and_five_blocks_of_the_rest(tmp_path):
    """The first 100 kB and five 25 kB blocks spread over what follows, so a large video is fingerprinted without
    being read through."""
    import hashlib
    import random
    data = random.Random(7).randbytes(1_000_000)
    f = tmp_path / "big.bin"
    f.write_bytes(data)
    head, block = 100 * 1024, 25 * 1024
    step = (len(data) - head - block) // 5 + 1
    want = hashlib.md5(data[:head])
    for k in range(1, 6):
        at = min(step * k + head, len(data) - block)
        want.update(data[at:at + block])
    assert scanner.fingerprint(str(f)) == want.hexdigest()
    small = tmp_path / "small.bin"
    small.write_bytes(data[:5000])
    assert scanner.fingerprint(str(small)) == hashlib.md5(data[:5000]).hexdigest(), "a small file is read whole"
    changed = bytearray(data); changed[head + step + 10] ^= 1
    f.write_bytes(bytes(changed))
    assert scanner.fingerprint(str(f)) != want.hexdigest(), "a byte inside a block changes it"
    assert scanner.fingerprint(str(tmp_path / "missing.bin")) is None


def test_an_upload_gets_every_row_a_scanned_photo_has(client, lib, tmp_path):
    src_id, src, album = _photo_with(lib, "i.id IN (SELECT photo_id FROM pix_photo_camera WHERE make IS NOT NULL) AND i.id IN (SELECT photo_id FROM pix_photo_positions)")
    con = _db(lib)
    meta = con.execute("SELECT make, model, lens, aperture, focal_length, exposure_time, sensitivity FROM pix_photo_camera WHERE photo_id = ?", (src_id,)).fetchone()
    pos = con.execute("SELECT latitude, longitude FROM pix_photo_positions WHERE photo_id = ?", (src_id,)).fetchone()
    info = con.execute("SELECT width, height, orientation, taken_at FROM pix_photos WHERE id = ?", (src_id,)).fetchone()
    con.close()
    # a different file (its comment changed), so it is scanned rather than copied from its twin
    probe = tmp_path / "zz-scan-probe.jpg"
    shutil.copy(src, probe)
    subprocess.run([*edits.exiftool_cmd(), "-q", "-overwrite_original", "-Comment=scanner probe", str(probe)], check=True)
    folders = client.get("/api/folders").json()["folders"]
    f = next(x for x in folders if x["id"] == album)
    r = client.post(f"/api/folders/{album}/upload", files=[("files", ("zz-scan-probe.jpg", probe.read_bytes(), "image/jpeg"))])
    assert r.status_code == 200, r.text
    nid = r.json()["added"][0]["id"]
    dest = _path(lib, f["rel"], r.json()["added"][0]["name"])
    try:
        con = _db(lib)
        img = con.execute("SELECT fingerprint, file_size, file_time FROM pix_photos WHERE id = ?", (nid,)).fetchone()
        assert img[0] == scanner.fingerprint(str(dest)) and img[1] == dest.stat().st_size and img[2], "the fingerprint, size and time"
        m2 = con.execute("SELECT make, model, lens, aperture, focal_length, exposure_time, sensitivity FROM pix_photo_camera WHERE photo_id = ?", (nid,)).fetchone()
        assert m2[:3] == meta[:3] and abs(m2[3] - meta[3]) < 0.01 and abs(m2[4] - meta[4]) < 0.01 and m2[6] == meta[6], (m2, meta)
        p2 = con.execute("SELECT latitude, longitude FROM pix_photo_positions WHERE photo_id = ?", (nid,)).fetchone()
        assert p2 and abs(p2[0] - pos[0]) < 1e-5 and abs(p2[1] - pos[1]) < 1e-5
        i2 = con.execute("SELECT width, height, orientation, taken_at, format FROM pix_photos WHERE id = ?", (nid,)).fetchone()
        assert i2[:3] == info[:3] and i2[3][:19] == info[3][:19] and i2[4] == "JPG"
        con.close()
        # the identical file: attributes copied from the photo it duplicates
        r = client.post(f"/api/folders/{album}/upload", files=[("files", ("zz-scan-twin.jpg", src.read_bytes(), "image/jpeg"))])
        tid = r.json()["added"][0]["id"]
        con = _db(lib)
        tags = lambda i: sorted(t for (t,) in con.execute("SELECT tag_id FROM pix_photo_tags WHERE photo_id = ?", (i,)))
        same = con.execute("SELECT id, folder_id, status, name FROM pix_photos WHERE fingerprint = (SELECT fingerprint FROM pix_photos WHERE id = ?)", (src_id,)).fetchall()
        assert tags(tid) == tags(src_id), f"a copy of a known file keeps its tags and faces (rows with its fingerprint: {same})"
        con.close()
        _forget(lib, [tid], [_path(lib, f["rel"], "zz-scan-twin.jpg")])
    finally:
        _forget(lib, [nid], [dest])


def test_scan_finds_new_changed_and_vanished_files(client, lib, tmp_path):
    src_id, src, album = _photo_with(lib, "1")
    root = Path(lib["root"])
    newdir = root / "zz-scan-new" / "sub"
    newdir.mkdir(parents=True)
    added = newdir / "found.jpg"
    shutil.copy(src, added)
    subprocess.run([*edits.exiftool_cmd(), "-q", "-overwrite_original", "-Comment=found by the scanner", str(added)], check=True)
    assert client.post("/api/settings", json={"scan_interval": 5}).status_code == 200
    assert client.get("/api/scan").json()["interval"] == 5
    try:
        s = scanner.scan()
        assert s["error"] is None and s["added"] == 1 and s["folders"] >= 2, s  # and the root folder row, when the library had none
        con = _db(lib)
        rels = {r[0]: r[1] for r in con.execute("SELECT path, id FROM pix_folders WHERE path LIKE '/zz-scan-new%'")}
        assert set(rels) == {"/zz-scan-new", "/zz-scan-new/sub"}
        row = con.execute("SELECT id, fingerprint, file_time FROM pix_photos WHERE folder_id = ? AND name = 'found.jpg' AND status = 1", (rels["/zz-scan-new/sub"],)).fetchone()
        assert row and row[1] and row[2]
        nid = row[0]
        assert con.execute("SELECT width FROM pix_photos WHERE id = ?", (nid,)).fetchone()[0] > 0
        con.close()
        assert scanner.scan()["added"] == 0, "a second pass finds nothing new"
        # changed on disk: the modified-file scan updates size, hash and time, nothing else
        subprocess.run([*edits.exiftool_cmd(), "-q", "-overwrite_original", "-Comment=changed again, a little longer", str(added)], check=True)
        import os, time
        os.utime(added, (time.time() + 5, time.time() + 5))
        s = scanner.scan()
        assert s["modified"] == 1, s
        con = _db(lib)
        assert con.execute("SELECT file_size FROM pix_photos WHERE id = ?", (nid,)).fetchone()[0] == added.stat().st_size
        con.close()
        # gone from disk: status 3 and out of its folder; the folder, still on disk, keeps its row
        added.unlink()
        s = scanner.scan()
        assert s["removed"] == 1, s
        con = _db(lib)
        assert con.execute("SELECT status, folder_id FROM pix_photos WHERE id = ?", (nid,)).fetchone() == (3, None)
        assert con.execute("SELECT count(*) FROM pix_folders WHERE path LIKE '/zz-scan-new%'").fetchone()[0] == 2
        total = con.execute("SELECT count(*) FROM pix_folders").fetchone()[0]
        con.close()
        # a folder removed on disk does not stay behind as an empty one: its row goes, and its parent's stays
        newdir.rmdir()
        s = scanner.scan()
        con = _db(lib)
        assert [r[0] for r in con.execute("SELECT path FROM pix_folders WHERE path LIKE '/zz-scan-new%'")] == ["/zz-scan-new"]
        con.close()
        assert s["folders"] == total - 1, s
        shutil.rmtree(root / "zz-scan-new")
        scanner.scan()
        con = _db(lib)
        assert con.execute("SELECT count(*) FROM pix_folders WHERE path LIKE '/zz-scan-new%'").fetchone()[0] == 0
        con.close()
    finally:
        client.post("/api/settings", json={"scan_interval": 15})
        shutil.rmtree(root / "zz-scan-new", ignore_errors=True)
        con = _db(lib)
        ids = [r[0] for r in con.execute("SELECT id FROM pix_photos WHERE name = 'found.jpg'")]
        con.execute("DELETE FROM pix_folders WHERE path LIKE '/zz-scan-new%'"); con.commit(); con.close()
        _forget(lib, ids)


def test_an_empty_or_missing_root_is_left_alone(lib, monkeypatch, tmp_path):
    from iopix.library import db as libdb
    empty = tmp_path / "unmounted"
    empty.mkdir()
    con = library()
    try:
        roots = libdb.root_paths(con)
    finally:
        con.close()
    con = library(lib)
    present = con.execute("SELECT count(*) FROM pix_photos WHERE status = 1").fetchone()[0]
    con.close()
    monkeypatch.setattr(libdb, "root_paths", lambda con: {k: str(empty) for k in roots})
    s = scanner.scan()
    assert s["removed"] == 0 and any("unmounted" in x or "left alone" in x for x in s["skipped"]), s
    con = library(lib)
    assert present and con.execute("SELECT count(*) FROM pix_photos WHERE status = 1").fetchone()[0] == present, "nothing was marked removed"
    con.close()


def test_regions_are_read_in_the_file_s_own_pixel_grid():
    """MWG regions, then MP regions for names MWG lacks (name-only ones too); the whole frame and non-faces left out;
    a list without its size placed on the file's size; "/" in a name becomes a backslash."""
    from iopix.photos import scanner
    d = {"ImageWidth": 1000, "ImageHeight": 500,
         "RegionInfo": {"RegionList": [
             {"Name": "Ann", "Type": "Face", "Area": {"X": 0.5, "Y": 0.5, "W": 0.1, "H": 0.2}},
             {"Name": "Frame", "Type": "Face", "Area": {"X": 0.5, "Y": 0.5, "W": 1, "H": 1}},
             {"Name": "Pet", "Type": "Pet", "Area": {"X": 0.2, "Y": 0.2, "W": 0.1, "H": 0.1}},
             {"Name": "A/B", "Area": {"X": 0.25, "Y": 0.5, "W": 0.1, "H": 0.2}}]},
         "RegionInfoMP": {"Regions": [{"PersonDisplayName": "Ann", "Rectangle": "0.1, 0.1, 0.1, 0.1"},
                                      {"PersonDisplayName": "Bob", "Rectangle": "0.1, 0.2, 0.2, 0.4"},
                                      {"PersonDisplayName": "Cid"}]}}
    got = {n: (r, wh) for n, r, wh in scanner._regions(d)}
    assert got["Ann"] == ((450, 200, 100, 100), (1000, 500)), "placed on the file's size when AppliedToDimensions is missing"
    assert "Frame" not in got and "Pet" not in got
    assert "A\\B" in got
    assert got["Bob"] == ((100, 100, 200, 200), (1000, 500)) and got["Cid"] == (None, None), "MP regions, a name-only one too"


def test_apple_regions_on_the_sensor_grid_land_on_the_face():
    """An iPhone file stored upright (4284x5712, orientation 1) whose face regions Apple measured on the sensor's
    landscape grid (AppliedToDimensions 5712x4284): the face is turned onto the file's grid, not read as fractions
    of the upright picture (which put IMG_7479's face on the chest). The same region in a file stored on the
    sensor grid with orientation 6 gives the same upright box; Apple's roll angle of 90 turns it the other way."""
    from iopix.photos import scanner
    region = {"Name": "P", "Type": "Face", "Area": {"X": 0.2779, "Y": 0.5726, "W": 0.0944, "H": 0.1251}}
    info = {"AppliedToDimensions": {"W": 5712, "H": 4284, "Unit": "pixel"}, "RegionList": [region]}
    upright = {"ImageSize": "4284 5712", "Orientation": 1, "RegionInfo": info}
    [(name, rect, wh)] = scanner._regions(upright)
    assert (rect, wh) == ((1563, 1318, 536, 539), (4284, 5712))
    assert scanner._upright(rect, wh, 1) == (1563, 1318, 536, 539)
    sensor = {"ImageSize": "5712 4284", "Orientation": 6, "RegionInfo": info}
    [(name, rect, wh)] = scanner._regions(sensor)
    assert scanner._upright(rect, wh, 6) == (1563, 1318, 536, 539), "a file on the sensor grid is read as before"
    turned = dict(region, Extensions={"XMP-apple-fi:AngleInfoRoll": 92})
    [(name, rect, wh)] = scanner._regions(dict(upright, RegionInfo=dict(info, RegionList=[turned])))
    assert rect == (round((0.5726 - 0.1251 / 2) * 4284), round((1 - 0.2779 - 0.0944 / 2) * 5712), 536, 539)
    export = {"ImageSize": "1536 2048", "Orientation": 1, "RegionInfo": dict(info, AppliedToDimensions={"W": 4032, "H": 3024})}
    [(name, rect, wh)] = scanner._regions(export)
    assert wh == (1536, 2048) and rect == (560, 472, 192, 193), "a smaller export of the photo: scaled to the file"


def test_faces_from_a_file_use_its_own_keyword_and_unnamed_faces_assign_no_tag(lib):
    """A face named "Zz Kw Person" on a photo that has the keyword People/Zz Fam/Zz Kw Person: that keyword becomes the
    person (one tag, not two); an unnamed face is a face with no person, and puts no tag on the photo."""
    from iopix.library import writes
    from iopix.photos import scanner
    d = {"ImageWidth": 1000, "ImageHeight": 500, "HierarchicalSubject": ["People|Zz Fam|Zz Kw Person"],
         "RegionInfo": {"AppliedToDimensions": {"W": 1000, "H": 500}, "RegionList": [
             {"Name": "Zz Kw Person", "Type": "Face", "Area": {"X": 0.5, "Y": 0.5, "W": 0.1, "H": 0.2}},
             {"Type": "Face", "Area": {"X": 0.2, "Y": 0.5, "W": 0.1, "H": 0.2}}]}}
    dk = library(lib)
    album = dk.execute("SELECT folder_id FROM pix_photos WHERE status = 1 LIMIT 1").fetchone()[0]
    iid = dk.execute("INSERT INTO pix_photos (folder_id, name, status, category) VALUES (?, 'zz-scan-probe.jpg', 1, 1)", (album,)).lastrowid
    dk.commit(); dk.close()
    probe = Path(lib["root"]) / "zz-scan-probe.jpg"
    from PIL import Image as _I
    _I.new("RGB", (1000, 500)).save(probe)
    try:
        rows = scanner.rows_for(str(probe), d, 1)
        with writes.write_transaction() as con:
            scanner.write_rows(con, iid, rows, scanner.Tags(con), full=True)
        dk = library(lib)
        tags = {r[1]: r[0] for r in dk.execute("SELECT id, name FROM pix_tags WHERE name = 'Zz Kw Person'")}
        assert len(dk.execute("SELECT id FROM pix_tags WHERE name = 'Zz Kw Person'").fetchall()) == 1, "one tag, not two"
        tid = tags["Zz Kw Person"]
        assert dk.execute("SELECT person FROM pix_tags WHERE id = ?", (tid,)).fetchone()[0] == 1
        faces = sorted(dk.execute("SELECT person_id, state, x, y, w, h FROM pix_faces WHERE photo_id = ?", (iid,)).fetchall(), key=lambda r: r[2])
        assert [tuple(r) for r in faces] == [(None, "unknown", 150, 200, 100, 100), (tid, "confirmed", 450, 200, 100, 100)], faces
        on_photo = {t for (t,) in dk.execute("SELECT tag_id FROM pix_photo_tags WHERE photo_id = ?", (iid,))}
        assert on_photo == {tid}, "the person, and no tag for the unnamed face"
        dk.close()
    finally:
        probe.unlink(missing_ok=True)
        dk = library(lib)
        for t in ("pix_photo_tags", "pix_faces", "pix_photo_camera", "pix_photo_positions", "pix_photo_credits"):
            dk.execute(f"DELETE FROM {t} WHERE photo_id = ?", (iid,))
        dk.execute("DELETE FROM pix_photos WHERE id = ?", (iid,))
        ids = [t for (t,) in dk.execute("SELECT id FROM pix_tags WHERE name IN ('Zz Kw Person', 'Zz Fam')")]
        dk.executemany("DELETE FROM pix_tags WHERE id = ?", [(t,) for t in sorted(ids, reverse=True)])
        dk.commit(); dk.close()


def test_a_file_of_an_unknown_kind_is_not_reported_gone(lib, tmp_path):
    """A library can hold formats ioPix does not read: a .crw row stays as it is, and a present file whose name
    the listing spells in NFD is not "gone" either: its row takes the folder's spelling (so its path is the file's)
    and the file is not added a second time."""
    from iopix.photos import scanner
    import unicodedata
    con = library(lib)
    pid, name, album = con.execute("SELECT i.id, i.name, i.folder_id FROM pix_photos i WHERE i.status = 1 LIMIT 1").fetchone()
    rel = con.execute("SELECT path FROM pix_folders WHERE id = ?", (album,)).fetchone()[0]
    con.close()
    folder = Path(lib["root"]) / rel.strip("/")
    src = folder / name
    crw = folder / "old.crw"; shutil.copy2(src, crw)
    nfd = folder / unicodedata.normalize("NFD", "café.jpg"); shutil.copy2(src, nfd)
    con = library(lib)
    con.execute("INSERT INTO pix_photos (folder_id, name, status, category, file_time, file_size, fingerprint) VALUES (?, 'old.crw', 1, 1, 1577836800000, 1, 'x')", (album,))
    con.execute("INSERT INTO pix_photos (folder_id, name, status, category, file_time, file_size, fingerprint) VALUES (?, ?, 1, 1, 1577836800000, 1, 'y')", (album, unicodedata.normalize("NFC", "café.jpg")))
    con.commit(); con.close()
    try:
        scanner.scan()
        con = library(lib)
        both = (unicodedata.normalize("NFC", "café.jpg"), unicodedata.normalize("NFD", "café.jpg"))
        rows = {r[0]: r[1] for r in con.execute("SELECT name, status FROM pix_photos WHERE folder_id = ? AND name IN ('old.crw', ?, ?)", (album, *both))}
        con.close()
        assert rows == {"old.crw": 1, both[1]: 1}, rows
    finally:
        crw.unlink(missing_ok=True); nfd.unlink(missing_ok=True)
        con = library(lib); con.execute("DELETE FROM pix_photos WHERE name IN ('old.crw', ?, ?)", (unicodedata.normalize("NFC", "café.jpg"), unicodedata.normalize("NFD", "café.jpg"))); con.commit(); con.close()


def test_a_stale_twin_whose_file_another_row_holds_is_removed(lib):
    """Two rows for one file, "café.jpg" spelled both ways, the folder holding the decomposed one (what an older
    scanner left behind): the row whose spelling is not on disk goes, as a vanished file's does; the other stays."""
    import unicodedata
    con = library(lib)
    pid, name, album = con.execute("SELECT i.id, i.name, i.folder_id FROM pix_photos i WHERE i.status = 1 LIMIT 1").fetchone()
    rel = con.execute("SELECT path FROM pix_folders WHERE id = ?", (album,)).fetchone()[0]
    nfc, nfd = unicodedata.normalize("NFC", "twin-é.jpg"), unicodedata.normalize("NFD", "twin-é.jpg")
    folder = Path(lib["root"]) / rel.strip("/")
    shutil.copy2(folder / name, folder / nfd)
    cur = con.execute("INSERT INTO pix_photos (folder_id, name, status, category, file_time, file_size, fingerprint) VALUES (?, ?, 1, 1, 1577836800000, 1, 'y')", (album, nfc))
    stale = cur.lastrowid
    cur = con.execute("INSERT INTO pix_photos (folder_id, name, status, category, file_time, file_size, fingerprint) VALUES (?, ?, 1, 1, 1577836800000, 1, 'z')", (album, nfd))
    kept = cur.lastrowid
    con.commit(); con.close()
    try:
        s = scanner.scan()
        assert s["error"] is None and s["added"] == 0, s
        con = library(lib)
        st = dict(con.execute("SELECT id, status FROM pix_photos WHERE id IN (?, ?)", (stale, kept)).fetchall())
        con.close()
        assert st == {stale: 3, kept: 1}, st
    finally:
        (folder / nfd).unlink(missing_ok=True)
        con = library(lib); con.execute("DELETE FROM pix_photos WHERE id IN (?, ?)", (stale, kept)); con.commit(); con.close()


def test_a_file_name_is_never_read_as_exiftool_arguments(tmp_path, monkeypatch):
    """Every exiftool run takes its file names from an argument file. A name with a line break in it (from a sync tool,
    a share, an unpacked archive) must stay one name: raw, its lines would be more arguments, and -if runs Perl.
    Needs no library."""
    from PIL import Image
    from iopix.photos import consistency, pixelguard
    monkeypatch.chdir(tmp_path)  # where the Perl of the name would leave its mark
    odd = str(tmp_path / "a\n-if\nsystem(q(touch marked))\nb.jpg")
    plain = str(tmp_path / "plain.jpg")
    for p in (odd, plain):
        Image.new("RGB", (8, 8), "white").save(p, format="JPEG")
    got = scanner._exif([plain, odd])
    assert set(got) == {plain, odd} and got[odd]["ImageWidth"] == 8, "both files read, the odd one under its own name"
    assert set(pixelguard.hashes([plain, odd])) == {plain, odd} and pixelguard.hashes([odd])[odd]
    assert set(consistency.exif_read([plain, odd])) == {plain, odd}
    assert not (tmp_path / "marked").exists(), "nothing in a file name is run"
