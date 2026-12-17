"""ioPix's database: MariaDB (or MySQL).

Every module that keeps data (the library, state, users, tagmanager, analysis, consistency) gets its connection
here. The code is written in the SQLite dialect it grew up in (? placeholders, INSERT OR REPLACE / OR IGNORE,
COLLATE NOCASE); the wrapper translates it for MySQL and hands back rows that answer to both an index and a
column name. Keeping the translation rather than rewriting a thousand statements is deliberate: the search
index is SQLite and shares many of them, and the statements stay readable.

The database sits beside the Shared ioSuite database, on the same server and under the same login (the machine's file
names them; DB_NAME names another database than `iopix`). While that server does not answer, ioPix starts in its
"database needed" state (main.py) and says so until it does. The search index (index.db) is a rebuilt cache and stays
a file.
"""
import datetime as _dt
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from iosuite_shared import db as shared_db, schema

from iopix import config
from iopix.library import tables as _library

log = logging.getLogger("iopix.data.appdb")
KEYS = ("type", "host", "port", "database", "user", "password")
_cfg = None
_lock = threading.Lock()
error = None  # why the configured database cannot be used right now (None when it answers)

try:
    import pymysql
    Error = (pymysql.err.Error, sqlite3.Error)
except ImportError:  # pragma: no cover
    pymysql = None
    Error = (sqlite3.Error,)

# ---- schema: one definition per table, the MySQL spelling; columns in copy order
TABLES = {
    "pix_state": (["name", "value", "updated_at"],
                     "CREATE TABLE IF NOT EXISTS pix_state (name VARCHAR(191) PRIMARY KEY, value MEDIUMTEXT, "
                     "updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3))"),
    # each account's own favorites (user_id: an account id in the Shared ioSuite database; 0: the one list everyone
    # shares while there are no accounts, and what there was before favorites were kept per account)
    "pix_favorite_photos": (["user_id", "photo_id", "hash", "added_at"],
                  "CREATE TABLE IF NOT EXISTS pix_favorite_photos (user_id BIGINT NOT NULL DEFAULT 0, photo_id BIGINT NOT NULL, hash VARCHAR(64), added_at BIGINT, "
                  "PRIMARY KEY (user_id, photo_id), INDEX idx_pix_favorite_photos_photo (photo_id))"),
    # shared 1: everyone sees it, editors and admins change it; 0: only owner_id (an account id in the Shared ioSuite database) sees and changes it
    "pix_albums": (["id", "name", "created_at", "owner_id", "shared"],
                "CREATE TABLE IF NOT EXISTS pix_albums (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(255) NOT NULL, created_at BIGINT, owner_id BIGINT NULL, shared INT NOT NULL DEFAULT 1)"),
    "pix_album_photos": (["album_id", "photo_id", "hash", "added_at"],
                     "CREATE TABLE IF NOT EXISTS pix_album_photos (album_id INT, photo_id BIGINT, hash VARCHAR(64), added_at BIGINT, PRIMARY KEY (album_id, photo_id))"),
    "pix_saved_searches": (["id", "name", "query", "created_at"],
                 "CREATE TABLE IF NOT EXISTS pix_saved_searches (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(255) NOT NULL, query TEXT NOT NULL, created_at BIGINT)"),
    "pix_tag_rewrite_queue": (["id", "op", "path", "photo_id"],
                "CREATE TABLE IF NOT EXISTS pix_tag_rewrite_queue (id INT AUTO_INCREMENT PRIMARY KEY, op VARCHAR(64), path TEXT, photo_id BIGINT)"),
    # ---- AI results: one row per photo and job in pix_ai_scans says which version of the file (stamp) each job
    # last looked at (detail: a small JSON note, e.g. face detection's counts); the result tables hold data only
    "pix_ai_scans": (["photo_id", "job", "stamp", "detail"],
                 "CREATE TABLE IF NOT EXISTS pix_ai_scans (photo_id BIGINT, job VARCHAR(32), stamp VARCHAR(191), detail TEXT, PRIMARY KEY (photo_id, job), INDEX idx_pix_ai_scans_job (job))"),
    "pix_ai_quality": (["photo_id", "sharp", "bright", "clip_lo", "clip_hi"],
                   "CREATE TABLE IF NOT EXISTS pix_ai_quality (photo_id BIGINT PRIMARY KEY, sharp DOUBLE, bright DOUBLE, clip_lo DOUBLE, clip_hi DOUBLE)"),
    "pix_ai_text": (["photo_id", "text"],
                "CREATE TABLE IF NOT EXISTS pix_ai_text (photo_id BIGINT PRIMARY KEY, text MEDIUMTEXT)"),
    "pix_ai_face_count": (["photo_id", "nfaces", "faceq"],
                      "CREATE TABLE IF NOT EXISTS pix_ai_face_count (photo_id BIGINT PRIMARY KEY, nfaces INT, faceq DOUBLE)"),
    "pix_ai_objects": (["photo_id", "cls", "score", "x", "y", "w", "h"],
                "CREATE TABLE IF NOT EXISTS pix_ai_objects (photo_id BIGINT, cls VARCHAR(64), score DOUBLE, x DOUBLE, y DOUBLE, w DOUBLE, h DOUBLE, INDEX idx_pix_ai_objects_photo (photo_id))"),
    "pix_ai_descriptions": (["photo_id", "text"],
                        "CREATE TABLE IF NOT EXISTS pix_ai_descriptions (photo_id BIGINT PRIMARY KEY, text TEXT)"),
    "pix_ai_looks": (["photo_id", "aesthetic", "focus", "eyes_checked", "eyes_closed"],
                 "CREATE TABLE IF NOT EXISTS pix_ai_looks (photo_id BIGINT PRIMARY KEY, aesthetic DOUBLE, focus DOUBLE, eyes_checked INT, eyes_closed INT)"),
    "pix_ai_face_ages": (["photo_id", "x", "y", "w", "h", "age"],
                     "CREATE TABLE IF NOT EXISTS pix_ai_face_ages (photo_id BIGINT, x INT, y INT, w INT, h INT, age DOUBLE, PRIMARY KEY (photo_id, x, y, w, h))"),
    "pix_person_births": (["tag_id", "birth_year", "updated_at"],
                      "CREATE TABLE IF NOT EXISTS pix_person_births (tag_id BIGINT PRIMARY KEY, birth_year INT, updated_at BIGINT)"),
    "pix_ai_face_embeddings": (["photo_id", "x", "y", "w", "h", "vec"],
                  "CREATE TABLE IF NOT EXISTS pix_ai_face_embeddings (photo_id BIGINT, x INT, y INT, w INT, h INT, vec BLOB, PRIMARY KEY (photo_id, x, y, w, h))"),
    "pix_ai_person_references": (["tag_id", "photo_id", "x", "y", "w", "h", "vec"],
                    "CREATE TABLE IF NOT EXISTS pix_ai_person_references (tag_id BIGINT, photo_id BIGINT, x INT, y INT, w INT, h INT, vec BLOB, PRIMARY KEY (photo_id, x, y, w, h))"),
    # undo_values, not "undo": UNDO is a reserved word on MariaDB and MySQL
    # file_copy: the backed-up image file (data/file-backups, the original from before the viewer first wrote into it)
    "pix_photo_history": (["id", "photo_id", "created_at", "user_name", "action", "summary", "details", "undo_values", "sidecar_copy", "path", "file_copy"],
                      "CREATE TABLE IF NOT EXISTS pix_photo_history (id BIGINT AUTO_INCREMENT PRIMARY KEY, photo_id BIGINT, created_at BIGINT, user_name VARCHAR(191), action VARCHAR(32), summary TEXT, details MEDIUMTEXT, undo_values MEDIUMTEXT, sidecar_copy TEXT, path TEXT, file_copy TEXT, INDEX idx_pix_photo_history_photo (photo_id))"),
    "pix_image_data_checksums": (["photo_id", "hash", "algorithm", "verified_at"],
                             "CREATE TABLE IF NOT EXISTS pix_image_data_checksums (photo_id BIGINT PRIMARY KEY, hash VARCHAR(128), algorithm VARCHAR(16), verified_at BIGINT)"),
    "pix_ai_jerseys": (["photo_id", "px", "py", "pw", "ph", "number", "score", "hue", "sat", "val"],
                   "CREATE TABLE IF NOT EXISTS pix_ai_jerseys (photo_id BIGINT, px INT, py INT, pw INT, ph INT, number VARCHAR(8), score DOUBLE, hue INT, sat INT, val INT, PRIMARY KEY (photo_id, px, py, pw, ph))"),
    "pix_ai_person_looks": (["photo_id", "px", "py", "pw", "ph", "vec"],
                        "CREATE TABLE IF NOT EXISTS pix_ai_person_looks (photo_id BIGINT, px INT, py INT, pw INT, ph INT, vec BLOB, PRIMARY KEY (photo_id, px, py, pw, ph))"),
    "pix_ai_rotation": (["photo_id", "turn", "score", "stamp"],
                    "CREATE TABLE IF NOT EXISTS pix_ai_rotation (photo_id BIGINT PRIMARY KEY, turn INT, score DOUBLE, stamp VARCHAR(191))"),
    "pix_video_info": (["photo_id", "stamp", "cover_t", "chapters", "transcript", "segments", "lang", "speech_model", "updated_at"],
                   "CREATE TABLE IF NOT EXISTS pix_video_info (photo_id BIGINT PRIMARY KEY, stamp VARCHAR(191), cover_t DOUBLE, chapters TEXT, transcript MEDIUMTEXT, segments MEDIUMTEXT, lang VARCHAR(16), speech_model VARCHAR(64), updated_at BIGINT)"),
    "pix_face_rejections": (["photo_id", "x", "y", "w", "h", "tag_id"],  # a suggested name someone said no to, for that face
                            "CREATE TABLE IF NOT EXISTS pix_face_rejections (photo_id BIGINT, x INT, y INT, w INT, h INT, tag_id BIGINT, PRIMARY KEY (photo_id, x, y, w, h, tag_id))"),
    "pix_dismissed_suggestions": (["kind", "photo_id", "tag_id", "user_name", "created_at"],
                             "CREATE TABLE IF NOT EXISTS pix_dismissed_suggestions (kind VARCHAR(16), photo_id BIGINT, tag_id BIGINT, user_name VARCHAR(191), created_at BIGINT, PRIMARY KEY (kind, photo_id, tag_id))"),
    "pix_date_hints": (["album_id", "not_before", "not_after", "user_name", "updated_at"],
                   "CREATE TABLE IF NOT EXISTS pix_date_hints (album_id BIGINT PRIMARY KEY, not_before INT, not_after INT, user_name VARCHAR(191), updated_at BIGINT)"),
    "pix_face_sidecar_queue": (["photo_id", "created_at"],
                           "CREATE TABLE IF NOT EXISTS pix_face_sidecar_queue (photo_id BIGINT PRIMARY KEY, created_at BIGINT)"),
    "pix_ai_similar_photos": (["photo_id", "similar_photo_id", "score"],
                  "CREATE TABLE IF NOT EXISTS pix_ai_similar_photos (photo_id BIGINT, similar_photo_id BIGINT, score DOUBLE, INDEX idx_pix_ai_similar_photos_photo (photo_id))"),
    # ---- the library itself (library/tables.py)
    "pix_library_info": (["name", "value"],
                     "CREATE TABLE IF NOT EXISTS pix_library_info (name VARCHAR(191) PRIMARY KEY, value MEDIUMTEXT)"),
    **_library.tables(),
    # a Face quality finding the owner accepted as it is (check_name, not "check": a reserved word on MariaDB);
    # signature: what the photo's faces were then, so a photo whose faces change is looked at again
    "pix_quality_accepted": (["photo_id", "check_name", "signature", "user_name", "created_at"],
                         "CREATE TABLE IF NOT EXISTS pix_quality_accepted (photo_id BIGINT, check_name VARCHAR(32), signature VARCHAR(191), user_name VARCHAR(191), created_at BIGINT, PRIMARY KEY (photo_id, check_name))"),
    # the People page's own groups (Family, Friends, Classmates...): person tags (tag ids), in the order
    # chosen; a person may be in several groups.
    "pix_people_groups": (["id", "name", "position", "created_at"],
                      "CREATE TABLE IF NOT EXISTS pix_people_groups (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(191) NOT NULL, position INT NOT NULL DEFAULT 0, created_at BIGINT)"),
    "pix_people_group_members": (["group_id", "tag_id", "position"],
                             "CREATE TABLE IF NOT EXISTS pix_people_group_members (group_id INT, tag_id BIGINT, position INT NOT NULL DEFAULT 0, PRIMARY KEY (group_id, tag_id))"),
    "pix_metadata_check": (["photo_id", "stamp", "data", "mismatch", "has_sidecar", "file_xmp", "checked_at"],
                    "CREATE TABLE IF NOT EXISTS pix_metadata_check (photo_id BIGINT PRIMARY KEY, stamp VARCHAR(191), data MEDIUMTEXT, mismatch INT, has_sidecar INT, file_xmp INT, checked_at BIGINT)"),
}


# ---- configuration
def settings() -> dict:
    """{type, host, port, database, user, password}: the suite's database server and login, and ioPix's own database
    on it. `type` is always mysql (MariaDB and MySQL are the same to PyMySQL)."""
    global _cfg
    if _cfg is None:
        c = config.own_db()
        _cfg = {"type": "mysql", "host": c["host"] or "", "port": int(c["port"] or 3306), "database": c["database"] or "",
                "user": c["user"] or "", "password": c["password"] or ""}
    return dict(_cfg)


def configured() -> bool:
    """Whether a server, database and user are named at all."""
    c = settings()
    return bool(c["host"] and c["database"] and c["user"])


def ready() -> bool:
    """Configured and answering: the state the viewer needs for everything but the page that says it waits."""
    return configured() and error is None


def public_settings() -> dict:
    """Where the viewer's data is, for the settings page: no password, plus the current error."""
    c = settings()
    return {**{k: v for k, v in c.items() if k != "password"}, "configured": configured(), "error": error}


def describe() -> str:
    """Where the viewer's own data lives, for status pages (with the error when the server is not answering)."""
    c = settings()
    if not configured():
        return "no database configured"
    return f"MySQL {c['user']}@{c['host']}:{c['port']}/{c['database']}" + (f" (unavailable: {error})" if error else "")


# ---- connections
class _Row(tuple):
    """A tuple that also answers to column names (what sqlite3.Row gave the code when it ran on SQLite)."""
    __slots__ = ()
    _keys = ()

    def __getitem__(self, k):
        if isinstance(k, str):
            return tuple.__getitem__(self, self._keys.index(k))
        return tuple.__getitem__(self, k)

    def keys(self):
        return list(self._keys)


@lru_cache(maxsize=256)
def _row_class(keys: tuple):
    """One row class per column list (the same few queries run again and again)."""
    return type("Row", (_Row,), {"__slots__": (), "_keys": keys})


_INSERT_IGNORE = re.compile(r"\bINSERT\s+OR\s+IGNORE\b", re.I)
_INSERT_REPLACE = re.compile(r"\bINSERT\s+OR\s+REPLACE\b", re.I)


def norm_plain(v):
    """Dates as ISO text, without any time-zone conversion."""
    if isinstance(v, _dt.datetime):
        return v.strftime("%Y-%m-%dT%H:%M:%S.") + f"{v.microsecond // 1000:03d}"
    if isinstance(v, _dt.date):
        return v.strftime("%Y-%m-%dT00:00:00.000")
    return v


class _VCursor:
    """Cursor-like result: fetchone / fetchall / fetchmany / iteration / lastrowid / rowcount, its rows answering
    to an index and to a column name."""

    def __init__(self, cur):
        self._cur = cur
        desc = getattr(cur, "description", None)
        self._cls = _row_class(tuple(d[0] for d in desc)) if desc else tuple

    def _fix(self, row):
        return None if row is None else self._cls(norm_plain(v) for v in row)

    def fetchone(self):
        return self._fix(self._cur.fetchone())

    def fetchall(self):
        return [self._fix(r) for r in self._cur.fetchall()]

    def fetchmany(self, n: int = 1000):
        return [self._fix(r) for r in self._cur.fetchmany(n)]

    def __iter__(self):
        for r in self._cur:
            yield self._fix(r)

    @property
    def lastrowid(self):
        return self._cur.lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount


class VConn:
    """The dialect bridge for the viewer's own SQL, written in the SQLite dialect it grew up in, on MariaDB/MySQL."""

    def __init__(self, raw):
        self.raw = raw

    def _sql(self, sql: str) -> str:
        sql = _INSERT_REPLACE.sub("REPLACE", _INSERT_IGNORE.sub("INSERT IGNORE", sql))
        return sql.replace("%", "%%").replace("?", "%s").replace(" COLLATE NOCASE", "")

    def execute(self, sql: str, params=()):
        cur = self.raw.cursor()
        cur.execute(self._sql(sql), tuple(params))
        return _VCursor(cur)

    def executemany(self, sql: str, rows):
        cur = self.raw.cursor()
        rows = [tuple(r) for r in rows]
        if rows:
            cur.executemany(self._sql(sql), rows)
        return _VCursor(cur)

    def executescript(self, script: str):
        for stmt in script.split(";"):
            if stmt.strip():
                self.execute(stmt)

    def begin_write(self):
        self.raw.cursor().execute("START TRANSACTION")

    def begin_read(self):
        self.raw.cursor().execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _mysql_raw(c: dict):
    if pymysql is None:
        raise RuntimeError("the viewer database needs the PyMySQL package (pip install pymysql)")
    if not (c.get("host") and c.get("database") and c.get("user")):
        raise RuntimeError("no viewer database configured (Settings › Library › iopix database, or DB_* in config.env)")
    return pymysql.connect(host=c["host"], port=int(c["port"]), database=c["database"], user=c["user"], password=c["password"],
                           charset="utf8mb4", autocommit=False, connect_timeout=8, read_timeout=120, write_timeout=120)


class _Lent:
    """A connection out of the pool (iosuite_shared.db.Pool, as every app of the suite keeps one, drawing on the
    copy's one allowance of connections): close() rolls back whatever was not committed and gives it back for the
    next use, on whichever thread; a broken one is closed. Each connect() is lent a connection of its own, so a reader
    opened inside a writer's block (a setting looked up, a photo's row read) never rolls back or commits the writer's
    work."""

    def __init__(self, raw, pool):
        self.raw, self._pool = raw, pool

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def close(self):
        pool, self._pool = self._pool, None
        if pool is None:  # closed before
            return
        try:
            self.raw.rollback()
        except Exception:
            pool.give_back(self.raw, broken=True)
        else:
            pool.give_back(self.raw)


_pool = None      # the pool of the configured database
_pool_key = None  # (host, port, database, user) it was made for


def _lend(c: dict) -> _Lent:
    """A pooled connection to the configured database (a pool made anew when the configuration names another)."""
    global _pool, _pool_key
    key = (c["host"], c["port"], c["database"], c["user"])
    with _lock:
        if _pool is None or _pool_key != key:
            if _pool is not None:
                _pool.drain()
            _pool, _pool_key = shared_db.Pool(lambda: _mysql_raw(settings())), key
        pool = _pool
    return _Lent(pool.borrow(), pool)


def connect(timeout: float = 10, cfg: dict = None) -> VConn:
    """The configured viewer database (out of the pool), or a given configuration (its own connection, for
    tests and switching). `timeout` is kept for the callers that pass one (the server's own timeouts apply)."""
    c = cfg or settings()
    return VConn(_mysql_raw(c) if cfg is not None else _lend(c))


write_lock = threading.Lock()  # one writer at a time in this process: the jobs and the requests take turns, never wait on row locks


@contextmanager
def reader(timeout: float = 10):
    """A read connection to the viewer database, closed when the block ends."""
    con = connect(timeout=timeout)
    try:
        yield con
    finally:
        con.close()


@contextmanager
def writer(timeout: float = 30):
    """One serialised write transaction on the viewer database: committed on success, always closed.
    Every module that writes AI results, checks or bookkeeping goes through this."""
    with write_lock:
        con = connect(timeout=timeout)
        try:
            yield con
            con.commit()
        finally:
            con.close()


def columns(con: VConn, table: str) -> list:
    """The table's column names in order; empty for a table that does not exist (a fresh, empty database)."""
    return [r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = ? "
                                      "ORDER BY ordinal_position", (table,))]


def declared_columns(create_sql: str) -> dict:
    """name -> definition of every column in a CREATE TABLE statement (table constraints left out), so a
    column added to TABLES reaches databases created before it: ensure_schema adds what a table lacks."""
    body = create_sql[create_sql.index("(") + 1:create_sql.rindex(")")]
    defs, depth, cur = [], 0, []
    for ch in body:  # split on the commas between definitions, not those inside VARCHAR(191) or DEFAULT ('{}')
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            defs.append("".join(cur)); cur = []
        else:
            cur.append(ch)
    defs.append("".join(cur))
    out = {}
    for d in (d.strip() for d in defs):
        # a table constraint (PRIMARY KEY (a, b), INDEX name (col), UNIQUE (col)...) rather than a column; a column may
        # be named key, so the constraint forms are matched whole
        if not d or _CONSTRAINT.match(d):
            continue
        out[d.split()[0].strip('`"')] = d
    return out


_CONSTRAINT = re.compile(r"^(PRIMARY\s+KEY|FOREIGN\s+KEY|CONSTRAINT\b|CHECK\s*\(|(UNIQUE|INDEX|KEY)(\s+KEY)?(\s+[`\"]?\w+[`\"]?)?\s*\()", re.I)


def add_missing_columns(con: VConn) -> list:
    """Every column TABLES declares that a table lacks, added with its declared definition; returns what was
    added."""
    added = []
    for name, (cols, ddl) in TABLES.items():
        have = set(columns(con, name))
        for col, definition in declared_columns(ddl).items():
            if col not in have:
                try:
                    con.execute(f"ALTER TABLE {name} ADD COLUMN {definition}")
                except Exception as e:  # another process (the MCP server, a second worker) added it a moment ago
                    if "duplicate column" not in str(e).lower() and "1060" not in str(e):
                        raise
                    continue
                added.append(f"{name}.{col}")
    if added:
        log.info("viewer database: columns added: %s", ", ".join(added))
    return added


# ---- the suite's naming convention: every table pix_<name>, *_at timestamps, name/value settings, idx_/uq_ index names
PREFIX = "pix"
SCHEMA_VERSION = 2  # 1: the suite naming convention; 2: the library is ioPix's alone (_library_alone)


def table_names(con: VConn) -> set:
    """Every table in the viewer database."""
    return {r[0] for r in con.execute("SHOW TABLES")}


def dump_tool() -> str:
    """mariadb-dump or mysqldump, wherever it is (Homebrew's mysql-client is not on PATH by default); None without one."""
    return (shutil.which("mariadb-dump") or shutil.which("mysqldump")
            or next((c for c in ("/opt/homebrew/opt/mysql-client/bin/mysqldump", "/usr/local/opt/mysql-client/bin/mysqldump") if os.access(c, os.X_OK)), None))


def _dump_options(tool: str) -> list:
    """MySQL's own mysqldump 8 reads information_schema.COLUMN_STATISTICS, which MariaDB has not got, and stops after
    the first table; --column-statistics=0 turns that off (MariaDB's dump and MySQL's before 8 do not know the option)."""
    try:
        v = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return []
    m = re.search(r"Distrib (\d+)", v) or re.search(r"Ver (\d+)\.", v)
    major = int(m.group(1)) if m else 0
    return ["--column-statistics=0"] if "mariadb" not in v.lower() and major >= 8 else []


def dump(dst: Path, cfg: dict = None):
    """A mysqldump of the viewer database into `dst` (the backup form of the viewer's data: restore with
    `mariadb <database> < file.sql`). Raises when no dump tool is installed or the dump fails."""
    tool = dump_tool()
    if not tool:
        raise RuntimeError("no mysqldump/mariadb-dump on this machine (install mariadb-client)")
    c = cfg or settings()
    con = connect(cfg=c)
    try:  # the viewer's own tables only: the database may hold the other ioSuite apps' tables too
        tables = sorted(t for t in table_names(con) if t.startswith(PREFIX + "_"))
    finally:
        con.close()
    cmd = [tool, *_dump_options(tool), "-h", str(c["host"]), "-P", str(c["port"]), "-u", c["user"], "--single-transaction", "--skip-extended-insert", c["database"], *tables]
    with open(dst, "wb") as f:
        res = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE, timeout=1800,
                             env={**os.environ, "MYSQL_PWD": c["password"] or ""})  # the password never on the command line
        if res.returncode != 0:
            f.close(); dst.unlink(missing_ok=True)  # a dump cut short is no backup
            raise RuntimeError(res.stderr.decode(errors="replace")[-300:])


def _exact_names(con: VConn):
    """Once, for a library made before file and folder names were compared byte for byte (library/tables.py): the
    two columns take that comparison. Nothing changes in a database made with it."""
    t = _library.TABLE
    for table, column, kind in ((t["photos"], "name", "VARCHAR(500)"), (t["folders"], "relativePath", "VARCHAR(700)")):
        now = con.execute("SELECT collation_name FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = ? AND column_name = ?",
                          (table, column)).fetchone()
        if now and now[0] != "utf8mb4_bin":
            con.execute(f"ALTER TABLE {table} MODIFY `{column}` {kind} COLLATE utf8mb4_bin")


def _library_alone(con: VConn):
    """Once, for a library that used to be shared with digiKam (ioPix kept a copy of digiKam's library and wrote
    its changes back): what was only there for that goes. digiKam's bookkeeping tags (pick and colour labels,
    version marks) leave the tag tree with their assignments, the tables of the sync are dropped, and the stored
    connection settings are removed. A database that never saw digiKam has none of it, and nothing happens.
    This function can be deleted once every install has started with it."""
    t = _library.TABLE
    kept = "'person', 'unknownPerson', 'unconfirmedPerson', 'ignoredPerson'"
    own = [r[0] for r in con.execute(
        f"SELECT DISTINCT tagid FROM {t['tag_properties']} WHERE property = 'internalTag' "
        f"AND tagid NOT IN (SELECT tagid FROM {t['tag_properties']} WHERE property IN ({kept}))")]
    if own:
        ids = ",".join(str(int(i)) for i in own)
        parents = [r[0] for r in con.execute(f"SELECT DISTINCT pid FROM {t['tags']} WHERE id IN ({ids}) AND pid NOT IN ({ids}) AND pid != 0")]
        for name in ("photo_tags", "face_regions", "tag_properties"):
            con.execute(f"DELETE FROM {t[name]} WHERE tagid IN ({ids})")
        con.execute(f"DELETE FROM {t['tags']} WHERE id IN ({ids})")
        for pid in parents:  # the folder those tags sat in, once it is empty and holds no photos
            if not con.execute(f"SELECT 1 FROM {t['tags']} WHERE pid = ?", (pid,)).fetchone() \
                    and not con.execute(f"SELECT 1 FROM {t['photo_tags']} WHERE tagid = ?", (pid,)).fetchone():
                con.execute(f"DELETE FROM {t['tag_properties']} WHERE tagid = ?", (pid,))
                con.execute(f"DELETE FROM {t['tags']} WHERE id = ?", (pid,))
        log.info("library: %d bookkeeping tags of digiKam's removed", len(own))
    con.execute("DROP TABLE IF EXISTS pix_pending_edits")
    con.execute("DROP TABLE IF EXISTS pix_photo_identity")
    con.execute("DELETE FROM pix_library_info WHERE name NOT IN ('version', 'changed')")
    con.execute("DELETE FROM pix_state WHERE name = 'digikam_closed_until'")
    for name in ("DIGIKAM_DB_TYPE", "DIGIKAM_DB_DIR", "DIGIKAM_DB_HOST", "DIGIKAM_DB_PORT", "DIGIKAM_DB_NAME", "DIGIKAM_DB_USER",
                 "DIGIKAM_DB_BACKUP", "DIGIKAM_DB_DUMP", "DIGIKAM_CHECK", "DIGIKAM_MYSQL_DATES", "DIGIKAM_SYNC", "DB_WRITE",
                 "REINDEX_POLL", "SIDECAR_COMPAT", "FILE_SCANNER"):
        shared_db.set_setting(name, None, config.APP)
    shared_db.ex("DELETE FROM ios_credentials WHERE app = %s AND name = 'digikam_db_password'", (config.APP,))


def ensure_schema(con: VConn = None):
    """Every table, idempotently, plus the columns older databases lack."""
    own = con is None
    con = con or connect()
    try:
        for name, (cols, ddl) in TABLES.items():
            con.execute(ddl)
        add_missing_columns(con)  # a column added to TABLES later reaches databases made before it
        schema.ensure_version_table(con.raw.cursor(), PREFIX)
        if schema.current_version(con.raw.cursor(), PREFIX) < 2:
            _library_alone(con)
            _exact_names(con)
        schema.record_version(con.raw.cursor(), PREFIX, SCHEMA_VERSION)
        con.commit()
    finally:
        if own:
            con.close()


def init():
    """Called once at start: open the configured database and bring its schema up to date. Never raises: a
    missing or unreachable database is recorded in `error` and the viewer starts in its "database needed" state."""
    global error
    error = None
    if not configured():
        error = "no viewer database configured"
        log.error("viewer database: %s; the viewer waits for one (IOSUITE_DB_* in the machine's config.env)", error)
        return
    try:
        con = connect(cfg=settings())
        try:
            ensure_schema(con)
        finally:
            con.close()
    except Exception as e:  # the server is down, the password changed...: the viewer must still start to say so
        error = f"{type(e).__name__}: {str(e)[:160]}"
        log.error("viewer database unavailable (%s); the viewer waits for it", error)


def retry():
    """Try the configured database again (the Settings page's Retry, or a request that finds the viewer waiting);
    True when it answers now."""
    init()
    return ready()
