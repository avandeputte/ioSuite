"""Automatic faces: new photos are looked at without anyone asking, and where one named person clearly matches
an unnamed face the name is kept on the photo as a suggestion; a name someone rejected does not come back."""
import numpy as np
import pytest

from iopix import jobs
from iopix.data import appdb, index
from iopix.faces import facedetect, facemgr, facevecs
from iopix.tests.helpers import pixsetting
from helpers import library


def _vec(seed, like=None, noise=0.0):
    rng = np.random.default_rng(seed)
    v = like + rng.normal(0, noise, 128) if like is not None else rng.normal(0, 1, 128)
    return (v / np.linalg.norm(v)).astype(np.float32)


def _kind(photo, rect):
    con = index.open_index()
    try:
        row = con.execute("SELECT kind, tag_id FROM faces WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ?", (photo, *rect)).fetchone()
        return tuple(row) if row else None
    finally:
        con.close()


@pytest.fixture
def scene(lib):
    """A photo without any face that gets one unnamed face, two named people, and the stores emptied before and after."""
    icon = index.open_index()
    try:
        photo = icon.execute("SELECT p.id FROM photos p WHERE p.video = 0 AND NOT EXISTS (SELECT 1 FROM faces f WHERE f.photo_id = p.id) "
                             "AND NOT EXISTS (SELECT 1 FROM photo_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.photo_id = p.id AND t.person = 1) ORDER BY p.id LIMIT 1").fetchone()[0]
        people = [r[0] for r in icon.execute("SELECT id FROM tags WHERE person = 1 AND n_all > 0 ORDER BY id LIMIT 2")]
    finally:
        icon.close()
    assert len(people) == 2, "the scratch library has two named people"
    rect = [40, 40, 120, 120]

    def clear():
        with appdb.writer() as con:
            for table in ("pix_ai_face_embeddings", "pix_ai_person_references", "pix_face_rejections"):
                con.execute(f"DELETE FROM {table}")
    clear()
    facemgr.apply({"op": "detected", "image": photo, "rect": rect})
    index.build()
    assert _kind(photo, rect)[0] == "unknown"
    yield {"photo": photo, "rect": rect, "ann": people[0], "ben": people[1]}
    con = library(lib)
    con.execute("DELETE FROM pix_face_regions WHERE photo_id = ?", (photo,))
    con.execute("DELETE FROM pix_photo_tags WHERE photo_id = ? AND tag_id IN (?, ?)", (photo, *people))
    con.commit()
    con.close()
    clear()
    index.build()


def _store(face, vec, protos):
    """face: (photo, rect) with its vector; protos: [(person, vector)], each as a face of a photo that does not exist."""
    with appdb.writer() as con:
        con.execute("DELETE FROM pix_ai_face_embeddings")
        con.execute("DELETE FROM pix_ai_person_references")
        con.execute("INSERT INTO pix_ai_face_embeddings (photo_id, x, y, w, h, vec) VALUES (?,?,?,?,?,?)", (face[0], *face[1], vec.tobytes()))
        con.executemany("INSERT INTO pix_ai_person_references (tag_id, photo_id, x, y, w, h, vec) VALUES (?,?,?,?,?,?,?)",
                        [(tag, 900000 + k, 1, 1, 1, 1, v.tobytes()) for k, (tag, v) in enumerate(protos)])


def test_a_clear_match_is_kept_as_a_suggestion_and_a_rejected_name_stays_away(client, scene):
    photo, rect, ann, ben = scene["photo"], scene["rect"], scene["ann"], scene["ben"]
    face = _vec(1)
    _store((photo, rect), face, [(ann, _vec(2, face, 0.02)), (ben, _vec(3))])
    assert facevecs.propose() == 1
    assert _kind(photo, rect) == ("suggested", ann), "the face now carries Ann as a suggestion"
    queue = client.get("/api/faces/queue?kind=suggested").json()
    assert any(f["photo"] == photo and f["tag"] == ann for f in queue["faces"]), "People › Faces › Suggestions lists it"
    log = client.get(f"/api/history?photo={photo}&limit=5").json()["entries"]
    assert not any("suggested" in (e.get("summary") or "") for e in log), "what ioPix suggests by itself is not in the edit log"
    assert facevecs.propose() == 0, "a face that has its suggestion is not looked at again"
    # "not them": the face is unnamed again, and Ann is not suggested for it a second time
    r = client.post("/api/faces/batch", json={"ops": [{"op": "unknown", "image": photo, "rect": rect}]}).json()
    assert not r["failed"], r
    index.ensure_fresh()
    assert _kind(photo, rect)[0] == "unknown"
    assert facevecs.propose() == 0 and _kind(photo, rect)[0] == "unknown"
    # undoing the rejection in the edit log puts the suggestion back, and forgets the no
    entry = client.get(f"/api/history?photo={photo}&limit=1").json()["entries"][0]
    assert client.post(f"/api/history/{entry['id']}/restore", json={"kind": "undo"}).status_code == 200
    index.ensure_fresh()
    assert _kind(photo, rect) == ("suggested", ann)
    with appdb.reader() as con:
        assert con.execute("SELECT count(*) FROM pix_face_rejections").fetchone()[0] == 0


def test_no_suggestion_without_a_clear_lead_or_for_someone_already_on_the_photo(client, scene):
    photo, rect, ann, ben = scene["photo"], scene["rect"], scene["ann"], scene["ben"]
    face = _vec(1)
    # two people match about equally: a "looks like" guess at most, nothing kept
    _store((photo, rect), face, [(ann, _vec(2, face, 0.02)), (ben, _vec(3, face, 0.02))])
    assert facevecs.confident(face, *facevecs._prototypes()[:2]) is None
    assert facevecs.propose() == 0 and _kind(photo, rect)[0] == "unknown"
    # a weak match: nothing kept either
    _store((photo, rect), face, [(ann, _vec(2, face, 0.2)), (ben, _vec(3))])
    score = float(_vec(2, face, 0.2) @ face)
    assert 0.3 < score < facevecs.CONFIDENT["sface"][0], score
    assert facevecs.propose() == 0
    # a clear match, but Ann is already tagged on this photo (without a box): she is not suggested for the face
    _store((photo, rect), face, [(ann, _vec(2, face, 0.02)), (ben, _vec(3))])
    assert not client.post("/api/faces/batch", json={"ops": [{"op": "tagonly", "image": photo, "tag": ann}]}).json()["failed"]
    index.ensure_fresh()
    assert facevecs.propose() == 0 and _kind(photo, rect)[0] == "unknown"


def test_new_photos_are_looked_at_without_being_asked(client, lib, monkeypatch):
    """auto(): off without the switch or a detector; on, the job works out which photos are new, adds their faces
    and tells the runtime; a second look with nothing new leaves the report of the last run as it is."""
    icon = index.open_index()
    try:
        photos = [r[0] for r in icon.execute("SELECT p.id FROM photos p WHERE p.video = 0 AND NOT EXISTS (SELECT 1 FROM faces f WHERE f.photo_id = p.id) ORDER BY p.id LIMIT 2")]
        stills = [r[0] for r in icon.execute("SELECT id FROM photos WHERE video = 0")]
    finally:
        icon.close()
    monkeypatch.setattr(facedetect.config, "ANALYSIS", True)
    monkeypatch.setattr(facedetect, "available", lambda: True)
    found = {"n": 0}
    monkeypatch.setattr(facedetect, "on_found", lambda: found.update(n=found["n"] + 1))
    rect = (30, 30, 90, 90, 0.9)
    paths = {}
    icon = index.open_index()
    try:
        for pid, path in icon.execute("SELECT id, path FROM photos"):
            paths[path] = pid
    finally:
        icon.close()
    monkeypatch.setattr(facedetect, "detect_photo", lambda path, w, h: [rect] if paths.get(path) == photos[0] else [])
    try:
        pixsetting("AUTO_FACES", "0")
        assert not facedetect.auto_on() and facedetect.auto() is False, "turned off in Settings › AI: only on request"
        pixsetting("AUTO_FACES", "")
        assert facedetect.auto_on(), "on unless turned off"
        # every photo but two was looked at before: the job takes those two
        with appdb.writer() as con:
            con.execute("DELETE FROM pix_ai_scans WHERE job = 'facedetect'")
        seen = [p for p in facedetect.select_photos() if p["id"] not in photos]
        facedetect._record([(p["id"], facedetect.analysis.stamp(p), 0, 0, 0) for p in seen])
        assert facedetect.auto() is True
        jobs.run_queue()
        assert facedetect.progress["total"] == 2 and facedetect.progress["added"] == 1 and facedetect.progress["scope"] == "library", dict(facedetect.progress)
        assert found["n"] == 1, "the runtime hears of the new faces (the pages, face grouping)"
        assert facedetect.coverage() == len(stills)
        con = library(lib)
        assert con.execute("SELECT count(*) FROM pix_face_regions WHERE photo_id = ? AND property = 'autodetectedFace'", (photos[0],)).fetchone()[0] == 1
        con.close()
        # nothing new: the job ends without a run, and the last run's report stays
        assert facedetect.auto() is True
        jobs.run_queue()
        assert facedetect.progress["total"] == 2 and facedetect.progress["added"] == 1 and found["n"] == 1
    finally:
        pixsetting("AUTO_FACES", "")
        con = library(lib)
        con.execute("DELETE FROM pix_face_regions WHERE photo_id = ? AND property = 'autodetectedFace'", (photos[0],))
        con.commit()
        con.close()
        with appdb.writer() as con:
            con.execute("DELETE FROM pix_ai_scans WHERE job = 'facedetect'")
        index.build()


def test_the_settings_page_turns_automatic_faces_off_and_on(client):
    assert client.get("/api/settings").json()["auto_faces"] is False, "the tests run with analysis off"
    try:
        assert client.post("/api/settings", json={"auto_faces": False}).status_code == 200
        from iopix import config
        assert config.live("AUTO_FACES") == "0"
        assert client.post("/api/settings", json={"auto_faces": True}).status_code == 200
        assert config.live("AUTO_FACES") == "1"
    finally:
        pixsetting("AUTO_FACES", "")
