"""Builds the search index from the library tables (library/tables.py).

The result is a small denormalised SQLite file with a full-text table, stored in the app's data
folder and swapped in atomically. Bump SCHEMA_VERSION whenever the tables, indexes or the meaning
of a column change, so running viewers rebuild.
"""
import calendar
import contextlib
import json
import logging
import os
import re
import sqlite3
import threading
from types import SimpleNamespace
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

from iopix.ai import analysis, jerseys, moments, ocrwords, smartcrop, videos
from iopix import config, libraries
from iopix.library import db as libdb, tables
from iopix.geo import places
from iopix.data import appdb
from iopix.library.db import chunked, in_chunks

log = logging.getLogger("iopix.data.index")
SOURCE_ERRORS = (*appdb.Error, OSError, libdb.LibraryError)  # the library cannot be read right now


class Unavailable(Exception):
    """The library cannot be read."""

SCHEMA = """
CREATE TABLE photos (
    id INTEGER PRIMARY KEY, album_id INTEGER, name TEXT, path TEXT,
    taken TEXT, ts INTEGER, day TEXT, year INTEGER, month INTEGER, md TEXT,
    w INTEGER, h INTEGER, fmt TEXT, video INTEGER, duration REAL,
    size INTEGER, rating INTEGER,
    camera TEXT, make TEXT, model TEXT, lens TEXT,
    aperture REAL, focal REAL, focal35 REAL, exposure REAL, iso INTEGER, flash INTEGER,
    lat REAL, lon REAL, alt REAL,
    title TEXT, caption TEXT, creator TEXT, copyright TEXT,
    place TEXT, region TEXT, country TEXT,
    hash TEXT, modified TEXT, mts INTEGER, ntags INTEGER, extra TEXT,
    sharp REAL, sharpn REAL, bright REAL, clip_lo REAL, clip_hi REAL, faceq REAL,
    npeople INTEGER, objects TEXT, ocr TEXT, burst INTEGER, burst_best INTEGER, caption_ai TEXT,
    dprec INTEGER, aesth REAL, aesthn REAL, focusn REAL, eyes_checked INTEGER, eyes_closed INTEGER, reject TEXT, jerseys TEXT, focus TEXT
);
CREATE INDEX photos_ts ON photos (ts);
CREATE INDEX photos_day ON photos (day);
CREATE INDEX photos_album ON photos (album_id);
CREATE TABLE tags (id INTEGER PRIMARY KEY, pid INTEGER, name TEXT, full TEXT,
                   person INTEGER, n INTEGER, n_all INTEGER, icon INTEGER, own INTEGER DEFAULT 0);
CREATE TABLE tag_closure (anc INTEGER, tag INTEGER, PRIMARY KEY (anc, tag)) WITHOUT ROWID;
CREATE TABLE photo_tags (tag_id INTEGER, photo_id INTEGER, PRIMARY KEY (tag_id, photo_id)) WITHOUT ROWID;
CREATE INDEX photo_tags_photo ON photo_tags (photo_id);
CREATE TABLE albums (id INTEGER PRIMARY KEY, pid INTEGER, path TEXT, name TEXT, root TEXT,
                     caption TEXT, n INTEGER, n_all INTEGER, cover INTEGER, ts_min INTEGER, ts_max INTEGER,
                     adate TEXT, category TEXT, icon INTEGER);
CREATE TABLE album_closure (anc INTEGER, album INTEGER, PRIMARY KEY (anc, album)) WITHOUT ROWID;
CREATE TABLE faces (photo_id INTEGER, tag_id INTEGER, x INTEGER, y INTEGER, w INTEGER, h INTEGER, kind TEXT DEFAULT 'confirmed');
CREATE INDEX faces_kind ON faces (kind);
CREATE INDEX faces_photo ON faces (photo_id);
CREATE INDEX faces_tag ON faces (tag_id);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE VIRTUAL TABLE fts USING fts5(
    name, album, title, caption, tags, people, camera, misc, ocr, caption_ai, speech,
    tokenize = "unicode61 remove_diacritics 2", prefix = '1 2 3'
);
"""

MONTHS = ["", "January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
SCHEMA_VERSION = "21"  # 10: folder date, category and chosen cover; 11: AI descriptions without filler; 12: dprec (approximate dates); 13: photo quality (aesthetic, focus, eyes, likely rejects); 14: text in photos kept to words (ocrwords); 15: jersey numbers; 16: focus point for cropped thumbnails; 17: speech in videos (fts column); 18: the version's parts, for updates in place; 19: no pick or colour labels, no edits waiting; 21: a person's own tags marked (tags.own)


last_source = libraries.Own(lambda: {"kind": None, "version": None})  # what the index was last built from


def probe() -> tuple:
    """Where the next build reads from: ("library", its version), for the current library. A family library that
    does not exist yet is started first, empty, on the photo folder; a person's own starts when they first open it."""
    try:
        if not tables.started():
            if libraries.current.get() != libraries.FAMILY:
                raise Unavailable("this library has no folder yet")
            tables.start_new()
        return "library", tables.version()
    except appdb.Error as e:
        raise Unavailable(f"the library cannot be read: {e}") from e


# ---- the rows the index is built from
IMAGE_SQL = """
    SELECT i.id, i.folder_id, i.name, i.file_size, i.fingerprint, i.file_time, i.category,
           i.rating, i.taken_at, i.taken_precision, i.orientation, i.width, i.height, i.format, i.title, i.caption,
           m.make, m.model, m.lens, m.aperture, m.focal_length, m.focal_length_35, m.exposure_time,
           m.sensitivity, m.flash, m.white_balance, m.metering_mode, m.exposure_program,
           p.latitude, p.longitude, p.altitude, p.direction, p.accuracy,
           v.duration, v.video_codec, v.frame_rate, v.audio_codec
    FROM pix_photos i
    LEFT JOIN pix_photo_camera m ON m.photo_id = i.id
    LEFT JOIN pix_photo_positions p ON p.photo_id = i.id
    LEFT JOIN pix_photo_video v ON v.photo_id = i.id
    WHERE i.status = 1 AND i.folder_id IS NOT NULL AND i.category IN (1, 2)
"""


def read_rows(src, ids=None) -> dict:
    """One consistent snapshot of what the index of the current library needs, from a connection to the library
    tables. With `ids`, the per-photo tables hold only those photos' rows (the index updated in place); the albums
    and the tags are small and always read whole. Where the tables hold more than one library, every per-photo table
    is read for this library's photos only."""
    lib = libraries.current.get()
    src.begin_read()
    try:
        q = src.execute
        mine = f"SELECT f.id FROM pix_folders f JOIN pix_roots r ON r.id = f.root_id WHERE r.owner_id = {int(lib)}"
        shared = bool(q("SELECT 1 FROM pix_roots WHERE owner_id != ? LIMIT 1", (lib,)).fetchone())  # other libraries beside this one

        def per_photo(sql: str) -> list:
            """The rows of a per-photo table: all of them, or those of `ids` ({only} / {also} in the SQL)."""
            col = "i.id" if "FROM pix_photos i" in sql else "photo_id"
            here = "" if not shared else (f"i.folder_id IN ({mine})" if col == "i.id" else
                                         f"photo_id IN (SELECT i.id FROM pix_photos i WHERE i.folder_id IN ({mine}))")
            if ids is None:
                return [tuple(r) for r in q(sql.format(only=f" WHERE {here}" if here else "", also=f" AND {here}" if here else ""))]
            out = []
            for part in chunked(sorted(int(i) for i in ids), 500):
                cond = f"{col} IN ({','.join(map(str, part))})" + (f" AND {here}" if here else "")
                out += [tuple(r) for r in q(sql.format(only=f" WHERE {cond}", also=f" AND {cond}"))]
            return out

        return {
            "roots": [tuple(r) for r in q("SELECT id, label FROM pix_roots WHERE owner_id = ?", (lib,))],
            "albums": [tuple(r) for r in q(f"SELECT id, root_id, path, caption, date, category, cover_id FROM pix_folders WHERE id IN ({mine})")],
            "tags": [tuple(r) for r in q("SELECT id, parent_id, name, cover_id, person, owner_id FROM pix_tags WHERE owner_id IN (0, ?)", (lib,))],
            # in one order: a photo's tags and faces are listed the same by a full build and by an update in place
            "imagetags": sorted(per_photo("SELECT photo_id, tag_id FROM pix_photo_tags{only}")),
            "faces": sorted(per_photo("SELECT photo_id, person_id, x, y, w, h, state FROM pix_faces{only}"),
                            key=lambda r: (r[0], r[1] or 0, r[6], r[2], r[3], r[4], r[5])),
            "credits": per_photo("SELECT photo_id, property, value FROM pix_photo_credits{only}"),
            "props": per_photo("SELECT photo_id, property, value FROM pix_photo_properties{only}"),
            "images": per_photo(IMAGE_SQL + "{also}"),
        }
    finally:
        src.rollback()


def tag_paths(photo_ids: list) -> dict:
    """{photo id: [tag paths]} from the library: every tag a photo carries, the people on it among them."""
    ids = [int(x) for x in photo_ids]
    con = tables.connect()
    try:
        tags = libdb.tag_tree(con)
        out = {}
        for iid, tid in in_chunks(con, "SELECT photo_id, tag_id FROM pix_photo_tags WHERE photo_id IN ({ids})", ids):
            if tid in tags:
                out.setdefault(iid, []).append(libdb.tag_path(tags, tid))
    finally:
        con.close()
    return {iid: out.get(iid, []) for iid in ids}


REJECT_REASONS = {"blur": "Blurry all over", "eyes": "Eyes closed", "burst": "A better frame of the same burst exists", "exposure": "Nearly black or blown out"}


def likely_rejects(con, bursts: dict) -> list:
    """[(reasons, photo id)] for the photos that look like rejects, from the measures already in the index
    (con: the index being built). Reasons, comma-separated (REJECT_REASONS): blurry all over (in the
    least sharp twentieth by focus, or by overall sharpness when focus is not measured yet, and no
    sharp face), closed eyes on most of the faces judged, a clearly worse frame of a burst, or nearly
    black or mostly blown out. Only a suggestion: nothing is marked until the user does it."""
    out = []
    for pid, focusn, sharpn, faceq, judged, closed, bright, clip_lo, clip_hi in con.execute(
            "SELECT id, focusn, sharpn, faceq, eyes_checked, eyes_closed, bright, clip_lo, clip_hi FROM photos WHERE video = 0"):
        why = []
        soft = focusn if focusn is not None else sharpn
        if soft is not None and soft < 0.05 and (faceq is None or faceq < 0.35):
            why.append("blur")
        if judged and closed and closed * 2 > judged:
            why.append("eyes")
        if pid in bursts and bursts[pid][2]:
            why.append("burst")
        if bright is not None and (bright < 0.06 or (clip_lo or 0) > 0.75 or (clip_hi or 0) > 0.5):
            why.append("exposure")
        if why:
            out.append((",".join(why), pid))
    return out


def open_index(path: Path = None) -> sqlite3.Connection:
    """A read-only connection to the index of the current library (plain tuples; callers wanting rows set row_factory)."""
    return sqlite3.connect(f"file:{quote(str(path or libraries.index_path()))}?mode=ro", uri=True)


class _Rows:
    """The rows of one query asked of several indexes, one index after the other."""

    def __init__(self, cursors: list):
        self._cursors = cursors

    def __iter__(self):
        for c in self._cursors:
            yield from c

    def fetchall(self) -> list:
        return list(self)

    def fetchone(self):
        return next(iter(self), None)


class AllIndexes:
    """In place of an index connection, for a job that works on photos by number whichever library they are in: a
    query is asked of every library's index and the rows come one library after the other. For plain row queries
    only: an ORDER BY, a LIMIT or a count holds within each library, not across them."""

    def __init__(self):
        self._cons = [open_index(libraries.index_path(lib)) for lib in libraries.known()]

    @property
    def row_factory(self):
        return self._cons[0].row_factory if self._cons else None

    @row_factory.setter
    def row_factory(self, factory):
        for c in self._cons:
            c.row_factory = factory

    def execute(self, sql: str, params=()) -> _Rows:
        return _Rows([c.execute(sql, params) for c in self._cons])

    def close(self):
        for c in self._cons:
            c.close()


def open_all() -> AllIndexes:
    """Read-only, every library's index at once (see AllIndexes)."""
    return AllIndexes()


def everywhere(sql: str, params=()) -> list:
    """[(library, row)] for a query asked of every library's index: the jobs that keep one list for the whole server
    (a vector for each face, which photos were looked at) read all of them, and write back library by library."""
    out = []
    for lib in libraries.known():
        con = open_index(libraries.index_path(lib))
        try:
            out += [(lib, r) for r in con.execute(sql, params)]
        finally:
            con.close()
    return out


def parse_dt(s):
    """The library stores naive local 'YYYY-MM-DDTHH:MM:SS.mmm'. The timestamp we
    keep is that wall-clock time as if it were UTC, so it sorts and displays
    as the time on the camera."""
    if not s:
        return None
    try:
        y, mo, d = int(s[0:4]), int(s[5:7]), int(s[8:10])
        hh, mi, ss = (int(s[11:13]), int(s[14:16]), int(s[17:19])) if len(s) >= 19 else (0, 0, 0)
        return calendar.timegm((y, mo, d, hh, mi, ss)), y, mo, d
    except (ValueError, IndexError):
        return None


def _camera(make, model):
    make, model = (make or "").strip(), (model or "").strip()
    if not model:
        return make or None
    first = make.split(" ")[0].lower() if make else ""
    if not make or model.lower().startswith(first):
        return model
    short = {"OLYMPUS CORPORATION": "Olympus", "OM Digital Solutions": "OM System",
             "NIKON CORPORATION": "Nikon", "EASTMAN KODAK COMPANY": "Kodak"}.get(make, make)
    return f"{short} {model}"


_build_lock = threading.Lock()  # one build at a time in this process: the watcher, a request and the MCP server can all ask
class _Hidden:
    """Photos on their way to the trash: out of the index at once (drop_photos), and out of every build until a build
    that STARTED after their move finished has been swapped in. Letting go as soon as the move was done was a gap: a
    build that had read the library's rows before the move, and finished after it, put the photo back until the next build.
    Behaves as the set it used to be (add, discard, update, difference_update, in, iteration) plus release() and let_go()."""

    def __init__(self):
        self._t: dict = {}  # id -> None while the move runs, else the time the move finished

    def add(self, i): self._t[int(i)] = None
    def discard(self, i): self._t.pop(int(i), None)
    def update(self, ids):
        for i in ids:
            self.add(i)
    def difference_update(self, ids):
        for i in ids:
            self.discard(i)
    def release(self, ids):
        """The move of these photos is done: the first build that starts from now on reads rows that know it."""
        now = time.time()
        for i in ids:
            if int(i) in self._t:
                self._t[int(i)] = now
    def let_go(self, started: float):
        """Called by a build that started at `started`, once it is in: photos released before that are no longer hidden."""
        for i, t in list(self._t.items()):
            if t is not None and t < started:
                self._t.pop(i, None)
    def __contains__(self, i): return int(i) in self._t
    def __iter__(self): return iter(list(self._t))
    def __len__(self): return len(self._t)
    def __bool__(self): return bool(self._t)


HIDDEN = _Hidden()
DROPS = 0  # photos taken out of the live index (drop_photos) without a new version: part of /api/photos' ETag


def _drop(con, ids):
    """Delete these photos from an index database (the photo rows, their tags, faces and text)."""
    ids = sorted(int(i) for i in ids)
    for part in chunked(ids, 900):
        q = ",".join("?" * len(part))
        for table, col in (("photos", "id"), ("photo_tags", "photo_id"), ("faces", "photo_id"), ("fts", "rowid")):
            con.execute(f"DELETE FROM {table} WHERE {col} IN ({q})", part)


def drop_photos(ids, dst_path: Path = None):
    """Take photos out of the live index now (moved to the trash in the background); builds leave them out
    too until HIDDEN lets go of them, once the library's rows say where they are."""
    dst_path = Path(dst_path or libraries.index_path())
    if not dst_path.exists():
        raise RuntimeError("the index is not built yet")
    con = sqlite3.connect(str(dst_path), timeout=15)
    try:
        con.execute("PRAGMA journal_mode = MEMORY")  # no journal file beside an index that readers open read-only and a build replaces
        _drop(con, ids)
        con.commit()
    finally:
        con.close()
    HIDDEN.update(int(i) for i in ids)  # only once they are out: a failed drop hides nothing
    global DROPS
    DROPS += 1


def build(dst_path: Path = None, source: tuple = None) -> dict:
    """Read everything the index of the current library needs, then write a fresh index file and swap it in.
    Returns the stats also stored in the index's meta table."""
    with _build_lock:
        return _build(Path(dst_path or libraries.index_path()), source)


def _read_source(source: tuple):
    """The rows the index is built from. Returns (kind, version, raw rows, {root id: path})."""
    kind, ver = source or probe()
    con = tables.connect()
    try:
        return kind, ver, read_rows(con), libdb.root_paths(con)
    finally:
        con.close()


def _album_rows(raw: dict) -> dict:
    """{album id: {id, root, rel, caption, label, date, category, icon, pid, name, path}} for the albums under a known root."""
    roots = {r[0]: r[1] for r in raw["roots"]}
    single_root = len(roots) == 1
    albums = {}
    for aid, root, rel, caption, adate, category, icon in raw["albums"]:
        if root in roots:
            albums[aid] = {"id": aid, "root": root, "rel": rel, "caption": caption or None, "label": roots[root],
                           "date": str(adate)[:10] if adate else None, "category": category or None, "icon": icon}
    by_path = {(a["root"], a["rel"]): aid for aid, a in albums.items()}
    for a in albums.values():
        rel = a["rel"]
        if rel == "/":
            a["pid"], a["name"] = None, a["label"] or "Library"
        else:
            parent = rel.rsplit("/", 1)[0] or "/"
            a["pid"], a["name"] = by_path.get((a["root"], parent)), rel.rsplit("/", 1)[1]
        a["path"] = rel if single_root else f"/{a['label']}{'' if rel == '/' else rel}"
    return albums


def _tag_rows(raw: dict) -> dict:
    """Every tag with its ancestors, full path and person flag."""
    # icon: the photo chosen as the tag's picture; for people it is the face on that photo
    # own: a tag of the person whose library this is, which nobody else sees (the family's tags are everyone's)
    tags = {tid: {"id": tid, "pid": pid, "name": name, "icon": icon, "person": 1 if person else 0, "own": 1 if owner else 0}
            for tid, pid, name, icon, person, owner in raw["tags"]}

    def ancestors(tid):
        out, seen = [], set()
        cur = tags.get(tid, {}).get("pid")
        while cur and cur in tags and cur not in seen:
            seen.add(cur)
            out.append(cur)
            cur = tags[cur]["pid"]
        return out

    for tid, t in tags.items():
        t["anc"] = ancestors(tid)
        t["full"] = "/".join(tags[x]["name"] for x in reversed([tid] + t["anc"]))
    return tags


def _side_tables(raw: dict, tags: dict) -> dict:
    """What the library keeps beside a photo's own row, keyed by photo id: tags, faces, copyright fields and the
    other properties."""
    img_tags = defaultdict(list)
    for iid, tid in raw["imagetags"]:
        if tid in tags:
            img_tags[iid].append(tid)
    # every kind of face: confirmed, suggested (a person is proposed), and the ones without a person: found but not
    # named, or told to ignore
    faces = []
    for iid, person, x, y, w, h, state in raw["faces"]:
        if person is not None and person not in tags:
            continue
        faces.append((iid, person, x, y, w, h, state))
        if state == "confirmed":
            if person not in img_tags[iid]:
                img_tags[iid].append(person)
            tags[person]["person"] = 1
    credits = defaultdict(dict)
    for iid, prop, val in raw["credits"]:
        if val and val.strip():
            credits[iid].setdefault(prop, val.strip())
    iprops = defaultdict(dict)
    for iid, prop, val in raw["props"]:
        if val and val.strip() and set(val) - set("?, "):
            iprops[iid][prop] = val.strip()
    return {"img_tags": img_tags, "faces": faces, "credits": credits, "iprops": iprops}


def _photo_rows(raw: dict, albums: dict, root_path: dict, tags: dict, side: dict, geo, phases: dict, ids=None):
    """One row per photo for the photos, fts and photo_tags tables. Returns a namespace with the rows and the
    per-tag and per-album counts. `ids`: the photos `raw` was read for (an update in place), so the analysis
    results are read for those only."""
    out = SimpleNamespace(photos=[], fts_rows=[], photo_tag_rows=[], burst_rows=[],
                          tag_direct=defaultdict(set), tag_all=defaultdict(set), album_n=defaultdict(int))
    img_tags, credits, iprops = (side[k] for k in ("img_tags", "credits", "iprops"))
    t1 = time.time()
    seen = analysis.results(ids)  # sharpness, OCR text, objects... from the app's own analysis
    for pid, nums in jerseys.results(ids).items():  # the numbers read on shirts, searchable as jersey=10
        seen.setdefault(pid, {})["jerseys"] = nums
    for pid, text in videos.transcripts(ids).items():  # what is said in videos, searchable
        seen.setdefault(pid, {})["speech"] = text
    phases["analysis"] = time.time() - t1
    faces_by = defaultdict(list)  # the faces that place a cropped thumbnail (smartcrop.py): not the ones marked ignored
    for f in side["faces"]:
        if f[6] != "ignored":
            faces_by[f[0]].append(f[2:6])
    for (iid, album_id, name, size, uhash, file_time, category, rating, created, dprec, orient, w, h, fmt, p_title, p_caption,
         make, model, lens, aperture, focal, focal35, exposure, iso, flash, wb, metering, program,
         lat, lon, alt, gps_orientation, gps_accuracy, duration, vcodec, fps, acodec) in raw["images"]:
        album = albums.get(album_id)
        if not album:
            continue
        # the file's own time, as local text like the date taken
        mod = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(file_time / 1000)) if file_time else None
        mdt = parse_dt(mod)
        ts, y, mo, d = parse_dt(created) or mdt or (0, 1970, 1, 1)
        if not w or not h:
            w, h = 4, 3
        if orient in (5, 6, 7, 8):  # stored size is unrotated; keep the displayed size
            w, h = h, w
        video = 1 if category == 2 else 0
        try:
            dur = float(duration) / 1000.0 if duration not in (None, "") else None
        except ValueError:
            dur = None
        if lat is not None and lon is not None and lat == 0 and lon == 0:
            lat = lon = None
        loc = geo.lookup(lat, lon) if geo and lat is not None else None
        cam = _camera(make, model)
        lens = (lens or "").strip() or None
        tids = img_tags.get(iid, [])
        rating = rating if rating is not None else -1
        p_title, p_caption = (p_title or "").strip() or None, (p_caption or "").strip() or None
        dprec = dprec or None
        cr = credits.get(iid, {})
        extra = {}
        if cr:
            extra["copyright"] = cr
        if iid in iprops:
            extra["properties"] = iprops[iid]
        if video:
            extra["video"] = {k: v for k, v in (("codec", vcodec), ("fps", fps), ("audio", acodec)) if v}
        if gps_orientation is not None:
            extra["orientationGps"] = gps_orientation  # compass direction the camera faced, when the file records it
        if gps_accuracy and lat is not None:
            extra["gpsAccuracy"] = gps_accuracy  # metres: an approximate position (only the town known, say)
        for k, v in (("whiteBalance", wb), ("metering", metering), ("program", program), ("orientation", orient)):
            if v is not None:
                extra[k] = v
        rel = album["rel"].rstrip("/") + "/" + name
        an = seen.get(iid, {})
        # a placeholder date is shared by many photos: no bursts among them (left out like videos)
        out.burst_rows.append((iid, ts, name, f"{cam}|{w}x{h}", an.get("sharp"), an.get("faceq"), video or dprec,
                               an.get("focus"), an.get("aesth"), an.get("eyes_checked"), an.get("eyes_closed")))
        out.photos.append((
            iid, album_id, name, root_path[album["root"]] + rel,
            # an approximate date has no day of the year to show On this day
            (created or mod or "")[:19], ts, f"{y:04d}-{mo:02d}-{d:02d}", y, mo, None if dprec else f"{mo:02d}-{d:02d}",
            w, h, fmt, video, dur, size, rating,
            cam, (make or "").strip() or None, (model or "").strip() or None,
            lens, aperture, focal, focal35, exposure, iso, flash, lat, lon, alt,
            p_title, p_caption, cr.get("creator"), cr.get("copyrightNotice"),
            *(loc or (None, None, None)),
            uhash, (mod or "")[:19], mdt[0] if mdt else ts, len(tids), json.dumps(extra) if extra else None,
            an.get("sharp"), None, an.get("bright"), an.get("clip_lo"), an.get("clip_hi"), an.get("faceq"),
            an.get("npeople"), ("," + ",".join(sorted(an["objects"])) + ",") if an.get("objects") else None,
            an.get("ocr"), None, None, an.get("caption_ai"), dprec,
            an.get("aesth"), None, None, an.get("eyes_checked"), an.get("eyes_closed"), None, an.get("jerseys"),
            "%s,%s" % smartcrop.focus(w, h, faces_by.get(iid, ()), an.get("persons", ())) if (faces_by.get(iid) or an.get("persons")) else None,
        ))
        out.album_n[album_id] += 1
        people_names, tag_names = [], []
        for tid in tids:
            t = tags[tid]
            out.photo_tag_rows.append((tid, iid))
            out.tag_direct[tid].add(iid)
            out.tag_all[tid].add(iid)
            for a in t["anc"]:
                out.tag_all[a].add(iid)
            (people_names if t["person"] else tag_names).append(t["full"].replace("/", " "))
        extra_words = " ".join(an["objects"]) if an.get("objects") else ""
        misc = extra_words + " " + " ".join(str(x) for x in (
            # only the known part of the date is searchable
            y if (dprec or 0) < 3 else None, MONTHS[mo] if (dprec or 0) < 2 else None, fmt, "video" if video else "photo", lens, cr.get("creator"),
            cr.get("copyrightNotice"), " ".join(iprops.get(iid, {}).values()), *(loc or ())) if x)
        out.fts_rows.append((iid, name, album["path"], p_title, p_caption,
                             " ; ".join(tag_names), " ; ".join(people_names), cam, misc, an.get("ocr"), an.get("caption_ai"), an.get("speech")))
    _clean_ocr(out, tags, albums)
    return out


_COLS = [c.split()[0] for c in re.sub(r"\s+", " ", SCHEMA[SCHEMA.index("(") + 1:SCHEMA.index(");")]).split(",")]  # the photos table's columns, in order
_OCR_COL = _COLS.index("ocr")


def _clean_ocr(out: SimpleNamespace, tags: dict, albums: dict):
    """Text read in photos, kept to what reads as words (ocrwords.py): the library's names, titles and places count
    as words, as does a word read in several photos. The stored text is untouched."""
    texts = [r[_OCR_COL] for r in out.photos]
    if not any(texts) or not ocrwords.dictionary():  # without the word lists (pyspellchecker missing) the text stays as read
        return
    named = [t["name"] for t in tags.values()] + [a.get("name") for a in albums.values()] + [a.get("path") for a in albums.values()]
    named += [x for r in out.photos for x in (r[32], r[33], r[36], r[37], r[38])]  # title, caption, place, region, country
    known = ocrwords.known_words(ocrwords.words_of(named) | ocrwords.corpus(texts))
    cleaned = {r[0]: ocrwords.clean(r[_OCR_COL], known) for r in out.photos if r[_OCR_COL]}
    out.photos[:] = [r if r[0] not in cleaned else (*r[:_OCR_COL], cleaned[r[0]], *r[_OCR_COL + 1:]) for r in out.photos]
    out.fts_rows[:] = [f if f[0] not in cleaned else (*f[:9], cleaned[f[0]], *f[10:]) for f in out.fts_rows]


def _rank(dst, rows: SimpleNamespace, col: str, k: int):
    """A 0..1 rank across the library for an analysis score, so "blurry" means the same everywhere."""
    ranked = sorted((r[k], r[0]) for r in rows.burst_rows if r[k] is not None)
    if ranked:
        dst.executemany(f"UPDATE photos SET {col} = ? WHERE id = ?",
                        [(round(i / max(1, len(ranked) - 1), 4), pid) for i, (_, pid) in enumerate(ranked)])


def _fill(dst, rows: SimpleNamespace, albums: dict, root_path: dict, tags: dict, faces: list):
    """Every table of a new index file, from the rows computed above."""
    dst.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;" + SCHEMA)
    dst.executemany(f"INSERT INTO photos VALUES ({','.join('?' * len(_COLS))})", rows.photos)
    dst.executemany("INSERT INTO fts (rowid, name, album, title, caption, tags, people, camera, misc, ocr, caption_ai, speech) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows.fts_rows)
    _rank(dst, rows, "sharpn", 4)
    _rank(dst, rows, "focusn", 7)
    _rank(dst, rows, "aesthn", 8)
    try:
        bursts = moments.find_bursts(rows.burst_rows)
    except Exception:
        bursts = {}
    dst.executemany("UPDATE photos SET burst = ?, burst_best = ? WHERE id = ?", [(b, best, pid) for pid, (b, best, _w) in bursts.items()])
    dst.execute("CREATE INDEX photos_burst ON photos (burst)")
    dst.executemany("UPDATE photos SET reject = ? WHERE id = ?", likely_rejects(dst, bursts))
    dst.executemany("INSERT OR IGNORE INTO photo_tags VALUES (?,?)", rows.photo_tag_rows)
    present = {r[0] for r in rows.photos}
    dst.executemany("INSERT INTO faces VALUES (?,?,?,?,?,?,?)", [f for f in faces if f[0] in present])
    dst.executemany("INSERT INTO tags VALUES (?,?,?,?,?,?,?,?,?)", [
        (tid, t["pid"] if t["pid"] in tags else None, t["name"], t["full"],
         t["person"], len(rows.tag_direct[tid]), len(rows.tag_all[tid]), t["icon"] if t["icon"] in present else None, t["own"])
        for tid, t in tags.items()])
    dst.executemany("INSERT OR IGNORE INTO tag_closure VALUES (?,?)", [
        (a, tid) for tid, t in tags.items() for a in [tid] + t["anc"]])

    # album totals including sub-albums, plus a cover photo
    closure = []
    for aid, a in albums.items():
        cur, seen = aid, set()
        while cur is not None and cur not in seen:
            seen.add(cur)
            closure.append((cur, aid))
            cur = albums[cur]["pid"]
    dst.executemany("INSERT OR IGNORE INTO album_closure VALUES (?,?)", closure)
    dst.executemany("INSERT INTO albums (id, pid, path, name, root, caption, n, adate, category, icon) VALUES (?,?,?,?,?,?,?,?,?,?)", [
        (aid, a["pid"], a["path"], a["name"], root_path[a["root"]], a["caption"], rows.album_n[aid], a["date"], a["category"], a["icon"])
        for aid, a in albums.items()])
    if HIDDEN:  # added to the trash while this build ran: out of the tables too (the counts follow at the next build)
        _drop(dst, set(HIDDEN))
    dst.execute("""
        UPDATE albums SET
          n_all  = (SELECT count(*) FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id),
          ts_min = (SELECT min(ts) FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id),
          ts_max = (SELECT max(ts) FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id),
          cover  = coalesce((SELECT p.id FROM photos p WHERE p.id = albums.icon),  -- the cover someone chose
                            (SELECT p.id FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id
                             ORDER BY p.video, p.rating DESC, p.ts LIMIT 1))
    """)
    dst.execute("DELETE FROM albums WHERE n_all = 0")


def _swap_in(dst_path: Path, fill) -> None:
    """Write a new index file next to the old one (fill(connection) puts the tables in), then swap it in."""
    tmp = dst_path.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")  # another process (the MCP server) may build too
    for p in (tmp, Path(str(tmp) + "-journal")):
        p.unlink(missing_ok=True)
    dst = sqlite3.connect(tmp)
    try:
        fill(dst)
        dst.commit()
        dst.execute("INSERT INTO fts(fts) VALUES ('optimize')")
        dst.commit()
    except BaseException:
        dst.close()
        tmp.unlink(missing_ok=True)  # never leave a half-written index behind
        raise
    dst.close()
    for tail in ("-journal", "-wal", "-shm"):  # a journal left by a crash would be applied to the new file
        try:
            os.unlink(str(dst_path) + tail)
        except OSError:
            pass
    os.replace(tmp, dst_path)


def _build(dst_path: Path, source: tuple) -> dict:
    t0 = time.time()
    geo = places.geocoder()
    with _own_lock:
        own = list(_own())  # the viewer's writes named so far (writing): what they wrote is in the rows read now
    kind, ver, raw, root_path = _read_source(source)
    if HIDDEN:  # on their way to the trash: left out before anything is counted (their rows may not say so yet)
        hidden_ids = set(HIDDEN)
        raw["images"] = [r for r in raw["images"] if r[0] not in hidden_ids]
    parts = _parts(ver)
    version = ":".join(parts.values())
    last_source.update(kind=kind, version=ver)
    phases = {"read": time.time() - t0}

    all_albums = _album_rows(raw)
    # sync tools' folders (GoodSync's _gsdata_ backups, a NAS's @eaDir...) are not the library: left out with their photos
    albums = {aid: a for aid, a in all_albums.items() if not config.is_system_folder(a["rel"])}
    tags = _tag_rows(raw)
    side = _side_tables(raw, tags)
    rows = _photo_rows(raw, albums, root_path, tags, side, geo, phases)

    phases["compute"] = time.time() - t0 - sum(phases.values())
    t2 = time.time()
    stats = {"version": version, "photos": len(rows.photos), "kind": kind, "parts": parts}

    def fill(dst):
        _fill(dst, rows, albums, root_path, tags, side["faces"])
        stats.update(built=int(time.time()), build_seconds=round(time.time() - t0, 2))
        dst.executemany("INSERT INTO meta VALUES (?,?)", [(k, json.dumps(v) if k == "parts" else str(v)) for k, v in stats.items()])

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    _swap_in(dst_path, fill)
    if dst_path == libraries.index_path():  # the index the app answers from: nothing updated in place is left to make up for
        _marker(dst_path).unlink(missing_ok=True)
        _patched.update(n=0, at=0.0, first=0.0, soon=False)
        with _own_lock:
            _own()[:] = [r for r in _own() if not any(r is o for o in own)]
    HIDDEN.let_go(t0)  # this build read rows that know about every move finished before it started
    phases["write"] = time.time() - t2
    log.info("index built in %.1fs: %d photos (%s)", time.time() - t0, len(rows.photos),
             ", ".join(f"{k} {v:.1f}s" for k, v in phases.items()))
    return stats


_ids = libraries.Own(lambda: {"kept": (None, frozenset())})


def photo_ids() -> frozenset:
    """The numbers of the photos of the current library, as its index has them. What ioPix keeps about photos in
    tables of its own (checks, suggestions, favourites) is one series for every library, so a list made from those
    tables keeps only these. Read once per version of the index."""
    version = current_version()
    if version is None:
        return frozenset()
    kept_at, ids = _ids["kept"]
    if kept_at != version:
        con = open_index()
        try:
            ids = frozenset(r[0] for r in con.execute("SELECT id FROM photos"))
        finally:
            con.close()
        _ids["kept"] = (version, ids)
    return ids


def current_version(path: Path = None):
    path = Path(path or libraries.index_path())
    if not path.exists():
        return None
    try:
        con = open_index(path)
        try:
            row = con.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()
        finally:
            con.close()
        return row[0] if row else None
    except sqlite3.Error:
        return None


_embed_last = {"v": "v0"}


def _embed_signature() -> str:
    """Bursts use the content embeddings, so rebuild when that file changes; not at each save while the job runs
    (one a minute), only once it is done (its end bumps the analysis epoch)."""
    try:
        from iopix.ai.semantic import semantic  # lazy: ai.semantic -> thumbs -> photos.edits -> data.index would be an import cycle
        if semantic.running:
            return _embed_last["v"]
        st = os.stat(semantic.active.file)
        _embed_last["v"] = f"v{semantic.active.name}{int(st.st_mtime)}"
    except OSError:
        _embed_last["v"] = "v0"
    return _embed_last["v"]


_WHOLE = ("schema", "places", "analysis", "videos", "embed")  # the parts of the version that concern every photo


def _parts(source: str) -> dict:
    """What the index is made from, by name; joined, the version it is stamped with."""
    return {"schema": SCHEMA_VERSION, "source": source, "places": places.signature(),
            "analysis": analysis.signature(), "videos": videos.signature(), "embed": _embed_signature()}


# ---- the index updated in place -----------------------------------------------------------------------------------
# A change to a few photos (a rating, a tag, a title, a face named) does not rebuild the whole index: the rows of those
# photos are rewritten in the index file as it stands, with the counts and covers of the tags and folders they are or
# were in. Which photos, the index knows from the writers, who name the photos they write (writing()). Anything else
# is a full build: a tag or folder renamed, moved or removed, new analysis results, more than PATCH_MAX photos. And a full build follows the last update in place once
# things are quiet (_full_build_due): what is ranked or grouped across the library (bursts, the sharpness ranks,
# the words read in several photos) is carried over as it was for a photo updated in place, and made right then.
PATCH_MAX = 500           # more photos than this: the full build is as quick, and simpler
RECONCILE_S = 600         # a full build this long after the last update in place
RECONCILE_SOON_S = 60     # ... or this long, when a photo's date, camera or size changed, or a photo came or went (bursts are found from those)
RECONCILE_MAX_S = 3600    # ... and at least this often while the updates in place keep coming
_CARRIED = ("sharpn", "focusn", "aesthn", "burst", "burst_best", "reject", "ocr")  # ranked, grouped or cleaned across the library: kept as the last full build left them
_BURST_KEYS = ("ts", "name", "camera", "w", "h", "video", "dprec")
_own_lock = threading.Lock()
# each library's own, as its index is: the viewer's writes to it the index has not taken in yet, oldest first
# ({"before", "after", "ids"}), and the updates in place since the last full build (n None: not read from the index yet)
_own = libraries.Each(list)
_patched = libraries.Own(lambda: {"n": None, "at": 0.0, "first": 0.0, "soon": False})


def _marker(dst_path: Path) -> Path:
    """Exists while the index file is being written in place: found at a start, the process ended in the middle and
    the file cannot be trusted (its journal is in memory, see drop_photos), so the index is built anew."""
    return Path(str(dst_path) + ".patching")


def _source_now():
    if not config.INDEX_PATCH:
        return None
    try:
        return probe()[1]
    except (Unavailable, *SOURCE_ERRORS):
        return None


@contextlib.contextmanager
def writing(ids):
    """Around a write to the library that changes rows of these photos and nothing else. `ids` may be a list the
    caller fills while it writes. The index then rewrites those photos' rows instead of everything, as long as the
    library's version went from the one the index was made from to the one before this write, and is still the
    one after it: a change in between by a writer that names no photos means a full build."""
    before = _source_now()
    try:
        yield
    finally:
        reg = {"before": before, "after": _source_now() if before is not None else None, "ids": frozenset(int(i) for i in ids)}
        if reg["ids"]:
            with _own_lock:
                _own().append(reg)


def _full_build_due() -> bool:
    """Whether the full build that follows updates in place is due."""
    p = _patched
    if p["n"] is None:  # after a restart: what the index file says
        try:
            con = open_index()
            try:
                meta = dict(con.execute("SELECT key, value FROM meta WHERE key IN ('patches', 'patched', 'patch_first', 'patch_soon')"))
            finally:
                con.close()
            p.update(n=int(meta.get("patches") or 0), at=float(meta.get("patched") or 0), first=float(meta.get("patch_first") or 0),
                     soon=meta.get("patch_soon") == "1")
        except (sqlite3.Error, ValueError):
            p.update(n=0)
    if not p["n"]:
        return False
    now = time.time()
    return now - p["at"] > (RECONCILE_SOON_S if p["soon"] else RECONCILE_S) or now - p["first"] > RECONCILE_MAX_S


def _patch(src: tuple, parts: dict, dst_path: Path = None) -> bool:
    """Update the index in place for the photos that changed. False when it cannot be done that way (the caller
    builds the whole index then), True when the index is up to date."""
    if not config.INDEX_PATCH:
        return False
    try:
        with _build_lock:
            stats = _patch_locked(src, parts, Path(dst_path or libraries.index_path()))
    except Unavailable:
        raise
    except SOURCE_ERRORS as e:  # the build deals with a database that cannot be read (and says so)
        log.info("the index was not updated in place (%s)", e)
        return False
    except Exception as e:  # a full build is always right: the index is never left as it is over a fault here
        log.warning("the index could not be updated in place (%s); building it", e, exc_info=True)
        return False
    return bool(stats)


def _patch_locked(src: tuple, parts: dict, dst_path: Path):
    t0 = time.time()
    kind, ver = src
    marker = _marker(dst_path)
    if not dst_path.exists() or marker.exists():
        return None
    con = open_index(dst_path)
    try:
        meta = dict(con.execute("SELECT key, value FROM meta"))
        stored = json.loads(meta["parts"]) if meta.get("parts") else None
        if not stored or meta.get("kind") != kind or any(stored.get(k) != parts[k] for k in _WHOLE):
            return None
        tags_idx = {r[0]: r[1:] for r in con.execute("SELECT id, pid, name, full, person, icon FROM tags")}
        albums_idx = {r[0]: r[1:] for r in con.execute("SELECT id, pid, path, name, root, caption, adate, category, icon FROM albums")}
    finally:
        con.close()
    with _own_lock:
        own = list(_own())
    if stored["source"] != ver:
        # the database changed: only by the writes that named their photos? (index's version -> before the first,
        # after each -> before the next, after the last -> now)
        chain = [stored["source"], *(v for r in own for v in (r["before"], r["after"])), ver]
        if not own or None in chain or any(chain[i] != chain[i + 1] for i in range(0, len(chain), 2)):
            return None
    ids = {i for r in own for i in r["ids"]}
    if len(ids) > PATCH_MAX:
        return None
    con = tables.connect()
    try:
        raw = read_rows(con, ids)
        root_path = libdb.root_paths(con)
    finally:
        con.close()
    if HIDDEN:
        hidden_ids = set(HIDDEN)
        raw["images"] = [r for r in raw["images"] if r[0] not in hidden_ids]
    albums = {aid: a for aid, a in _album_rows(raw).items() if not config.is_system_folder(a["rel"])}
    tags = _tag_rows(raw)

    def parent(t):
        return t["pid"] if t["pid"] in tags else None

    # the tags and folders the index has must be where and what they were: the text and counts of photos not read here hang on them
    for tid, (pid, name, full, person, _icon) in tags_idx.items():
        t = tags.get(tid)
        if not t or (parent(t), t["name"], t["full"]) != (pid, name, full):
            return None
        if person:
            t["person"] = 1  # a person by a face on a photo not read here stays one
    for aid, (pid, path, name, root, *_rest) in albums_idx.items():
        a = albums.get(aid)
        if not a or (a["pid"], a["path"], a["name"], root_path.get(a["root"])) != (pid, path, name, root):
            return None
    side = _side_tables(raw, tags)
    if any(tags[tid]["person"] != row[3] for tid, row in tags_idx.items()):
        return None  # a tag became a person: every photo carrying it lists it among the people from now on
    phases = {}
    rows = _photo_rows(raw, albums, root_path, tags, side, places.geocoder(), phases, ids=ids)
    present = {r[0] for r in rows.photos}
    version = ":".join(parts.values())
    stats = {"version": version, "parts": parts, "photos": len(present)}
    idl = sorted(ids)

    def chain_of(aid):
        out, cur = [], aid
        while cur is not None and cur in albums and cur not in out:
            out.append(cur)
            cur = albums[cur]["pid"]
        return out

    def inlist(values):
        return ",".join(str(int(v)) for v in values)

    marker.touch()
    dst = sqlite3.connect(str(dst_path), timeout=15, isolation_level=None)
    try:
        dst.execute("PRAGMA journal_mode = MEMORY")  # no journal file beside an index that readers open read-only and a build replaces
        dst.execute("BEGIN IMMEDIATE")
        if dst.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()[0] != meta["version"]:
            raise sqlite3.OperationalError("the index was replaced meanwhile")
        old, old_tags = {}, set()
        for part in chunked(idl, 900):
            old.update((r[0], r) for r in dst.execute(f"SELECT * FROM photos WHERE id IN ({inlist(part)})"))
            old_tags.update(r[0] for r in dst.execute(f"SELECT DISTINCT tag_id FROM photo_tags WHERE photo_id IN ({inlist(part)})"))
        _drop(dst, idl)
        carried = [_COLS.index(c) for c in _CARRIED]
        photos = []
        for r in rows.photos:
            was = old.get(r[0])
            if was:
                r = list(r)
                for k in carried:
                    r[k] = was[k]
            photos.append(tuple(r))
        dst.executemany(f"INSERT INTO photos VALUES ({','.join('?' * len(_COLS))})", photos)
        ocr = {r[0]: r[_OCR_COL] for r in photos}
        dst.executemany("INSERT INTO fts (rowid, name, album, title, caption, tags, people, camera, misc, ocr, caption_ai, speech) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [(*f[:9], ocr.get(f[0]), *f[10:]) for f in rows.fts_rows])
        dst.executemany("INSERT OR IGNORE INTO photo_tags VALUES (?,?)", rows.photo_tag_rows)
        dst.executemany("INSERT INTO faces VALUES (?,?,?,?,?,?,?)", [f for f in side["faces"] if f[0] in present])

        # tags: the new ones, the badge pictures, and the counts of every tag these photos carry or carried (and of what is above them)
        new_tags = [tid for tid in tags if tid not in tags_idx]
        dst.executemany("INSERT INTO tags VALUES (?,?,?,?,?,0,0,NULL,?)", [(tid, parent(tags[tid]), tags[tid]["name"], tags[tid]["full"], tags[tid]["person"], tags[tid]["own"]) for tid in new_tags])
        dst.executemany("INSERT OR IGNORE INTO tag_closure VALUES (?,?)", [(a, tid) for tid in new_tags for a in [tid] + tags[tid]["anc"]])
        gone = sorted(set(old) - present)
        if gone:
            dst.execute(f"UPDATE tags SET icon = NULL WHERE icon IN ({inlist(gone)})")
        dst.executemany("UPDATE tags SET icon = (SELECT id FROM photos WHERE id = ?) WHERE id = ?",
                        [(t["icon"], tid) for tid, t in tags.items() if (t["icon"] or None) != (tags_idx.get(tid) or (None,) * 5)[4]])
        touched = sorted(old_tags | {t for t, _i in rows.photo_tag_rows} | set(new_tags))
        for part in chunked(touched, 900):
            dst.execute(f"""UPDATE tags SET
                  n = (SELECT count(*) FROM photo_tags pt WHERE pt.tag_id = tags.id),
                  n_all = (SELECT count(DISTINCT pt.photo_id) FROM photo_tags pt JOIN tag_closure c ON c.tag = pt.tag_id WHERE c.anc = tags.id)
                WHERE id IN (SELECT anc FROM tag_closure WHERE tag IN ({inlist(part)}))""")

        # folders: the ones that were empty until now, each one's properties, and the counts, dates and covers of
        # every folder these photos are or were in (and of what is above them)
        scope = set()
        for aid in {r[1] for r in old.values()} | {r[1] for r in photos}:
            scope.update(chain_of(aid))
        for aid, (_pid, _path, _name, _root, caption, adate, category, icon) in albums_idx.items():
            a = albums[aid]
            if (a["caption"], a["date"], a["category"], a["icon"]) != (caption, adate, category, icon):
                dst.execute("UPDATE albums SET caption = ?, adate = ?, category = ?, icon = ? WHERE id = ?", (a["caption"], a["date"], a["category"], a["icon"], aid))
                scope.add(aid)  # its cover may be another photo now
        for aid in sorted(scope - set(albums_idx)):
            a = albums[aid]
            dst.execute("DELETE FROM album_closure WHERE album = ?", (aid,))
            dst.executemany("INSERT OR IGNORE INTO album_closure VALUES (?,?)", [(anc, aid) for anc in chain_of(aid)])
            dst.execute("INSERT INTO albums (id, pid, path, name, root, caption, n, adate, category, icon) VALUES (?,?,?,?,?,?,0,?,?,?)",
                        (aid, a["pid"], a["path"], a["name"], root_path[a["root"]], a["caption"], a["date"], a["category"], a["icon"]))
        for part in chunked(sorted(scope), 900):
            dst.execute(f"""
                UPDATE albums SET
                  n      = (SELECT count(*) FROM photos p WHERE p.album_id = albums.id),
                  n_all  = (SELECT count(*) FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id),
                  ts_min = (SELECT min(ts) FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id),
                  ts_max = (SELECT max(ts) FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id),
                  cover  = coalesce((SELECT p.id FROM photos p WHERE p.id = albums.icon),
                                    (SELECT p.id FROM photos p JOIN album_closure c ON c.album = p.album_id WHERE c.anc = albums.id
                                     ORDER BY p.video, p.rating DESC, p.ts LIMIT 1))
                WHERE id IN ({inlist(part)})""")
            dst.execute(f"DELETE FROM albums WHERE n_all = 0 AND id IN ({inlist(part)})")

        # what bursts are found from changed, or a photo came or went: the full build follows sooner
        keys = [_COLS.index(c) for c in _BURST_KEYS]
        soon = set(old) != present or any(tuple(r[k] for k in keys) != tuple(old[r[0]][k] for k in keys) for r in photos)
        now = time.time()
        first = float(meta.get("patch_first") or 0) if int(meta.get("patches") or 0) else now
        soon = soon or (meta.get("patch_soon") == "1" and int(meta.get("patches") or 0) > 0)
        done = {"version": version, "parts": json.dumps(stats["parts"]), "photos": dst.execute("SELECT count(*) FROM photos").fetchone()[0],
                "patches": int(meta.get("patches") or 0) + 1, "patched": round(now, 3), "patch_first": round(first, 3), "patch_soon": int(soon)}
        dst.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [(k, str(v)) for k, v in done.items()])
        dst.execute("COMMIT")
    except BaseException:
        try:
            dst.execute("ROLLBACK")
            marker.unlink(missing_ok=True)  # the file is as it was
        except sqlite3.Error:
            pass  # the marker stays: the next look builds the index anew
        raise
    finally:
        dst.close()
    marker.unlink(missing_ok=True)
    last_source.update(kind=kind, version=ver)
    _patched.update(n=done["patches"], at=now, first=first, soon=soon)
    with _own_lock:
        _own()[:] = [r for r in _own() if not any(r is o for o in own)]
    log.info("index updated in place in %.2fs: %d photos", time.time() - t0, len(ids))
    return stats


def ensure_fresh() -> bool:
    """Bring the index up to date when anything it is made from changed: the library, analysis results,
    embeddings, or this schema. A change to a few photos is written into the index in place (_patch); anything
    else builds it anew. True if the index changed."""
    src = probe()
    parts = _parts(src[1])
    with _own_lock:
        own = bool(_own())
    if current_version() == ":".join(parts.values()) and not own and not _marker(libraries.index_path()).exists():
        last_source.update(kind=src[0], version=src[1])
        if not _full_build_due():
            return False
    elif not _full_build_due() and _patch(src, parts):
        return True
    build(source=src)
    return True


if __name__ == "__main__":
    print(build())
