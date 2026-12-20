"""The connection to the library, and the small reads several modules need in the same shape.

The library (photos, folders, tags, people, faces) lives in ioPix's own database, in the tables library/tables.py
lists. The statements are written with `?` markers and `INSERT OR IGNORE`; data/appdb.py's connection hands them to
MariaDB in its own spelling.
"""
from contextlib import contextmanager
import os
import threading

from iopix import libraries

write_lock = threading.RLock()  # the library's writes, one at a time


class LibraryError(Exception):
    """A change to the library that cannot be made as asked; the message says why."""


def _sidecar_names(path: str) -> tuple:
    from iopix.photos.paths import sidecar_candidates  # lazy: photos.paths -> data.state -> library.db would be a cycle
    return sidecar_candidates(path)


def chunked(seq, size: int = 500):
    """The sequence in slices of `size`, for IN (...) lists and other batches (SQLite takes 999 bound values)."""
    seq = list(seq)
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def in_chunks(con, sql: str, values, params_before=(), params_after=(), size: int = 500):
    """The rows of a query with one IN list, run once per `size` values: `{ids}` in the SQL
    becomes that chunk's placeholders, bound between params_before and params_after. Works on
    any connection whose execute() returns an iterable (sqlite3, appdb.VConn). No
    values: no rows, the same answer as IN (NULL). A query that orders or groups across the
    whole list must not be chunked, so it is not written with this."""
    for part in chunked(values, size):
        yield from con.execute(sql.replace("{ids}", ",".join("?" * len(part))), (*params_before, *part, *params_after))


@contextmanager
def reader(**kw):
    """A read connection, closed when the block ends (writes go through library.writes.write_transaction)."""
    con = connect(**kw)
    try:
        yield con
    finally:
        con.close()


def connect(write: bool = False):
    """A connection to the library tables (library/tables.py)."""
    from iopix.library import tables  # lazy: library.tables -> library.db would be an import cycle
    return tables.connect(write)


# --------------------------------------------------------------------------
# small reads several modules need in the same shape
# --------------------------------------------------------------------------

def tag_tree(con) -> dict:
    """{tag id: (parent id, name)} for every tag the current library has: the family's, and in a person's own
    library that person's too. A parent of 0 means "no parent"."""
    return {tid: (pid, name) for tid, pid, name in con.execute(
        "SELECT id, parent_id, name FROM pix_tags WHERE owner_id IN (0, ?)", (libraries.current.get(),))}


def tag_path(tags: dict, tid) -> str:
    """'Grandparent/Parent/Tag' for a tag in a tag_tree(); a cycle in the data cannot loop."""
    parts, seen = [], set()
    while tid in tags and tid not in seen:
        seen.add(tid)
        parts.append(tags[tid][1])
        tid = tags[tid][0]
    return "/".join(reversed(parts))


def root_paths(con) -> dict:
    """{root id: the folder on this server} for the current library's folders."""
    return {rid: path for rid, path in con.execute("SELECT id, path FROM pix_roots WHERE owner_id = ?", (libraries.current.get(),))}


def photo_files(con, ids) -> dict:
    """{photo: its file on this server} from the library itself, for the photos of the current library among these
    (the search index has a photo's path too, but not before it was next built: a photo added a moment ago is
    only here)."""
    roots = root_paths(con)
    return {pid: os.path.join(roots[root], rel.strip("/"), name)
            for pid, root, rel, name in in_chunks(con, "SELECT p.id, f.root_id, f.path, p.name FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id "
                                                       "WHERE p.id IN ({ids})", [int(i) for i in ids]) if root in roots}


def root_dirs() -> list:
    """Where the library's folders are on the server, in their order."""
    with reader() as con:
        return [str(p) for _rid, p in sorted(root_paths(con).items())]


def roots() -> list:
    """For Settings: each library folder, where it is and whether it is there."""
    with connect() as con:
        rows = con.execute("SELECT id, label, path FROM pix_roots WHERE owner_id = ? ORDER BY id", (libraries.current.get(),)).fetchall()
    return [{"id": rid, "label": label, "path": path, "exists": os.path.isdir(path), "sample": _sample_count(path)} for rid, label, path in rows]


def _sample_count(folder: str, limit: int = 2000) -> int:
    """How many files a quick walk finds (capped), to tell an empty mount from the real library."""
    n = 0
    try:
        for root, _dirs, files in os.walk(folder):
            n += len(files)
            if n >= limit:
                return limit
    except OSError:
        pass
    return n


def file_stamp(path: str):
    """(file_time, file_size) as the file scanner records them for a file: the later of the file's and its
    sidecar's modification times, in milliseconds, and the file's size. None when the file is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    m = st.st_mtime_ns
    for side in _sidecar_names(path):
        try:
            m = max(m, os.stat(side).st_mtime_ns)
        except OSError:
            pass
    return m // 1_000_000, st.st_size  # whole numbers all the way: a float of seconds times 1000 lands a millisecond short now and then


def last_change_time():
    """When the library last changed, as a unix time, if known."""
    from iopix.library import tables  # lazy: library.tables -> library.db would be an import cycle
    d = tables.info()
    return int(d.get("changed") or d.get("taken") or 0) or None
