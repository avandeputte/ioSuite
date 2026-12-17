"""The connection to the library, and the small reads several modules need in the same shape.

The library (photos, folders, tags, faces, captions...) lives in ioPix's own database, in the tables
library/tables.py lists. The statements are written in the SQLite dialect the code grew up in (`?` markers,
`INSERT OR IGNORE`); data/appdb.py's connection translates them for MariaDB.
"""
import datetime as _dt
from contextlib import contextmanager
import os
import threading

from iopix import config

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
    """A read connection, closed when the block ends (writes go through dbsync.write_transaction)."""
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
    """{tag id: (parent id, name)} for every tag. A pid of 0 means "no parent"; a row with id 0 (a root row some
    libraries carry) is skipped."""
    return {tid: (pid, name) for tid, pid, name in con.execute("SELECT id, pid, name FROM Tags") if tid != 0}


def tag_path(tags: dict, tid) -> str:
    """'Grandparent/Parent/Tag' for a tag in a tag_tree(); a cycle in the data cannot loop."""
    parts, seen = [], set()
    while tid in tags and tid not in seen:
        seen.add(tid)
        parts.append(tags[tid][1])
        tid = tags[tid][0]
    return "/".join(reversed(parts))


def root_overrides() -> dict:
    """{the path a library folder is recorded under: where it is on this server} from the ALBUM_ROOTS setting
    (Settings › Library › Library folders)."""
    import json
    try:
        d = json.loads(config.live("ALBUM_ROOTS") or "{}")
        return {str(k).rstrip("/"): str(v).rstrip("/") for k, v in d.items() if v}
    except (ValueError, AttributeError):
        return {}


def root_paths(con) -> dict:
    """{album root id: its folder on this server}. A folder's row records where it was when it joined the
    library; it may be mounted elsewhere now (Docker, another host). A saved path per root wins, else a library
    of one folder sits at PHOTOS_ROOT, else the recorded path."""
    return resolve_root_paths(con.execute("SELECT id, specificPath FROM AlbumRoots").fetchall())


def resolve_root_paths(rows) -> dict:
    """root_paths() for rows of (root id, recorded path), from wherever they were read."""
    over = root_overrides()
    out = {}
    for rid, sp in rows:
        key = (sp or "").rstrip("/")
        out[rid] = over.get(key) or (str(config.PHOTOS_ROOT) if len(rows) == 1 else sp)
    return out


def album_roots() -> list:
    """For Settings: each library folder, with the path in use and whether it is there."""
    with connect() as con:
        rows = con.execute("SELECT id, label, specificPath FROM AlbumRoots").fetchall()
        paths = root_paths(con)
    over = root_overrides()
    out = []
    for rid, label, sp in rows:
        local = paths[rid]
        out.append({"id": rid, "label": label, "recordedPath": sp, "localPath": local, "overridden": (sp or "").rstrip("/") in over,
                    "exists": os.path.isdir(local), "sample": _sample_count(local)})
    return out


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
    """(modificationDate, fileSize) as the file scanner records them for a file: the later of the file's and its
    sidecar's modification times, local ISO text, and the file's size. None when the file is not there."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    m = st.st_mtime
    for side in _sidecar_names(path):
        try:
            m = max(m, os.stat(side).st_mtime)
        except OSError:
            pass
    t = _dt.datetime.fromtimestamp(m)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}", st.st_size


def last_change_time():
    """When the library last changed, as a unix time, if known."""
    from iopix.library import tables  # lazy: library.tables -> library.db would be an import cycle
    d = tables.info()
    return int(d.get("changed") or d.get("taken") or 0) or None
