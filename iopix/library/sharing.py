"""Photos of one's own for the family's library.

A person's library is theirs alone (iopix/libraries.py); what the family should have, they give. Somebody who may
change the family's library (an editor, an admin) gives a photo directly: the family gets a copy, in the folder an
import would put it in, and with "move" the original leaves their own library for its trash. Anybody else offers:
the photo waits, shown to the family's editors and to nobody else, until one of them accepts (it is then given as
above, in their name) or declines.

What goes along is what the library holds about the photo: date, place, rating, title, caption, the family's tags
on it, the faces and the family's people named on them. What is the giver's alone does not: their own tags, and the
names of people only they have (those faces arrive unnamed). The copy's sidecar is written from the library, so it
never carries any of that either.

Everything here runs for the giver's library (libraries.current is the giver's); the family's side of each step is
entered explicitly.
"""
import hashlib
import logging
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from iopix import events, libraries
from iopix.data import appdb, index
from iopix.faces import facemgr
from iopix.library import db as libdb, tables, writes
from iopix.library.db import LibraryError, in_chunks
from iopix.photos import edits, folders, history, importer, organize

log = logging.getLogger("iopix.library.sharing")
MODES = ("copy", "move")
# a photo's rows that go with it as they are (the photo's own row, its tags and its faces are copied apart, below)
_WITH_IT = ("pix_photo_camera", "pix_photo_positions", "pix_photo_video", "pix_photo_credits", "pix_photo_properties")
_NOT_COPIED = {"id", "folder_id", "name", "status"}
GIVEN_FROM = "given_from"  # pix_photo_properties of a copy in the family's library: the number of the photo it was given from
# How many offers wait, and how many each owner's page lists: every open page asks with each look at the status, so
# the numbers are kept, and counted again only once an offer changed (here, or with a photo deleted for good or a
# library taken out: events.offers_changed).
_counts: dict = {}  # None: the offers that wait; an account's id: the offers of theirs -> how many
_counts_lock = threading.Lock()
_counts_turn = [0]  # one more with every change: a count that was under way while offers changed is not kept


def _changed():
    with _counts_lock:
        _counts.clear()
        _counts_turn[0] += 1


events.on("offers", _changed)


def _counted(who, sql: str, params: tuple = ()) -> int:
    with _counts_lock:
        if who in _counts:
            return _counts[who]
        turn = _counts_turn[0]
    try:
        with appdb.reader() as con:
            n = int(con.execute(sql, params).fetchone()[0])
    except (*appdb.Error, OSError):  # the status answers all the same: it is what says the database is away
        return 0
    with _counts_lock:
        if turn == _counts_turn[0]:
            _counts[who] = n
    return n


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _cols(table: str, but=()) -> str:
    return ", ".join(c for c, _type in tables.TABLES[table][0] if c not in but)


def _copy_rows(con, source: int, folder: int, name: str) -> tuple:
    """The family's row for a copy of `source`, with what the library holds about it; (new id, whether something of
    the giver's own was left behind: a tag, or a name on a face)."""
    cols = _cols("pix_photos", _NOT_COPIED)
    new = con.execute(f"INSERT INTO pix_photos (folder_id, name, status, {cols}) SELECT ?, ?, 1, {cols} FROM pix_photos WHERE id = ?",
                      (folder, name, source)).lastrowid
    for table in _WITH_IT:
        cols = _cols(table, {"photo_id"})
        con.execute(f"INSERT INTO {table} (photo_id, {cols}) SELECT ?, {cols} FROM {table} WHERE photo_id = ?", (new, source))
    con.execute("INSERT INTO pix_photo_tags (photo_id, tag_id) SELECT ?, pt.tag_id FROM pix_photo_tags pt JOIN pix_tags t ON t.id = pt.tag_id "
                "WHERE pt.photo_id = ? AND t.owner_id = 0", (new, source))
    con.execute("INSERT INTO pix_faces (photo_id, person_id, x, y, w, h, state) "
                "SELECT ?, CASE WHEN t.owner_id = 0 THEN f.person_id END, f.x, f.y, f.w, f.h, "
                "CASE WHEN f.person_id IS NOT NULL AND (t.id IS NULL OR t.owner_id != 0) THEN 'unknown' ELSE f.state END "
                "FROM pix_faces f LEFT JOIN pix_tags t ON t.id = f.person_id WHERE f.photo_id = ?", (new, source))
    # where the copy came from: a photo given once is not given twice, even when its copy's file was rewritten since
    con.execute("DELETE FROM pix_photo_properties WHERE photo_id = ? AND property = ?", (new, GIVEN_FROM))
    con.execute("INSERT INTO pix_photo_properties (photo_id, property, value) VALUES (?, ?, ?)", (new, GIVEN_FROM, str(int(source))))
    own = con.execute("SELECT (SELECT count(*) FROM pix_photo_tags pt JOIN pix_tags t ON t.id = pt.tag_id WHERE pt.photo_id = ? AND t.owner_id != 0) + "
                      "(SELECT count(*) FROM pix_faces f JOIN pix_tags t ON t.id = f.person_id WHERE f.photo_id = ? AND t.owner_id != 0)", (source, source)).fetchone()[0]
    return new, bool(own)


def _given(ids: list) -> dict:
    """{photo of a library of someone's own: its copy in the family's library}, for the copies still there."""
    with libdb.reader() as con:
        return {int(src): copy for copy, src in in_chunks(
            con, "SELECT pp.photo_id, pp.value FROM pix_photo_properties pp JOIN pix_photos p ON p.id = pp.photo_id AND p.status = 1 "
                 "WHERE pp.property = ? AND pp.value IN ({ids})", [str(int(i)) for i in ids], params_before=(GIVEN_FROM,))}


def _taken(con, ids: list) -> dict:
    return {pid: (str(when)[:19].replace(" ", "T") if when else None, int(cat or 1))
            for pid, when, cat in in_chunks(con, "SELECT id, taken_at, category FROM pix_photos WHERE id IN ({ids})", ids)}


def to_family(ids: list, move: bool = False, giver: str = "") -> dict:
    """Give these photos of the current library (a person's own) to the family's. Returns {given: [{id, copy}],
    skipped: [{id, reason, duplicate_of?}], failed: [{id, error}], trashed: [ids]}: `copy` is the photo the family
    has now; with `move` the originals of the given ones are in the giver's trash."""
    owner = libraries.current.get()
    if owner == libraries.FAMILY:
        raise LibraryError("These photos are in the family's library already.")
    if not edits.available():
        raise LibraryError("Changes to the library are turned off (EDITING=0)")
    with libdb.reader() as con:
        rows = organize._rows(con, ids)
        taken = _taken(con, [r["id"] for r in rows])
    given, skipped, failed = [], [], [{"id": int(i), "error": "not in this library"} for i in ids if int(i) not in {r["id"] for r in rows}]
    made = []  # (source row, new id, path, something of the giver's own left behind)
    with libraries.use(libraries.FAMILY):
        root = importer.root_folder()
        before = _given([r["id"] for r in rows])
        for r in rows:
            try:
                if r["id"] in before:
                    skipped.append({"id": r["id"], "reason": "already in the family's library", "duplicate_of": before[r["id"]]})
                    continue
                if not os.path.isfile(r["path"]):
                    raise LibraryError("the file is not on disk")
                have = importer.present([{"size": os.path.getsize(r["path"]), "sha256": _sha256(r["path"])}])
                if have:
                    skipped.append({"id": r["id"], "reason": "already in the family's library", "duplicate_of": have[0]["id"]})
                    continue
                when, _category = taken.get(r["id"], (None, 1))
                rel = importer.folder_for(when or time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(r["path"]))))
                folder = importer.ensure_folder(rel, root)
                target = root["dir"] / rel.strip("/")
                final = folders.free_name(target, r["name"])
                dst = target / final
                shutil.copy2(r["path"], dst)
                try:
                    with writes.write_transaction() as con:
                        new, own = _copy_rows(con, r["id"], folder, final)
                except BaseException:
                    Path(dst).unlink(missing_ok=True)  # the library refused: no file without its row
                    raise
                importer.make_sidecar(str(dst))
                made.append((r, new, str(dst), own, rel))
            except (OSError, LibraryError) as e:
                failed.append({"id": r["id"], "error": str(e)})
        if made:
            importer.sidecars_from_db([m[1] for m in made])  # date, place, rating, words, the family's tags and people: from the library
            theirs = [m[1] for m in made if m[3]]
            if theirs:  # the file itself may carry the giver's own tags and names (written into it earlier): never the family's copy
                facemgr.write_regions_many(theirs, files=True, sidecars=False)
            history.record([{"photo_id": new, "action": "added", "path": dst,
                             "summary": f"From {giver}'s own library, into {rel}" if giver else f"From a library of someone's own, into {rel}"}
                            for _r, new, dst, _own, rel in made])
            events.after_write()
    given = [{"id": r["id"], "copy": new} for r, new, _dst, _own, _rel in made]
    trashed = []
    if move and given:
        out = organize.trash([g["id"] for g in given])
        trashed = list(out.get("trashed", []))
        failed += [{"id": f["id"], "error": f"given, but the original stays: {f['error']}"} for f in out.get("failed", [])]
        events.after_write()
    log.info("%d photos of account %s given to the family's library (%s), %d skipped, %d failed", len(given), owner, "moved" if move else "copied", len(skipped), len(failed))
    return {"given": given, "skipped": skipped, "failed": failed, "trashed": trashed}


# ---- offers: from those who may not change the family's library themselves ------------------------------------------

def offer(ids: list, mode: str = "copy") -> dict:
    """These photos of the current library (a person's own) wait for one of the family's editors: {offered: [ids]}.
    A photo already waiting keeps its offer (its mode is updated)."""
    owner = libraries.current.get()
    if owner == libraries.FAMILY:
        raise LibraryError("These photos are in the family's library already.")
    if mode not in MODES:
        raise ValueError("mode is copy or move")
    here = index.photo_ids()
    ids = [int(i) for i in dict.fromkeys(ids) if int(i) in here]
    now = int(time.time())
    with appdb.writer() as con:
        waiting = {r[0] for r in in_chunks(con, "SELECT photo_id FROM pix_offers WHERE state = 'pending' AND photo_id IN ({ids})", ids)} if ids else set()
        con.executemany("UPDATE pix_offers SET mode = ? WHERE photo_id = ? AND state = 'pending'", [(mode, i) for i in ids if i in waiting])
        con.executemany("INSERT INTO pix_offers (photo_id, owner_id, mode, state, offered_at) VALUES (?, ?, ?, 'pending', ?)",
                        [(i, owner, mode, now) for i in ids if i not in waiting])
    _changed()
    return {"offered": ids}


def _facts(owner: int, ids: list) -> dict:
    """{photo: {name, w, h, video, taken}} from the owner's index, for the photos still there."""
    if not libraries.index_path(owner).exists():
        return {}
    con = index.open_index(libraries.index_path(owner))
    try:
        return {r[0]: {"name": r[1], "w": r[2], "h": r[3], "video": r[4], "taken": r[5]}
                for r in in_chunks(con, "SELECT id, name, w, h, video, taken FROM photos WHERE id IN ({ids})", ids)}
    finally:
        con.close()


def waiting() -> list:
    """For the family's editors: every offer that waits, oldest first, with what its page shows of the photo:
    [{id, photo, owner, mode, at, name, w, h, video, taken}]. An offer whose photo has left its owner's library
    since is dropped."""
    with appdb.reader() as con:
        rows = [tuple(r) for r in con.execute("SELECT id, photo_id, owner_id, mode, offered_at FROM pix_offers WHERE state = 'pending' ORDER BY offered_at, id")]
    by_owner = {}
    for r in rows:
        by_owner.setdefault(r[2], []).append(r[1])
    facts = {owner: _facts(owner, ids) for owner, ids in by_owner.items()}
    gone = [r[0] for r in rows if r[1] not in facts[r[2]]]
    if gone:
        with appdb.writer() as con:
            con.executemany("DELETE FROM pix_offers WHERE id = ?", [(i,) for i in gone])
        _changed()
    return [{"id": oid, "photo": pid, "owner": owner, "mode": mode, "at": at, **facts[owner][pid]} for oid, pid, owner, mode, at in rows if pid in facts[owner]]


def count() -> int:
    """How many offers wait (the badge the family's editors see)."""
    return _counted(None, "SELECT count(*) FROM pix_offers WHERE state = 'pending'")


def listed() -> int:
    """How many offers of their own the owner's page lists (in their own library)."""
    owner = libraries.current.get()
    return _counted(owner, "SELECT count(*) FROM pix_offers WHERE owner_id = ?", (owner,))


def mine() -> list:
    """For the owner, in their own library: what they offered and what became of it, newest first:
    [{id, photo, mode, state, at, decided_at, by, copy}]."""
    with appdb.reader() as con:
        return [{"id": r[0], "photo": r[1], "mode": r[2], "state": r[3], "at": r[4], "decided_at": r[5], "by": r[6], "copy": r[7]}
                for r in con.execute("SELECT id, photo_id, mode, state, offered_at, decided_at, decided_by, result_id FROM pix_offers "
                                     "WHERE owner_id = ? ORDER BY offered_at DESC, id DESC LIMIT 500", (libraries.current.get(),))]


def get(offer_id: int) -> dict:
    """A waiting offer: {id, photo, owner, mode}; LibraryError when there is none."""
    with appdb.reader() as con:
        r = con.execute("SELECT id, photo_id, owner_id, mode FROM pix_offers WHERE id = ? AND state = 'pending'", (int(offer_id),)).fetchone()
    if not r:
        raise LibraryError("That offer is no longer waiting.")
    return {"id": r[0], "photo": r[1], "owner": r[2], "mode": r[3]}


def photo_row(offer_id: int, cols: str) -> dict:
    """The index row of the photo a waiting offer is about, for the pictures an editor is shown of it."""
    o = get(offer_id)
    con = index.open_index(libraries.index_path(o["owner"]))
    try:
        con.row_factory = sqlite3.Row
        row = con.execute(f"SELECT {cols} FROM photos WHERE id = ?", (o["photo"],)).fetchone()
    finally:
        con.close()
    if not row:
        raise LibraryError("That photo is no longer in its owner's library.")
    return dict(row)


def decide(offer_id: int, accept: bool, giver: str = "") -> dict:
    """An editor's answer to an offer. Accepted: the photo is given (to_family, in the editor's name, as its owner
    asked: copied or moved). Returns {state, given?, skipped?, failed?}."""
    o = get(offer_id)
    out, state, copy = {}, "declined", None
    if accept:
        with libraries.use(o["owner"]):
            out = to_family([o["photo"]], move=o["mode"] == "move", giver=giver)
        if out["failed"] and not out["given"]:
            return {"state": "pending", **out}  # it still waits: the page says what went wrong
        state = "accepted"
        copy = out["given"][0]["copy"] if out["given"] else (out["skipped"][0].get("duplicate_of") if out["skipped"] else None)
    with appdb.writer() as con:
        con.execute("UPDATE pix_offers SET state = ?, decided_at = ?, decided_by = ?, result_id = ? WHERE id = ? AND state = 'pending'",
                    (state, int(time.time()), history.actor(), copy, o["id"]))
    _changed()
    return {"state": state, **out}


def withdraw(ids: list) -> int:
    """The owner, in their own library: these offers of theirs are taken back (waiting ones) or cleared from the
    list (answered ones). How many."""
    owner, ids = libraries.current.get(), [int(i) for i in ids]
    with appdb.writer() as con:
        theirs = [r[0] for r in in_chunks(con, "SELECT id FROM pix_offers WHERE owner_id = ? AND id IN ({ids})", ids, params_before=(owner,))] if ids else []
        con.executemany("DELETE FROM pix_offers WHERE id = ?", [(i,) for i in theirs])
    _changed()
    return len(theirs)
