"""The suite's screens on panels Tesserae holds (https://github.com/dmellok/tesserae: a server of its own for e-ink
panels, with its own firmware; touch, panels that stay awake, many boards TRMNL's firmware does not know).

Tesserae stays what talks to the panel. The start page drives it through its API for agents (/api/mcp, a token from
Tesserae's Agent page, kept with the suite's keys and tokens):

* it installs two widgets of its own into Tesserae (trmnl/tesserae_widgets: "ioSuite screen", which asks this server
  for a picture as a device does, and "ioSuite data", the screens' data for a dashboard's own elements);
* for a panel someone here takes (adopt), it makes a device of this server (trmnl/server.py, a model named
  tesserae_...), a dashboard in Tesserae with the one widget filling it, set to that device's name and key, and binds
  the dashboard to the panel. The device is then one of the person's screens in Settings › TRMNL, with a playlist,
  quiet hours and the rest;
* it keeps the panel true (tick): Tesserae draws a dashboard when told, not when a panel asks, so the start page has
  it drawn and sent when the screen's turn is over (its playlist moves on: `next` in the device's state), when what
  the screen shows would look different (server.changed), when its owner changed its settings, and when its quiet
  hours start or end.

What Tesserae keeps for itself: the panels (they are added there, on its own page), how often a panel on a battery
wakes, and its own sign-in.

Which Tesserae: the suite's own where it has one (the app ioTesserae, which installs and runs it: found by itself,
and asked without a token when it runs in this copy, since Tesserae trusts its own machine), unless the start page's
settings name another (TESSERAE_URL, with a token from that one's Agent page).
"""
import hashlib
import io
import json
import logging
import pathlib
import re
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from iosuite_shared import admin as suite_admin, config as suite_config, credentials, db as shared_db, inside, suite
from iosuite_shared.errors import Invalid

from iostart import config, db
from iostart.trmnl import push as trmnlpush, server

log = logging.getLogger("iostart.tesserae")
APP = config.APP
TOKEN = "tesserae_token"
OWN = "iotesserae"   # the app that runs the suite's own Tesserae. No app imports another: what it says of its Tesserae
#                      is read where it keeps it, in the Shared ioSuite database (its settings, its keys and tokens)
WIDGETS = pathlib.Path(__file__).with_name("tesserae_widgets")
SCREEN, DATA = "iosuite_screen", "iosuite_data"  # the two widgets, by the names Tesserae knows them by
TICK = 10         # seconds between two looks at the screens Tesserae holds
CHECK = 30        # seconds between two looks at what a screen is made from
AGAIN = 120       # seconds before a screen that still differs is sent again (Tesserae could not draw it, say)
TIMEOUT = 60      # seconds: Tesserae draws a dashboard before it answers a push

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # Tesserae is on this machine or this network: no proxy
_seen = {}        # device id -> {nudges, check, quiet, pushed}: what tick knew of it at its last look
_lock = threading.Lock()


class Away(Exception):
    """Tesserae did not answer, or refused: said to whoever asked, in words."""


# ---- its address and token ------------------------------------------------------------------------------------------

def named() -> str:
    """The Tesserae the start page's own settings name ('' : none, the suite's own is the one)."""
    try:
        return str(shared_db.settings_of(APP).get("TESSERAE_URL") or "").strip().rstrip("/")
    except Exception:  # noqa: BLE001 - the shared database is away
        return ""


def own() -> dict | None:
    """The suite's own Tesserae, as the app that runs it says: {url, token, here}. `here`: it runs in this copy, so
    it is asked at this machine's own address, where it wants no token. None when the suite has none."""
    try:
        r = suite.get(OWN)
        if not r:
            return None
        s = shared_db.settings_of(OWN)
        elsewhere = str(s.get("ADDRESS") or "").strip().rstrip("/")
        if elsewhere:
            return {"url": elsewhere, "token": credentials.get(OWN, "token").strip(), "here": False}
        if str(s.get("RUN") or "1") == "0":
            return None
        port = str(s.get("TESSERAE_PORT") or 8765)
        if inside.runs(OWN):
            return {"url": f"http://127.0.0.1:{port}", "token": "", "here": True}
        host = urllib.parse.urlsplit(str(r.get("internalUrl") or "")).hostname
        return {"url": f"http://{host}:{port}", "token": credentials.get(OWN, "token").strip(), "here": False} if host else None
    except Exception:  # noqa: BLE001 - the shared database is away
        return None


def url() -> str:
    return named() or (own() or {}).get("url") or ""


def token() -> str:
    try:
        return credentials.get(APP, TOKEN).strip() if named() else (own() or {}).get("token") or ""
    except Exception:  # noqa: BLE001 - the shared database is away
        return ""


def here() -> bool:
    """Whether the Tesserae in use is the one this copy runs (no token, and it reaches the start page on this machine)."""
    return not named() and bool((own() or {}).get("here"))


def enabled() -> bool:
    return bool(url() and (token() or here()))


def reach() -> str | None:
    """Where Tesserae fetches the start page's pictures: its address in the network, or this machine's own for the
    Tesserae this copy runs when the start page has no other."""
    return server.local_address() or server.address() or (f"http://127.0.0.1:{suite_config.PORT}" if here() and suite_config.PORT else None)


def save(changes: dict, by: str = None) -> None:
    """{url?, token?}: an empty one clears it. `by`: who changed the token."""
    if "url" in changes:
        u = str(changes["url"] or "").strip().rstrip("/")
        if u and not re.match(r"^https?://[^\s/]+", u):
            raise Invalid("The address starts with http:// or https://")
        suite_admin.set_setting(APP, "TESSERAE_URL", u)
    if "token" in changes:
        credentials.put(APP, TOKEN, str(changes["token"] or "").strip(), by=by)


# ---- asking Tesserae ------------------------------------------------------------------------------------------------

def _ask(method: str, path: str, body=None, raw: bytes = None, base: str = None, tok: str = None):
    """One call of Tesserae's API: the JSON it answers. `body`: sent as JSON; `raw`: sent as it is (a widget's
    archive)."""
    mine = base is None
    base, tok = base or url(), tok or token()
    if not base or not (tok or (mine and here())):
        raise Away("Tesserae is not set up: its address and a token from its Agent page (Settings › TRMNL)")
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{base}/api/mcp{path}", data=data, method=method, headers={
        **({"Authorization": f"Bearer {tok}"} if tok else {}), "User-Agent": "ioSuite",
        **({"Content-Type": "application/gzip" if raw is not None else "application/json"} if data is not None else {})})
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as r:  # the address an admin gave, or the suite's own
            got = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Away("Tesserae does not take this token: make one on its Agent page") from None
        if e.code == 404 and path == "/devices":
            raise Away("This Tesserae has its API for agents switched off (its Settings › Experiments), or is older than the start page knows") from None
        try:
            said = json.loads(e.read().decode("utf-8", "replace")).get("error")
        except Exception:  # noqa: BLE001
            said = None
        raise Away(f"Tesserae: {said or f'HTTP {e.code}'}") from None
    except Exception as e:  # noqa: BLE001
        raise Away(f"Tesserae does not answer at {base}: {e}") from None
    try:
        return json.loads(got)
    except ValueError:
        raise Away(f"What answers at {base} is not Tesserae") from None


def _archive(name: str) -> bytes:
    """One of the two widgets as Tesserae takes it: a gzipped tar of its folder."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for f in sorted((WIDGETS / name).iterdir()):
            if f.is_file():
                tar.add(f, arcname=f"{name}/{f.name}")
    return out.getvalue()


def _version(name: str) -> str:
    return json.loads((WIDGETS / name / "plugin.json").read_text())["version"]


def install() -> list:
    """The two widgets, put into Tesserae when it has none or another version of them. Returns the ones installed."""
    have = {w.get("id"): w.get("version") for w in _ask("GET", "/widgets?origin=authored").get("widgets") or []}
    done = []
    for name in (SCREEN, DATA):
        if have.get(name) != _version(name):
            _ask("POST", f"/widgets/install?id={name}", raw=_archive(name))
            done.append(name)
    return done


def _panel(p: dict) -> str:
    """What a panel of Tesserae's can show, as the model a screen asks this server as: color, gray or bw."""
    if not p.get("mono"):
        return "color"
    return "gray" if len(p.get("colors") or []) > 2 else "bw"


def panels() -> list:
    return [p for p in _ask("GET", "/devices").get("devices") or [] if isinstance(p, dict) and p.get("id")]


# ---- what a person does (Settings › TRMNL) --------------------------------------------------------------------------

def _held() -> list:
    """Every device of this server that is a screen Tesserae holds."""
    rows = db.q("SELECT id FROM prt_trmnl_devices WHERE model LIKE %s AND owner IS NOT NULL", (server.HELD.replace("_", "\\_") + "%",))
    return [d for d in (server.get(r["id"]) for r in rows) if d and isinstance(d["settings"].get("tesserae"), dict)]


def state(user) -> dict:
    """What Settings › TRMNL shows of Tesserae: whether it is set up (its address to admins alone), and its panels:
    whether it is the suite's own (own: the app ioTesserae), the address it reads the start page at (reach, to admins
    alone), and which panels show this person's screens (device: the screen's id here) or someone else's (taken)."""
    admin = user.get("role") == "admin"
    mine = not named() and own() is not None
    out = {"url": named() if admin else None, "hasToken": bool(token()), "on": enabled(), "panels": [], "error": None,
           "own": mine, "reach": reach() if admin else None}
    if not out["on"]:
        return out
    try:
        got = panels()
    except Away as e:
        out["error"] = str(e)
        return out
    by = {d["settings"]["tesserae"].get("panel"): d for d in _held()}
    for p in got:
        d = by.get(p["id"])
        out["panels"].append({"id": p["id"], "name": p.get("name") or p["id"], "width": p.get("w"), "height": p.get("h"), "shows": _panel(p),
                              "device": d["id"] if d and d["owner"] == user["id"] else None, "taken": bool(d and d["owner"] != user["id"])})
    return out


def _mac(panel: str) -> str:
    """The name a panel's screen has on this server: a MAC address that is no maker's (locally administered), from the
    Tesserae it is on and its name there."""
    h = hashlib.sha256(f"{url()}|{panel}".encode()).hexdigest().upper()
    return ":".join(["02"] + [h[i:i + 2] for i in range(0, 10, 2)])


def adopt(user, panel: str) -> dict:
    """The signed-in person puts their screens on this panel of Tesserae's: a device of this server, and in Tesserae
    a dashboard with the ioSuite screen widget filling it, bound to the panel and sent. Returns the device as
    Settings › TRMNL shows it."""
    at = reach()
    if not at:
        raise Invalid("The start page has no address Tesserae could reach it at: it listens on this machine only, or has no PUBLIC_URL or INTERNAL_URL")
    with _lock:
        p = next((x for x in panels() if x["id"] == panel), None)
        if p is None:
            raise server.NotFound("Tesserae has no such panel")
        if any(d["settings"]["tesserae"].get("panel") == panel for d in _held()):
            raise Invalid("This panel shows someone's screens already")
        install()
        w, h = int(p.get("w") or 800), int(p.get("h") or 480)
        shows, mac = _panel(p), _mac(panel)
        old = server._by_mac(mac)
        if old:  # what was left of an earlier try
            server._drop(old["id"])
        d = server._new(mac, {"model": f"{server.HELD}{shows}", "width": w, "height": h})
        got = server.claim(user, d["code"])
        d = server.get(got["id"])
        d["name"] = " ".join(str(p.get("name") or panel).split())[:60]
        d["state"]["upright"] = h > w
        page = None
        try:
            page = _ask("POST", "/pages", {"name": f"ioSuite: {d['name']}", "w": w, "h": h})["id"]
            _ask("PUT", f"/pages/{page}/canvas", {"w": w, "h": h, "els": [{
                "id": "iosuite", "kind": "widget", "widget": SCREEN, "fragment": "full", "x": 0, "y": 0, "w": w, "h": h,
                "options": {"server": at, "device": mac, "key": credentials.get(APP, server._cred(d["id"])), "panel": shows}}]})
            _ask("POST", f"/pages/{page}/devices", {"device_ids": [panel]})
        except Exception:
            server._drop(d["id"])
            trmnlpush.release(user["id"])
            if page:
                _forget_page(page)
            raise
        d["settings"]["tesserae"] = {"panel": panel, "page": page}
        server._save(d, "name", "settings", "state")
    try:
        _keep(server.get(d["id"]))  # its first picture, now
    except Away as e:  # the look that comes next tries again
        log.warning("the first picture of %s: %s", d["name"], e)
    return server.public(server.get(d["id"]))


def _forget_page(page: str) -> None:
    try:
        _ask("DELETE", f"/pages/{page}")
    except Away as e:
        log.warning("the dashboard %s stays in Tesserae: %s", page, e)


def let_go(d: dict) -> None:
    """The screen is removed here (server.remove): its dashboard goes from Tesserae; the panel keeps what it shows
    until Tesserae is told what else to send it."""
    t = d["settings"].get("tesserae") or {}
    _seen.pop(d["id"], None)
    if t.get("page") and enabled():
        _forget_page(t["page"])


# ---- keeping the panels true ----------------------------------------------------------------------------------------

def send(d: dict) -> None:
    """Tesserae draws the screen's dashboard now and sends it to the panel (the widget asks this server while it does)."""
    t = d["settings"]["tesserae"]
    _ask("POST", f"/pages/{t['page']}/push", {"device_ids": [t["panel"]]})


def _keep(d: dict) -> str:
    """One look at one screen Tesserae holds: sent when it is due. Returns why it was sent, or ""."""
    now = time.time()
    st = d["state"]
    m = _seen.setdefault(d["id"], {"nudges": server.nudges(d["id"]), "check": 0.0, "quiet": None, "pushed": 0.0})
    quiet = server.quiet_left(d) is not None
    why = "quiet" if m["quiet"] is not None and quiet != m["quiet"] else ""
    m["quiet"] = quiet
    if server.nudged(d["id"], m["nudges"]):
        m["nudges"], why = server.nudges(d["id"]), "set"
    if not quiet and not st.get("hold") and now - st.get("turned", 0) >= server.refresh(d):
        d = server.get(d["id"])  # as it is now: a look of the widget may have been in between
        d["state"]["next"], d["state"]["turned"] = "at" in d["state"], now  # the first picture is the playlist's first
        server._save(d, "state")
        why = "turn"
    elif not why and now - m["check"] >= CHECK and now - m["pushed"] >= AGAIN:
        m["check"] = now
        if server.changed(d):
            why = "changed"
    if why:
        m["pushed"] = now
        send(d)
    return why


def tick() -> None:
    if not enabled():
        return
    for d in _held():
        try:
            _keep(d)
        except Exception as e:  # noqa: BLE001 - the next look tries again
            log.warning("the screen %s on Tesserae: %s", d["name"] or d["id"], e)


def job():
    """The look at the screens Tesserae holds, as one of the copy's jobs (main.py at start; TRMNL_PUSH=0 leaves it
    off: the tests)."""
    from iosuite_shared import chores
    if not config.TRMNL_PUSH:
        return None
    return chores.start(tick, every_s=TICK, first_s=TICK, name="Tesserae screens", app=APP, quiet=True,
                        title="Keep the screens on Tesserae's panels true")
