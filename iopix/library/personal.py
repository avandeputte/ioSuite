"""A person's own library: the folder it lives in, and who has one.

Each account can have a library beside the family's (iopix/libraries.py). It starts the first time its owner opens
it: a folder of its own on the server, named after the account, under the folder the setting PERSONAL_ROOT names
(a folder "personal" in the data folder, beside the family's photos, when that is empty), and a row in pix_roots
that says whose it is. From
then on it is a library like the family's: the file scanner reads what is put in the folder, and everything about
its photos is kept the same way. An admin can point a person's library at another place (a share, another disk);
nobody but its owner sees what is in it.
"""
import logging
import os
import re
import threading
import time
from pathlib import Path

from iopix import config, events, libraries
from iopix.data import appdb
from iopix.library import db as libdb
from iopix.library.db import LibraryError

log = logging.getLogger("iopix.library.personal")
_lock = threading.Lock()
_roots: dict = {}  # account id -> the id of its library's folder, once known
_UNSAFE = re.compile(r"[^\w .@-]+", re.UNICODE)


def home() -> Path:
    """The folder that holds each person's own folder."""
    named = str(config.live("PERSONAL_ROOT", "") or "").strip()
    return Path(named).expanduser() if named else config.PERSONAL_ROOT_DEFAULT


def owners() -> list:
    """The accounts that have a library of their own."""
    with libdb.reader() as con:
        return sorted(r[0] for r in con.execute("SELECT DISTINCT owner_id FROM pix_roots WHERE owner_id != 0"))


def root_of(owner: int):
    """The id of an account's library folder, None while it has no library."""
    owner = int(owner)
    if owner in _roots:
        return _roots[owner]
    with libdb.reader() as con:
        row = con.execute("SELECT id FROM pix_roots WHERE owner_id = ? ORDER BY id LIMIT 1", (owner,)).fetchone()
    if row:
        _roots[owner] = row[0]
    return row[0] if row else None


def apart(con, path: str, but: int = None):
    """No library folder is inside another, whoever's they are: a photo would be in two libraries at once."""
    mine = str(path).rstrip("/") + "/"
    for rid, other in con.execute("SELECT id, path FROM pix_roots").fetchall():
        theirs = str(other).rstrip("/") + "/"
        if rid != but and (mine.startswith(theirs) or theirs.startswith(mine)):
            raise LibraryError(f"{path} and the library folder {other} are inside one another")


def _folder_for(con, user: dict) -> Path:
    """A folder under home() for this account: named after it, with the account's id where that name is in use."""
    base = home()
    name = _UNSAFE.sub("_", str(user.get("name") or "")).strip(" .")[:80] or f"account {int(user['id'])}"
    taken = {str(p) for (p,) in con.execute("SELECT path FROM pix_roots").fetchall()}
    for candidate in (base / name, base / f"{name} ({int(user['id'])})"):
        if str(candidate) not in taken:
            return candidate
    raise LibraryError(f"No folder could be made for {user.get('name')}'s library under {base}")


def ensure(user: dict) -> int:
    """The id of this account's library folder; the first time, its library is started: the folder is made on the
    server and recorded as theirs, with its top folder."""
    owner = int(user["id"])
    have = root_of(owner)
    if have:
        return have
    from iopix.library import writes  # lazy: library.writes -> data.index -> this module's users would be an import cycle
    with _lock:
        have = root_of(owner)
        if have:
            return have
        with libraries.use(owner), writes.write_transaction() as con:
            path = _folder_for(con, user)
            apart(con, str(path))
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise LibraryError(f"The folder {path} for this library could not be made ({e.strerror or e}); an admin names "
                                   f"where people's own libraries go in Settings › Apps › All settings (PERSONAL_ROOT).") from e
            rid = con.execute("INSERT INTO pix_roots (path, label, owner_id) VALUES (?, ?, ?)",
                              (str(path), str(user.get("name") or "")[:255] or None, owner)).lastrowid
            con.execute("INSERT INTO pix_folders (root_id, path, date) VALUES (?, '/', ?)", (rid, time.strftime("%Y-%m-%d")))
        _roots[owner] = rid
        log.info("a library of their own for %s in %s", user.get("name"), path)
        return rid


def forget(owner: int = None):
    """After a library folder was repointed or removed: what is remembered about it is asked again."""
    if owner is None:
        _roots.clear()
    else:
        _roots.pop(int(owner), None)


def remove(owner: int) -> dict:
    """Take a person's library out of ioPix: what it knows of their photos, folders and tags, and the search index.
    The files stay where they are on the server; returns {path, photos}. (Opened again by an account that still
    exists, the library starts anew and the file scanner reads the same folder back in.)"""
    from iopix.library import writes  # lazy: see ensure()
    from iopix.photos import deletion
    owner = int(owner)
    with libraries.use(owner), writes.write_transaction() as con:
        roots = con.execute("SELECT id, path FROM pix_roots WHERE owner_id = ?", (owner,)).fetchall()
        if not roots:
            raise LibraryError("That person has no library of their own.")
        ids = []
        for rid, _path in roots:
            ids += [r[0] for r in con.execute("SELECT p.id FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id WHERE f.root_id = ?", (rid,))]
            ids += [r[0] for r in con.execute("SELECT photo_id FROM pix_trash WHERE root_id = ?", (rid,))]
        deletion.drop_rows(con, ids)
        for rid, _path in roots:
            con.execute("DELETE FROM pix_trash WHERE root_id = ?", (rid,))
            con.execute("DELETE FROM pix_folders WHERE root_id = ?", (rid,))
        con.execute("DELETE FROM pix_roots WHERE owner_id = ?", (owner,))
        mine = [r[0] for r in con.execute("SELECT id FROM pix_tags WHERE owner_id = ?", (owner,))]
        for part in libdb.chunked(mine, 500):
            con.execute(f"DELETE FROM pix_faces WHERE person_id IN ({','.join(map(str, part))})")
            con.execute(f"DELETE FROM pix_photo_tags WHERE tag_id IN ({','.join(map(str, part))})")
        con.execute("DELETE FROM pix_tags WHERE owner_id = ?", (owner,))
    deletion.forget(ids)
    with appdb.writer() as con:  # what ioPix kept for that library alone: its albums, saved searches and change log
        con.execute("DELETE FROM pix_album_photos WHERE album_id IN (SELECT id FROM pix_albums WHERE library_id = ?)", (owner,))
        for table in ("pix_albums", "pix_saved_searches", "pix_photo_history"):
            con.execute(f"DELETE FROM {table} WHERE library_id = ?", (owner,))
        con.execute("DELETE FROM pix_offers WHERE owner_id = ?", (owner,))
    events.offers_changed()
    forget(owner)
    libraries.forget(owner)
    log.info("the library of account %s was taken out of ioPix (%d photos; the files stay in %s)", owner, len(ids), roots[0][1])
    return {"path": roots[0][1], "photos": len(ids)}


def libraries_list() -> list:
    """For an admin: every person's library, where it is, whether the folder is there and how much it holds (the
    files' sizes as the library has them). Nothing about what the photos are."""
    with libdb.reader() as con:
        rows = con.execute(
            "SELECT r.id, r.owner_id, r.path, count(p.id), coalesce(sum(p.file_size), 0) FROM pix_roots r "
            "LEFT JOIN pix_folders f ON f.root_id = r.id LEFT JOIN pix_photos p ON p.folder_id = f.id AND p.status = 1 "
            "WHERE r.owner_id != 0 GROUP BY r.id, r.owner_id, r.path ORDER BY r.owner_id").fetchall()
    return [{"root": rid, "owner": owner, "path": path, "exists": os.path.isdir(path), "photos": int(n), "bytes": int(size)}
            for rid, owner, path, n, size in rows]


def move(owner: int, path: str) -> dict:
    """Point a person's library at another folder on the server (an admin moved it, or wants it on a share)."""
    from iopix.library import writes  # lazy: see ensure()
    p = os.path.normpath(str(path or "").strip())
    if not os.path.isabs(p) or not os.path.isdir(p):
        raise LibraryError(f"There is no folder {path} on this server")
    with libraries.use(int(owner)), writes.write_transaction() as con:
        row = con.execute("SELECT id FROM pix_roots WHERE owner_id = ? ORDER BY id LIMIT 1", (int(owner),)).fetchone()
        if not row:
            raise LibraryError("That person has no library of their own yet.")
        apart(con, p, but=row[0])
        con.execute("UPDATE pix_roots SET path = ? WHERE id = ?", (p, row[0]))
    forget(owner)
    return {"owner": int(owner), "path": p}
