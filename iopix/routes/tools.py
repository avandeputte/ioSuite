"""Settings › Tools and Library: the library facts, background analysis and models, and the file scanner. The version, updates, restart and the
server log are the suite's (Settings › Servers), served by iosuite_shared's suite admin panel."""
import json
import shutil

from fastapi import APIRouter
from fastapi import HTTPException
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from iopix.ai import analysis, clothing, jerseys, jobs_meta, models as dlmodels, rotation, videos
from iopix import access, config, events, jobs as bgjobs, libraries, users
from iopix.library import db as libdb
from iopix.faces import ages, facedetect, facevecs
from iopix.photos import edits, scanner
from iopix.data import index, state as appstate, surfaced
from iopix.geo import maps
from iopix.ai.semantic import ready as semantic_ready, enabled as semantic_enabled, ENGINES, semantic
from iopix.guards import face_detect_allowed
from iosuite_shared.http import json_body
from iopix.runtime import app_name, compute_tag_covers, db, faces_found, start_prewarm, state

router = APIRouter()


@router.get("/api/analysis", dependencies=[access.public])
def api_analysis(request: Request):
    """Status of every background analysis, for Settings › AI. The analysis is the server's work, on every library:
    an admin sees its numbers as they are; anyone else sees them against the library on screen, and never more
    done than that library holds (how many photos other people keep to themselves is not theirs to read off)."""
    admin = users.is_admin(request.state.user)
    count = "SELECT count(*), coalesce(sum(video = 0), 0) FROM photos"  # an empty library sums to NULL
    if admin:
        counts = [r for _lib, r in index.everywhere(count)]
        total, stills = sum(r[0] for r in counts), sum(r[1] for r in counts)
    else:
        con = db()
        try:
            total, stills = con.execute(count).fetchone()
        finally:
            con.close()
    act = semantic.active if semantic_enabled() else None
    if act is not None:
        act.load()
    names = {k: dlmodels.REGISTRY[k]["label"] for k in ENGINES}
    models = [{"key": k, "label": names[k], "installed": semantic_ready(k), "chosen": semantic.chosen() == k,
               "active": act is not None and act.name == k} for k in ENGINES]
    jobs = jobs_meta.rows(total, stills, signed_in=users.is_signed_in(request.state.user))
    queue = bgjobs.status()
    if not admin:  # how much memory the server has, and what ran out of it: for admins
        queue = {k: v for k, v in queue.items() if k not in ("held", "memory")}
        for j in jobs:
            j["held"] = None
            if isinstance(j.get("done"), int) and isinstance(j.get("total"), int):
                j["done"] = min(j["done"], j["total"])
    return {"jobs": jobs, "photos": total, "models": models if act is not None else [], "queue": queue, "progress": bgjobs.progress_all()}


@router.get("/api/models", dependencies=[access.public])
def api_models():
    """The downloadable models and data: what is installed, and the last update check."""
    return dlmodels.listing()


@router.post("/api/models/check", dependencies=[access.admin])
async def api_models_check():
    """Ask each source whether the installed files have changed since they were downloaded (network)."""
    await run_in_threadpool(dlmodels.check_all)
    return dlmodels.listing()


@router.post("/api/models/download", dependencies=[access.admin])
async def api_models_download(request: Request):
    """Body: {key}. Downloads (again) in the background; the server itself stays offline."""
    key = (await json_body(request)).get("key")
    if key not in dlmodels.REGISTRY:
        raise HTTPException(400, "Unknown model")
    try:
        dlmodels.download(key)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@router.get("/api/tools", dependencies=[access.public])
def api_tools(request: Request):
    """Library facts for Settings and Tools (paths and databases for admins only)."""
    con = db()
    try:
        built = con.execute("SELECT value FROM meta WHERE key = 'built'").fetchone()
        n = con.execute("SELECT count(*) FROM photos").fetchone()[0]
    finally:
        con.close()
    out = {
        "photos": n, "indexBuilt": int(built[0]) if built else None, "libraryChanged": libdb.last_change_time(),
        "paths": {"library": ", ".join(libdb.root_dirs()), "data": str(config.DATA_DIR)},
        "writeFiles": edits.writes_files(), "appName": app_name(), "appNameSet": config.live("APP_NAME"),
        "mapProvider": config.live("MAP_PROVIDER", "osm"), "googleMapsKeySet": bool(maps.key()), "googleServerKeySet": maps.server_key_set(), "searchModel": semantic.chosen(),
        "templates": json.loads(config.live("EDIT_TEMPLATES", "[]")), "templateFields": list(edits.TEMPLATE_FIELDS),
        "recentTags": json.loads(appstate.get_state(libraries.key("recent_tags"), "[]")),
        "scanner": _scanner_state(),
        "notSurfaced": surfaced.rules(),
    }
    if not users.is_admin(request.state.user):
        out.pop("paths", None)
    if not access.keeps(request.state.user):
        out["templates"], out["recentTags"] = [], []
    return out


def _scanner_state() -> dict:
    return {"interval": scanner.interval(), "running": scanner.progress["running"], "last": scanner.progress["last"]}


@router.get("/api/scan", dependencies=[access.public])
def api_scan_status():
    return _scanner_state()


@router.post("/api/scan", dependencies=[access.admin_write])
async def api_scan_run():
    """Scan the photo folders now: new, changed and vanished files and folders."""
    if scanner.progress["running"]:
        raise HTTPException(409, "A scan is already running")
    scanner.run_soon()
    return {"started": True}


@router.post("/api/tools", dependencies=[access.admin])
async def api_tools_run(request: Request):
    """Body: {action}. reindex: rebuild the search index from the library now.
    thumbs: throw away all grid thumbnails and rebuild. previews / faces: clear those caches.
    covers: pick tag cover photos again."""
    body = await json_body(request)
    action = body.get("action")
    if action == "reindex":
        await run_in_threadpool(index.build)
        state["version"] = None  # so runtime.refresh treats the new index as a change
        events.kick()
    elif action in ("thumbs", "previews", "faces"):
        await run_in_threadpool(shutil.rmtree, config.CACHE_DIR / {"thumbs": "t", "previews": "p", "faces": "f"}[action], ignore_errors=True)
        if action == "thumbs":
            await run_in_threadpool(start_prewarm)
    elif action == "covers":
        libraries.thread(compute_tag_covers, state.get("source"), name="tag-covers").start()
    else:
        raise HTTPException(400, "Unknown action")
    return {"ok": True}


@router.post("/api/analysis/run", dependencies=[access.admin])
async def api_analysis_run(request: Request):
    """Body: {job: all|embeddings|quality|vision|objects, reset: bool}. Without reset it only
    picks up photos that are new or changed; with reset that analysis starts over."""
    body = await json_body(request)
    return await run_in_threadpool(start_analysis, body.get("job", "all"), bool(body.get("reset")))


def start_analysis(job: str = "all", reset: bool = False) -> dict:
    """What the Run / Run again / Try again buttons do (and the MCP tool run_analysis): queue one analysis, or all of
    them. Asking is also what lets a job that was paused (stopped twice for memory, jobs.py) run again."""
    if job == "all":
        bgjobs.release()
    elif job in jobs_meta.QUEUE_KEY:
        bgjobs.release(jobs_meta.QUEUE_KEY[job])
    if job == "facedetect":  # writes faces into the library
        face_detect_allowed()
        if reset:
            facedetect.reset()
        n = facedetect.start(after=faces_found)
        return {"ok": True, "queued": n}
    if reset:
        if job == "embeddings" and semantic_enabled():
            (semantic.upgrade or semantic.active).reset()
        elif job in ("quality", "vision", "objects", "captions", "looks"):
            analysis.reset(job)
        elif job == "faces":
            facevecs.reset()
        elif job == "ages":
            ages.reset()
        elif job == "jerseys":
            jerseys.reset()
        elif job == "clothing":
            clothing.reset()
        elif job == "rotation":
            rotation.reset()
        elif job == "videos":
            videos.reset()
        elif job == "thumbs":
            pass  # the prewarmer makes every thumbnail that is missing anyway: nothing to clear first
        else:
            raise HTTPException(400, "Choose one analysis to run again from scratch")
    start_prewarm()
    events.kick()
    return {"ok": True}
