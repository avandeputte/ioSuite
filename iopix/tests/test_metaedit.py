"""The metadata editor: every field listed, XMP edits in the sidecar, EXIF edits only with file writing on, the
database read again afterwards; and versions: an adjusted copy beside an untouched original, linked to it as a version."""
import os
from pathlib import Path

from PIL import Image

from iopix.data import index
from helpers import library


def _jpeg(lib):
    con = library(lib)
    try:
        for iid, rel, name in con.execute("SELECT i.id, a.path, i.name FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id WHERE i.status = 1 AND i.category = 1 "
                                          "AND (i.name LIKE '%.jpg' OR i.name LIKE '%.JPG') ORDER BY i.id DESC"):
            p = Path(lib["root"]) / rel.strip("/") / name
            if p.exists():
                return iid, p
    finally:
        con.close()


def test_metadata_lists_fields_and_writes_xmp_to_the_sidecar(client, lib):
    pid, path = _jpeg(lib)
    m = client.get(f"/api/metadata/{pid}").json()
    groups = {f["group"] for f in m["file"]}
    assert "IFD0" in groups or "ExifIFD" in groups
    assert any(f["editable"] for f in m["file"]), "the file section has editable fields"
    r = client.post(f"/api/metadata/{pid}", json={"changes": [{"group": "XMP-dc", "tag": "Title", "value": "A title from the editor"},
                                                              {"group": "XMP-photoshop", "tag": "Headline", "value": "Editor headline"}]})
    assert r.status_code == 200, r.text
    side = Path(str(path) + ".xmp").read_text(errors="replace")
    assert "A title from the editor" in side and "Editor headline" in side
    con = library(lib)
    comments = dict(con.execute("SELECT type, comment FROM pix_comments WHERE photo_id = ?", (pid,)).fetchall())
    con.close()
    assert comments.get(3) == "A title from the editor" and comments.get(2) == "Editor headline", "the database reads the metadata again"
    e = client.get(f"/api/history?photo={pid}&limit=1").json()["entries"][0]
    assert "Metadata edited" in e["summary"] and "sidecar" in e["restore"]
    # EXIF lives in the file: refused while file writing is off
    client.post("/api/settings", json={"write_files": False})
    r = client.post(f"/api/metadata/{pid}", json={"changes": [{"group": "IFD0", "tag": "Artist", "value": "Somebody"}]})
    assert r.status_code == 400 and "Write metadata into image files" in r.json()["detail"]
    assert client.post(f"/api/metadata/{pid}", json={"changes": [{"group": "File", "tag": "FileName", "value": "x"}]}).status_code == 400
    assert client.post(f"/api/metadata/{pid}/reread").status_code == 200


def test_adjust_saves_a_linked_version_and_leaves_the_original(client, lib):
    pid, path = _jpeg(lib)
    before = path.read_bytes()
    r = client.post("/api/photos/adjust", json={"id": pid, "exposure": 0.5, "contrast": 10, "warmth": 20, "angle": 3})
    assert r.status_code == 200, r.text
    v = r.json()
    new = path.parent / v["name"]
    try:
        assert path.read_bytes() == before, "the original is untouched"
        assert v["name"].endswith("_v1.jpg") and new.exists()
        with Image.open(new) as im:
            assert im.format == "JPEG" and im.size == (v["w"], v["h"])
        con = library(lib)
        assert con.execute("SELECT subject, object, type FROM pix_photo_relations WHERE subject = ?", (v["id"],)).fetchone() == (v["id"], pid, 1)
        tags = lambda i: {n for (n,) in con.execute("SELECT t.name FROM pix_photo_tags it JOIN pix_tags t ON t.id = it.tag_id WHERE it.photo_id = ?", (i,))}
        assert tags(v["id"]) >= tags(pid) - {"Unknown", "Unconfirmed"}, "the version carries the original's tags, and no tag marks it as a version"
        assert con.execute("SELECT width, height, orientation FROM pix_photos WHERE id = ?", (v["id"],)).fetchone() == (v["w"], v["h"], 1)
        con.close()
        d = client.get(f"/api/photo/{pid}").json()
        assert {x["id"] for x in d["versions"]} == {pid, v["id"]}
        assert client.post("/api/photos/adjust", json={"id": pid}).status_code == 400, "nothing to adjust"
    finally:
        con = library(lib)
        con.execute("DELETE FROM pix_photo_relations WHERE subject = ?", (v["id"],))
        for t in ("pix_photo_information", "pix_photo_camera", "pix_photo_positions", "pix_comments", "pix_photo_credits", "pix_photo_tags", "pix_face_regions", "pix_photo_properties"):
            con.execute(f"DELETE FROM {t} WHERE photo_id = ?", (v["id"],))
        con.execute("DELETE FROM pix_photos WHERE id = ?", (v["id"],))
        con.commit(); con.close()
        new.unlink(missing_ok=True); Path(str(new) + ".xmp").unlink(missing_ok=True)
        index.build()
    assert os.path.exists(path)
