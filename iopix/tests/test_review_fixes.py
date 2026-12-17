"""Fixes from the code review: writes that must never wipe a photo's rows, how a sidecar is named, and which people
a sync from the sidecar leaves alone."""

import pytest

from iopix.library.db import LibraryError
from helpers import library


def test_a_failed_metadata_read_changes_nothing(client, lib, monkeypatch):
    """exiftool giving nothing back (a dropped mount, a timeout) must not rewrite the photo's rows from an empty record."""
    from iopix.photos import metaedit, scanner
    pid = lib["with_tags"][0] if lib.get("with_tags") else lib["ids"][0]
    con = library(lib)
    try:
        before = con.execute("SELECT count(*) FROM ImageTags WHERE imageid = ?", (pid,)).fetchone()[0]
        comments = con.execute("SELECT count(*) FROM ImageComments WHERE imageid = ?", (pid,)).fetchone()[0]
    finally:
        con.close()
    real_exif = scanner._exif
    monkeypatch.setattr(scanner, "_exif", lambda paths: {})
    with pytest.raises(LibraryError):
        metaedit.reread(pid)
    monkeypatch.setattr(scanner, "_exif", real_exif)
    con = library(lib)
    try:
        assert con.execute("SELECT count(*) FROM ImageTags WHERE imageid = ?", (pid,)).fetchone()[0] == before
        assert con.execute("SELECT count(*) FROM ImageComments WHERE imageid = ?", (pid,)).fetchone()[0] == comments
    finally:
        con.close()

    def boom(*a, **k):
        raise OSError("exiftool: no such file")
    monkeypatch.setattr("subprocess.run", boom)
    with pytest.raises(LibraryError):
        scanner.read(["/nowhere/x.jpg"])


def test_sidecar_naming(tmp_path):
    from iopix.photos import edits
    photo = tmp_path / "IMG_1.jpg"; photo.write_bytes(b"x")
    assert edits.sidecar_path(str(photo)) == str(photo) + ".xmp", "a new sidecar is named after the whole file name"
    (tmp_path / "IMG_1.xmp").write_text("<x/>")
    assert edits.sidecar_path(str(photo)) == str(tmp_path / "IMG_1.xmp"), "one named without the extension is used when it is there"
    (tmp_path / "IMG_1.cr2").write_bytes(b"y")
    assert edits.sidecar_path(str(photo)) == str(photo) + ".xmp", "IMG_1.xmp would be shared with IMG_1.cr2: not this photo's"
    (tmp_path / "IMG_1.jpg.xmp").write_text("<x/>")
    assert edits.sidecar_path(str(photo)) == str(photo) + ".xmp", "the full name wins when both exist"


def test_only_people_with_a_face_box_are_protected_by_the_sync(client, lib):
    """A person tagged without a face box (a video, or a tag-only person) syncs like any keyword; one with a box stays."""
    from iopix.photos import consistency
    con = library(lib)
    try:
        boxed = con.execute("SELECT imageid, tagid FROM ImageTagProperties WHERE property = 'tagRegion' LIMIT 1").fetchone()
        if not boxed:
            pytest.skip("no named face in the scratch library")
        pid, tid = boxed
        path = con.execute("SELECT name FROM Tags WHERE id = ?", (tid,)).fetchone()[0]
        with_box = {r[0] for r in con.execute("SELECT DISTINCT imageid FROM ImageTagProperties")}
        other = next(i for i in lib["ids"] if i != pid and i not in with_box)  # a photo with no face box at all
        con.execute("INSERT OR IGNORE INTO ImageTags (imageid, tagid) VALUES (?, ?)", (other, tid)); con.commit()  # the same person, no box
    finally:
        con.close()
    b = consistency._boxed_people([pid, other])
    assert any(p.endswith(path) for p in b.get(pid, ())), "the person with the box is protected on that photo"
    assert not b.get(other), "the same person without a box is an ordinary tag on the other photo"
    con = library(lib); con.execute("DELETE FROM ImageTags WHERE imageid = ? AND tagid = ?", (other, tid)); con.commit(); con.close()
