"""Moving, renaming and trashing photos and folders.

Trash: one per library folder. A trashed photo's file and its sidecars go to <library folder>/.trash/<photo id>/
under their own names, and pix_trash says where the photo was and when it left; its row stays, with status 3 and no
folder. Restoring puts the file back where it was (a folder created again if needed) and the row back to status 1
in that folder. Emptying deletes the files, their records and the rows.

Moving a photo: the file and its sidecar(s) move on disk, then the row's album and name follow; the id is
kept, so favorites, albums, edits and the change log stay attached. Renaming a photo is the same with the
folder unchanged. Renaming or moving a folder renames the directory and updates path for the folder
and every folder below it. Sidecars named photo.xmp move along when no other file shares the base name.

Every operation is one guarded transaction (writes.write_transaction) after the files moved, and each photo
gets a change-log entry.
"""
import logging
import os
import shutil
import time
from pathlib import Path

from iopix.library import db as libdb, writes
from iopix.library.db import LibraryError
from iopix.photos import deletion, edits, export, folders, history
from iopix.photos.paths import on_disk, sidecar_beside, sidecars
from iopix.library.db import in_chunks
from iopix.photos.folders import album_of, clean_name
from iopix.data import index

log = logging.getLogger("iopix.photos.organize")
TRASHED, VISIBLE = 3, 1


def _rows(con, ids: list) -> list:
    """[{id, album, name, root, rel, dir, path}] for these photos (status 1), with their folder on disk."""
    roots = libdb.root_paths(con)
    out = []
    for iid, album, name, root, rel in in_chunks(con, "SELECT i.id, i.folder_id, i.name, a.root_id, a.path FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id WHERE i.id IN ({ids}) AND i.status = 1", map(int, ids)):
        if root not in roots:
            continue
        d = Path(roots[root]) / rel.strip("/")
        real = on_disk(str(d / name))  # the name as the folder spells it (a Mac's decomposed accents): that file is the one moved
        if real and os.path.basename(real) != name:
            name = os.path.basename(real)
        out.append({"id": iid, "album": album, "name": name, "root": root, "rel": rel, "dir": d, "path": str(d / name), "root_path": str(roots[root]).rstrip("/")})
    return out


def _free(d: Path, name: str) -> str:
    if not (d / name).exists():
        return name
    stem, ext = os.path.splitext(name)
    for i in range(2, 1000):
        cand = f"{stem} ({i}){ext}"
        if not (d / cand).exists():
            return cand
    raise LibraryError("Too many files with that name already.")


def _clean(name: str) -> str:
    return clean_name(name, "file")


# ---- trash
TRASH_DIR = ".trash"


def _trash_dir(root_path: str, pid: int) -> Path:
    return Path(root_path) / TRASH_DIR / str(int(pid))


def trash(ids: list) -> dict:
    """Move these photos to their library folder's trash. Returns {trashed, gone, failed}.
    A photo whose file is no longer on disk has nothing to move: its row is taken out of the library the way the
    file scanner does it for a vanished file (status 3, no folder, no trash record), and it is listed in gone.
    The records are written first, so a move cut short leaves nothing unnamed in the trash: the file scanner then
    finds the file gone, and the photo is in the trash with its record."""
    with libdb.reader() as con:
        rows = _rows(con, ids)
    here = [r for r in rows if os.path.exists(r["path"])]
    gone = [r for r in rows if not os.path.exists(r["path"])]
    moved, failed = [], []
    if here:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        with writes.write_transaction() as con:
            con.executemany("REPLACE INTO pix_trash (photo_id, root_id, folder, name, trashed_at) VALUES (?,?,?,?,?)",
                            [(r["id"], r["root"], r["rel"], r["name"], now) for r in here])
    for r in here:
        moves = []  # what to put back if a later step of this photo fails
        try:
            d = _trash_dir(r["root_path"], r["id"])
            d.mkdir(parents=True, exist_ok=True)
            dst = d / r["name"]
            sides = sidecars(r["path"])
            shutil.move(r["path"], dst)
            moves.append((str(dst), r["path"]))
            for s in sides:  # sidecars ride along, beside the file (photo.jpg.xmp, or photo.xmp)
                sdst = sidecar_beside(s, r["path"], dst)
                shutil.move(s, sdst)
                moves.append((str(sdst), s))
            moved.append({**r, "trash": str(dst), "moves": moves})
        except OSError as e:
            _move_back(moves)
            _tidy(_trash_dir(r["root_path"], r["id"]))
            failed.append({"id": r["id"], "error": str(e)})
    try:
        if moved or gone or failed:
            with writes.write_transaction() as con:
                for r in moved + gone:
                    con.execute("UPDATE pix_photos SET status = ?, folder_id = NULL WHERE id = ?", (TRASHED, r["id"]))
                con.executemany("DELETE FROM pix_trash WHERE photo_id = ?", [(x["id"],) for x in failed])
    except BaseException:  # the database refused: the files go back where they were
        for r in moved:
            _move_back(r["moves"])
        raise
    history.record([{"photo_id": r["id"], "action": "trashed", "summary": "Moved to the trash", "path": r["path"],
                     "details": {"album": r["album"], "name": r["name"]}} for r in moved]
                   + [{"photo_id": r["id"], "action": "deleted", "summary": "Taken out of the library: its file was no longer on disk",
                       "path": r["path"], "details": {"path": r["path"]}} for r in gone])
    return {"trashed": [r["id"] for r in moved], "gone": [r["id"] for r in gone], "failed": failed}


def keep_one(sets: list) -> dict:
    """Of files with one size and one fingerprint, keep one and move the others to the trash. sets: [{keep: photo id,
    drop: [photo ids]}]. A fingerprint reads parts of a file, so each copy is first compared with the one kept, byte
    for byte: only a copy that is the same in full goes. Returns trash()'s {trashed, gone, failed}, and different:
    the ids that turned out not to be the same file (or whose kept file could not be read), which stay."""
    from iopix.photos import scanner  # lazy: photos.scanner imports photos.folders, which this module's users import first
    pairs = []
    for s in sets:
        keep = int(s.get("keep") or 0)
        pairs += [(keep, int(d)) for d in s.get("drop") or [] if int(d) != keep]
    with libdb.reader() as con:
        rows = {r["id"]: r for r in _rows(con, list({i for pair in pairs for i in pair}))}
    kept = {k for k, _d in pairs}
    go, different = [], []
    for keep, drop in dict.fromkeys(pairs):
        a, b = rows.get(keep), rows.get(drop)
        if not b or drop in kept:  # not in the library any more, or the copy another set keeps
            continue
        if not os.path.exists(b["path"]):
            go.append(drop)  # its file is gone: trash() takes the row out of the library
        elif a and scanner.same_bytes(a["path"], b["path"]):
            go.append(drop)
        else:
            different.append(drop)
    out = trash(go) if go else {"trashed": [], "gone": [], "failed": []}
    return {**out, "different": different}


def listing(ids: list = None) -> list:
    """What is in the trash of every library folder (or these photos of it): [{id, name, path, when, trash, root,
    folder, size, exists}], newest first."""
    with libdb.reader() as con:
        roots = libdb.root_paths(con)
        rows = con.execute("SELECT t.photo_id, t.root_id, t.folder, t.name, t.trashed_at FROM pix_trash t "
                           "JOIN pix_photos p ON p.id = t.photo_id AND p.status = ? ORDER BY t.trashed_at DESC, t.photo_id DESC", (TRASHED,)).fetchall()
    want = {int(i) for i in ids} if ids is not None else None
    out = []
    for pid, rid, folder, name, when in rows:
        if rid not in roots or (want is not None and pid not in want):
            continue
        f = _trash_dir(roots[rid], pid) / name
        there = f.exists()
        out.append({"id": pid, "name": name, "path": str(Path(roots[rid]) / folder.strip("/") / name), "when": str(when)[:19] if when else None,
                    "trash": str(f), "root": rid, "folder": folder, "exists": there, "size": f.stat().st_size if there else 0})
    return out


def restore(ids: list) -> dict:
    """Put trashed photos back where they were. Returns {restored: [ids], failed: [{id, error}]}."""
    done, failed = [], []
    for t in listing(ids):
        try:
            if not t["exists"]:
                raise LibraryError("the file is no longer in the trash")
            dest = Path(t["path"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            album = folders.album_for_dir(dest.parent)
            if album is None:  # the folder was removed meanwhile: make it known again
                parent = folders.album_for_dir(dest.parent.parent)
                if parent is None:
                    raise LibraryError(f"the folder {dest.parent} is not in the library any more")
                album = folders.create(parent, dest.parent.name)["id"]
            if dest.exists():
                dest = dest.parent / _free(dest.parent, dest.name)
            tf = Path(t["trash"])
            sides = _trash_sidecars(tf)
            shutil.move(tf, dest)
            moves = [(str(tf), str(dest))]
            for s in sides:
                sdst = sidecar_beside(s, tf, dest)
                shutil.move(s, sdst)
                moves.append((str(s), sdst))
            done.append({**t, "album": album, "dest": dest, "moves": moves})
        except (OSError, LibraryError) as e:
            failed.append({"id": t["id"], "error": str(e)})
    if done:
        try:
            with writes.write_transaction() as con:  # the one database write of a restore: a refusal leaves nothing half done
                for t in done:
                    con.execute("UPDATE pix_photos SET status = ?, folder_id = ?, name = ? WHERE id = ?", (VISIBLE, t["album"], t["dest"].name, t["id"]))
                    con.execute("DELETE FROM pix_trash WHERE photo_id = ?", (t["id"],))
        except BaseException:  # the database refused: back into the trash, records kept
            for t in done:
                _move_back([(dst, src) for src, dst in t["moves"]])
            raise
        for t in done:
            _tidy(Path(t["trash"]).parent)
        history.record([{"photo_id": t["id"], "action": "restore", "summary": "Restored from the trash", "path": str(t["dest"])} for t in done])
    return {"restored": [t["id"] for t in done], "failed": failed}


def _move_back(pairs: list):
    """Undo file moves after a failed step or a refused database write: each (where it is now, where it was).
    Best effort, logged."""
    for now, was in pairs:
        try:
            if os.path.exists(now):
                shutil.move(now, was)
        except OSError as e:
            log.warning("could not put %s back to %s: %s", now, was, e)


def _trash_sidecars(tf: Path) -> list:
    """The sidecars that went into the trash with this file: photo.jpg.xmp and photo.xmp."""
    return [Path(x) for x in dict.fromkeys((str(tf) + ".xmp", str(tf.with_suffix(".xmp")))) if os.path.isfile(x)]


def _tidy(d: Path):
    """A photo's own folder in the trash once it is empty, and the trash folder itself once nothing is in it."""
    for x in (d, d.parent):
        try:
            x.rmdir()
        except FileNotFoundError:
            continue
        except OSError:
            return


def empty(ids: list = None) -> dict:
    """Delete these trash entries for good (all of them when ids is None): files, records and database rows."""
    items = listing(ids)
    # destructive and final: the rows go first (a refused write then changes nothing), the files only after
    gone_ids = [t["id"] for t in items]
    if gone_ids:
        with writes.write_transaction() as con:
            deletion.drop_rows(con, gone_ids)
            for part in libdb.chunked(gone_ids, 300):
                con.execute(f"DELETE FROM pix_trash WHERE photo_id IN ({','.join(str(int(i)) for i in part)})")
    failed = []
    for t in items:
        try:
            shutil.rmtree(Path(t["trash"]).parent)
        except FileNotFoundError:
            pass
        except OSError as e:
            failed.append({"id": t["id"], "error": str(e)})
        _tidy(Path(t["trash"]).parent)
    if gone_ids:
        history.record([{"photo_id": t["id"], "action": "deleted", "summary": "Deleted for good from the trash", "path": t["path"]} for t in items])
        deletion.forget(gone_ids)
    return {"deleted": len(items) - len(failed), "failed": failed}


# ---- moving and renaming photos
def move_photos(ids: list, album_id, new_name: str = None, names: dict = None) -> dict:
    """Move these photos into the folder album_id (their sidecars too); with new_name (one photo) rename it as well.
    album_id None keeps each photo in its own folder: a rename, with `names` {id: new name} naming several at once
    (one preflight, one transaction, one change-log batch). Returns {moved: [{id, name, path}], failed}."""
    with libdb.reader() as con:
        rows = _rows(con, ids)
        folders = {a: album_of(con, a) for a in ({int(album_id)} if album_id is not None else {r["album"] for r in rows})}
    for f in folders.values():
        if not f["dir"].is_dir():
            raise LibraryError(f"The folder is not on disk here: {f['dir']}")
    if new_name is not None and len(rows) != 1:
        raise LibraryError("A new name goes with one photo at a time.")
    names = dict(names or {})
    if new_name is not None:
        names[rows[0]["id"]] = new_name
    moved, failed = [], []
    for r in rows:
        folder = folders[int(album_id)] if album_id is not None else folders[r["album"]]
        moves = []  # (from, to) of this photo's files so far: put back if a later one fails
        try:
            name = r["name"]
            if r["id"] in names:
                name = _clean(names[r["id"]])
                old_ext, new_ext = os.path.splitext(r["name"])[1].lower(), os.path.splitext(name)[1].lower()
                if new_ext != old_ext:
                    name = os.path.splitext(name)[0] + os.path.splitext(r["name"])[1]  # the extension stays: it says what the file is
            if folder["id"] == r["album"] and name == r["name"]:
                continue
            if not os.path.exists(r["path"]):
                raise LibraryError("the file is not on disk")
            final = name if (folder["dir"] / name) == Path(r["path"]) else _free(folder["dir"], name)
            dst = folder["dir"] / final
            sides = sidecars(r["path"])
            shutil.move(r["path"], dst)
            moves.append((r["path"], str(dst)))
            for s in sides:
                sdst = sidecar_beside(s, r["path"], dst)
                shutil.move(s, sdst)
                moves.append((s, sdst))
            if str(dst) != r["path"]:
                edits.move_backups(r["path"], str(dst))
            moved.append({**r, "dst": str(dst), "final": final, "to_album": folder["id"], "to_rel": folder["rel"], "moves": moves})
        except (OSError, LibraryError) as e:
            if moves:  # half moved (a sidecar could not follow): the file and what went with it go back
                _move_back([(dst, src) for src, dst in reversed(moves)])
            failed.append({"id": r["id"], "error": str(e)})
    if moved:
        try:
            with writes.write_transaction() as con:
                for r in moved:
                    # a stale row at the destination (a file deleted by hand, say): it goes with its child rows
                    stale = [x[0] for x in con.execute("SELECT id FROM pix_photos WHERE folder_id = ? AND name = ? AND id != ?", (r["to_album"], r["final"], r["id"]))]
                    if stale:
                        deletion.drop_rows(con, stale)
                    con.execute("UPDATE pix_photos SET folder_id = ?, name = ? WHERE id = ?", (r["to_album"], r["final"], r["id"]))
        except BaseException:  # the database refused: the files go back
            for r in moved:
                _move_back([(dst, src) for src, dst in r["moves"]])
                if r["dst"] != r["path"]:
                    edits.move_backups(r["dst"], r["path"])
            raise
        history.record([{"photo_id": r["id"], "action": "moved", "summary": (f"Renamed to {r['final']}" if r["to_album"] == r["album"] else f"Moved to {r['to_rel']}") + (f" (was {r['name']})" if r["final"] != r["name"] and r["to_album"] != r["album"] else ""),
                         "path": r["dst"], "details": {"from": r["path"], "to": r["dst"]}, "undo": {"move": {"album": r["album"], "name": r["name"]}}} for r in moved])
    return {"moved": [{"id": r["id"], "name": r["final"], "path": r["dst"]} for r in moved], "failed": failed}


def rename_photo(photo_id: int, new_name: str) -> dict:
    with libdb.reader() as con:
        rows = _rows(con, [int(photo_id)])
    if not rows:
        raise LibraryError("That photo is not in the library.")
    return move_photos([int(photo_id)], rows[0]["album"], new_name)


# ---- folders
def _folder(con, album_id: int) -> dict:
    return album_of(con, int(album_id))


def rename_by_pattern(ids: list, pattern: str) -> dict:
    """Rename library files by a date pattern (export.name_for): the ids stay, sidecars move along, every one is in
    the change log with undo. The new names are worked out first, then every file is renamed in one batch (one
    preflight, one database transaction). Returns {renamed: [{id, name, was}], unchanged, failed}."""
    if pattern not in ("date", "date-name", "date-seq"):
        raise LibraryError("Unknown naming pattern")
    con = index.open_index()
    try:
        rows = {r[0]: r for r in in_chunks(con, "SELECT id, album_id, name, ts FROM photos WHERE id IN ({ids})", map(int, ids))}
        taken = {}
        for aid, name in in_chunks(con, "SELECT album_id, name FROM photos WHERE album_id IN ({ids})", {r[1] for r in rows.values()}):
            taken.setdefault(aid, set()).add(name.lower())
    finally:
        con.close()
    out = {"renamed": [], "unchanged": 0, "failed": []}
    names, was = {}, {}
    for iid in sorted(rows, key=lambda i: (rows[i][3] or 0, i)):
        _id, aid, name, ts = rows[iid]
        used = taken.setdefault(aid, set())
        used.discard(name.lower())
        new = export.name_for(pattern, ts, name, used)
        used.add(new.lower())
        if new == name:
            out["unchanged"] += 1
            continue
        names[iid], was[iid] = new, name
    if names:
        r = move_photos(list(names), None, names=names)
        out["renamed"] = [{"id": m["id"], "name": m["name"], "was": was.get(m["id"])} for m in r["moved"]]
        out["failed"] = r["failed"]
    return out


def rename_folder(album_id: int, new_name: str) -> dict:
    """Rename a folder on disk and in the database (its subfolders' paths follow)."""
    return move_folder(album_id, None, new_name)


def move_folder(album_id: int, new_parent_id, new_name: str = None) -> dict:
    """Move a folder under another (new_parent_id; None keeps its parent), optionally with a new name."""
    with libdb.reader() as con:
        src = _folder(con, album_id)
        if src["rel"] == "/":
            raise LibraryError("The root folder cannot be moved or renamed.")
        if new_parent_id is None:
            parent_rel = src["rel"].rsplit("/", 1)[0] or "/"
            parent = {"root": src["root"], "rel": parent_rel, "dir": src["dir"].parent}
        else:
            parent = _folder(con, new_parent_id)
            if parent["root"] != src["root"]:
                raise LibraryError("Folders can be moved within one library folder only.")
            if parent["rel"] == src["rel"] or parent["rel"].startswith(src["rel"].rstrip("/") + "/"):
                raise LibraryError("A folder cannot be moved into itself.")
        name = clean_name(new_name, "folder") if new_name is not None else src["dir"].name
        new_rel = (parent["rel"].rstrip("/") + "/" + name) if parent["rel"] != "/" else "/" + name
        if new_rel == src["rel"]:
            return {"id": src["id"], "path": src["rel"]}
        if con.execute("SELECT 1 FROM pix_folders WHERE root_id = ? AND path = ?", (src["root"], new_rel)).fetchone() or (parent["dir"] / name).exists():
            raise LibraryError("A folder with that name is already there.")
        children = con.execute("SELECT id, path FROM pix_folders WHERE root_id = ? AND (path = ? OR path LIKE ?)",
                               (src["root"], src["rel"], src["rel"].rstrip("/") + "/%")).fetchall()
        prefix = src["rel"].rstrip("/") + "/"
        children = [(aid, rel) for aid, rel in children if rel == src["rel"] or rel.startswith(prefix)]  # LIKE treats _ and % in names as wildcards
    if not src["dir"].is_dir():
        raise LibraryError(f"The folder is not on disk here: {src['dir']}")
    new_dir = parent["dir"] / name
    shutil.move(str(src["dir"]), str(new_dir))
    try:
        with writes.write_transaction() as con:
            for aid, rel in children:
                con.execute("UPDATE pix_folders SET path = ? WHERE id = ?", (new_rel + rel[len(src["rel"]):] if rel != src["rel"] else new_rel, aid))
    except BaseException:
        shutil.move(str(new_dir), str(src["dir"]))  # the database refused: the directory goes back
        raise
    edits.move_backups(str(src["dir"]), str(new_dir))  # the photos' sidecar and file backups follow the folder
    return {"id": src["id"], "path": new_rel, "folders": len(children)}
