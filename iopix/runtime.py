"""What the running server shares: the index connection the API answers from, the state the
pages poll, the refresh loop that brings the index up to date when the library changed, and the
background jobs that restart when it did (thumbnail prewarm, analysis, embeddings, tag covers).

Nothing here is HTTP: the response helpers live in iopix/http.py and the write gates in
iopix/guards.py. The route modules import from those two; the background modules (filecheck,
models) import this one for the index connection and the job restarts."""
import logging
import os
import sqlite3
import threading
import traceback
from urllib.parse import quote

from iopix.ai import analysis, concepts
from iopix import config, events, jobs, libraries, thumbs
from iopix.faces import ages, facedetect, facevecs
from iopix.data import index, appdb
from iopix.library import convert, personal
from iopix.ai.semantic import enabled as semantic_enabled, semantic
from iopix.data.query import build_where
from iosuite_shared import admin as suite_admin, live

# how often the index looks at the library on its own. A change made by this process reaches the index as it is
# written (index.writing); the look is for the ones another process made (a background job, a second worker)
INDEX_LOOK_S = 20

CACHES: list = []  # lru caches cleared when the index changes (the browsing routes register theirs)

THUMB_COLS = "id, path, video, duration, w, h, hash, size, modified"
# what a failed write to the library or to the file system raises; the
# writers roll back on any of these, so the route can report the failure as such
DB_ERRORS = (*appdb.Error, OSError)

# version: the index build the API answers from; source: the library as of
# that build (background jobs restart only when this changes). Each library's own.
state = libraries.Own(lambda: {"version": None, "error": None, "source": None})
prewarmer = thumbs.Prewarmer()  # the thumbnail cache filler; Settings › Storage and backups and the MCP diagnostics read its progress


def why_not_readable(e: Exception = None) -> str:
    """Why the index cannot be read, in words. It is a file ioPix builds in its own data folder as it starts, so a
    data folder that is not there, or not the account the server runs as (one named in Settings that belonged to
    another install, say), is the usual reason; the sqlite error itself says nothing a reader would understand."""
    import getpass
    who = getpass.getuser()
    if not config.DATA_DIR.is_dir():
        return (f"ioPix's data folder {config.DATA_DIR} does not exist. Settings › Apps › All settings names it "
                f"(DATA_DIR); its photo index is built there.")
    if not os.access(config.DATA_DIR, os.W_OK):
        return (f"ioPix's data folder {config.DATA_DIR} cannot be written by {who}, the account the server runs as, "
                f"so its photo index cannot be built there.")
    path = libraries.index_path()
    if not path.exists():
        return "ioPix is still building its photo index" + (f", or could not: {state['error']}" if state.get("error") else
                                                            " (the server log says how far it got).")
    if not os.access(path, os.R_OK):
        return f"ioPix's photo index {path} cannot be read by {who}, the account the server runs as."
    return f"ioPix's photo index cannot be read: {e}"


def db() -> sqlite3.Connection:
    """The index of the current library, read-only, rows by name."""
    try:
        con = sqlite3.connect(f"file:{quote(str(libraries.index_path()))}?mode=ro", uri=True)
    except sqlite3.OperationalError as e:  # a missing or unreadable index: said in words, not as a sqlite error
        raise index.Unavailable(why_not_readable(e)) from e
    con.row_factory = sqlite3.Row
    return con


def resolve(items) -> tuple[str, list, dict | None]:
    """Filter parameters to SQL. Content search ("sem") and "more like this"
    ("like") are answered by the embedding index and become an id list plus a
    ranking."""
    items = list(items)
    d = dict(items)
    rank = None
    if semantic_enabled():  # a plain search also covers the detected concepts of the same name
        for key, text in list(items):
            if key == "q" and text:
                try:
                    items.append(("qids", ",".join(map(str, concepts.photos_matching(text))) or "0"))
                except Exception:
                    traceback.print_exc()
                    items.append(("qids", "0"))  # one qids per q, in order: the next term's ids must not slide onto this one
    if d.get("sem") or d.get("like") or d.get("concept"):
        ids = []
        if semantic_enabled():
            try:
                k = max(1, min(int(d.get("sem_k") or 300), 2000))
                ids = (concepts.photos_for(d["concept"]) if d.get("concept") else
                       semantic.search_text(d["sem"], k) if d.get("sem") else semantic.similar(int(d["like"]), k))
            except Exception:  # an empty result rather than a failed page; the cause goes to the log
                traceback.print_exc()
                ids = []
        items.append(("ids", ",".join(map(str, ids)) or "0"))
        rank = {pid: i for i, pid in enumerate(ids)}
    where, params = build_where(items)
    return where, params, rank


def every_library() -> list:
    """The family's library and every person's own, the family's first."""
    try:
        return [libraries.FAMILY, *personal.owners()]
    except DB_ERRORS:
        return [libraries.FAMILY]


def all_rows() -> list:
    """What the background jobs work through: the photos of every library, newest first. The jobs keep one queue for
    the whole server, and a new start replaces the one before, so each start is given everything."""
    rows = []
    for lib in every_library():
        with libraries.use(lib):
            if not libraries.index_path().exists():
                continue
            con = db()
            try:
                rows += [(r["ts"], {**dict(r), "library": lib}) for r in con.execute(f"SELECT ts, {THUMB_COLS} FROM photos")]
            finally:
                con.close()
    rows.sort(key=lambda r: -(r[0] or 0))
    return [{k: v for k, v in r.items() if k != "ts"} for _ts, r in rows]


def start_prewarm():
    rows = all_rows()
    if config.PREWARM:
        prewarmer.start(rows)  # first: its cache scan is slow over a mount, and thumbnails come first in the queue
    analysis.start(rows)
    facedetect.auto()  # faces in the photos that are new or changed, unless Settings › AI turned that off
    facevecs.start()
    semantic.start(rows)
    ages.start()


def faces_found(where: list):
    """A face detection run added faces, in these libraries: their pages show them, and face grouping compares them
    with the named people."""
    for lib in where:
        with libraries.use(lib):
            events.after_photo_write()
    facevecs.start()


facedetect.on_found = faces_found


def run_analysis_soon():
    """Queue the analysis jobs again in the background (a model they use was just downloaded)."""
    def work():
        analysis.start(all_rows())
        facedetect.auto()  # the model that just arrived may be the face detector
    threading.Thread(target=work, name="analysis-restart", daemon=True).start()


class Kick:
    """kick.set(): the index is looked at now rather than at the next poll. Set after an edit, so the index is
    rebuilt right away (events.kick() from the writers). The look itself is one of the copy's jobs (look(), started
    in main.py), which this has run now."""

    def __init__(self):
        self._asked = threading.Event()
        self.job = None   # the copy's job, while the app runs

    def set(self) -> None:
        self._asked.set()
        if self.job is not None:
            self.job.soon()

    def take(self) -> bool:
        """Whether a look was asked for since the last one."""
        asked = self._asked.is_set()
        self._asked.clear()
        return asked


kick = Kick()


# each library's own: tag id -> the most typical photo of that tag (filled in the background), and what the covers
# were computed from (the tags' photo counts and the embeddings file)
tag_covers = libraries.Own()
tag_covers_from = libraries.Own(lambda: {"sig": None})


def compute_tag_covers(version: str):
    """Pick a cover for each keyword tag that actually looks like the tag: the photo
    closest to the average of the tag's photos, nudged toward the tag's name. One
    query and one text embedding per tag, so skipped when nothing it depends on
    changed since the last run (the same tags with the same counts, the same index)."""
    if not semantic_enabled():
        return
    con = db()
    try:
        tags = con.execute("SELECT id, name, n_all FROM tags WHERE person = 0 AND n_all > 0").fetchall()
        sig = hash((tuple(sorted((t["id"], t["n_all"]) for t in tags)), semantic.key))
        if sig == tag_covers_from["sig"]:
            return
        found = {}
        for t in tags:
            if state.get("source") != version:
                return
            ids = [r[0] for r in con.execute(
                "SELECT DISTINCT pt.photo_id FROM photo_tags pt JOIN tag_closure c ON c.tag = pt.tag_id "
                "JOIN photos p ON p.id = pt.photo_id WHERE c.anc = ? AND p.video = 0", (t["id"],))]
            best = concepts.representative(ids, t["name"])
            if best:
                found[t["id"]] = best
    except Exception:  # keep the previous covers; the cause goes to the log
        traceback.print_exc()
        return
    finally:
        con.close()
    tag_covers.clear()
    tag_covers.update(found)
    tag_covers_from["sig"] = sig
    for c in CACHES:
        c.cache_clear()


def public_version() -> str:
    """What browsers compare to decide whether to reload: steady while analysis
    is still trickling results in, so the page is not refreshed every minute."""
    v = state["version"] or ""
    if any(j["running"] for j in analysis.progress.values()) or semantic.running:
        parts = v.split(":")
        return ":".join(parts[:4] + ["analysing"])
    return v


def refresh(initial=False):
    """Bring the index up to date when the library changed."""
    try:
        rebuilt = index.ensure_fresh()
        state["error"] = None
        version = index.current_version()
        if rebuilt or version != state["version"]:
            state["version"] = version
            for c in CACHES:
                c.cache_clear()
            # background jobs restart only when the library itself changed, not each
            # time their own results are folded into the index
            source = index.last_source["version"]
            if source != state.get("source"):
                family = libraries.current.get() == libraries.FAMILY
                if state.get("source") is not None:  # not the first look after a start: photos came, went or changed
                    if family:
                        live.changed("iopix", "photos")  # the start page's strip and the other apps' pages ask again
                elif family:  # the first look after a start: what a one-time conversion of the library left to do
                    threading.Thread(target=convert.finish, name="library-convert", daemon=True).start()
                state["source"] = source
                start_prewarm()
                libraries.thread(compute_tag_covers, source).start()
    except (*DB_ERRORS, index.Unavailable) as e:  # e.g. the database is unreachable; try again later
        state["error"] = str(e)
        if initial and not os.access(libraries.index_path(), os.R_OK):
            # nothing to answer from at all: the app says why it could not start rather than serving sqlite errors
            raise index.Unavailable(why_not_readable(e)) from e


def look() -> None:
    """One look at whether every library's index is up to date (the copy's job "index": every INDEX_LOOK_S seconds,
    and at once when kicked). A look that fails (a wrong database setting, the database unreachable) is said in the log
    and on the status, and the next one still happens."""
    kicked = kick.take()
    for lib in every_library():
        with libraries.use(lib):
            try:
                refresh(initial=kicked and lib == libraries.FAMILY)
            except Exception as e:
                state["error"] = str(e)[:jobs.ERROR_TEXT_MAX]
                logging.getLogger("iopix.data.index").warning("index refresh failed: %s", e)


_opening = threading.Lock()


def open_library() -> None:
    """Before a request is answered from a person's own library: its index is there and has been looked at since the
    start (built now, the first time; from then on the "index" job keeps it up to date like the family's)."""
    if state["version"] is not None and libraries.index_path().exists():
        return
    with _opening:
        if state["version"] is None or not libraries.index_path().exists():
            refresh(initial=True)


def models_arrived(keys: list):
    """After a first-start download: pick the search model that just arrived if none is chosen, and kick the jobs."""
    if keys:
        try:
            for k in ("siglip2", "jinaclip", "clip"):
                if k in keys and not config.live("SEARCH_MODEL", ""):  # "": none chosen yet (the table default would say clip)
                    suite_admin.set_setting(config.APP, "SEARCH_MODEL", k)
                    break
            start_prewarm()
        except Exception as e:  # no index yet (the database unreachable on a first start): the watcher starts the jobs later
            logging.getLogger("iopix.runtime").warning("models arrived but the jobs could not start yet: %s", e)
        kick.set()


APP_NAME_DEFAULT = "ioPix"


def app_name() -> str:
    """What the viewer calls itself (Settings › Name): the top bar, the tab title, the installed app."""
    name = config.live("APP_NAME").strip()[:40]
    return APP_NAME_DEFAULT if not name or name.lower() == APP_NAME_DEFAULT.lower() else name  # "iopix" typed in any case shows as the wordmark ioPix


def app_stamp() -> str:
    """Changes whenever the front-end files change, so an open tab can tell it is stale."""
    try:
        files = [config.STATIC_DIR / f for f in ("app.js", "app.css", "index.html")] + list((config.STATIC_DIR / "js").glob("*.js"))
        return str(max(int(os.stat(f).st_mtime) for f in files))
    except OSError:
        return "0"


def rebuild_after_write():
    """The library was just written: rebuild the index now rather than wait for the
    change to be noticed. Done before the caller
    answers: what it reports (counts, what is in the trash) comes from the rebuilt index."""
    try:
        index.build()
    except Exception as e:  # the watcher retries; the cause goes to the log
        logging.getLogger("iopix.data.index").warning("rebuild after a database write failed: %s", e)
    state["version"] = None
    kick.set()


def update_after_write():
    """Like rebuild_after_write, after a write that named its photos (index.writing): the index takes in those
    photos' rows, and is only built anew when something else changed as well."""
    try:
        index.ensure_fresh()
    except Exception as e:  # the watcher retries; the cause goes to the log
        logging.getLogger("iopix.data.index").warning("index update after a database write failed: %s", e)
    state["version"] = None
    kick.set()


events.on("after_photo_write", update_after_write)
events.on("after_write", rebuild_after_write)  # writers call events.after_write() without importing the server
events.on("kick", kick.set)
