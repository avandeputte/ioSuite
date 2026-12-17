"""Metadata editing. The library holds a photo's metadata; every change is saved there first, at once, and
then copied to the photo's XMP sidecar file (and, when the owner turns that setting on, into JPEG/PNG/TIFF/WebP
files as well), so the folders carry it on their own.

An edit:
  1. is written into the library in one transaction, and the search index follows in place;
  2. backs up whatever is about to be rewritten, once, before the first change to it: sidecars into
     data/sidecar-backups and image files into data/file-backups, both mirroring the photo folders;
  3. rewrites sidecar and file with one exiftool run. A sidecar that could not be written does not undo the
     edit: the photo is reported, and the consistency report lists it until the sidecar is written again.

Editable: rating, title, caption, date taken, GPS position, metadata template and keyword tags. Face regions
are written by facemgr, through the same exiftool choke point (`run_exiftool`), which is the only place files
are rewritten and therefore where every backup is taken.
"""
import os
import shutil
import subprocess
import tempfile
import threading
import time

from iopix import config, events
from iopix.library import db as libdb, writes
from iopix.data import index
from iopix.library.db import chunked, in_chunks
from iopix.photos import consistency, dateprecision, pixelguard
# the backups and the path helpers were split out of this module; callers keep using their edits.* names
from iopix.photos.paths import BACKUP_DIR, FILE_BACKUP_DIR, rel, backup_path, file_backup_path, sidecar_path
from iopix.photos.backups import MIN_FREE_BYTES, SKELETON, backup_original, move_backups, ensure_backup, prepare

__all__ = [  # this module's own API, then the names callers still reach through edits.* after the split
    "EXIFTOOL", "TEMPLATE_FIELDS", "MS_RATING", "INFILE_EXT", "exiftool_cmd", "available", "lock",
    "acdsee_categories", "write_args", "run_exiftool", "writes_files", "can_write_file",
    "apply", "recheck", "rewrite_tags", "library_state",
    "BACKUP_DIR", "FILE_BACKUP_DIR", "rel", "backup_path", "file_backup_path", "sidecar_path",
    "MIN_FREE_BYTES", "SKELETON", "backup_original", "move_backups", "ensure_backup", "prepare",
]

# Re-entrant: apply() holds it from the library write to the sidecar write, and run_exiftool() takes it too, so
# two exiftool processes never rewrite the same file at once
lock = threading.RLock()



def _find_exiftool():
    env = config.EXIFTOOL
    for cand in (env, shutil.which("exiftool")):
        if cand and os.path.isfile(cand):
            return cand
    return None


EXIFTOOL = _find_exiftool()


def exiftool_cmd() -> list:
    """How to start exiftool: directly, or through perl when the script is not executable
    (pip's and some bundled copies). When there is none on this machine: its plain name, so starting it says
    "No such file or directory: 'exiftool'", which is what happened, and what every caller already handles."""
    if not EXIFTOOL:
        return ["exiftool"]
    return [EXIFTOOL] if os.access(EXIFTOOL, os.X_OK) else ["perl", EXIFTOOL]


def available() -> bool:
    return bool(EXIFTOOL) and config.EDITING


# --------------------------------------------------------------------------
# What gets written: each value goes into every XMP field (and, in files, every EXIF and IPTC field) that photo
# programs commonly read it from, so the photo says the same thing wherever it is opened.
# --------------------------------------------------------------------------

# Metadata template fields: property name in ImageCopyright -> XMP tag, in-file tag(s).
# dc:creator is a list, dc:rights a language alternative.
TEMPLATE_FIELDS = {
    "creator": ("XMP-dc:Creator", ["IFD0:Artist", "IPTC:By-line", "XMP-tiff:Artist"]),
    "copyrightNotice": ("XMP-dc:Rights", ["IFD0:Copyright", "IPTC:CopyrightNotice", "XMP-tiff:Copyright"]),
    "rightsUsageTerms": ("XMP-xmpRights:UsageTerms", []),
    "creatorJobTitle": ("XMP-photoshop:AuthorsPosition", ["IPTC:By-lineTitle"]),
    "provider": ("XMP-photoshop:Credit", ["IPTC:Credit"]),
    "source": ("XMP-photoshop:Source", ["IPTC:Source"]),
    "instructions": ("XMP-photoshop:Instructions", ["IPTC:SpecialInstructions"]),
    "creatorContactInfo.address": ("XMP-iptcCore:CreatorAddress", []),
    "creatorContactInfo.city": ("XMP-iptcCore:CreatorCity", []),
    "creatorContactInfo.provinceState": ("XMP-iptcCore:CreatorRegion", []),
    "creatorContactInfo.postalCode": ("XMP-iptcCore:CreatorPostalCode", []),
    "creatorContactInfo.country": ("XMP-iptcCore:CreatorCountry", []),
    "creatorContactInfo.phone": ("XMP-iptcCore:CreatorWorkTelephone", []),
    "creatorContactInfo.email": ("XMP-iptcCore:CreatorWorkEmail", []),
    "creatorContactInfo.webUrl": ("XMP-iptcCore:CreatorWorkURL", []),
}
MS_RATING = [0, 1, 25, 50, 75, 99]
# Formats metadata is written into; everything else has a sidecar only.
INFILE_EXT = {".jpg", ".jpeg", ".jpe", ".png", ".tif", ".tiff", ".webp"}


def acdsee_categories(tag_paths: list) -> str:
    """The tag paths as ACDSee's nested <Categories> XML: a parent holds its children, the assigned one is marked."""
    cat = '<Category Assigned="%d">'
    xml = []
    for path in tag_paths:
        parts = path.split("/")
        current = 0
        for i, name in enumerate(parts):
            try:
                idx = xml.index(cat % 0 + name)
            except ValueError:
                try:
                    idx = xml.index(cat % 1 + name)
                except ValueError:
                    idx = -1
            entry = cat % (1 if i == len(parts) - 1 else 0) + name
            if idx == -1:
                if i == 0:
                    xml += [entry, "</Category>"]
                    current = len(xml) - 1
                else:
                    xml.insert(current, entry)
                    xml.insert(current + 1, "</Category>")
                    current += 1
            else:
                if i == len(parts) - 1:
                    xml[idx] = entry
                current = idx + 1
    return "<Categories>" + "".join(xml) + "</Categories>" if xml else ""


def _set(tag: str, value) -> list:
    """One exiftool assignment; a list value replaces the whole list; '' or [] deletes the tag."""
    if isinstance(value, (list, tuple)):
        return [f"-{tag}="] + [f"-{tag}={v}" for v in value] if value else [f"-{tag}="]
    return [f"-{tag}={value}"]


def _dedupe(items: list) -> list:
    return list(dict.fromkeys(i for i in items if i))


def write_args(ch: dict, tag_paths, in_file: bool) -> list:
    """exiftool arguments for the changed components. `tag_paths` is the photo's
    complete tag list after the change (the full list is always written),
    or None when tags are not being changed. `in_file` adds the EXIF, IPTC and
    JPEG-comment fields image files carry."""
    a = []
    if "rating" in ch:
        r = max(0, min(5, int(ch["rating"])))
        a += _set("XMP-xmp:Rating", r) + _set("XMP-acdsee:Rating", r) + _set("XMP-microsoft:RatingPercent", MS_RATING[r])
        if in_file:
            a += _set("IFD0:Rating", r) + _set("IFD0:RatingPercent", MS_RATING[r])
    if "title" in ch:
        t = ch["title"] or ""
        a += _set("XMP-dc:Title-x-default", t) + _set("XMP-acdsee:Caption", t)  # x-default only: other languages stay
        if in_file:
            a += _set("IPTC:ObjectName", t[:64] if t.isprintable() else "")
            a += _set("IFD0:XPTitle", "")  # Windows' own copy would keep the old title
    if "caption" in ch:
        c = ch["caption"] or ""
        # the x-default entry only: a caption in another language stays
        a += (_set("XMP-dc:Description-x-default", c) + _set("XMP-exif:UserComment-x-default", c) + _set("XMP-tiff:ImageDescription-x-default", c)
              + _set("XMP-acdsee:Notes", c) + _set("XMP-acdsee:Author", ""))
        if in_file:
            a += (_set("File:Comment", c) + _set("IFD0:ImageDescription", c) + _set("ExifIFD:UserComment", c)
                  + _set("IFD0:XPComment", "") + _set("IPTC:Caption-Abstract", c[:2000]))
    if "taken" in ch:  # the date taken; the date digitized stays
        t = ch["taken"]  # "YYYY-MM-DDTHH:MM:SS"
        x = t.replace("-", ":", 2).replace("T", " ")  # exiftool's form
        a += (_set("XMP-exif:DateTimeOriginal", t) + ([] if "date_precision" in ch else _set("XMP-photoshop:DateCreated", t)) + _set("XMP-tiff:DateTime", t)
              + _set("XMP-xmp:CreateDate", t) + _set("XMP-xmp:ModifyDate", t) + _set("XMP-xmp:MetadataDate", t))
        if in_file:
            a += (_set("IFD0:ModifyDate", x) + _set("ExifIFD:DateTimeOriginal", x)
                  + _set("IPTC:DateCreated", x[:10]) + _set("IPTC:TimeCreated", x[11:19] + "+00:00"))
    if "date_precision" in ch:  # an approximate date: IPTC Core's Date Created holds only the known part (dateprecision.py)
        v = dateprecision.xmp_date(ch["date_precision"], ch.get("taken"))
        if v is not None:
            a += _set("XMP-photoshop:DateCreated", v)
    if "gps" in ch:
        g = ch["gps"]
        if g:
            lat, lon = float(g["lat"]), float(g["lon"])
            la, lo = f"{abs(lat):.8f} {'N' if lat >= 0 else 'S'}", f"{abs(lon):.8f} {'E' if lon >= 0 else 'W'}"
            # a new position replaces the old one whole (heading, GPS time, precision...), as the library's row does
            a += ["-XMP-exif:GPS*="] + (["-GPS:all="] if in_file else [])
            a += _set("XMP-exif:GPSLatitude", la) + _set("XMP-exif:GPSLongitude", lo)
            if g.get("alt") is not None:
                a += _set("XMP-exif:GPSAltitude", abs(float(g["alt"]))) + [f"-XMP-exif:GPSAltitudeRef#={1 if float(g['alt']) < 0 else 0}"]
            else:
                a += _set("XMP-exif:GPSAltitude", "") + _set("XMP-exif:GPSAltitudeRef", "")
            if g.get("accuracy"):  # an approximate position: how far off it may be, in metres (EXIF 2.3's horizontal error)
                a += _set("XMP-exif:GPSHPositioningError", round(float(g["accuracy"]), 1))
            if in_file:
                if g.get("accuracy"):
                    a += _set("GPS:GPSHPositioningError", round(float(g["accuracy"]), 1))
                a += (_set("GPS:GPSLatitude", abs(lat)) + _set("GPS:GPSLatitudeRef", "N" if lat >= 0 else "S")
                      + _set("GPS:GPSLongitude", abs(lon)) + _set("GPS:GPSLongitudeRef", "E" if lon >= 0 else "W")
                      + _set("GPS:GPSVersionID", "2 0 0 0") + _set("GPS:GPSMapDatum", "WGS-84"))
                if g.get("alt") is not None:
                    a += _set("GPS:GPSAltitude", abs(float(g["alt"]))) + [f"-GPS:GPSAltitudeRef#={1 if float(g['alt']) < 0 else 0}"]
                else:
                    a += _set("GPS:GPSAltitude", "") + _set("GPS:GPSAltitudeRef", "")
        else:
            a += ["-XMP-exif:GPS*="]
            if in_file:
                a += ["-GPS:all="]
    if "template" in ch:  # an empty value removes the field
        for prop, (xmp, infile) in TEMPLATE_FIELDS.items():
            if prop not in ch["template"]:
                continue
            v = (ch["template"][prop] or "").strip()
            a += _set(xmp, [v] if (v and prop == "creator") else v)
            if in_file:
                for t in infile:
                    a += _set(t, v)
    if tag_paths is not None:
        paths = _dedupe(tag_paths)
        leaves = _dedupe([p.rsplit("/", 1)[-1] for p in paths])
        bars = [p.replace("/", "|") for p in paths]
        a += (_set("XMP-microsoft:LastKeywordXMP", paths)
              + _set("XMP-lr:HierarchicalSubject", bars) + _set("XMP-mediapro:CatalogSets", bars)
              + _set("XMP-acdsee:Categories", acdsee_categories(paths)) + _set("XMP-dc:Subject", leaves))
        if in_file:
            a += _set("IPTC:Keywords", [k[:64] for k in leaves]) + _set("IFD0:XPKeywords", "")
    if in_file and any(x.startswith("-IPTC:") for x in a):
        a.append("-IPTC:CodedCharacterSet=UTF8")
    return a


def _cstr(arg: str) -> str:
    """exiftool arg-file line that survives newlines and backslashes."""
    return "#[CSTR]" + arg.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")


def arg_lines(args) -> str:
    """The text of an exiftool argument file (-@): one argument a line, each written so that a line break or a
    backslash in it stays part of it. A file name never goes into such a file raw: one with a line break in it
    would be read as more arguments, and -if runs Perl."""
    return "\n".join(_cstr(str(a)) for a in args) + "\n"


def run_exiftool(jobs: list, undone: list = None) -> list:
    """jobs: [(target file, [args])]. One exiftool process handles them all, each
    target backed up first. Returns the targets that failed (or were skipped because
    they could not be backed up). `undone`, when given, receives the image files put
    back because the write would have changed their picture (pixelguard); they are in
    the returned list too."""
    if not jobs:
        return []
    with lock:
        return _run_exiftool(jobs, undone)


def _run_exiftool(jobs: list, undone: list = None) -> list:
    lines, skipped = [], []
    for target, args in jobs:
        try:
            ensure_backup(target)  # nothing is rewritten without a copy of what it was
        except OSError:
            skipped.append(target)
            continue
        # fields of a program ioPix once shared sidecars with would go stale beside the ones written here: they go
        lines += [_cstr(a) for a in ["-XMP-digiKam:all=", *args]] + [_cstr(target), "-execute"]
    jobs = [j for j in jobs if j[0] not in skipped]
    if not jobs:
        return skipped
    with tempfile.NamedTemporaryFile("w", suffix=".args", dir=config.DATA_DIR, delete=False, encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
        argfile = f.name
    # image files (not sidecars) get their image data hashed before and after: a write that changed
    # the picture itself is undone (pixelguard)
    errfile = argfile + ".errors"
    with pixelguard.Guard([t for t, _ in jobs]) as guard:
        try:
            res = subprocess.run([*exiftool_cmd(), "-@", argfile, "-common_args", "-overwrite_original", "-m", "-q",
                                  "-charset", "utf8", "-charset", "iptc=utf8", "-efile", errfile],  # -efile: the files that gave errors
                                 capture_output=True, text=True, timeout=3600)
        finally:
            os.unlink(argfile)
        damaged = guard.verify()
    named = set()
    try:
        with open(errfile, encoding="utf-8", errors="replace") as f:
            named = {line.strip() for line in f if line.strip()}
    except OSError:
        pass
    finally:
        try:
            os.unlink(errfile)
        except OSError:
            pass
    if damaged:
        skipped += damaged
        if undone is not None:
            undone.extend(damaged)
        jobs = [j for j in jobs if j[0] not in damaged]
    if res.returncode == 0:
        return skipped
    err = res.stderr or ""
    failed = [t for t, _ in jobs if t in named or os.path.abspath(t) in named] or [t for t, _ in jobs if t in err]
    return skipped + (failed or [t for t, _ in jobs])


def writes_files() -> bool:
    """User setting: also write into the image files."""
    return config.live_flag("WRITE_FILES")


def can_write_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in INFILE_EXT and os.access(path, os.W_OK)


def apply(photos: list, changes: dict, per_photo: dict = None) -> dict:
    """photos: [{id, path}]. Saves the changes in the library, then writes them to each photo's sidecar and, if the
    user turned that on, into the image file as well. per_photo: {id: changes} overriding `changes` for that photo
    (used for date shifts). A photo in `failed` with "saved" set has the change in the library; only its sidecar
    or file could not be written."""
    if not available():
        raise RuntimeError("Editing is not available (exiftool not found or EDITING=0)")
    changes = dict(changes)
    per_photo = dict(per_photo or {})
    shift = changes.pop("shift", None)
    if "caption" in changes:
        changes["caption_date"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    in_files = writes_files()
    failed, snaps = [], {}
    from iopix.photos import history  # lazy: photos.history -> photos.edits would be an import cycle
    with lock:
        before = _current_values([p["id"] for p in photos])  # for the change log: what each field was
        if shift:  # each photo's own date moved, from the one the library holds now, under the lock
            from datetime import datetime, timedelta
            now = library_state([p["id"] for p in photos])
            for p in photos:
                base = (now.get(p["id"]) or {}).get("taken")
                if not base:
                    continue  # no date to shift: left out
                try:
                    per_photo[p["id"]] = {"taken": (datetime.fromisoformat(base[:19]) + timedelta(seconds=int(shift))).strftime("%Y-%m-%dT%H:%M:%S")}
                except ValueError:
                    continue
            photos = [p for p in photos if p["id"] in per_photo]
            if not photos:
                return {"edited": 0, "failed": [], "files": in_files}
        mine = {p["id"]: {**changes, **per_photo.get(p["id"], {})} for p in photos}
        present = []
        for p in photos:
            if os.path.isfile(p["path"]):
                present.append(p)
            else:
                failed.append({"id": p["id"], "error": str(FileNotFoundError(p["path"]))})
        res = writes.apply_edits({p["id"]: mine[p["id"]] for p in present})
        failed += [{"id": s["id"], "error": s["reason"]} for s in res["skipped"]]
        ok = res["applied"]
        saved = set(ok)
        tags_changed = bool(changes.get("add_tags") or changes.get("remove_tags"))
        tags = index.tag_paths(ok) if tags_changed and ok else {}  # each photo's whole tag list, as the library holds it now
        jobs, owner = [], {}
        for p in present:
            if p["id"] not in saved:
                continue
            try:
                side = prepare(p["path"])
            except OSError as e:
                failed.append({"id": p["id"], "error": f"saved, but the sidecar could not be written: {e}", "saved": True})
                continue
            paths = tags.get(p["id"], []) if tags_changed else None
            snaps[p["id"]] = history.snapshot(p["id"], side)
            jobs.append((side, write_args(mine[p["id"]], paths, False)))
            owner[side] = p["id"]
            if in_files and can_write_file(p["path"]):
                jobs.append((p["path"], write_args(mine[p["id"]], paths, True)))
                owner[p["path"]] = p["id"]
        bad_targets = set(run_exiftool(jobs))
        bad = {owner[t] for t in bad_targets if t.endswith(".xmp")}
        file_bad = [owner[t] for t in bad_targets if not t.endswith(".xmp") and owner[t] not in bad]
        failed += [{"id": i, "error": "saved, but the sidecar could not be written", "saved": True} for i in bad]
        failed += [{"id": i, "error": "saved, but the image file could not be written", "saved": True} for i in file_bad]
        if ok:
            written = {owner[t] for t in owner if t.endswith(".xmp")} - bad
            into = {owner[t] for t in owner if not t.endswith(".xmp")} - set(file_bad)
            writes.stamp_files([(p["id"], p["path"]) for p in present if p["id"] in written | into], into)  # ioPix's own write: nothing for the file scanner to read again
            recheck(ok)
    _log_edits(ok, photos, mine, before, snaps, in_files)
    if ok:  # the index takes the change in before the caller answers; a large run is left to the look that follows
        (events.after_photo_write if len(ok) <= index.PATCH_MAX else events.kick)()
    return {"edited": len(ok), "failed": failed, "files": in_files}


def _current_values(ids: list) -> dict:
    """{photo: {rating, title, caption, taken, gps, tags, date_precision}} as the index shows them now."""
    out = {}
    if not ids or not config.INDEX_DB.exists():
        return out
    con = index.open_index()
    try:
        for part in chunked(ids, 500):
            chunk = ",".join(str(int(x)) for x in part)
            for pid, rating, title, caption, taken, lat, lon, alt in con.execute(
                    f"SELECT id, rating, title, caption, taken, lat, lon, alt FROM photos WHERE id IN ({chunk})"):
                out[pid] = {"rating": max(rating or 0, 0), "title": title or "", "caption": caption or "", "taken": taken,
                            "gps": {"lat": lat, "lon": lon, "alt": alt} if lat is not None else None, "tags": []}
            for pid, full in con.execute(f"SELECT pt.photo_id, t.full FROM photo_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.photo_id IN ({chunk})"):
                if pid in out:
                    out[pid]["tags"].append(full)
    finally:
        con.close()
    for v in out.values():
        v["date_precision"] = dateprecision.of_paths(v["tags"]) or "exact"
    return out


def _log_edits(ok: list, photos: list, mine: dict, before: dict, snaps: dict, in_files: bool):
    from iopix.photos import history  # lazy: photos.history -> photos.edits would be an import cycle
    paths = {p["id"]: p["path"] for p in photos}
    rows = []
    for pid in ok:
        ch, b = mine[pid], before.get(pid, {})
        undo = {}
        for f, v in ch.items():
            if f in ("rating", "title", "caption", "taken", "gps", "date_precision") and f in b:
                undo[f] = b[f]
        if ch.get("add_tags"):
            undo["remove_tags"] = [t for t in ch["add_tags"] if t not in b.get("tags", [])]
        if ch.get("remove_tags"):
            undo["add_tags"] = [t for t in ch["remove_tags"] if t in b.get("tags", [])]
        rows.append({"photo_id": pid, "action": "edit", "summary": history.describe_edit(b, ch),
                     "details": {"before": {k: b.get(k) for k in ch if k in b}, "after": {k: v for k, v in ch.items() if k != "caption_date"},
                                 "written_to": "sidecar and file" if in_files else "sidecar"},
                     "undo": undo or None, "sidecar": snaps.get(pid), "path": paths.get(pid)})
    history.record(rows)


def recheck(ids: list):
    """The metadata consistency results of these photos are out of date: compare them again."""
    try:
        consistency.recheck(ids)
    except Exception:  # never fail an edit over the report
        pass


def rewrite_tags(photos: list) -> list:
    """Write each photo's complete, current tag list (as the library holds it) to its sidecar, and to the file if
    enabled. Used after a tag was renamed, moved or deleted. Returns the ids that failed."""
    in_files = writes_files()
    with lock:  # the tags read and the sidecars written as one step: an edit made meanwhile is not lost
        tags = index.tag_paths([p["id"] for p in photos])
        jobs, owner = [], {}
        for p in photos:
            side = sidecar_path(p["path"])
            paths = tags.get(p["id"], [])
            if os.path.isfile(side):
                jobs.append((side, write_args({}, paths, False)))
                owner[side] = p["id"]
            if in_files and os.path.isfile(p["path"]) and can_write_file(p["path"]):
                jobs.append((p["path"], write_args({}, paths, True)))
                owner[p["path"]] = p["id"]
        bad = [owner[t] for t in run_exiftool(jobs)]
        into = {i for t, i in owner.items() if not t.endswith(".xmp")}
        writes.stamp_files([(p["id"], p["path"]) for p in photos if p["id"] in owner.values() and p["id"] not in bad], into)
        return bad


def library_state(photo_ids: list) -> dict:
    """{id: {rating, title, caption, tags, taken, gps}} as the library holds them. gps is {lat, lon, alt} or None."""
    vals = consistency.db_values([int(i) for i in photo_ids])
    for v in vals.values():
        v["gps"] = None
    src = libdb.connect()
    try:  # the position at full precision (db_values rounds it for comparing)
        for pid, lat, lon, alt in in_chunks(src, "SELECT imageid, latitudeNumber, longitudeNumber, altitude FROM ImagePositions WHERE imageid IN ({ids})", map(int, photo_ids)):
            if pid in vals and lat is not None and lon is not None:
                vals[pid]["gps"] = {"lat": float(lat), "lon": float(lon), "alt": float(alt) if alt is not None else None}
    finally:
        src.close()
    return vals
