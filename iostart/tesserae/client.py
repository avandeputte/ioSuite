"""Talking to Tesserae: the one this machine runs (at 127.0.0.1, which Tesserae trusts) or one that runs elsewhere
(the setting ADDRESS, with a token from its Agent page).

Two ways in, as Tesserae has them:

    ask("GET", "/devices")                        its management API (/api/mcp): JSON, by the token, or none from this machine
    page("/plugins/calendar_core/")               its own pages, signed in as its admin: what the API does not reach
    send("/plugins/calendar_core/feeds", {...})   a form of those pages

The admin's sign-in is the password the suite made when it first started Tesserae (set_up; kept with the suite's keys
and tokens), or, for a Tesserae the suite did not set up, the one typed under Settings › Keys. No proxy of the
environment is used: Tesserae is on this machine or this network.
"""
import http.cookiejar
import json
import logging
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request

from iostart.tesserae import config, keys

log = logging.getLogger("iostart.tesserae.client")
TIMEOUT = 20
_lock = threading.Lock()
_jar = http.cookiejar.CookieJar()
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(_jar))
_plain = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Away(Exception):
    """Tesserae did not answer, or refused; str() is what to tell the person."""


def elsewhere() -> str:
    """The address of a Tesserae that runs elsewhere ('' when this machine runs it)."""
    a = (config.live("TESSERAE_ADDRESS") or "").strip().rstrip("/")
    return a if a.startswith(("http://", "https://")) else ""


def base() -> str:
    return elsewhere() or f"http://127.0.0.1:{config.PORT_OF_TESSERAE}"


def up(timeout: float = 3) -> bool:
    try:
        with _plain.open(base() + "/healthz", timeout=timeout) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def ask(method: str, path: str, body=None, raw: bytes = None, timeout: float = TIMEOUT):
    """One call of Tesserae's management API; the JSON it answers (bytes for a picture)."""
    headers = {"Accept": "application/json", "User-Agent": "ioSuite"}
    token = keys.get(keys.TOKEN) if elsewhere() else ""
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = raw
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    elif raw is not None:
        headers["Content-Type"] = "application/gzip"
    req = urllib.request.Request(base() + "/api/mcp" + path, data=data, method=method, headers=headers)
    try:
        with _plain.open(req, timeout=timeout) as r:
            got = r.read()
            return json.loads(got) if "json" in (r.headers.get("Content-Type") or "") else got
    except urllib.error.HTTPError as e:
        said = e.read()[:400].decode("utf-8", "replace")
        try:
            said = json.loads(said).get("error") or said
        except ValueError:
            pass
        if e.code == 401:
            raise Away("Tesserae refused the token (Settings › Keys: a token from its Agent page)") from None
        raise Away(f"Tesserae answered {e.code}: {said}") from None
    except (OSError, ValueError) as e:
        raise Away(f"Tesserae does not answer at {base()} ({getattr(e, 'reason', e)})") from None


# ---- its own pages, as its admin

def _open(path: str, form: dict = None, timeout: float = TIMEOUT):
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    # Tesserae takes a form only from its own pages (it reads where the request says it came from)
    headers = {"User-Agent": "ioSuite", "Origin": base(), "Referer": base() + "/"}
    try:
        return _opener.open(urllib.request.Request(base() + path, data=data, headers=headers), timeout=timeout)
    except urllib.error.HTTPError as e:
        raise Away(f"Tesserae answered {e.code} at {path}") from None
    except (OSError, ValueError) as e:
        raise Away(f"Tesserae does not answer at {base()} ({getattr(e, 'reason', e)})") from None


def _at(r) -> str:
    return urllib.parse.urlsplit(r.geturl()).path


def set_up() -> bool:
    """A Tesserae nobody has set up yet gets its admin password from the suite, kept with the suite's keys and
    tokens. True when this made it; False when it has one already."""
    with _lock:
        with _open("/login") as r:
            if _at(r) != "/setup":
                return False
        pw = secrets.token_urlsafe(18)
        with _open("/setup", {"password": pw, "password_confirm": pw}) as r:
            if _at(r) in ("/setup", "/login"):
                raise Away("Tesserae did not take a first password (from another network it asks for the setup token of its log: set it up on its own page, then type its password under Settings › Keys)")
        keys.put(keys.PASSWORD, pw)
        log.info("Tesserae had no admin password: made one, kept with the suite's keys and tokens")
        return True


def _sign_in() -> None:
    pw = keys.get(keys.PASSWORD)
    if not pw:
        raise Away("Tesserae's admin password is not known to the suite (Settings › Keys)")
    _jar.clear()
    with _open("/login", {"password": pw}) as r:
        if _at(r) in ("/login", "/setup"):
            raise Away("Tesserae did not take its admin password (it was changed there: type the new one under Settings › Keys)")


def page(path: str, form: dict = None) -> str:
    """One of Tesserae's own pages (a form sent to it, with `form`), signed in as its admin; the page it answers."""
    with _lock:
        for attempt in (0, 1):
            with _open(path, form) as r:
                if _at(r) not in ("/login", "/setup"):
                    return r.read().decode("utf-8", "replace")
            if attempt:
                break
            _sign_in()
    raise Away("Tesserae asks to sign in again and again")


def send(path: str, form: dict) -> str:
    return page(path, form)


def signed_in() -> str:
    """'' when the suite can sign in as Tesserae's admin, else why not."""
    try:
        page("/settings")
        return ""
    except Away as e:
        return str(e)


def forget() -> None:
    _jar.clear()
