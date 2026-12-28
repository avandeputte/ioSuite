"""Tesserae for ioSuite: the application (what is its own: the Tesserae it runs beside the copy, its routes; the rest
is every app's: iosuite_shared.application).

Who may call a route is declared on the route; iosuite_shared's middleware works out who is asking (the shared session
cookie, the identity a reverse proxy such as Cloudflare Access vouches for, HTTP Basic or a bearer app password),
whether sign-in is required at all, and refuses cross-site writes. The same scheme as every app of the suite.
"""
from fastapi import Request
from fastapi.responses import JSONResponse
from iosuite_shared import application

from iotesserae import api, client, config, feeds, keys, program, suite_app
from iotesserae.runner import RUNNER


def _run():
    """The Tesserae this machine runs, started with the app and closed with it (the setting RUN off: not at all)."""
    return RUNNER.start() if config.RUN else None


app = application.create(
    suite_app,
    description="Tesserae, the e-ink dashboard server, installed, run and updated by the suite: its state, its "
                "sign-in, the suite's calendars as its feeds, and its management API behind the suite's sign-in.",
    prepare=(*suite_app.prepare, keys.declare),
    start=(_run,),
    where=lambda: f"Tesserae {program.current()} " + (f"at {client.elsewhere()}" if client.elsewhere() else f"in {config.HOME}"),
    open_prefixes=("/api/weather/", "/api/widget/"),   # asked by Tesserae's weather widgets: the key in the address is its sign-in
    related=False, routers=(api.router,))


@app.exception_handler(client.Away)
async def away(request: Request, e: client.Away):
    """Tesserae did not answer, or refused: 502, with what to do about it."""
    return JSONResponse({"detail": str(e)}, status_code=502)


@app.exception_handler(feeds.Unavailable)
async def unavailable(request: Request, e: feeds.Unavailable):
    return JSONResponse({"detail": str(e)}, status_code=409)
