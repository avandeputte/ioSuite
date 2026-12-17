"""Adjusted copies saved as versions: the original stays as it is, the adjusted picture is a new photo linked to it.

adjust(photo, params) renders the photo (upright) with the adjustments, saves it as <name>_v<n>.jpg in the same folder
(JPEG at quality 95, its colour profile kept), copies the original's metadata into it (exiftool) and its sidecar beside
it, and registers it in the library with the original's attributes (rating, keywords, captions, position,
copyright; face regions too unless the picture was straightened). The two are linked by an ImageRelations row
(the version derived from the original). The original file and its rows are not changed.

params: exposure (EV, -2..2), contrast and saturation (-100..100 %), warmth (-100..100), angle (degrees, -15..15,
cropped to the largest upright rectangle), autolevel (bool).
"""
import math
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

from iopix.library import db as libdb, writes
from iopix.photos import edits, folders, history, scanner
from iopix.data import index
from iopix import thumbs
from iopix.library.db import LibraryError
from iopix.faces import facemgr

DERIVED_FROM = 1  # ImageRelations.type: the subject is a version of the object
HEIC = thumbs.pillow_heif is not None


def _clamp(v, lo, hi):
    try:
        return max(lo, min(hi, float(v or 0)))
    except (TypeError, ValueError):
        return 0.0


def clean(params: dict) -> dict:
    return {"exposure": _clamp(params.get("exposure"), -2, 2), "contrast": _clamp(params.get("contrast"), -100, 100),
            "saturation": _clamp(params.get("saturation"), -100, 100), "warmth": _clamp(params.get("warmth"), -100, 100),
            "angle": _clamp(params.get("angle"), -15, 15), "autolevel": bool(params.get("autolevel"))}


def _inner(w, h, angle):
    """The largest axis-aligned rectangle inside a w x h picture turned by angle degrees (centered)."""
    a = math.radians(abs(angle))
    if a == 0:
        return w, h
    sin, cos = math.sin(a), math.cos(a)
    long_, short = max(w, h), min(w, h)
    if short <= 2 * sin * cos * long_ or abs(sin - cos) < 1e-10:
        x = 0.5 * short
        wr, hr = (x / sin, x / cos) if w >= h else (x / cos, x / sin)
    else:
        cos2 = cos * cos - sin * sin
        wr, hr = (w * cos - h * sin) / cos2, (h * cos - w * sin) / cos2
    return int(wr), int(hr)


def render(path: str, p: dict) -> Image.Image:
    with Image.open(path) as im:
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im).convert("RGB")
    if p["autolevel"]:
        im = ImageOps.autocontrast(im, cutoff=0.5, preserve_tone=True)
    if p["exposure"]:
        im = ImageEnhance.Brightness(im).enhance(2 ** p["exposure"])
    if p["contrast"]:
        im = ImageEnhance.Contrast(im).enhance(1 + p["contrast"] / 100)
    if p["saturation"]:
        im = ImageEnhance.Color(im).enhance(1 + p["saturation"] / 100)
    if p["warmth"]:
        k = p["warmth"] / 400  # +100: reds up 25 %, blues down 25 %
        r, g, b = im.split()
        r = r.point(lambda v: min(255, int(v * (1 + k))))
        b = b.point(lambda v: max(0, min(255, int(v * (1 - k)))))
        im = Image.merge("RGB", (r, g, b))
    if p["angle"]:
        w, h = im.size
        im = im.rotate(-p["angle"], resample=Image.Resampling.BICUBIC, expand=False)
        cw, ch = _inner(w, h, p["angle"])
        left, top = (w - cw) // 2, (h - ch) // 2
        im = im.crop((left, top, left + cw, top + ch))
    im.info["icc_profile"] = icc
    return im


def _version_name(directory: str, name: str) -> str:
    base = os.path.splitext(name)[0]
    n = 1
    while os.path.exists(os.path.join(directory, f"{base}_v{n}.jpg")):
        n += 1
    return f"{base}_v{n}.jpg"


def adjust(pid: int, params: dict) -> dict:
    p = clean(params)
    if not any(p[k] for k in ("exposure", "contrast", "saturation", "warmth", "angle")) and not p["autolevel"]:
        raise LibraryError("Nothing to adjust")
    con = index.open_index()
    try:
        row = con.execute("SELECT id, path, name, album_id, video FROM photos WHERE id = ?", (int(pid),)).fetchone()
    finally:
        con.close()
    if not row:
        raise LibraryError("That photo is not in the library")
    if row[4]:
        raise LibraryError("Videos cannot be adjusted here")
    src, name, album = row[1], row[2], row[3]
    if os.path.splitext(name)[1].lower() in (".heic", ".heif") and not HEIC:
        raise LibraryError("Reading HEIC needs the pillow-heif package on the server")
    directory = os.path.dirname(src)
    new_name = _version_name(directory, name)
    dst = os.path.join(directory, new_name)
    im = render(src, p)
    tmp = os.path.join(directory, ".iopix-" + new_name)
    try:
        im.save(tmp, "JPEG", quality=95, icc_profile=im.info.get("icc_profile"), optimize=True)
        subprocess.run([*edits.exiftool_cmd(), "-q", "-m", "-overwrite_original", "-charset", "filename=utf8", "-tagsfromfile", src, "-all:all", "-xmp:all",
                        "-unsafe", "-Orientation#=1", "-IFD1:all=", "-ThumbnailImage=", "-PreviewImage=", f"-ExifImageWidth={im.size[0]}", f"-ExifImageHeight={im.size[1]}",
                        "-XMP-mwg-rs:RegionInfo=", "-XMP-MP:RegionInfoMP=", tmp], capture_output=True, text=True, timeout=300)  # regions: rewritten below
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    # the sidecar: the original's, upright, regions dropped if straightened
    if os.path.exists(edits.sidecar_path(src)):
        shutil.copy2(edits.sidecar_path(src), edits.sidecar_path(dst))
        subprocess.run([*edits.exiftool_cmd(), "-q", "-m", "-overwrite_original", "-XMP-tiff:Orientation#=1",
                        *(["-XMP-mwg-rs:RegionInfo=", "-XMP-MP:RegionInfoMP="] if p["angle"] else []), edits.sidecar_path(dst)], capture_output=True, text=True, timeout=120)
    w, h = im.size
    version = scanner.hash_version()
    # one transaction registers the file, copies the original's attributes and links the two as versions: if any of
    # it is refused, nothing is in the database and the new file goes again
    try:
        with writes.write_transaction() as con:
            vid = folders.register(album, [folders.staged_entry(Path(dst))], con=con)[0]["id"]
            scanner.copy_attributes(con, int(pid), vid)
            con.execute("UPDATE ImageInformation SET width = ?, height = ?, orientation = 1, format = 'JPG', colorDepth = 8, colorModel = 5 WHERE imageid = ?", (w, h, vid))
            if p["angle"]:
                con.execute("DELETE FROM ImageTagProperties WHERE imageid = ?", (vid,))
            st = libdb.file_stamp(dst)
            con.execute("UPDATE Images SET uniqueHash = ?, fileSize = ?, modificationDate = ? WHERE id = ?", (scanner.unique_hash(dst, version), st[1], st[0], vid))
            con.execute("INSERT INTO ImageRelations (subject, object, type) VALUES (?, ?, ?)", (vid, int(pid), DERIVED_FROM))
    except BaseException:
        for f in (dst, edits.sidecar_path(dst)):
            try:
                os.unlink(f)
            except OSError:
                pass
        raise
    # its sidecar regions and tag list are written from its own rows: upright, at its own size
    facemgr.write_regions_many([vid])
    what = ", ".join(k for k in ("exposure", "contrast", "saturation", "warmth", "angle") if p[k]) + (", auto levels" if p["autolevel"] else "")
    history.record([{"photo_id": vid, "action": "added", "path": dst, "summary": f"New version of {name} ({what.strip(', ')})", "details": {"from": int(pid), **p}},
                    {"photo_id": int(pid), "action": "edit", "path": src, "summary": f"Version saved as {new_name}; this file is unchanged", "details": {"version": vid}}])
    return {"id": vid, "name": new_name, "from": int(pid), "w": w, "h": h}


def versions_of(pid: int) -> list:
    """[{id, role}] of the photo's version family (ImageRelations), the photo included."""
    con = libdb.connect()
    try:
        seen, todo, out = set(), [int(pid)], []
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            for (o,) in con.execute("SELECT object FROM ImageRelations WHERE subject = ? AND type = ?", (x, DERIVED_FROM)):
                todo.append(o)
            for (s,) in con.execute("SELECT subject FROM ImageRelations WHERE object = ? AND type = ?", (x, DERIVED_FROM)):
                todo.append(s)
        if len(seen) == 1:
            return []
        status = dict(libdb.in_chunks(con, "SELECT id, status FROM Images WHERE id IN ({ids})", seen))
        parents = {s for (s,) in libdb.in_chunks(con, "SELECT subject FROM ImageRelations WHERE subject IN ({ids}) AND type = ?", seen, params_after=(DERIVED_FROM,))}
        for x in sorted(seen):
            if status.get(x) == 1:
                out.append({"id": x, "role": "version" if x in parents else "original"})
        return out
    except Exception:
        return []
    finally:
        con.close()
