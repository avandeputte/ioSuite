"""Lossless rotate, flip and crop.

Rotate and flip
  JPEG, with jpegtran at hand: the file's pixels are transformed in the compressed domain (nothing is
  decoded or re-encoded, so nothing is lost), first to upright when an orientation flag was set, then as
  asked; the orientation flag becomes normal. Edge blocks that cannot be transformed exactly are kept
  rather than trimmed (jpegtran without -perfect).
  Anything else (PNG, TIFF, WebP, HEIC, RAW..., or no jpegtran): the orientation flag changes, in the
  library, in the sidecar and, when the file is one the viewer writes into, in the file, under the pixel
  guard. The picture itself is never re-encoded.
Crop
  JPEG: jpegtran -crop after the pixels were made upright. The crop's origin snaps to the JPEG block grid
  (8 or 16 pixels), so the result can be a few pixels larger than asked; the right and bottom edges are kept.
  PNG, TIFF and WebP: Pillow (PNG and TIFF without loss, WebP at quality 95), metadata copied back from the
  original. HEIC/HEIF (Apple's format): decoded and re-encoded at quality 92, as Apple Photos does on export,
  since HEVC cannot be cut without re-encoding; the change log says "re-encoded". RAW and the rest are refused.
Every edit: the true original is kept once in file-backups and a copy of the file as it was just before
this edit is kept beside it (Undo puts it back); the library's rows change (width, height, orientation, the
file's size and its new fingerprint, with the stamp cleared so the file scanner reads the file's rows again on
its next pass); faces turn, flip or shift with the picture (their boxes in the library and the sidecar's
mwg-rs and MP regions), the sidecar's orientation follows, the viewer's cached thumbnails
of the photo are dropped, and the change log has an entry with Undo.
"""
import logging
import os
import shutil
import subprocess
import time

from PIL import Image, ImageOps

from iopix import config, thumbs
from iopix.library import db as libdb, writes
from iopix.photos import edits, history
from iopix.faces import facemgr
from iopix.data import appdb
from iopix.library.db import LibraryError
from iopix.photos.pixelguard import Guard
from iosuite_shared.errors import Invalid

log = logging.getLogger("iopix.photos.lossless")

OPS = {"right": "Rotated right", "left": "Rotated left", "180": "Turned upside down", "fliph": "Flipped horizontally", "flipv": "Flipped vertically"}
_JT_OP = {"right": ["-rotate", "90"], "left": ["-rotate", "270"], "180": ["-rotate", "180"], "fliph": ["-flip", "horizontal"], "flipv": ["-flip", "vertical"]}
# the jpegtran transform that makes a file with this Exif orientation upright
_JT_UPRIGHT = {2: ["-flip", "horizontal"], 3: ["-rotate", "180"], 4: ["-flip", "vertical"], 5: ["-transpose"], 6: ["-rotate", "90"], 7: ["-transverse"], 8: ["-rotate", "270"]}
_T = Image.Transpose
_PIL_UPRIGHT = {2: _T.FLIP_LEFT_RIGHT, 3: _T.ROTATE_180, 4: _T.FLIP_TOP_BOTTOM, 5: _T.TRANSPOSE, 6: _T.ROTATE_270, 7: _T.TRANSVERSE, 8: _T.ROTATE_90}
_PIL_OP = {"right": _T.ROTATE_270, "left": _T.ROTATE_90, "180": _T.ROTATE_180, "fliph": _T.FLIP_LEFT_RIGHT, "flipv": _T.FLIP_TOP_BOTTOM}
JPEG_EXT = {".jpg", ".jpeg", ".jpe"}
PIL_CROP_EXT = {".png", ".tif", ".tiff", ".webp"}
HEIF_EXT = {".heic", ".heif"}
LOSSY_EXT = {".webp", *HEIF_EXT}  # re-encoded on crop
MIN_CROP = 16


def jpegtran():
    """The jpegtran binary (libjpeg-turbo), or None: then JPEGs are turned by their orientation flag only."""
    for c in (shutil.which("jpegtran"), "/opt/local/bin/jpegtran", "/opt/homebrew/bin/jpegtran", "/usr/local/bin/jpegtran", "/usr/bin/jpegtran"):
        if c and os.access(c, os.X_OK):
            return c
    return None


def available() -> bool:
    return edits.available()


def _heif() -> bool:
    import importlib.util
    return importlib.util.find_spec("pillow_heif") is not None


def capabilities() -> dict:
    return {"jpegtran": bool(jpegtran()), "crop": sorted(JPEG_EXT if jpegtran() else set()) + sorted(PIL_CROP_EXT) + (sorted(HEIF_EXT) if _heif() else []),
            "reencoded": sorted(LOSSY_EXT)}


# ---- geometry
def compose(orientation: int, op: str) -> int:
    """The Exif orientation that shows a file (stored with `orientation`) the way `op` turns its upright view."""
    base = Image.new("L", (5, 3))
    base.putdata(list(range(15)))
    o = orientation if orientation in _PIL_UPRIGHT else 1
    up = base.transpose(_PIL_UPRIGHT[o]) if o != 1 else base
    want = up.transpose(_PIL_OP[op])
    want = (want.size, want.tobytes())
    for code in range(1, 9):
        cand = base.transpose(_PIL_UPRIGHT[code]) if code != 1 else base
        if (cand.size, cand.tobytes()) == want:
            return code
    raise Invalid("orientation")


def turn_rect(r, op: str, W: int, H: int):
    """An upright rectangle after the upright picture (W x H) is turned or flipped by op."""
    x, y, w, h = r
    if op == "right":
        return (H - y - h, x, h, w)
    if op == "left":
        return (y, W - x - w, h, w)
    if op == "180":
        return (W - x - w, H - y - h, w, h)
    if op == "fliph":
        return (W - x - w, y, w, h)
    if op == "flipv":
        return (x, H - y - h, w, h)
    raise Invalid(op)


def crop_rect(r, box):
    """An upright rectangle after the crop to box (x, y, w, h): shifted and trimmed; None when (nearly) nothing is left."""
    x, y, w, h = r
    cx, cy, cw, ch = box
    nx, ny = max(0, x - cx), max(0, y - cy)
    nw, nh = min(x + w - cx, cw) - nx, min(y + h - cy, ch) - ny
    if nw < 8 or nh < 8:
        return None
    return (nx, ny, nw, nh)


def upright_size(w: int, h: int, orientation: int):
    return (h, w) if orientation in (5, 6, 7, 8) else (w, h)


# ---- the photo in the library
def photo(pid: int) -> dict:
    with libdb.reader() as con:
        row = con.execute(
            "SELECT i.id, i.name, i.category, i.file_size, a.root_id, a.path, i.width, i.height, i.orientation "
            "FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id WHERE i.id = ? AND i.status = 1", (int(pid),)).fetchone()
        if not row:
            raise LibraryError("That photo is not in the library")
        roots = libdb.root_paths(con)
        if row[4] not in roots:
            raise LibraryError("The library folder that photo is under is not on this server")
        path = roots[row[4]] + row[5].rstrip("/") + "/" + row[1]
        regions = [tuple(r) for r in con.execute("SELECT id, person_id, x, y, w, h, state FROM pix_faces WHERE photo_id = ?", (int(pid),))]
    return {"id": row[0], "name": row[1], "category": row[2], "size": row[3], "path": path, "w": row[6] or 0, "h": row[7] or 0,
            "orientation": row[8] or 1, "ext": os.path.splitext(row[1])[1].lower(), "regions": regions}


def check(p: dict):
    if p["category"] != 1:
        raise LibraryError("Only photos can be edited this way")
    if not os.path.isfile(p["path"]):
        raise FileNotFoundError(f"The file is not there: {p['path']}")
    if not os.access(p["path"], os.W_OK):
        raise LibraryError("The file is read-only")
    if not p["w"] or not p["h"]:
        with Image.open(p["path"]) as im:
            p["w"], p["h"] = im.size


def copy_before(path: str) -> str:
    """The file as it is now, kept for Undo (and the true original, kept once)."""
    edits.backup_original(path)
    base = edits.file_backup_path(path)
    dst = base.with_name(base.name + f".before-{int(time.time())}-{os.getpid() % 1000}")
    size = os.stat(path).st_size
    if shutil.disk_usage(str(config.DATA_DIR)).free < size + edits.MIN_FREE_BYTES:
        raise OSError(f"Not enough free disk space to keep a copy of {os.path.basename(path)} before editing it")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dst)
    return str(dst)


_JT_WARNINGS = ("Premature end of JPEG file", "Corrupt JPEG data")


def _jt(jt: str, args: list, src: str, dst: str):
    """jpegtran. A damaged source (data cut off, or a damaged byte) only makes it warn (exit status 2): the output is
    still written, with the missing part grey, which is what cropping a damaged photo needs. Anything else fails."""
    res = subprocess.run([jt, *args, "-copy", "all", "-outfile", dst, src], capture_output=True, text=True, timeout=600)
    msg = (res.stderr or res.stdout or "").strip()
    if res.returncode == 0:
        return
    lines = [ln for ln in msg.splitlines() if ln.strip()]
    if res.returncode == 2 and lines and all(ln.startswith(_JT_WARNINGS) for ln in lines) and os.path.isfile(dst) and os.path.getsize(dst) > 0:
        log.info("jpegtran: %s (damaged source, output kept): %s", os.path.basename(src), "; ".join(lines)[:200])
        return
    raise LibraryError(f"jpegtran failed: {msg[:300]}")


def _tmp(path: str, n: int) -> str:
    return os.path.join(os.path.dirname(path), f".iopix-{n}-{os.path.basename(path)}")


def _file_orientation(path: str, orientation: int, w: int = None, h: int = None, only_existing: bool = False):
    """The orientation (and, after a pixel change, the Exif size, without the stale embedded thumbnail) in the file."""
    args = [*edits.exiftool_cmd(), "-q", "-m", "-overwrite_original", "-charset", "filename=utf8"]
    if only_existing:
        args.append("-wm")
        args.append("w")
    args.append(f"-Orientation#={orientation}")
    if w:
        args += ["-IFD1:all=", f"-ExifImageWidth={w}", f"-ExifImageHeight={h}"]
    res = subprocess.run([*args, path], capture_output=True, text=True, timeout=300)
    if res.returncode != 0:
        log.warning("orientation not written into %s: %s", path, (res.stderr or "").strip()[:200])
    # an XMP orientation already in the file must not contradict the Exif one
    subprocess.run([*edits.exiftool_cmd(), "-q", "-m", "-overwrite_original", "-wm", "w", "-charset", "filename=utf8", f"-XMP-tiff:Orientation#={orientation}", path],
                   capture_output=True, text=True, timeout=300)


def _sidecar(path: str, orientation: int):
    side = edits.prepare(path)
    res = subprocess.run([*edits.exiftool_cmd(), "-q", "-m", "-overwrite_original", "-charset", "filename=utf8", f"-XMP-tiff:Orientation#={orientation}", side],
                         capture_output=True, text=True, timeout=300)
    if res.returncode != 0:
        log.warning("orientation not written into %s: %s", side, (res.stderr or "").strip()[:200])


def _moved(regions: list, fn) -> tuple:
    """(kept [(face id, old box, new box)], dropped [face rows]) with every face's box (id, person, x, y, w, h, state)
    mapped by fn; None from fn: the face is cut away."""
    kept, dropped = [], []
    for r in regions:
        old = tuple(r[2:6])
        new = fn(old)
        if new is None:
            dropped.append(r)
        elif tuple(new) != old:
            kept.append((r[0], old, tuple(int(v) for v in new)))
    return kept, dropped


def _as_saved(regions: list) -> list:
    """The faces as a change-log entry keeps them for Undo: [person, x, y, w, h, state]."""
    return [list(r[1:]) for r in regions]


INVERSE = {"right": "left", "left": "right", "180": "180", "fliph": "fliph", "flipv": "flipv"}


def _write_db(pid: int, w: int, h: int, orientation: int, size: int, kept: list, dropped: list,
              add_regions: list = (), con=None):
    """The photo's rows after a pixel change: in its own guarded transaction, or inside a batch's (con given)."""
    if con is not None:
        _write_rows(con, pid, w, h, orientation, size, kept, dropped, add_regions)
        return
    with writes.write_transaction() as con:
        _write_rows(con, pid, w, h, orientation, size, kept, dropped, add_regions)


def _write_rows(con, pid, w, h, orientation, size, kept, dropped, add_regions):
    con.execute("UPDATE pix_photos SET width = ?, height = ?, orientation = ?, file_size = ?, file_time = NULL WHERE id = ?", (w, h, orientation, size, pid))
    for fid, _old, new in kept:
        con.execute("UPDATE pix_faces SET x = ?, y = ?, w = ?, h = ? WHERE id = ?", (*new, fid))
    for r in dropped:
        con.execute("DELETE FROM pix_faces WHERE id = ?", (r[0],))
    for person, x, y, fw, fh, state in add_regions:
        if not con.execute("SELECT 1 FROM pix_faces WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ?", (pid, x, y, fw, fh)).fetchone():
            con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,?)", (pid, person, x, y, fw, fh, state))
    # the names someone said no to follow their faces (all read first: one face's new box can be another's old one)
    said_no = con.execute("SELECT x, y, w, h, tag_id FROM pix_face_rejections WHERE photo_id = ?", (pid,)).fetchall()
    if said_no:
        to, gone = {old: new for _fid, old, new in kept}, {tuple(r[2:6]) for r in dropped}
        con.execute("DELETE FROM pix_face_rejections WHERE photo_id = ?", (pid,))
        con.executemany("INSERT OR IGNORE INTO pix_face_rejections (photo_id, x, y, w, h, tag_id) VALUES (?,?,?,?,?,?)",
                        [(pid, *to.get(tuple(r[:4]), tuple(r[:4])), r[4]) for r in said_no if tuple(r[:4]) not in gone])


def forget_checksum(pid: int):
    try:
        with appdb.writer() as con:
            con.execute("DELETE FROM pix_image_data_checksums WHERE photo_id = ?", (int(pid),))
    except Exception:
        pass


def _finish(p: dict, orientation: int, summary: str, before: dict, copy: str, w: int, h: int, action_detail: dict):
    _sidecar(p["path"], orientation)
    facemgr.write_regions_many([p["id"]])
    writes.file_rewritten(p["id"], p["path"])
    thumbs.forget(p["id"])
    forget_checksum(p["id"])
    history.record([{"photo_id": p["id"], "action": "lossless", "summary": summary, "path": p["path"], "file_copy": copy,
                     "details": action_detail, "undo": {"lossless": {**before, "file_copy": copy}}}])
    return {"id": p["id"], "w": w, "h": h, "orientation": orientation, "upright": list(upright_size(w, h, orientation))}


# ---- rotate and flip
def transform_one(pid: int, op: str) -> dict:
    if op not in OPS:
        raise LibraryError("Unknown transform")
    p = photo(pid)
    check(p)
    W, H = upright_size(p["w"], p["h"], p["orientation"])
    before = {"width": p["w"], "height": p["h"], "orientation": p["orientation"], "file_size": p["size"], "regions": _as_saved(p["regions"])}
    copy = copy_before(p["path"])
    kept, dropped = _moved(p["regions"], lambda r: turn_rect(r, op, W, H))
    jt = jpegtran()
    if p["ext"] in JPEG_EXT and jt:
        src, t1, t2 = p["path"], _tmp(p["path"], 1), _tmp(p["path"], 2)
        try:
            if p["orientation"] in _JT_UPRIGHT:
                _jt(jt, _JT_UPRIGHT[p["orientation"]], src, t1)
                src = t1
            _jt(jt, _JT_OP[op], src, t2)
            os.replace(t2, p["path"])
        finally:
            for t in (t1, t2):
                if os.path.exists(t):
                    os.unlink(t)
        with Image.open(p["path"]) as im:
            w, h = im.size
        orientation = 1
        _file_orientation(p["path"], 1, w, h)
        how = "pixels transformed losslessly"
    else:
        w, h = p["w"], p["h"]
        orientation = compose(p["orientation"], op)
        if edits.can_write_file(p["path"]):
            with Guard([p["path"]]) as g:
                _file_orientation(p["path"], orientation)
                if g.verify():
                    raise LibraryError("The orientation could not be written into the file without changing its image data; nothing was changed")
        how = "orientation flag"
    size = os.stat(p["path"]).st_size
    try:
        _write_db(p["id"], w, h, orientation, size, kept, dropped)
    except BaseException:  # the database refused: the file goes back as it was
        shutil.copy2(copy, p["path"])
        raise
    return _finish(p, orientation, f"{OPS[op]} ({how})", before, copy, w, h, {"lossless": op, "how": how})


def transform(ids: list, op: str) -> dict:
    done, failed = [], []
    for pid in ids:
        try:
            done.append(transform_one(int(pid), op))
        except (LibraryError, OSError, ValueError, subprocess.SubprocessError) as e:
            failed.append({"id": pid, "error": str(e)})
    return {"done": done, "failed": failed}


# ---- crop
def crop(pid: int, rect: list, reencode_damaged: bool = False, con=None, after: list = None) -> dict:
    """Crop a photo to the upright rectangle rect. JPEGs through jpegtran, without re-encoding. With reencode_damaged,
    a damaged JPEG whose structure jpegtran refuses is decoded as far as it goes and saved again at the quality it had
    (only for keeping the intact part of a damaged photo). con and after: a batch's transaction (writes.batch) to write the
    rows in, and its list for the work that needs them committed (the sidecar, the log entry)."""
    p = photo(pid)
    check(p)
    W, H = upright_size(p["w"], p["h"], p["orientation"])
    try:
        x, y, w, h = [int(round(float(v))) for v in rect]
    except (TypeError, ValueError):
        raise LibraryError("The crop rectangle is not valid")
    x, y = max(0, x), max(0, y)
    w, h = min(w, W - x), min(h, H - y)
    if w < MIN_CROP or h < MIN_CROP:
        raise LibraryError(f"The crop must keep at least {MIN_CROP} x {MIN_CROP} pixels")
    if (x, y, w, h) == (0, 0, W, H):
        raise LibraryError("That crop keeps the whole photo")
    jt = jpegtran()
    if p["ext"] in JPEG_EXT and not jt:
        raise LibraryError("Cropping a JPEG without loss needs jpegtran (libjpeg-turbo) on the server")
    if p["ext"] in HEIF_EXT and not _heif():
        raise LibraryError("Cropping HEIC needs the pillow-heif package on the server")
    if p["ext"] not in JPEG_EXT and p["ext"] not in PIL_CROP_EXT and p["ext"] not in HEIF_EXT:
        raise LibraryError("Cropping here works for JPEG, PNG, TIFF, WebP and HEIC files")
    before = {"width": p["w"], "height": p["h"], "orientation": p["orientation"], "file_size": p["size"], "regions": _as_saved(p["regions"])}
    copy = copy_before(p["path"])
    lossless_jpeg = p["ext"] in JPEG_EXT
    if lossless_jpeg:
        src, t1, t2 = p["path"], _tmp(p["path"], 1), _tmp(p["path"], 2)
        try:
            if p["orientation"] in _JT_UPRIGHT:
                _jt(jt, _JT_UPRIGHT[p["orientation"]], src, t1)
                src = t1
            _jt(jt, ["-crop", f"{w}x{h}+{x}+{y}"], src, t2)
            os.replace(t2, p["path"])
        except LibraryError:
            if not reencode_damaged:
                raise
            lossless_jpeg = False  # the file itself is untouched so far: the re-encoding branch below takes over
        finally:
            for t in (t1, t2):
                if os.path.exists(t):
                    os.unlink(t)
    if lossless_jpeg:
        with Image.open(p["path"]) as im:
            nw, nh = im.size
        # jpegtran keeps the right and bottom edges and moves the origin down to the block grid
        box = (x + w - nw, y + h - nh, nw, nh)
        _file_orientation(p["path"], 1, nw, nh)
    else:
        t2 = _tmp(p["path"], 2)
        try:
            with Image.open(p["path"]) as im:
                fmt = im.format
                up = ImageOps.exif_transpose(im) if p["orientation"] != 1 else im
                if up.size != (W, H):  # turned here by its flag only (a HEIC: the sidecar and the database), not in the file
                    raise LibraryError("This photo was turned without changing its file, so it cannot be cropped here as it is: "
                                    "undo the turn first, or crop it in another app")
                out = up.crop((x, y, x + w, y + h))
                kw = {"icc_profile": im.info.get("icc_profile")} if im.info.get("icc_profile") else {}
                if fmt == "WEBP":
                    kw["quality"] = 95
                if fmt == "JPEG":  # a damaged JPEG jpegtran refused: saved again with its own quantisation tables
                    from PIL import JpegImagePlugin
                    qt, sub = getattr(im, "quantization", None), JpegImagePlugin.get_sampling(im)
                    kw.update(qtables=qt, **({"subsampling": sub} if sub >= 0 else {})) if qt else kw.update(quality=95)
                    out = out.convert("RGB") if out.mode not in ("RGB", "L") else out
                if p["ext"] in HEIF_EXT:
                    fmt, kw = "HEIF", {"quality": 92}  # HEVC: decoded and encoded again, as Apple Photos does on export
                    out.info["icc_profile"] = im.info.get("icc_profile")
                out.save(t2, format=fmt, **kw)
            os.replace(t2, p["path"])
        finally:
            if os.path.exists(t2):
                os.unlink(t2)
        nw, nh = w, h
        box = (x, y, w, h)
        # Pillow keeps no metadata: it comes back from the copy, with the new orientation and size
        res = subprocess.run([*edits.exiftool_cmd(), "-q", "-m", "-overwrite_original", "-charset", "filename=utf8", "-tagsfromfile", copy, "-all:all", "-xmp:all",
                              "-Orientation#=1", "-IFD1:all=", f"-ExifImageWidth={nw}", f"-ExifImageHeight={nh}", p["path"]], capture_output=True, text=True, timeout=300)
        if res.returncode != 0:  # the cropped file would have lost its dates, position and the rest: put the original back
            shutil.copy2(copy, p["path"])
            raise LibraryError("The metadata could not be copied into the cropped file; the photo is as it was")
    kept, dropped = _moved(p["regions"], lambda r: crop_rect(r, box))
    size = os.stat(p["path"]).st_size
    try:
        _write_db(p["id"], nw, nh, 1, size, kept, dropped, con=con)
    except BaseException:  # the database refused: the file goes back as it was
        shutil.copy2(copy, p["path"])
        raise
    how = "lossless" if lossless_jpeg or p["ext"] in (".png", ".tif", ".tiff") else "re-encoded"
    detail = {"lossless": "crop", "box": list(box), "faces_dropped": len(dropped), "how": how}
    if after is not None:  # inside a batch: the sidecar and the log entry wait for the commit
        after.append(lambda: _finish(p, 1, f"Cropped to {nw} x {nh} ({how})", before, copy, nw, nh, detail))
        if hasattr(after, "revert"):  # and a refused commit puts the file back as it was
            after.revert.append(lambda: shutil.copy2(copy, p["path"]))
        return {"id": p["id"], **detail}
    r = _finish(p, 1, f"Cropped to {nw} x {nh} ({how})", before, copy, nw, nh, detail)
    r["box"] = list(box)
    r["faces_dropped"] = len(dropped)
    r["how"] = how
    return r


# ---- undo
def undo(entry: dict) -> dict:
    """The file, the library's rows and the regions as they were before this edit."""
    u = (entry.get("undo") or {}).get("lossless")
    if not u:
        raise Invalid("This change has nothing to undo")
    copy = entry.get("file_copy") if entry.get("file_copy") and os.path.isfile(entry["file_copy"]) else u.get("file_copy")
    if not copy or not os.path.isfile(copy):
        raise FileNotFoundError("The copy of the file from before this edit is gone")
    p = photo(entry["photo"])
    check(p)
    # the face boxes as they are now, turned back: face changes made since the edit (a face named, removed...) stay,
    # instead of the boxes saved at the time coming back over them
    d = entry.get("details") or {}
    op = d.get("lossless")
    W, H = upright_size(p["w"], p["h"], p["orientation"])
    restore = []
    if op in INVERSE:
        kept, dropped = _moved(p["regions"], lambda r: turn_rect(r, INVERSE[op], W, H))
    elif op == "crop" and d.get("box"):
        cx, cy, bw, bh = d["box"][:4]
        before = {tuple(r[1:5]): crop_rect(tuple(r[1:5]), (cx, cy, bw, bh)) for r in u.get("regions") or []}
        # a face the crop trimmed comes back whole, when its box is still the one the crop left it
        whole = {now: was for was, now in before.items() if now is not None}
        kept, dropped = _moved(p["regions"], lambda r: whole.get(tuple(r)) or (r[0] + cx, r[1] + cy, r[2], r[3]))
        # and the faces the crop cut away, as they were (they cannot have changed since)
        restore = [tuple(r) for r in u.get("regions") or [] if before[tuple(r[1:5])] is None]
    else:
        raise Invalid("This change has nothing to undo")
    shutil.copy2(copy, p["path"])
    size = os.stat(p["path"]).st_size
    _write_db(p["id"], u["width"], u["height"], u["orientation"], size, kept, dropped, add_regions=restore)
    _sidecar(p["path"], u["orientation"])
    facemgr.write_regions_many([p["id"]])
    writes.file_rewritten(p["id"], p["path"])
    thumbs.forget(p["id"])
    forget_checksum(p["id"])
    history.record([{"photo_id": p["id"], "action": "restore", "summary": f"Change #{entry['id']} undone: the file is as it was before", "path": p["path"],
                     "details": {"undid": entry["id"]}}])
    return {"undone": 1, "id": p["id"]}
