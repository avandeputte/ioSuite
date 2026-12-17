"""Sync tools' and NAS folders beside the photos (GoodSync's _gsdata_, a Synology's @eaDir...) are left out of the
folder tree, the index and so every listing and job; nothing on disk or in the library is touched."""

from iopix import config
from helpers import library


def test_which_folders_are_system_folders():
    assert config.is_system_folder("/2017/_gsdata_/_saved_") and config.is_system_folder("/_gsdata_")
    assert config.is_system_folder("/Photos/@eaDir/x") and config.is_system_folder("/a/.thumbnails")
    assert not config.is_system_folder("/2017/201706") and not config.is_system_folder("/") and not config.is_system_folder("/gsdata")


def test_a_gsdata_folder_and_its_photos_are_left_out(client, lib):
    from iopix.data import index
    db = library(lib)
    root, rel = db.execute("SELECT root_id, path FROM pix_folders WHERE path != '/' ORDER BY id LIMIT 1").fetchone()
    cur = db.execute("INSERT INTO pix_folders (root_id, path, date, caption, collection) VALUES (?, ?, '2017-06-07', NULL, NULL)",
                     (root, rel.rstrip("/") + "/_gsdata_/_saved_"))
    aid = cur.lastrowid
    src = db.execute("SELECT * FROM pix_photos WHERE status = 1 AND category = 1 ORDER BY id LIMIT 1").fetchone()
    cols = list(src._keys)
    row = dict(zip(cols, src))
    row.update(id=None, album=aid, fingerprint=(row.get("fingerprint") or "") + "x")
    cur = db.execute(f"INSERT INTO pix_photos ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [row[c] for c in cols])
    pid = cur.lastrowid
    db.execute("INSERT INTO pix_photo_information (photo_id, width, height) VALUES (?, 4, 3)", (pid,))
    db.commit()
    try:
        index.build()
        assert pid not in client.get("/api/photos").json()["id"]
        assert client.get(f"/api/photo/{pid}").status_code == 404
        assert not any("_gsdata_" in f["path"] for f in client.get("/api/folders").json()["folders"])
        assert db.execute("SELECT 1 FROM pix_photos WHERE id = ?", (pid,)).fetchone()  # the library's rows are untouched
    finally:
        db.execute("DELETE FROM pix_photos WHERE id = ?", (pid,))
        db.execute("DELETE FROM pix_photos WHERE id = ?", (pid,))
        db.execute("DELETE FROM pix_folders WHERE id = ?", (aid,))
        db.commit()
        db.close()
        index.build()
