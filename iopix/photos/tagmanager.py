"""Tag manager: add, rename, move, merge and delete tags.

Tag definitions live in the library; every operation here writes it in one transaction.

Renaming, moving or deleting a tag also changes the tag path stored in the XMP
sidecar of every photo that carries it (or a tag beneath it). Those sidecar
rewrites are queued in the database and done in the background, resumably,
after each sidecar is copied to data/sidecar-backups/tag-ops/<operation>/.

People are tags too: they may be renamed and moved (faces name them by tag id), new ones may be created
under People, and deleting a person leaves their faces on the photos as unnamed faces. The People root is never
touched.

Whose tags: the family's tags are changed in the family's library, by its editors. A person's own library uses them
as they are and adds tags of its own (pix_tags.owner_id), which only its owner sees and changes; a tag made there is
one of those, wherever in the tree it is put. People's own photos can carry the family's tags, so a change to one of
those rewrites their sidecars as well, and when a family tag is deleted or merged away, the tags people keep under
it move to the top of their own tags (_lift) rather than go with it.
"""
import contextvars
import os
import shutil
import threading
import time

from iopix import jobs, libraries
from iopix.library import db as libdb, scope, writes
from iopix.photos import edits
from iopix.data import state as appstate
from iopix.library.db import LibraryError
from iopix.faces import facemgr
from iopix.photos import history

OPS_BACKUP_DIR = edits.BACKUP_DIR / "tag-ops"
KEEP_OPS = 8
progress = jobs.Progress("tagjobs")
_worker_lock = threading.Lock()


def init():
    pass  # the tagjobs table (and the drop of the early schema) is part of appdb.ensure_schema (state.init)


def pending_jobs() -> int:
    con = appstate.connect()
    try:
        return con.execute("SELECT count(*) FROM pix_tag_rewrite_queue").fetchone()[0]
    except Exception:
        return 0
    finally:
        con.close()


class _Tree:
    """The tags the current library sees (the family's, and its own), and which of them are its own to change."""

    def __init__(self, con):
        self.rows = {tid: {"pid": pid or 0, "name": name} for tid, (pid, name) in libdb.tag_tree(con).items()}
        self.own = {r[0] for r in con.execute("SELECT id FROM pix_tags WHERE owner_id = ?", (libraries.current.get(),))}
        persons = {r[0] for r in con.execute("SELECT id FROM pix_tags WHERE person = 1")}
        with_faces = {r[0] for r in con.execute("SELECT DISTINCT person_id FROM pix_faces WHERE person_id IS NOT NULL")}
        self.protected = set()   # never touched here: the People root
        self.people = set()      # person tags and their family groups
        for tid, t in self.rows.items():
            top = self.rows[self.chain(tid)[-1]]["name"]
            if t["name"] == "People" and not t["pid"]:
                self.protected.add(tid)
            elif top == "People" or tid in persons or tid in with_faces:
                self.people.add(tid)

    def chain(self, tid):
        out, seen = [], set()
        while tid in self.rows and tid not in seen:
            seen.add(tid)
            out.append(tid)
            tid = self.rows[tid]["pid"]
        return out  # tag, parent, ..., root

    def full(self, tid):
        return "/".join(self.rows[t]["name"] for t in reversed(self.chain(tid)))

    def subtree(self, tid):
        """tid and all descendants, parents before children."""
        kids = {}
        for t, r in self.rows.items():
            kids.setdefault(r["pid"], []).append(t)
        out, stack = [], [tid]
        while stack:
            t = stack.pop()
            out.append(t)
            stack.extend(kids.get(t, []))
        return out


def _check_name(name: str) -> str:
    name = " ".join(str(name or "").split())
    if not name or "/" in name or "|" in name or len(name) > 120:
        raise LibraryError("Tag names must be 1-120 characters and cannot contain / or |.")
    return name


def _photos_with(con, tag_ids, roots):
    """{image id: absolute path} for visible items carrying any of the tags, in whichever library they are."""
    out = {}
    for iid, r, rel, name in libdb.in_chunks(con, "SELECT DISTINCT i.id, a.root_id, a.path, i.name FROM pix_photo_tags it JOIN pix_photos i ON i.id = it.photo_id "
                                                 "JOIN pix_folders a ON a.id = i.folder_id WHERE it.tag_id IN ({ids}) AND i.status = 1", map(int, tag_ids)):
        if r in roots:
            out[iid] = roots[r][0] + rel.rstrip("/") + "/" + name
    return out


def _under(con, tag_ids) -> list:
    """Every tag under these, whoever's it is: the tags people keep of their own under a family tag are not in the
    family's tree, and their paths change with it all the same."""
    kids = {}
    for tid, pid in con.execute("SELECT id, parent_id FROM pix_tags"):
        kids.setdefault(pid or 0, []).append(tid)
    out, stack, top = [], list(tag_ids), set(tag_ids)
    while stack:
        t = stack.pop()
        if t not in top:
            out.append(t)
        stack.extend(kids.get(t, []))
    return out


def _lift(con, gone: list) -> list:
    """The tags people keep of their own directly under these family tags, which are about to go: each moves to the
    top of its owner's tags, under its own name, or with the name of the tag it was under (and then its number)
    when its owner already sees a tag of that name there. Returns the tags moved."""
    moved = []
    rows = list(libdb.in_chunks(con, "SELECT t.id, t.name, t.owner_id, p.name FROM pix_tags t JOIN pix_tags p ON p.id = t.parent_id "
                                     "WHERE t.owner_id != 0 AND t.parent_id IN ({ids})", gone))
    for tid, name, owner, parent_name in rows:
        taken = {r[0].lower() for r in con.execute("SELECT name FROM pix_tags WHERE parent_id = 0 AND owner_id IN (0, ?)", (owner,))}
        for candidate in (name, f"{name} ({parent_name})", f"{name} ({parent_name}, {tid})"):
            if candidate.lower() not in taken:
                break
        con.execute("UPDATE pix_tags SET parent_id = 0, name = ? WHERE id = ?", (candidate[:500], tid))
        moved.append(tid)
    return moved


class _Change:
    """One tag operation in progress: the connection and tag tree it works on, and what it found to do afterwards
    (the sidecar jobs and the summary returned to the caller)."""

    def __init__(self, con, stamp: str):
        self.con, self.stamp = con, stamp
        self.tree = _Tree(con)
        # every library's folders: {id: (path, whose)}. A change to a tag rewrites the sidecar of every photo that carries it
        self.roots = {r[0]: (str(r[1]), int(r[2])) for r in con.execute("SELECT id, path, owner_id FROM pix_roots")}
        self.jobs, self.summary, self.merged_images, self.deleted = [], {}, [], []
        self.shown = 0  # how many of the sidecars to rewrite are the current library's

    def editable(self, tid, what="tag"):
        tree = self.tree
        if tid not in tree.rows:
            raise LibraryError(f"That {what} no longer exists.")
        if tid in tree.protected:
            raise LibraryError(f"“{tree.full(tid)}” is one of the library's own tags and cannot be changed.")
        self.ours(tid)

    def ours(self, tid):
        """The tag is the current library's to change: in a library of one's own, the family's tags are not."""
        if tid not in self.tree.own:
            raise LibraryError(f"“{self.tree.full(tid)}” is one of the family's tags: it is changed in the family's library.")

    def usable_parent(self, pid, what="parent tag"):
        """A tag another can be put under: any the library sees but the ones nothing is put under. A tag of one's own
        can sit under one of the family's (a person of one's own under People)."""
        if pid not in self.tree.rows:
            raise LibraryError(f"That {what} no longer exists.")
        if pid in self.tree.protected and self.tree.full(pid) != "People":
            raise LibraryError(f"“{self.tree.full(pid)}” is one of the library's own tags and cannot be changed.")

    def free_name(self, pid, name, ignore=None):
        if any(t != ignore and r["pid"] == pid and r["name"].lower() == name.lower() for t, r in self.tree.rows.items()):
            raise LibraryError(f"A tag named “{name}” already exists there.")

    def changeable(self, op) -> int:
        """The tag of an icon/person/notperson operation: any tag there is that is the library's own."""
        tid = int(op.get("id") or 0)
        if tid not in self.tree.rows:
            raise LibraryError("That tag cannot be changed here.")
        self.ours(tid)
        return tid

    def is_person(self, tid) -> bool:
        return bool(self.con.execute("SELECT 1 FROM pix_tags WHERE id = ? AND person = 1", (tid,)).fetchone())

    def photos_with(self, tag_ids) -> dict:
        """{image id: path} of the visible photos carrying any of the tags (taken before the rows change)."""
        return _photos_with(self.con, tag_ids, self.roots)

    def rewrite(self, photos: dict, what: str) -> int:
        """These photos' sidecars are rewritten afterwards, and the edit log (each photo's own library's) says why.
        Returns how many of them are the current library's: the number the answer gives."""
        self.jobs = [(self.stamp, path, iid) for iid, path in photos.items()]
        whose = scope.library_of(list(photos))
        history.record([{"photo_id": iid, "action": "tag", "summary": what, "path": path, "library": whose.get(iid, libraries.current.get())}
                        for iid, path in photos.items()])
        self.shown = sum(1 for iid in photos if whose.get(iid) == libraries.current.get())
        return self.shown


def _op_icon(c: _Change, op: dict):
    """The photo shown for a tag. Allowed for people too: it changes
    no tag assignment or face data, only which picture represents the tag."""
    tid, photo = c.changeable(op), int(op.get("photo") or 0)
    if photo and not (c.con.execute("SELECT 1 FROM pix_photos WHERE id = ? AND status = 1", (photo,)).fetchone() and scope.photos([photo])):
        raise LibraryError("That photo is not in the library.")
    c.con.execute("UPDATE pix_tags SET cover_id = ? WHERE id = ?", (photo or None, tid))
    c.summary.update(id=tid, path=c.tree.full(tid), photo=photo, photos=0, sidecars=0)


def _op_person(c: _Change, op: dict):
    """A keyword tag made a person: it then shows under People, and faces can be named with it."""
    tid = c.changeable(op)
    if tid in c.tree.protected:
        raise LibraryError("That tag cannot be changed here.")
    if c.tree.subtree(tid) != [tid]:
        raise LibraryError(f"“{c.tree.full(tid)}” has tags inside it (a family or a group): only a single tag can be a person.")
    if c.is_person(tid):
        raise LibraryError(f"“{c.tree.full(tid)}” is already a person.")
    c.con.execute("UPDATE pix_tags SET person = 1 WHERE id = ?", (tid,))
    photos = c.photos_with([tid])  # their sidecars list it as a person now (a name-only face region)
    c.summary.update(id=tid, path=c.tree.full(tid), photos=c.rewrite(photos, f"Marked as a person: {c.tree.full(tid)}"))


def _op_notperson(c: _Change, op: dict):
    """A keyword tag marked as a person (when a face was once named with it, say): the mark goes, the tag and
    its photos stay. Refused while face boxes still carry the name."""
    tid = c.changeable(op)
    if tid in c.tree.protected:
        raise LibraryError("That tag cannot be changed here.")
    if not c.is_person(tid):
        raise LibraryError(f"“{c.tree.full(tid)}” is not marked as a person.")
    boxes = c.con.execute("SELECT count(*) FROM pix_faces WHERE person_id = ?", (tid,)).fetchone()[0]
    if boxes:
        raise LibraryError(f"{boxes} face {'box or suggestion carries' if boxes == 1 else 'boxes or suggestions carry'} the name “{c.tree.rows[tid]['name']}”: rename or remove those faces first.")
    c.con.execute("UPDATE pix_tags SET person = 0 WHERE id = ?", (tid,))
    # its photos' sidecars list it as a person (a name-only face region): rewritten as a plain keyword
    photos = c.photos_with([tid])
    c.summary.update(id=tid, path=c.tree.full(tid), photos=c.rewrite(photos, f"No longer a person: {c.tree.full(tid)}"))


def _op_merge(c: _Change, op: dict):
    """One person (or tag) entered twice ("Cynthia Hwang" and "Cynthia Wang"): everything on `id` moves to
    `into` (photos, face boxes, suggestions), then `id` goes. Nothing becomes an unknown face."""
    con, tree = c.con, c.tree
    src, dst = int(op.get("id") or 0), int(op.get("into") or 0)
    for t in (src, dst):
        c.editable(t)
    if src == dst:
        raise LibraryError("Choose two different tags.")
    if (src in tree.people) != (dst in tree.people):
        raise LibraryError("A person can only be merged with a person, and a keyword tag with a keyword tag.")
    if src in tree.people and not c.is_person(dst):
        raise LibraryError(f"“{tree.full(dst)}” is not a person.")
    if tree.subtree(src) != [src]:
        raise LibraryError(f"“{tree.full(src)}” has tags inside it; move them out first.")
    old, new = tree.full(src), tree.full(dst)
    photos = c.photos_with([src, *_under(con, [src])])  # with the tags people keep of their own under it: they move up (_lift)
    _lift(con, [src])
    images = [r[0] for r in con.execute("SELECT DISTINCT photo_id FROM pix_photo_tags WHERE tag_id = ?", (src,))]
    for img in images:
        con.execute("REPLACE INTO pix_photo_tags (photo_id, tag_id) VALUES (?,?)", (img, dst))
    con.execute("DELETE FROM pix_photo_tags WHERE tag_id = ?", (src,))
    # face boxes and suggestions: moved, unless `into` already has that very box on the photo
    for fid, img, x, y, w, h, state in con.execute("SELECT id, photo_id, x, y, w, h, state FROM pix_faces WHERE person_id = ?", (src,)).fetchall():
        if con.execute("SELECT 1 FROM pix_faces WHERE photo_id = ? AND person_id = ? AND x = ? AND y = ? AND w = ? AND h = ? AND state = ?",
                       (img, dst, x, y, w, h, state)).fetchone():
            con.execute("DELETE FROM pix_faces WHERE id = ?", (fid,))
        else:
            con.execute("UPDATE pix_faces SET person_id = ? WHERE id = ?", (dst, fid))
        c.merged_images.append(img)
    con.execute("UPDATE IGNORE pix_face_rejections SET tag_id = ? WHERE tag_id = ?", (dst, src))
    con.execute("DELETE FROM pix_face_rejections WHERE tag_id = ?", (src,))
    src_cover = con.execute("SELECT cover_id FROM pix_tags WHERE id = ?", (src,)).fetchone()[0]
    if src_cover and not con.execute("SELECT cover_id FROM pix_tags WHERE id = ?", (dst,)).fetchone()[0]:
        con.execute("UPDATE pix_tags SET cover_id = ? WHERE id = ?", (src_cover, dst))
    con.execute("DELETE FROM pix_tags WHERE id = ?", (src,))
    n = c.rewrite(photos, f"Merged: {old} → {new}")
    c.merged_images = list(dict.fromkeys(c.merged_images + list(photos)))
    c.summary.update(id=src, into=dst, path=old, new_path=new, photos=n)


def _op_add(c: _Change, op: dict):
    pid = int(op.get("parent") or 0)
    # a tag may be created under a family group, and a person directly under the People root
    # (the root is protected only against being renamed, moved or deleted)
    if pid:
        c.usable_parent(pid)
    name = _check_name(op.get("name"))
    c.free_name(pid, name)
    new_id = c.con.execute("INSERT INTO pix_tags (parent_id, name, owner_id) VALUES (?,?,?)", (pid, name, libraries.current.get())).lastrowid
    c.summary.update(id=new_id, path=(c.tree.full(pid) + "/" if pid else "") + name)


def _op_tree(c: _Change, op: dict):
    """rename, move or delete: the tag and everything under it. People too: faces name them by tag id, the
    sidecars' tag paths are rewritten afterwards, and a deleted person's faces stay on the photos as unnamed faces."""
    con, tree, kind = c.con, c.tree, op["op"]
    tid = int(op.get("id") or 0)
    c.editable(tid)
    sub = tree.subtree(tid)
    for t in sub:
        c.editable(t, "sub-tag")
    old_full = {t: tree.full(t) for t in sub}
    photos = c.photos_with([*sub, *_under(con, sub)])  # and under the tags people keep of their own below these: their paths change too
    if kind == "rename":
        name = _check_name(op.get("name"))
        c.free_name(tree.rows[tid]["pid"], name, ignore=tid)
        con.execute("UPDATE pix_tags SET name = ? WHERE id = ?", (name, tid))
        tree.rows[tid]["name"] = name
    elif kind == "move":
        pid = int(op.get("parent") or 0)
        if pid:
            c.usable_parent(pid, "destination tag")
            if pid in sub:
                raise LibraryError("A tag cannot be moved into itself or one of its own sub-tags.")
        if pid == tree.rows[tid]["pid"]:
            raise LibraryError("The tag is already there.")
        c.free_name(pid, tree.rows[tid]["name"], ignore=tid)
        con.execute("UPDATE pix_tags SET parent_id = ? WHERE id = ?", (pid, tid))
        tree.rows[tid]["pid"] = pid
    else:  # delete, children first
        _lift(con, sub)  # what people keep of their own under these stays theirs
        for t in reversed(sub):
            # a person's faces stay on the photos, without a name: boxes someone drew or confirmed are not thrown away
            for (img,) in con.execute("SELECT DISTINCT photo_id FROM pix_faces WHERE person_id = ?", (t,)).fetchall():
                photos.setdefault(img, None)
            con.execute("UPDATE pix_faces SET person_id = NULL, state = 'unknown' WHERE person_id = ?", (t,))
            con.execute("DELETE FROM pix_face_rejections WHERE tag_id = ?", (t,))
            con.execute("DELETE FROM pix_tags WHERE id = ?", (t,))
            con.execute("DELETE FROM pix_photo_tags WHERE tag_id = ?", (t,))
        c.deleted = list(sub)
        missing = [i for i, path in photos.items() if path is None]  # photos that only had a face box of the person, no tag
        found = {iid: c.roots[r][0] + rel.rstrip("/") + "/" + name for iid, r, rel, name in libdb.in_chunks(
            con, "SELECT i.id, a.root_id, a.path, i.name FROM pix_photos i JOIN pix_folders a ON a.id = i.folder_id WHERE i.status = 1 AND i.id IN ({ids})", missing)
            if r in c.roots}
        photos = {i: (path or found.get(i)) for i, path in photos.items() if path or found.get(i)}
    # the full tag list of every affected photo is rewritten afterwards
    what = f"Tag deleted: {old_full[tid]}" if kind == "delete" else f"Tag {'renamed' if kind == 'rename' else 'moved'}: {old_full[tid]} → {tree.full(tid)}"
    c.summary.update(id=tid, path=old_full[tid], new_path=None if kind == "delete" else tree.full(tid),
                     tags=len(sub), photos=c.rewrite(photos, what))


OPS = {"add": _op_add, "rename": _op_tree, "move": _op_tree, "delete": _op_tree,
       "icon": _op_icon, "notperson": _op_notperson, "person": _op_person, "merge": _op_merge}


def apply(op: dict, queue: bool = True) -> dict:
    """op: {op: add, parent, name} | {op: rename, id, name} | {op: move, id, parent} | {op: delete, id}
       | {op: icon, id, photo} | {op: notperson, id} | {op: person, id} | {op: merge, id, into}. Returns a summary including how many sidecar files will be updated."""
    kind = op.get("op")
    if kind not in OPS:
        raise LibraryError("Unknown tag operation.")
    if queue and pending_jobs():
        raise LibraryError("Sidecar files from the previous tag change are still being updated. Try again in a moment.")
    stamp = time.strftime("%Y%m%d-%H%M%S")

    with writes.write_transaction() as con:
        c = _Change(con, stamp)
        c.summary["op"] = kind
        OPS[kind](c, op)
    jobs, summary = c.jobs, c.summary

    summary.update(sidecars=c.shown)
    if kind == "merge":
        _after_merge(summary["id"], summary["into"], c.merged_images)
    elif kind == "delete":
        _after_delete(c.deleted)
    if queue and jobs:
        appstate.write(lambda c: c.executemany(
            "INSERT INTO pix_tag_rewrite_queue (op, path, photo_id) VALUES (?,?,?)", jobs))
        start_worker()
    elif not queue:
        summary["jobs"] = jobs
    return summary


def add_tags(full_paths: list) -> dict:
    """Create every tag path that does not exist yet ("Places/France/Paris" makes the missing parents too), in one
    transaction. Returns {full path: tag id} for every path, existing ones included."""
    out = {}
    with writes.write_transaction() as con:
        tree = _Tree(con)
        by_path = {tree.full(t): t for t in tree.rows}
        for full in sorted(set(full_paths)):  # parents before children
            parts = [p for p in full.split("/") if p]
            pid = 0
            for depth in range(1, len(parts) + 1):
                path = "/".join(parts[:depth])
                tid = by_path.get(path)
                if tid is None:
                    name = _check_name(parts[depth - 1])
                    if any(r["pid"] == pid and r["name"].lower() == name.lower() for r in tree.rows.values()):
                        raise LibraryError(f"A tag named “{name}” already exists there.")
                    tid = con.execute("INSERT INTO pix_tags (parent_id, name, owner_id) VALUES (?,?,?)", (pid, name, libraries.current.get())).lastrowid
                    tree.rows[tid] = {"pid": pid, "name": name}
                    by_path[path] = tid
                pid = tid
            out[full] = pid
    return out


def _after_delete(tags: list):
    """What ioPix keeps about deleted tags (people, mostly) goes with them: their places in People groups, their
    birth years, the faces kept as references for recognising them, and the suggestions dismissed for them."""
    def go(c):
        for t in ("pix_people_group_members", "pix_person_births", "pix_ai_person_references", "pix_dismissed_suggestions"):
            c.executemany(f"DELETE FROM {t} WHERE tag_id = ?", [(int(x),) for x in tags])
    if tags:
        appstate.write(go)


def _after_merge(src: int, dst: int, images: list):
    """What ioPix keeps about the merged tag follows it: People groups and face references; the sidecars'
    face regions are rewritten from the library (the tag lists through the queue, like any tag change)."""
    def go(c):
        for (gid,) in c.execute("SELECT group_id FROM pix_people_group_members WHERE tag_id = ?", (src,)).fetchall():
            if c.execute("SELECT 1 FROM pix_people_group_members WHERE group_id = ? AND tag_id = ?", (gid, dst)).fetchone():
                c.execute("DELETE FROM pix_people_group_members WHERE group_id = ? AND tag_id = ?", (gid, src))
            else:
                c.execute("UPDATE pix_people_group_members SET tag_id = ? WHERE group_id = ? AND tag_id = ?", (dst, gid, src))
        c.execute("UPDATE pix_ai_person_references SET tag_id = ? WHERE tag_id = ?", (dst, src))
    appstate.write(go)
    if images:
        from iopix.faces import facemgr  # lazy: faces.facemgr -> photos.tagmanager would be an import cycle
        facemgr.queue_sidecars(images)


def _run_group(op: str, rows: list):
    """rows: [(image id, photo path)]. Keep a copy of each sidecar under this operation's
    folder (on top of edits' own first-change backup), then write each photo's complete
    current tag list and its face regions (a renamed person's name is in the regions too)."""
    for _, p in rows:
        side = edits.sidecar_path(p)
        if not os.path.isfile(side):
            continue
        dst = OPS_BACKUP_DIR / op / edits.rel(side)
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(side, dst)
    res = facemgr.write_regions_many([i for i, _p in rows])
    failed = [i for i, v in res.items() if v != "written"]
    if failed:
        progress.setdefault("failed", []).extend(failed)


def start_worker():
    """Process queued sidecar rewrites in the background (safe to call repeatedly)."""
    if not edits.EXIFTOOL or not _worker_lock.acquire(blocking=False):
        return

    def run():
        try:
            progress.pop("failed", None)  # the outcome of the previous run, not this one
            progress.start(pending_jobs())
            while True:
                con = appstate.connect()
                try:
                    first = con.execute("SELECT op FROM pix_tag_rewrite_queue ORDER BY id LIMIT 1").fetchone()
                    if not first:
                        break
                    rows = con.execute("SELECT id, path, photo_id FROM pix_tag_rewrite_queue WHERE op = ? ORDER BY id LIMIT 200",
                                       tuple(first)).fetchall()
                finally:
                    con.close()
                try:
                    _run_group(first[0], [(r[2], r[1]) for r in rows])
                except Exception as e:  # leave the rows queued; they are retried on the next start
                    progress.fail(e)
                    break
                appstate.write(lambda c: c.executemany("DELETE FROM pix_tag_rewrite_queue WHERE id = ?", [(r[0],) for r in rows]))
                progress.step(len(rows))
            if OPS_BACKUP_DIR.exists():
                for old in sorted(p for p in OPS_BACKUP_DIR.iterdir() if p.is_dir())[:-KEEP_OPS]:
                    shutil.rmtree(old, ignore_errors=True)
        finally:
            progress.finish()
            _worker_lock.release()

    threading.Thread(target=contextvars.copy_context().run, args=(run,), name="tag-sidecars", daemon=True).start()
