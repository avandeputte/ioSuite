"""Settings: the Settings page, the databases, album roots and the map provider.

Every setting below is kept in the suite's one home for them (declared in iopix/app.json, in the Shared ioSuite
database), so Settings › Apps › All settings shows the same values, and each is read as it is now wherever ioPix
uses it (config.live). This page is the editor people use; what the app writes down for itself (which models the
stored face vectors came from, the near-duplicate generation, the last tags used) is in its own database
(iopix/data/state.py: STATE).
"""
import json
import os
import time

from fastapi import APIRouter
from fastapi import HTTPException
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from iopix.ai import models as dlmodels
from iopix import access, config, events, jobs as bgjobs, users
from iopix.digikam import dkdb, library
from iopix.faces import facevecs
from iopix.photos import edits, scanner
from iopix.data import index, state as appstate, appdb, surfaced
from iopix.geo import geocode, maps
from iopix.ai.semantic import ready as semantic_ready, ENGINES, semantic
from iosuite_shared.http import json_body
from iopix.runtime import start_prewarm
from iosuite_shared import admin as suite_admin, credentials, serve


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
        "require_login": users.require_login(),
        "digikam_sync": index.sync_enabled(),
        "app_name": config.live("APP_NAME"),
        "database": db_settings_public(),
        "album_roots": dkdb.root_overrides(),
        "map_provider": config.live("MAP_PROVIDER", "osm"),
        "google_maps_key_set": bool(maps.key()),
        "templates": json.loads(config.live("EDIT_TEMPLATES", "[]")),
        "not_surfaced": surfaced.rules(),
    }


@router.get("/api/settings", dependencies=[access.public])
def api_settings_get(request: Request):
    """The settings the Settings page shows (admin values are read-only here; secrets are never included;
    where the databases are is for admins)."""
    out = _settings_public()
    if not users.is_admin(request.state.user):
        out.pop("database", None); out.pop("album_roots", None)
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


def _file_scanner(value, _body):
    """Watch the album folders for files added, changed or removed outside the viewer."""
    _save("FILE_SCANNER", bool(value))
    if value:
        scanner.run_soon()


def _scan_interval(value, _body):
    try:
        _save("SCAN_INTERVAL", str(max(1, min(1440, int(value)))))
    except (TypeError, ValueError):
        raise HTTPException(400, "scan_interval: minutes between passes")


def _library_replace(value, _body):
    """Changes made with sync off are dropped: the next read of digiKam replaces the library."""
    if value:
        library.discard_local_changes()
        events.kick()


def _digikam_sync(value, _body):
    """Off: the viewer works from its own copy of the library and never opens digiKam's database."""
    _save("DIGIKAM_SYNC", bool(value))
    if value:
        index.offline.update(since=None, error=None)
    events.kick()


def _digikam_closed(value, _body):
    """Docker: the owner vouches that digiKam is closed, for 10 minutes."""
    if value:
        appstate.set_state("digikam_closed_until", str(time.time() + 600))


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


def _database(value, _body):
    """The digiKam database connection; applies at once (the index rebuilds)."""
    d = value or {}
    if d.get("password"):   # an empty password field means "keep the stored one"
        credentials.put(config.APP, dkdb.PASSWORD, str(d["password"]).strip())
    for k, name in dkdb.SETTING.items():
        if k in d:
            _save(name, str(d[k]).strip() if d[k] is not None else "")
    events.kick()


def _album_roots(value, _body):
    """{digiKam path: local path}; an empty value removes an override."""
    d = value or {}
    if not isinstance(d, dict):
        raise HTTPException(400, "album_roots must be an object")
    _save("ALBUM_ROOTS", json.dumps({str(k): str(v).strip() for k, v in d.items() if str(v).strip()}))
    events.kick()


def _map_provider(value, _body):
    """osm or google; google needs a key (in the suite's keys and tokens)."""
    if value not in ("osm", "google"):
        raise HTTPException(400, "Unknown map provider")
    _save("MAP_PROVIDER", value)
    maps.reset_session()
    geocode.clear_cache()


def _sidecar_compat(value, _body):
    """New sidecars as photo.xmp (digiKam's "compatible file name" option) instead of photo.jpg.xmp."""
    _save("SIDECAR_COMPAT", bool(value))
    maps.reset_session()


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


# every key the Settings page can post, applied in this order: {key: handler(value, body)}
SETTINGS = {
    "write_files": _switch("WRITE_FILES"),  # also write metadata into image files (JPEG, PNG, TIFF, WebP), not just sidecars
    "file_scanner": _file_scanner,
    "scan_interval": _scan_interval,
    "app_name": _text("APP_NAME", 40),  # how the viewer brands itself; empty puts the default back
    "library_replace": _library_replace,
    "digikam_sync": _digikam_sync,
    "digikam_closed": _digikam_closed,
    "templates": _templates,
    "not_surfaced": _not_surfaced,
    "database": _database,
    "album_roots": _album_roots,
    "map_provider": _map_provider,
    "google_maps_key": maps.set_key("google_maps_key"),  # in the suite's keys and tokens, never shown back
    "google_server_key": maps.set_key("google_server_key"),  # a second key, restricted to this server's address, for the APIs called from here
    "sidecar_compat": _sidecar_compat,
    "bg_threads": _bg_threads,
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
    database and album_roots: where the library is; the model choices...). Returns the settings as they are now."""
    body = await json_body(request)
    await run_in_threadpool(_apply_settings, body)
    return _settings_public()


def db_settings_public() -> dict:
    """The digiKam connection as the Settings page shows it: never the password, only whether one is set."""
    c = dkdb.settings()
    return {k: c[k] for k in dkdb.KEYS if k != "password"} | {"password_set": bool(c["password"]), "env_type": dkdb.ENV["type"]}


@router.get("/api/roots", dependencies=[access.admin])
async def api_roots():
    """Album roots from digiKam with the local folder each one maps to (admin)."""
    return {"roots": await run_in_threadpool(dkdb.album_roots), "photosRoot": str(config.PHOTOS_ROOT)}


@router.post("/api/db/test", dependencies=[access.admin])
async def api_db_test(request: Request):
    """Try connection settings without saving them (admin). Body: the database fields; an empty password keeps the stored one."""
    d = await json_body(request)
    try:
        return await run_in_threadpool(dkdb.test_connection, d)
    except Exception as e:
        raise HTTPException(400, f"Connection failed: {str(e)[:200]}")


@router.get("/api/database", dependencies=[access.admin])
def api_database():
    """Where the viewer keeps its own data (MariaDB/MySQL): the settings without the password, and the current error."""
    return appdb.public_settings()


@router.post("/api/database/retry", dependencies=[access.admin])
async def api_database_retry():
    """Try the configured database again (it was unreachable at start); the viewer restarts when it answers now."""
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


