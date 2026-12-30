"""The suite's calendars in Tesserae: ioCalendar's shared calendars as Tesserae's Calendar Feeds, which its calendar
widgets read (the built-in day, week and month, and the catalog's: Month Ahead, say).

A feed is a calendar's address in ioCalendar (GET /api/calendars/<id>/export, the calendar as an .ics file) with a
name and a password: the suite's own reader of ioCalendar (iosuite_shared.links: a service account that may only
read, and sees what a viewer sees: the calendars shared with everyone, nobody's private ones). Tesserae keeps the
feeds, so the list is read from it each time (its Calendar Feeds page, as its admin: iostart/tesserae/client.py), and a
feed is ours when its address is that of one of ioCalendar's calendars.
"""
import html
import logging
import re
import urllib.parse

from iosuite_shared import links

from iostart.tesserae import client, config

log = logging.getLogger("iostart.tesserae.feeds")
PROVIDER = "iocalendar"
PAGE = "/plugins/calendar_core/"
_ROW = re.compile(r'/plugins/calendar_core/feeds/([^/"]+)/colour"')
_URL = re.compile(r'class="cf-url"\s+title="([^"]*)"')
_OURS = re.compile(r"/api/calendars/(\d+)/export$")
LOOPBACK = re.compile(r"https?://(127\.|localhost|\[::1\])")


class Unavailable(Exception):
    """The calendars cannot be listed or offered; str() says why."""


def calendars() -> list:
    """ioCalendar's calendars as the suite's reader sees them: the shared ones."""
    if not links.available(PROVIDER):
        raise Unavailable("ioCalendar is not one of this suite's apps")
    try:
        return [c for c in links.json(config.APP, PROVIDER, "/api/calendars")["items"] if c.get("shared", True)]
    except Exception as e:  # noqa: BLE001  it is away, or answered something else
        raise Unavailable(f"ioCalendar does not answer ({e})") from None


def reach() -> str:
    """Where Tesserae fetches ioCalendar: on this machine when Tesserae runs here, else its address in the network."""
    found = links.addresses(PROVIDER, here=False)
    if client.elsewhere():
        found = [a for a in found if not LOOPBACK.match(a)]
    if not found:
        raise Unavailable("ioCalendar has no address Tesserae can reach (the suite's INTERNAL_URL or PUBLIC_URL)")
    return found[0]


def in_tesserae() -> list:
    """Tesserae's feeds, as its page lists them: [{id, url}] (url None for one that is not an address)."""
    page = client.page(PAGE)
    rows = list(_ROW.finditer(page))
    out = []
    for i, m in enumerate(rows):
        part = page[m.end():rows[i + 1].start() if i + 1 < len(rows) else len(page)]
        u = _URL.search(part)
        out.append({"id": html.unescape(m.group(1)), "url": html.unescape(u.group(1)) if u else None})
    if not rows and "calendar_core/feeds" not in page:
        raise client.Away("Tesserae's Calendar Feeds page is not the one this version of the suite knows")
    return out


def _ours(feed: dict):
    """The id of the calendar a feed of ours is for; None for somebody else's feed."""
    u = feed.get("url") or ""
    m = _OURS.search(urllib.parse.urlsplit(u).path)
    if not m:
        return None
    base = u[:u.index("/api/calendars/")].rstrip("/")
    return int(m.group(1)) if base in [a.rstrip("/") for a in links.addresses(PROVIDER, here=False)] else None


def state() -> dict:
    """What the page shows: each shared calendar and the feed it has in Tesserae (None: none yet)."""
    try:
        cals = calendars()
        have = {_ours(f): f["id"] for f in in_tesserae()}
    except (Unavailable, client.Away) as e:
        return {"calendars": [], "error": str(e)}
    return {"error": "", "calendars": [{"id": c["id"], "name": c["name"], "color": c.get("color") or "", "kind": c.get("kind") or "events",
                                       "feed": have.get(c["id"])} for c in cals]}


def add(cid: int) -> dict:
    """The calendar as a feed of Tesserae (nothing when it has one)."""
    cal = next((c for c in calendars() if c["id"] == int(cid)), None)
    if cal is None:
        raise Unavailable("No such shared calendar")
    if any(_ours(f) == cal["id"] for f in in_tesserae()):
        return state()
    name, password = links.password(config.APP, PROVIDER)
    color = cal.get("color") or ""
    client.send(PAGE + "feeds", {"name": cal["name"], "url": f"{reach()}/api/calendars/{cal['id']}/export",
                                 "colour": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#3d5a80",
                                 "auth_mode": "basic", "username": name, "password": password})
    log.info("the calendar %s is a feed of Tesserae", cal["name"])
    return state()


def remove(cid: int) -> dict:
    for f in in_tesserae():
        if _ours(f) == int(cid):
            client.send(f"{PAGE}feeds/{urllib.parse.quote(f['id'], safe='')}/delete", {})
    return state()


def add_all() -> dict:
    have = {_ours(f) for f in in_tesserae()}
    for c in calendars():
        if c["id"] not in have:
            add(c["id"])
    return state()
