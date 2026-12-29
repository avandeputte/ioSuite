"""What the Tesserae part keeps with the suite's keys and tokens (iosuite_shared.credentials), so Settings › Keys lists them
with every other app's."""
import logging

from iosuite_shared import credentials

from iostart.tesserae import config

log = logging.getLogger("iostart.tesserae.keys")
PASSWORD, TOKEN, WEATHER = "tesserae_password", "tesserae_token", "tesserae_key"
KEYS = [
    {"name": PASSWORD, "label": "Tesserae's admin password",
     "hint": "made by the suite for the Tesserae it runs; typed here for one that runs elsewhere (its sign-in page)"},
    {"name": TOKEN, "label": "Tesserae token",
     "hint": "for a Tesserae that runs elsewhere: a token from its Agent page. The one this machine runs needs none"},
    {"name": WEATHER, "label": "Tesserae's key to the suite",
     "hint": "made by the suite: part of the address the Tesserae it runs asks the suite's weather and calendars at"},
]


def declare() -> None:
    """At start: say which keys the Tesserae part keeps."""
    try:
        credentials.declare(config.APP, KEYS)
    except Exception as e:  # noqa: BLE001 - the shared database is away: tried again next start
        log.warning("keys and tokens: %s", e)


def get(name: str) -> str:
    return credentials.get(config.APP, name)


def put(name: str, value: str, by: str = "automatic") -> None:
    credentials.put(config.APP, name, value, by=by)
