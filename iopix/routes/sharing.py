"""Between a person's own library and the family's: giving photos to the family, the offers of those who may not
change the family's library themselves, and (for admins) where each person's library is on the server."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from iopix import access, events, libraries, thumbs, users
from iopix.http import MAX_IDS, here
from iopix.library import personal, scope, sharing
from iopix.library.db import LibraryError
from iopix.photos import scanner
from iopix.runtime import DB_ERRORS, THUMB_COLS, state
from iosuite_shared.http import json_body

router = APIRouter()


def _own_library():
    if libraries.current.get() == libraries.FAMILY:
        raise HTTPException(400, "This is asked from a library of one's own (X-Library: mine).")


def _family_library():
    if libraries.current.get() != libraries.FAMILY:
        raise HTTPException(400, "This is asked from the family's library.")


@router.post("/api/family/give", dependencies=[access.keeper_write])
async def api_family_give(request: Request):
    """Body {ids, mode: copy|move}, from one's own library: these photos for the family's. Somebody who may change
    the family's library gives them at once ({given, skipped, failed, trashed}); anybody else offers them, and one
    of the family's editors accepts or declines ({offered})."""
    _own_library()
    body = await json_body(request)
    mode = str(body.get("mode") or "copy")
    if mode not in sharing.MODES:
        raise HTTPException(400, "mode is copy or move")
    ids = await here(scope.photos, [int(i) for i in body.get("ids", [])][:MAX_IDS])
    if not ids:
        raise HTTPException(400, "Nothing to give")
    user = request.state.user
    try:
        if users.can_write(user):
            return await run_in_threadpool(sharing.to_family, ids, mode == "move", user["name"])
        return await run_in_threadpool(sharing.offer, ids, mode)
    except LibraryError as e:
        raise HTTPException(409, str(e))
    except DB_ERRORS as e:
        raise HTTPException(500, f"Giving the photos failed: {e}")


@router.get("/api/offers/mine", dependencies=[access.keeper])
def api_offers_mine():
    """From one's own library: what one offered the family and what became of it."""
    _own_library()
    return {"offers": sharing.mine()}


@router.post("/api/offers/withdraw", dependencies=[access.keeper_write])
async def api_offers_withdraw(request: Request):
    """Body {ids: [offer ids]}, from one's own library: take waiting offers back, clear answered ones from the list."""
    _own_library()
    body = await json_body(request)
    return {"withdrawn": await run_in_threadpool(sharing.withdraw, [int(i) for i in body.get("ids", [])][:MAX_IDS])}


@router.get("/api/offers", dependencies=[access.editor])
def api_offers():
    """For the family's editors: the photos people offer from their own libraries, oldest first."""
    _family_library()
    names = {u["id"]: u["name"] for u in users.list_users()}
    return {"offers": [{**o, "ownerName": names.get(o["owner"], "")} for o in sharing.waiting()]}


async def _decide(offer_id: int, accept: bool) -> dict:
    _family_library()
    try:
        o = await run_in_threadpool(sharing.get, offer_id)
        giver = (users.get(o["owner"]) or {}).get("name", "")
        r = await run_in_threadpool(sharing.decide, offer_id, accept, giver)
    except LibraryError as e:
        raise HTTPException(409, str(e))
    except DB_ERRORS as e:
        raise HTTPException(500, f"The offer could not be answered: {e}")
    state["version"] = None  # the family's pages show what arrived
    return r


@router.post("/api/offers/{offer_id}/accept", dependencies=[access.editor_write])
async def api_offer_accept(offer_id: int):
    """Take an offered photo into the family's library, as its owner asked (a copy, or the photo itself)."""
    return await _decide(offer_id, True)


@router.post("/api/offers/{offer_id}/decline", dependencies=[access.editor_write])
async def api_offer_decline(offer_id: int):
    """Say no to an offer: the photo stays where it is, and its owner sees the answer."""
    return await _decide(offer_id, False)


@router.get("/api/offers/{offer_id}/image", dependencies=[access.editor])
def api_offer_image(offer_id: int, size: str = "t"):
    """The picture of an offered photo (size t: thumbnail, p: preview) for the editor who answers the offer. The only
    way anybody but its owner sees a photo of a library of someone's own, and only while its offer waits."""
    _family_library()
    try:
        row = sharing.photo_row(offer_id, THUMB_COLS)
    except LibraryError as e:
        raise HTTPException(404, str(e))
    try:
        path = thumbs.make("p" if size == "p" else "t", row)
    except FileNotFoundError:
        raise HTTPException(404, "Original file is not available")
    except OSError as e:
        raise HTTPException(503, f"The file could not be read right now ({type(e).__name__})")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})  # not kept: it is shown while the offer waits


# ---- where each person's library is (admins) -----------------------------------------------------------------------

def _listing() -> list:
    names = {u["id"]: u["name"] for u in users.list_users()}
    return [{**lib, "name": names.get(lib["owner"]), "account": lib["owner"] in names} for lib in personal.libraries_list()]


@router.get("/api/libraries", dependencies=[access.admin])
async def api_libraries():
    """Every person's own library: whose, where on the server, whether the folder is there, how many photos and how
    large. Nothing about what the photos are. `account`: false once the account was removed (its files stay)."""
    return {"libraries": await run_in_threadpool(_listing), "home": str(personal.home())}


@router.post("/api/libraries/{owner}", dependencies=[access.admin_write])
async def api_library_move(owner: int, request: Request):
    """Body {path}: where that person's library is on the server now (a folder that exists: moved there by hand, or a
    share). The file scanner then reads what is in it."""
    body = await json_body(request)
    try:
        r = await run_in_threadpool(personal.move, owner, body.get("path"))
    except LibraryError as e:
        raise HTTPException(400, str(e))
    events.kick()   # the index holds every photo's path
    scanner.run_soon()  # and the file scanner reads what is there now
    return r


@router.delete("/api/libraries/{owner}", dependencies=[access.admin_write])
async def api_library_remove(owner: int):
    """Take the library of an account that no longer exists out of ioPix. Its files stay on the server, in the folder
    the answer names: deleting those is done there, by hand."""
    if users.get(owner):
        raise HTTPException(409, "That account still exists: its library goes when the account is removed.")
    try:
        return await run_in_threadpool(personal.remove, owner)
    except LibraryError as e:
        raise HTTPException(404, str(e))

