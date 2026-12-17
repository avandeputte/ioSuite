"""Writing the library: one transaction at a time, and the rows an edit changes.

Every module that changes the library (edits, tags, faces, folders, uploads, the file scanner) writes through
`write_transaction`: one writer at a time in this process, everything in one transaction, rolled back on any
error. `batch` is the same for an endpoint that changes many photos, each with its own savepoint, so one that
fails leaves the others standing. `apply_edits` writes what the Edit dialog and the info panel change: rating,
title, caption, date taken, GPS position, metadata template and keyword tags.
"""
import datetime
import math
import logging
import os
from contextlib import contextmanager

from iopix import jobs
from iopix.library import db as libdb
from iopix.library.db import LibraryError, in_chunks
from iopix.data import index

log = logging.getLogger(__name__)
__all__ = ["LibraryError", "write_transaction", "AfterList", "batch", "gps_text", "photo_paths", "apply_edits"]


@contextmanager
def write_transaction():
    """One write to the library: START TRANSACTION, the caller's statements, COMMIT. Any error rolls back; the
    connection is always closed."""
    libdb.write_lock.acquire()
    try:
        con = libdb.connect(write=True)
    except BaseException:
        libdb.write_lock.release()
        raise
    try:
        con.begin_write()
        yield con
        con.commit()
    except BaseException:
        try:
            con.rollback()
        except Exception:
            pass
        raise
    finally:
        con.close()
        libdb.write_lock.release()


class AfterList(list):
    """The `after` list a batch hands each item: callables to run once the transaction is through, plus `revert`,
    callables that put the item's file back as it was should the whole transaction be refused at commit."""

    def __init__(self):
        super().__init__()
        self.revert = []


def batch(items: list, per_item) -> dict:
    """A batch endpoint's loop as one write: one transaction, and per_item(con, item, after) for each item inside it. An item that raises is rolled back to its savepoint and
    recorded in `failed` with the message; the others stand. Returns {done: [items], failed: [{id, error}]}. per_item
    does the item's file work too, so a batch is never a photo with its rows changed and its file not (or the
    reverse). Work that must see the committed rows (a sidecar written from them) goes into `after`, a list of
    callables run once the transaction is through, for the items that succeeded."""
    done, failed = [], []
    if not items:
        return {"done": done, "failed": failed}
    later, reverts = [], []
    try:
        with write_transaction() as con:
            for n, item in enumerate(items):
                con.execute(f"SAVEPOINT item{n}")
                after = AfterList()
                try:
                    per_item(con, item, after)
                except Exception as e:
                    con.execute(f"ROLLBACK TO SAVEPOINT item{n}")
                    con.execute(f"RELEASE SAVEPOINT item{n}")
                    for fn in after.revert:  # the item's file, if it was already replaced
                        fn()
                    failed.append({"id": item.get("id") if isinstance(item, dict) else item, "error": str(e)[:jobs.ERROR_TEXT_MAX]})
                    continue
                con.execute(f"RELEASE SAVEPOINT item{n}")
                done.append(item)
                later.extend(after)
                reverts.extend(after.revert)
    except BaseException:  # the transaction was refused at commit: the files follow the rows back
        for fn in reversed(reverts):
            try:
                fn()
            except Exception as e:
                log.warning("batch: a file could not be put back after the refused transaction: %s", e)
        raise
    for fn in later:
        fn()
    return {"done": done, "failed": failed}


def stamp_files(items: list, into_files=()) -> int:
    """items: [(photo id, path)] whose sidecar ioPix just wrote from what the library holds; into_files: the ids among
    them whose image file it wrote into as well. The file scanner takes a file whose time or size no longer matches
    its row for one changed elsewhere, and reads it again; the row takes the new time (the later of the file's and
    the sidecar's) so that ioPix's own write is not such a change, and, for a file ioPix wrote into, its new size and
    fingerprint at once, so a copy of that file is recognised from then on. An image file that changed without ioPix
    writing into it is left to the scanner's next pass. Never raises: the scanner then looks at these files once
    more, nothing else."""
    if not items:
        return 0
    from iopix.photos import scanner  # lazy: photos.scanner imports this module
    into_files = {int(i) for i in into_files}
    try:
        con = libdb.connect()
        try:
            known = {r[0]: (r[1], r[2]) for r in in_chunks(con, "SELECT id, modificationDate, fileSize FROM Images WHERE id IN ({ids})", [int(i) for i, _p in items])}
            how = scanner.hash_version(con) if into_files else None
        finally:
            con.close()
        rows, rewritten = [], []
        for iid, path in items:
            st, was = libdb.file_stamp(path), known.get(int(iid))
            if not st or not was:
                continue
            if int(iid) in into_files:
                rewritten.append((scanner.unique_hash(path, how), st[1], st[0], int(iid)))
                continue
            if not was[0] or st[0] == was[0]:
                continue
            try:
                recorded = datetime.datetime.fromisoformat(str(was[0])[:23]).timestamp()
                own = os.stat(path).st_mtime
            except (OSError, ValueError):
                continue
            if st[1] == was[1] and own <= recorded + 2:
                rows.append((st[0], int(iid)))
        if rows or rewritten:
            with index.writing([i for _stamp, i in rows] + [r[3] for r in rewritten]), write_transaction() as con:
                con.executemany("UPDATE Images SET modificationDate = ? WHERE id = ?", rows)
                con.executemany("UPDATE Images SET uniqueHash = COALESCE(?, uniqueHash), fileSize = ?, modificationDate = ? WHERE id = ?", rewritten)
        return len(rows) + len(rewritten)
    except Exception as e:
        log.warning("the files' new times were not recorded: %s", e)
        return 0


def file_rewritten(iid: int, path: str, con=None):
    """A file ioPix changed itself (a rotate, a crop, a repair, a copy put back), once it is in its final state:
    its row takes the file's new fingerprint and size at once, so a copy of the file is recognised from then on,
    and loses its stamp, so the file scanner reads the file's rows again on its next pass. A file that cannot be
    read right now keeps the fingerprint it had. con: the transaction this is part of; on its own otherwise."""
    from iopix.photos import scanner  # lazy: photos.scanner imports this module

    def write(c):
        c.execute("UPDATE Images SET uniqueHash = COALESCE(?, uniqueHash), fileSize = ?, modificationDate = NULL WHERE id = ?",
                  (scanner.unique_hash(path, scanner.hash_version(c)), os.path.getsize(path), int(iid)))
    if con is not None:
        write(con)
        return
    with index.writing([int(iid)]), write_transaction() as c:
        write(c)


def gps_text(is_lat: bool, v: float) -> str:
    """A coordinate as text, degrees and decimal minutes: 'DDD,MM.mmmmmmmmN'."""
    ref = ("N" if v >= 0 else "S") if is_lat else ("E" if v >= 0 else "W")
    v = abs(v)
    deg = math.floor(v)
    return f"{deg},{(v - deg) * 60.0:.8f}{ref}"


def _set_position(con, image_id: int, g):
    if not g:
        con.execute("DELETE FROM ImagePositions WHERE imageid = ?", (image_id,))
        return
    lat, lon = float(g["lat"]), float(g["lon"])
    alt = float(g["alt"]) if g.get("alt") is not None else None
    acc = float(g["accuracy"]) if g.get("accuracy") else None  # how far off it may be, in metres (ImagePositions.accuracy)
    con.execute("REPLACE INTO ImagePositions (imageid, latitude, latitudeNumber, longitude, longitudeNumber, altitude, "
                "orientation, tilt, roll, accuracy, description) VALUES (?,?,?,?,?,?,NULL,NULL,NULL,?,NULL)",
                (image_id, gps_text(True, lat), lat, gps_text(False, lon), lon, alt, acc))


def _set_copyright(con, image_id: int, template: dict):
    """A metadata template: each property it names is replaced; copyright and usage terms carry the x-default
    language in extraValue."""
    from iopix.photos.edits import TEMPLATE_FIELDS  # lazy: photos.edits -> library.writes would be an import cycle
    for prop, value in template.items():
        if prop not in TEMPLATE_FIELDS:
            continue
        con.execute("DELETE FROM ImageCopyright WHERE imageid = ? AND property = ?", (image_id, prop))
        value = (value or "").strip()
        if value:
            extra = "x-default" if prop in ("copyrightNotice", "rightsUsageTerms") else None
            con.execute("INSERT INTO ImageCopyright (imageid, property, value, extraValue) VALUES (?,?,?,?)",
                        (image_id, prop, value, extra))


def _set_comment(con, image_id: int, ctype: int, text: str, date: str = None):
    """type 1 = caption, 3 = title; the entry edited here is language x-default with no author."""
    # every x-default entry of this kind, whoever wrote it (the authorless one first): the sidecar holds one x-default
    # value with no author, so the database keeps one too; other languages stay as they are
    rows = con.execute("SELECT id FROM ImageComments WHERE imageid = ? AND type = ? AND language = 'x-default' "
                       "ORDER BY CASE WHEN author IS NULL OR author = '' THEN 0 ELSE 1 END, id", (image_id, ctype)).fetchall()
    if not text:
        con.executemany("DELETE FROM ImageComments WHERE id = ?", rows)
    elif rows:
        con.execute("UPDATE ImageComments SET comment = ?, author = NULL, date = coalesce(?, date) WHERE id = ?", (text, date, rows[0][0]))
        con.executemany("DELETE FROM ImageComments WHERE id = ?", rows[1:])
    else:
        con.execute("INSERT INTO ImageComments (imageid, type, language, author, date, comment) VALUES (?,?,?,?,?,?)",
                    (image_id, ctype, "x-default", None, date, text))


def photo_paths(ids: list) -> list:
    """[(id, file path)] from the search index."""
    out = []
    con = index.open_index()
    try:
        out = [tuple(r) for r in in_chunks(con, "SELECT id, path FROM photos WHERE id IN ({ids})", map(int, ids))]
    finally:
        con.close()
    return out


def apply_edits(changes: dict) -> dict:
    """changes: {photo id: {rating, title, caption, caption_date, taken, gps, template, add_tags, remove_tags}}, each
    key optional. Writes them into the library in one transaction and tells the index which photos changed. A tag
    is named by its full path and must exist. Returns {applied: [ids], skipped: [{id, reason}]}."""
    applied, skipped = [], []
    if not changes:
        return {"applied": applied, "skipped": skipped}
    with index.writing(applied):  # these photos and nothing else: the index rewrites their rows only
        with write_transaction() as con:
            tags = libdb.tag_tree(con)
            by_full = {libdb.tag_path(tags, tid): tid for tid in tags}
            for image_id, e in changes.items():
                image_id = int(image_id)
                if not con.execute("SELECT 1 FROM Images WHERE id = ? AND status = 1", (image_id,)).fetchone():
                    skipped.append({"id": image_id, "reason": "no longer in the library"})
                    continue
                add = [(t, by_full.get(t)) for t in e.get("add_tags", [])]
                rem = [(t, by_full.get(t)) for t in e.get("remove_tags", []) if by_full.get(t) is not None]  # a tag the library lacks is off already
                missing = [t for t, tid in add if tid is None]
                if missing:
                    skipped.append({"id": image_id, "reason": f"tag not found: {', '.join(missing)}"})
                    continue
                if ("rating" in e or "taken" in e) and not con.execute("SELECT 1 FROM ImageInformation WHERE imageid = ?", (image_id,)).fetchone():
                    con.execute("INSERT INTO ImageInformation (imageid) VALUES (?)", (image_id,))
                if "rating" in e:
                    con.execute("UPDATE ImageInformation SET rating = ? WHERE imageid = ?", (max(0, min(5, int(e["rating"]))), image_id))
                if "taken" in e:
                    con.execute("UPDATE ImageInformation SET creationDate = ? WHERE imageid = ?", (e["taken"] + ".000", image_id))
                if "gps" in e:
                    _set_position(con, image_id, e["gps"])
                if "template" in e:
                    _set_copyright(con, image_id, e["template"])
                if "title" in e:
                    _set_comment(con, image_id, 3, e["title"])
                if "caption" in e:
                    stamp = e.get("caption_date")
                    _set_comment(con, image_id, 1, e["caption"], stamp + ".000" if stamp else None)
                for _, tid in add:
                    con.execute("INSERT OR IGNORE INTO ImageTags (imageid, tagid) VALUES (?,?)", (image_id, tid))
                for _, tid in rem:
                    # a person with a face box on the photo stays: the box says they are in it, and only a face change
                    # (remove or rename the face) takes them off. A tag removal never deletes face regions.
                    if con.execute("SELECT 1 FROM ImageTagProperties WHERE imageid = ? AND tagid = ? AND property IN ('tagRegion', 'autodetectedFace')",
                                   (image_id, tid)).fetchone():
                        continue
                    con.execute("DELETE FROM ImageTags WHERE imageid = ? AND tagid = ?", (image_id, tid))
                applied.append(image_id)
    return {"applied": applied, "skipped": skipped}
