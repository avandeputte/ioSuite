"""Settings: the Settings page, the database, the library folders and the map provider.

Every setting below is kept in the suite's one home for them (declared in iopix/app.json, in the Shared ioSuite
database), so Settings › Apps › All settings shows the same values, and each is read as it is now wherever ioPix
uses it (config.live). This page is the editor people use; what the app writes down for itself (which models the
stored face vectors came from, the near-duplicate generation, the last tags used) is in its own database
(iopix/data/state.py: STATE).
"""
import json
import os

from fastapi import APIRouter
from fastapi import HTTPException
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from iopix.ai import models as dlmodels
from iopix import access, config, events, jobs as bgjobs, libraries, users
from iopix.library import db as libdb
from iopix.faces import facedetect, facevecs
from iopix.photos import edits, folders, scanner
from iopix.library.db import LibraryError
from iopix.data import appdb, surfaced
from iopix.geo import geocode, maps
from iopix.ai.semantic import ready as semantic_ready, ENGINES, semantic
from iosuite_shared.http import json_body
from iopix.runtime import start_prewarm
from iosuite_shared import admin as suite_admin, serve


from iopix.routes.browse import photos_cached

router = APIRouter()


# --------------------------------------------------------------------------
# Settings, background analysis, models, maintenance
# --------------------------------------------------------------------------
def _settings_public() -> dict:
    """Every setting the Settings page shows, secrets left out (the keys say only whether one is set)."""
    return {
        "write_files": edits.writes_files(),
        "search_model": semantic.chosen(),
        **{g: dlmodels.chosen(g) for g in ("face_detector", "object_model", "caption_model", "face_vectors")},
        "bg_threads": bgjobs.threads(),
        "auto_faces": facedetect.auto_on(),
        "require_login": users.require_login(),
        "app_name": config.live("APP_NAME"),
        "map_provider": config.live("MAP_PROVIDER", "osm"),
        "google_maps_key_set": bool(maps.key()),
        "templates": json.loads(config.live("EDIT_TEMPLATES", "[]")),
        "not_surfaced": surfaced.rules(),
    }


@router.get("/api/settings", dependencies=[access.public])
def api_settings_get(request: Request):
    """The settings the Settings page shows (admin values are read-only here; secrets are never included)."""
    out = _settings_public()
    if not users.can_write(request.state.user):  # the owner's name and contact (the edit templates) and recent tags are the editors' business
        out.pop("templates", None); out.pop("google_maps_key_set", None)
    return out


def _save(name, value):
    """One of ioPix's settings, in the suite's one home for them."""
    suite_admin.set_setting(config.APP, name, value)


def _switch(name):
    """A setting that is on or off."""
    def f(value, _body):
        _save(name, bool(value))
    return f


def _text(name, limit=None):
    def f(value, _body):
        _save(name, str(value or "").strip()[:limit])
    return f


def _scan_interval(value, _body):
    try:
        _save("SCAN_INTERVAL", str(max(1, min(1440, int(value)))))
    except (TypeError, ValueError):
        raise HTTPException(400, "scan_interval: minutes between passes")


def _templates(value, _body):
    """Metadata templates: [{name, fields}]."""
    tpls = [{"name": str(t.get("name", ""))[:80], "fields": {k: str(v or "")[:1000] for k, v in (t.get("fields") or {}).items() if k in edits.TEMPLATE_FIELDS}}
            for t in value if isinstance(t, dict) and t.get("name")]
    _save("EDIT_TEMPLATES", json.dumps(tpls))


def _not_surfaced(value, _body):
    """{tags, people, ranges}: the photos On this day, Rediscover and the walls leave out (surfaced.py)."""
    if not isinstance(value, dict):
        raise HTTPException(400, "not_surfaced: {tags, people, ranges}")
    _save(surfaced.SETTING, json.dumps(surfaced.clean(value)))


def _map_provider(value, _body):
    """osm or google; google needs a key (in the suite's keys and tokens)."""
    if value not in ("osm", "google"):
        raise HTTPException(400, "Unknown map provider")
    _save("MAP_PROVIDER", value)
    maps.reset_session()
    geocode.clear_cache()


def _bg_threads(value, _body):
    """Cores one background job may use; takes effect when the next job starts."""
    n = int(value)
    if not 1 <= n < (os.cpu_count() or 4):
        raise HTTPException(400, "Choose between 1 and the number of cores minus one")
    _save("BG_THREADS", str(n))


def _search_model(value, _body):
    name = str(value)
    if name not in ENGINES or not semantic_ready(name):
        raise HTTPException(400, "That search model is not installed")
    _save("SEARCH_MODEL", name)
    photos_cached.cache_clear()
    start_prewarm()  # starts indexing for the newly chosen model if needed


def _model(group):
    """Which model a feature runs on."""
    def f(value, _body):
        key = str(value)
        if key not in dlmodels.options(group):
            raise HTTPException(400, f"Unknown model for {dlmodels.CHOICES[group]['label'].lower()}")
        if not dlmodels.local(key)["installed"]:
            raise HTTPException(400, f"{dlmodels.REGISTRY[key]['label']} is not installed; download it first")
        _save(group.upper(), key)
        dlmodels.reset(key)  # the next use loads the new model (its locks may be held by a loading job)
        if group == "face_vectors":
            facevecs.start()  # every face is embedded again with the new model
        elif group in ("object_model", "caption_model"):
            start_prewarm()  # new photos use the new model; "Run again" redoes the rest
    return f


def _auto_faces(value, _body):
    """Faces are found in new photos, and likely names suggested, without being asked (Settings › AI)."""
    _save("AUTO_FACES", bool(value))
    if value:
        start_prewarm()  # the photos not looked at yet, now


# every key the Settings page can post, applied in this order: {key: handler(value, body)}
SETTINGS = {
    "write_files": _switch("WRITE_FILES"),  # also write metadata into image files (JPEG, PNG, TIFF, WebP), not just sidecars
    "scan_interval": _scan_interval,
    "app_name": _text("APP_NAME", 40),  # what ioPix calls itself; empty puts the default back
    "templates": _templates,
    "not_surfaced": _not_surfaced,
    "map_provider": _map_provider,
    "google_maps_key": maps.set_key("google_maps_key"),  # in the suite's keys and tokens, never shown back
    "google_server_key": maps.set_key("google_server_key"),  # a second key, restricted to this server's address, for the APIs called from here
    "bg_threads": _bg_threads,
    "auto_faces": _auto_faces,
    "search_model": _search_model,
    **{g: _model(g) for g in ("face_detector", "object_model", "caption_model", "face_vectors")},
}


def _apply_settings(body: dict):
    for key, handler in SETTINGS.items():
        if key in body:
            handler(body[key], body)


@router.post("/api/settings", dependencies=[access.admin])
async def api_settings(request: Request):
    """Body: any of the keys in SETTINGS (write_files: also write metadata into image files, not just sidecars;
    the model choices...). Returns the settings as they are now."""
    body = await json_body(request)
    await run_in_threadpool(_apply_settings, body)
    return _settings_public()


def _family_roots() -> list:
    with libraries.use(libraries.FAMILY):  # Settings is about the server whichever library the page shows
        return libdb.roots()


@router.get("/api/roots", dependencies=[access.admin])
async def api_roots():
    """The library's folders on the server: [{id, label, path, exists, sample}] (sample: how many files a quick look
    finds there, capped)."""
    return {"roots": await run_in_threadpool(_family_roots)}


def _roots_change(fn, *args):
    try:
        out = fn(*args)
    except LibraryError as e:
        raise HTTPException(400, str(e))
    events.kick()   # the index holds every photo's path
    scanner.run_soon()  # and the file scanner reads what is there now
    return out


@router.post("/api/roots", dependencies=[access.admin])
async def api_roots_add(request: Request):
    """Body {path, label?}: one more folder on the server for the library to hold photos in."""
    body = await json_body(request)
    return await run_in_threadpool(_roots_change, folders.add_root, body.get("path"), body.get("label") or "")


@router.post("/api/roots/{root_id}", dependencies=[access.admin])
async def api_roots_set(root_id: int, request: Request):
    """Body {path?, label?}: where that library folder is on the server now, or what it is called."""
    body = await json_body(request)
    return await run_in_threadpool(_roots_change, folders.set_root, root_id, body.get("path"), body.get("label"))


@router.delete("/api/roots/{root_id}", dependencies=[access.admin])
async def api_roots_remove(root_id: int):
    """Take a library folder off the list; only one that holds no photos. Nothing on disk is touched."""
    return await run_in_threadpool(_roots_change, folders.remove_root, root_id)


@router.get("/api/database", dependencies=[access.admin])
def api_database():
    """ioPix's database (MariaDB/MySQL): the settings without the password, and the current error."""
    return appdb.public_settings()


@router.post("/api/database/retry", dependencies=[access.admin])
async def api_database_retry():
    """Try the configured database again (it was unreachable at start); ioPix restarts when it answers now."""
    if not await run_in_threadpool(appdb.retry):
        raise HTTPException(400, f"Still unavailable: {appdb.error}")
    serve.end(1.0)
    return {"ok": True, "restarting": True}


@router.get("/api/maps", dependencies=[access.public])
def api_maps(request: Request):
    """Tile provider for the browser: OpenStreetMap, or Google Maps with the owner's key (session created here)."""
    if users.is_signed_in(request.state.user):
        maps.note_referer(request.headers)  # a visitor's Referer must not steer the key's referrer restriction
    return maps.config()


