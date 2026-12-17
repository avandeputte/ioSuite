"""Deleting photos for good: from the disk, from the library and from everything ioPix keeps about them, with a
copy of the files first.

The copy, before anything is removed: the image file and its sidecar(s) go to data/deleted-photos/<time>/, under
their folder path, with manifest.json listing what was deleted (path, id, hash, date, rating, title, caption,
tags).

Then, in this order, so a failure never leaves a photo half deleted in the library:
1. one transaction removes the photo's row and every row about it (camera,
   position, video, credits, properties, tags, faces, versions) and clears it as a tag's or folder's
   picture;
2. the file and its sidecars are removed from the disk: "photo.jpg.xmp" always, and "photo.xmp" when no
   other file in the folder shares that base name;
3. ioPix forgets the photo: favorites, albums, AI results, face vectors, look-alike pairs,
   the consistency report, search embeddings, thumbnails.
"""
import json
import logging
import os
import shutil
import time
from pathlib import Path

from iopix import config
from iopix.library import db as libdb, writes
from iopix.data import appdb
from iopix.library.db import chunked
from iopix.photos import history
from iopix.photos.paths import sidecars
from iopix.ai import semantic

log = logging.getLogger("iopix.photos.deletion")
BACKUP_DIR = config.DATA_DIR / "deleted-photos"
PHOTO_TABLES = ("pix_photo_camera", "pix_photo_positions", "pix_photo_video", "pix_photo_credits", "pix_photo_properties", "pix_photo_tags", "pix_faces")
VIEWER_TABLES = (("pix_favorite_photos", "photo_id"), ("pix_album_photos", "photo_id"), ("pix_ai_scans", "photo_id"), ("pix_ai_quality", "photo_id"),
                 ("pix_ai_text", "photo_id"), ("pix_ai_face_count", "photo_id"), ("pix_ai_objects", "photo_id"), ("pix_ai_descriptions", "photo_id"), ("pix_ai_looks", "photo_id"), ("pix_ai_face_ages", "photo_id"),
                 ("pix_ai_face_embeddings", "photo_id"), ("pix_ai_person_references", "photo_id"), ("pix_metadata_check", "photo_id"), ("pix_image_data_checksums", "photo_id"), ("pix_quality_accepted", "photo_id"),
                 ("pix_ai_similar_photos", "photo_id"), ("pix_ai_similar_photos", "similar_photo_id"), ("pix_face_rejections", "photo_id"), ("pix_offers", "photo_id"))


def _roots() -> list:
    try:
        with libdb.reader() as con:
            return [Path(v) for v in libdb.root_paths(con).values()]
    except Exception:
        return [Path(str(config.PHOTOS_ROOT))]


def _root_of(path: str) -> Path:
    """The library folder this file sits in (the first one when none matches)."""
    p = Path(path)
    for r in _roots():
        try:
            p.relative_to(r)
            return r
        except ValueError:
            continue
    return Path(str(config.PHOTOS_ROOT))


def _rel(path: str) -> Path:
    p = Path(path)
    try:
        return p.relative_to(_root_of(path))
    except ValueError:
        return Path(*p.parts[1:]) if p.is_absolute() else p


def delete(photos: list) -> dict:
    """photos: index rows (id, path, name, hash, size, taken, rating, title, caption, tags). Returns
    {deleted, failed: [{id, error}], backup}."""
    if not photos:
        return {"deleted": 0, "failed": [], "backup": None}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = BACKUP_DIR / stamp
    dest.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(str(dest)).free
    need = sum(int(p.get("size") or 0) for p in photos) * 1.2 + 50 * 1024 ** 2
    if free < need:
        raise writes.LibraryError(f"Not enough free disk space for the backup of these photos ({need / 1e9:.1f} GB needed); nothing was deleted.")
    # the index may be behind the library (a photo moved or renamed a moment ago): the row decides where the
    # file is, so the right file is copied and removed, never a stale path left behind for the scanner to add again
    from iopix.photos import organize  # lazy: photos.organize -> photos.deletion would be an import cycle
    with libdb.reader() as rcon:
        where = {r["id"]: r["path"] for r in organize._rows(rcon, [int(p["id"]) for p in photos])}
    manifest, ok, failed = [], [], []
    copied = {}  # where each copy in the backup came from: two library folders can hold the same relative path
    moved = []
    for p in photos:
        now = where.get(int(p["id"]))
        if now and now != p["path"]:
            if os.path.exists(now) or not os.path.exists(p["path"]):
                p = dict(p, path=now)
        moved.append(p)
    photos = moved
    # 1. the copy: files, sidecars, a manifest
    for p in photos:
        try:
            files = [p["path"]] + sidecars(p["path"]) if os.path.exists(p["path"]) else sidecars(p["path"])
            for f in files:
                t = dest / _rel(f)
                if copied.get(t, f) != f:
                    raise OSError(f"another photo in this batch has the same path in another library folder ({copied[t]}); delete them separately")
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
                copied[t] = f
            manifest.append({**{k: p.get(k) for k in ("id", "path", "name", "hash", "size", "taken", "rating", "title", "caption")},
                             "tags": p.get("tags", []), "files": [str(_rel(f)) for f in files]})
            ok.append(p)
        except OSError as e:
            failed.append({"id": p["id"], "error": f"could not back it up: {e}"})
    (dest / "manifest.json").write_text(json.dumps({"deleted": stamp, "photos": manifest}, indent=1))
    if not ok:
        return {"deleted": 0, "failed": failed, "backup": str(dest)}
    # 2. the library's rows, in one transaction
    ids = [int(p["id"]) for p in ok]
    with writes.write_transaction() as con:
        drop_rows(con, ids)
    # 3. the files
    done = []
    for p in ok:
        try:
            for f in sidecars(p["path"]) + ([p["path"]] if os.path.exists(p["path"]) else []):
                os.remove(f)
            done.append(p["id"])
        except OSError as e:
            failed.append({"id": p["id"], "error": f"removed from the database, but the file could not be deleted: {e}"})
            done.append(p["id"])
    man = {m["id"]: m for m in manifest}
    history.record([{"photo_id": pid, "action": "deleted", "summary": "Photo deleted (files and sidecar copied to deleted-photos first)",
                     "details": {"backup": str(dest), "root": str(_root_of(next((p["path"] for p in ok if p["id"] == pid), ""))),
                                 **{k: man.get(pid, {}).get(k) for k in ("name", "taken", "rating", "title", "caption", "tags", "files")}},
                     "path": next((p["path"] for p in ok if p["id"] == pid), None)} for pid in done])
    forget(done)
    log.info("deleted %d photos (copies in %s)", len(done), dest)
    return {"deleted": len(done), "failed": failed, "backup": str(dest)}


def drop_rows(con, ids: list):
    """Every row of these photos in the library, inside the caller's transaction: the photo's row and the rows that hang from it."""
    ids = [int(i) for i in ids]
    for part in chunked(ids, 300):
        chunk = ",".join(map(str, part))
        for t in PHOTO_TABLES:
            con.execute(f"DELETE FROM {t} WHERE photo_id IN ({chunk})")
        con.execute(f"DELETE FROM pix_photo_versions WHERE photo_id IN ({chunk}) OR original_id IN ({chunk})")  # the links to its versions
        con.execute(f"UPDATE pix_tags SET cover_id = NULL WHERE cover_id IN ({chunk})")
        con.execute(f"UPDATE pix_folders SET cover_id = NULL WHERE cover_id IN ({chunk})")
        con.execute(f"DELETE FROM pix_photos WHERE id IN ({chunk})")


def forget(ids: list):
    """Everything the viewer keeps about these photos."""
    if not ids:
        return
    with appdb.writer() as con:
        for part in chunked(ids, 300):
            chunk = ",".join(str(int(x)) for x in part)
            for table, col in VIEWER_TABLES:
                con.execute(f"DELETE FROM {table} WHERE {col} IN ({chunk})")
    try:
        semantic.remove_ids(ids)
    except Exception as e:
        log.warning("search embeddings of deleted photos were not removed: %s", e)
    for pid in ids:  # thumbnails, previews and what is cut from them: <kind>/<id % 256>/<id>-<stamp>....jpg
        for d in ("t", "p", "c", "s", "vf"):
            folder = config.CACHE_DIR / d / f"{int(pid) % 256:02x}"
            for f in folder.glob(f"{int(pid)}-*.jpg") if folder.exists() else []:
                try:
                    f.unlink()
                except OSError:
                    pass
