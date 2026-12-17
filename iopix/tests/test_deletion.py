"""A photo deleted for good (the trash emptied): its file and sidecar, its rows in the library, and everything ioPix
keeps about it."""
import os
import shutil
from pathlib import Path

from iopix import config
from iopix.data import index, state
from iopix.photos import scanner
from helpers import library


def test_emptying_the_trash_forgets_everything_about_the_photo(client, lib):
    index.ensure_fresh()
    con = index.open_index()
    src, tag = con.execute("SELECT p.path, t.id FROM photos p JOIN photo_tags pt ON pt.photo_id = p.id JOIN tags t ON t.id = pt.tag_id WHERE p.video = 0 AND t.person = 0 LIMIT 1").fetchone()
    con.close()
    path = os.path.join(os.path.dirname(src), "to-delete-for-good.jpg")
    shutil.copy2(src, path)  # a photo of its own: nothing else in the scratch library changes
    assert scanner.scan()["added"] == 1
    db = library(lib)
    pid = db.execute("SELECT id FROM pix_photos WHERE name = 'to-delete-for-good.jpg' AND status = 1").fetchone()[0]
    db.close()
    index.ensure_fresh()  # the pages know the photo
    r = client.post("/api/edit", json={"ids": [pid], "changes": {"add_tags": [tag], "title": "About to go for good"}})
    assert r.status_code == 200, r.text
    con = index.open_index()
    uhash = con.execute("SELECT hash FROM photos WHERE id = ?", (pid,)).fetchone()[0]
    con.close()
    state.set_favorites([(pid, uhash)], True)
    assert client.get(f"/thumb/{pid}").status_code == 200
    cached = list((config.CACHE_DIR / "t" / f"{pid % 256:02x}").glob(f"{pid}-*.jpg"))
    assert cached, "a thumbnail was made"
    side = path + ".xmp"
    assert os.path.exists(side), "the edit wrote its sidecar"

    assert client.post("/api/photos/trash", json={"ids": [pid]}).json()["trashed"] == [pid]
    r = client.post("/api/trash/empty", json={"ids": [pid]})
    assert r.status_code == 200 and r.json() == {"deleted": 1, "failed": []}, r.text

    assert not os.path.exists(path) and not os.path.exists(side), "the file and its sidecar are gone"
    assert not (Path(lib["root"]) / ".trash" / str(pid)).exists(), "and nothing of it is left in the trash"
    db = library(lib)
    for table, col in (("pix_photos", "id"), ("pix_photo_tags", "photo_id"), ("pix_photo_camera", "photo_id"), ("pix_faces", "photo_id"), ("pix_trash", "photo_id")):
        assert not db.execute(f"SELECT 1 FROM {table} WHERE {col} = ?", (pid,)).fetchone(), table
    db.close()
    assert pid not in state.favorite_ids(), "what ioPix kept about it is forgotten"
    assert not any(p.exists() for p in cached), "its thumbnail too"
    assert client.get(f"/api/photo/{pid}").status_code == 404
    e = client.get("/api/history", params={"photo": pid, "action": "deleted"}).json()["entries"][0]
    assert e["restore"] == [], "the change log says it went, and offers nothing to bring it back"
