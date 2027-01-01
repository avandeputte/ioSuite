"""The REST API the app's page uses (and anyone with an app password: HTTP Basic or a bearer token). JSON in and out.
Who may call each route is on the route.

    GET  /api/tesserae/overview            how Tesserae is: running, being put in place, elsewhere; its address; its screens
                                  (?screens=0: the screens as last asked, Tesserae not asked again)
    POST /api/tesserae/restart             start it again ({reinstall: true}: its program put in place again first)
    GET  /api/tesserae/password            its admin password (suite admins);  POST /api/tesserae/password/new: the Tesserae this
                                  machine runs is given a new one (for when nobody knows it any more)
    GET  /api/tesserae/calendars           ioCalendar's shared calendars and the feed each has in Tesserae
    POST /api/tesserae/calendars           all of them as feeds;  POST, DELETE /api/tesserae/calendars/<id>: one
    GET  /api/tesserae/weather/<key>/v1/forecast   the start page's weather as Open-Meteo answers, for the weather widgets
                                  of the Tesserae this machine runs (the key in the address is its secret)
    GET  /api/tesserae/widget/<key>/month  the family's calendars and the weather, for the suite's own month widget in Tesserae
    GET  /api/tesserae/widget/<key>/photo  one of ioPix's photos for a cell (?source, w, h); .../photo-sources: what to choose from
    ANY  /api/tesserae/t/<path>            Tesserae's own management API (its /api/mcp/<path>), for the suite's admins: the
                                  suite's sign-in, app passwords and roles in front of it, at the suite's address
    GET  /api/tesserae/em32dx              the Samsung EM32DX's app as kept here for the panel (em32dx.py): its version
    PUT  /api/tesserae/em32dx/<file>       a new one: TessEM32dx.wgt first, then its sssp_config.xml (the body is the file)
    GET  /em32dx/install/<file>            the two files, for the panel's launcher, which cannot sign in
"""
from __future__ import annotations

import hmac
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response

from iosuite_shared import suite
from iosuite_shared.http import json_body

from iostart import access
from iostart.tesserae import cards, client, config, em32dx, feeds, keys, month, outlook, photos, program, public, weather
from iostart.tesserae.runner import RUNNER

router = APIRouter(prefix="/api/tesserae")
panel = APIRouter(prefix="/em32dx/install")   # what the Samsung EM32DX's launcher fetches (em32dx.py)


def who(request: Request) -> str | None:
    u = request.state.user
    return u["name"] if u else None


def address() -> str | None:
    """Where people open Tesserae's own pages: the address an admin gave it (behind a reverse proxy), its address
    elsewhere, else this machine's in the network at its port."""
    if public.address():
        return public.address()
    if client.elsewhere():
        return client.elsewhere()
    host = suite.copy_address()
    if not host or host.startswith("127.") or host in ("localhost", "::1"):
        return None
    return f"http://{f'[{host}]' if ':' in host else host}:{config.PORT_OF_TESSERAE}"


_screens = {"list": None}   # the screens as last asked, for the page's own repeated looks


def _overview(screens: bool = True) -> dict:
    """`screens` false: the screens as last asked, without asking Tesserae again. Each call of its management API
    shows in Tesserae's own pages as an agent at work, so the page asks once and then only looks at the rest."""
    s = RUNNER.state()
    out = {"elsewhere": bool(client.elsewhere()), "address": address(), "own": bool(public.address()), "port": config.PORT_OF_TESSERAE, **s,
           "password": bool(keys.get(keys.PASSWORD)), "token": bool(keys.get(keys.TOKEN)), "screens": None, "signIn": "",
           "weather": None if client.elsewhere() else weather.state()}
    if not client.elsewhere():
        new = program.latest()
        out["newest"] = new["version"] if new["version"] and program.newer(new["version"], s["version"]) else None
        out["newestUrl"] = new["url"] if out["newest"] else ""
    if s["stage"] in ("up", "elsewhere") and not s["error"]:
        if screens or _screens["list"] is None:
            try:
                _screens["list"] = [{"id": d.get("id"), "name": d.get("name") or d.get("id"), "width": d.get("w"), "height": d.get("h")}
                                    for d in (client.ask("GET", "/devices", timeout=6).get("devices") or [])]
            except client.Away as e:
                _screens["list"] = None
                out["error"] = str(e)
        out["screens"] = _screens["list"]
        out["signIn"] = client.signed_in()
    return out


@router.get("/overview", dependencies=[access.admin])
async def overview(screens: int = 1):
    return await run_in_threadpool(_overview, bool(screens))


@router.get("/weather/{key}/v1/forecast", dependencies=[access.public])
def weather_forecast(key: str, request: Request):
    """Open-Meteo's forecast call, answered from the start page's weather. Asked by Tesserae's weather widgets, which
    cannot sign in: the key in the address is what lets them."""
    if not hmac.compare_digest(key.encode(), weather.key().encode()):
        return JSONResponse({"error": True, "reason": "Not found"}, status_code=404)
    try:
        return weather.answer(dict(request.query_params))
    except weather.Unavailable as e:
        return JSONResponse({"error": True, "reason": str(e)}, status_code=503)


@router.get("/widget/{key}/weather", dependencies=[access.public])
def widget_weather(key: str):
    """The start page's weather for the suite's weather widget in Tesserae (widgets_src/iosuite_weather)."""
    if not hmac.compare_digest(key.encode(), weather.key().encode()):
        return JSONResponse({"error": "Not found"}, status_code=404)
    return outlook.build()


@router.get("/widget/{key}/month", dependencies=[access.public])
def widget_month(key: str, request: Request):
    """The family's calendars and the weather for the suite's month widget in Tesserae (widgets_src/iosuite_month),
    which cannot sign in: the key in the address is what lets it."""
    if not hmac.compare_digest(key.encode(), weather.key().encode()):
        return JSONResponse({"error": "Not found"}, status_code=404)
    return month.build(dict(request.query_params))


@router.get("/widget/{key}/photo", dependencies=[access.public])
def widget_photo(key: str, request: Request):
    """One of ioPix's photos for the suite's photo widget in Tesserae (widgets_src/iosuite_photos), by the key."""
    if not hmac.compare_digest(key.encode(), weather.key().encode()):
        return JSONResponse({"error": "Not found"}, status_code=404)
    return photos.pick(dict(request.query_params))


@router.get("/widget/{key}/photo-sources", dependencies=[access.public])
def widget_photo_sources(key: str):
    """What the photo widget may show: the kinds of photos, ioPix's albums and its smart albums."""
    if not hmac.compare_digest(key.encode(), weather.key().encode()):
        return JSONResponse({"error": "Not found"}, status_code=404)
    return {"sources": photos.sources()}


CARDS = {"tasks": cards.tasks, "agenda": cards.agenda, "bills": cards.bills, "dates": cards.dates, "headlines": cards.headlines, "onthisday": cards.onthisday}


@router.get("/widget/{key}/card/{name}", dependencies=[access.public])
def widget_card(key: str, name: str, request: Request):
    """What one of the suite's smaller widgets in Tesserae shows (iostart/tesserae/cards.py: tasks, agenda, bills, dates,
    headlines, onthisday), by the key."""
    if not hmac.compare_digest(key.encode(), weather.key().encode()) or name not in CARDS:
        return JSONResponse({"error": "Not found"}, status_code=404)
    return CARDS[name](dict(request.query_params))


@router.post("/restart", dependencies=[access.admin_write])
async def restart(request: Request):
    b = await json_body(request) if (await request.body()).strip() else {}
    await run_in_threadpool(RUNNER.restart, bool(b.get("reinstall")))
    return {"ok": True}


@router.post("/update", dependencies=[access.admin_write])
async def update():
    """Move to Tesserae's newest release: put in place beside the one that runs, then started. Its data is kept."""
    if client.elsewhere():
        raise client.Away("A Tesserae that runs elsewhere is updated where it runs")
    new = (await run_in_threadpool(program.latest, True))["version"]
    if not new:
        raise client.Away("Tesserae's newest release could not be read from GitHub: try again in a while")
    if not program.newer(new, program.current()):
        return {"ok": True, "version": program.current(), "newest": None}
    await run_in_threadpool(RUNNER.update, new)
    return {"ok": True, "version": program.current(), "newest": new}


@router.get("/password", dependencies=[access.suite_admin])
def password():
    return {"password": keys.get(keys.PASSWORD)}


@router.post("/password/new", dependencies=[access.suite_admin])
async def new_password():
    if client.elsewhere():
        raise client.Away("A Tesserae that runs elsewhere keeps its own password: change it on its own pages (or with its --reset-password), then type it under Settings › Keys")
    await run_in_threadpool(RUNNER.restart, False, True)
    return {"ok": True}


# ---------------------------------------------------------------- the suite's calendars as Tesserae's feeds

@router.get("/calendars", dependencies=[access.admin])
async def calendars():
    return await run_in_threadpool(feeds.state)


@router.post("/calendars", dependencies=[access.admin_write])
async def add_calendars():
    return await run_in_threadpool(feeds.add_all)


@router.post("/calendars/{cid}", dependencies=[access.admin_write])
async def add_calendar(cid: int):
    return await run_in_threadpool(feeds.add, cid)


@router.delete("/calendars/{cid}", dependencies=[access.admin_write])
async def remove_calendar(cid: int):
    return await run_in_threadpool(feeds.remove, cid)


# ---------------------------------------------------------------- Tesserae's management API, behind the suite's sign-in

async def _through(path: str, request: Request):
    raw = await request.body()
    q = urlsplit(str(request.url)).query
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    body = None
    if raw and ctype == "application/json":
        try:
            body, raw = await request.json(), None
        except ValueError:
            return JSONResponse({"detail": "The request body is not JSON"}, status_code=400)
    got = await run_in_threadpool(client.ask, request.method, f"/{path}" + (f"?{q}" if q else ""), body, raw or None, 120)
    if isinstance(got, (bytes, bytearray)):
        return Response(bytes(got), media_type="image/png" if bytes(got[:4]) == b"\x89PNG" else "application/octet-stream")
    return got


@router.get("/t/{path:path}", dependencies=[access.admin])
async def through_read(path: str, request: Request):
    return await _through(path, request)


@router.api_route("/t/{path:path}", methods=["POST", "PUT", "PATCH", "DELETE"], dependencies=[access.admin_write])
async def through_write(path: str, request: Request):
    return await _through(path, request)


# ---------------------------------------------------------------- the Samsung EM32DX's app, kept here for the panel

@router.get("/em32dx", dependencies=[access.admin])
def em32dx_state():
    return em32dx.state()


@router.put("/em32dx/{name}", dependencies=[access.admin_write])
async def em32dx_keep(name: str, request: Request):
    """A new package, or the description that tells the panel of it: the body is the file itself."""
    raw = await request.body()
    try:
        return await run_in_threadpool(em32dx.keep, name, raw)
    except em32dx.Refused as e:
        raise HTTPException(e.status, str(e)) from None


@panel.api_route("/{name}", methods=["GET", "HEAD"], dependencies=[access.public], include_in_schema=False)
def em32dx_file(name: str):
    """One of the two files, whole: the launcher wants a Content-Length and no chunked answer. It asks at every
    wake, so nothing may keep an older answer for it."""
    f = em32dx.file(name)
    if f is None:
        raise HTTPException(404, "Not found")
    return FileResponse(f, media_type=em32dx.TYPES[name], headers={"Cache-Control": "no-store"})
