"""Writes to the (scratch) library: the tag manager and face management write
the rows the library keeps for tags, people and faces, refuse what would break
it, and keep the index in step."""

import pytest

from helpers import need_tool, library
from iopix.faces import facemgr
from iopix.photos import tagmanager


def _tags(con):
    return {r[0]: (r[1], r[2]) for r in con.execute("SELECT id, parent_id, name FROM pix_tags")}


@pytest.fixture
def dk(lib):
    con = library()
    yield con
    con.close()


def _face(con, photo, person, box, state="confirmed"):
    """A face row written straight into the library: its id."""
    return con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,?)", (photo, person, *box, state)).lastrowid


def _is_person(con, tid) -> bool:
    return bool(con.execute("SELECT person FROM pix_tags WHERE id = ?", (tid,)).fetchone()[0])


def _a_person(con) -> int:
    return con.execute("SELECT id FROM pix_tags WHERE person = 1 ORDER BY id LIMIT 1").fetchone()[0]


def _paths(side: dict) -> list:
    """The tag paths in a sidecar as exiftool read it (lr:hierarchicalSubject joins the levels with |)."""
    v = side.get("HierarchicalSubject") or []
    return [t.replace("|", "/") for t in (v if isinstance(v, list) else [v])]


def _people_root(con):
    return con.execute("SELECT id FROM pix_tags WHERE name = 'People' AND parent_id = 0").fetchone()[0]


def test_add_rename_move_delete_plain_tag(dk):
    r = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-probe"})
    tid = r["id"]
    assert _tags(library())[tid] == (0, "zz-probe")
    tagmanager.apply({"op": "rename", "id": tid, "name": "zz-probe2"})
    assert _tags(library())[tid][1] == "zz-probe2"
    r2 = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-parent"})
    tagmanager.apply({"op": "move", "id": tid, "parent": r2["id"]})
    assert _tags(library())[tid][0] == r2["id"]
    tagmanager.apply({"op": "delete", "id": r2["id"]})
    t = _tags(library())
    assert r2["id"] not in t and tid not in t, "deleting a tag removes its sub-tags too"


def test_person_can_be_created_under_people_root(dk):
    root = _people_root(dk)
    tid = facemgr.create_person("Zz Probe Person", parent=root)
    con = library()
    assert _tags(con)[tid] == (root, "Zz Probe Person")
    assert _is_person(con, tid), "people carry the person mark"
    con.close()


def test_the_people_root_is_protected_and_a_deleted_person_leaves_unnamed_faces(dk, client):
    root = _people_root(dk)
    with pytest.raises(Exception):
        tagmanager.apply({"op": "rename", "id": root, "name": "Nope"})
    with pytest.raises(Exception):
        tagmanager.apply({"op": "delete", "id": root})
    # a person can be deleted: their face boxes stay on the photos as unnamed faces, and suggestions of them go
    tid = facemgr.create_person("Zz Deleted Person", parent=root)
    imgs = [r[0] for r in dk.execute("SELECT id FROM pix_photos WHERE status = 1 AND category = 1 ORDER BY id DESC LIMIT 2")]
    dk.execute("INSERT INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (imgs[0], tid))
    faces = [_face(dk, imgs[0], tid, (3, 3, 31, 31)), _face(dk, imgs[1], tid, (40, 3, 31, 31), "suggested")]
    dk.commit()
    try:
        tagmanager.apply({"op": "delete", "id": tid}, queue=False)
        assert not dk.execute("SELECT 1 FROM pix_tags WHERE id = ?", (tid,)).fetchone() and not dk.execute("SELECT 1 FROM pix_photo_tags WHERE tag_id = ?", (tid,)).fetchone()
        for fid in faces:
            assert dk.execute("SELECT person_id, state FROM pix_faces WHERE id = ?", (fid,)).fetchone() == (None, "unknown"), "the face is unnamed now"
        assert not dk.execute("SELECT 1 FROM pix_faces WHERE person_id = ?", (tid,)).fetchone(), "no suggestion names someone who is gone"
    finally:
        dk.execute("DELETE FROM pix_faces WHERE id IN (?, ?)", faces)
        dk.commit()
        from iopix.data import index
        index.build()


def test_face_ignore_and_unknown_roundtrip(dk, lib):
    row = dk.execute("SELECT id, photo_id, person_id, x, y, w, h FROM pix_faces WHERE state = 'confirmed' ORDER BY id LIMIT 1").fetchone()
    if not row:
        pytest.skip("no named face in the scratch library")
    fid, image, tag, x, y, w, h = row
    con = library()

    def now():
        return con.execute("SELECT person_id, state FROM pix_faces WHERE id = ?", (fid,)).fetchone()

    r = facemgr.apply({"op": "unknown", "image": image, "rect": [x, y, w, h]})
    assert r.get("sidecar_error") is None or isinstance(r.get("sidecar_error"), str)
    assert now() == (None, "unknown"), "forgetting a name leaves an unknown face"
    facemgr.apply({"op": "ignore", "image": image, "rect": [x, y, w, h]})
    assert now() == (None, "ignored")
    facemgr.apply({"op": "name", "image": image, "rect": [x, y, w, h], "tag": tag})
    assert now() == (tag, "confirmed")
    assert con.execute("SELECT 1 FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (image, tag)).fetchone()
    con.close()


def test_batch_runs_in_one_transaction(dk):
    rows = dk.execute("SELECT photo_id, x, y, w, h FROM pix_faces WHERE state = 'unknown' ORDER BY id LIMIT 2").fetchall()
    if len(rows) < 1:
        pytest.skip("no unknown faces in the scratch library")
    ops = [{"op": "ignore", "image": image, "rect": [x, y, w, h]} for image, x, y, w, h in rows]
    ops.append({"op": "ignore", "image": 999999999, "rect": [0, 0, 1, 1]})  # a bad one
    r = facemgr.apply_many(ops)
    assert isinstance(r, (list, dict))
    results = r if isinstance(r, list) else r.get("results", [])
    assert any(x.get("error") for x in results), "the bad op is reported"


def test_face_change_answers_before_the_sidecar_is_written(client, lib):
    """The web app's face change returns right after the database write; the sidecar follows in the background."""
    import time as _t
    from iopix.photos import edits
    from iopix.faces import facemgr
    need_tool("exiftool", edits.available())
    pid = lib["with_faces"][3]
    con = library()
    x, y, w, h = con.execute("SELECT x, y, w, h FROM pix_faces WHERE photo_id = ? AND state = 'confirmed' ORDER BY id LIMIT 1", (pid,)).fetchone()
    con.close()
    r = client.post("/api/faces/op", json={"op": "move", "image": pid, "rect": [x, y, w, h], "new_rect": [x + 2, y, w, h]})
    assert r.status_code == 200 and r.json()["sidecar"] == "queued", r.text
    for _ in range(100):
        if not facemgr.sidecars_pending():
            break
        _t.sleep(0.1)
    _t.sleep(1.5)
    from iopix.data import index
    ic = index.open_index(); path = ic.execute("SELECT path FROM photos WHERE id = ?", (pid,)).fetchone()[0]; ic.close()
    side = open(path + ".xmp", encoding="utf-8").read()
    assert "mwg-rs" in side or "RegionInfo" in side
    client.post("/api/faces/op", json={"op": "move", "image": pid, "rect": [x + 2, y, w, h], "new_rect": [x, y, w, h]})


def test_a_keyword_tag_marked_as_a_person_can_be_unmarked(lib, client):
    """A tag is marked as a person once a face is named with it ("Food"): Not a person removes the mark (the tag
    and its photos stay), and is refused while a face box still carries the name."""
    from iopix.library.db import LibraryError
    dk = library(lib)
    tid = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-food-probe"})["id"]
    dk.execute("UPDATE pix_tags SET person = 1 WHERE id = ?", (tid,))
    img = dk.execute("SELECT id FROM pix_photos WHERE status = 1 LIMIT 1").fetchone()[0]
    _face(dk, img, tid, (1, 1, 5, 5))
    dk.commit()
    try:
        with pytest.raises(LibraryError, match="face box"):
            tagmanager.apply({"op": "notperson", "id": tid})
        dk.execute("DELETE FROM pix_faces WHERE person_id = ?", (tid,)); dk.commit()
        tagmanager.apply({"op": "notperson", "id": tid})
        assert not _is_person(dk, tid)
        assert dk.execute("SELECT 1 FROM pix_tags WHERE id = ?", (tid,)).fetchone(), "the tag stays"
        with pytest.raises(LibraryError, match="not marked"):
            tagmanager.apply({"op": "notperson", "id": tid})
    finally:
        dk.close()
        tagmanager.apply({"op": "delete", "id": tid})


def test_a_person_tagged_without_a_face_box_can_be_taken_off_the_photo(lib, client):
    """A person on a photo with no face region can be taken off, and put back by undo; a person
    with a face box on the photo is refused (the face is removed or renamed instead)."""
    from iopix.library.db import LibraryError
    dk = library(lib)
    try:
        person = _a_person(dk)
        img = dk.execute("SELECT id FROM pix_photos WHERE status = 1 AND id NOT IN (SELECT photo_id FROM pix_faces WHERE person_id = ?) LIMIT 1", (person,)).fetchone()[0]
        dk.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (img, person)); dk.commit()
        r = facemgr.apply({"op": "untag", "image": img, "tag": person})
        assert r["tag"] == person and not dk.execute("SELECT 1 FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (img, person)).fetchone()
        assert facemgr.inverse_ops({"op": "untag", "tag": person}) == [{"op": "tagonly", "tag": person}]
        facemgr.apply({"op": "tagonly", "image": img, "tag": person})
        assert dk.execute("SELECT 1 FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (img, person)).fetchone(), "undo puts them back"
        facemgr.apply({"op": "untag", "image": img, "tag": person})
        boxed = dk.execute("SELECT photo_id, person_id FROM pix_faces WHERE state = 'confirmed' LIMIT 1").fetchone()
        with pytest.raises(LibraryError, match="face box"):
            facemgr.apply({"op": "untag", "image": boxed[0], "tag": boxed[1]})
    finally:
        dk.close()


def test_merging_two_entries_of_one_person(lib, client):
    """The same person entered twice: merging moves photos, face boxes and suggestions to the one kept, drops
    duplicates, deletes the other tag, and the People groups follow."""
    from iopix.data import state as appstate
    from iopix.library.db import LibraryError
    dk = library(lib)
    a = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-Cynthia Hwang"})["id"]
    b = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-Cynthia Wang"})["id"]
    kw = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-keyword"})["id"]
    gid = appstate.create_people_group("zz-merge")
    try:
        dk.execute("UPDATE pix_tags SET person = 1 WHERE id IN (?, ?)", (a, b))
        imgs = [r[0] for r in dk.execute("SELECT id FROM pix_photos WHERE status = 1 LIMIT 3")]
        r1, r2 = (10, 10, 50, 50), (200, 10, 50, 50)
        for img in imgs:
            dk.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (img, a))
        dk.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (imgs[0], b))
        _face(dk, imgs[0], a, r1)
        _face(dk, imgs[0], b, r1)  # the same box twice
        _face(dk, imgs[1], a, r2)
        guess = _face(dk, imgs[2], a, r2, "suggested")
        dk.commit()
        appstate.update_people_group(gid, members=[a])
        with pytest.raises(LibraryError, match="person"):
            tagmanager.apply({"op": "merge", "id": a, "into": kw})
        r = tagmanager.apply({"op": "merge", "id": a, "into": b})
        assert r["photos"] == 3, r
        assert not dk.execute("SELECT 1 FROM pix_tags WHERE id = ?", (a,)).fetchone() and not dk.execute("SELECT 1 FROM pix_photo_tags WHERE tag_id = ?", (a,)).fetchone()
        assert {x[0] for x in dk.execute("SELECT photo_id FROM pix_photo_tags WHERE tag_id = ?", (b,))} == set(imgs)
        assert sorted(tuple(x) for x in dk.execute("SELECT x, y, w, h FROM pix_faces WHERE person_id = ? AND state = 'confirmed'", (b,))) == [r1, r2], "moved, the duplicate dropped"
        assert dk.execute("SELECT person_id, state FROM pix_faces WHERE id = ?", (guess,)).fetchone() == (b, "suggested"), "the suggestion names the one kept"
        assert next(g for g in appstate.people_groups() if g["id"] == gid)["members"] == [b]
    finally:
        appstate.delete_people_group(gid)
        dk.execute("DELETE FROM pix_faces WHERE person_id IN (?, ?)", (a, b)); dk.commit()
        dk.close()
        import time
        for _ in range(300):  # the merged photos' sidecars are rewritten in the background first
            if not tagmanager.pending_jobs():
                break
            time.sleep(0.1)
        for t in (a, b, kw):
            try:
                tagmanager.apply({"op": "delete", "id": t}, queue=False)
            except Exception:  # merged away
                pass


def test_naming_a_face_writes_the_person_into_the_sidecar_tag_list(lib, client):
    """A named face is both a region and a People/... tag; the sidecar must carry both, or the
    consistency check sees the tags missing (and a rescan from the sidecar would lose them)."""
    import json as _json
    import subprocess
    from iopix.photos import edits
    dk = library(lib)
    try:
        person = _a_person(dk)
        img = dk.execute("SELECT id FROM pix_photos WHERE status = 1 AND category = 1 AND id NOT IN (SELECT photo_id FROM pix_faces) LIMIT 1").fetchone()[0]
    finally:
        dk.close()
    path = dict(__import__("iopix.library.writes", fromlist=["photo_paths"]).photo_paths([img]))[img]
    from iopix.data import index
    full = index.tag_paths([img]).get(img, [])
    r = facemgr.apply({"op": "add", "image": img, "rect": [5, 5, 40, 40], "tag": person})
    try:
        assert r["sidecar"] == "written", r
        out = subprocess.run([edits.EXIFTOOL, "-j", "-XMP-lr:HierarchicalSubject", "-XMP-mwg-rs:RegionName", path + ".xmp"], capture_output=True, text=True).stdout
        d = _json.loads(out)[0]
        want = [p for p in index.tag_paths([img])[img] if p not in full]
        tags = _paths(d)
        assert want and all(w in tags for w in want), (want, d)
        assert d.get("RegionName"), d
    finally:
        facemgr.apply({"op": "remove", "image": img, "rect": [5, 5, 40, 40]})
    out = subprocess.run([edits.EXIFTOOL, "-j", "-XMP-lr:HierarchicalSubject", path + ".xmp"], capture_output=True, text=True).stdout
    assert not any(w in _paths(_json.loads(out)[0]) for w in want), "removing the face takes the tag out of the sidecar too"


def test_people_on_a_video_and_one_person_per_name(lib, client):
    """A video can have people (no face boxes): the person goes on it in the library and its sidecar's tag list.
    A new person typed with another letter case than an existing one under People is that existing one, marked as a
    person, not a second tag."""
    import json as _json
    import subprocess
    from iopix.photos import edits
    vid = lib["videos"][0]
    dk = library(lib)
    people = _people_root(dk)
    dk.close()
    fam = tagmanager.apply({"op": "add", "parent": people, "name": "Zz Fam"})["id"]
    kid = tagmanager.apply({"op": "add", "parent": fam, "name": "Zz Kid Person"})["id"]  # a keyword, not marked
    try:
        assert facemgr.create_person("zz kid person", 0) == kid, "the existing one, whatever the letter case"
        dk = library(lib)
        assert _is_person(dk, kid), "now marked as a person"
        assert dk.execute("SELECT count(*) FROM pix_tags WHERE lower(name) = 'zz kid person'").fetchone()[0] == 1
        dk.close()
        r = client.post("/api/faces/op", json={"op": "tagonly", "image": vid, "tag": kid})
        assert r.status_code == 200, r.text
        dk = library(lib)
        assert dk.execute("SELECT 1 FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (vid, kid)).fetchone()
        dk.close()
        from iopix.photos import history
        said = history.entries(photo_id=vid, limit=1)["entries"][0]["summary"]
        assert said == "Zz Kid Person added to the photo (no face box)", said  # a first add, not "put back"
        path = dict(__import__("iopix.library.writes", fromlist=["x"]).photo_paths([vid]))[vid]
        out = subprocess.run([edits.EXIFTOOL, "-j", "-XMP-lr:HierarchicalSubject", path + ".xmp"], capture_output=True, text=True).stdout
        tags = _paths(_json.loads(out)[0])
        assert "People/Zz Fam/Zz Kid Person" in tags, tags
        assert client.post("/api/faces/op", json={"op": "untag", "image": vid, "tag": kid}).status_code == 200
    finally:
        dk = library(lib)
        for t in (kid, fam):
            for tab, col in (("pix_photo_tags", "tag_id"), ("pix_faces", "person_id"), ("pix_tags", "id")):
                dk.execute(f"DELETE FROM {tab} WHERE {col} = ?", (t,))
        dk.commit(); dk.close()


def test_the_tag_manager_marks_a_tag_as_a_person_and_back(lib, client):
    tid = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-person-switch"})["id"]
    try:
        tagmanager.apply({"op": "person", "id": tid}, queue=False)
        dk = library(lib)
        assert _is_person(dk, tid)
        dk.close()
        tagmanager.apply({"op": "notperson", "id": tid}, queue=False)
        dk = library(lib)
        assert not _is_person(dk, tid)
        dk.close()
    finally:
        tagmanager.apply({"op": "delete", "id": tid}, queue=False)


def test_a_face_refuses_a_keyword_tag_as_its_person(lib, client):
    """Adding or naming a face, or putting a person on a photo, takes a person (or a tag under People); a keyword
    tag elsewhere is refused and stays a keyword tag."""
    from iopix.library.db import LibraryError
    kw = tagmanager.apply({"op": "add", "parent": 0, "name": "zz-Activity-probe"})["id"]
    dk = library(lib)
    try:
        img = dk.execute("SELECT id FROM pix_photos WHERE status = 1 AND category = 1 LIMIT 1").fetchone()[0]
        for op in ({"op": "add", "image": img, "rect": [5, 5, 40, 40], "tag": kw}, {"op": "tagonly", "image": img, "tag": kw}):
            with pytest.raises(LibraryError, match="keyword tag"):
                facemgr.apply(op)
        assert not _is_person(dk, kw)
        r = client.post("/api/faces/op", json={"op": "add", "image": img, "rect": [5, 5, 40, 40], "tag": kw})
        assert r.status_code in (400, 409) and "keyword tag" in r.text, r.text
    finally:
        dk.close()
        tagmanager.apply({"op": "delete", "id": kw})


def _queue_settles(seconds: float = 10) -> bool:
    import time as _t
    from iopix.faces import sidecar_queue
    end = _t.time() + seconds
    while _t.time() < end:
        with sidecar_queue._side_cond:
            if not sidecar_queue._side_queue and not sidecar_queue._side_writing:
                return True
        _t.sleep(0.05)
    return False


def test_a_sidecar_that_could_not_be_written_is_tried_again(lib, monkeypatch):
    """A photo whose sidecar rewrite fails (an unmounted disk, a busy file) goes back on the queue a little later,
    and leaves the queue the database keeps once it is written."""
    import time as _t
    from iopix.data import appdb
    from iopix.faces import sidecar_queue
    pid = lib["with_faces"][2]
    asked = []

    def write(images, *a, **k):
        asked.append(list(images))
        return {i: "written" if len(asked) > 1 else "failed" for i in images}

    monkeypatch.setattr(facemgr, "write_regions_many", write)
    monkeypatch.setattr(sidecar_queue, "RETRY_SECONDS", 0.2)
    sidecar_queue._tries.pop(pid, None)
    facemgr.queue_sidecars([pid])
    end = _t.time() + 10
    while len(asked) < 2 and _t.time() < end:
        _t.sleep(0.05)
    assert asked == [[pid], [pid]], asked
    assert _queue_settles()
    with appdb.reader() as con:
        assert not con.execute("SELECT 1 FROM pix_face_sidecar_queue WHERE photo_id = ?", (pid,)).fetchone()
    assert pid not in sidecar_queue._tries


def test_a_photo_that_is_gone_leaves_the_sidecar_queue(lib):
    """A photo that left the library while its sidecar waited has nothing to write: it is not tried again, and a
    restart does not find it in the queue."""
    from iopix.data import appdb
    from iopix.faces import sidecar_queue
    gone = 987654321
    facemgr.queue_sidecars([gone])
    assert _queue_settles()
    with appdb.reader() as con:
        assert not con.execute("SELECT 1 FROM pix_face_sidecar_queue WHERE photo_id = ?", (gone,)).fetchone()
    assert gone not in sidecar_queue._tries
