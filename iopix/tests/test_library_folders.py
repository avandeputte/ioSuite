"""Library folders: plain folders on the server, listed in Settings. An admin adds one, points one at where it is
now, renames it, and takes away one that holds no photos; none may sit inside another, and the library keeps one."""
import pytest

from iopix import config
from iopix.library import db as libdb
from iopix.library.db import LibraryError
from iopix.photos import folders
from helpers import library


def _roots(client):
    return client.get("/api/roots").json()["roots"]


def test_a_new_library_is_on_the_configured_photos_folder(client, lib):
    with library() as con:
        assert list(libdb.root_paths(con).values()) == [str(config.PHOTOS_ROOT)]
    [r] = _roots(client)
    assert r["path"] == str(config.PHOTOS_ROOT) and r["exists"] and r["sample"] > 0 and r["label"]
    assert libdb.root_dirs() == [str(config.PHOTOS_ROOT)]
    assert client.get("/api/tools").json()["paths"]["library"] == str(config.PHOTOS_ROOT)


def test_a_second_folder_is_added_scanned_and_removed_once_empty(client, lib, tmp_path):
    extra = tmp_path / "more photos"
    extra.mkdir()
    from helpers import _src
    import shutil
    shutil.copy(_src(lib)[0], extra / "zz-second-folder.jpg")
    for bad in ("", "relative/folder", str(tmp_path / "missing"), str(config.PHOTOS_ROOT / "inside"), str(config.PHOTOS_ROOT.parent)):
        if bad.startswith(str(config.PHOTOS_ROOT)):
            (config.PHOTOS_ROOT / "inside").mkdir(exist_ok=True)
        assert client.post("/api/roots", json={"path": bad}).status_code == 400, bad
    (config.PHOTOS_ROOT / "inside").rmdir()
    r = client.post("/api/roots", json={"path": str(extra) + "/", "label": "More"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    try:
        added = next(x for x in _roots(client) if x["id"] == rid)
        assert added["path"] == str(extra) and added["label"] == "More" and added["exists"] and added["sample"] == 1
        assert client.post("/api/roots", json={"path": str(extra)}).status_code == 400, "the same folder twice"
        from iopix.photos import scanner
        s = scanner.scan()
        assert s["error"] is None and s["added"] == 1, s
        with library() as con:
            pid, root = con.execute("SELECT p.id, f.root_id FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id WHERE p.name = 'zz-second-folder.jpg' AND p.status = 1").fetchone()
        assert root == rid
        assert client.delete(f"/api/roots/{rid}").status_code == 400, "it holds a photo"
        # in its own trash it still counts, and the trash is the folder's own
        assert client.post("/api/photos/trash", json={"ids": [pid]}).json()["trashed"] == [pid]
        assert (extra / ".trash" / str(pid) / "zz-second-folder.jpg").exists()
        assert client.delete(f"/api/roots/{rid}").status_code == 400, "a photo of it is in the trash"
        assert client.post("/api/trash/empty", json={"ids": [pid]}).json()["deleted"] == 1
        # renamed, and pointed at where it was moved to
        moved = tmp_path / "moved"
        extra.rename(moved)
        assert client.post(f"/api/roots/{rid}", json={"label": "Elsewhere", "path": str(moved)}).status_code == 200
        now = next(x for x in _roots(client) if x["id"] == rid)
        assert (now["label"], now["path"]) == ("Elsewhere", str(moved))
        assert client.post(f"/api/roots/{rid}", json={"path": str(extra)}).status_code == 400, "no such folder any more"
    finally:
        with library() as con:
            con.execute("DELETE FROM pix_photos WHERE name = 'zz-second-folder.jpg'")
            con.execute("DELETE FROM pix_trash WHERE root_id = ?", (rid,))
            con.commit()
        assert client.delete(f"/api/roots/{rid}").status_code == 200
    assert [x["id"] for x in _roots(client)] != [] and rid not in [x["id"] for x in _roots(client)]
    with library() as con:
        assert not con.execute("SELECT 1 FROM pix_folders WHERE root_id = ?", (rid,)).fetchone(), "its folder rows went with it"
    assert client.delete(f"/api/roots/{rid}").status_code == 400, "gone already"


def test_the_last_library_folder_stays(lib):
    with library() as con:
        [(rid,)] = con.execute("SELECT id FROM pix_roots").fetchall()
    with pytest.raises(LibraryError, match="at least one"):
        folders.remove_root(rid)
