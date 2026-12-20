"""Face management: the faces on photos, who they are, and the regions written to the sidecars.

A face is a row of pix_faces: its box in upright pixels and its state. Every operation here writes in one
transaction, and the search index follows in place.

  confirmed  the box is this person (person_id), who is also among the photo's tags
  suggested  the box may be this person (person_id): a guess waiting for a yes or a no
  unknown    a face nobody named yet
  ignored    a face not to name (a stranger, a poster, a statue)

After a change the photo's sidecar gets its face-region XMP rewritten: every confirmed face as an mwg-rs
region and an MP region, with the rectangle rotated back to the file's own orientation and normalised to its
unrotated size.
"""
import logging
import threading

from iopix import libraries
from iopix.library import db as libdb, scope, writes
from iopix.photos import edits, history, tagmanager
from iopix.data import index
from iopix.library.db import LibraryError
from iopix.faces import sidecar_queue
from iopix.faces.facequality import NEAR

log = logging.getLogger("iopix.faces.facemgr")

GONE = "no such image"  # what a sidecar rewrite answers for a photo that is not in the library (any more)
SIDECAR_FREE = ("detected", "propose")  # the operations that change nothing a sidecar holds (only named faces are written there)
lock = threading.Lock()


def _is_person(con, tid: int) -> bool:
    return bool(con.execute("SELECT 1 FROM pix_tags WHERE id = ? AND person = 1", (tid,)).fetchone())


def _person_tag(con, tid: int, what: str = "Choose a person."):
    """A face (or a person without a face box) takes a person: a tag marked as one, or any tag under People (marked
    when used). A keyword tag elsewhere ("Activity/Soccer") is refused."""
    if not con.execute("SELECT 1 FROM pix_tags WHERE id = ? AND owner_id IN (0, ?)", (tid, libraries.current.get())).fetchone():
        raise LibraryError(what)  # not a tag at all, or one of somebody else's own: a library names its faces with the family's people and its own
    if not _is_person(con, tid) and not (_full(con, tid) + "/").startswith("People/"):
        raise LibraryError(f"“{_full(con, tid)}” is a keyword tag, not a person: choose a person, or a tag under People.")


def _full(con, tid: int) -> str:
    return libdb.tag_path(libdb.tag_tree(con), tid)


def _ensure_person(con, tid: int):
    """A tag used for a face is a person."""
    con.execute("UPDATE pix_tags SET person = 1 WHERE id = ? AND person = 0", (tid,))


def _find(con, image: int, box):
    """The face at exactly this box on this photo: (its id, its person, its state), or three times None."""
    r = con.execute("SELECT id, person_id, state FROM pix_faces WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ? ORDER BY id LIMIT 1",
                    (image, *box)).fetchone()
    return tuple(r) if r else (None, None, None)


def _add(con, image: int, person, box, state: str):
    con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) VALUES (?,?,?,?,?,?,?)", (image, person, *box, state))
    if state == "confirmed":
        _ensure_person(con, person)
        con.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (image, person))


def _set(con, image: int, fid: int, person, state: str):
    """The face becomes this: who it is (or may be) and its state."""
    con.execute("UPDATE pix_faces SET person_id = ?, state = ? WHERE id = ?", (person, state, fid))
    if state == "confirmed":
        _ensure_person(con, person)
        con.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (image, person))


def _untag_if_last(con, image: int, person: int):
    """A person whose last confirmed face on the photo went is no longer among its tags."""
    if not con.execute("SELECT 1 FROM pix_faces WHERE photo_id = ? AND person_id = ? AND state = 'confirmed'", (image, person)).fetchone():
        con.execute("DELETE FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (image, person))


def apply(op: dict, background: bool = False) -> dict:
    """One face change (see apply_many for the operations)."""
    return apply_many([op], background)[0]


# the background sidecar rewrites live in sidecar_queue; these names stay for the callers (main, tagmanager, metaedit, tests)
def queue_sidecars(images: list, remember: bool = True):
    """Rewrite these photos' sidecar regions in the background (sidecar_queue.queue_sidecars)."""
    return sidecar_queue.queue_sidecars(images, remember)


def resume_queue():
    """At start: the sidecar rewrites a restart interrupted go on (sidecar_queue.resume_queue)."""
    return sidecar_queue.resume_queue()


def sidecars_pending() -> int:
    """How many photos still wait for their sidecar rewrite."""
    return sidecar_queue.sidecars_pending()


def flush_sidecar(pid: int):
    """A face change of this photo still waiting for its sidecar is written now (sidecar_queue.flush_sidecar)."""
    return sidecar_queue.flush_sidecar(pid)


def apply_many(ops: list, background: bool = False) -> list:
    """Several face changes in one transaction. Each op:
    {op: name|confirm|ignore|unknown|remove|add|move, image, rect: [x,y,w,h], tag?, new_rect?}
    name:    give the face at rect (unknown, suggested or confirmed) the person `tag`
    confirm: accept a suggestion as it is
    ignore:  mark the face as not a person to name
    unknown: forget the name, keep the region as an unknown face
    remove:  delete the region entirely
    add:     a new region for person `tag`
    detected: a new unknown face (face detection), unless a face already sits at that exact rectangle
    propose: ioPix's own suggestion: the unknown face at rect becomes a suggestion for person `tag`; skipped when the
             face is no longer unknown, the person is already on the photo, or that name was rejected for this face
    move:    change the rectangle of an existing face to new_rect
    untag:   take person `tag` off the photo when no face region carries them (a person tagged without a box)
    tagonly: put person `tag` on the photo without a face region (what undoing untag does)
    Returns one summary per op; a failed op has an "error" and the others still apply.
    background: return right after the database write and rewrite the sidecars afterwards (what the web app
    asks for, so a face change shows at once); otherwise each op carries its sidecar outcome."""
    if not ops:
        return []
    for op in ops:
        if op.get("op") not in ("name", "confirm", "ignore", "unknown", "remove", "add", "move", "detected", "propose", "suggest", "untag", "tagonly"):
            raise LibraryError("Unknown face operation")
    results, touched = [], []
    with lock:
        with index.writing(touched), writes.write_transaction() as con:  # (the index rewrites these photos' rows only)
            for op in ops:
                try:
                    results.append(_apply_one(con, op))
                    touched.append(int(op.get("image") or 0))
                except LibraryError as e:
                    results.append({"op": op.get("op"), "image": op.get("image"), "error": str(e)})
            if not any("error" not in r for r in results):
                raise LibraryError(results[0]["error"])
    labels = {"name": "Face named {name}", "confirm": "Suggested face confirmed as {name}", "ignore": "Face marked as ignored", "unknown": "Face name removed (now unknown)",
              "remove": "Face region removed", "add": "Face added for {name}", "move": "Face region moved", "detected": "Unnamed face added by face detection",
              "suggest": "Suggestion for {name} put back", "propose": "{name} suggested for a face", "untag": "{name} taken off the photo (no face box)",
              "tagonly": "{name} added to the photo (no face box)"}
    done = [r for r in results if "error" not in r and not r.get("skipped")]
    try:
        paths = dict(writes.photo_paths(list({r["image"] for r in done})))
    except Exception:
        paths = {}
    rows = []
    # results come one per op, in order: each change is logged with its own rectangle (two ops of one kind on one
    # photo must not share the first one's, or undo would act on the wrong face)
    for src, r in zip(ops, results):
        if "error" in r or r.get("skipped") or r.get("op") == "propose":  # a suggestion of ioPix's own is not a change someone made: not logged
            continue
        det = {k: v for k, v in r.items() if k in ("op", "tag", "name", "was", "from_tag")} | {"rect": src.get("rect")}
        if src.get("new_rect"):
            det["new_rect"] = src["new_rect"]
        inv = inverse_ops(det)
        rows.append({"photo_id": r["image"], "action": "face", "path": paths.get(r["image"]),
                     "summary": labels.get(r.get("op"), "Face changed").format(name=(r.get("name") or "").split("/")[-1] or "a person"),
                     "details": det, "undo": {"face_ops": inv} if inv else None})
    history.record(rows)
    edits.recheck(list(dict.fromkeys(r["image"] for r in done)))  # the consistency report's entries for these photos are stale now
    # a person tagged without a box lives in the sidecar's tag list, not its regions: rewrite that list too
    tag_only = list(dict.fromkeys(r["image"] for r in done if r.get("op") in ("untag", "tagonly")))
    if tag_only:  # now, not queued (a video or a photo without a sidecar gets one)
        write_regions_many(tag_only)
    # a face without a name (found, or with a suggestion) is not in a sidecar: those photos' sidecars stay as they are
    quiet = {r["image"] for r in results if r.get("op") in SIDECAR_FREE} - {r["image"] for r in results if r.get("op") not in SIDECAR_FREE}
    touched = [i for i in touched if i not in quiet]
    if background:
        queue_sidecars(list(dict.fromkeys(touched)))
        for r in results:
            if "error" not in r:
                r["sidecar"] = "queued"
        return results
    for image in dict.fromkeys(touched):
        try:
            status = write_regions(image)
        except Exception as e:  # the database change stands; the sidecar can be rewritten later
            status = "error: " + str(e)[:200]
        for r in results:
            if r.get("image") == image and "error" not in r:
                r["sidecar"] = status
    return results


def inverse_ops(d: dict) -> list:
    """The face operations that take a photo back to how it was before the recorded change d (its history
    details: op, rect, tag, was, from_tag, new_rect). Empty when the change cannot be undone that way."""
    op, at, was, before = d.get("op"), d.get("rect"), d.get("was"), d.get("from_tag")
    if op in ("untag", "tagonly") and d.get("tag"):
        return [{"op": "tagonly" if op == "untag" else "untag", "tag": d["tag"]}]
    if not at:
        return []

    def back_to(kind, t):
        if kind == "confirmed" and t:
            return [{"op": "name", "rect": at, "tag": t}]
        if kind == "unknown":
            return [{"op": "unknown", "rect": at}]
        if kind == "ignored":
            return [{"op": "ignore", "rect": at}]
        if kind == "suggested" and t:
            return [{"op": "remove", "rect": at}, {"op": "suggest", "rect": at, "tag": t}]
        return []
    if op in ("add", "detected", "suggest"):
        return [{"op": "remove", "rect": at}]
    if op in ("name", "confirm", "ignore", "unknown"):
        return back_to(was, before)
    if op == "remove":
        if was == "confirmed" and before:
            return [{"op": "add", "rect": at, "tag": before}]
        if was == "suggested" and before:
            return [{"op": "suggest", "rect": at, "tag": before}]
        if was == "unknown":
            return [{"op": "detected", "rect": at}]
        if was == "ignored":
            return [{"op": "detected", "rect": at}, {"op": "ignore", "rect": at}]
        return []
    if op == "move" and d.get("new_rect"):
        return [{"op": "move", "rect": d["new_rect"], "new_rect": at}]
    return []


def _person_already_there(con, image: int, tag: int, rect) -> bool:
    """Whether this person already has a face region on the photo within a few pixels of rect (the duplicates
    Settings › Library › Metadata quality cleans up must not be made here)."""
    want = tuple(map(int, rect))
    return any(all(abs(a - b) <= NEAR for a, b in zip(box, want))
               for box in con.execute("SELECT x, y, w, h FROM pix_faces WHERE photo_id = ? AND person_id = ? AND state = 'confirmed'", (image, tag)))


def _rejected(con, image: int, box, person: int) -> bool:
    return bool(con.execute("SELECT 1 FROM pix_face_rejections WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ? AND tag_id = ?",
                            (image, *box, person)).fetchone())


def _apply_one(con, op: dict) -> dict:
    kind_op = op.get("op")
    image = int(op.get("image") or 0)
    box = tuple(int(v) for v in op["rect"]) if op.get("rect") else None
    if not con.execute("SELECT 1 FROM pix_photos p JOIN pix_folders f ON f.id = p.folder_id JOIN pix_roots r ON r.id = f.root_id "
                       "WHERE p.id = ? AND p.status = 1 AND r.owner_id = ?", (image, libraries.current.get())).fetchone():
        raise LibraryError("That photo is not in the library.")  # the library the change is made in: a face change never crosses into another
    fid, tag, kind = _find(con, image, box) if box else (None, None, None)
    summary = {"op": kind_op, "image": image}
    if kind_op == "detected":  # a face nobody named yet
        if kind is not None:
            summary.update(skipped=True)
            return summary
        _add(con, image, None, box, "unknown")
        return summary
    if kind_op == "suggest":  # a suggestion for person `tag`, as undo puts one back
        new_tag = int(op.get("tag") or 0)
        _person_tag(con, new_tag)
        if kind is not None:
            raise LibraryError("There is already a face at exactly that rectangle.")
        _add(con, image, new_tag, box, "suggested")
        con.execute("DELETE FROM pix_face_rejections WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ? AND tag_id = ?", (image, *box, new_tag))
        summary.update(tag=new_tag, name=_full(con, new_tag))
        return summary
    if kind_op == "propose":  # ioPix's own suggestion for a face nobody named
        new_tag = int(op.get("tag") or 0)
        _person_tag(con, new_tag)
        if (kind != "unknown"
                or con.execute("SELECT 1 FROM pix_faces WHERE photo_id = ? AND person_id = ?", (image, new_tag)).fetchone()
                or con.execute("SELECT 1 FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (image, new_tag)).fetchone()
                or _rejected(con, image, box, new_tag)):
            summary.update(skipped=True)
            return summary
        _set(con, image, fid, new_tag, "suggested")
        summary.update(tag=new_tag, name=_full(con, new_tag))
        return summary
    if kind_op in ("untag", "tagonly"):
        person = int(op.get("tag") or 0)
        _person_tag(con, person)
        if kind_op == "tagonly":
            _ensure_person(con, person)  # picked as a person: marked as one, as naming a face with it would
        elif not _is_person(con, person):
            raise LibraryError("That is not a person.")
        if con.execute("SELECT 1 FROM pix_faces WHERE photo_id = ? AND person_id = ?", (image, person)).fetchone():
            raise LibraryError("A face box carries that person: remove or rename the face instead.")
        if kind_op == "untag":
            if not con.execute("SELECT 1 FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (image, person)).fetchone():
                raise LibraryError("That person is not on the photo.")
            con.execute("DELETE FROM pix_photo_tags WHERE photo_id = ? AND tag_id = ?", (image, person))
        else:
            con.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (image, person))
        summary.update(tag=person, name=_full(con, person))
        return summary
    if kind_op == "add":
        new_tag = int(op.get("tag") or 0)
        _person_tag(con, new_tag, "Choose a person for the new face.")
        if kind is not None:
            raise LibraryError("There is already a face at exactly that rectangle.")
        if _person_already_there(con, image, new_tag, box):
            raise LibraryError("That person already has a face there; a second region would list them twice.")
        _add(con, image, new_tag, box, "confirmed")
        summary.update(tag=new_tag, name=_full(con, new_tag))
        return summary
    if kind is None:
        raise LibraryError("No face was found at that rectangle; the photo may have changed meanwhile.")
    if kind_op == "name":
        new_tag = int(op.get("tag") or 0)
        _person_tag(con, new_tag)
        if new_tag != tag and _person_already_there(con, image, new_tag, box):
            raise LibraryError("That person already has a face there; remove this region instead of naming it.")
        _set(con, image, fid, new_tag, "confirmed")
        if kind == "confirmed" and tag != new_tag:
            _untag_if_last(con, image, tag)
        summary.update(tag=new_tag, name=_full(con, new_tag))
    elif kind_op == "confirm":
        if kind != "suggested":
            raise LibraryError("Only a suggested face can be confirmed.")
        _set(con, image, fid, tag, "confirmed")
        summary.update(tag=tag, name=_full(con, tag))
    elif kind_op in ("ignore", "unknown"):
        _set(con, image, fid, None, "ignored" if kind_op == "ignore" else "unknown")
        if kind == "confirmed":
            _untag_if_last(con, image, tag)
        if kind_op == "unknown" and kind == "suggested":  # "not them": that name is not suggested for this face again
            con.execute("REPLACE INTO pix_face_rejections (photo_id, x, y, w, h, tag_id) VALUES (?,?,?,?,?,?)", (image, *box, tag))
    elif kind_op == "remove":
        con.execute("DELETE FROM pix_faces WHERE id = ?", (fid,))
        if kind == "confirmed":
            _untag_if_last(con, image, tag)
    elif kind_op == "move":
        new_box = tuple(int(v) for v in op["new_rect"])
        con.execute("UPDATE pix_faces SET x = ?, y = ?, w = ?, h = ? WHERE id = ?", (*new_box, fid))
        con.execute("UPDATE pix_face_rejections SET x = ?, y = ?, w = ?, h = ? WHERE photo_id = ? AND x = ? AND y = ? AND w = ? AND h = ?",
                    (*new_box, image, *box))
    summary.update(was=kind, from_tag=tag)
    return summary


def _same_name_under_people(name: str):
    """A tag under People (or a person anywhere) with this name, whatever its letter case: the person already exists
    (typing "nathan Belcufine" must not make a second Nathan Belcufine)."""
    con = libdb.connect(write=False)
    try:
        tree = libdb.tag_tree(con)
        persons = {r[0] for r in con.execute("SELECT id FROM pix_tags WHERE person = 1")}
        want = " ".join(name.split()).lower()
        hits = [t for t in tree if libdb.tag_path(tree, t).split("/")[-1].lower() == want
                and (t in persons or libdb.tag_path(tree, t).startswith("People/"))
                and not any(r[0] == t for r in tree.values())]  # a family group (a tag with tags in it) is not a person
        return min(hits, key=lambda t: (t not in persons, t)) if hits else None
    finally:
        con.close()


def create_person(name: str, parent: int = 0) -> int:
    """A new person tag (under People/<family> usually), marked as a person. Returns its id. A person (or a tag under
    People) of that name already there, in any letter case, is used instead of making a second one."""
    existing = _same_name_under_people(name)
    if existing:
        tid = existing
    else:
        tid = int(tagmanager.apply({"op": "add", "parent": parent, "name": name})["id"])
    with writes.write_transaction() as con:
        _ensure_person(con, tid)
    return tid


# --------------------------------------------------------------------------
# sidecar regions
# --------------------------------------------------------------------------

def unrotate(x, y, w, h, up_w, up_h, orientation):
    """An upright rectangle back to the file's own pixel grid."""
    o = orientation or 1
    if o == 1:
        return x, y, w, h, up_w, up_h
    if o == 2:
        return up_w - x - w, y, w, h, up_w, up_h
    if o == 3:
        return up_w - x - w, up_h - y - h, w, h, up_w, up_h
    if o == 4:
        return x, up_h - y - h, w, h, up_w, up_h
    if o == 5:
        return y, x, h, w, up_h, up_w
    if o == 6:
        return y, up_w - x - w, h, w, up_h, up_w
    if o == 7:
        return up_h - y - h, up_w - x - w, h, w, up_h, up_w
    if o == 8:
        return up_h - y - h, x, h, w, up_h, up_w
    return x, y, w, h, up_w, up_h


def _struct(v) -> str:
    """exiftool's inline structure syntax, with its escapes for the separators."""
    if isinstance(v, dict):
        return "{" + ",".join(f"{k}={_struct(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ",".join(_struct(x) for x in v) + "]"
    s = str(v)
    return s.replace("|", "||").replace(",", "|,").replace("}", "|}").replace("]", "|]")


def write_regions(image: int) -> str:
    """Rewrite the sidecar's (and file's, if enabled) face regions from the database."""
    return write_regions_many([image]).get(int(image), "failed")


def _region_args(src, image: int, roots: dict, tags: dict, persons: set):
    """(photo path, exiftool arguments) that write this photo's regions as the database has them, or (None, why)."""
    row = src.execute(
        "SELECT i.name, a.root_id, a.path, i.width, i.height, i.orientation FROM pix_photos i "
        "JOIN pix_folders a ON a.id = i.folder_id WHERE i.id = ?", (image,)).fetchone()
    if not row:
        return None, GONE
    path = roots.get(row[1], "") + row[2].rstrip("/") + "/" + row[0]
    faces = [(libdb.tag_path(tags, tid).split("/")[-1], (x, y, w, h))
             for tid, x, y, w, h in src.execute("SELECT person_id, x, y, w, h FROM pix_faces WHERE photo_id = ? AND state = 'confirmed' ORDER BY id", (image,))]
    # people assigned without a region are written as name-only MP regions
    with_region = {n for n, _ in faces}
    for (tid,) in src.execute("SELECT tag_id FROM pix_photo_tags WHERE photo_id = ?", (image,)):
        if tid in persons:
            n = libdb.tag_path(tags, tid).split("/")[-1]
            if n not in with_region:
                faces.append((n, None))
    w, h, orient = row[3] or 0, row[4] or 0, row[5] or 1
    if not w or not h:  # the library has no size for it yet: the file's own (stored, unrotated)
        try:
            from PIL import Image
            with Image.open(path) as im:
                w, h = im.size
        except Exception:
            w = h = 0
    if not w or not h:
        return path, []  # the regions cannot be placed; the tag list is still written
    # the database stores the unrotated size; the regions are upright
    up_w, up_h = (h, w) if orient in (5, 6, 7, 8) else (w, h)
    mwg, mp = [], []
    for name, r in faces:
        if r is None:
            mp.append({"PersonDisplayName": name})
            continue
        x, y, rw, rh, fw, fh = unrotate(*r, up_w, up_h, orient)
        mwg.append({"Area": {"X": round((x + rw / 2) / fw, 6), "Y": round((y + rh / 2) / fh, 6), "W": round(rw / fw, 6), "H": round(rh / fh, 6), "Unit": "normalized"}, "Name": name, "Type": "Face"})
        mp.append({"PersonDisplayName": name, "Rectangle": f"{x / fw:.6g}, {y / fh:.6g}, {rw / fw:.6g}, {rh / fh:.6g}"})
    args = []
    if mwg:
        args += [f"-XMP-mwg-rs:RegionInfo={_struct({'AppliedToDimensions': {'W': w, 'H': h, 'Unit': 'pixel'}, 'RegionList': mwg})}"]
    else:
        args += ["-XMP-mwg-rs:RegionInfo="]
    args += [f"-XMP-MP:RegionInfoMP={_struct({'Regions': mp})}" if mp else "-XMP-MP:RegionInfoMP="]
    return path, args


def write_regions_many(images: list, files: bool = None, sidecars: bool = True) -> dict:
    """Rewrite the face regions and the tag list of these photos' sidecars (and image files when `files`, by default
    the "write into files" setting) from the database. Returns {image: written|failed|why}. The photos may be of any
    library (the queues that call this hold every library's): each library's are written with that library's folders
    and tags, its own among them, in one exiftool run."""
    images = [int(i) for i in dict.fromkeys(images)]
    groups = scope.by_library(images)
    known = {i for ids in groups.values() for i in ids}
    out = _write_regions([i for i in images if i not in known], files, sidecars) if len(known) < len(images) else {}
    for library, ids in groups.items():
        with libraries.use(library):
            out.update(_write_regions(ids, files, sidecars))
    return out


def _write_regions(images: list, files: bool, sidecars: bool) -> dict:
    """write_regions_many for photos of the current library."""
    if not images:
        return {}
    files = edits.writes_files() if files is None else files
    out, jobs, owner = {}, [], {}
    src = libdb.connect(write=False)
    try:
        roots, tags = libdb.root_paths(src), libdb.tag_tree(src)
        persons = {r[0] for r in src.execute("SELECT id FROM pix_tags WHERE person = 1")}
        built = {int(i): _region_args(src, int(i), roots, tags, persons) for i in dict.fromkeys(images)}
    finally:
        src.close()
    # the tag list goes with the regions: a named face is also a People/... tag on the photo,
    # and a sidecar with the regions but not the tags reads as a mismatch (and loses the name on a rescan)
    ok = [i for i, (path, _a) in built.items() if path is not None]
    paths = {}
    with edits.lock:  # the tags read and the sidecars written as one step: a tag edit made meanwhile is kept
        db_tags = index.tag_paths(ok) if ok else {}
        for image, (path, args) in built.items():
            if path is None:
                out[image] = args
                continue
            tag_paths = db_tags.get(image, [])
            try:
                if sidecars:
                    side = edits.prepare(path)
                    jobs.append((side, args + edits.write_args({}, tag_paths, False))); owner[side] = image
                if files and edits.can_write_file(path):
                    jobs.append((path, args + edits.write_args({}, tag_paths, True))); owner[path] = image
                elif not sidecars:
                    out[image] = "not a file the viewer writes into"
                    continue
            except OSError as e:  # this photo only (missing file, unmounted disk, no backup room); the others go on
                out[image] = f"failed: {str(e)[:120]}"
                continue
            paths[image] = path
        failed = {owner[t] for t in edits.run_exiftool(jobs)} if jobs else set()
    for image in paths:
        out[image] = "failed" if image in failed else "written"
    into = {i for t, i in owner.items() if not t.endswith(".xmp")}
    writes.stamp_files([(i, p) for i, p in paths.items() if i not in failed], into)  # ioPix's own write: nothing for the file scanner to read again
    return out
