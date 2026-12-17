"""Favorites, app albums and saved searches."""

from fastapi import APIRouter
from fastapi import HTTPException
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from iopix.data import state as appstate
from iopix.library.db import in_chunks
from iopix import access, libraries, users
from iosuite_shared.http import jresp, json_body
from iopix.runtime import db


router = APIRouter()

# --------------------------------------------------------------------------
# Favorites and app albums
# --------------------------------------------------------------------------

def _with_hashes(ids) -> list:
    ids = [int(i) for i in ids][:50000]
    if not ids:
        return []
    con = db()
    try:
        return [(r[0], r[1]) for r in in_chunks(con, "SELECT id, hash FROM photos WHERE id IN ({ids})", ids)]
    finally:
        con.close()


def _album_rights(user) -> dict:
    """What this user may do with albums: shared ones are created and changed by editors and admins; private
    ones by their owner, a member or more (a viewer only looks; with no accounts yet, every album is shared). In a
    library of one's own every album is one's own: private, and its owner's to change whatever their role."""
    if libraries.current.get() != libraries.FAMILY:
        return {"canShareAlbums": False, "canPrivateAlbums": True}
    return {"canShareAlbums": bool(users.can_write(user)), "canPrivateAlbums": bool(user and user.get("id") is not None and users.is_member(user))}


def _no_sharing() -> str:
    """Why an album cannot be shared here, in the words of the library the request is for."""
    if libraries.current.get() != libraries.FAMILY:
        return "An album of your own library is yours alone; a shared album is made in the family's library"
    return "Only editors and admins can share an album; make it private instead"


def _can_change_album(a: dict, user) -> bool:
    if a["shared"]:
        return bool(users.can_write(user))
    own = bool(user) and a["owner_id"] == user.get("id")
    return own and (libraries.current.get() != libraries.FAMILY or bool(users.is_member(user)))


@router.get("/api/state", dependencies=[access.public])
def api_state(request: Request):
    user = request.state.user
    s = appstate.summary(user)
    for a in s["albums"]:
        a["shared"] = bool(a["shared"])
        a["mine"] = bool(user) and a["owner_id"] == user.get("id")
        a["canEdit"] = _can_change_album({"shared": a["shared"], "owner_id": a.pop("owner_id")}, user)
    return jresp(request, {"rev": appstate.rev, **s, **_album_rights(user)})


@router.post("/api/favorites", dependencies=[access.member_or_owner])
async def api_favorites(request: Request):
    """Body: {ids, on}: add to or take from the favorites of the account asking (with no accounts, the one list everyone shares)."""
    body = await json_body(request)
    user = request.state.user
    await run_in_threadpool(lambda: appstate.set_favorites(_with_hashes(body.get("ids", [])), bool(body.get("on", True)), user))  # the viewer database may be MySQL
    return {"ok": True}


@router.post("/api/ualbums", dependencies=[access.member_or_owner])
async def api_ualbum_create(request: Request):
    """Body: {name, shared: bool (default: shared when allowed), ids?}. Shared albums: editors and admins;
    private albums: a member or more, seen only by them."""
    body = await json_body(request)

    def work():
        user = request.state.user
        name = str(body.get("name", "")).strip()[:200]
        if not name:
            raise HTTPException(400, "Album name is required")
        rights = _album_rights(user)
        shared = bool(body["shared"]) if "shared" in body else rights["canShareAlbums"]
        if shared and not rights["canShareAlbums"]:
            raise HTTPException(403, _no_sharing())
        if not shared and not rights["canPrivateAlbums"]:
            raise HTTPException(403, "Sign in to keep private albums")
        album_id = appstate.create_album(name, user.get("id") if user else None, shared)
        if body.get("ids"):
            appstate.set_album_items(album_id, _with_hashes(body["ids"]), True)
        return {"id": album_id}
    return await run_in_threadpool(work)


@router.post("/api/ualbums/{album_id}", dependencies=[access.member_or_owner])
async def api_ualbum_update(album_id: int, request: Request):
    """Body: {name} to rename, {ids, on} to add or remove photos, {shared: bool} to share it or make it
    private, {delete: true} to remove the album. A shared album is changed by editors and admins, a private
    one by its owner; sharing needs both (the owner, and editor or admin)."""
    body = await json_body(request)

    def work():
        user = request.state.user
        a = appstate.album(album_id)
        if not a or not (a["shared"] or (user and a["owner_id"] == user.get("id"))):
            raise HTTPException(404, "No such album")
        if not _can_change_album(a, user):
            raise HTTPException(403, "Only editors and admins can change a shared album")
        if "shared" in body and bool(body["shared"]) != a["shared"]:
            if bool(body["shared"]) and not _album_rights(user)["canShareAlbums"]:
                raise HTTPException(403, _no_sharing())
            if not bool(body["shared"]) and not (user and user.get("id") is not None):
                raise HTTPException(403, "Sign in to keep private albums")
            appstate.set_album_sharing(album_id, bool(body["shared"]), None if body["shared"] else user["id"])
        if body.get("delete"):
            appstate.delete_album(album_id)
            return {"ok": True}
        if body.get("name"):
            appstate.rename_album(album_id, str(body["name"]).strip()[:200])
        if "ids" in body:
            appstate.set_album_items(album_id, _with_hashes(body["ids"]), bool(body.get("on", True)))
        return {"ok": True}
    return await run_in_threadpool(work)


@router.post("/api/searches", dependencies=[access.signed_in])
async def api_search_create(request: Request):
    """A smart album: {name, query} where query is the photo filter query string (as in #/photos?...)."""
    if not access.keeps(request.state.user):  # the family's smart albums are shared by everyone: editors and admins keep them, as with shared albums
        raise HTTPException(403, "Only editors and admins can create smart albums")
    body = await json_body(request)

    def work():
        name = str(body.get("name", "")).strip()[:200]
        query = str(body.get("query", "")).strip().lstrip("?")[:4000]
        if not name or not query:
            raise HTTPException(400, "A name and a search are required")
        return {"id": appstate.create_search(name, query)}
    return await run_in_threadpool(work)


@router.post("/api/searches/{search_id}", dependencies=[access.signed_in])
async def api_search_update(search_id: int, request: Request):
    """Body: {name} to rename, {delete: true} to remove."""
    if not access.keeps(request.state.user):
        raise HTTPException(403, "Only editors and admins can change smart albums")
    body = await json_body(request)

    def work():
        if body.get("delete"):
            appstate.delete_search(search_id)
        elif body.get("name"):
            appstate.rename_search(search_id, str(body["name"]).strip()[:200])
        return {"ok": True}
    return await run_in_threadpool(work)
