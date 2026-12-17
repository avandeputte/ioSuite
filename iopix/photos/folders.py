"""The library's folders: creating one, and putting new files into one.

A folder is a directory under one of the library's folders on disk plus its row (the library folder it is
under, its path, caption, date and category). Creating one makes the directory and the row in one guarded
transaction.

An upload copies the file into the folder and adds the photo's row with no file time, holding what exiftool
reads at once (date, size, orientation, format) so the photo shows straight away; scanner.complete then fills
the rest from the file's metadata, keeping the id.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from iopix import config
from iopix.library import db as libdb, writes
from iopix.photos import edits, history, scanner
from iopix.library.db import LibraryError

IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "tif", "tiff", "webp", "heic", "heif", "avif", "bmp", "jp2", "psd",
             "dng", "cr2", "cr3", "nef", "nrw", "arw", "raf", "orf", "rw2", "pef", "srw", "x3f"}
VIDEO_EXT = {"mov", "mp4", "m4v", "avi", "mkv", "webm", "3gp", "mts", "m2ts", "mpg", "mpeg", "wmv"}
FORMATS = {"jpg": "JPG", "jpeg": "JPG", "png": "PNG", "gif": "GIF", "tif": "TIFF", "tiff": "TIFF", "webp": "WEBP",
           "heic": "HEIF", "heif": "HEIF", "avif": "AVIF", "bmp": "BMP", "jp2": "JP2K", "psd": "PSD"}
MAX_UPLOAD = 2 * 1024 ** 3


def album_of(con, album_id: int) -> dict:
    r = con.execute("SELECT id, root_id, path FROM pix_folders WHERE id = ?", (album_id,)).fetchone()
    if not r:
        raise LibraryError("That folder no longer exists.")
    roots = libdb.root_paths(con)
    if r[1] not in roots:
        raise LibraryError("The library folder this one is under is not on this server (Settings › Library › Library folders).")
    rel = r[2]
    return {"id": r[0], "root": r[1], "rel": rel, "dir": Path(roots[r[1]]) / rel.strip("/")}


# ---- the library's folders on the server
def _root_dir(path) -> str:
    p = str(path or "").strip()
    if not p or not os.path.isabs(p):
        raise LibraryError("Give the folder's full path on the server, such as /srv/photos")
    p = os.path.normpath(p)
    if not os.path.isdir(p):
        raise LibraryError(f"There is no folder {p} on this server")
    return p


def _apart(con, path: str, but: int = None):
    """No library folder is inside another: a photo would be in the library twice."""
    mine = path.rstrip("/") + "/"
    for rid, other in libdb.root_paths(con).items():
        theirs = str(other).rstrip("/") + "/"
        if rid != but and (mine.startswith(theirs) or theirs.startswith(mine)):
            raise LibraryError(f"{path} and the library folder {other} are inside one another")


def add_root(path, label: str = "") -> dict:
    """One more folder on the server for the library to hold photos in; the file scanner then reads what is in it."""
    path = _root_dir(path)
    with writes.write_transaction() as con:
        _apart(con, path)
        rid = con.execute("INSERT INTO pix_roots (path, label) VALUES (?, ?)", (path, str(label or "").strip()[:255] or os.path.basename(path) or "Photos")).lastrowid
        con.execute("INSERT INTO pix_folders (root_id, path, date) VALUES (?, '/', ?)", (rid, time.strftime("%Y-%m-%d")))
    return {"id": rid, "path": path}


def set_root(root_id: int, path=None, label=None) -> dict:
    """Where a library folder is on the server (after it was moved or mounted elsewhere), or what it is called."""
    with writes.write_transaction() as con:
        if not con.execute("SELECT 1 FROM pix_roots WHERE id = ?", (int(root_id),)).fetchone():
            raise LibraryError("That library folder no longer exists.")
        if path is not None:
            path = _root_dir(path)
            _apart(con, path, but=int(root_id))
            con.execute("UPDATE pix_roots SET path = ? WHERE id = ?", (path, int(root_id)))
        if label is not None:
            con.execute("UPDATE pix_roots SET label = ? WHERE id = ?", (str(label).strip()[:255] or None, int(root_id)))
    return {"id": int(root_id)}


def remove_root(root_id: int) -> dict:
    """Take a library folder off the list: only one that holds no photo, in the library or in its trash, and never
    the last one. Nothing on disk is touched."""
    with writes.write_transaction() as con:
        if not con.execute("SELECT 1 FROM pix_roots WHERE id = ?", (int(root_id),)).fetchone():
            raise LibraryError("That library folder no longer exists.")
        if con.execute("SELECT count(*) FROM pix_roots").fetchone()[0] < 2:
            raise LibraryError("The library needs at least one folder.")
        if con.execute("SELECT 1 FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id WHERE f.root_id = ? LIMIT 1", (int(root_id),)).fetchone() \
                or con.execute("SELECT 1 FROM pix_trash WHERE root_id = ? LIMIT 1", (int(root_id),)).fetchone():
            raise LibraryError("That library folder still holds photos; move them to another folder or delete them first.")
        con.execute("DELETE FROM pix_folders WHERE root_id = ?", (int(root_id),))
        con.execute("DELETE FROM pix_roots WHERE id = ?", (int(root_id),))
    return {"removed": int(root_id)}


def clean_name(name: str, what: str) -> str:
    name = (name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or name.startswith(".") or len(name) > 200 \
            or any(ord(c) < 32 for c in name):
        raise LibraryError(f"That is not a usable {what} name.")
    return name


def list_all() -> list:
    """Every folder of the library, empty ones included (the index drops those), as a tree."""
    with libdb.reader() as con:
        roots = {r[0]: r[1] for r in con.execute("SELECT id, label FROM pix_roots")}
        single = len(roots) == 1
        rows = con.execute("SELECT id, root_id, path, caption, date, category, cover_id FROM pix_folders ORDER BY root_id, path").fetchall()
    by_path = {(r[1], r[2]): r[0] for r in rows}
    out = []
    for aid, root, rel, caption, adate, category_, cover in rows:
        if root not in roots or config.is_system_folder(rel):  # a sync tool's or NAS's folder (config.SYSTEM_DIRS)
            continue
        if rel == "/":
            pid, name = None, roots[root] or "Library"
        else:
            pid, name = by_path.get((root, rel.rsplit("/", 1)[0] or "/")), rel.rsplit("/", 1)[1]
        out.append({"id": aid, "pid": pid, "name": name, "root": root, "rel": rel,
                    "path": rel if single else f"/{roots[root]}{'' if rel == '/' else rel}",
                    "caption": caption or "", "date": str(adate)[:10] if adate else "", "category": category_ or "", "icon": cover})
    return out


def set_properties(album_id: int, props: dict) -> dict:
    """A folder's properties: caption, date (YYYY-MM-DD), category and cover (`icon`: a photo's id; None for
    automatic). Only the keys given change."""
    import re as _re
    with libdb.reader() as con:
        album_of(con, album_id)
        if props.get("icon") is not None and not con.execute("SELECT 1 FROM pix_photos WHERE id = ? AND status = 1", (int(props["icon"]),)).fetchone():
            raise LibraryError("That photo is not in the library")
    sets, vals = [], []
    if "caption" in props:
        sets.append("caption = ?"); vals.append((props["caption"] or "").strip()[:2000] or None)
    if "date" in props:
        d = (props["date"] or "").strip()
        if d and not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            raise LibraryError("The date must look like 2026-10-17")
        sets.append("date = ?"); vals.append(d or None)
    if "category" in props:
        sets.append("category = ?"); vals.append((props["category"] or "").strip()[:200] or None)
    if "icon" in props:
        sets.append("cover_id = ?"); vals.append(int(props["icon"]) if props["icon"] is not None else None)
    if not sets:
        return {"id": album_id}
    with writes.write_transaction() as con:
        con.execute(f"UPDATE pix_folders SET {', '.join(sets)} WHERE id = ?", (*vals, album_id))
    return {"id": album_id, **{k: props[k] for k in ("caption", "date", "category", "icon") if k in props}}


def create(parent_id: int, name: str) -> dict:
    """mkdir under the parent folder, and the folder's row."""
    name = clean_name(name, "folder")
    with libdb.reader() as con:
        parent = album_of(con, parent_id)
        rel = ("" if parent["rel"] == "/" else parent["rel"]) + "/" + name
        if con.execute("SELECT 1 FROM pix_folders WHERE root_id = ? AND path = ?", (parent["root"], rel)).fetchone():
            raise LibraryError("A folder with that name already exists there.")
    target = parent["dir"] / name
    try:
        target.mkdir(exist_ok=True)  # the directory may already be there (made by hand); the library just did not know it yet
    except OSError as e:
        raise LibraryError(f"Could not create the folder on disk: {e}")
    with writes.write_transaction() as con:
        cur = con.execute("INSERT INTO pix_folders (root_id, path, date) VALUES (?, ?, ?)",
                          (parent["root"], rel, time.strftime("%Y-%m-%d")))
        new_id = cur.lastrowid
    return {"id": new_id, "path": rel, "dir": str(target)}


def category(ext: str) -> int:
    if ext in IMAGE_EXT:
        return 1
    if ext in VIDEO_EXT:
        return 2
    raise LibraryError(f"Files of type .{ext} are not accepted (photos and videos only).")


def free_name(d: Path, name: str) -> str:
    if not (d / name).exists():
        return name
    stem, ext = os.path.splitext(name)
    for i in range(2, 1000):
        cand = f"{stem} ({i}){ext}"
        if not (d / cand).exists():
            return cand
    raise LibraryError("Too many files with that name already.")


def probe(path: Path) -> dict:
    """What exiftool can tell about a new file: creation date, orientation, size, duration."""
    try:
        # -d formats the dates (it is a print conversion, so no global -n); Orientation# stays numeric
        res = subprocess.run([*edits.exiftool_cmd(), "-j", "-m", "-q", "-d", "%Y-%m-%dT%H:%M:%S",
                              "-DateTimeOriginal", "-Keys:CreationDate", "-CreateDate", "-MediaCreateDate", "-Orientation#", "-ImageWidth", "-ImageHeight",
                              "-ExifImageWidth", "-ExifImageHeight", "--", str(path)], capture_output=True, text=True, timeout=60)
        d = json.loads(res.stdout or "[{}]")[0]
    except (OSError, ValueError, subprocess.SubprocessError):
        d = {}
    when = next((d[k] for k in ("DateTimeOriginal", "CreationDate", "CreateDate", "MediaCreateDate") if d.get(k) and str(d[k])[:4].isdigit()), None)
    if not when:
        when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(path.stat().st_mtime))
    return {"when": str(when)[:19] + ".000", "orientation": int(d.get("Orientation") or 1),
            "w": int(d.get("ImageWidth") or d.get("ExifImageWidth") or 0), "h": int(d.get("ImageHeight") or d.get("ExifImageHeight") or 0)}


def staged_entry(path: Path) -> tuple:
    """(name, category, extension, path, probe info) for a file already in place."""
    name = path.name
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return (name, category(ext), ext, path, probe(path))


def album_for_dir(directory: Path):
    """The folder (its id) for a directory on disk, or None."""
    with libdb.reader() as con:
        roots = libdb.root_paths(con)
        d = str(directory).rstrip("/")
        for rid, rpath in roots.items():
            rp = str(rpath).rstrip("/")
            if d == rp or d.startswith(rp + "/"):
                rel = "/" + d[len(rp):].strip("/") if d != rp else "/"
                row = con.execute("SELECT id FROM pix_folders WHERE root_id = ? AND path = ?", (rid, rel)).fetchone()
                if row:
                    return row[0]
        return None


def upload(album_id: int, files: list) -> dict:
    """files: [(name, bytes or an open binary file)]. Each goes into the folder (a taken name gets ' (2)'), then one
    transaction adds their rows; an open file is copied in chunks. Returns {added: [{id, name}], skipped: [{name, reason}]}."""
    with libdb.reader() as con:
        folder = album_of(con, album_id)
    if not folder["dir"].is_dir():
        raise LibraryError(f"The folder is not on disk here: {folder['dir']}")
    staged, skipped = [], []
    for name, data in files:
        try:
            name = clean_name(os.path.basename(name or ""), "file")
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            cat = category(ext)
            if isinstance(data, (bytes, bytearray)):
                size = len(data)
            else:
                data.seek(0, os.SEEK_END); size = data.tell(); data.seek(0)
            if size > MAX_UPLOAD or not size:
                raise LibraryError("Empty file, or larger than 2 GB.")
            final = free_name(folder["dir"], name)
            tmp = folder["dir"] / (".upload-" + final)
            if isinstance(data, (bytes, bytearray)):
                tmp.write_bytes(data)
            else:
                with open(tmp, "wb") as out:
                    shutil.copyfileobj(data, out, 1024 * 1024)
            tmp.replace(folder["dir"] / final)
            path = folder["dir"] / final
            from iopix.photos import importer  # lazy: photos.importer -> photos.folders would be an import cycle
            importer.make_sidecar(str(path))  # the file's own metadata in a sidecar
            staged.append((final, cat, ext, path, probe(path)))  # exiftool runs here, not inside the write lock below
        except (LibraryError, OSError) as e:
            skipped.append({"name": name, "reason": str(e)})
    if not staged:
        return {"added": [], "skipped": skipped}
    added = register(album_id, staged)
    scanner.complete([a["id"] for a in added])  # camera, place, keywords, faces, the fingerprint
    from iopix.photos import importer  # lazy: photos.importer -> photos.folders would be an import cycle
    importer.sidecars_from_db([a["id"] for a in added])
    history.record([{"photo_id": a["id"], "action": "added", "summary": f"Uploaded into {folder.get('rel') or folder['dir']} (sidecar created)", "path": str(folder["dir"] / a["name"])} for a in added])
    return {"added": added, "skipped": skipped}


def register(album_id: int, staged: list, con=None) -> list:
    """Files already in the folder on disk -> their rows in the library, as an upload makes them.
    staged: [(file name, category, extension, path, probe info)]. With `con`, the rows go into the caller's own
    write transaction (which took the backup) instead of one of their own."""
    if con is not None:
        return register_rows(con, album_id, staged)
    with writes.write_transaction() as con:
        return register_rows(con, album_id, staged)


def register_rows(con, album_id: int, staged: list) -> list:
    added = []
    for final, cat, ext, path, info in staged:
        fmt = FORMATS.get(ext, ("RAW-" + ext.upper()) if ext in IMAGE_EXT else ext.upper())
        cur = con.execute("INSERT INTO pix_photos (folder_id, name, status, category, file_size, taken_at, orientation, width, height, format) "
                          "VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?)",
                          (album_id, final, cat, path.stat().st_size, info["when"], info["orientation"], info["w"], info["h"], fmt))
        added.append({"id": cur.lastrowid, "name": final})
    return added
