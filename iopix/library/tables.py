"""The library itself, in ioPix's own database: photos, folders, tags, faces, captions...

SPEC lists the tables and their columns. The code names them by the short names on the right of each entry
(Images, Albums, ImageTagProperties...), and LibraryConn rewrites those to the tables as they are in the database
(pix_photos, pix_folders, pix_face_regions...), so every module that reads or writes the library goes through
library.db.connect() with one set of names. Each committed change bumps the library's version (pix_library_info),
which is what tells the search index that it has something to pick up.
"""
import re
import time
from iopix import config

# table: (the name the code uses, [(column, MariaDB type)], MariaDB constraints). A file's or a folder's name is
# compared byte for byte (utf8mb4_bin), as the disk compares it: IMG.JPG and img.jpg, or one name in its two Unicode
# spellings, are different files that can sit in one folder
SPEC = {
    "album_roots": ("AlbumRoots", [("id", "INT AUTO_INCREMENT PRIMARY KEY"), ("label", "TEXT"), ("status", "INT"),
                                    ("type", "INT"), ("identifier", "TEXT"), ("specificPath", "TEXT"), ("caseSensitivity", "INT")], ""),
    "folders": ("Albums", [("id", "INT AUTO_INCREMENT PRIMARY KEY"), ("albumRoot", "INT"), ("relativePath", "VARCHAR(700) COLLATE utf8mb4_bin"),
                           ("date", "VARCHAR(32)"), ("caption", "TEXT"), ("collection", "TEXT"), ("icon", "BIGINT"),
                           ("modificationDate", "VARCHAR(32)")], ", UNIQUE KEY uq_pix_folders_path (albumRoot, relativePath)"),
    "photos": ("Images", [("id", "BIGINT AUTO_INCREMENT PRIMARY KEY"), ("album", "INT"), ("name", "VARCHAR(500) COLLATE utf8mb4_bin"),
                          ("status", "INT"), ("category", "INT"), ("modificationDate", "VARCHAR(32)"), ("fileSize", "BIGINT"),
                          ("uniqueHash", "VARCHAR(128)"), ("manualOrder", "BIGINT")], ", UNIQUE KEY uq_pix_photos_name (album, name), INDEX idx_pix_photos_hash (uniqueHash)"),
    "photo_information": ("ImageInformation", [("imageid", "BIGINT PRIMARY KEY"), ("rating", "INT"), ("creationDate", "VARCHAR(32)"),
                                               ("digitizationDate", "VARCHAR(32)"), ("orientation", "INT"), ("width", "INT"), ("height", "INT"),
                                               ("format", "VARCHAR(64)"), ("colorDepth", "INT"), ("colorModel", "INT"), ("timeZone", "INT")], ""),
    "photo_metadata": ("ImageMetadata", [("imageid", "BIGINT PRIMARY KEY"), ("make", "TEXT"), ("model", "TEXT"), ("lens", "TEXT"),
                                         ("aperture", "DOUBLE"), ("focalLength", "DOUBLE"), ("focalLength35", "DOUBLE"), ("exposureTime", "DOUBLE"),
                                         ("exposureProgram", "INT"), ("exposureMode", "INT"), ("sensitivity", "INT"), ("flash", "INT"),
                                         ("whiteBalance", "INT"), ("whiteBalanceColorTemperature", "INT"), ("meteringMode", "INT"),
                                         ("subjectDistance", "DOUBLE"), ("subjectDistanceCategory", "INT")], ""),
    "photo_positions": ("ImagePositions", [("imageid", "BIGINT PRIMARY KEY"), ("latitude", "TEXT"), ("latitudeNumber", "DOUBLE"),
                                           ("longitude", "TEXT"), ("longitudeNumber", "DOUBLE"), ("altitude", "DOUBLE"), ("orientation", "DOUBLE"),
                                           ("tilt", "DOUBLE"), ("roll", "DOUBLE"), ("accuracy", "DOUBLE"), ("description", "TEXT")], ""),
    "video_metadata": ("VideoMetadata", [("imageid", "BIGINT PRIMARY KEY"), ("aspectRatio", "TEXT"), ("audioBitRate", "TEXT"),
                                         ("audioChannelType", "TEXT"), ("audioCompressor", "TEXT"), ("duration", "TEXT"), ("frameRate", "TEXT"),
                                         ("exposureProgram", "INT"), ("videoCodec", "TEXT")], ""),
    "comments": ("ImageComments", [("id", "BIGINT AUTO_INCREMENT PRIMARY KEY"), ("imageid", "BIGINT"), ("type", "INT"),
                                   ("language", "VARCHAR(128)"), ("author", "TEXT"), ("date", "VARCHAR(32)"), ("comment", "MEDIUMTEXT")], ", INDEX idx_pix_comments_image (imageid)"),
    "copyright": ("ImageCopyright", [("id", "BIGINT AUTO_INCREMENT PRIMARY KEY"), ("imageid", "BIGINT"), ("property", "TEXT"),
                                     ("value", "TEXT"), ("extraValue", "TEXT")], ", INDEX idx_pix_copyright_image (imageid)"),
    "photo_properties": ("ImageProperties", [("imageid", "BIGINT"), ("property", "VARCHAR(255)"), ("value", "TEXT")], ", UNIQUE KEY uq_pix_photo_properties_image_property (imageid, property)"),
    "photo_tags": ("ImageTags", [("imageid", "BIGINT"), ("tagid", "INT")], ", PRIMARY KEY (imageid, tagid), INDEX idx_pix_photo_tags_tag (tagid)"),
    "face_regions": ("ImageTagProperties", [("imageid", "BIGINT"), ("tagid", "INT"), ("property", "VARCHAR(255)"), ("value", "TEXT")], ", INDEX idx_pix_face_regions_image (imageid), INDEX idx_pix_face_regions_tag (tagid)"),
    "photo_relations": ("ImageRelations", [("subject", "BIGINT"), ("object", "BIGINT"), ("type", "INT")],
                        ", UNIQUE KEY uq_pix_photo_relations (subject, object, type), INDEX idx_pix_photo_relations_object (object)"),
    "tags": ("Tags", [("id", "INT AUTO_INCREMENT PRIMARY KEY"), ("pid", "INT"), ("name", "VARCHAR(500)"), ("icon", "BIGINT"),
                      ("iconkde", "TEXT")], ", UNIQUE KEY uq_pix_tags_name (name, pid)"),
    "tag_properties": ("TagProperties", [("tagid", "INT"), ("property", "VARCHAR(255)"), ("value", "TEXT")], ", INDEX idx_pix_tag_properties_tag (tagid)"),
    "library_settings": ("Settings", [("keyword", "VARCHAR(191)"), ("value", "TEXT")], ", UNIQUE KEY uq_pix_library_settings_keyword (keyword)"),
}
TABLE = {name: "pix_" + name for name in SPEC}  # the table in the database
NAMES = {short: TABLE[ours] for ours, (short, *_rest) in SPEC.items()}
_NAMES = re.compile(r"\b(" + "|".join(sorted(NAMES, key=len, reverse=True)) + r")\b")
_WRITE = re.compile(r"^\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.I)


def tables() -> dict:
    """appdb.TABLES entries for the library tables: table -> (columns, DDL)."""
    out = {}
    for name, (_short, cols, extra) in SPEC.items():
        out[TABLE[name]] = ([c for c, _m in cols],
                            f"CREATE TABLE IF NOT EXISTS {TABLE[name]} (" + ", ".join(f"`{c}` {m}" for c, m in cols) + extra + ")")
    return out


def rename(sql: str) -> str:
    """The code's table names in a statement -> the tables in the database."""
    return _NAMES.sub(lambda m: NAMES[m.group(1)], sql)


def _vconn_class():
    from iopix.data.appdb import VConn  # lazy: data.appdb -> library.tables would be an import cycle

    class LibraryConn(VConn):
        """A connection to the library tables, through the names the code uses (see the module docstring)."""

        def __init__(self, raw):
            super().__init__(raw)
            self.changed = False
            raw.cursor().execute("SET SESSION sql_mode = CONCAT(@@sql_mode, ',NO_AUTO_VALUE_ON_ZERO')")  # a row with id 0 keeps it

        def execute(self, sql: str, params=()):
            if _WRITE.match(sql):
                self.changed = True
            return super().execute(rename(sql), params)

        def executemany(self, sql: str, rows):
            if _WRITE.match(sql):
                self.changed = True
            return super().executemany(rename(sql), rows)

        def commit(self):
            if self.changed:
                _bump(self)
                self.changed = False
            self.raw.commit()

    return LibraryConn


_CLASS = None


def connect(write: bool = False):
    """The library tables, through the names the code uses. `write` says what the caller intends; a writer
    goes through library.writes.write_transaction."""
    global _CLASS
    from iopix.data import appdb  # lazy: data.appdb -> library.tables would be an import cycle
    if _CLASS is None:
        _CLASS = _vconn_class()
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
        return bool(con.execute("SELECT count(*) FROM AlbumRoots").fetchone()[0])
    finally:
        con.close()


# the three tags under People that unnamed faces, suggestions and ignored faces hang on
FACE_TAGS = (("Unknown", "unknownPerson"), ("Unconfirmed", "unconfirmedPerson"), ("Ignored", "ignoredPerson"))
HASH_VERSION = "3"  # how a file's fingerprint is taken (photos/scanner.py unique_hash)


def start_new() -> bool:
    """A fresh, empty library on PHOTOS_ROOT, which the file scanner then fills: only when there is none yet.
    Returns whether it started one."""
    import os
    root = str(config.PHOTOS_ROOT)
    con = connect(write=True)
    try:
        con.begin_write()
        if con.execute("SELECT count(*) FROM AlbumRoots").fetchone()[0]:
            con.rollback()
            return False
        cur = con.execute("INSERT INTO AlbumRoots (label, status, type, identifier, specificPath, caseSensitivity) VALUES (?,?,?,?,?,?)",
                          (os.path.basename(root.rstrip("/")) or "Photos", 0, 1, "volumeid:?path=" + root, root, 2))
        con.execute("INSERT INTO Albums (albumRoot, relativePath, date, caption, collection) VALUES (?, '/', ?, NULL, NULL)",
                    (cur.lastrowid, time.strftime("%Y-%m-%d")))
        people = con.execute("INSERT INTO Tags (pid, name, icon, iconkde) VALUES (0, 'People', NULL, NULL)").lastrowid
        for name, prop in FACE_TAGS:
            tid = con.execute("INSERT INTO Tags (pid, name, icon, iconkde) VALUES (?,?,NULL,NULL)", (people, name)).lastrowid
            con.execute("INSERT INTO TagProperties (tagid, property, value) VALUES (?,?,NULL)", (tid, prop))
        con.execute("INSERT INTO Settings (keyword, value) VALUES ('uniqueHashVersion', ?)", (HASH_VERSION,))
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    import logging
    logging.getLogger("iopix.library.tables").info("a new library was started on %s", root)
    return True
