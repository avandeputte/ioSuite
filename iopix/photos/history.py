"""The change log: every change the viewer makes to a photo, kept for good in pix_photo_history.

One row per photo and change: when, who, what (a sentence), the details (the values before and after),
and what can bring it back:
- "undo": the values from before the change, applied again through the editing engine;
- "sidecar": a copy of the sidecar as it was just before the change (data/history/), put back in place;
- "original": the image file as it was before the viewer first wrote into it (data/file-backups/);
- "deleted": a deleted photo's files in data/deleted-photos/, put back and registered again.
A restore works as long as its backup is still there; what it did is logged as a change of its own.
"""
import contextvars
import json
import logging
import os
import shutil
import time
from pathlib import Path

from iosuite_shared import stamp
from iopix import config, libraries
from iopix.data import index, appdb
from iopix.photos import consistency, edits
from iopix.library.db import in_chunks
from iosuite_shared.errors import Invalid

log = logging.getLogger("iopix.photos.history")
SNAP_DIR = config.DATA_DIR / "history"
user = contextvars.ContextVar("history_user", default=None)  # set per request by the server
FIELD_LABEL = {"rating": "Rating", "title": "Title", "caption": "Caption", "taken": "Date",
               "gps": "Location", "template": "Metadata template", "add_tags": "Tags added", "remove_tags": "Tags removed",
               "date_precision": "Date known"}
PRECISION_TEXT = {"exact": "exactly", "month": "month and year", "year": "year only", "unknown": "unknown"}


def actor() -> str:
    return user.get() or "system"


def snapshot(photo_id: int, sidecar: str) -> str:
    """A copy of the sidecar as it is now, for the change about to be made. '' when there is none."""
    if not os.path.isfile(sidecar):
        return ""
    d = SNAP_DIR / f"{int(photo_id) % 256:02x}"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"{int(photo_id)}-{time.time_ns()}.xmp"
    try:
        shutil.copy2(sidecar, dst)
    except OSError as e:
        log.warning("history: no sidecar copy for photo %s: %s", photo_id, e)
        return ""
    return str(dst)


def _file_copy(path):
    """The backed-up original of this image file, when there is one."""
    if not path:
        return None
    try:
        from iopix.photos import edits  # lazy: photos.edits -> photos.consistency -> photos.history would be an import cycle
        b = edits.file_backup_path(path)
        return str(b) if b.exists() else None
    except Exception:
        return None


def record(rows: list):
    """rows: [{photo_id, action, summary, details?, undo?, sidecar?, path?, library?}], one transaction. Each entry
    also records the backed-up original of the photo's image file (file_copy) when one exists. An entry belongs to
    the library its photo is in: the one the change was made in, unless the row names another (a change to one of
    the family's tags also rewrites the sidecars of people's own photos that carry it, and each of those entries is
    in its owner's log, not the family's)."""
    if not rows:
        return
    now, who, here = int(time.time()), actor(), libraries.current.get()
    try:
        with appdb.writer() as con:
            con.executemany("INSERT INTO pix_photo_history (photo_id, created_at, user_name, action, summary, details, undo_values, sidecar_copy, path, file_copy, library_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            [(int(r["photo_id"]), now, r.get("user") or who, r["action"], r["summary"][:500],
                              json.dumps(r.get("details")) if r.get("details") is not None else None,
                              json.dumps(r.get("undo")) if r.get("undo") is not None else None,
                              r.get("sidecar") or None, r.get("path"), r.get("file_copy") or _file_copy(r.get("path")),
                              int(r.get("library", here))) for r in rows])
    except Exception as e:  # the change itself stands; the log entry is what is lost
        log.warning("history: %d entries were not recorded: %s", len(rows), e)
    # each photo's record of who changed it last, with what and from where (iosuite_shared.stamp), as for every item
    by_action: dict = {}
    for r in rows:
        by_action.setdefault(str(r["action"])[:60], set()).add(int(r["photo_id"]))
    for action, ids in by_action.items():
        stamp.touch_many("iopix", "photo", sorted(ids), "changed", action.replace("_", " "))


def _fmt(field, v) -> str:
    if v is None or v == "" or v == []:
        return "none"
    if field == "rating":
        return "★" * int(v) if int(v) > 0 else "none"
    if field == "gps":
        return f"{v['lat']:.5f}, {v['lon']:.5f}" if isinstance(v, dict) else str(v)
    if field in ("add_tags", "remove_tags"):
        return ", ".join(t.split("/")[-1] for t in v)
    if field == "template":
        return "applied"
    if field == "date_precision":
        return PRECISION_TEXT.get(v, str(v))
    s = str(v)
    return f"“{s[:80]}{'…' if len(s) > 80 else ''}”"


def describe_edit(before: dict, ch: dict) -> str:
    parts = []
    for f, v in ch.items():
        if f == "shift" or f not in FIELD_LABEL:
            continue
        if f in ("add_tags", "remove_tags"):
            if v:
                parts.append(f"{FIELD_LABEL[f]}: {_fmt(f, v)}")
        else:
            parts.append(f"{FIELD_LABEL[f]}: {_fmt(f, before.get(f))} → {_fmt(f, v)}")
    return "; ".join(parts) or "Metadata rewritten"


def _photos_of_person(tag_id: int) -> list:
    """Photo ids where this person (or a tag under it) is tagged or has a face region, from the index."""
    con = index.open_index()
    try:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT pt.photo_id FROM photo_tags pt JOIN tag_closure c ON c.tag = pt.tag_id WHERE c.anc = ? "
            "UNION SELECT DISTINCT f.photo_id FROM faces f JOIN tag_closure c ON c.tag = f.tag_id WHERE c.anc = ?", (int(tag_id), int(tag_id)))]
    finally:
        con.close()


def users() -> list:
    """Who made the changes in the current library's log."""
    with appdb.reader() as con:
        return [r[0] for r in con.execute("SELECT DISTINCT user_name FROM pix_photo_history WHERE library_id = ? AND user_name IS NOT NULL ORDER BY user_name",
                                          (libraries.current.get(),))]


def entries(photo_id: int = None, limit: int = 100, offset: int = 0, action: str = None, q: str = None, person: int = None,
            user: str = None, since: int = None, until: int = None) -> dict:
    """The change log of the current library, newest first. q: words in the summary, file path or name, or user;
    person: a person tag id (photos where they are tagged or have a face); user; since / until: Unix times."""
    where, params = ["library_id = ?"], [libraries.current.get()]
    if person:
        ids = _photos_of_person(person)
        if not ids:
            return {"total": 0, "entries": []}
        where.append(f"photo_id IN ({','.join(str(int(i)) for i in ids)})")
    with appdb.reader() as con:
        if photo_id is not None:
            where.append("photo_id = ?"); params.append(int(photo_id))
        if action:
            where.append("action = ?"); params.append(action)
        for word in (q or "").split()[:6]:
            like = f"%{word}%"
            where.append("(summary LIKE ? OR path LIKE ? OR user_name LIKE ? OR details LIKE ?)"); params += [like, like, like, like]
        if user:
            where.append("user_name = ?"); params.append(user)
        if since:
            where.append("created_at >= ?"); params.append(int(since))
        if until:
            where.append("created_at < ?"); params.append(int(until))
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = con.execute(f"SELECT count(*) FROM pix_photo_history{w}", params).fetchone()[0]
        rows = con.execute(f"SELECT id, photo_id, created_at, user_name, action, summary, details, undo_values, sidecar_copy, path, file_copy FROM pix_photo_history{w} "
                           f"ORDER BY id DESC LIMIT ? OFFSET ?", params + [int(limit), int(offset)]).fetchall()
        was_trashed = [int(r[1]) for r in rows if r[4] == "trashed" and r[1]]
        in_trash = {x[0] for x in in_chunks(con, "SELECT photo_id FROM pix_trash WHERE photo_id IN ({ids})", was_trashed)} if was_trashed else set()
    known_paths = _paths([r[1] for r in rows if not r[9]])
    out = []
    for r in rows:
        details = json.loads(r[6]) if r[6] else None
        path = r[9] or known_paths.get(r[1])
        backup = r[10] if r[10] and os.path.isfile(r[10]) else (str(edits.file_backup_path(path)) if path and edits.file_backup_path(path).exists() else None)
        d = {"id": r[0], "photo": r[1], "ts": r[2], "user": r[3], "action": r[4], "summary": r[5], "details": details, "path": path,
             "sidecar_copy": r[8] if r[8] and os.path.isfile(r[8]) else None, "file_copy": backup}
        restore = []
        if r[7]:
            restore.append("undo")
        if r[4] == "trashed" and r[1] in in_trash:
            restore.append("trash")
        if r[8] and os.path.isfile(r[8]):
            restore.append("sidecar")
        if r[4] == "deleted" and r[9] and _deleted_backup(r[6]):
            restore.append("deleted")
        elif backup and r[4] not in ("restore", "lossless", "filerepair"):
            restore.append("original")  # the image file as it was before the viewer first wrote into it (a rotate, crop or repair: Undo)
        d["restore"] = restore
        out.append(d)
    return {"total": total, "entries": out}


def _paths(ids: list) -> dict:
    """{photo: path} from the index, for entries recorded without one."""
    if not ids:
        return {}
    try:
        from iopix.library import writes  # lazy: library.writes -> photos.history would be an import cycle
        return dict(writes.photo_paths(list(set(ids))))
    except Exception:
        return {}


def _deleted_backup(details_json):
    try:
        d = json.loads(details_json or "{}")
    except ValueError:
        return None
    b = d.get("backup")
    return b if b and Path(b).is_dir() else None


def get(entry_id: int) -> dict:
    with appdb.reader() as con:
        r = con.execute("SELECT id, photo_id, action, details, undo_values, sidecar_copy, path, file_copy FROM pix_photo_history WHERE id = ? AND library_id = ?",
                        (int(entry_id), libraries.current.get())).fetchone()
    if not r:
        return None
    return {"id": r[0], "photo": r[1], "action": r[2], "details": json.loads(r[3]) if r[3] else {}, "undo": json.loads(r[4]) if r[4] else None,
            "sidecar": r[5], "path": r[6], "file_copy": r[7]}


def restore(entry_id: int, kind: str) -> dict:
    """Bring back what a change log entry allows: undo | sidecar | original | deleted."""
    e = get(entry_id)
    if not e:
        raise LookupError("No such change")
    pid = e["photo"]
    if kind == "deleted":
        return _restore_deleted(e)
    if kind == "trash":  # back out of the trash
        from iopix.photos import organize  # lazy: photos.organize -> photos.history would be an import cycle
        if not organize.listing([pid]):
            raise FileNotFoundError("That photo is no longer in the trash")
        r = organize.restore([pid])
        if not r["restored"]:
            raise Invalid(r["failed"][0]["error"] if r["failed"] else "Could not restore it")
        return {"restored": "trash", "id": r["restored"][0]}
    if kind == "undo" and e["action"] == "moved" and (e["undo"] or {}).get("move"):
        from iopix.photos import organize  # lazy: photos.organize -> photos.history would be an import cycle
        back = e["undo"]["move"]
        r = organize.move_photos([pid], int(back["album"]), back.get("name"))
        if r["failed"]:
            raise Invalid(r["failed"][0]["error"])
        return {"undone": 1}
    if kind == "undo" and e["action"] == "lossless":
        from iopix.photos import lossless  # lazy: photos.lossless -> photos.history would be an import cycle
        return lossless.undo(e)
    if kind == "undo" and e["action"] == "filerepair":
        from iopix.photos import filecheck  # lazy: photos.filecheck -> photos.history would be an import cycle
        return filecheck.undo(e)
    photo = _photo(pid)
    if not photo:
        raise LookupError("That photo is not in the library any more")
    if kind == "undo" and e["action"] == "face":
        from iopix.faces import facemgr  # lazy: faces.facemgr -> photos.history would be an import cycle
        ops = (e["undo"] or {}).get("face_ops")
        if not ops:
            raise Invalid("This face change cannot be undone")
        res = facemgr.apply_many([{**o, "image": pid} for o in ops], background=True)
        bad = [r for r in res if "error" in r]
        if bad:
            raise Invalid(f"Could not undo it: {bad[0]['error']}")
        record([{"photo_id": pid, "action": "restore", "summary": f"Change #{entry_id} undone", "path": photo["path"]}])
        return {"undone": len(res)}
    if kind == "undo":
        if not e["undo"]:
            raise Invalid("This change has nothing to undo")
        r = edits.apply([photo], e["undo"])
        if r["edited"]:
            record([{"photo_id": pid, "action": "restore", "summary": f"Change #{entry_id} undone", "path": photo["path"]}])
        return r
    if kind == "sidecar":
        if not e["sidecar"] or not os.path.isfile(e["sidecar"]):
            raise FileNotFoundError("The copy of the sidecar from before this change is gone")
        side = edits.sidecar_path(photo["path"])
        mine = snapshot(pid, side)
        edits.ensure_backup(side, photo["path"])
        shutil.copy2(e["sidecar"], side)
        _library_from_sidecar(photo)
        record([{"photo_id": pid, "action": "restore", "summary": f"Sidecar put back as it was before change #{entry_id}", "sidecar": mine, "path": photo["path"]}])
        return {"restored": "sidecar"}
    if kind == "original":
        b = Path(e["file_copy"]) if e.get("file_copy") and os.path.isfile(e["file_copy"]) else edits.file_backup_path(photo["path"])
        if not b.exists():
            raise FileNotFoundError("The original of this file is no longer in file-backups")
        with appdb.reader() as vcon:  # a rotate, crop or repair from this entry on changed the size, orientation and face regions in the library too:
            edits_since = [r[0] for r in vcon.execute("SELECT id FROM pix_photo_history WHERE photo_id = ? AND action IN ('lossless', 'filerepair') AND id >= ?",
                                                      (pid, entry_id))]
            undone = {(_json(r[0]) or {}).get("undid") for r in vcon.execute("SELECT details FROM pix_photo_history WHERE photo_id = ? AND action = 'restore' AND id > ?",
                                                                            (pid, entry_id))}
        later = len([i for i in edits_since if i not in undone])
        if later:  # putting the old pixels back under those rows would leave them wrong: those edits are undone first, each restoring its rows
            raise Invalid(f"Undo the {later} rotate/crop/repair {'edit' if later == 1 else 'edits'} of this photo from here on first (each puts its size and face regions back), then restore the original")
        from iopix.photos import lossless  # lazy: photos.lossless -> photos.history would be an import cycle
        from iopix.library import writes  # lazy: library.writes -> photos.history would be an import cycle
        keep = lossless.copy_before(photo["path"])  # what the file is now (rotations and crops since), kept with this entry
        shutil.copy2(b, photo["path"])
        # the row says "look at this file again": the scanner reads its dimensions and orientation back
        writes.file_rewritten(pid, photo["path"])
        lossless.forget_checksum(pid)
        record([{"photo_id": pid, "action": "restore", "summary": "Image file put back as it was before ioPix first wrote into it", "path": photo["path"],
                 "file_copy": keep, "details": {"kept": keep}}])
        index.build()
        return {"restored": "original"}
    raise Invalid("Unknown kind of restore")


def _json(text):
    try:
        v = json.loads(text) if text else None
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _photo(pid: int):
    con = index.open_index()
    try:
        r = con.execute("SELECT id, path FROM photos WHERE id = ?", (int(pid),)).fetchone()
    finally:
        con.close()
    return {"id": r[0], "path": r[1]} if r else None


def _existing_tags(paths) -> list:
    """Those of these tag paths the library has (an old sidecar or deletion record may name a tag deleted since)."""
    from iopix.library import db as libdb  # lazy: library.db -> ... -> photos.history would be an import cycle
    with libdb.reader() as con:
        tree = libdb.tag_tree(con)
        have = {libdb.tag_path(tree, t) for t in tree}
    return sorted(t for t in paths if t in have)


def _library_from_sidecar(photo: dict):
    """After a sidecar was put back: what it says about rating, title, caption and keyword tags goes into the
    library (a field the sidecar does not hold is left alone). People are not taken from it: faces live in the
    library, and the sidecar's regions and tag list are written again from there, so an old sidecar can never
    take a person or a face box off the photo."""
    from iopix.faces import facemgr  # lazy: faces.facemgr -> photos.history would be an import cycle
    from iopix.library import writes  # lazy: library.writes -> photos.history would be an import cycle
    side = edits.sidecar_path(photo["path"])
    vals = consistency.exif_read([side]).get(side) or {}
    con = index.open_index()
    try:
        people = {r[0] for r in con.execute("SELECT full FROM tags WHERE person = 1")}
    finally:
        con.close()
    with edits.lock:
        db_tags = set(index.tag_paths([photo["id"]]).get(photo["id"], []))
        ch = {}
        if vals.get("_present"):
            if vals.get("rating") is not None:
                ch["rating"] = int(vals.get("rating") or 0)
            for f in ("title", "caption"):
                if vals.get(f) is not None:
                    ch[f] = consistency.norm(f, vals.get(f)) or ""
            want = {t for t in consistency.norm("tags", vals.get("tags")) if t not in people and not t.startswith("People/")}
            have = {t for t in db_tags if t not in people and not t.startswith("People/")}
            ch["add_tags"], ch["remove_tags"] = _existing_tags(want - have), sorted(have - want)
        if ch:
            writes.apply_edits({photo["id"]: ch})
    facemgr.write_regions_many([photo["id"]])  # people and face boxes back in, from the library


def _restore_deleted(e: dict) -> dict:
    """Put a deleted photo's files back where they were and add it to the library again, with its
    rating, title, caption and tags (they are in the restored sidecar, and in the record of the deletion)."""
    from iopix.photos import folders  # lazy: photos.folders -> photos.history would be an import cycle
    from iopix.library import writes  # lazy: library.writes -> photos.history would be an import cycle
    d = e["details"] or {}
    backup = Path(d.get("backup") or "")
    files = d.get("files") or []
    if not backup.is_dir() or not files or not d.get("root"):
        raise FileNotFoundError("The copy of this photo is no longer in deleted-photos")
    root = Path(d["root"])  # the library folder it was deleted from
    main_file = root / files[0]
    if main_file.exists():
        raise FileExistsError(f"A file is already at {main_file}; move it away first")
    album = folders.album_for_dir(main_file.parent)
    if album is None:
        raise LookupError(f"The folder {main_file.parent} is not in the library any more")
    for f in files:
        src, dst = backup / f, root / f
        if src.exists() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    added = folders.register(album, [folders.staged_entry(main_file)])
    new_id = added[0]["id"]
    con = appdb.connect()
    try:  # the photo's history continues under its new id
        con.execute("UPDATE pix_photo_history SET photo_id = ? WHERE photo_id = ?", (new_id, e["photo"]))
        con.commit()
    finally:
        con.close()
    record([{"photo_id": new_id, "action": "restore", "summary": f"Restored from deleted-photos ({backup.name})", "path": str(main_file)}])
    from iopix.photos import scanner  # lazy: photos.scanner -> photos.history would be an import cycle
    scanner.complete([new_id])  # its full rows, as for an upload: dates, position, tags and faces from the file and sidecar
    ch = {k: d.get(k) for k in ("rating", "title", "caption") if d.get(k) not in (None, "")}
    if "rating" in ch:
        ch["rating"] = max(int(ch["rating"] or 0), 0)
    if d.get("tags"):
        ch["add_tags"] = _existing_tags(d["tags"])
    if ch:
        writes.apply_edits({new_id: ch})
    return {"restored": "deleted", "id": new_id}
