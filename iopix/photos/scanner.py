"""The file scanner: it keeps the library's rows in step with the photo folders.

Two jobs:

complete(ids)
    Photos ioPix registered itself (Upload, Import) get their full rows at once: dimensions and format, rating,
    date, title and caption, camera and lens, position, copyright and contact, keywords, face regions, video
    details, the file's fingerprint and its modification time. A file identical to one already in the library
    (same fingerprint and size) takes that photo's attributes. This always runs: it is part of adding a photo,
    not of watching.

scan()
    The photo folders are walked for what changed outside ioPix (Finder, a sync tool, a phone backup). New
    folders get their rows, new files are added as above, files whose time or size changed get their file
    details read again (dimensions, format, fingerprint, time; tags and ratings are left alone: the library is
    their record), and files that vanished get status 3 with no folder. A root that is missing or looks unmounted, or
    a pass that would remove most of a folder tree, is skipped and reported rather than applied. Runs every
    few minutes, and on request (Settings › Library › File scanner).

A file's fingerprint is an MD5 over samples of the file (fingerprint()): fast on large files, and the same for a
file wherever it is moved or however it is renamed. It is a quick test, not a proof: same_bytes() compares two
files in full before anything is called identical.
"""
import datetime as _dt
import filecmp
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from iopix import config, jobs, libraries
from iopix.library import db as libdb, tables, writes
from iopix.photos import dateprecision, edits, folders, history, importer
from iopix.library.db import LibraryError
from iopix.faces.facemgr import unrotate

log = logging.getLogger("iopix.photos.scanner")

SKIP_DIRS = config.SYSTEM_DIRS  # sync tools' and NAS folders beside the photos (config.py)
TAG_KEYS = ("HierarchicalSubject", "LastKeywordXMP", "CatalogSets")
FLAT_KEYS = ("Subject", "Keywords")
READ_TAGS = [
    "Make", "Model", "LensModel", "Lens", "LensID", "FNumber", "ApertureValue", "FocalLength", "FocalLengthIn35mmFormat",
    "ExposureTime", "ExposureProgram", "ExposureMode", "ISO", "Flash", "WhiteBalance", "ColorTemperature", "MeteringMode",
    "SubjectDistance", "SubjectDistanceRange", "DateTimeOriginal", "CreationDate", "CreateDate", "MediaCreateDate", "TrackCreateDate",
    "XMP-photoshop:DateCreated",
    "Orientation", "ImageSize", "ImageWidth", "ImageHeight", "BitsPerSample", "GPSLatitude", "GPSLongitude", "GPSAltitude", "GPSHPositioningError",
    "Rating", "XMP-dc:Title", "XMP-dc:Description", "ObjectName", "Caption-Abstract", "ImageDescription", "Headline",
    *TAG_KEYS, *FLAT_KEYS, "RegionInfo", "RegionInfoMP",
    "Duration", "VideoFrameRate", "CompressorID", "AudioFormat", "AudioChannels", "AudioSampleRate",
    *[v[0] for v in edits.TEMPLATE_FIELDS.values()],
]
progress = jobs.Progress("scanner", started=None, finished=None, added=0, modified=0, removed=0, folders=0, skipped=[], last=None)
_lock = threading.Lock()
_wake = threading.Event()


# ---- settings
def interval() -> int:
    """Minutes between scans, from the setting, kept between 1 and a day."""
    try:
        return max(1, min(1440, config.live_int("SCAN_INTERVAL", 15)))
    except ValueError:
        return 15


# ---- the content hash
def fingerprint(path: str):
    """An MD5 over the first 100 kB of the file and five 25 kB blocks spread over the rest; None for a file that
    cannot be read."""
    try:
        size = os.path.getsize(path)
        h = hashlib.md5()
        with open(path, "rb") as f:
            fsize = min(size, 100 * 1024)
            bsize = size - fsize
            block = min(bsize, 25 * 1024)
            step = (bsize - block) // 5 + 1
            if fsize:
                for sp in range(6):
                    rsize = fsize if sp == 0 else block
                    rstep = 0 if sp == 0 else step * sp + fsize
                    f.seek(min(rstep, size - rsize))
                    b = f.read(rsize)
                    if b:
                        h.update(b)
                    if f.tell() >= size:
                        break
        return h.hexdigest()
    except OSError:
        return None


def same_bytes(a: str, b: str) -> bool:
    """Whether two files hold the same bytes, read in full: what makes two files with one fingerprint identical."""
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


# ---- reading metadata
def _exif(paths: list) -> dict:
    """{path: exiftool's numeric values}, one exiftool run for the lot."""
    if not paths:
        return {}
    with tempfile.NamedTemporaryFile("w", suffix=".args", dir=config.DATA_DIR, delete=False, encoding="utf-8") as f:
        f.write(edits.arg_lines(paths))  # never raw: a name with a line break in it would be more arguments
        argfile = f.name
    try:
        res = subprocess.run([*edits.exiftool_cmd(), "-j", "-n", "-m", "-q", "-struct", "-charset", "filename=utf8", "-api", "LargeFileSupport=1",
                              *["-" + t for t in READ_TAGS], "-@", argfile], capture_output=True, text=True, timeout=3600)
        rows = json.loads(res.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        # never an empty answer: a caller writing rows from {} would wipe the photo's tags, faces, caption and position
        raise LibraryError(f"exiftool could not read {len(paths)} file(s): {e}") from e
    finally:
        os.unlink(argfile)
    if paths and not rows:
        raise LibraryError(f"exiftool gave nothing back for {len(paths)} file(s)" + (f": {res.stderr.strip()[:200]}" if res.stderr else ""))
    return {r.get("SourceFile"): r for r in rows}


SIDECAR_WINS = {"Rating", "Title", "Description", "Headline", "RegionInfo", "GPSLatitude", "GPSLongitude",
                "GPSAltitude", "DateTimeOriginal", "DateCreated", *TAG_KEYS, *FLAT_KEYS, *[v[0].split(":")[1] for v in edits.TEMPLATE_FIELDS.values()]}


def read(paths: list) -> dict:
    """{path: merged metadata}: the file's own, with the sidecar's XMP values winning where it has them."""
    files = _exif(paths)
    sides = _exif([edits.sidecar_path(p) for p in paths if os.path.isfile(edits.sidecar_path(p))])
    out = {}
    for p in paths:
        if files.get(p) is None:  # exiftool said nothing about this file: no record, so no caller writes rows from nothing
            continue
        d = dict(files[p])
        s = sides.get(edits.sidecar_path(p)) or {}
        for k, v in s.items():
            if k in SIDECAR_WINS and v not in (None, "", []):
                d[k] = v
        out[p] = d
    return out


def _date(v):
    """exiftool's '2026:05:13 15:19:46+02:00' as the library stores it: '2026-05-13T15:19:46.000' (local time as written)."""
    if not v or not isinstance(v, str) or len(v) < 19 or not v[:4].isdigit() or v.startswith("0000"):
        return None
    return v[:4] + "-" + v[5:7] + "-" + v[8:10] + "T" + v[11:19] + ".000"


def _num(v, cast=float):
    try:
        return cast(v) if v not in (None, "", "undef") else None
    except (TypeError, ValueError):
        return None


def _first(d: dict, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", []):
            return v
    return None


def _size(d: dict):
    s = d.get("ImageSize")
    if isinstance(s, str) and " " in s.strip():
        w, h = s.split()[:2]
    elif isinstance(s, str) and "x" in s:
        w, h = s.split("x")[:2]
    else:
        w, h = d.get("ImageWidth"), d.get("ImageHeight")
    return _num(w, int) or 0, _num(h, int) or 0


def _tag_paths(d: dict) -> list:
    """Keyword paths: from the first hierarchical field that has any, else the flat keywords."""
    for k in TAG_KEYS:
        v = d.get(k)
        if v not in (None, "", []):
            return [str(x).replace("|", "/") for x in (v if isinstance(v, list) else [v]) if str(x).strip()]
    for k in FLAT_KEYS:
        v = d.get(k)
        if v not in (None, "", []):
            return [str(x) for x in (v if isinstance(v, list) else [v]) if str(x).strip()]
    return []


def _sensor_grid(regions: list, applied, file_wh):
    """The orientation of the grid an MWG region list was measured on, when that is not the file's own: Apple
    writes the camera's face regions on the sensor's landscape grid (AppliedToDimensions 5712x4284, say) also
    into a file whose pixels are stored upright (4284x5712, orientation 1), as the iPhone 17 does and exports
    from Photos do. Taken as they are, the fractions put those faces on the wrong part of the
    picture. None when the region grid and the file's grid have the same shape. Otherwise the turn that makes
    the region grid upright: 8 when Apple's face roll angles say the camera was turned the other way, else 6,
    the usual way an upright picture comes off the sensor."""
    (W, H), (fw, fh) = applied, file_wh
    if not (W and H and fw and fh) or W == H or fw == fh or (W > H) == (fw > fh):
        return None
    rolls = []
    for r in regions:
        for k, v in (r.get("Extensions") or {}).items() if isinstance(r.get("Extensions"), dict) else ():
            if str(k).endswith("AngleInfoRoll") and _num(v) is not None:
                rolls.append(round(_num(v) / 90) % 4)
    return 8 if rolls.count(1) > rolls.count(3) else 6


def _to_file_grid(area, grid: int, orientation: int):
    """A region's (centre x, centre y, w, h) fractions on a grid that turns upright by `grid`, as fractions of
    the file's own grid (which turns upright by `orientation`)."""
    cx, cy, w, h = area
    inv = {6: 8, 8: 6}.get(grid, grid)
    ux, uy, uw, uh, *_ = unrotate(cx - w / 2, cy - h / 2, w, h, 1, 1, inv)  # upright
    x, y, w, h, *_ = unrotate(ux, uy, uw, uh, 1, 1, orientation or 1)  # the file's grid
    return x + w / 2, y + h / 2, w, h


def _regions(d: dict) -> list:
    """[(name, (x, y, w, h) in the file's own pixel grid, (W, H)) or (name, None, None) for a name-only region], :
    the MWG region list, then Microsoft's MP regions for names the MWG
    list does not have (name-only MP regions are people on the photo without a box). Not a face, or the whole frame:
    left out. A region list without its image size is placed on the file's own size. "/" in a name becomes "\\"."""
    fw, fh = _size(d)
    out, names = [], set()

    def name_of(v):
        return str(v or "").strip().replace("/", "\\")

    def add(name, cx, cy, w, h, W, H):
        if None in (cx, cy, w, h) or not W or not H or w <= 0 or h <= 0:
            return
        if w >= 0.99 and h >= 0.99:  # the whole picture: not a face
            return
        out.append((name, (round((cx - w / 2) * W), round((cy - h / 2) * H), round(w * W), round(h * H)), (int(W), int(H))))
        if name:
            names.add(name.lower())
    ri = d.get("RegionInfo")
    if isinstance(ri, dict):
        dims = ri.get("AppliedToDimensions") or {}
        W, H = _num(dims.get("W")) or fw, _num(dims.get("H")) or fh
        regions = [r for r in ri.get("RegionList") or [] if isinstance(r, dict) and r.get("Type") in (None, "Face")]
        grid = _sensor_grid(regions, (W, H), (fw, fh))
        for r in regions:
            a = r.get("Area") or {}
            area = tuple(_num(a.get(k)) for k in ("X", "Y", "W", "H"))
            if grid and None not in area:
                add(name_of(r.get("Name")), *_to_file_grid(area, grid, _num(d.get("Orientation"), int) or 1), fw, fh)
            else:
                add(name_of(r.get("Name")), *area, W, H)
    mp = d.get("RegionInfoMP")
    if isinstance(mp, dict):
        for r in mp.get("Regions") or []:
            if not isinstance(r, dict):
                continue
            name = name_of(r.get("PersonDisplayName"))
            if not name or name.lower() in names:
                continue
            rect = [_num(x.strip()) for x in str(r.get("Rectangle") or "").split(",")] if r.get("Rectangle") else []
            if len(rect) == 4 and None not in rect:  # MP rectangles are top-left based, as fractions of the picture
                x, y, w, h = rect
                add(name, x + w / 2, y + h / 2, w, h, fw, fh)
            else:
                out.append((name, None, None))
                names.add(name.lower())
    return out


def _upright(rect, file_wh, orientation):
    """A rectangle in the file's pixel grid turned into upright pixels (the frame faces are kept in)."""
    inv = {6: 8, 8: 6}.get(orientation or 1, orientation or 1)
    x, y, w, h, _uw, _uh = unrotate(*rect, file_wh[0], file_wh[1], inv)
    return int(x), int(y), int(w), int(h)


VIDEO_CODECS = {"avc1": "h264", "avc3": "h264", "hvc1": "hevc", "hev1": "hevc", "mp4v": "mpeg4", "jpeg": "mjpeg", "apcn": "prores", "apch": "prores"}
AUDIO_CODECS = {"mp4a": "aac", "sowt": "pcm_s16le", "twos": "pcm_s16be", "lpcm": "pcm_s16le", "ima4": "adpcm_ima_wav", "alac": "alac", "ac-3": "ac3"}


def rows_for(path: str, d: dict, category: int) -> dict:
    """The library rows for this file (without the image id)."""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    fmt = folders.FORMATS.get(ext, ("RAW-" + ext.upper()) if ext in folders.IMAGE_EXT else ext.upper())
    w, h = _size(d)
    # a phone video's own local time (QuickTime Keys:CreationDate, with its offset) before the QuickTime dates, which
    # are UTC: otherwise an iPhone video files hours off, into the wrong day or month
    created = next((_date(d.get(k)) for k in ("DateTimeOriginal", "CreationDate", "CreateDate", "MediaCreateDate", "TrackCreateDate")
                    if _date(d.get(k))), None)  # the first that is a real date (a "0000:00:00" placeholder is skipped)
    # an approximate date (photos/dateprecision.py): IPTC Core's Date Created cut short says how much is known
    precision = dateprecision.of_date_created(d.get("DateCreated"))
    if precision and not created:
        created = dateprecision.placeholder(precision, str(d["DateCreated"]).strip().replace(":", "-")) + ".000"
    if not created:  # the file's own time when the metadata has no date
        created = _dt.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%dT%H:%M:%S.000")
    rating = _num(d.get("Rating"), int)
    out = {"info": {"rating": min(5, rating) if rating is not None and rating >= 0 else None, "taken_at": created,
                    "taken_precision": dateprecision.LEVELS.get(precision),
                    "orientation": _num(d.get("Orientation"), int) or 1, "width": w, "height": h, "format": fmt}}
    lens = _first(d, "LensModel", "Lens", "LensID")
    meta = {"make": _first(d, "Make"), "model": _first(d, "Model"), "lens": str(lens) if lens is not None else None,
            "aperture": _num(_first(d, "FNumber", "ApertureValue")), "focal_length": _num(d.get("FocalLength")),
            "focal_length_35": _num(d.get("FocalLengthIn35mmFormat")), "exposure_time": _num(d.get("ExposureTime")),
            "exposure_program": _num(d.get("ExposureProgram"), int), "sensitivity": _num(d.get("ISO"), int), "flash": _num(d.get("Flash"), int),
            "white_balance": _num(d.get("WhiteBalance"), int), "metering_mode": _num(d.get("MeteringMode"), int)}
    out["camera"] = meta if any(v is not None for v in meta.values()) else None
    lat, lon = _num(d.get("GPSLatitude")), _num(d.get("GPSLongitude"))
    out["position"] = {"lat": lat, "lon": lon, "alt": _num(d.get("GPSAltitude")), "accuracy": _num(d.get("GPSHPositioningError"))} \
        if lat is not None and lon is not None and (lat or lon) else None
    out["title"] = _first(d, "Title", "ObjectName")
    out["caption"] = _first(d, "Description", "Caption-Abstract", "ImageDescription")
    out["credits"] = {}
    for prop, (xmp, _infile) in edits.TEMPLATE_FIELDS.items():
        v = d.get(xmp.split(":")[1])
        if v not in (None, "", []):
            out["credits"][prop] = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
    out["tags"] = _tag_paths(d)
    out["faces"] = [(n, _upright(r, wh, out["info"]["orientation"]) if r is not None else None) for n, r, wh in _regions(d)] if category == 1 else []
    if category == 2:
        dur = _num(d.get("Duration"))
        rate = _num(d.get("VideoFrameRate"))
        out["video"] = {"aspect_ratio": round(w / h, 4) if w and h else None,
                        "audio_codec": AUDIO_CODECS.get(str(d.get("AudioFormat") or "").lower(), d.get("AudioFormat")),
                        "duration": int(round(dur * 1000)) if dur else None, "frame_rate": round(rate, 3) if rate else None,
                        "video_codec": VIDEO_CODECS.get(str(d.get("CompressorID") or "").lower(), d.get("CompressorID"))}
    return out


# ---- writing
class Tags:
    """Tag lookups and creation inside one write transaction."""

    def __init__(self, con):
        self.con = con
        self.tree = libdb.tag_tree(con)
        self.by_path = {libdb.tag_path(self.tree, t): t for t in self.tree}
        self.persons = {}  # {a person's name in lower case: the tag}: the family's people, and the library's own
        for (tid,) in con.execute("SELECT id FROM pix_tags WHERE person = 1 AND owner_id IN (0, ?) ORDER BY id", (libraries.current.get(),)):
            self.persons.setdefault(self.tree[tid][1].strip().lower(), tid)

    def path(self, p: str) -> int:
        p = "/".join(s.strip() for s in p.split("/") if s.strip())
        if not p:
            return None
        if p in self.by_path:
            return self.by_path[p]
        parent, _, leaf = p.rpartition("/")
        pid = self.path(parent) if parent else 0
        # a tag first met in a file of a person's own library is one of their own tags
        tid = self.con.execute("INSERT INTO pix_tags (parent_id, name, owner_id) VALUES (?,?,?)", (pid, leaf, libraries.current.get())).lastrowid
        self.by_path[p] = tid
        return tid

    def person_for(self, name: str, keyword_path: str = None) -> int:
        """The person tag for a face named `name`: an existing person of that name; else the photo's own keyword
        ending in that name, made a person; else a new person under People."""
        tid = self.persons.get(name.lower())
        if tid:
            return tid
        if keyword_path:
            tid = self.path(keyword_path)
            if tid:
                self.con.execute("UPDATE pix_tags SET person = 1 WHERE id = ?", (tid,))
                self.persons[name.lower()] = tid
                return tid
        return self.person(name)

    def person(self, name: str) -> int:
        tid = self.persons.get(name.lower())
        if tid:
            return tid
        people = self.by_path.get("People")
        tid = self.path(("People/" if people else "") + name)
        self.con.execute("UPDATE pix_tags SET person = 1 WHERE id = ?", (tid,))
        self.persons[name.lower()] = tid
        return tid


def write_rows(con, iid: int, r: dict, tags: Tags, full: bool):
    """Write the scanned rows of one photo. full: everything the file says (a new file); else only what a file
    changed on disk updates: its dimensions, format and video details."""
    i = r["info"]
    if full:
        # how much of the date is known comes from the file too, except "unknown", which no file says: the library keeps it
        con.execute("UPDATE pix_photos SET rating = ?, taken_at = ?, taken_precision = CASE WHEN ? IS NULL AND taken_precision = 3 THEN 3 ELSE ? END, "
                    "orientation = ?, width = ?, height = ?, format = ?, title = ?, caption = ? WHERE id = ?",
                    (i["rating"], i["taken_at"], i["taken_precision"], i["taken_precision"], i["orientation"], i["width"], i["height"], i["format"],
                     str(r["title"]) if r["title"] else None, str(r["caption"]) if r["caption"] else None, iid))
    else:
        con.execute("UPDATE pix_photos SET width = ?, height = ?, format = ? WHERE id = ?", (i["width"], i["height"], i["format"], iid))
    if "video" in r:
        v = r["video"]
        con.execute("REPLACE INTO pix_photo_video (photo_id, aspect_ratio, audio_codec, duration, frame_rate, video_codec) VALUES (?,?,?,?,?,?)",
                    (iid, v["aspect_ratio"], v["audio_codec"], v["duration"], v["frame_rate"], v["video_codec"]))
    if not full:
        return
    con.execute("DELETE FROM pix_photo_camera WHERE photo_id = ?", (iid,))
    if r["camera"]:
        cols = list(r["camera"])
        con.execute(f"INSERT INTO pix_photo_camera (photo_id, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})", (iid, *r["camera"].values()))
    con.execute("DELETE FROM pix_photo_positions WHERE photo_id = ?", (iid,))
    if r["position"]:
        p = r["position"]
        con.execute("INSERT INTO pix_photo_positions (photo_id, latitude, longitude, altitude, accuracy) VALUES (?,?,?,?,?)",
                    (iid, p["lat"], p["lon"], p["alt"], p.get("accuracy")))
    con.execute("DELETE FROM pix_photo_credits WHERE photo_id = ?", (iid,))
    for prop, value in r["credits"].items():
        con.execute("INSERT INTO pix_photo_credits (photo_id, property, value, extra) VALUES (?,?,?,?)",
                    (iid, prop, value, "x-default" if prop in ("copyrightNotice", "rightsUsageTerms") else None))
    # the file names its faces and lists its keywords; a face nobody named (found, suggested, ignored) is the
    # library's alone and stays
    con.execute("DELETE FROM pix_photo_tags WHERE photo_id = ?", (iid,))
    con.execute("DELETE FROM pix_faces WHERE photo_id = ? AND state = 'confirmed'", (iid,))
    kept = {tuple(row) for row in con.execute("SELECT x, y, w, h FROM pix_faces WHERE photo_id = ?", (iid,))}
    want = set()
    for p in r["tags"]:
        tid = tags.path(p)
        if tid:
            want.add(tid)
    # the photo's own keywords, a named face's first choice: a keyword whose last part is the name
    own = {}
    for p in r.get("tags") or []:
        leaf = p.rsplit("/", 1)[-1].strip().lower()
        if leaf:
            own.setdefault(leaf, p)
    for name, rect in r["faces"]:
        box = tuple(int(v) for v in rect) if rect is not None else None
        if name:
            tid = tags.person_for(name, own.get(name.lower()))
            want.add(tid)
            if box is not None:
                if box in kept:  # the face that was waiting for a name there has one now
                    con.execute("DELETE FROM pix_faces WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ?", (iid, *box))
                con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,'confirmed')", (iid, tid, *box))
        elif box is not None and box not in kept:  # an unnamed face region
            con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,NULL,?,?,?,?,'unknown')", (iid, *box))
            kept.add(box)
    con.executemany("INSERT OR IGNORE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", [(iid, t) for t in want])


OWN_COLS = "rating, taken_at, taken_precision, orientation, width, height, format, title, caption"  # what a photo's own row says about the picture
COPY_TABLES = ("pix_photo_camera", "pix_photo_video", "pix_photo_positions", "pix_photo_credits", "pix_photo_tags", "pix_faces", "pix_photo_properties")


def copy_attributes(con, src: int, dst: int):
    """A new file identical to a known one takes over its attributes."""
    con.execute("UPDATE pix_photos d JOIN pix_photos s ON s.id = ? SET " + ", ".join(f"d.{c} = s.{c}" for c in OWN_COLS.split(", ")) + " WHERE d.id = ?", (src, dst))
    for t in COPY_TABLES:
        cols = ", ".join(c for c, _kind in tables.TABLES[t][0] if c not in ("id", "photo_id"))
        con.execute(f"DELETE FROM {t} WHERE photo_id = ?", (dst,))
        con.execute(f"INSERT INTO {t} (photo_id, {cols}) SELECT ?, {cols} FROM {t} WHERE photo_id = ?", (dst, src))


def _twin(con, roots: dict, iid: int, path: str, uh: str, size: int, folder: int):
    """The photo already in the library that this new file is a copy of: same fingerprint and size, and, where its
    file is there to compare, the same bytes. One in the same folder first, then one in the library before one that
    is gone (a file that came back takes up what it had)."""
    for tid, status, root, rel, name in con.execute(
            "SELECT i.id, i.status, a.root_id, a.path, i.name FROM pix_photos i LEFT JOIN pix_folders a ON a.id = i.folder_id "
            "WHERE i.fingerprint = ? AND i.file_size = ? AND i.id != ? AND i.status IN (1, 3) ORDER BY (i.folder_id = ?) DESC, i.status, i.id DESC LIMIT 20",
            (uh, size, iid, folder)).fetchall():
        other = str(Path(roots[root]) / rel.strip("/") / name) if status == 1 and root in roots and rel else None
        if other is None or not os.path.exists(other) or same_bytes(path, other):
            return tid
    return None


def complete(ids: list) -> dict:
    """Full rows for photos ioPix registered itself (file_time NULL). Returns {completed, copied, failed}."""
    ids = [int(i) for i in ids]
    if not ids:
        return {"completed": 0, "copied": 0, "failed": 0}
    with libdb.reader() as con:
        roots = libdb.root_paths(con)
        rows = list(libdb.in_chunks(con, "SELECT i.id, i.category, i.folder_id, a.root_id, a.path, i.name FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id WHERE i.id IN ({ids})", ids))
    items = []
    for iid, cat, album, root, rel, name in rows:
        if root in roots:
            items.append((iid, cat, album, str(Path(roots[root]) / rel.strip("/") / name)))
    meta = read([p for *_x, p in items])
    hashes = {iid: fingerprint(p) for iid, _c, _a, p in items}
    done = copied = failed = 0
    with writes.write_transaction() as con:
        tags = Tags(con)
        for iid, cat, album, path in items:
            try:
                uh, size = hashes.get(iid), os.path.getsize(path)
                twin = None
                if uh:
                    twin = _twin(con, roots, iid, path, uh, size, album)
                if twin:
                    copy_attributes(con, twin, iid)
                    copied += 1
                elif not meta.get(path):
                    raise LibraryError("the file could not be read; tried again on the next pass")
                else:
                    write_rows(con, iid, rows_for(path, meta[path], cat), tags, full=True)
                stamp = libdb.file_stamp(path)
                con.execute("UPDATE pix_photos SET fingerprint = ?, file_size = ?, file_time = ? WHERE id = ?", (uh, size, stamp[0] if stamp else None, iid))
                done += 1
            except Exception as e:
                failed += 1
                log.warning("scanner: could not complete %s (%s)", path, e)
    return {"completed": done, "copied": copied, "failed": failed}


# ---- the collection scan
def _sweep_temp(path: str):
    try:
        if time.time() - os.path.getmtime(path) > 3600:
            os.unlink(path)
            log.info("scanner: removed a stale temporary file %s", path)
    except OSError:
        pass


_nfc = lambda s: unicodedata.normalize("NFC", s)  # noqa: E731  (APFS/HFS+ list NFD names; the library compares NFC)


def _walk(root: Path):
    """{relative folder ('/' or '/a/b'): ({every file name there, NFC: as the folder spells it}; the photo and video names)} under root (hidden
    folders, NAS housekeeping folders and the trash left out; symlinked folders followed). A folder
    that could not be listed is left out and named in `unreadable`: nothing in it may count as gone."""
    out, unreadable = {}, []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True, onerror=lambda e: unreadable.append(getattr(e, "filename", None) or str(e))):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS)
        sub = os.path.relpath(dirpath, root)
        rel = "/" if sub in (".", "") else "/" + sub.replace(os.sep, "/")
        files, names = [], {}
        for n in filenames:
            if n.endswith((".viewer-tmp", "_exiftool_tmp")):  # left behind by a write that died: gone after an hour
                _sweep_temp(os.path.join(dirpath, n))
                continue
            names[_nfc(n)] = n  # a file of a kind the viewer does not read (.crw, .jxl, .flv…) is still there
            if n.startswith(".") or "." not in n or n.lower().endswith(".xmp"):
                continue
            try:
                folders.category(n.rsplit(".", 1)[-1].lower())
            except LibraryError:
                continue
            files.append(n)
        out[rel] = (names, files)
    out["__unreadable__"] = unreadable
    return out


def _same_time(a, b) -> bool:
    """The same moment, within a second (both in milliseconds)."""
    return bool(a and b) and abs(int(a) - int(b)) <= 1000


def _snapshot():
    """What the library knows: its folders on the server, the folders in them, and every visible file keyed by (root, folder, name)."""
    with libdb.reader() as con:
        roots = libdb.root_paths(con)
        albums = {(r[1], r[2]): r[0] for r in con.execute("SELECT id, root_id, path FROM pix_folders")}
        known = {}
        for iid, album, name, mdate, size, root, rel, uh in con.execute(
                "SELECT i.id, i.folder_id, i.name, i.file_time, i.file_size, a.root_id, a.path, i.fingerprint FROM pix_photos i "
                "JOIN pix_folders a ON a.id = i.folder_id WHERE i.status = 1"):
            known[(root, rel, name)] = (iid, mdate, size, album, uh)
    return roots, albums, known


def _discover(roots: dict, known: dict):
    """Walk every library folder and compare it with the snapshot. Returns (new files, modified, vanished, incomplete,
    respelled, seen): new files as (root id, folder, name, path), modified as (id, path), vanished as (id, album, name,
    path), incomplete as ids, respelled as (id, album, name in the row, name on disk), and seen as {root id: the folders
    on disk, NFC} for the library folders that were walked in full (the only ones a folder can be called gone in).
    A name is matched with its accents composed either way (NFC/NFD): a row whose file the folder spells the other
    way gets the folder's spelling (respelled), so its path is the file's, and that file is not added a second time;
    a row whose file another row already holds under the folder's spelling is a stale twin and counts as vanished. A row with no stamp (file_time NULL) is one the viewer wrote: registered and never completed (no
    hash either: incomplete), or a file it changed itself, a rotate, crop, repair or restore (its rows are read again,
    as a modified file's)."""
    new_files, modified, vanished, incomplete, respelled, seen = [], [], [], [], [], {}
    for root_id, root_dir in roots.items():
        rd = Path(root_dir)
        mine = {k: v for k, v in known.items() if k[0] == root_id}
        if not rd.is_dir() or (mine and not any(rd.iterdir())):
            progress["skipped"].append(f"{root_dir}: not there or empty (unmounted?); left alone")
            continue
        disk = _walk(rd)
        unreadable = disk.pop("__unreadable__")
        if unreadable:
            progress["skipped"].append(f"{root_dir}: {len(unreadable)} folder(s) could not be listed ({unreadable[0]}); nothing counted as gone there")
        gone = [] if unreadable else [k for k in mine if _nfc(k[2]) not in disk.get(_nfc(k[1]), (set(), []))[0]]
        if len(gone) > 20 and len(gone) > 0.3 * len(mine):
            progress["skipped"].append(f"{root_dir}: {len(gone)} of {len(mine)} photos would be removed; left alone (a disk not fully mounted?)")
            continue
        if not unreadable:
            seen[root_id] = {_nfc(rel) for rel in disk}
        # (id, album, name, path) as snapshotted: checked again before the row changes
        at = lambda rel, name: str(rd / rel.strip("/") / name) if rel != "/" else str(rd / name)  # noqa: E731
        gone_set, claimed = set(gone), set()
        for k in mine:
            if k in gone_set or k[1] not in disk:
                continue
            real = disk[k[1]][0].get(_nfc(k[2]))
            if real is None or real == k[2] or k[2] in disk[k[1]][0].values():
                continue  # its own spelling is there (or nothing to say about it)
            if (root_id, k[1], real) in mine or (root_id, k[1], real) in claimed:
                gone.append(k)  # a stale twin: the file is another row's
            else:
                respelled.append((mine[k][0], mine[k][3], k[2], real))
                claimed.add((root_id, k[1], real))
        vanished += [(mine[k][0], mine[k][3], k[2], at(k[1], k[2])) for k in gone]
        for rel, (_names, files) in disk.items():
            for name in files:
                path = at(rel, name)
                k = (root_id, rel, name)
                if k in claimed:
                    continue  # a known photo, under the spelling its row is about to get
                if k not in mine:
                    new_files.append((root_id, rel, name, path))
                    continue
                iid, mdate, size, _album, uh = mine[k]
                if mdate is None:
                    if uh:
                        modified.append((iid, path))
                    else:
                        incomplete.append(iid)
                    continue
                st = libdb.file_stamp(path)
                if st and (not _same_time(st[0], mdate) or st[1] != size):
                    modified.append((iid, path))
    return new_files, modified, vanished, incomplete, respelled, seen


def _add_folders(new_files: list, albums: dict) -> dict:
    """Album rows for the folders the new files are in (parents before children). Returns the ones made."""
    made = {}
    for root_id, rel, name, path in sorted(new_files):
        key = (root_id, rel)
        if key in albums or key in made:
            continue
        root_row = importer.root_folder(root_id)
        made[key] = root_row["id"] if rel == "/" else importer.ensure_folder(rel, root_row)
    albums.update(made)
    return made


def _add_files(new_files: list, albums: dict) -> list:
    """Register the new files, album by album, and read their metadata. Returns their ids."""
    added_ids = []
    by_album = {}
    for root_id, rel, name, path in new_files:
        by_album.setdefault(albums[(root_id, rel)], []).append(Path(path))
    for album_id, paths in by_album.items():
        staged = []
        for p in paths:
            try:
                staged.append(folders.staged_entry(p))
            except (LibraryError, OSError) as e:
                log.warning("scanner: skipped %s (%s)", p, e)
        if staged:
            regs = folders.register(album_id, staged)
            added_ids += [a["id"] for a in regs]
    if added_ids:
        complete(added_ids)
        history.record([{"photo_id": i, "action": "added", "summary": "Found by the file scanner"} for i in added_ids])
    return added_ids


def _reread_modified(modified: list):
    """Files changed on disk since the last pass: their rows are read again."""
    meta = read([p for _i, p in modified])
    with writes.write_transaction() as con:
        cats = dict(libdb.in_chunks(con, "SELECT id, category FROM pix_photos WHERE id IN ({ids})", [i for i, _p in modified]))
        for iid, path in modified:
            if not meta.get(path):  # unreadable right now: left as it is, tried again on the next pass
                log.warning("scanner: %s could not be read; its rows are left as they are", path)
                continue
            r = rows_for(path, meta[path], cats.get(iid, 1))
            write_rows(con, iid, r, None, full=False)
            st = libdb.file_stamp(path)
            con.execute("UPDATE pix_photos SET fingerprint = ?, file_size = ?, file_time = ? WHERE id = ?",
                        (fingerprint(path), st[1] if st else None, st[0] if st else None, iid))


def _respell(respelled: list) -> int:
    """Rows whose file the folder spells with its accents composed the other way get the folder's spelling, so the
    path built from the row is the file's (on Linux the two spellings are different files).
    A row changed meanwhile (moved, renamed, trashed) is left alone."""
    done = []
    with writes.write_transaction() as con:
        for iid, album, old, new in respelled:
            if con.execute("SELECT 1 FROM pix_photos WHERE folder_id = ? AND name = ?", (album, new)).fetchone():
                continue
            cur = con.execute("UPDATE pix_photos SET name = ? WHERE id = ? AND folder_id = ? AND name = ? AND status = 1", (new, iid, album, old))
            if cur.rowcount:
                done.append((iid, old, new))
    history.record([{"photo_id": i, "action": "renamed", "summary": "File name spelled as on disk (the accents were written another way)",
                     "details": {"from": o, "to": n}} for i, o, n in done])
    return len(done)


def _remove_vanished(vanished: list) -> list:
    """Files no longer on disk: status 3, no album. The walk took a while: a photo moved, renamed or trashed meanwhile (its row changed) or whose
    file is back is left alone; only a row still as snapshotted, with nothing on disk, is marked."""
    still = []
    with writes.write_transaction() as con:
        for iid, album, name, path in vanished:
            row = con.execute("SELECT folder_id, name FROM pix_photos WHERE id = ? AND status = 1", (iid,)).fetchone()
            if not row or row[0] != album or row[1] != name or os.path.exists(path):
                continue
            con.execute("UPDATE pix_photos SET status = 3, folder_id = NULL WHERE id = ?", (iid,))
            still.append((iid, path))
    history.record([{"photo_id": i, "action": "deleted", "summary": "No longer on disk (found by the file scanner)", "path": p, "details": {"path": p}} for i, p in still])
    return still


def _drop_gone_folders(roots: dict, albums: dict, seen: dict) -> int:
    """Folders whose directory is no longer on disk and that hold nothing: their rows go, the deepest first, so a folder
    removed or renamed outside ioPix does not stay behind as an empty one. Only under a library folder that was walked
    in full. A folder with a photo's row in it, or with a folder under it that stays, is left alone; so is one whose
    row changed, or whose directory is back, since the walk."""
    gone = sorted(((root_id, rel, fid) for (root_id, rel), fid in albums.items()
                   if rel != "/" and root_id in seen and _nfc(rel) not in seen[root_id]), key=lambda g: -g[1].count("/"))
    if not gone:
        return 0
    dropped = 0
    with writes.write_transaction() as con:
        for root_id, rel, fid in gone:
            row = con.execute("SELECT root_id, path FROM pix_folders WHERE id = ?", (fid,)).fetchone()
            at = str(Path(roots[root_id]) / rel.strip("/"))
            if not row or (row[0], row[1]) != (root_id, rel) or any(os.path.isdir(unicodedata.normalize(form, at)) for form in ("NFC", "NFD")):
                continue
            if con.execute("SELECT 1 FROM pix_photos WHERE folder_id = ? LIMIT 1", (fid,)).fetchone() \
                    or con.execute("SELECT 1 FROM pix_folders WHERE root_id = ? AND LEFT(path, ?) = ? LIMIT 1", (root_id, len(rel) + 1, rel + "/")).fetchone():
                continue
            con.execute("DELETE FROM pix_folders WHERE id = ?", (fid,))
            dropped += 1
    return dropped


def _pass() -> bool:
    """One pass over the folders of the current library: snapshot the database, walk the disk, then add, reread and
    remove; what it did is added to progress. True when anything changed."""
    roots, albums, known = _snapshot()
    new_files, modified, vanished, incomplete, respelled, seen = _discover(roots, known)
    if respelled:
        progress["respelled"] += _respell(respelled)
    made = _add_folders(new_files, albums)
    added_ids = _add_files(new_files, albums)
    progress["added"] += len(added_ids)
    if modified:
        _reread_modified(modified)
        progress["modified"] += len(modified)
    removed = len(_remove_vanished(vanished)) if vanished else 0
    progress["removed"] += removed
    dropped = _drop_gone_folders(roots, albums, seen)
    progress["folders"] += len(made) - dropped
    if incomplete:  # registered by the viewer, and the completion then failed (a file that could not be read)
        progress["added"] += complete(incomplete)["completed"]
    return bool(added_ids or modified or removed or made or respelled or dropped)


def scan() -> dict:
    """One pass over the folders of every library, the family's first and then each person's own, each with that
    library as the current one (what is found in a person's folder is theirs: its photos, and the tags first met
    there). Returns the summary (also kept in progress); `libraries` lists the ones something changed in."""
    if not _lock.acquire(blocking=False):
        raise LibraryError("A scan is already running")
    progress.start(added=0, modified=0, removed=0, respelled=0, folders=0, skipped=[], libraries=[])
    try:
        with libdb.reader() as con:
            everyone = sorted({r[0] for r in con.execute("SELECT DISTINCT owner_id FROM pix_roots")} | {libraries.FAMILY})
            before = con.execute("SELECT count(*) FROM pix_folders").fetchone()[0]
        for library in everyone:
            with libraries.use(library):
                if _pass():
                    progress["libraries"].append(library)
        progress["folders"] += before  # the folders there are now: those before, those made, less those gone from disk
        if progress["libraries"]:
            log.info("scanner: %d added, %d modified, %d removed, %d respelled, %d folders", progress["added"], progress["modified"], progress["removed"], progress["respelled"], progress["folders"])
    except Exception as e:
        progress.fail(f"{type(e).__name__}: {str(e)[:200]}")
        log.warning("scanner: the scan stopped: %s", e, exc_info=True)
    finally:
        progress.finish()
        progress["last"] = {k: progress.get(k) for k in ("finished", "added", "modified", "removed", "respelled", "folders", "skipped", "error")}
        _lock.release()
    return dict(progress)


def run_soon():
    """Have a scan start now instead of at the next interval."""
    _wake.set()
    if _job["job"] is not None:
        _job["job"].soon()


_job = {"job": None, "last": 0.0}   # the copy's job while the app runs, and when the last pass began


def start(after_change):
    """The scanner as one of the copy's jobs (iosuite_shared.jobs): a pass every interval() minutes, or when asked. A heavy job: it waits for the copy's other heavy work (a backup) and that waits for it.
    SCANNER_LOOP=0 (the test suite) leaves it out: passes then run only when scan() is called. Returns the job."""
    from iosuite_shared import chores
    if not config.SCANNER_LOOP:
        return None
    _job["last"] = time.time()

    def look() -> str:
        """The job's look, every minute: is a pass due, or asked for?"""
        asked = _wake.is_set()
        _wake.clear()
        if not asked and time.time() - _job["last"] < interval() * 60:
            return ""
        _job["last"] = time.time()
        try:
            s = scan()
        except LibraryError as e:  # a pass that could not start (one is running already) is tried again next time
            log.warning("scanner: pass skipped: %s", e)
            return ""
        if s.get("added") or s.get("modified") or s.get("removed") or s.get("respelled"):
            for library in s.get("libraries") or [libraries.FAMILY]:  # each library that changed brings its own index up to date
                with libraries.use(library):
                    after_change()
            return f"{s.get('added') or 0} added, {s.get('modified') or 0} changed, {s.get('removed') or 0} removed" + (f", {s['respelled']} respelled" if s.get("respelled") else "")
        return ""
    _job["job"] = chores.start(look, every_s=60, first_s=30, name="file scanner", app=config.APP, heavy=True, quiet=True,
                               title="Look in the photo folders for what was added, changed or removed")
    return _job["job"]
