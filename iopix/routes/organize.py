"""Organizing the library: lossless edits, trash, move and rename, delete, folders, upload, import and the share target."""
import contextvars
import logging
import os
import re

from fastapi import APIRouter
from fastapi import HTTPException
from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from iopix import access, config, events, libraries, thumbs, users
from iopix.library import scope, writes
from iopix.photos import deletion, edits, folders, importer, lossless, organize, versions
from iopix.data import index
from iopix.guards import run_organize
from iosuite_shared.http import json_body
from iopix.http import IMG_CACHE, here
from iopix.runtime import CACHES, DB_ERRORS, db
import secrets
import threading
from iopix.library.db import chunked


def _rebuild_soon():
    """The index catches up in the background: the answer goes out as soon as the files and the library's rows are
    done (a rebuild takes seconds on a large library), and the page shows the change at once on its own."""
    libraries.thread(events.after_write, name="rebuild-after-write").start()


router = APIRouter()

@router.post("/api/photos/transform", dependencies=[access.keeper_write])
async def api_photos_transform(request: Request):
    """Body {ids, op: right|left|180|fliph|flipv}: turn or flip photos without loss (JPEG pixels with jpegtran,
    otherwise the orientation flag); face regions turn with them; each is in the change log with Undo."""
    if not edits.available():
        raise HTTPException(403, "Editing is turned off (EDITING=0 or no exiftool)")
    body = await json_body(request)
    ids = await here(scope.photos, (body.get("ids") or [])[:500])
    op = str(body.get("op") or "")
    if not ids or op not in lossless.OPS:
        raise HTTPException(400, "ids and op (right, left, 180, fliph, flipv) are needed")
    try:
        r = await run_in_threadpool(lossless.transform, ids, op)
    except writes.LibraryError as e:
        raise HTTPException(409, str(e))
    if r["done"]:
        await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/adjust", dependencies=[access.keeper_write])
async def api_photo_adjust(request: Request):
    """Body {id, exposure, contrast, saturation, warmth, angle, autolevel}: save an adjusted copy as a new version
    (name_v1.jpg beside it, linked to it as a version); the original is not changed."""
    if not edits.available():
        raise HTTPException(403, "Editing is turned off (EDITING=0 or no exiftool)")
    body = await json_body(request)
    pid = await here(scope.photo, body.get("id") or 0)
    try:
        r = await run_in_threadpool(versions.adjust, pid, body)
    except writes.LibraryError as e:
        raise HTTPException(400, str(e))
    except (OSError, ValueError) as e:
        raise HTTPException(500, f"The version could not be saved: {e}")
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/crop", dependencies=[access.keeper_write])
async def api_photos_crop(request: Request):
    """Body {id, rect: [x, y, w, h]} in upright pixels: crop the file (JPEG without loss via jpegtran; PNG, TIFF,
    WebP re-saved), faces shifted or dropped with it, a copy kept for Undo."""
    if not edits.available():
        raise HTTPException(403, "Editing is turned off (EDITING=0 or no exiftool)")
    body = await json_body(request)
    rect = body.get("rect")
    if not body.get("id") or not isinstance(rect, list) or len(rect) != 4:
        raise HTTPException(400, "id and rect [x, y, w, h] are needed")
    pid = await here(scope.photo, body["id"])
    try:
        r = await run_in_threadpool(lossless.crop, pid, rect)
    except writes.LibraryError as e:
        raise HTTPException(400, str(e))
    except (*DB_ERRORS, ValueError) as e:
        raise HTTPException(500, f"The crop failed: {e}")
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/trash", dependencies=[access.keeper_write])
async def api_photos_trash(request: Request):
    """Body {ids}: move the photos to the trash of their library folder; restorable."""
    body = await json_body(request)
    ids = await here(scope.photos, (body.get("ids") or [])[:20000])
    if not ids:
        raise HTTPException(400, "Choose photos")
    if body.get("background"):
        return await run_in_threadpool(_trash_in_background, ids)
    r = await run_in_threadpool(run_organize, organize.trash, ids)
    _rebuild_soon()
    return r


@router.post("/api/duplicates/keep", dependencies=[access.keeper_write])
async def api_duplicates_keep(request: Request):
    """Body {sets: [{keep: id, drop: [ids]}]}: of the copies of one file, keep one and move the others to the trash.
    Each copy is compared with the one kept byte for byte first; one that differs stays, listed in different."""
    sets = (await json_body(request)).get("sets")
    if not isinstance(sets, list) or not sets or not all(isinstance(s, dict) and s.get("keep") and isinstance(s.get("drop"), list) for s in sets):
        raise HTTPException(400, "Choose the copy to keep and the copies to move to the trash")
    try:
        clean = [{"keep": int(s["keep"]), "drop": [int(i) for i in s["drop"]][:1000]} for s in sets[:2000]]
    except (TypeError, ValueError):
        raise HTTPException(400, "Photos are named by their numbers")
    ours = set(await here(scope.photos, [i for s in clean for i in (s["keep"], *s["drop"])]))
    clean = [{"keep": s["keep"], "drop": [i for i in s["drop"] if i in ours]} for s in clean if s["keep"] in ours]
    r = await run_in_threadpool(run_organize, organize.keep_one, clean)
    _rebuild_soon()
    return r


TRASH_JOBS: dict = {}  # job -> {"done": Event, "result": {trashed, gone, failed}, "library": whose}; the last few only


def _trash_in_background(ids: list) -> dict:
    """{background: true}: the photos leave every page at once (out of the index and its caches) and the answer goes
    out; moving the files and writing the library's rows happen after, then the index catches up. The result (for Undo,
    and any photo that could not be moved, which comes back) is GET /api/photos/trash/{job}."""
    index.drop_photos(ids)
    for c in CACHES:
        c.cache_clear()
    job = secrets.token_hex(6)
    TRASH_JOBS[job] = {"done": threading.Event(), "result": None, "library": libraries.current.get()}
    for old in list(TRASH_JOBS)[:-50]:
        TRASH_JOBS.pop(old, None)

    def work():
        try:
            r = run_organize(organize.trash, ids)
        except HTTPException as e:
            r = {"trashed": [], "gone": [], "failed": [{"id": i, "error": e.detail} for i in ids]}
        except Exception as e:  # the cause goes to the log; the photos come back
            logging.getLogger("iopix.photos.organize").exception("moving photos to the trash failed")
            r = {"trashed": [], "gone": [], "failed": [{"id": i, "error": str(e)} for i in ids]}
        index.HIDDEN.difference_update(f["id"] for f in r["failed"])  # not moved: back at once
        index.HIDDEN.release(ids)  # moved: hidden until a build that starts after this moment is in (its rows know the move)
        TRASH_JOBS[job]["result"] = r
        TRASH_JOBS[job]["done"].set()
        events.after_write()  # the photos that could not be moved come back
    threading.Thread(target=contextvars.copy_context().run, args=(work,), name="trash", daemon=True).start()
    return {"job": job, "queued": ids}


@router.get("/api/photos/trash/{job}", dependencies=[access.keeper])
async def api_photos_trash_job(job: str, wait: float = 0):
    """How a background move to the trash went: {done, trashed, gone, failed}; wait (seconds, at most 30) holds the
    answer until it is done."""
    j = TRASH_JOBS.get(job)
    if not j or j["library"] != libraries.current.get():
        raise HTTPException(404, "No such job")
    if wait > 0:
        await run_in_threadpool(j["done"].wait, min(wait, 30))
    return {"done": j["done"].is_set(), **(j["result"] or {})}


@router.get("/api/trash", dependencies=[access.keeper])
def api_trash():
    """What is in the trash of the library (of each of its folders), newest first."""
    items = organize.listing()
    return {"items": items, "bytes": sum(i["size"] for i in items)}


@router.get("/api/trash/thumb", dependencies=[access.keeper])
def api_trash_thumb(id: int):
    """A thumbnail of a photo in the trash."""
    item = next(iter(organize.listing([id])), None)
    if not item or not item["exists"]:
        raise HTTPException(404)
    import hashlib
    key = hashlib.sha1(f"{item['trash']}:{os.path.getmtime(item['trash'])}".encode()).hexdigest()[:16]
    dst = config.CACHE_DIR / "t" / "trash" / f"{key}.jpg"
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if item["name"].rsplit(".", 1)[-1].lower() in folders.VIDEO_EXT:
                if not thumbs.video_frame(item["trash"], dst, 360, None):
                    raise HTTPException(404)
            else:
                im, icc = thumbs.open_oriented(item["trash"], 540, 360)
                im.thumbnail((540, 360))
                thumbs.save(im, dst, 76, icc)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(404)
    return FileResponse(dst, media_type="image/jpeg", headers=IMG_CACHE)


@router.post("/api/trash/restore", dependencies=[access.keeper_write])
async def api_trash_restore(request: Request):
    """Body {ids: [photo ids]}: put those photos back where they were."""
    ids = await here(scope.photos, ((await json_body(request)).get("ids") or [])[:20000])
    r = await run_in_threadpool(run_organize, organize.restore, ids)
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/trash/empty", dependencies=[access.keeper_write])
async def api_trash_empty(request: Request):
    """Body {ids: [photo ids]} or {all: true}: delete those trash entries for good."""
    body = await json_body(request)
    ids = None if body.get("all") is True else await here(scope.photos, (body.get("ids") or [])[:20000])
    if ids is not None and not ids:
        raise HTTPException(400, "Choose what to delete")
    r = await run_in_threadpool(run_organize, organize.empty, ids)
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/move", dependencies=[access.keeper_write])
async def api_photos_move(request: Request):
    """Body {ids, album}: move the photos (and their sidecars) into that folder; ids and everything attached stay."""
    body = await json_body(request)
    ids = await here(scope.photos, (body.get("ids") or [])[:20000])
    if not ids or body.get("album") is None:
        raise HTTPException(400, "Choose photos and a folder")
    r = await run_in_threadpool(run_organize, organize.move_photos, ids, await here(scope.folder, body["album"]))
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/rename", dependencies=[access.keeper_write])
async def api_photos_rename(request: Request):
    """Body {id, name}: a new file name (the extension stays)."""
    body = await json_body(request)
    r = await run_in_threadpool(run_organize, organize.rename_photo, await here(scope.photo, body.get("id") or 0), str(body.get("name") or ""))
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/folders/{album_id}/properties", dependencies=[access.keeper_write])
async def api_folder_properties(album_id: int, request: Request):
    """Body {caption?, date?, category?, icon?}: the folder's properties (its caption, date, category and cover photo)."""
    body = await json_body(request)
    await here(scope.folder, album_id)
    if body.get("icon") is not None:
        await here(scope.photo, body["icon"])
    try:
        r = await run_in_threadpool(folders.set_properties, album_id, {k: body[k] for k in ("caption", "date", "category", "icon") if k in body})
    except writes.LibraryError as e:
        raise HTTPException(400, str(e))
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/rename-pattern", dependencies=[access.keeper_write])
async def api_photos_rename_pattern(request: Request):
    """Body {ids, pattern: date|date-name|date-seq}: rename the files by the date they were taken (ids kept, undo per photo)."""
    body = await json_body(request)
    ids = await here(scope.photos, (body.get("ids") or [])[:2000])
    if not ids:
        raise HTTPException(400, "No photos")
    r = await run_in_threadpool(run_organize, organize.rename_by_pattern, ids, str(body.get("pattern") or ""))
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/folders/{album_id}/rename", dependencies=[access.keeper_write])
async def api_folder_rename(album_id: int, request: Request):
    """Body {name}: rename the folder on disk and in the database (subfolders follow)."""
    body = await json_body(request)
    r = await run_in_threadpool(run_organize, organize.rename_folder, await here(scope.folder, album_id), str(body.get("name") or ""))
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/folders/{album_id}/move", dependencies=[access.keeper_write])
async def api_folder_move(album_id: int, request: Request):
    """Body {parent}: move the folder (with everything in it) under another folder of the same library folder."""
    body = await json_body(request)
    r = await run_in_threadpool(run_organize, organize.move_folder, await here(scope.folder, album_id), await here(scope.folder, body.get("parent") or 0))
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/photos/delete", dependencies=[access.keeper_write])
async def api_photos_delete(request: Request):
    """Body: {ids, confirm: true}. Deletes the photos for good: a copy of the files and sidecars
    first (data/deleted-photos), then the library's rows, the files and sidecars,
    and everything ioPix keeps about them. Editors and admins only; refused in read-only mode."""
    body = await json_body(request)
    if body.get("confirm") is not True:
        raise HTTPException(400, "Deleting needs confirmation")
    ids = [int(i) for i in body.get("ids") or []][:20000]
    if not ids:
        raise HTTPException(400, "Choose photos to delete")
    con = db()
    try:
        photos = []
        for part in chunked(ids, 500):
            chunk = ",".join(map(str, part))
            tags = {}
            for pid, full in con.execute(f"SELECT pt.photo_id, t.full FROM photo_tags pt JOIN tags t ON t.id = pt.tag_id WHERE pt.photo_id IN ({chunk})"):
                tags.setdefault(pid, []).append(full)
            for r in con.execute(f"SELECT id, path, name, hash, size, taken, rating, title, caption FROM photos WHERE id IN ({chunk})"):
                photos.append({**dict(r), "tags": tags.get(r["id"], [])})
    finally:
        con.close()
    try:
        result = await run_in_threadpool(deletion.delete, photos)
    except writes.LibraryError as e:
        raise HTTPException(409, str(e))
    except DB_ERRORS as e:
        raise HTTPException(500, f"The deletion failed and was rolled back: {e}")
    await run_in_threadpool(events.after_write)
    return result



@router.get("/api/folders", dependencies=[access.public])
def api_folders():
    """Every folder as a tree, empty ones included, with the item counts where the index has them."""
    try:
        rows = folders.list_all()
    except Exception as e:
        raise HTTPException(503, f"Could not read the folder list: {e}")
    con = db()
    try:
        counts = {r[0]: (r[1], r[2]) for r in con.execute("SELECT id, n, n_all FROM albums")}
    finally:
        con.close()
    for r in rows:
        r["n"], r["nAll"] = counts.get(r["id"], (0, 0))
    return {"folders": rows, "canManage": edits.available()}


@router.post("/api/folders", dependencies=[access.keeper_write])
async def api_folder_create(request: Request):
    """Body: {parent: folder id, name}. A new folder: the directory and its row in the library."""
    if not (edits.available()):
        raise HTTPException(403, "Creating folders is turned off (EDITING=0)")
    body = await json_body(request)
    try:
        result = await run_in_threadpool(folders.create, await here(scope.folder, body.get("parent") or 0), str(body.get("name", "")))
    except writes.LibraryError as e:
        raise HTTPException(400, str(e))
    except (*DB_ERRORS, ValueError) as e:
        raise HTTPException(500, f"The change failed and was rolled back: {e}")
    events.kick()
    return result


@router.get("/api/import/layouts", dependencies=[access.keeper])
def api_import_layouts():
    """The folder layouts an import can use, and the one in use."""
    # patterns: apps may send their own folder pattern ({yyyy}/{yyyy}{mm}, Uploads...) instead of a layout key
    return {"layouts": importer.layouts(), "layout": importer.layout(), "patterns": True}


async def _uploads(request: Request):
    """The multipart form of an upload and its `files` (the open upload files, spooled to disk by Starlette)."""
    if not (edits.available()):
        raise HTTPException(403, "Imports are turned off (EDITING=0)")
    form = await request.form()
    ups = [f for f in form.getlist("files") if hasattr(f, "filename")]
    if not ups:
        raise HTTPException(400, "No files")
    if any((f.size or 0) > 2 * 1024 ** 3 for f in ups):
        raise HTTPException(413, "Files over 2 GB cannot be uploaded this way")
    return form, [(f.filename, f.file) for f in ups[:500]]


@router.post("/api/import", dependencies=[access.keeper_write])
async def api_import_now(request: Request):
    """One request (the apps' background uploads): multipart `files` plus `layout` or `pattern` and `duplicates`
    ('skip', the default, or 'import'), staged and imported at once. Returns what a run returns: {added, skipped}."""
    form, files = await _uploads(request)
    try:
        key = _layout_or_pattern(str(form.get("layout") or ""), str(form.get("pattern") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        token = await run_in_threadpool(importer.stage, files, None)
    except (writes.LibraryError, ValueError) as e:
        raise HTTPException(400, str(e))
    try:
        r = await run_in_threadpool(importer.run, token, key, None, str(form.get("duplicates") or "") != "import")
    except writes.LibraryError as e:
        await run_in_threadpool(importer.discard, token)  # nothing was imported: the app sends the files again
        raise HTTPException(400, str(e))
    except (*DB_ERRORS, ValueError) as e:
        raise HTTPException(500, f"The import failed and was rolled back: {e}")
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/import/check", dependencies=[access.keeper_write])
async def api_import_check(request: Request):
    """Body {files: [{size, sha256}]}: which of them the library already has, by the import's duplicate test (the
    same size, then the same SHA-256 of the whole file). Returns {present: [{sha256, id}]}."""
    body = await json_body(request)
    files = body.get("files") if isinstance(body, dict) else None
    if not isinstance(files, list) or len(files) > 5000:
        raise HTTPException(400, "Send {files: [{size, sha256}]}, at most 5000")
    for f in files:
        if not (isinstance(f, dict) and isinstance(f.get("size"), int) and f["size"] >= 0
                and isinstance(f.get("sha256"), str) and re.fullmatch(r"[0-9a-fA-F]{64}", f["sha256"])):
            raise HTTPException(400, "Each file needs its size in bytes and the SHA-256 of its contents (64 hex digits)")
    return {"present": await run_in_threadpool(importer.present, files)}


@router.post("/api/import/stage", dependencies=[access.keeper_write])
async def api_import_stage(request: Request):
    """Multipart `files` (and an optional `token` to add to an import started earlier): the files are kept
    aside and looked at; nothing goes into the library yet. Returns the plan."""
    form, files = await _uploads(request)
    token = str(form.get("token") or "") or None
    try:
        token = await run_in_threadpool(importer.stage, files, token)
        return await run_in_threadpool(importer.plan, token, _layout_or_pattern(str(form.get("layout") or ""), str(form.get("pattern") or "")))
    except (writes.LibraryError, ValueError) as e:
        raise HTTPException(400, str(e))


def _layout_or_pattern(layout: str, pattern: str):
    """What an import request asks for: a layout key, or (for apps) a folder pattern of its own; ValueError when the
    pattern is not usable."""
    if pattern:
        return importer.check_pattern(pattern)
    return layout if layout in importer.LAYOUTS else None


@router.get("/api/import/{token}", dependencies=[access.keeper])
def api_import_plan(token: str, layout: str = None, pattern: str = None):
    """The plan for a layout key, or for a folder pattern of the app's own (?pattern={yyyy}/{yyyy}{mm})."""
    try:
        key = _layout_or_pattern(layout or "", pattern or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        return importer.plan(token, key)
    except writes.LibraryError as e:
        raise HTTPException(404, str(e))


@router.post("/api/import/{token}/run", dependencies=[access.keeper_write])
async def api_import_run(token: str, request: Request):
    """Body {layout?, pattern?, include?: [names], duplicates?: 'skip'|'import', remember?: bool}: import the staged
    files. `pattern` (apps): a folder pattern of their own instead of a layout, see importer.check_pattern."""
    if not (edits.available()):
        raise HTTPException(403, "Imports are turned off (EDITING=0)")
    body = await json_body(request) if (await request.body()) else {}
    try:
        key = _layout_or_pattern(str(body.get("layout") or ""), str(body.get("pattern") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if key in importer.LAYOUTS and body.get("remember") and users.is_admin(request.state.user):
        importer.set_layout(key)
    try:
        r = await run_in_threadpool(importer.run, token, key, body.get("include"), body.get("duplicates") != "import")
    except writes.LibraryError as e:
        raise HTTPException(400, str(e))
    except (*DB_ERRORS, ValueError) as e:
        raise HTTPException(500, f"The import failed and was rolled back: {e}")
    await run_in_threadpool(events.after_write)
    return r


@router.post("/api/import/{token}/discard", dependencies=[access.keeper_write])
def api_import_discard(token: str):
    try:
        importer.discard(token)
    except writes.LibraryError as e:  # not a token of ours
        raise HTTPException(404, str(e))
    return {"ok": True}


    # "./": the app may be served in a folder of the address (/pix/share lands on /pix/#/import)
@router.post("/share", dependencies=[access.public])  # the route itself sends whoever may not import to a page that says so
async def share_target(request: Request):
    """The installed app as a share target (Android): files shared to it are staged, then the Import page opens.
    Staged files are of no library yet: the page imports them into the one it shows (the family's for its editors,
    one's own for everybody else), so anyone with an account may share."""
    if not (users.can_write(request.state.user) or access.has_own_library(request.state.user)):  # the share sheet cannot show a JSON error: the page explains
        return RedirectResponse("./#/import?error=signin", status_code=303)
    if not (edits.available()):
        return RedirectResponse("./#/import?error=off", status_code=303)
    form = await request.form()
    ups = [f for f in form.getlist("files") if hasattr(f, "filename")]
    if not ups:
        return RedirectResponse("./#/import", status_code=303)
    if any((f.size or 0) > 2 * 1024 ** 3 for f in ups):
        return RedirectResponse("./#/import?error=toolarge", status_code=303)
    files = [(f.filename, f.file) for f in ups[:200]]
    token = await run_in_threadpool(importer.stage, files)
    return RedirectResponse(f"./#/import?staged={token}", status_code=303)


@router.post("/api/folders/{album_id}/upload", dependencies=[access.keeper_write])
async def api_folder_upload(album_id: int, request: Request):
    """Multipart: one or more `files`. Each is stored in the folder and added to the library with its metadata."""
    if not (edits.available()):
        raise HTTPException(403, "Uploads are turned off (EDITING=0)")
    form = await request.form()
    ups = [f for f in form.getlist("files") if hasattr(f, "filename")]
    if not ups:
        raise HTTPException(400, "No files")
    if any((f.size or 0) > 2 * 1024 ** 3 for f in ups):
        raise HTTPException(413, "Files over 2 GB cannot be uploaded this way")
    files = [(f.filename, f.file) for f in ups[:500]]
    await here(scope.folder, album_id)
    try:
        result = await run_in_threadpool(folders.upload, album_id, files)
    except writes.LibraryError as e:
        raise HTTPException(400, str(e))
    except (*DB_ERRORS, ValueError) as e:
        raise HTTPException(500, f"The upload failed and was rolled back: {e}")
    events.kick()
    return result
