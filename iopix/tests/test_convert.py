"""The one-time conversion of a library made by an earlier ioPix (iopix/library/convert.py), on a database of its
own built the way that version left it: every photo, folder and tag keeps its id, faces become rows with numbers,
a date's precision moves from a tag to the photo, the old trash moves to the new one, and a run that is cut short
starts again."""
import datetime
import json
import time

import pytest

import mariadb
from iopix import config
from iopix.data import appdb
from iopix.library import convert, tables
from iosuite_shared import db as shared_db, schema
from helpers import pixsetting

# the library tables as they were before schema 3: a copy kept here, since nothing else knows them any more
OLD = {
    "pix_album_roots": "id INT AUTO_INCREMENT PRIMARY KEY, label TEXT, status INT, type INT, identifier TEXT, specificPath TEXT, caseSensitivity INT",
    "pix_folders": "id INT AUTO_INCREMENT PRIMARY KEY, albumRoot INT, relativePath VARCHAR(700) COLLATE utf8mb4_bin, date VARCHAR(32), caption TEXT, collection TEXT, icon BIGINT, "
                   "modificationDate VARCHAR(32), UNIQUE KEY uq_pix_folders_path (albumRoot, relativePath)",
    "pix_photos": "id BIGINT AUTO_INCREMENT PRIMARY KEY, album INT, name VARCHAR(500) COLLATE utf8mb4_bin, status INT, category INT, modificationDate VARCHAR(32), fileSize BIGINT, "
                  "uniqueHash VARCHAR(128), manualOrder BIGINT, UNIQUE KEY uq_pix_photos_name (album, name), INDEX idx_pix_photos_hash (uniqueHash)",
    "pix_photo_information": "imageid BIGINT PRIMARY KEY, rating INT, creationDate VARCHAR(32), digitizationDate VARCHAR(32), orientation INT, width INT, height INT, format VARCHAR(64), "
                             "colorDepth INT, colorModel INT, timeZone INT",
    "pix_photo_metadata": "imageid BIGINT PRIMARY KEY, make TEXT, model TEXT, lens TEXT, aperture DOUBLE, focalLength DOUBLE, focalLength35 DOUBLE, exposureTime DOUBLE, exposureProgram INT, "
                          "exposureMode INT, sensitivity INT, flash INT, whiteBalance INT, whiteBalanceColorTemperature INT, meteringMode INT, subjectDistance DOUBLE, subjectDistanceCategory INT",
    "pix_photo_positions": "imageid BIGINT PRIMARY KEY, latitude TEXT, latitudeNumber DOUBLE, longitude TEXT, longitudeNumber DOUBLE, altitude DOUBLE, orientation DOUBLE, tilt DOUBLE, "
                           "roll DOUBLE, accuracy DOUBLE, description TEXT",
    "pix_video_metadata": "imageid BIGINT PRIMARY KEY, aspectRatio TEXT, audioBitRate TEXT, audioChannelType TEXT, audioCompressor TEXT, duration TEXT, frameRate TEXT, exposureProgram INT, videoCodec TEXT",
    "pix_comments": "id BIGINT AUTO_INCREMENT PRIMARY KEY, imageid BIGINT, type INT, language VARCHAR(128), author TEXT, date VARCHAR(32), comment MEDIUMTEXT, INDEX idx_pix_comments_image (imageid)",
    "pix_copyright": "id BIGINT AUTO_INCREMENT PRIMARY KEY, imageid BIGINT, property TEXT, value TEXT, extraValue TEXT, INDEX idx_pix_copyright_image (imageid)",
    "pix_photo_properties": "imageid BIGINT, property VARCHAR(255), value TEXT, UNIQUE KEY uq_pix_photo_properties_image_property (imageid, property)",
    "pix_photo_tags": "imageid BIGINT, tagid INT, PRIMARY KEY (imageid, tagid), INDEX idx_pix_photo_tags_tag (tagid)",
    "pix_face_regions": "imageid BIGINT, tagid INT, property VARCHAR(255), value TEXT, INDEX idx_pix_face_regions_image (imageid), INDEX idx_pix_face_regions_tag (tagid)",
    "pix_photo_relations": "subject BIGINT, object BIGINT, type INT, UNIQUE KEY uq_pix_photo_relations (subject, object, type), INDEX idx_pix_photo_relations_object (object)",
    "pix_tags": "id INT AUTO_INCREMENT PRIMARY KEY, pid INT, name VARCHAR(500), icon BIGINT, iconkde TEXT, UNIQUE KEY uq_pix_tags_name (name, pid)",
    "pix_tag_properties": "tagid INT, property VARCHAR(255), value TEXT, INDEX idx_pix_tag_properties_tag (tagid)",
    "pix_library_settings": "keyword VARCHAR(191), value TEXT, UNIQUE KEY uq_pix_library_settings_keyword (keyword)",
}
RECORDED = "/recorded/photos"


def _rect(x, y, w=30, h=40):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}"/>'


def _old_library(con, version: int = 2, roots=((1, "Photos", RECORDED),), hash_version: str = "3"):
    """The database as an ioPix of schema `version` left it: its own tables as they are today, the library in the
    old ones, filled with one of everything the conversion has to carry over."""
    new = set(tables.tables())
    for name, (_cols, ddl) in appdb.TABLES.items():
        if name not in new:
            con.execute(ddl)
    for name, cols in OLD.items():
        con.execute(f"CREATE TABLE {name} ({cols})")
    con.raw.cursor().execute("SET SESSION sql_mode = CONCAT(@@sql_mode, ',NO_AUTO_VALUE_ON_ZERO')")  # the old tag tree had a row 0
    many = con.executemany
    many("INSERT INTO pix_album_roots VALUES (?, ?, 0, 1, ?, ?, 0)", [(rid, label, "volumeid:?uuid=abc", path) for rid, label, path in roots])
    many("INSERT INTO pix_library_settings VALUES (?, ?)", [("uniqueHashVersion", hash_version), ("DBVersion", "16")])
    many("INSERT INTO pix_folders VALUES (?,?,?,?,?,?,?,?)", [
        (1, 1, "/", "2020-01-01", None, None, None, None),
        (2, 1, "/2021/Trip", "2021-07-04", "Trip caption", "Holidays", 11, "2021-07-05T10:00:00.000"),
        (3, 1, "/odd", "no date at all", None, "", None, None)])
    many("INSERT INTO pix_tags (id, pid, name, icon) VALUES (?,?,?,?)", [
        (0, -1, "_root_", None), (1, 0, "People", None), (2, 1, "Ann", 11), (3, 1, "Ben", None),
        (4, 1, "Unknown", None), (5, 1, "Unconfirmed", None), (6, 1, "Ignored", None),
        (7, 0, "Where", None), (8, 7, "Belgium", None),
        (9, 0, "Date approximate", None), (10, 9, "Year only", None), (11, 9, "Month and year", None), (12, 9, "Unknown", None),
        (13, 5, "Kept", None), (14, 4, "Ann", None),  # tags someone put under the special ones: they move up, the second beside its namesake
        (20, 0, "_Internal_", None), (21, 20, "Color Label Red", None), (22, 20, "Pick Label Accepted", None)])
    many("INSERT INTO pix_tag_properties VALUES (?,?,?)", [
        (1, "person", None), (2, "person", "Ann"), (2, "faceEngineId", "x"), (4, "person", None), (4, "unknownPerson", None), (4, "internalTag", None),
        (5, "unconfirmedPerson", None), (5, "internalTag", None), (6, "ignoredPerson", None), (6, "internalTag", None),
        (20, "internalTag", None), (21, "internalTag", None), (22, "internalTag", None)])
    many("INSERT INTO pix_photos (id, album, name, status, category, modificationDate, fileSize, uniqueHash) VALUES (?,?,?,?,?,?,?,?)", [
        (11, 2, "a.jpg", 1, 1, "2021-07-05T10:00:00.123", 1000, "h11"),
        (12, 2, "b.mp4", 1, 2, "2021-07-05T11:00:00.000", 2000, "h12"),
        (13, None, "gone.jpg", 3, 1, "2021-07-05T12:00:00.000", 3000, "h13"),     # in the old trash, with its record
        (14, None, "vanished.jpg", 3, 1, None, 4000, "h14"),                      # its file went away: no record
        (15, 3, "a_v1.jpg", 1, 1, "2021-07-06T10:00:00.000", 5000, "h15"),
        (16, 3, "hidden.jpg", 2, 1, "2021-07-06T10:00:00.000", 6000, "h16")])     # a status ioPix never showed
    many("INSERT INTO pix_photo_information (imageid, rating, creationDate, orientation, width, height, format, colorDepth, colorModel) VALUES (?,?,?,?,?,?,?,8,5)", [
        (11, 4, "2021-07-04T10:20:30.000", 6, 4000, 3000, "JPG"), (12, -1, "0000-00-00T00:00:00", None, 1920, 1080, "MP4"),
        (15, 0, "2021-07-04T10:20:30", 1, 4000, 3000, "JPG")])
    many("INSERT INTO pix_comments (imageid, type, language, author, date, comment) VALUES (?,?,?,?,NULL,?)", [
        (11, 1, "x-default", "Bob", "Another author's caption"), (11, 1, "x-default", None, "A caption"), (11, 1, "fr-FR", None, "Une légende"),
        (11, 3, "x-default", None, "  A title  "), (11, 2, "x-default", None, "A headline"), (12, 1, "x-default", "", "   ")])
    con.execute("INSERT INTO pix_photo_metadata (imageid, make, model, lens, aperture, focalLength, focalLength35, exposureTime, exposureProgram, sensitivity, flash, whiteBalance, meteringMode) "
                "VALUES (11, 'Canon', 'EOS', '50mm', 2.8, 50, 80, 0.01, 2, 400, 16, 0, 5)")
    many("INSERT INTO pix_photo_positions (imageid, latitude, latitudeNumber, longitude, longitudeNumber, altitude, orientation, accuracy) VALUES (?,?,?,?,?,?,?,?)", [
        (11, "50,51.0N", 50.85, "4,21.0E", 4.35, 13, 180, 2), (12, None, None, None, None, None, None, None)])
    con.execute("INSERT INTO pix_video_metadata (imageid, aspectRatio, audioCompressor, duration, frameRate, videoCodec) VALUES (12, '1.7778', 'aac', '12345', '29.97', 'h264')")
    con.execute("INSERT INTO pix_copyright (imageid, property, value, extraValue) VALUES (11, 'creator', 'Alex', NULL)")
    many("INSERT INTO pix_photo_properties VALUES (?,?,?)", [(11, "p", "v"), (99, "of no photo", "x")])
    many("INSERT INTO pix_photo_tags VALUES (?,?)", [(11, 2), (11, 8), (11, 10), (11, 21), (11, 4), (12, 11), (12, 12), (15, 13), (15, 14), (99, 8)])
    many("INSERT INTO pix_face_regions VALUES (?,?,?,?)", [
        (11, 2, "tagRegion", _rect(10, 20)), (11, 2, "tagRegion", _rect(10, 20)), (11, 2, "faceToTrain", _rect(10, 20)),
        (11, 4, "autodetectedFace", _rect(100, 20)),
        (11, 3, "autodetectedFace", _rect(200, 20)), (11, 5, "autodetectedPerson", "3,autodetectedFace," + _rect(200, 20)),
        (11, 6, "ignoredFace", _rect(300, 20)),
        (12, 3, "tagRegion", _rect(5, 6, 7, 8)), (99, 2, "tagRegion", _rect(1, 1))])
    many("INSERT INTO pix_photo_relations VALUES (?,?,?)", [(15, 11, 1), (15, 15, 1), (11, 15, 2), (15, 99, 1)])
    undo = {"lossless": {"width": 4000, "height": 3000, "orientation": 6, "fileSize": 1000,
                         "regions": [[2, "tagRegion", _rect(10, 20)], [4, "autodetectedFace", _rect(100, 20)], [5, "autodetectedPerson", "3,autodetectedFace," + _rect(200, 20)]]}}
    con.execute("INSERT INTO pix_photo_history (id, photo_id, created_at, user_name, action, summary, details, undo_values) VALUES (1, 11, 1, 'alex', 'lossless', 'Rotated', '{}', ?)", (json.dumps(undo),))
    cur = con.raw.cursor()
    schema.ensure_version_table(cur, appdb.PREFIX)
    schema.record_version(cur, appdb.PREFIX, version)
    con.commit()


def _old_trash(root):
    """A photo in the old trash with its sidecar and record, and a file there whose record names a photo that is in
    the library (it is nobody's: it stays)."""
    files, info = root / ".dtrash" / "files", root / ".dtrash" / "info"
    files.mkdir(parents=True); info.mkdir()
    (files / "gone.jpg").write_bytes(b"jpeg"); (files / "gone.jpg.xmp").write_text("<x/>")
    (info / "gone.dtrashinfo").write_text(json.dumps({"path": RECORDED + "/2021/Trip/gone.jpg", "deletiontimestamp": "2022-03-04T05:06:07", "imageid": "13"}))
    (files / "stray.jpg").write_bytes(b"jpeg")
    (info / "stray.dtrashinfo").write_text(json.dumps({"path": RECORDED + "/2021/Trip/stray.jpg", "deletiontimestamp": "2022-03-04T05:06:07", "imageid": "11"}))


@pytest.fixture
def old(tmp_path):
    """A connection to a database of its own for one conversion, and the folder its library is on."""
    con = appdb.connect(cfg=mariadb.fresh_database("iopix_test_convert"))
    root = tmp_path / "lib"
    root.mkdir()
    (config.DATA_DIR / convert.COPY).unlink(missing_ok=True)
    try:
        yield con, root
    finally:
        con.close()
        (config.DATA_DIR / convert.COPY).unlink(missing_ok=True)
        pixsetting("ALBUM_ROOTS", "")
        with appdb.writer() as own:
            own.execute("DELETE FROM pix_state WHERE name = ?", (convert.REWRITE,))


def _all(con, sql, params=()):
    return [tuple(r) for r in con.execute(sql, params).fetchall()]


def _tables(con) -> set:
    return {r[0] for r in con.execute("SHOW TABLES")}


def test_a_library_of_before_keeps_everything_in_the_new_tables(old):
    con, root = old
    _old_library(con, version=1)
    _old_trash(root)
    pixsetting("ALBUM_ROOTS", json.dumps({RECORDED + "/": str(root)}))  # where Settings said that recorded folder is here
    appdb.ensure_schema(con)

    if appdb.dump_tool():
        copy = (config.DATA_DIR / convert.COPY).read_text(errors="replace")
        assert all(f"CREATE TABLE `{t}`" in copy for t in (convert.MARK, "pix_photos", "pix_face_regions", "pix_tag_properties")), "the library as it was is kept in the data folder"
        assert "a_v1.jpg" in copy and "CREATE TABLE `pix_roots`" not in copy and "pix_ai_" not in copy, "its rows, and nothing but the library"
    names = _tables(con)
    assert not [t for t in names if t.startswith("pix_old_")] and not names & {convert.MARK, *convert.OLD_ONLY}, "the old tables are gone"
    assert set(tables.tables()) <= names
    assert schema.current_version(con.raw.cursor(), appdb.PREFIX) == appdb.SCHEMA_VERSION
    assert _all(con, "SELECT id, path, label FROM pix_roots") == [(1, str(root), "Photos")], "the folder is where Settings said it is"
    assert not shared_db.get_setting("ALBUM_ROOTS", "", config.APP), "and that mapping is no setting any more"
    assert _all(con, "SELECT id, root_id, path, date, caption, category, cover_id FROM pix_folders ORDER BY id") == [
        (1, 1, "/", "2020-01-01T00:00:00.000", None, None, None), (2, 1, "/2021/Trip", "2021-07-04T00:00:00.000", "Trip caption", "Holidays", 11),
        (3, 1, "/odd", None, None, None, None)]

    # tags: the three special face tags, the date marks and the labels are gone; a person is a tag marked as one
    assert _all(con, "SELECT id, parent_id, name, cover_id, person FROM pix_tags ORDER BY id") == [
        (1, 0, "People", None, 0), (2, 1, "Ann", 11, 1), (3, 1, "Ben", None, 1), (7, 0, "Where", None, 0), (8, 7, "Belgium", None, 0),
        (13, 1, "Kept", None, 0), (14, 1, "Ann (14)", None, 0)]
    assert _all(con, "SELECT photo_id, tag_id FROM pix_photo_tags ORDER BY photo_id, tag_id") == [(11, 2), (11, 8), (12, 3), (15, 13), (15, 14)]

    # photos: one row each, same ids
    local = datetime.datetime(2021, 7, 5, 10, 0, 0)
    stamp = int(time.mktime(local.timetuple())) * 1000 + 123
    cols = "id, folder_id, name, status, category, file_time, file_size, fingerprint, rating, taken_at, taken_precision, orientation, width, height, format, title, caption"
    rows = {r[0]: r for r in _all(con, f"SELECT {cols} FROM pix_photos ORDER BY id")}
    assert sorted(rows) == [11, 12, 13, 14, 15, 16]
    assert rows[11] == (11, 2, "a.jpg", 1, 1, stamp, 1000, "h11", 4, "2021-07-04T10:20:30.000", 2, 6, 4000, 3000, "JPG", "A title", "A caption")
    assert rows[12][8:11] == (None, None, 3) and rows[12][4] == 2 and rows[12][15:] == (None, None), "no rating, no date, the vaguest of its two marks, no empty caption"
    assert rows[13][1:4] == (None, "gone.jpg", 3) and rows[14][1:4] == (None, "vanished.jpg", 3) and rows[14][5] is None
    assert rows[15][8:11] == (0, "2021-07-04T10:20:30.000", None)
    assert rows[16][1:4] == (None, "hidden.jpg", 3), "a photo ioPix never showed is out of the library, its row kept"
    assert _all(con, "SELECT photo_id, make, model, lens, aperture, focal_length, focal_length_35, exposure_time, exposure_program, sensitivity, flash, white_balance, metering_mode FROM pix_photo_camera") == [
        (11, "Canon", "EOS", "50mm", 2.8, 50.0, 80.0, 0.01, 2, 400, 16, 0, 5)]
    assert _all(con, "SELECT photo_id, latitude, longitude, altitude, direction, accuracy FROM pix_photo_positions") == [(11, 50.85, 4.35, 13.0, 180.0, 2.0)]
    assert _all(con, "SELECT photo_id, aspect_ratio, audio_codec, duration, frame_rate, video_codec FROM pix_photo_video") == [(12, 1.7778, "aac", 12345, 29.97, "h264")]
    assert _all(con, "SELECT photo_id, property, value, extra FROM pix_photo_credits") == [(11, "creator", "Alex", None)]
    assert _all(con, "SELECT photo_id, property, value FROM pix_photo_properties") == [(11, "p", "v")]
    assert _all(con, "SELECT photo_id, original_id FROM pix_photo_versions") == [(15, 11)]

    # faces: one row each, in numbers; the second row of a suggestion and the training mark are no faces
    assert _all(con, "SELECT photo_id, person_id, x, y, w, h, state FROM pix_faces ORDER BY photo_id, x") == [
        (11, 2, 10, 20, 30, 40, "confirmed"), (11, None, 100, 20, 30, 40, "unknown"), (11, 3, 200, 20, 30, 40, "suggested"),
        (11, None, 300, 20, 30, 40, "ignored"), (12, 3, 5, 6, 7, 8, "confirmed")]
    undo = json.loads(_all(con, "SELECT undo_values FROM pix_photo_history WHERE id = 1")[0][0])
    assert undo["lossless"]["regions"] == [[2, 10, 20, 30, 40, "confirmed"], [None, 100, 20, 30, 40, "unknown"]] and undo["lossless"]["width"] == 4000

    # the sidecars that still list a date keyword are written again once the app runs
    assert json.loads(_all(con, "SELECT value FROM pix_state WHERE name = ?", (convert.REWRITE,))[0][0]) == [11, 12]

    # the old trash: the photo, its sidecar and when it went; a file that is no trashed photo's stays
    held = root / ".trash" / "13"
    assert (held / "gone.jpg").read_bytes() == b"jpeg" and (held / "gone.jpg.xmp").exists()
    assert _all(con, "SELECT photo_id, root_id, folder, name, trashed_at FROM pix_trash") == [(13, 1, "/2021/Trip", "gone.jpg", "2022-03-04T05:06:07.000")]
    assert sorted(p.name for p in (root / ".dtrash" / "files").iterdir()) == ["stray.jpg"] and (root / ".dtrash" / "info" / "stray.dtrashinfo").exists()

    # a second start finds nothing to do
    before = {t: _all(con, f"SELECT count(*) FROM {t}")[0][0] for t in tables.tables()}
    appdb.ensure_schema(con)
    assert {t: _all(con, f"SELECT count(*) FROM {t}")[0][0] for t in tables.tables()} == before


@pytest.mark.parametrize("cut", ["_history_faces", "sweep"])
def test_a_conversion_cut_short_starts_again(old, monkeypatch, cut):
    """Stopped in the middle (the old tables already moved aside), or right after its last step (the old tables not
    yet swept): the next start ends with the same library."""
    con, root = old
    _old_library(con)
    real = getattr(convert, cut)

    def stop(*a, **k):
        raise RuntimeError("the power went")
    monkeypatch.setattr(convert, cut, stop)
    with pytest.raises(RuntimeError):
        appdb.ensure_schema(con)
    con.rollback()
    assert schema.current_version(con.raw.cursor(), appdb.PREFIX) == 2
    assert convert.pending(con) is (cut == "_history_faces")
    copy = config.DATA_DIR / convert.COPY
    before = copy.read_bytes() if copy.exists() else None
    monkeypatch.setattr(convert, cut, real)
    appdb.ensure_schema(con)
    assert (copy.read_bytes() if copy.exists() else None) == before, "the copy stays the library as it was, not as the cut left it"
    names = _tables(con)
    assert not [t for t in names if t.startswith("pix_old_")] and not names & {convert.MARK, *convert.OLD_ONLY}
    assert schema.current_version(con.raw.cursor(), appdb.PREFIX) == 3
    assert [r[0] for r in _all(con, "SELECT id FROM pix_photos ORDER BY id")] == [11, 12, 13, 14, 15, 16]
    assert len(_all(con, "SELECT id FROM pix_faces")) == 5 and len(_all(con, "SELECT id FROM pix_tags")) == 10, "nothing twice, nothing lost (the labels stay: only a library of before schema 2 loses them)"
    assert _all(con, "SELECT path FROM pix_roots") == [(str(config.PHOTOS_ROOT),)], "a library of one folder with no saved path is on the configured photos folder"


def test_a_server_without_the_dump_tool_converts_all_the_same(old, monkeypatch):
    con, _root = old
    _old_library(con)
    monkeypatch.setattr(appdb, "dump_tool", lambda: None)
    appdb.ensure_schema(con)
    assert not (config.DATA_DIR / convert.COPY).exists()
    assert schema.current_version(con.raw.cursor(), appdb.PREFIX) == 3 and not convert.pending(con)


def test_two_library_folders_keep_their_recorded_paths_and_other_fingerprints_are_taken_again(old):
    con, root = old
    _old_library(con, roots=((1, "Photos", "/mnt/a/"), (2, "More", "/mnt/b")), hash_version="2")
    pixsetting("ALBUM_ROOTS", json.dumps({"/mnt/b": str(root)}))
    appdb.ensure_schema(con)
    assert _all(con, "SELECT id, path, label FROM pix_roots ORDER BY id") == [(1, "/mnt/a", "Photos"), (2, str(root), "More")]
    assert set(_all(con, "SELECT fingerprint, file_time FROM pix_photos")) == {(None, None)}, "fingerprints taken another way: the file scanner reads every file again"


def test_an_old_face_row_becomes_a_face():
    special = {"unknown": 4, "ignored": 6, "all": {4, 5, 6}}
    assert convert.face_of(2, "tagRegion", _rect(-3, 0, 5, 6), special) == (2, -3, 0, 5, 6, "confirmed")
    assert convert.face_of(4, "autodetectedFace", _rect(1, 2), special) == (None, 1, 2, 30, 40, "unknown")
    assert convert.face_of(2, "autodetectedFace", _rect(1, 2), special) == (2, 1, 2, 30, 40, "suggested")
    assert convert.face_of(6, "ignoredFace", _rect(1, 2), special) == (None, 1, 2, 30, 40, "ignored")
    for tag, prop, value in ((5, "autodetectedPerson", "2,autodetectedFace," + _rect(1, 2)), (2, "faceToTrain", _rect(1, 2)), (4, "tagRegion", _rect(1, 2)),
                             (2, "tagRegion", "no rectangle"), (2, "tagRegion", None)):
        assert convert.face_of(tag, prop, value, special) is None, (tag, prop)


def test_sidecars_that_listed_a_date_keyword_are_written_again(client, lib):
    """Once the app runs: the photos whose precision came from a "Date approximate" tag have that keyword taken out of
    their sidecars (a later read of the sidecar would bring it back as a tag), and the list is done with."""
    import subprocess
    from iopix.photos import edits
    from test_metadata_roundtrip import _photo, _read
    p = _photo(lib)
    side = p["path"] + ".xmp"
    subprocess.run([edits.EXIFTOOL, "-q", "-overwrite_original", "-XMP-lr:HierarchicalSubject+=Date approximate|Year only", "-XMP-dc:Subject+=Year only", side], check=True)
    assert "Date approximate|Year only" in str(_read(side, "-XMP-lr:HierarchicalSubject"))
    with appdb.writer() as con:
        con.execute("REPLACE INTO pix_state (name, value) VALUES (?, ?)", (convert.REWRITE, json.dumps([p["id"], 999999999])))
    convert.finish()
    now = _read(side, "-XMP-lr:HierarchicalSubject", "-XMP-dc:Subject")
    assert "Year only" not in str(now), now
    with appdb.reader() as con:
        assert not con.execute("SELECT 1 FROM pix_state WHERE name = ?", (convert.REWRITE,)).fetchone(), "nothing left to write again"
    convert.finish()  # and nothing to do the next time
