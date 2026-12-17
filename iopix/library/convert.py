"""One-time conversions of a library made by an earlier ioPix.

Each runs once, from appdb.ensure_schema, on the database as that version left it. Nothing else in ioPix knows the
old tables, and this module can be deleted once every install has started with it.

- alone():         before schema 2 the library was shared with digiKam: what was only there for that goes.
- to_own_tables(): before schema 3 the library sat in tables shaped like digiKam's (a table of album roots with
                   volume identifiers, dates as text, a photo's rating and date in one table and its caption in
                   another, faces as XML on special tags). They become the tables of library/tables.py; every
                   photo, folder and tag keeps its id.
- keep_a_copy():   before either: a dump of the library's tables as they are, in the data folder.
- old_trash():     what is in a library folder's .dtrash moves to its .trash, with its records in pix_trash.
- finish():        once the app runs: the sidecars that still list a "Date approximate" keyword are written again.
"""
import datetime as _dt
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path

from iosuite_shared import db as shared_db
from iopix import config
from iopix.library import tables

log = logging.getLogger("iopix.library.convert")
MARK = "pix_album_roots"  # how an unconverted library is known: this table goes at the moment the new tables hold everything
OLD_ONLY = ("pix_photo_information", "pix_photo_metadata", "pix_video_metadata", "pix_comments", "pix_copyright", "pix_face_regions",
            "pix_photo_relations", "pix_tag_properties", "pix_library_settings")
RESHAPED = ("pix_folders", "pix_photos", "pix_photo_positions", "pix_photo_tags", "pix_photo_properties", "pix_tags")
NEW_ONLY = ("pix_roots", "pix_photo_camera", "pix_photo_video", "pix_photo_credits", "pix_faces", "pix_photo_versions", "pix_trash")
RECT = re.compile(r'x="(-?\d+)" y="(-?\d+)" width="(\d+)" height="(\d+)"')
PRECISION = {"Month and year": 1, "Year only": 2, "Unknown": 3}  # the tags under "Date approximate" -> pix_photos.taken_precision
REWRITE = "sidecars_without_date_tags"  # pix_state: the photos whose sidecars finish() writes again
COPY = "library-before-own-tables.sql"  # in the data folder: the library's tables as they were (keep_a_copy)


def _names(con) -> set:
    return {r[0] for r in con.execute("SHOW TABLES")}


def _old(table: str) -> str:
    return "pix_old_" + table[4:]


def pending(con) -> bool:
    """Whether the library is still in the tables of before schema 3."""
    return MARK in _names(con)


def sweep(con):
    """What a finished conversion leaves behind: the old tables and the setting that mapped recorded paths. Also run
    by a start that follows a conversion cut short right after its last step."""
    for t in (*(_old(t) for t in RESHAPED), *OLD_ONLY):
        con.execute(f"DROP TABLE IF EXISTS {t}")
    shared_db.set_setting("ALBUM_ROOTS", None, config.APP)


# ---- before schema 2
def alone(con):
    """digiKam's bookkeeping tags (pick and colour labels, version marks) leave the tag tree with their
    assignments, the tables of the sync are dropped, and the stored connection settings are removed."""
    kept = "'person', 'unknownPerson', 'unconfirmedPerson', 'ignoredPerson'"
    own = [r[0] for r in con.execute(
        "SELECT DISTINCT tagid FROM pix_tag_properties WHERE property = 'internalTag' "
        f"AND tagid NOT IN (SELECT tagid FROM pix_tag_properties WHERE property IN ({kept}))")]
    if own:
        ids = ",".join(str(int(i)) for i in own)
        parents = [r[0] for r in con.execute(f"SELECT DISTINCT pid FROM pix_tags WHERE id IN ({ids}) AND pid NOT IN ({ids}) AND pid != 0")]
        for table in ("pix_photo_tags", "pix_face_regions", "pix_tag_properties"):
            con.execute(f"DELETE FROM {table} WHERE tagid IN ({ids})")
        con.execute(f"DELETE FROM pix_tags WHERE id IN ({ids})")
        for pid in parents:  # the folder those tags sat in, once it is empty and holds no photos
            if not con.execute("SELECT 1 FROM pix_tags WHERE pid = ?", (pid,)).fetchone() \
                    and not con.execute("SELECT 1 FROM pix_photo_tags WHERE tagid = ?", (pid,)).fetchone():
                con.execute("DELETE FROM pix_tag_properties WHERE tagid = ?", (pid,))
                con.execute("DELETE FROM pix_tags WHERE id = ?", (pid,))
        log.info("library: %d bookkeeping tags of digiKam's removed", len(own))
    con.execute("DROP TABLE IF EXISTS pix_pending_edits")
    con.execute("DROP TABLE IF EXISTS pix_photo_identity")
    if "pix_library_info" in _names(con):
        con.execute("DELETE FROM pix_library_info WHERE name NOT IN ('version', 'changed')")
    if "pix_state" in _names(con):
        con.execute("DELETE FROM pix_state WHERE name = 'digikam_closed_until'")
    for name in ("DIGIKAM_DB_TYPE", "DIGIKAM_DB_DIR", "DIGIKAM_DB_HOST", "DIGIKAM_DB_PORT", "DIGIKAM_DB_NAME", "DIGIKAM_DB_USER",
                 "DIGIKAM_DB_BACKUP", "DIGIKAM_DB_DUMP", "DIGIKAM_CHECK", "DIGIKAM_MYSQL_DATES", "DIGIKAM_SYNC", "DB_WRITE",
                 "REINDEX_POLL", "SIDECAR_COMPAT", "FILE_SCANNER"):
        shared_db.set_setting(name, None, config.APP)
    shared_db.ex("DELETE FROM ios_credentials WHERE app = %s AND name = 'digikam_db_password'", (config.APP,))


# ---- before schema 3
def _when(text):
    """An old date ('2021-07-04T10:20:30.000') as a datetime, or None for none or one that is no date."""
    try:
        t = _dt.datetime.fromisoformat(str(text).strip()[:23])
    except (TypeError, ValueError):
        return None
    return t if t.year >= 1000 else None


def _day(text):
    t = _when(str(text)[:10]) if text else None
    return t.date() if t else None


def _stamp(text):
    """A file's recorded time (local ISO text) in milliseconds, as the file scanner keeps it now."""
    t = _when(text)
    try:
        return int(time.mktime(t.replace(microsecond=0).timetuple())) * 1000 + t.microsecond // 1000 if t else None
    except (OverflowError, OSError, ValueError):
        return None


def _number(text):
    try:
        return float(text) if text not in (None, "") else None
    except (TypeError, ValueError):
        return None


def face_of(tag, prop: str, value: str, special: dict):
    """An old face row as (person, x, y, w, h, state), or None for a row that was no face (a training mark, the
    second row of a suggestion). special: {'unknown': tag id, 'ignored': tag id, 'all': {the three special tags}}."""
    m = RECT.search(value or "")
    if not m:
        return None
    box = tuple(int(v) for v in m.groups())
    if prop == "tagRegion" and tag not in special["all"]:
        return (tag, *box, "confirmed")
    if prop == "autodetectedFace" and tag == special["unknown"]:
        return (None, *box, "unknown")
    if prop == "autodetectedFace" and tag not in special["all"]:
        return (tag, *box, "suggested")
    if prop == "ignoredFace" and tag == special["ignored"]:
        return (None, *box, "ignored")
    return None


def _batches(con, sql: str, size: int = 2000):
    """The rows of a query that walks a table by id: sql has one `?` for the last id seen and orders by its first column."""
    last = -1
    while True:
        rows = con.execute(sql + f" LIMIT {int(size)}", (last,)).fetchall()
        if not rows:
            return
        yield rows
        last = rows[-1][0]


def to_own_tables(con):
    """The library's old tables into the tables of library/tables.py. A run that was cut short starts again from the
    old tables, which go only at the very end."""
    started = time.time()
    names = _names(con)
    for t in RESHAPED:  # the tables whose names stay step aside (a half-filled new one of an earlier run goes)
        if _old(t) in names:
            con.execute(f"DROP TABLE IF EXISTS {t}")
        elif t in names:
            con.execute(f"RENAME TABLE {t} TO {_old(t)}")
    for t in NEW_ONLY:
        con.execute(f"DROP TABLE IF EXISTS {t}")
    for _t, (_cols, ddl) in tables.tables().items():
        con.execute(ddl)

    # the library's folders on the server: where each one is now (a path saved in Settings, else the photos folder
    # for a library of one, else where it was recorded)
    try:
        saved = {str(k).rstrip("/"): str(v).rstrip("/") for k, v in json.loads(shared_db.get_setting("ALBUM_ROOTS", "", config.APP) or "{}").items() if v}
    except (ValueError, AttributeError):
        saved = {}
    roots = con.execute(f"SELECT id, label, specificPath FROM {MARK}").fetchall()
    con.executemany("INSERT INTO pix_roots (id, path, label) VALUES (?,?,?)",
                    [(rid, saved.get((sp or "").rstrip("/")) or (str(config.PHOTOS_ROOT) if len(roots) == 1 else ((sp or "").rstrip("/") or "/")), (label or "")[:255] or None)
                     for rid, label, sp in roots])
    con.executemany("INSERT INTO pix_folders (id, root_id, path, date, caption, category, cover_id) VALUES (?,?,?,?,?,?,?)",
                    [(fid, root, path, _day(date), caption, (category or "")[:255] or None, cover)
                     for fid, root, path, date, caption, category, cover in con.execute(
                         f"SELECT id, albumRoot, relativePath, date, caption, collection, icon FROM {_old('pix_folders')}")])

    # tags: a person is a tag marked as one; the three tags that unnamed, suggested and ignored faces hung on go,
    # and so do the tags that said how much of a date is known
    props = {}
    for tid, prop in con.execute("SELECT tagid, property FROM pix_tag_properties"):
        props.setdefault(tid, set()).add(prop)
    special = {"unknown": next((t for t, p in props.items() if "unknownPerson" in p), None),
               "ignored": next((t for t, p in props.items() if "ignoredPerson" in p), None),
               "all": {t for t, p in props.items() if p & {"unknownPerson", "ignoredPerson", "unconfirmedPerson"}}}
    old_tags = {tid: (pid or 0, name, cover) for tid, pid, name, cover in con.execute(f"SELECT id, pid, name, icon FROM {_old('pix_tags')}") if tid}
    approx = next((tid for tid, (pid, name, _c) in old_tags.items() if not pid and name == "Date approximate"), None)
    precision_of = {tid: PRECISION[name] for tid, (pid, name, _c) in old_tags.items() if approx and pid == approx and name in PRECISION}
    gone = special["all"] | set(precision_of) | ({approx} if approx and all(pid != approx or tid in precision_of for tid, (pid, _n, _c) in old_tags.items()) else set())

    def parent(tid):  # the nearest ancestor that stays
        pid = old_tags[tid][0]
        while pid in gone:
            pid = old_tags[pid][0]
        return pid if pid in old_tags else 0
    taken, rows = set(), []
    for tid, (pid, name, cover) in sorted(old_tags.items(), key=lambda t: (t[1][0] in gone, t[0])):  # the tags that stay where they are first
        if tid in gone:
            continue
        up = parent(tid)
        if (up, name) in taken:  # a tag that moves up beside one of its name
            name = f"{name} ({tid})"
        taken.add((up, name))
        rows.append((tid, up, name, cover, 1 if "person" in props.get(tid, ()) and (up or name != "People") else 0))  # the People tag itself is nobody
    con.executemany("INSERT INTO pix_tags (id, parent_id, name, cover_id, person) VALUES (?,?,?,?,?)", rows)

    # photos: one row each, with what the information and comment tables held
    n = 0
    for rows in _batches(con, "SELECT i.id, i.album, i.name, i.status, i.category, i.modificationDate, i.fileSize, i.uniqueHash, ii.rating, ii.creationDate, "
                              f"ii.orientation, ii.width, ii.height, ii.format FROM {_old('pix_photos')} i "
                              "LEFT JOIN pix_photo_information ii ON ii.imageid = i.id WHERE i.id > ? ORDER BY i.id"):
        con.executemany(
            "INSERT INTO pix_photos (id, folder_id, name, status, category, file_time, file_size, fingerprint, rating, taken_at, orientation, width, height, format) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(pid, folder if status == 1 else None, name, 1 if status == 1 else 3, category, _stamp(mtime), size, fp,
              rating if rating is not None and 0 <= rating <= 5 else None, _when(taken),
              orientation if orientation is not None and 0 <= orientation <= 8 else None, w, h, (fmt or "")[:64] or None)
             for pid, folder, name, status, category, mtime, size, fp, rating, taken, orientation, w, h, fmt in rows])
        n += len(rows)
    # its title and caption: the entry in no particular language, the one without an author first
    for typ, column in ((3, "title"), (1, "caption")):
        con.execute(f"UPDATE pix_photos p JOIN (SELECT c.imageid, c.comment FROM pix_comments c JOIN (SELECT imageid, MIN(CASE WHEN author IS NULL OR author = '' THEN 0 ELSE 1 END * 1000000000000 + id) AS pick "
                    "FROM pix_comments WHERE type = ? AND language = 'x-default' AND TRIM(COALESCE(comment, '')) != '' GROUP BY imageid) f "
                    "ON f.imageid = c.imageid AND (CASE WHEN c.author IS NULL OR c.author = '' THEN 0 ELSE 1 END * 1000000000000 + c.id) = f.pick "
                    f"WHERE c.type = ?) t ON t.imageid = p.id SET p.{column} = TRIM(t.comment)", (typ, typ))
    # a file whose fingerprint was taken another way than ioPix takes it is read again by the file scanner
    how = con.execute("SELECT value FROM pix_library_settings WHERE keyword = 'uniqueHashVersion'").fetchone()
    if how and str(how[0]) != "3":
        con.execute("UPDATE pix_photos SET fingerprint = NULL, file_time = NULL")

    con.execute("INSERT INTO pix_photo_camera (photo_id, make, model, lens, aperture, focal_length, focal_length_35, exposure_time, exposure_program, sensitivity, flash, white_balance, metering_mode) "
                "SELECT m.imageid, m.make, m.model, m.lens, m.aperture, m.focalLength, m.focalLength35, m.exposureTime, m.exposureProgram, m.sensitivity, m.flash, m.whiteBalance, m.meteringMode "
                "FROM pix_photo_metadata m JOIN pix_photos p ON p.id = m.imageid")
    con.execute("INSERT INTO pix_photo_positions (photo_id, latitude, longitude, altitude, direction, accuracy) "
                f"SELECT o.imageid, o.latitudeNumber, o.longitudeNumber, o.altitude, o.orientation, o.accuracy FROM {_old('pix_photo_positions')} o "
                "JOIN pix_photos p ON p.id = o.imageid WHERE o.latitudeNumber IS NOT NULL AND o.longitudeNumber IS NOT NULL")
    con.executemany("INSERT INTO pix_photo_video (photo_id, aspect_ratio, audio_codec, duration, frame_rate, video_codec) VALUES (?,?,?,?,?,?)",
                    [(pid, _number(ar), (audio or "")[:64] or None, int(_number(dur)) if _number(dur) is not None else None, _number(fps), (codec or "")[:64] or None)
                     for pid, ar, audio, dur, fps, codec in con.execute(
                         "SELECT v.imageid, v.aspectRatio, v.audioCompressor, v.duration, v.frameRate, v.videoCodec FROM pix_video_metadata v JOIN pix_photos p ON p.id = v.imageid")])
    con.execute("INSERT INTO pix_photo_credits (photo_id, property, value, extra) SELECT c.imageid, LEFT(c.property, 64), c.value, c.extraValue FROM pix_copyright c JOIN pix_photos p ON p.id = c.imageid")
    con.execute(f"INSERT IGNORE INTO pix_photo_properties (photo_id, property, value) SELECT o.imageid, o.property, o.value FROM {_old('pix_photo_properties')} o JOIN pix_photos p ON p.id = o.imageid")
    con.execute("INSERT IGNORE INTO pix_photo_versions (photo_id, original_id) SELECT r.subject, r.object FROM pix_photo_relations r "
                "JOIN pix_photos a ON a.id = r.subject JOIN pix_photos b ON b.id = r.object WHERE r.type = 1 AND r.subject != r.object")
    con.execute(f"INSERT IGNORE INTO pix_photo_tags (photo_id, tag_id) SELECT o.imageid, o.tagid FROM {_old('pix_photo_tags')} o "
                "JOIN pix_photos p ON p.id = o.imageid JOIN pix_tags t ON t.id = o.tagid")
    # how much of a date is known, from the tag that said it (the vaguest when a photo carried two)
    todo = []
    if precision_of:
        marks = ",".join(str(int(t)) for t in precision_of)
        level = {}
        for pid, tid in con.execute(f"SELECT imageid, tagid FROM {_old('pix_photo_tags')} WHERE tagid IN ({marks})"):
            level[pid] = max(level.get(pid, 0), precision_of[tid])
        con.executemany("UPDATE pix_photos SET taken_precision = ? WHERE id = ?", [(v, pid) for pid, v in level.items()])
        todo = sorted(level)

    # faces: a row each, with its box in numbers
    faces = set()
    for pid, tid, prop, value in con.execute("SELECT r.imageid, r.tagid, r.property, r.value FROM pix_face_regions r JOIN pix_photos p ON p.id = r.imageid"):
        f = face_of(tid, prop, value, special)
        if f and (f[0] is None or (f[0] in old_tags and f[0] not in gone)):
            faces.add((pid, *f))
    con.executemany("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,?)", sorted(faces, key=lambda f: (f[0], f[2:6], f[6], f[1] or 0)))
    con.execute("UPDATE pix_tags SET person = 1 WHERE id IN (SELECT person_id FROM pix_faces WHERE state = 'confirmed')")
    con.execute("INSERT IGNORE INTO pix_photo_tags (photo_id, tag_id) SELECT photo_id, person_id FROM pix_faces WHERE state = 'confirmed'")
    _history_faces(con, special, old_tags, gone)

    if todo:
        con.execute("REPLACE INTO pix_state (name, value) VALUES (?, ?)", (REWRITE, json.dumps(todo)))
    con.commit()
    con.execute(f"DROP TABLE {MARK}")  # from here on the library is converted; what is left of the old tables is swept
    sweep(con)
    log.info("library: %d photos, %d folders and %d faces are in ioPix's own tables now (%.1f s)", n, len(old_tags), len(faces), time.time() - started)


def _history_faces(con, special: dict, old_tags: dict, gone: set):
    """The change log's entries of a rotate or a crop keep the faces as they were, for Undo: those take the new form too."""
    for hid, undo in con.execute("SELECT id, undo_values FROM pix_photo_history WHERE action = 'lossless' AND undo_values LIKE '%tagRegion%' "
                                 "OR action = 'lossless' AND undo_values LIKE '%autodetectedFace%' OR action = 'lossless' AND undo_values LIKE '%ignoredFace%'").fetchall():
        try:
            u = json.loads(undo)
            saved = u["lossless"]["regions"]
        except (ValueError, KeyError, TypeError):
            continue
        new = []
        for r in saved:
            f = face_of(r[0], r[1], r[2], special) if isinstance(r, list) and len(r) == 3 else None
            if f and (f[0] is None or (f[0] in old_tags and f[0] not in gone)):
                new.append(list(f))
        u["lossless"]["regions"] = new
        con.execute("UPDATE pix_photo_history SET undo_values = ? WHERE id = ?", (json.dumps(u), hid))


def old_trash(con):
    """What is in a library folder's old trash (.dtrash, a record per file) moves to its .trash with a row in
    pix_trash. A file whose record names no photo of the trash stays where it is. Safe to run again."""
    moved = left = 0
    for rid, root in con.execute("SELECT id, path FROM pix_roots").fetchall():
        info, files = Path(root) / ".dtrash" / "info", Path(root) / ".dtrash" / "files"
        if not info.is_dir():
            continue
        rels = sorted((r[0] for r in con.execute("SELECT path FROM pix_folders WHERE root_id = ? AND path != '/'", (rid,))), key=len, reverse=True)
        for rec in sorted(info.glob("*.dtrashinfo")):
            try:
                d = json.loads(rec.read_text())
                pid, orig = int(d.get("imageid") or 0), str(d.get("path") or "")
            except (OSError, ValueError, TypeError):
                left += 1
                continue
            name = os.path.basename(orig)
            suffix = name.rsplit(".", 1)[1] if "." in name else ""
            src = files / (f"{rec.stem}.{suffix}" if suffix else rec.stem)  # as the old trash named it: the record's name and the file's extension
            src = src if src.is_file() else None
            row = con.execute("SELECT status FROM pix_photos WHERE id = ?", (pid,)).fetchone() if pid else None
            if not src or not name or not row or row[0] != 3:
                left += 1
                continue
            folder, here = os.path.dirname(orig).rstrip("/"), str(root).rstrip("/")
            if folder == here or folder.startswith(here + "/"):
                rel = "/" + folder[len(here):].strip("/")
            else:  # recorded while the library folder was somewhere else: the longest folder of the library the path ends in
                rel = next((r for r in rels if folder.endswith(r)), "/")
            dst = Path(root) / ".trash" / str(pid)
            try:
                dst.mkdir(parents=True, exist_ok=True)
                sides = [s for s in dict.fromkeys((str(src) + ".xmp", str(src.with_suffix(".xmp")))) if os.path.isfile(s)]
                shutil.move(str(src), str(dst / name))
                for s in sides:
                    shutil.move(s, str(dst / (name + ".xmp" if s == str(src) + ".xmp" else os.path.splitext(name)[0] + ".xmp")))
            except OSError as e:
                log.warning("library: %s stays in the old trash: %s", src, e)
                left += 1
                continue
            when = _when(d.get("deletiontimestamp")) or _dt.datetime.now()
            con.execute("REPLACE INTO pix_trash (photo_id, root_id, folder, name, trashed_at) VALUES (?,?,?,?,?)", (pid, rid, rel, name, when.replace(microsecond=0)))
            con.commit()
            rec.unlink(missing_ok=True)
            moved += 1
        for d in (files, info, info.parent):
            try:
                d.rmdir()
            except OSError:
                break
    if moved or left:
        log.info("library: %d photos moved from the old trash folders to the new ones; %d files stay there (no photo of the trash is theirs)", moved, left)


def keep_a_copy(con):
    """The library's tables as they are, dumped into the data folder before they change shape: what a restore would
    start from (`mariadb <database> < file`). A server without the MariaDB client converts without one."""
    from iopix.data import appdb  # lazy: this module is imported by data.appdb
    names = _names(con)
    try:
        database = con.execute("SELECT DATABASE()").fetchone()[0]
        appdb.dump(config.DATA_DIR / COPY, {**appdb.settings(), "database": database},
                   only=[t for t in (MARK, *RESHAPED, *OLD_ONLY, "pix_library_info") if t in names])
        log.info("the library as it was is in %s", config.DATA_DIR / COPY)
    except Exception as e:  # noqa: BLE001 - the copy is a precaution: its absence does not stop the conversion
        log.warning("no copy of the library was made before its conversion: %s", e)


def run(con, version: int):
    """From ensure_schema, before it creates tables: the conversions a database of this schema version still needs."""
    whole = _old(RESHAPED[0]) not in _names(con)  # not once a run that was cut short moved the old tables aside
    if whole:
        keep_a_copy(con)
    if version < 2 and whole:
        alone(con)
    to_own_tables(con)


# ---- once the app runs
def finish():
    """The photos whose date precision came from a "Date approximate" tag: their sidecars still list that keyword,
    and a later read of one would bring the tag back, so each is written again with the photo's tags as they are now."""
    from iopix.data import appdb, index  # lazy: this module is imported by data.appdb
    from iopix.photos import edits
    with appdb.reader() as con:
        row = con.execute("SELECT value FROM pix_state WHERE name = ?", (REWRITE,)).fetchone()
    if not row:
        return
    try:
        ids = [int(i) for i in json.loads(row[0])]
    except (ValueError, TypeError):
        ids = []
    left = []
    for i in range(0, len(ids), 200):
        part = ids[i:i + 200]
        con = index.open_index()
        try:
            marks = ",".join(str(p) for p in part)
            photos = [{"id": r[0], "path": r[1]} for r in con.execute(f"SELECT id, path FROM photos WHERE id IN ({marks})")]
        finally:
            con.close()
        left += edits.rewrite_tags(photos) if photos and edits.available() else [p["id"] for p in photos]
    with appdb.writer() as con:
        if left:
            con.execute("REPLACE INTO pix_state (name, value) VALUES (?, ?)", (REWRITE, json.dumps(left)))
        else:
            con.execute("DELETE FROM pix_state WHERE name = ?", (REWRITE,))
    log.info("library: %d sidecars written again without the date keywords (%d to try again)", len(ids) - len(left), len(left))
