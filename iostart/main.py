"""ioStart: the application (what is its own: its tables and jobs, what a device may ask without an account, its
routes and its two pages; the rest is every app's: iosuite_shared.application).

Who may call a route is declared on the route (iostart/access.py); iosuite_shared's middleware works out who is asking
(the shared session cookie, the identity a reverse proxy such as Cloudflare Access vouches for, HTTP Basic or a bearer
app password), whether sign-in is required at all, and refuses cross-site writes. The same scheme as every app of the
suite.
"""
from fastapi import Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from iosuite_shared import application, pages

from iostart import api, auth, bookmarks, config, inbox, keys, mcp, news, suite_app, timers
from iostart.bookmarks import api as bookmarksapi, ext as bookmarkext
from iostart.homeassistant import api as haapi
from iostart.inbox import api as inboxapi
from iostart.news import api as newsapi
from iostart.tesserae import api as tesseraeapi, client as tesserae, config as tesseraeconfig, feeds as tesseraefeeds, keys as tesseraekeys
from iostart.tesserae.runner import RUNNER


def _jobs() -> list:
    """The copy's jobs (Settings › Servers › Jobs): the "timer done" notifications (iostart/timers.py), the feeds
    people follow (iostart/news/__init__.py), the suite's mailbox (iostart/inbox/__init__.py)."""
    return [j for j in (timers.job(), news.job(), inbox.job()) if j]


def _tesserae():
    """The Tesserae this machine runs for the e-ink panels (iostart/tesserae), started with the start page and closed
    with it (the setting TESSERAE off: not at all)."""
    return RUNNER.start() if tesseraeconfig.RUN else None


app = application.create(
    suite_app,
    description="The start page of ioSuite: one place with every io app, and the accounts they share.",
    prepare=(*suite_app.prepare, bookmarks.claim_unowned,  # bookmarks nobody owns become the first admin's
             keys.declare,             # the Home Assistant token and AccuWeather key live with the suite's keys and tokens
             tesseraekeys.declare),    # and so do Tesserae's admin password and its key to the suite
    start=(_tesserae,),
    jobs=_jobs,
    before=auth.mcp_gate(suite_app.mcp_enabled, on_user=mcp.current_user.set, on_request=mcp.remember_sign_in),
    # what a visitor may still fetch when sign-in is required, beside what app.json lists as sync (/dav/: the
    # extension's sync answers 401 with a Basic challenge itself, and the sign-in flow for apps starts before anyone
    # is signed in): the Bookmarks page; a wall display asks for its pairing code before it has a sign-in (approving
    # one takes a signed-in person: its route says so)
    open_paths=("/bookmarks", "/bookmarks.webmanifest"), open_prefixes=("/api/wall/pair",
                                                                         # asked by Tesserae's widgets, which cannot sign
                                                                         # in: the key in the address is what lets them
                                                                         "/api/tesserae/weather/", "/api/tesserae/widget/",
                                                                         # the Samsung EM32DX's launcher fetches the
                                                                         # panel's app there, and cannot sign in either
                                                                         "/em32dx/install/"),
    related=False,
    routers=(api.router,           # the apps and the layout, the weather, the search, the tiles, the timers, the wall display
             haapi.router,         # /api/ha: the Home Assistant card
             bookmarksapi.router,  # /api/bookmarks, /api/groups, /api/links: the bookmarks
             newsapi.router,       # /api/news: the feed reader (the Feeds page) and the headlines card
             inboxapi.router,      # /api/inbox: the suite's inbox by email (the Inbox page)
             tesseraeapi.router,   # /api/tesserae: the Tesserae the suite runs for the e-ink panels (Settings › Tesserae)
             tesseraeapi.panel,    # /em32dx/install: the Samsung EM32DX's app, for the panel to fetch
             bookmarkext.router),  # /dav/ext: the ioStart Bookmarks browser extension (static/extension/)
    page=False)  # two pages (the start page and Bookmarks), served below


@app.exception_handler(tesserae.Away)
async def tesserae_away(request: Request, e: tesserae.Away):
    """Tesserae did not answer, or refused: 502, with what to do about it."""
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(tesseraefeeds.Unavailable)
async def tesserae_unavailable(request: Request, e: tesseraefeeds.Unavailable):
    return JSONResponse({"detail": str(e)}, status_code=409)


def _page(swap: dict[str, str] | None = None) -> HTMLResponse:
    """The page, with a mark on its script and style sheets (pages.stamp): after an update the browser (and
    Cloudflare, which caches .js and .css at the edge) fetches the new ones instead of serving what it kept."""
    html = pages.stamp((config.STATIC_DIR / "index.html").read_text(encoding="utf-8"), config.STATIC_DIR)
    for a, b in (swap or {}).items():
        html = html.replace(a, b)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/", include_in_schema=False)
def index():
    return _page()


@app.get("/bookmarks", include_in_schema=False)
def bookmarks_app():
    """The Bookmarks page as an app of its own: the same page, opening on the bookmarks, with its own name, icon and
    manifest, so "Add to Home Screen" (iPhone, iPad) or "Install" (desktop, Android) makes a Bookmarks icon that opens
    straight on them, without the browser around it."""
    return _page({
        "<title>ioStart</title>": "<title>Bookmarks</title>",
        '<meta name="apple-mobile-web-app-capable" content="yes">':
            '<meta name="apple-mobile-web-app-capable" content="yes">\n<meta name="apple-mobile-web-app-title" content="Bookmarks">',
        'href="static/icons/apple-touch-icon.png"': 'href="static/icons/bookmarks-180.png"',
        'href="static/icons/mark.svg" type="image/svg+xml"': 'href="static/icons/bookmarks.svg" type="image/svg+xml"',
        'href="manifest.webmanifest"': 'href="bookmarks.webmanifest"',
    })


def _manifest(name: str):
    return FileResponse(config.STATIC_DIR / name, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return _manifest("manifest.webmanifest")


@app.get("/bookmarks.webmanifest", include_in_schema=False)
def bookmarks_manifest():
    return _manifest("bookmarks.webmanifest")


app.mount("/static", pages.Static(directory=config.STATIC_DIR), name="static")
