"""Home Assistant on the start page: the Home card (chosen entities, their state, a tap to toggle), sensors on the wall
display, entities in the search box, and what needs attention (a leak, smoke, a low battery, a door left open).

Settings › Home Assistant (admins) takes the address of Home Assistant and a long-lived access token (Home Assistant:
your profile › Security › Long-lived access tokens), and
the entities the page shows. The browser never talks to Home Assistant and never sees the token: every call goes
through this server, with the one token, so what the page can do is what the admin picked here, no more:

- every entity's state may be read by anyone signed in (the card, the wall, the search box);
- an entity is switched (a light, a switch, a scene, a script, a lock, a cover…) only when the admin ticked
  "control" for it, and only by an editor or an admin of the start page: a viewer sees the state and switches nothing
  (iostart/homeassistant/api.py). Home Assistant itself decides nothing per person.

A room (rooms(), room()) is an area of Home Assistant, for a wall display that hangs in it: the rooms are Home
Assistant's own, with what it has in each, so there is no second list to keep. A room shows what people use of its
area (the lights, the thermostat, the players, the room's temperature) and leaves out what Home Assistant itself
keeps aside (diagnostic and configuration entities). An admin puts a room on a display, which is what lets the
displays switch in it: the lights, switches, fans, players and thermostats by themselves, a lock or a cover only when
the admin says so; the admin may hide an entity, or show one more, room by room.

Home Assistant is on the local network and quick: all its states are fetched in one call and kept STATES_TTL seconds
here, so a houseful of open pages refreshing at once costs one call. The settings come from the database once every
SETTINGS_TTL seconds, the card is built once per change for every open page, and the pages are woken only by a change
to something they show (a chosen entity, or one the built-in alerts watch), not by every sensor in the house.
"""
import hashlib
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from iosuite_shared import admin as suite_admin, credentials, db as shared_db, links

from iostart import config

APP = config.APP
from iostart.homeassistant.feed import Feed, ask as _ask

STATES_TTL = 5          # seconds the states are kept (the card redraws every minute, the search box types faster)
SETTINGS_TTL = 10       # seconds the settings read from the database are kept (save() drops them at once)
TIMEOUT = 6
MAX_ENTITIES = 40       # on the card
MAX_ROOM_ENTITIES = 400  # an admin's choices kept for one room
AREAS_TTL = 120          # seconds Home Assistant's areas, and what is in each, are kept
LOW_BATTERY = 15        # percent
_lock = threading.Lock()
_cache = {"at": 0.0, "items": None, "live": False}   # live: fed by the websocket (iostart/homeassistant/feed.py), never stale
feed = Feed(sys.modules[__name__])
_ENTITY_RE = re.compile(r"^[a-z_0-9]+\.[a-z0-9_]+$")

# what a tap does per domain: the service called for toggle / on / off (None: the domain cannot be switched)
CONTROLS = {
    "light": ("homeassistant.toggle", "homeassistant.turn_on", "homeassistant.turn_off"),
    "switch": ("homeassistant.toggle", "homeassistant.turn_on", "homeassistant.turn_off"),
    "fan": ("homeassistant.toggle", "homeassistant.turn_on", "homeassistant.turn_off"),
    "input_boolean": ("homeassistant.toggle", "homeassistant.turn_on", "homeassistant.turn_off"),
    "humidifier": ("homeassistant.toggle", "homeassistant.turn_on", "homeassistant.turn_off"),
    "media_player": ("media_player.media_play_pause", "media_player.turn_on", "media_player.turn_off"),
    "scene": ("scene.turn_on", "scene.turn_on", None),
    "script": ("script.turn_on", "script.turn_on", "script.turn_off"),
    "automation": ("automation.trigger", "automation.turn_on", "automation.turn_off"),
    "button": ("button.press", "button.press", None),
    "input_button": ("input_button.press", "input_button.press", None),
    "lock": ("lock.toggle", "lock.lock", "lock.unlock"),
    "cover": ("cover.toggle", "cover.open_cover", "cover.close_cover"),
    "vacuum": ("vacuum.toggle", "vacuum.start", "vacuum.return_to_base"),
    "siren": ("siren.toggle", "siren.turn_on", "siren.turn_off"),
    "climate": ("climate.toggle", "climate.turn_on", "climate.turn_off"),  # the card opens its own popup (set_climate) instead
}
ACTIONS = ("toggle", "on", "off")
# what /set sets (set_entity); the ones not in CONTROLS have no switch at all, only what is set
SETS = ("climate", "cover", "light", "media_player", "fan", "humidifier", "vacuum", "select", "input_select", "number", "input_number",
        "water_heater")
MAX_OPTIONS = 40        # modes, sources, options of one entity
# a binary sensor of one of these kinds that is on needs attention wherever it is (the built-in alerts)
URGENT_CLASSES = {"moisture": "Leak", "smoke": "Smoke", "gas": "Gas", "carbon_monoxide": "Carbon monoxide",
                  "safety": "Unsafe", "problem": "Problem", "tamper": "Tampered"}
# how a binary sensor's on/off reads, per device class: (on, off)
BINARY_WORDS = {"door": ("Open", "Closed"), "garage_door": ("Open", "Closed"), "window": ("Open", "Closed"), "opening": ("Open", "Closed"),
                "lock": ("Unlocked", "Locked"), "motion": ("Motion", "Clear"), "occupancy": ("Occupied", "Clear"), "presence": ("Home", "Away"),
                "moisture": ("Wet", "Dry"), "smoke": ("Smoke", "Clear"), "gas": ("Gas", "Clear"), "carbon_monoxide": ("CO", "Clear"),
                "problem": ("Problem", "OK"), "safety": ("Unsafe", "Safe"), "battery": ("Low", "OK"), "battery_charging": ("Charging", "Not charging"),
                "connectivity": ("Connected", "Disconnected"), "plug": ("Plugged in", "Unplugged"), "power": ("On", "Off"),
                "running": ("Running", "Not running"), "update": ("Update", "Up to date"), "vibration": ("Vibration", "Clear"),
                "cold": ("Cold", "OK"), "heat": ("Hot", "OK"), "light": ("Light", "Dark"), "sound": ("Sound", "Quiet"),
                "tamper": ("Tampered", "OK"), "moving": ("Moving", "Still")}


class HAError(Exception):
    """(status, why): what the API answers; 502 when Home Assistant cannot be reached."""

    def __init__(self, why: str, status: int = 502):
        super().__init__(why)
        self.status = status


# ------------------------------------------------------------------ settings

_conf = {"at": 0.0, "v": None}   # the settings as last read, and when
_home = {"key": None, "v": None}  # the card as last built, and from what


def _saved() -> dict:
    """{url, token, entities, builtin, name} as saved (the database, and the token with the suite's keys), read together
    and kept SETTINGS_TTL seconds. Every open page asks for the card on every change, and the card needs all five."""
    now = time.monotonic()
    c = _conf["v"]
    if c is not None and now - _conf["at"] < SETTINGS_TTL:
        return c
    try:
        rows = shared_db.settings_of(APP)   # the suite's one home for an app's settings
    except Exception:  # noqa: BLE001 - the shared database is away
        rows = {}
    try:
        tok = credentials.get(APP, "ha_token").strip()
    except Exception:  # noqa: BLE001 - the shared database is away
        tok = ""
    try:
        items = json.loads(rows["HA_ENTITIES"]) if rows.get("HA_ENTITIES") else []
    except ValueError:
        items = []
    chosen = [_clean(e) for e in items if isinstance(e, dict) and _ENTITY_RE.match(str(e.get("id", "")))]
    try:
        saved_rooms = json.loads(rows["HA_ROOMS"]) if rows.get("HA_ROOMS") else []
    except ValueError:
        saved_rooms = []
    c = {"url": rows.get("HA_URL") or "", "token": tok, "entities": chosen, "ids": {e["id"] for e in chosen},
         "rooms": {str(r["id"]): r["entities"] for r in saved_rooms if isinstance(r, dict) and r.get("id") and isinstance(r.get("entities"), dict)},
         "builtin": rows.get("HA_BUILTIN_ALERTS") != "0", "name": rows.get("HA_NAME") or "",
         "assist": rows.get("HA_ASSIST") != "0", "speak": rows.get("HA_ASSIST_SPEAK") != "0",
         "pipeline": rows.get("HA_ASSIST_PIPELINE") or ""}
    _conf.update(at=now, v=c)
    return c


def reload() -> None:
    """The settings changed: read them again."""
    _conf["v"] = None
    _home["key"] = None


def url() -> str:
    return _saved()["url"].strip().rstrip("/")


def token() -> str:
    """The token kept with the suite's keys and tokens (the Shared ioSuite database)."""
    return _saved()["token"]


def enabled() -> bool:
    return bool(url() and token())


def entities() -> list[dict]:
    """The admin's list, in order: [{id, name, control, wall, alert}]. name: what the card calls it ("" for Home
    Assistant's own name); control: a tap switches it; wall: shown on the wall display; alert: the state (text, as Home
    Assistant writes it: "on", "open", "unlocked"…) that needs attention, or ""."""
    return [dict(e) for e in _saved()["entities"]]


def _clean(e: dict) -> dict:
    return {"id": str(e["id"]), "name": str(e.get("name") or "")[:64].strip(), "control": bool(e.get("control")),
            "wall": bool(e.get("wall")), "alert": str(e.get("alert") or "")[:32].strip().lower()}


def builtin_alerts() -> bool:
    return _saved()["builtin"]


def assist_on() -> bool:
    """The voice assistant is offered on the page (Home Assistant set up, and not switched off in Settings)."""
    return enabled() and _saved()["assist"]


def assist_speaks() -> bool:
    return _saved()["speak"]


def assist_pipeline() -> str:
    """The assistant picked in Settings ("" for the one Home Assistant prefers)."""
    return _saved()["pipeline"]


def house() -> str:
    """What Home Assistant calls the house (learned when the connection is tested)."""
    return _saved()["name"]


def settings() -> dict:
    """What Settings › Home Assistant shows (the token never leaves the server)."""
    return {"enabled": enabled(), "url": url(), "hasToken": bool(token()), "entities": entities(), "builtinAlerts": builtin_alerts(),
            "name": house(), "live": feed.live, "liveError": feed.error,
            "assist": _saved()["assist"], "assistSpeak": assist_speaks(), "assistPipeline": assist_pipeline()}


def save(changes: dict, by: str = None) -> None:
    """{url?, token?, entities?, builtinAlerts?, assist?, assistSpeak?, assistPipeline?}: an empty url or token clears
    it. `by`: who changed the token."""
    if "url" in changes:
        u = str(changes["url"] or "").strip().rstrip("/")
        if u and not re.match(r"^https?://[^\s/]+", u):
            raise HAError("The address starts with http:// or https://", 400)
        suite_admin.set_setting(config.APP, "HA_URL", u)
    if "token" in changes:
        credentials.put(APP, "ha_token", str(changes["token"] or "").strip(), by=by)
    if "entities" in changes:
        items = changes["entities"]
        if not isinstance(items, list) or len(items) > MAX_ENTITIES:
            raise HAError(f"entities: a list of up to {MAX_ENTITIES}", 400)
        seen = set()
        out = []
        for e in items:
            if not isinstance(e, dict) or not _ENTITY_RE.match(str(e.get("id", ""))):
                raise HAError("entities: each with an id like light.kitchen", 400)
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            out.append(_clean(e))
        suite_admin.set_setting(config.APP, "HA_ENTITIES", json.dumps(out))
    if "builtinAlerts" in changes:
        suite_admin.set_setting(config.APP, "HA_BUILTIN_ALERTS", bool(changes["builtinAlerts"]))
    if "assist" in changes:
        suite_admin.set_setting(config.APP, "HA_ASSIST", bool(changes["assist"]))
    if "assistSpeak" in changes:
        suite_admin.set_setting(config.APP, "HA_ASSIST_SPEAK", bool(changes["assistSpeak"]))
    if "assistPipeline" in changes:
        p = str(changes["assistPipeline"] or "").strip()
        if not re.match(r"^[A-Za-z0-9_\-]{0,64}$", p):
            raise HAError("assistPipeline: an assistant's id", 400)
        suite_admin.set_setting(config.APP, "HA_ASSIST_PIPELINE", p)
    reload()
    if "url" in changes or "token" in changes:
        feed.restart()
        feed_down()
    forget(devices=True)


def forget(devices: bool = False) -> None:
    """The REST copy is dropped (the live one stays: the feed keeps it right), and the card is built afresh."""
    _home["key"] = None
    if not _cache["live"]:
        _cache.update(at=0.0, items=None)
    if devices:
        _devices.clear()
        _areas["v"] = None


def prime(states: list[dict]) -> None:
    """The feed connected: its full list becomes the copy, and the copy is live from now on."""
    with _lock:
        _cache.update(at=time.time(), items=list(states), live=True)
    _home["key"] = None


def apply(entity_id: str, new_state: dict | None) -> bool:
    """One state_changed from the feed folded into the copy; True when the pages may show the change (the feed wakes
    them only then: a house has hundreds of sensors that change all day and are on no card)."""
    with _lock:
        items = _cache["items"]
        if items is None or not _cache["live"]:
            return False
        old = None
        for i, st in enumerate(items):
            if st.get("entity_id") == entity_id:
                old = st
                if new_state is None:
                    del items[i]
                else:
                    items[i] = new_state
                break
        else:
            if new_state is None:
                return False
            items.append(new_state)
        _cache["at"] = time.time()
    if _shown(entity_id, old, new_state):
        _home["key"] = None
        return True
    return False


def _watched(st: dict | None) -> bool:
    """Whether the built-in alerts look at this entity (a leak, smoke or problem sensor, a battery)."""
    if not st:
        return False
    dom, cls = _domain(st.get("entity_id") or ""), (st.get("attributes") or {}).get("device_class") or ""
    return (dom == "binary_sensor" and (cls in URGENT_CLASSES or cls == "battery")) or (dom == "sensor" and cls == "battery")


def _shown(entity_id: str, old: dict | None, new: dict | None) -> bool:
    """Whether a change to this entity can change the card, the wall or the alerts."""
    try:
        c = _saved()
    except Exception:  # noqa: BLE001 - the database is away: wake the pages, they ask again
        return True
    return entity_id in c["ids"] or (c["builtin"] and (_watched(old) or _watched(new)))


def feed_down() -> None:
    """The feed lost its connection: back to the REST copy, fetched afresh."""
    with _lock:
        _cache.update(at=0.0, items=None, live=False)
    _home["key"] = None


# ------------------------------------------------------------------ Home Assistant's REST API

def _call(method: str, path: str, body: dict | None = None, base: str = "", tok: str = "") -> object:
    """One call to Home Assistant's REST API (/api/…). Replaced in the tests."""
    base, tok = base or url(), tok or token()
    if not base or not tok:
        raise HAError("Home Assistant is not set up", 400)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{base}{path}", data=data, method=method,
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/json",
                                          "Content-Type": "application/json", "User-Agent": "iostart"})
    try:
        with links.call(req, timeout=TIMEOUT) as r:  # the token never follows a redirect to another host
            raw = r.read().decode("utf-8", "replace")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise HAError("Home Assistant refused the token", 502)
        if e.code == 404:
            raise HAError("Home Assistant: not found (is the address its root, e.g. http://homeassistant.local:8123?)", 502)
        raise HAError(f"Home Assistant answered {e.code}", 502)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        raise HAError(f"Could not reach Home Assistant: {str(e)[:120]}", 502)


MAX_PICTURE = 4 * 1024 * 1024


def _raw(path: str) -> tuple[bytes, str]:
    """A file of Home Assistant's own (a path on it), with the token: (bytes, content type). Replaced in the tests."""
    base, tok = url(), token()
    if not base or not tok:
        raise HAError("Home Assistant is not set up", 400)
    req = urllib.request.Request(f"{base}{path}", headers={"Authorization": f"Bearer {tok}", "User-Agent": "iostart"})
    try:
        with links.call(req, timeout=TIMEOUT) as r:  # the token never follows a redirect to another host
            data = r.read(MAX_PICTURE + 1)
            return data, str(r.headers.get("Content-Type") or "")
    except urllib.error.HTTPError as e:
        raise HAError(f"Home Assistant answered {e.code}", 404 if e.code == 404 else 502)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        raise HAError(f"Could not reach Home Assistant: {str(e)[:120]}", 502)


def picture(entity_id: str) -> tuple[bytes, str]:
    """What a media player shows of what it plays (its entity_picture, a path on Home Assistant): (bytes, type)."""
    st = next((s for s in all_states() if s.get("entity_id") == entity_id), None)
    pic = (st or {}).get("attributes", {}).get("entity_picture")
    if not isinstance(pic, str) or not pic.startswith("/") or pic.startswith("//"):
        raise HAError("No picture", 404)
    data, ctype = _raw(pic)
    if not ctype.lower().startswith("image/") or len(data) > MAX_PICTURE:
        raise HAError("No picture", 404)
    return data, ctype.split(";")[0].strip()


def test(base: str = "", tok: str = "") -> dict:
    """Tries the address and token (the saved ones when empty): {ok, name, version, entities}. Keeps the instance's
    name for the card's title. The saved token goes to the saved address only."""
    base = (base or "").strip().rstrip("/") or url()
    tok = (tok or "").strip()
    if not tok:
        if url() and base != url():
            raise HAError("Type the token again to test another address", 400)
        tok = token()
    if not base or not tok:
        raise HAError("An address and a token first", 400)
    cfg = _call("GET", "/api/config", base=base, tok=tok)
    if not isinstance(cfg, dict):
        raise HAError("That is not Home Assistant's API", 502)
    states = _call("GET", "/api/states", base=base, tok=tok)
    name = str(cfg.get("location_name") or "Home")
    if base == url() and tok == token():
        suite_admin.set_setting(config.APP, "HA_NAME", name)
        reload()
    return {"ok": True, "name": name, "version": cfg.get("version"), "entities": len(states) if isinstance(states, list) else 0}


_unit = {"v": ""}


def temp_unit() -> str:
    """°C or °F, as Home Assistant is set (its /api/config), asked once."""
    if not _unit["v"]:
        try:
            cfg = _call("GET", "/api/config")
            _unit["v"] = str(((cfg or {}).get("unit_system") or {}).get("temperature") or "°C") if isinstance(cfg, dict) else "°C"
        except HAError:
            return "°C"
    return _unit["v"]


def all_states() -> list[dict]:
    """Every entity, as Home Assistant lists them: the live copy the feed keeps, else the REST copy kept STATES_TTL seconds."""
    now = time.time()
    if _cache["items"] is not None and (_cache["live"] or now - _cache["at"] < STATES_TTL):
        return _cache["items"]
    with _lock:
        if _cache["items"] is not None and time.time() - _cache["at"] < STATES_TTL:
            return _cache["items"]
        items = _call("GET", "/api/states")
        _cache.update(at=time.time(), items=items if isinstance(items, list) else [])
        return _cache["items"]


_devices: dict[str, str] = {}   # entity id → device id ("" when it has none), asked once per entity


def device_ids(entity_ids: list[str]) -> dict[str, str]:
    """{entity id: device id} for the ones that belong to a device, by way of the template API (the REST API does not
    list the device registry). A link to the device page lets a person change what a tile cannot (a thermostat)."""
    missing = [e for e in dict.fromkeys(entity_ids) if e not in _devices and _ENTITY_RE.match(e)]
    if missing:
        try:
            got = _call("POST", "/api/template", {"template": "{{ " + json.dumps(missing) + " | map('device_id') | list | to_json }}"})
        except HAError:
            got = None
        if isinstance(got, str):
            try:
                got = json.loads(got)
            except ValueError:
                got = None
        for e, d in zip(missing, got if isinstance(got, list) and len(got) == len(missing) else [None] * len(missing)):
            _devices[e] = d if isinstance(d, str) else ""
    return {e: _devices[e] for e in entity_ids if _devices.get(e)}


# ------------------------------------------------------------------ what the page shows

def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def _title(s: str) -> str:
    return s.replace("_", " ").strip().capitalize() if s else s


def describe(st: dict, chosen: dict | None = None) -> dict:
    """One entity for the page: {id, domain, name, state, text, unit, on, icon, class, control, attrs}. `text` is the
    state as people read it ("Open", "21.5 °C", "Playing"); `on` says whether a switchable thing is on."""
    eid = st.get("entity_id") or ""
    a = st.get("attributes") or {}
    dom = _domain(eid)
    state = str(st.get("state", ""))
    unit = a.get("unit_of_measurement") or ""
    cls = a.get("device_class") or ""
    chosen = chosen or {}
    name = chosen.get("name") or a.get("friendly_name") or _title(eid.split(".", 1)[-1])
    on = None
    if dom in ("light", "switch", "fan", "input_boolean", "humidifier", "siren", "automation", "script", "binary_sensor"):
        on = state == "on"
    elif dom == "media_player":
        on = state in ("playing", "on", "paused")
    elif dom == "lock":
        on = state == "unlocked"
    elif dom == "cover":
        on = state in ("open", "opening")
    elif dom == "vacuum":
        on = state in ("cleaning", "returning")
    if dom in ("scene", "button", "input_button") and state != "unavailable":  # their state is when they last ran
        text = "Tap to run" if chosen.get("control") else ""
    elif dom == "script" and state != "unavailable":
        text = "Running" if state == "on" else ("Tap to run" if chosen.get("control") else "")
    elif state in ("unavailable", "unknown"):
        text = "Unavailable" if state == "unavailable" else "Unknown"
    elif dom == "binary_sensor":
        text = (BINARY_WORDS.get(cls) or ("On", "Off"))[0 if state == "on" else 1]
    elif unit:
        try:
            v = float(state)
            text = f"{v:g} {unit}".replace(" %", "%").replace(" °", "°")
            if unit in ("°C", "°F"):
                text = f"{round(v, 1):g}{unit}"
        except ValueError:
            text = f"{state} {unit}"
    elif dom == "lock":
        text = _title(state)
    elif dom == "climate":
        cur, target = a.get("current_temperature"), a.get("temperature")
        text = f"{_title(state)}" + (f" · {cur:g}°" if isinstance(cur, (int, float)) else "") + (f" → {target:g}°" if isinstance(target, (int, float)) else "")
    elif dom == "weather":
        text = _title(state) + (f" · {a['temperature']:g}°" if isinstance(a.get("temperature"), (int, float)) else "")
    elif dom == "media_player" and state in ("playing", "paused") and a.get("media_title"):
        text = f"{_title(state)} · {a['media_title']}"
    elif dom == "person" or dom == "device_tracker":
        text = "Home" if state == "home" else ("Away" if state == "not_home" else _title(state))
    elif dom == "light" and state == "on" and isinstance(a.get("brightness"), (int, float)):
        text = f"On · {round(a['brightness'] / 255 * 100)}%"
    elif dom == "fan" and state == "on" and (a.get("preset_mode") or isinstance(a.get("percentage"), (int, float))):
        text = f"On · {_title(str(a['preset_mode']))}" if a.get("preset_mode") else f"On · {round(a['percentage'])}%"
    elif dom == "humidifier" and state == "on" and isinstance(a.get("humidity"), (int, float)):
        text = f"On · {a['humidity']:g}%"
    elif dom == "water_heater":
        cur, target = a.get("current_temperature"), a.get("temperature")
        text = f"{_title(state)}" + (f" · {cur:g}°" if isinstance(cur, (int, float)) else "") + (f" → {target:g}°" if isinstance(target, (int, float)) else "")
    else:
        text = _title(state)
    out = {"id": eid, "domain": dom, "name": name, "state": state, "text": text, "unit": unit, "on": on, "class": cls,
           "icon": a.get("icon") or "", "control": bool(chosen.get("control")) and (dom in CONTROLS or dom in SETS) and state != "unavailable",
           "changed": st.get("last_changed")}
    bat = a.get("battery_level")
    if isinstance(bat, (int, float)):
        out["battery"] = bat
    feat = a.get("supported_features") if isinstance(a.get("supported_features"), int) else 0
    num = lambda k: a.get(k) if isinstance(a.get(k), (int, float)) and not isinstance(a.get(k), bool) else None  # noqa: E731
    word = lambda k: a.get(k) if isinstance(a.get(k), str) else None  # noqa: E731
    words = lambda k: [m for m in (a.get(k) if isinstance(a.get(k), list) else []) if isinstance(m, str)][:MAX_OPTIONS]  # noqa: E731
    if dom == "media_player":  # what a player's tile needs: what plays, its picture, its volume, what it can do
        vol, pic = num("volume_level"), a.get("entity_picture") if isinstance(a.get("entity_picture"), str) else ""
        if pic.startswith("/") and not pic.startswith("//"):   # Home Assistant's own: through this server, with the token
            pic = f"api/ha/{eid}/picture?v={hashlib.sha1(pic.encode()).hexdigest()[:12]}"
        elif not re.match(r"^https?://", pic):
            pic = ""
        out["media"] = {"title": str(a.get("media_title") or "")[:160], "artist": str(a.get("media_artist") or a.get("media_series_title") or "")[:120],
                        "album": str(a.get("media_album_name") or "")[:120], "picture": pic,
                        "volume": round(vol * 100) if vol is not None else None, "muted": bool(a.get("is_volume_muted")),
                        "duration": num("media_duration"), "position": num("media_position"), "positionAt": a.get("media_position_updated_at") or None,
                        "canPause": bool(feat & 1), "canVolume": bool(feat & 4), "canPrevious": bool(feat & 16), "canNext": bool(feat & 32),
                        "canStop": bool(feat & 4096), "canPlay": bool(feat & 16384),
                        # and what its own panel sets: where the sound comes from and how it sounds, mute, shuffle, repeat, its power
                        "canMute": bool(feat & 8), "canOn": bool(feat & 128), "canOff": bool(feat & 256),
                        "source": word("source"), "sources": words("source_list") if feat & 2048 else [],
                        "sound": word("sound_mode"), "sounds": words("sound_mode_list") if feat & 65536 else [],
                        "shuffle": bool(a.get("shuffle")), "canShuffle": bool(feat & 32768),
                        "repeat": word("repeat") or "off", "canRepeat": bool(feat & 262144)}
    if dom == "light":  # what a slider needs: how bright it is (percent, None when off), and whether it dims at all
        modes = a.get("supported_color_modes") if isinstance(a.get("supported_color_modes"), list) else []
        bri = a.get("brightness")
        rgb = a.get("rgb_color") if isinstance(a.get("rgb_color"), (list, tuple)) and len(a["rgb_color"]) == 3 else None
        out["light"] = {"brightness": round(bri / 255 * 100) if isinstance(bri, (int, float)) else None,
                        "dims": any(m != "onoff" for m in modes) or isinstance(bri, (int, float)),
                        # white from warm to cold, a color, an effect: as the light takes them
                        "canKelvin": "color_temp" in modes, "kelvin": num("color_temp_kelvin"),
                        "minKelvin": num("min_color_temp_kelvin") or 2000, "maxKelvin": num("max_color_temp_kelvin") or 6500,
                        "canColor": any(m in ("hs", "rgb", "rgbw", "rgbww", "xy") for m in modes),
                        "color": [int(v) for v in rgb] if rgb and all(isinstance(v, (int, float)) for v in rgb) else None,
                        "effect": word("effect"), "effects": words("effect_list") if feat & 4 else []}
    if dom == "cover":  # what the cover popup needs: open / close / stop / a position, as the cover supports them
        out["cover"] = {"position": num("current_position"),
                        "canOpen": bool(feat & 1), "canClose": bool(feat & 2), "canPosition": bool(feat & 4), "canStop": bool(feat & 8), "moving": state in ("opening", "closing"),
                        "tilt": num("current_tilt_position"), "canTilt": bool(feat & 128)}
    if dom == "climate":  # what the climate popup needs
        out["climate"] = {"mode": state, "modes": [m for m in (a.get("hvac_modes") or []) if isinstance(m, str)], "action": a.get("hvac_action"),
                          "current": num("current_temperature"), "target": num("temperature"), "low": num("target_temp_low"), "high": num("target_temp_high"),
                          "min": num("min_temp") if num("min_temp") is not None else 7, "max": num("max_temp") if num("max_temp") is not None else 35,
                          "step": num("target_temp_step") or 0.5, "humidity": num("current_humidity"),
                          "fan": a.get("fan_mode"), "fans": [m for m in (a.get("fan_modes") or []) if isinstance(m, str)],
                          "preset": a.get("preset_mode"), "presets": [m for m in (a.get("preset_modes") or []) if isinstance(m, str)],
                          "swing": word("swing_mode"), "swings": words("swing_modes") if feat & 32 else [],
                          "canHumidity": bool(feat & 4), "targetHumidity": num("humidity"),
                          "minHumidity": num("min_humidity") if num("min_humidity") is not None else 30,
                          "maxHumidity": num("max_humidity") if num("max_humidity") is not None else 99,
                          "unit": temp_unit()}
    if dom == "fan":  # a fan, an air purifier: how fast, its modes, whether it swings, which way it turns
        out["fan"] = {"speed": round(num("percentage")) if num("percentage") is not None else None, "step": num("percentage_step") or 1,
                      "canSpeed": bool(feat & 1), "oscillating": bool(a.get("oscillating")), "canOscillate": bool(feat & 2),
                      "direction": word("direction"), "canDirection": bool(feat & 4),
                      "preset": word("preset_mode"), "presets": words("preset_modes") if feat & 8 else []}
    if dom == "humidifier":
        out["humidifier"] = {"target": num("humidity"), "current": num("current_humidity"),
                             "min": num("min_humidity") if num("min_humidity") is not None else 0,
                             "max": num("max_humidity") if num("max_humidity") is not None else 100,
                             "mode": word("mode"), "modes": words("available_modes") if feat & 1 else [], "action": word("action")}
    if dom == "vacuum":
        out["vacuum"] = {"canStart": bool(feat & 8192), "canPause": bool(feat & 4), "canStop": bool(feat & 8), "canDock": bool(feat & 16),
                         "canLocate": bool(feat & 512), "canSpot": bool(feat & 1024),
                         "fan": word("fan_speed"), "fans": words("fan_speed_list") if feat & 32 else []}
    if dom in ("select", "input_select"):
        out["select"] = {"option": state, "options": words("options")}
    if dom in ("number", "input_number"):
        try:
            v = float(state)
        except ValueError:
            v = None
        out["number"] = {"value": v, "min": num("min") if num("min") is not None else 0, "max": num("max") if num("max") is not None else 100,
                         "step": num("step") or 1, "unit": unit}
    if dom == "water_heater":
        out["heater"] = {"current": num("current_temperature"), "target": num("temperature") if feat & 1 else None,
                         "min": num("min_temp") if num("min_temp") is not None else 30, "max": num("max_temp") if num("max_temp") is not None else 65,
                         "step": num("target_temp_step") or 1, "mode": word("operation_mode") or state,
                         "modes": words("operation_list") if feat & 2 else [], "unit": temp_unit()}
    return out


def home() -> dict:
    """The Home card and the wall: {enabled, name, url, items: [describe…], wall: [ids], alerts: [{id, name, text, why}],
    assist (the voice assistant is offered), assistSpeak (its answers are read aloud)}."""
    if not enabled():
        return {"enabled": False}
    feed.ensure()
    chosen = entities()
    try:
        states = all_states()
    except HAError as e:
        return {"enabled": True, "name": house() or "Home", "url": url(), "error": str(e), "items": [], "wall": [], "alerts": [],
                "assist": assist_on(), "assistSpeak": assist_speaks()}
    # built once per change, for every page that asks: live, the feed's version says when something shown changed;
    # otherwise the REST copy's age does
    devs = device_ids([c["id"] for c in chosen])  # asked once per entity
    key = (feed.version, feed.live) if _cache["live"] else (_cache["at"], feed.live)
    key = (*key, _conf["at"], len(_devices))
    if _home["key"] == key:
        return _home["v"]
    by = {s.get("entity_id"): s for s in states}
    items = []
    for c in chosen:
        st = by.get(c["id"])
        items.append(describe(st, c) if st else {"id": c["id"], "domain": _domain(c["id"]), "name": c["name"] or _title(c["id"].split(".", 1)[-1]),
                                                   "state": "missing", "text": "Not in Home Assistant", "on": None, "control": False, "unit": "", "class": "", "icon": ""})
    for it in items:
        if devs.get(it["id"]):
            it["device"] = devs[it["id"]]
    out = {"enabled": True, "name": house() or "Home", "url": url(), "items": items, "live": feed.live,
           "wall": [c["id"] for c in chosen if c["wall"]], "alerts": alerts(states, chosen, by),
           "assist": assist_on(), "assistSpeak": assist_speaks()}
    _home.update(key=key, v=out)
    return out  # shared between the pages: read, never changed (iostart/homeassistant/api.py copies what it changes)


def alerts(states: list[dict], chosen: list[dict], by: dict | None = None) -> list[dict]:
    """What needs attention: a chosen entity in the state its "alert when" names, and (built-in, every entity) a leak,
    smoke, gas, CO, safety or problem sensor that is on, and a battery at LOW_BATTERY% or under."""
    by = by if by is not None else {s.get("entity_id"): s for s in states}
    out, seen = [], set()
    for c in chosen:
        st = by.get(c["id"])
        if not c["alert"] or not st or str(st.get("state", "")).lower() != c["alert"]:
            continue
        d = describe(st, c)
        out.append({"id": c["id"], "name": d["name"], "text": d["text"], "why": "state"})
        seen.add(c["id"])
    if builtin_alerts():
        names = {c["id"]: c["name"] for c in chosen}
        for st in states:
            eid = st.get("entity_id") or ""
            if eid in seen:
                continue
            a = st.get("attributes") or {}
            dom, state, cls = _domain(eid), str(st.get("state", "")), a.get("device_class") or ""
            name = names.get(eid) or a.get("friendly_name") or eid
            if dom == "binary_sensor" and state == "on" and cls in URGENT_CLASSES:
                out.append({"id": eid, "name": name, "text": URGENT_CLASSES[cls], "why": cls})
            elif dom == "binary_sensor" and state == "on" and cls == "battery":
                out.append({"id": eid, "name": name, "text": "Low battery", "why": "battery"})
            elif dom == "sensor" and cls == "battery":
                try:
                    if float(state) <= LOW_BATTERY:
                        out.append({"id": eid, "name": name, "text": f"Battery {float(state):g}%", "why": "battery"})
                except ValueError:
                    pass
    # the admin's own first, then the urgent sensors, then the batteries
    rank = {"state": 0, "battery": 2}
    out.sort(key=lambda a: rank.get(a["why"], 1))
    return out[:12]


def search(q: str, limit: int = 8) -> list[dict]:
    """Entities whose name or id contains every word of q (the search box; Settings' picker with a higher limit)."""
    words = [w for w in re.split(r"\s+", (q or "").lower().strip()) if w]
    if not words or not enabled():
        return []
    chosen = {c["id"]: c for c in entities()}
    out = []
    for st in all_states():
        eid = st.get("entity_id") or ""
        hay = f"{eid.replace('_', ' ').replace('.', ' ')} {(st.get('attributes') or {}).get('friendly_name') or ''}".lower()
        if all(w in hay for w in words):
            d = describe(st, chosen.get(eid))
            d["chosen"] = eid in chosen
            out.append(d)
    out.sort(key=lambda d: (not d["chosen"], d["name"].lower()))   # the ones on the card first, then by name
    out = out[:limit]
    devs = device_ids([d["id"] for d in out])
    for d in out:
        if devs.get(d["id"]):
            d["device"] = devs[d["id"]]
    return out


# ------------------------------------------------------------------ rooms: a wall display's own page

# a room, in this order: what people switch first, then what they set, then what they only read
_KINDS = ("light", "switch", "fan", "scene", "media_player", "climate", "cover", "lock", "humidifier", "vacuum", "input_boolean",
          "water_heater", "select", "input_select", "number", "input_number", "sensor", "binary_sensor")
# what a room shows of its area by itself: these kinds whole, and of the sensors the ones that say how the room is
_ROOM_KINDS = ("light", "switch", "fan", "scene", "media_player", "climate", "cover", "lock", "humidifier", "vacuum", "input_boolean",
               "water_heater", "select", "input_select", "number", "input_number")
_ROOM_SENSORS = {"sensor": ("temperature", "humidity", "carbon_dioxide", "pm25", "aqi", "illuminance"),
                 "binary_sensor": ("door", "window", "garage_door", "opening", "motion", "occupancy", "presence", "smoke", "gas", "moisture",
                                   "carbon_monoxide", "lock")}
# and what a display may switch there by itself; a lock or a cover takes the admin's own word (HOWS: tap)
_ROOM_TAPS = ("light", "switch", "fan", "scene", "media_player", "climate", "humidifier", "vacuum", "input_boolean",
              "water_heater", "select", "input_select", "number", "input_number")
# What Home Assistant keeps aside on a device (its settings, its upkeep: a purifier's child lock, its display, how much
# of its filter is left) is no tile of the room: it is shown with its device, and set there only on the admin's word.
# Of those, by themselves: the settings, and the readings in percent or in time. A signal strength or an address is not.
_ASIDE_KINDS = ("switch", "select", "number", "light")
_ASIDE_UNITS = ("%", "h", "d", "min")
_ASIDE_CLASSES = ("battery", "duration", "problem")
HOWS = ("tap", "show", "hide")   # an entity in a room: a tap switches it, it is only shown, it is left out

_areas = {"at": 0.0, "v": None}


def _registries() -> list:
    """Home Assistant's area, device and entity registries, as its websocket lists them."""
    try:
        return _ask(url(), token(), ["config/area_registry/list", "config/device_registry/list", "config/entity_registry/list"])
    except Exception as e:  # noqa: BLE001 - not reachable, refused, or an answer that is none
        raise HAError(f"Home Assistant's areas: {str(e)[:120] or e.__class__.__name__}")


def areas() -> list[dict]:
    """Home Assistant's areas with what is in each: [{id, name, entities: {entity id: aside}, devices: {entity id:
    device id}}], by name, kept AREAS_TTL seconds. An entity is in the area Home Assistant gives it, else in its
    device's; disabled and hidden ones are left out, and `aside` says Home Assistant keeps it out of the way (a
    diagnostic or configuration entity). From its registries, which only the websocket lists."""
    now = time.monotonic()
    if _areas["v"] is not None and now - _areas["at"] < AREAS_TTL:
        return _areas["v"]
    reg_areas, reg_devices, reg_entities = _registries()
    of_device = {d.get("id"): d.get("area_id") for d in reg_devices or [] if isinstance(d, dict)}
    out = {str(a["area_id"]): {"id": str(a["area_id"]), "name": str(a.get("name") or a["area_id"]), "entities": {}, "devices": {}}
           for a in reg_areas or [] if isinstance(a, dict) and a.get("area_id")}
    for e in reg_entities or []:
        if not isinstance(e, dict) or e.get("disabled_by") or e.get("hidden_by") or not _ENTITY_RE.match(str(e.get("entity_id") or "")):
            continue
        a = out.get(str(e.get("area_id") or of_device.get(e.get("device_id")) or ""))
        if a:
            a["entities"][e["entity_id"]] = bool(e.get("entity_category"))
            if isinstance(e.get("device_id"), str) and e["device_id"]:
                a["devices"][e["entity_id"]] = e["device_id"]
    got = sorted(out.values(), key=lambda a: a["name"].lower())
    _areas.update(at=now, v=got)
    return got


def _how(entity_id: str, aside: bool, attrs: dict, said: dict) -> str:
    """How a room has an entity (HOWS): the admin's word for it, else by its kind. `attrs`: its state's attributes."""
    if said.get(entity_id) in HOWS:
        return said[entity_id]
    dom = _domain(entity_id)
    cls = str(attrs.get("device_class") or "")
    if aside:   # with its device, and never switched by itself
        told = dom in _ASIDE_KINDS or (dom in ("sensor", "binary_sensor") and (attrs.get("unit_of_measurement") in _ASIDE_UNITS or cls in _ASIDE_CLASSES))
        return "show" if told else "hide"
    if not (dom in _ROOM_KINDS or cls in _ROOM_SENSORS.get(dom, ())):
        return "hide"
    return "tap" if dom in _ROOM_TAPS else "show"


def _in_room(a: dict, edit: bool = False) -> list[tuple[dict, str]]:
    """(the state, how) of what an area has, what is switched before what is only read; with `edit` what is left out too."""
    said = _saved()["rooms"].get(a["id"]) or {}
    out = []
    for st in all_states():
        eid = st.get("entity_id") or ""
        if eid in a["entities"]:
            how = _how(eid, a["entities"][eid], st.get("attributes") or {}, said)
            if edit or how != "hide":
                out.append((st, how))
    name = lambda st: str((st.get("attributes") or {}).get("friendly_name") or st["entity_id"]).lower()  # noqa: E731
    out.sort(key=lambda x: (x[1] == "hide", a["entities"][x[0]["entity_id"]], _KINDS.index(_domain(x[0]["entity_id"])) if _domain(x[0]["entity_id"]) in _KINDS else len(_KINDS), name(x[0])))
    return out


def rooms() -> list[dict]:
    """Home Assistant's areas as rooms for the wall displays, by name: [{id, name, count, on}]. count: how many
    entities the room shows as its own (what is shown with a device is not counted); on: an admin put it on a display,
    so the displays may switch in it."""
    used = _saved()["rooms"]
    return [{"id": a["id"], "name": a["name"], "count": sum(1 for st, _ in _in_room(a) if not a["entities"][st["entity_id"]]), "on": a["id"] in used}
            for a in areas()]


def _area(room_id: str) -> dict:
    a = next((a for a in areas() if a["id"] == room_id), None)
    if not a:
        raise HAError("No such room in Home Assistant", 404)
    return a


def save_room(room_id: str, body: dict) -> dict:
    """An admin puts the room on a display, or changes it. {entities: {entity id: tap | show | hide}}: the admin's own
    word for those, where it differs from what the room does by itself; the rest goes by its kind."""
    a = _area(room_id)
    said = (body if isinstance(body, dict) else {}).get("entities") or {}
    if not isinstance(said, dict) or len(said) > MAX_ROOM_ENTITIES or not all(isinstance(k, str) and _ENTITY_RE.match(k) and v in HOWS for k, v in said.items()):
        raise HAError(f"entities: up to {MAX_ROOM_ENTITIES}, each an id like light.kitchen with tap, show or hide", 400)
    attrs = {s.get("entity_id"): s.get("attributes") or {} for s in all_states()} if said else {}
    kept = {k: v for k, v in said.items() if k in a["entities"] and v != _how(k, a["entities"][k], attrs.get(k) or {}, {})}
    all_ = {**_saved()["rooms"], room_id: kept}
    suite_admin.set_setting(config.APP, "HA_ROOMS", json.dumps([{"id": k, "entities": v} for k, v in all_.items()]))
    reload()
    return {"id": room_id, "name": a["name"], "on": True, "entities": kept}


def delete_room(room_id: str) -> None:
    """The room is on no display any more: nothing is switched in it, and the admin's choices for it are dropped."""
    all_ = _saved()["rooms"]
    if room_id not in all_:
        raise HAError("That room is on no display", 404)
    suite_admin.set_setting(config.APP, "HA_ROOMS", json.dumps([{"id": k, "entities": v} for k, v in all_.items() if k != room_id]))
    reload()


def room(room_id: str, edit: bool = False) -> dict:
    """A room as a wall display shows it: {enabled, id, name, on, live, items: [describe…]}, from the same copy of the
    states as the card. `control` on an item: a tap switches it (only in a room an admin put on a display). `device`
    on an item: its device in Home Assistant, so a display can show a device's things together; `aside`: Home Assistant
    keeps it out of the way (a setting, a reading of the device itself), so it is shown with its device and is no tile
    of its own. edit (the admin's picker): what the room leaves out too, each with `how` (HOWS) and `taps` (a tap could
    switch it)."""
    if not enabled():
        return {"enabled": False}
    a = _area(room_id)
    feed.ensure()
    on = room_id in _saved()["rooms"]
    out = {"enabled": True, "id": a["id"], "name": a["name"], "on": on, "live": feed.live, "items": []}
    try:
        got = _in_room(a, edit)
    except HAError as e:
        return {**out, "error": str(e)}
    for st, how in got:
        d = describe(st, {"control": how == "tap" and (on or edit)})
        if a["devices"].get(d["id"]):
            d["device"] = a["devices"][d["id"]]
        if a["entities"][d["id"]]:
            d["aside"] = True
        if edit:
            d.update(how=how, taps=_domain(d["id"]) in CONTROLS or _domain(d["id"]) in SETS)
        out["items"].append(d)
    return out


def _allowed(entity_id: str) -> dict:
    """The entity as the admin lets it be switched: ticked on the card, or one a tap switches in a room that is on a
    display."""
    c = next((c for c in entities() if c["id"] == entity_id and c["control"]), None)
    if c:
        return c
    used = _saved()["rooms"]
    if used:
        try:
            ars = [a for a in areas() if a["id"] in used and entity_id in a["entities"]]
        except HAError:
            ars = []
        attrs = (next((s for s in all_states() if s.get("entity_id") == entity_id), {}).get("attributes") or {}) if ars else {}
        if any(_how(entity_id, a["entities"][entity_id], attrs, used[a["id"]]) == "tap" for a in ars):
            return {"id": entity_id, "name": "", "control": True}
    raise HAError("The page may not control that entity (Settings › Home Assistant)", 403)


def _service(entity_id: str, c: dict, service: str, data: dict | None = None, expects_change: bool = True) -> dict:
    """Calls `service` (domain.name) on the entity and answers with its state after. Home Assistant answers with the
    states the call changed; a device that reports back later (Zigbee, Z-Wave, a cloud bulb) is not among them yet,
    and reading its state straight away gives the old one, which would make the tile say the opposite of what just
    happened. So: the answer when it names the entity, else a few short reads until the state differs from before (a
    scene or button changes nothing: one read)."""
    dom, svc = service.split(".", 1)
    before = next((s for s in (_cache["items"] or []) if s.get("entity_id") == entity_id), None)
    changed = _call("POST", f"/api/services/{dom}/{svc}", {"entity_id": entity_id, **(data or {})})
    forget()
    st = next((s for s in changed if isinstance(s, dict) and s.get("entity_id") == entity_id), None) if isinstance(changed, list) else None
    for i in range(6 if expects_change and before else 1):
        if st is not None:
            break
        if i:
            time.sleep(0.35)
        try:
            got = _call("GET", f"/api/states/{urllib.parse.quote(entity_id)}")
        except HAError:
            got = None
        if isinstance(got, dict) and (not expects_change or not before or got.get("state") != before.get("state") or got.get("last_updated") != before.get("last_updated")):
            st = got
    if st is None:
        try:
            st = _call("GET", f"/api/states/{urllib.parse.quote(entity_id)}")
        except HAError:
            st = None
    return describe(st, c) if isinstance(st, dict) else {"id": entity_id, "ok": True}


def act(entity_id: str, action: str) -> dict:
    """toggle | on | off on an entity the admin lets the page control; the entity's state right after."""
    if action not in ACTIONS:
        raise HAError("action: toggle, on or off", 400)
    c = _allowed(entity_id)
    services = CONTROLS.get(_domain(entity_id))
    if not services:
        raise HAError("That kind of entity cannot be switched from here", 400)
    service = services[ACTIONS.index(action)]
    if not service:
        raise HAError(f"{_domain(entity_id)}: no '{action}'", 400)
    return _service(entity_id, c, service, expects_change=_domain(entity_id) not in ("scene", "script", "button", "input_button", "automation"))


def _number(body: dict, key: str, low: float, high: float, whole: bool = False) -> float | None:
    """body[key] as a number from low to high, None when it is not said; anything else is refused."""
    if body.get(key) is None:
        return None
    try:
        v = int(body[key]) if whole else float(body[key])
    except (TypeError, ValueError, OverflowError):
        raise HAError(f"{key}: a number", 400)
    if isinstance(body[key], bool) or v != v or not low <= v <= high:
        raise HAError(f"{key}: {low:g} to {high:g}", 400)
    return v


def _option(body: dict, key: str, options: list) -> str | None:
    """body[key] when it is one of the entity's own options, None when it is not said."""
    if body.get(key) is None:
        return None
    if not isinstance(body[key], str) or body[key] not in options:
        raise HAError(f"{key}: one of {', '.join(options) or 'none'}", 400)
    return body[key]


def _flag(body: dict, key: str, can: bool) -> bool | None:
    if body.get(key) is None:
        return None
    if not can or not isinstance(body[key], bool):
        raise HAError(f"{key}: true or false, on an entity that takes it", 400)
    return body[key]


def set_entity(entity_id: str, body: dict) -> dict:
    """What an entity is set to, beyond on and off (the popups, a wall display's panels). Each on an entity the admin
    lets the page control, each checked against what the entity itself offers; its state right after.
      a thermostat: {temperature | low + high, mode, fan, preset, swing, humidity}
      a cover: {action: open | close | stop} or {position: 0-100} or {tilt: 0-100}
      a light: {brightness: 1-100}, {kelvin}, {color: [r, g, b]}, {effect}
      a media player: {action: play | pause | stop | next | previous | on | off}, {volume: 0-100}, {muted}, {source},
        {sound}, {shuffle}, {repeat: off | all | one}
      a fan or an air purifier: {speed: 0-100}, {preset}, {oscillating}, {direction: forward | reverse}
      a humidifier: {humidity}, {mode}
      a vacuum: {action: start | pause | stop | dock | locate | spot}, {fan}
      a select: {option}; a number: {value}; a water heater: {temperature}, {mode}"""
    dom = _domain(entity_id)
    if dom not in SETS:
        raise HAError("Nothing to set on that kind of entity", 400)
    c = _allowed(entity_id)
    st = next((s for s in all_states() if s.get("entity_id") == entity_id), None)
    if not st:
        raise HAError("Not in Home Assistant", 404)
    body = body if isinstance(body, dict) else {}
    d = describe(st, c)
    out = None

    def call(service: str, data: dict | None = None, expects_change: bool = True) -> None:
        nonlocal out
        out = _service(entity_id, c, service, data, expects_change=expects_change)

    if dom == "media_player":
        md = d["media"]
        if body.get("volume") is not None:
            if not md["canVolume"]:
                raise HAError("volume: 0 to 100, on a player that takes one", 400)
            call("media_player.volume_set", {"volume_level": _number(body, "volume", 0, 100, whole=True) / 100}, False)
        if (v := _flag(body, "muted", md["canMute"])) is not None:
            call("media_player.volume_mute", {"is_volume_muted": v}, False)
        if (v := _option(body, "source", md["sources"])) is not None:
            call("media_player.select_source", {"source": v}, False)
        if (v := _option(body, "sound", md["sounds"])) is not None:
            call("media_player.select_sound_mode", {"sound_mode": v}, False)
        if (v := _flag(body, "shuffle", md["canShuffle"])) is not None:
            call("media_player.shuffle_set", {"shuffle": v}, False)
        if (v := _option(body, "repeat", ["off", "all", "one"] if md["canRepeat"] else [])) is not None:
            call("media_player.repeat_set", {"repeat": v}, False)
        if body.get("action") is not None or out is None:
            ways = {"play": ("media_play", md["canPlay"]), "pause": ("media_pause", md["canPause"]), "stop": ("media_stop", md["canStop"]),
                    "next": ("media_next_track", md["canNext"]), "previous": ("media_previous_track", md["canPrevious"]),
                    "on": ("turn_on", md["canOn"]), "off": ("turn_off", md["canOff"])}
            svc, can = ways.get(body.get("action") if isinstance(body.get("action"), str) else "", ("", False))
            if not can:
                raise HAError(f"action: {', '.join(k for k, (_, ok) in ways.items() if ok) or 'none'}, or volume", 400)
            call(f"media_player.{svc}", None, svc not in ("media_next_track", "media_previous_track"))
        return out
    if dom == "light":
        lt = d["light"]
        if body.get("brightness") is not None:
            if not lt["dims"]:
                raise HAError("brightness: 1 to 100, on a light that dims", 400)
            call("light.turn_on", {"brightness_pct": _number(body, "brightness", 1, 100, whole=True)})
        if body.get("kelvin") is not None:
            if not lt["canKelvin"]:
                raise HAError("kelvin: on a light that takes a white", 400)
            call("light.turn_on", {"color_temp_kelvin": _number(body, "kelvin", lt["minKelvin"], lt["maxKelvin"], whole=True)}, False)
        if body.get("color") is not None:
            rgb = body["color"]
            if not lt["canColor"] or not isinstance(rgb, list) or len(rgb) != 3 or not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in rgb):
                raise HAError("color: [red, green, blue], each 0 to 255, on a light that takes a color", 400)
            call("light.turn_on", {"rgb_color": rgb}, False)
        if (v := _option(body, "effect", lt["effects"])) is not None:
            call("light.turn_on", {"effect": v}, False)
        if out is None:
            raise HAError("Nothing to set: brightness, kelvin, color or effect", 400)
        return out
    if dom == "cover":
        cv = d["cover"]
        if body.get("position") is not None:
            if not cv["canPosition"]:
                raise HAError("position: 0 to 100, on a cover that takes one", 400)
            call("cover.set_cover_position", {"position": _number(body, "position", 0, 100, whole=True)})
        if body.get("tilt") is not None:
            if not cv["canTilt"]:
                raise HAError("tilt: 0 to 100, on a cover that tilts", 400)
            call("cover.set_cover_tilt_position", {"tilt_position": _number(body, "tilt", 0, 100, whole=True)}, False)
        if body.get("action") is not None or out is None:
            act_ = body.get("action")
            if act_ not in ("open", "close", "stop") or not cv["can" + act_.capitalize()]:
                raise HAError(f"action: {', '.join(a for a in ('open', 'close', 'stop') if cv['can' + a.capitalize()])}, or position", 400)
            call(f"cover.{act_}_cover", None, act_ != "stop")
        return out
    if dom == "fan":
        fn = d["fan"]
        if body.get("speed") is not None:
            if not fn["canSpeed"]:
                raise HAError("speed: 0 to 100, on a fan that takes one", 400)
            pct = _number(body, "speed", 0, 100, whole=True)
            call("fan.set_percentage", {"percentage": pct}) if pct else call("fan.turn_off")
        if (v := _option(body, "preset", fn["presets"])) is not None:
            call("fan.set_preset_mode", {"preset_mode": v}, False)
        if (v := _flag(body, "oscillating", fn["canOscillate"])) is not None:
            call("fan.oscillate", {"oscillating": v}, False)
        if (v := _option(body, "direction", ["forward", "reverse"] if fn["canDirection"] else [])) is not None:
            call("fan.set_direction", {"direction": v}, False)
        if out is None:
            raise HAError("Nothing to set: speed, preset, oscillating or direction", 400)
        return out
    if dom == "humidifier":
        hm = d["humidifier"]
        if (v := _number(body, "humidity", hm["min"], hm["max"], whole=True)) is not None:
            call("humidifier.set_humidity", {"humidity": v}, False)
        if (v := _option(body, "mode", hm["modes"])) is not None:
            call("humidifier.set_mode", {"mode": v}, False)
        if out is None:
            raise HAError("Nothing to set: humidity or mode", 400)
        return out
    if dom == "vacuum":
        vc = d["vacuum"]
        if (v := _option(body, "fan", vc["fans"])) is not None:
            call("vacuum.set_fan_speed", {"fan_speed": v}, False)
        if body.get("action") is not None or out is None:
            ways = {"start": ("start", vc["canStart"]), "pause": ("pause", vc["canPause"]), "stop": ("stop", vc["canStop"]),
                    "dock": ("return_to_base", vc["canDock"]), "locate": ("locate", vc["canLocate"]), "spot": ("clean_spot", vc["canSpot"])}
            svc, can = ways.get(body.get("action") if isinstance(body.get("action"), str) else "", ("", False))
            if not can:
                raise HAError(f"action: {', '.join(k for k, (_, ok) in ways.items() if ok) or 'none'}, or fan", 400)
            call(f"vacuum.{svc}", None, svc != "locate")
        return out
    if dom in ("select", "input_select"):
        v = _option(body, "option", d["select"]["options"])
        if v is None:
            raise HAError("Nothing to set: option", 400)
        call(f"{dom}.select_option", {"option": v})
        return out
    if dom in ("number", "input_number"):
        v = _number(body, "value", d["number"]["min"], d["number"]["max"])
        if v is None:
            raise HAError("Nothing to set: value", 400)
        call(f"{dom}.set_value", {"value": v})
        return out
    if dom == "water_heater":
        wh = d["heater"]
        if body.get("temperature") is not None:
            if wh["target"] is None:
                raise HAError("temperature: on a heater that takes one", 400)
            call("water_heater.set_temperature", {"temperature": _number(body, "temperature", wh["min"], wh["max"])}, False)
        if (v := _option(body, "mode", wh["modes"])) is not None:
            call("water_heater.set_operation_mode", {"operation_mode": v}, False)
        if out is None:
            raise HAError("Nothing to set: temperature or mode", 400)
        return out
    cl = d["climate"]
    if body.get("mode") is not None:
        if body["mode"] not in cl["modes"]:
            raise HAError(f"mode: one of {', '.join(cl['modes']) or 'none'}", 400)
        call("climate.set_hvac_mode", {"hvac_mode": body["mode"]})
    if body.get("fan") is not None:
        if body["fan"] not in cl["fans"]:
            raise HAError(f"fan: one of {', '.join(cl['fans']) or 'none'}", 400)
        call("climate.set_fan_mode", {"fan_mode": body["fan"]})
    if body.get("preset") is not None:
        if body["preset"] not in cl["presets"]:
            raise HAError(f"preset: one of {', '.join(cl['presets']) or 'none'}", 400)
        call("climate.set_preset_mode", {"preset_mode": body["preset"]})
    if (v := _option(body, "swing", cl["swings"])) is not None:
        call("climate.set_swing_mode", {"swing_mode": v}, False)
    if body.get("humidity") is not None:
        if not cl["canHumidity"]:
            raise HAError("humidity: on a thermostat that takes one", 400)
        call("climate.set_humidity", {"humidity": _number(body, "humidity", cl["minHumidity"], cl["maxHumidity"], whole=True)}, False)
    temps = {}
    for k, hk in (("temperature", "temperature"), ("low", "target_temp_low"), ("high", "target_temp_high")):
        if body.get(k) is not None:
            try:
                v = float(body[k])
            except (TypeError, ValueError):
                raise HAError(f"{k}: a number", 400)
            if not cl["min"] <= v <= cl["max"]:
                raise HAError(f"{k}: between {cl['min']:g} and {cl['max']:g}", 400)
            temps[hk] = v
    if temps:
        if ("target_temp_low" in temps) != ("target_temp_high" in temps):
            raise HAError("low and high together", 400)
        call("climate.set_temperature", temps)
    if out is None:
        raise HAError("Nothing to set: temperature, low + high, mode, fan, preset, swing or humidity", 400)
    return out
