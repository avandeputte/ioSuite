"""The library itself, in ioPix's own database: photos, folders, tags, people, faces.

TABLES lists the tables and their columns. Every module that reads or writes them goes through
library.db.connect(); each committed change bumps the library's version (pix_library_info), which is what tells
the search index that it has something to pick up.

How the rows hang together:
  pix_roots       the library's folders on the server (Settings › Library › Library folders). owner_id 0: a
                  folder of the family's library; an account's id: that person's own library
  pix_folders     every folder below a root; path is "/" for the root itself, "/2021/Summer" below it
  pix_photos      one row per file. status 1: in the library; 3: in the trash or gone from disk (folder_id NULL).
                  category 1: a picture, 2: a video. file_time: the later of the file's and its sidecar's
                  modification time as the file scanner last saw them (milliseconds), NULL to have it read again.
                  taken_precision: NULL an exact date, 1 month and year, 2 year only, 3 unknown.
  pix_faces       a face box on a photo, in upright pixels. state confirmed (person_id is who it is), suggested
                  (person_id is the guess), unknown or ignored (no person)
  pix_tags        the tag tree (parent_id 0: a top-level tag); person 1: the tag is a person. owner_id 0: the
                  family's; an account's id: a tag or a person only that person's own library has
  pix_photo_tags  the tags a photo carries, the people confirmed on it among them
  pix_trash       where a photo in the trash was (library folder, folder, name) and when it left; its file is in
                  <library folder>/.trash/<photo id>/
"""
import time

# table: ([(column, MariaDB type)], MariaDB constraints). A file's or a folder's name is compared byte for byte
# (utf8mb4_bin), as the disk compares it: IMG.JPG and img.jpg, or one name in its two Unicode spellings, are
# different files that can sit in one folder. A tag's name too: it is what the sidecars say, letter for letter
TABLES = {
    "pix_roots": ([("id", "INT AUTO_INCREMENT PRIMARY KEY"), ("path", "VARCHAR(700) COLLATE utf8mb4_bin NOT NULL"), ("label", "VARCHAR(255)"),
                   ("owner_id", "INT NOT NULL DEFAULT 0")], ""),
    "pix_folders": ([("id", "INT AUTO_INCREMENT PRIMARY KEY"), ("root_id", "INT"), ("path", "VARCHAR(700) COLLATE utf8mb4_bin"),
                     ("date", "DATE"), ("caption", "TEXT"), ("category", "VARCHAR(255)"), ("cover_id", "BIGINT")],
                    ", UNIQUE KEY uq_pix_folders_path (root_id, path)"),
    "pix_photos": ([("id", "BIGINT AUTO_INCREMENT PRIMARY KEY"), ("folder_id", "INT"), ("name", "VARCHAR(500) COLLATE utf8mb4_bin"),
                    ("status", "TINYINT NOT NULL DEFAULT 1"), ("category", "TINYINT"), ("file_time", "BIGINT"), ("file_size", "BIGINT"),
                    ("fingerprint", "VARCHAR(128)"), ("rating", "TINYINT"), ("taken_at", "DATETIME(3)"), ("taken_precision", "TINYINT"),
                    ("orientation", "TINYINT"), ("width", "INT"), ("height", "INT"), ("format", "VARCHAR(64)"),
                    ("title", "TEXT"), ("caption", "MEDIUMTEXT")],
                   ", UNIQUE KEY uq_pix_photos_name (folder_id, name), INDEX idx_pix_photos_fingerprint (fingerprint)"),
    "pix_photo_camera": ([("photo_id", "BIGINT PRIMARY KEY"), ("make", "TEXT"), ("model", "TEXT"), ("lens", "TEXT"), ("aperture", "DOUBLE"),
                          ("focal_length", "DOUBLE"), ("focal_length_35", "DOUBLE"), ("exposure_time", "DOUBLE"), ("exposure_program", "INT"),
                          ("sensitivity", "INT"), ("flash", "INT"), ("white_balance", "INT"), ("metering_mode", "INT")], ""),
    "pix_photo_positions": ([("photo_id", "BIGINT PRIMARY KEY"), ("latitude", "DOUBLE"), ("longitude", "DOUBLE"), ("altitude", "DOUBLE"),
                             ("direction", "DOUBLE"), ("accuracy", "DOUBLE")], ""),
    "pix_photo_video": ([("photo_id", "BIGINT PRIMARY KEY"), ("aspect_ratio", "DOUBLE"), ("audio_codec", "VARCHAR(64)"),
                         ("duration", "BIGINT"), ("frame_rate", "DOUBLE"), ("video_codec", "VARCHAR(64)")], ""),
    "pix_photo_credits": ([("photo_id", "BIGINT"), ("property", "VARCHAR(64)"), ("value", "TEXT"), ("extra", "TEXT")],
                          ", INDEX idx_pix_photo_credits_photo (photo_id)"),
    "pix_photo_properties": ([("photo_id", "BIGINT"), ("property", "VARCHAR(255)"), ("value", "TEXT")],
                             ", UNIQUE KEY uq_pix_photo_properties (photo_id, property)"),
    "pix_photo_tags": ([("photo_id", "BIGINT"), ("tag_id", "INT")], ", PRIMARY KEY (photo_id, tag_id), INDEX idx_pix_photo_tags_tag (tag_id)"),
    "pix_faces": ([("id", "BIGINT AUTO_INCREMENT PRIMARY KEY"), ("photo_id", "BIGINT NOT NULL"), ("person_id", "INT"), ("x", "INT NOT NULL"),
                   ("y", "INT NOT NULL"), ("w", "INT NOT NULL"), ("h", "INT NOT NULL"), ("state", "VARCHAR(12) NOT NULL")],
                  ", INDEX idx_pix_faces_photo (photo_id), INDEX idx_pix_faces_person (person_id), INDEX idx_pix_faces_state (state)"),
    "pix_photo_versions": ([("photo_id", "BIGINT PRIMARY KEY"), ("original_id", "BIGINT NOT NULL")], ", INDEX idx_pix_photo_versions_original (original_id)"),
    "pix_tags": ([("id", "INT AUTO_INCREMENT PRIMARY KEY"), ("parent_id", "INT NOT NULL DEFAULT 0"), ("name", "VARCHAR(500) COLLATE utf8mb4_bin"),
                  ("cover_id", "BIGINT"), ("person", "TINYINT NOT NULL DEFAULT 0"), ("owner_id", "INT NOT NULL DEFAULT 0")],
                 ", UNIQUE KEY uq_pix_tags_name (name, parent_id, owner_id)"),
    "pix_trash": ([("photo_id", "BIGINT PRIMARY KEY"), ("root_id", "INT NOT NULL"), ("folder", "VARCHAR(700) COLLATE utf8mb4_bin NOT NULL"),
                   ("name", "VARCHAR(500) COLLATE utf8mb4_bin NOT NULL"), ("trashed_at", "DATETIME NOT NULL")], ""),
}
FACE_STATES = ("confirmed", "suggested", "unknown", "ignored")
_WRITE = ("INSERT", "UPDATE", "DELETE", "REPLACE")


def tables() -> dict:
    """appdb.TABLES entries for the library tables: table -> (columns, DDL)."""
    return {name: ([c for c, _m in cols], f"CREATE TABLE IF NOT EXISTS {name} (" + ", ".join(f"`{c}` {m}" for c, m in cols) + extra + ")")
            for name, (cols, extra) in TABLES.items()}


def _conn_class():
    from iopix.data.appdb import VConn  # lazy: data.appdb -> library.tables would be an import cycle

    class LibraryConn(VConn):
        """A connection to the library tables that knows whether it wrote: a commit after a write bumps the library's
        version."""

        def __init__(self, raw):
            super().__init__(raw)
            self.changed = False

        def execute(self, sql: str, params=()):
            if sql.lstrip()[:7].upper().startswith(_WRITE):
                self.changed = True
            return super().execute(sql, params)

        def executemany(self, sql: str, rows):
            if sql.lstrip()[:7].upper().startswith(_WRITE):
                self.changed = True
            return super().executemany(sql, rows)

        def commit(self):
            if self.changed:
                _bump(self)
                self.changed = False
            self.raw.commit()

    return LibraryConn


_CLASS = None


def connect(write: bool = False):
    """A connection to the library. `write` says what the caller intends; a writer goes through
    library.writes.write_transaction."""
    global _CLASS
    from iopix.data import appdb  # lazy: data.appdb -> library.tables would be an import cycle
    if _CLASS is None:
        _CLASS = _conn_class()
    return _CLASS(appdb.connect().raw)


def _bump(con):
    """Inside the writer's transaction, as its last statements: the library changed. One statement per row, so two
    writers committing at the same moment wait for each other here rather than both read the version and both write
    the next one (a read followed by a delete and an insert ended, now and then, in a duplicate key for the second)."""
    con.execute("INSERT INTO pix_library_info (name, value) VALUES ('version', '1') ON DUPLICATE KEY UPDATE value = value + 1")
    con.execute("INSERT INTO pix_library_info (name, value) VALUES ('changed', ?) ON DUPLICATE KEY UPDATE value = VALUES(value)", (str(int(time.time())),))


def info() -> dict:
    """{version, changed}: how often the library changed, and when last. {} when the database does not answer."""
    from iopix.data import appdb  # lazy: data.appdb -> library.tables would be an import cycle
    try:
        with appdb.reader() as con:
            return {r[0]: r[1] for r in con.execute("SELECT name, value FROM pix_library_info").fetchall()}
    except Exception:
        return {}


def version() -> str:
    """Changes whenever the library tables change."""
    return f"library:{info().get('version', '0')}"


def started() -> bool:
    """Whether there is a library: it has at least one folder to hold photos."""
    con = connect()
    try:
        return bool(con.execute("SELECT count(*) FROM pix_roots").fetchone()[0])
    finally:
        con.close()


def start_new() -> bool:
    """A fresh, empty library on PHOTOS_ROOT, which the file scanner then fills: only when there is none yet.
    Returns whether it started one."""
    import os
    from iopix import config
    root = str(config.PHOTOS_ROOT)
    con = connect(write=True)
    try:
        con.begin_write()
        if con.execute("SELECT count(*) FROM pix_roots").fetchone()[0]:
            con.rollback()
            return False
        rid = con.execute("INSERT INTO pix_roots (path, label) VALUES (?, ?)", (root, os.path.basename(root.rstrip("/")) or "Photos")).lastrowid
        con.execute("INSERT INTO pix_folders (root_id, path, date) VALUES (?, '/', ?)", (rid, time.strftime("%Y-%m-%d")))
        con.execute("INSERT INTO pix_tags (parent_id, name) VALUES (0, 'People')")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    import logging
    logging.getLogger("iopix.library.tables").info("a new library was started on %s", root)
    return True
