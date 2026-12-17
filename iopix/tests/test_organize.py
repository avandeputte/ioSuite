"""Trash, move and rename: the trash's layout and the rows' states, rows keep their ids, files and
sidecars travel together, and every step is in the change log with a way back."""
import os
from pathlib import Path

from iopix.data import index
from helpers import library


def _row(db, pid):
    con = library(db)
    try:
        return con.execute("SELECT folder_id, name, status FROM pix_photos WHERE id = ?", (pid,)).fetchone()
    finally:
        con.close()


def _record(db, pid):
    """The trash's record of a photo: (root_id, folder, name, trashed_at), or None."""
    con = library(db)
    try:
        return con.execute("SELECT root_id, folder, name, trashed_at FROM pix_trash WHERE photo_id = ?", (pid,)).fetchone()
    finally:
        con.close()


def _path(pid):
    ic = index.open_index()
    try:
        r = ic.execute("SELECT path FROM photos WHERE id = ?", (pid,)).fetchone()
        return r[0] if r else None
    finally:
        ic.close()


def test_trash_restore_and_empty(client, lib):
    pid = lib["ids"][40]
    path = _path(pid)
    side = path + ".xmp"
    Path(side).write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>\n") if not os.path.exists(side) else None
    r = client.post("/api/photos/trash", json={"ids": [pid]})
    assert r.status_code == 200 and r.json()["trashed"] == [pid], r.text
    assert not os.path.exists(path) and not os.path.exists(side)
    held = Path(lib["root"]) / ".trash" / str(pid)
    name = os.path.basename(path)
    assert (held / name).exists() and (held / (name + ".xmp")).exists(), "in the trash under its own name, its sidecar beside it"
    rec = _record(lib, pid)
    assert rec and rec[2] == name and str(rec[3])[:4].isdigit(), "the trash record: where it was and when it went"
    assert _row(lib, pid) == (None, name, 3), "trashed: out of its folder"
    import time as _t
    for _ in range(100):  # the index catches up in the background (the answer does not wait for the rebuild)
        if _path(pid) is None:
            break
        _t.sleep(0.2)
    assert _path(pid) is None, "gone from the index"
    t = client.get("/api/trash").json()
    item = next(i for i in t["items"] if i["id"] == pid)
    assert item["exists"] and item["name"] == name and item["path"] == path and item["trash"] == str(held / name)
    assert client.get(f"/api/trash/thumb?id={pid}").status_code == 200
    e = client.get(f"/api/history?photo={pid}&limit=1").json()["entries"][0]
    assert e["action"] == "trashed" and "trash" in e["restore"]
    # back it comes, same id, same place, sidecar too
    r = client.post("/api/trash/restore", json={"ids": [pid]})
    assert r.status_code == 200 and r.json()["restored"] == [pid], r.text
    assert os.path.exists(path) and os.path.exists(side) and _row(lib, pid)[2] == 1 and _path(pid) == path
    assert not held.exists() and _record(lib, pid) is None, "nothing of it is left in the trash"
    # trash again, then delete for good
    client.post("/api/photos/trash", json={"ids": [pid]})
    assert client.post("/api/trash/empty", json={"ids": []}).status_code == 400, "emptying names its photos, or says all"
    r = client.post("/api/trash/empty", json={"ids": [pid]})
    assert r.status_code == 200 and r.json()["deleted"] == 1
    assert _row(lib, pid) is None and not held.exists() and _record(lib, pid) is None
    lib["ids"].remove(pid)


def test_restore_from_the_change_log(client, lib):
    pid = lib["ids"][41]
    path = _path(pid)
    client.post("/api/photos/trash", json={"ids": [pid]})
    e = client.get(f"/api/history?photo={pid}&limit=1").json()["entries"][0]
    r = client.post(f"/api/history/{e['id']}/restore", json={"kind": "trash"})
    assert r.status_code == 200, r.text
    assert os.path.exists(path) and _row(lib, pid)[2] == 1


def test_move_and_rename_keep_the_id(client, lib):
    pid = lib["ids"][42]
    path = _path(pid)
    side = path + ".xmp"
    if not os.path.exists(side):
        Path(side).write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>\n")
    before = _row(lib, pid)
    folders = client.get("/api/folders").json()["folders"]
    other = next(f for f in folders if f["id"] != before[0] and f["rel"] != "/")
    r = client.post("/api/photos/move", json={"ids": [pid], "album": other["id"]})
    assert r.status_code == 200 and r.json()["moved"][0]["id"] == pid, r.text
    new_path = r.json()["moved"][0]["path"]
    assert os.path.exists(new_path) and os.path.exists(new_path + ".xmp") and not os.path.exists(path)
    assert _row(lib, pid) == (other["id"], os.path.basename(path), 1)
    assert _path(pid) == new_path
    e = client.get(f"/api/history?photo={pid}&limit=1").json()["entries"][0]
    assert e["action"] == "moved" and "undo" in e["restore"]
    assert client.post(f"/api/history/{e['id']}/restore", json={"kind": "undo"}).status_code == 200
    assert os.path.exists(path) and _row(lib, pid) == before
    # rename: the extension stays
    r = client.post("/api/photos/rename", json={"id": pid, "name": "renamed-probe.png"})
    assert r.status_code == 200, r.text
    ext = os.path.splitext(path)[1]
    assert r.json()["moved"][0]["name"] == "renamed-probe" + ext and os.path.exists(os.path.join(os.path.dirname(path), "renamed-probe" + ext))
    client.post("/api/photos/rename", json={"id": pid, "name": os.path.basename(path)})
    assert _row(lib, pid) == before


def test_rename_and_move_folders_with_their_subfolders(client, lib):
    folders = client.get("/api/folders").json()["folders"]
    top = next(f for f in folders if f["rel"] == "/") if any(f["rel"] == "/" for f in folders) else folders[0]
    a = client.post("/api/folders", json={"parent": top["id"], "name": "zz-org-a"}).json()
    b = client.post("/api/folders", json={"parent": a["id"], "name": "zz-org-b"}).json()
    base = Path(a["dir"]).parent
    r = client.post(f"/api/folders/{a['id']}/rename", json={"name": "zz-org-renamed"})
    assert r.status_code == 200 and r.json()["path"].endswith("/zz-org-renamed") and r.json()["folders"] == 2, r.text
    con = library(lib)
    rels = dict(con.execute("SELECT id, path FROM pix_folders WHERE id IN (?, ?)", (a["id"], b["id"])).fetchall()); con.close()
    assert rels[a["id"]].endswith("/zz-org-renamed") and rels[b["id"]].endswith("/zz-org-renamed/zz-org-b")
    assert (base / "zz-org-renamed" / "zz-org-b").is_dir() and not Path(a["dir"]).exists()
    c = client.post("/api/folders", json={"parent": top["id"], "name": "zz-org-c"}).json()
    r = client.post(f"/api/folders/{a['id']}/move", json={"parent": c["id"]})
    assert r.status_code == 200 and r.json()["path"].endswith("/zz-org-c/zz-org-renamed"), r.text
    assert (base / "zz-org-c" / "zz-org-renamed" / "zz-org-b").is_dir()
    assert client.post(f"/api/folders/{c['id']}/move", json={"parent": b["id"]}).status_code == 409, "not into itself"
    import shutil
    shutil.rmtree(base / "zz-org-c")
    con = library(lib); con.execute("DELETE FROM pix_folders WHERE id IN (?,?,?)", (a["id"], b["id"], c["id"])); con.commit(); con.close()
    index.build()


def test_a_photo_on_its_way_to_the_trash_stays_hidden_until_a_build_that_started_after_the_move():
    """A build that read the library's rows before the move, and finished after it, must not put the photo back."""
    import time
    h = index._Hidden()
    h.add(7)
    h.let_go(time.time())
    assert 7 in h, "the move is still running"
    before = time.time() - 5
    h.release([7])
    h.let_go(before)
    assert 7 in h, "that build started before the move was done"
    h.let_go(time.time() + 1)
    assert 7 not in h and not h


def test_trash_in_the_background_leaves_every_page_at_once(client, lib):
    """{background: true}: the photo is out of the index (and the cached answers) before the answer goes out; the
    move happens after, and its result (for Undo) comes from the job; a rebuild in between leaves it out too."""
    pid = lib["ids"][41]
    path = _path(pid)
    assert pid in client.get("/api/photos?sort=old").json()["id"]
    r = client.post("/api/photos/trash", json={"ids": [pid], "background": True})
    assert r.status_code == 200 and r.json()["queued"] == [pid], r.text
    job = r.json()["job"]
    assert _path(pid) is None and pid not in client.get("/api/photos?sort=old").json()["id"], "gone before the move is done"
    j = client.get(f"/api/photos/trash/{job}?wait=20").json()
    assert j["done"] and j["trashed"] == [pid] and not j["failed"] and not j["gone"]
    assert not os.path.exists(path) and _row(lib, pid)[2] == 3
    index.build()  # started after the move: it lets go
    assert pid not in index.HIDDEN and pid not in client.get("/api/photos?sort=old").json()["id"]
    r = client.post("/api/trash/restore", json={"ids": j["trashed"]})
    assert r.status_code == 200 and r.json()["restored"] == [pid], r.text
    assert os.path.exists(path) and _path(pid) == path
    assert client.get("/api/photos/trash/nope").status_code == 404


def test_hidden_photos_are_let_go_by_a_build_that_started_after_their_move():
    import time
    h = index._Hidden()
    h.update([7, 8]); h.release([7])
    h.let_go(time.time() - 1)  # a build that started before the move finished: 7 stays hidden
    assert 7 in h and 8 in h
    h.let_go(time.time() + 1)  # one that started after: 7 goes, 8 (still moving) stays
    assert 7 not in h and 8 in h and len(h) == 1
    h.difference_update([8])
    assert not h


def test_a_photo_on_its_way_to_the_trash_stays_out_of_a_rebuild(lib):
    pid = lib["ids"][42]
    index.HIDDEN.add(pid)
    try:
        index.build()
        assert _path(pid) is None
    finally:
        index.HIDDEN.discard(pid)
    index.build()
    assert _path(pid) is not None


def test_trash_keeps_a_compat_sidecar_of_a_name_with_two_dots(client, lib):
    """"my.photo.jpg" with a photo.xmp-style sidecar: the sidecar goes to the trash and comes back with the photo."""
    import shutil
    pid = lib["ids"][43]
    path = _path(pid)
    d, name = os.path.split(path)
    new = os.path.join(d, "my.photo" + os.path.splitext(name)[1])
    shutil.move(path, new)
    side = os.path.splitext(new)[0] + ".xmp"
    Path(side).write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>\n")
    con = library(lib); con.execute("UPDATE pix_photos SET name = ? WHERE id = ?", (os.path.basename(new), pid)); con.commit(); con.close()
    index.build()
    r = client.post("/api/photos/trash", json={"ids": [pid]})
    assert r.status_code == 200 and r.json()["trashed"] == [pid], r.text
    assert not os.path.exists(new) and not os.path.exists(side)
    held = Path(lib["root"]) / ".trash" / str(pid)
    files = sorted(f.name for f in held.iterdir())
    assert files == sorted([os.path.basename(new), os.path.basename(side)]), files
    item = next(i for i in client.get("/api/trash").json()["items"] if i["id"] == pid)
    assert item["exists"]
    r = client.post("/api/trash/restore", json={"ids": [pid]})
    assert r.status_code == 200 and r.json()["restored"] == [pid], r.text
    assert os.path.exists(new) and os.path.exists(side), "the photo and its sidecar are back"
    assert not held.exists(), "nothing left behind in the trash"


def test_emptying_the_trash_drops_only_rows_that_are_in_the_trash(client, lib):
    """A record of a photo that is in the library (a move to the trash that was cut short before a file moved, say)
    is no trash entry: the photo is not listed, and emptying the whole trash leaves it and its file alone."""
    from iopix.photos import organize
    pid = lib["ids"][44]
    path = _path(pid)
    con = library(lib)
    root_id, folder = con.execute("SELECT a.root_id, a.path FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id WHERE i.id = ?", (pid,)).fetchone()
    con.execute("REPLACE INTO pix_trash (photo_id, root_id, folder, name, trashed_at) VALUES (?,?,?,?, '2020-01-01 00:00:00')", (pid, root_id, folder, os.path.basename(path)))
    con.commit(); con.close()
    try:
        assert pid not in [t["id"] for t in organize.listing()] and organize.listing([pid]) == []
        assert organize.restore([pid]) == {"restored": [], "failed": []}
        organize.empty()
        assert _row(lib, pid)[2] == 1 and os.path.exists(path), "still in the library, its file untouched"
    finally:
        con = library(lib); con.execute("DELETE FROM pix_trash WHERE photo_id = ?", (pid,)); con.commit(); con.close()


def test_a_trashed_photo_keeps_its_place_when_another_takes_its_name(client, lib):
    """Two photos of one name from one folder can be in the trash at once (each has its own place there), and the
    one restored second comes back beside the first under a free name."""
    import shutil
    pid = lib["ids"][45]
    path = _path(pid)
    folder = _row(lib, pid)[0]
    client.post("/api/photos/trash", json={"ids": [pid]})
    shutil.copy(Path(lib["root"]) / ".trash" / str(pid) / os.path.basename(path), path)  # a new file of that name arrives
    from iopix.photos import scanner
    assert scanner.scan()["added"] == 1
    con = library(lib)
    twin = con.execute("SELECT id FROM pix_photos WHERE folder_id = ? AND name = ? AND status = 1", (folder, os.path.basename(path))).fetchone()[0]
    con.close()
    try:
        assert twin != pid
        client.post("/api/photos/trash", json={"ids": [twin]})
        assert {pid, twin} <= {t["id"] for t in client.get("/api/trash").json()["items"]}
        assert client.post("/api/trash/restore", json={"ids": [twin]}).json()["restored"] == [twin]
        r = client.post("/api/trash/restore", json={"ids": [pid]})
        assert r.json()["restored"] == [pid], r.text
        stem, ext = os.path.splitext(os.path.basename(path))
        assert _row(lib, pid)[1] == f"{stem} (2){ext}" and os.path.exists(os.path.join(os.path.dirname(path), f"{stem} (2){ext}"))
    finally:
        client.post("/api/photos/trash", json={"ids": [twin]})
        client.post("/api/trash/empty", json={"ids": [twin]})
        again = _row(lib, pid)
        if again and again[2] == 1 and again[1] != os.path.basename(path):
            client.post("/api/photos/rename", json={"id": pid, "name": os.path.basename(path)})


def test_trash_takes_a_photo_whose_file_is_gone_out_of_the_library(client, lib, tmp_path):
    """A row whose file is no longer on disk has nothing to move: it leaves the library as the file scanner would
    have it leave (trashed, out of its folder, no trash record), reported in gone rather than as a failure."""
    import shutil
    pid = lib["ids"][41]
    path = _path(pid)
    album, name, _status = _row(lib, pid)
    away = tmp_path / "away"
    shutil.move(path, away)
    try:
        r = client.post("/api/photos/trash", json={"ids": [pid]})
        assert r.status_code == 200, r.text
        assert r.json()["gone"] == [pid] and r.json()["failed"] == [] and r.json()["trashed"] == [], r.text
        assert _row(lib, pid) == (None, name, 3) and _record(lib, pid) is None
        e = client.get(f"/api/history?photo={pid}&limit=1").json()["entries"][0]
        assert e["action"] == "deleted" and "no longer on disk" in e["summary"]
    finally:
        shutil.move(away, path)
        con = library(lib)
        con.execute("UPDATE pix_photos SET status = 1, folder_id = ? WHERE id = ?", (album, pid)); con.commit(); con.close()
        index.build()


def test_trash_finds_a_file_whose_name_the_folder_spells_with_decomposed_accents(client, lib):
    """The row says "café.jpg" (é as one character), the folder holds a Mac's "café.jpg" (e plus an accent):
    on Linux those are two names; the file is found, moved to the trash, and comes back under its own spelling."""
    import shutil, unicodedata
    pid = lib["ids"][42]
    path = Path(_path(pid))
    album, name, _status = _row(lib, pid)
    nfc, nfd = unicodedata.normalize("NFC", "café-" + name), unicodedata.normalize("NFD", "café-" + name)
    real = path.parent / nfd
    shutil.move(path, real)
    con = library(lib)
    con.execute("UPDATE pix_photos SET name = ? WHERE id = ?", (nfc, pid)); con.commit(); con.close()
    try:
        r = client.post("/api/photos/trash", json={"ids": [pid]})
        assert r.status_code == 200 and r.json()["trashed"] == [pid] and r.json()["gone"] == [], r.text
        assert not real.exists()
        item = next(i for i in client.get("/api/trash").json()["items"] if i["id"] == pid)
        assert item["path"] == str(real) and item["exists"]
        r = client.post("/api/trash/restore", json={"ids": [pid]})
        assert r.json()["restored"] == [pid], r.text
        assert real.exists() and _row(lib, pid) == (album, nfd, 1), "the row now spells the name as the folder does"
    finally:
        if real.exists():
            shutil.move(real, path)
        con = library(lib)
        con.execute("UPDATE pix_photos SET name = ?, status = 1, folder_id = ? WHERE id = ?", (name, album, pid)); con.commit(); con.close()
        index.build()


def test_keeping_one_copy_compares_the_files_in_full(client, lib):
    """The duplicates page lists files with one size and one fingerprint. Before a copy goes to the trash it is
    compared with the copy kept, byte for byte: a file that only shares the fingerprint stays, and is named."""
    import shutil
    from iopix.photos import scanner
    pid = lib["ids"][46]
    path = Path(_path(pid))
    same, other = path.with_name("zz-same" + path.suffix), path.with_name("zz-other" + path.suffix)
    shutil.copy(path, same)
    data = bytearray(path.read_bytes())
    data[-10] ^= 1
    other.write_bytes(bytes(data))  # the same size, one byte apart
    ids = {}
    try:
        assert scanner.scan()["added"] == 2
        con = library(lib)
        ids = dict(con.execute("SELECT name, id FROM pix_photos WHERE name IN (?, ?) AND status = 1", (same.name, other.name)).fetchall())
        # as if the fingerprint had read around the byte that differs
        con.execute("UPDATE pix_photos SET fingerprint = (SELECT fingerprint FROM (SELECT fingerprint FROM pix_photos WHERE id = ?) x) WHERE id = ?", (pid, ids[other.name]))
        con.commit(); con.close()
        for bad in ({}, {"sets": []}, {"sets": [{"keep": pid}]}, {"sets": [{"keep": "x", "drop": [1]}]}):
            assert client.post("/api/duplicates/keep", json=bad).status_code == 400, bad
        r = client.post("/api/duplicates/keep", json={"sets": [{"keep": pid, "drop": [ids[same.name], ids[other.name], pid, 999999999]}]})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["trashed"] == [ids[same.name]] and j["different"] == [ids[other.name]] and not j["failed"] and not j["gone"], j
        assert path.exists() and other.exists() and not same.exists(), "the copy kept and the file that differs stay"
        assert _row(lib, ids[other.name])[2] == 1 and _row(lib, ids[same.name])[2] == 3
    finally:
        if ids:
            client.post("/api/photos/trash", json={"ids": list(ids.values())})
            client.post("/api/trash/empty", json={"ids": list(ids.values())})
        same.unlink(missing_ok=True); other.unlink(missing_ok=True)
        index.build()
