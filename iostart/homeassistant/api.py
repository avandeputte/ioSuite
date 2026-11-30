"""The Home Assistant card's routes (iostart/homeassistant): what the card shows, its live feed, switching things, and
the settings an admin keeps."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.concurrency import run_in_threadpool
import asyncio
import json

from iosuite_shared.http import json_body

from iostart import access, homeassistant as ha
from iostart.homeassistant import assist

router = APIRouter()


def _ha(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ha.HAError as e:
        raise HTTPException(e.status, str(e))


def _ha_card(request: Request, d: dict) -> dict:
    """The card as this viewer gets it: switching things takes an editor or an admin, so a viewer's copy offers no
    control (the page then shows the state alone). A copy: the card itself is shared between the pages."""
    if (getattr(request.state, "user", None) or {}).get("role") in ("editor", "admin") or not d.get("items"):
        return d
    return {**d, "items": [{**it, "control": False} for it in d["items"]]}


@router.get("/api/ha", dependencies=[access.signed_in])
async def get_home(request: Request):
    """The Home card and the wall's sensors: the chosen entities with their state (from the server's copy, a few seconds
    old at most), which of them go on the wall, and what needs attention. {enabled: false} until an admin sets it up.
    `control` on an entity is true for editors and admins only."""
    return _ha_card(request, await run_in_threadpool(ha.home))


@router.get("/api/ha/events", dependencies=[access.signed_in])
async def ha_events(request: Request, once: bool = False):
    """The Home card as server-sent events: the same JSON as /api/ha, sent when something in it changes (within a
    second while the live feed is up, else as the REST copy refreshes) and a comment every 20 seconds to keep the
    connection. The page's EventSource reconnects by itself. once=1: the card as it stands, then the end (a check)."""

    async def gen():
        last, seen = None, ha.feed.version
        beat = 0.0
        while True:
            if await request.is_disconnected():
                return
            d = _ha_card(request, await run_in_threadpool(ha.home))
            raw = json.dumps(d, separators=(",", ":"))
            now = asyncio.get_running_loop().time()
            if raw != last:
                last = raw
                beat = now
                yield f"data: {raw}\n\n"
                if once:
                    return
            elif now - beat > 20:
                beat = now
                yield ": keep\n\n"
            if d.get("live"):  # wait for the feed to move (or a few seconds, to notice a disconnect), without a thread
                seen = await ha.feed.wait_async(seen, 5.0)
            else:
                await asyncio.sleep(ha.STATES_TTL)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ the voice assistant (iostart/homeassistant/assist.py)
# before the routes with an entity's id in them: "assist" is not an entity

def _assist_on():
    if not ha.enabled():
        raise HTTPException(400, "Home Assistant is not set up")
    if not ha.assist_on():
        raise HTTPException(403, "The assistant is switched off (Settings › Home Assistant)")


def _answer(d: dict, speak: bool) -> dict:
    """What the page gets: the spoken answer as an address on this server."""
    return {**d, "audio": f"api/ha/assist/say/{d['audio']}" if speak and d.get("audio") else ""}


@router.post("/api/ha/assist", dependencies=[access.signed_in])
async def ha_assist(request: Request):
    """Anyone signed in. A typed question for Home Assistant's assistant. Body: {text, conversation?, speak?} →
    {heard, said, conversation, more, audio}: conversation goes back with a follow-up; more: the assistant asked
    something back; audio: where its spoken answer is (when speak, and Settings lets it speak), else ""."""
    _assist_on()
    b = await json_body(request)
    speak = bool(b.get("speak")) and ha.assist_speaks()
    d = await run_in_threadpool(_ha, assist.ask, text=str(b.get("text") or ""), conversation=str(b.get("conversation") or ""),
                                speak=speak, pipeline=ha.assist_pipeline())
    return _answer(d, speak)


@router.post("/api/ha/assist/audio", dependencies=[access.signed_in])
async def ha_assist_audio(request: Request, rate: int = 16000, conversation: str = "", speak: bool = False):
    """Anyone signed in. A spoken question: the body is the sound itself, 16-bit mono PCM (little-endian) at `rate`,
    or a WAV file of the same kind; up to about 45 seconds. The same answer as the typed one, with `heard`: the words
    Home Assistant made of it. 422 when it heard no words."""
    _assist_on()
    data = await request.body()
    speak = speak and ha.assist_speaks()
    d = await run_in_threadpool(_ha, assist.ask, audio=data, rate=rate, conversation=conversation, speak=speak,
                                pipeline=ha.assist_pipeline())
    return _answer(d, speak)


@router.get("/api/ha/assist/say/{name}", dependencies=[access.signed_in])
async def ha_assist_say(name: str):
    """The assistant's spoken answer (the sound Home Assistant made), by the name the answer gave."""
    _assist_on()
    data, ctype = await run_in_threadpool(_ha, assist.say, name)
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=300"})


@router.get("/api/ha/assist/pipelines", dependencies=[access.admin])
async def ha_assist_pipelines():
    """Admins. The assistants set up in Home Assistant, for Settings: {pipelines: [{id, name, language}], preferred}."""
    return await run_in_threadpool(_ha, assist.pipelines)


# ------------------------------------------------------------------ rooms: a wall display's own page

@router.get("/api/ha/rooms", dependencies=[access.signed_in])
async def ha_rooms(request: Request):
    """The rooms an admin made for the wall displays: {enabled, rooms: [{id, name, count}], canEdit}."""
    if not ha.enabled():
        return {"enabled": False, "rooms": [], "canEdit": False}
    return {"enabled": True, "rooms": [{"id": r["id"], "name": r["name"], "count": len(r["entities"])} for r in ha.rooms()],
            "canEdit": (getattr(request.state, "user", None) or {}).get("role") == "admin"}


@router.post("/api/ha/rooms", dependencies=[access.admin])
async def ha_room_new(request: Request):
    """Admins. Body: {name, entities: [{id, name?, control?}]} → the room, with the id it got."""
    return await run_in_threadpool(_ha, ha.save_room, "", await json_body(request))


@router.get("/api/ha/rooms/{room_id}", dependencies=[access.signed_in])
async def ha_room(room_id: str, request: Request, edit: bool = False):
    """A room as a wall display shows it: {enabled, id, name, live, items}: each entity with its state, as on the
    card (`control` true for editors and admins only, on what the admin ticked). edit=1 (admins' picker): `control`
    is the admin's tick itself."""
    d = await run_in_threadpool(_ha, ha.room, room_id)
    if edit and d.get("items") is not None:
        ticks = {e["id"]: e["control"] for r in ha.rooms() if r["id"] == room_id for e in r["entities"]}
        return {**d, "items": [{**it, "control": ticks.get(it["id"], False)} for it in d["items"]]}
    return _ha_card(request, d)


@router.put("/api/ha/rooms/{room_id}", dependencies=[access.admin])
async def ha_room_save(room_id: str, request: Request):
    """Admins. Body: {name, entities: [{id, name?, control?}]}: the room made over."""
    return await run_in_threadpool(_ha, ha.save_room, room_id, await json_body(request))


@router.delete("/api/ha/rooms/{room_id}", dependencies=[access.admin])
async def ha_room_delete(room_id: str):
    await run_in_threadpool(_ha, ha.delete_room, room_id)
    return {"ok": True}


@router.get("/api/ha/areas", dependencies=[access.admin])
async def ha_areas():
    """Admins. Home Assistant's own areas, to start a room from: {areas: [{id, name, count}]}."""
    return {"areas": [{"id": a["id"], "name": a["name"], "count": len(a["entities"])} for a in await run_in_threadpool(_ha, ha.areas)]}


@router.post("/api/ha/{entity_id}/set", dependencies=[access.editor])
async def ha_set(entity_id: str, request: Request):
    """Editors and admins. The popups: a thermostat takes {temperature? | low? + high?, mode?, fan?, preset?}, a cover
    {action: open | close | stop} or {position: 0-100}, a light that dims {brightness: 1-100}, a media player {action:
    play | pause | stop | next | previous} or {volume: 0-100}; on an entity the admin lets the page control (on the
    card or in a room). Returns the entity's state right after."""
    return await run_in_threadpool(_ha, ha.set_entity, entity_id, await json_body(request))


@router.post("/api/ha/{entity_id}/{action}", dependencies=[access.editor])
async def ha_act(entity_id: str, action: str, request: Request):
    """Editors and admins. toggle | on | off: switch an entity the admin lets the page control (Settings › Home
    Assistant). Returns the entity's state right after. 403 for any other entity, and for a viewer."""
    return await run_in_threadpool(_ha, ha.act, entity_id, action)


@router.get("/api/ha/{entity_id}/picture", dependencies=[access.signed_in])
async def ha_picture(entity_id: str):
    """What a media player shows of what it plays (the address its `media.picture` names)."""
    data, ctype = await run_in_threadpool(_ha, ha.picture, entity_id)
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


@router.get("/api/ha/search", dependencies=[access.admin])
async def ha_search(request: Request, q: str = "", n: int = 8, area: str = ""):
    """Entities whose name or id contains every word of q (the search box; up to 50). area: only those in that area
    of Home Assistant, all of them when q is empty (a room's picker; up to 200)."""
    return {"items": await run_in_threadpool(_ha, ha.search, q, max(1, min(int(n or 8), 200 if area else 50)), area[:80])}


@router.get("/api/ha/settings", dependencies=[access.admin])
def ha_settings(request: Request):
    return ha.settings()


@router.post("/api/ha/settings", dependencies=[access.admin])
async def ha_save(request: Request):
    """Admins. Body: {url?, token?, entities?: [{id, name?, control?, wall?, alert?}], builtinAlerts?, assist?,
    assistSpeak?, assistPipeline?}."""
    u = request.state.user
    _ha(ha.save, await json_body(request), by=u.get("name"))
    return ha.settings()


@router.post("/api/ha/test", dependencies=[access.admin])
async def ha_test(request: Request):
    """Admins. Body: {url?, token?}: tries them (the saved ones when empty) → {ok, name, version, entities}."""
    b = await json_body(request)
    return await run_in_threadpool(_ha, ha.test, str(b.get("url") or ""), str(b.get("token") or ""))
