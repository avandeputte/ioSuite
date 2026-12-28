"""The suite's own widgets in the Tesserae it runs (tesserae_widgets/): put in through Tesserae's management API when
it has none or another version of them, each with the address it asks the suite at.

A widget's server part runs inside Tesserae and cannot sign in to the suite, so it asks this app at an address with
the suite's key in it (iotesserae/weather.py: key; the routes are /api/widget/<key>/...). That address travels with
the widget as its link.json, written into what is installed; when it changes (a new key, another port) the widget is
installed again.
"""
import hashlib
import io
import json
import logging
import tarfile
from pathlib import Path

from iotesserae import client, config, weather

log = logging.getLogger("iotesserae.widgets")
WIDGETS = Path(__file__).resolve().parent / "tesserae_widgets"
NAMES = ("iosuite_month", "iosuite_photos", "iosuite_weather")


def link() -> dict | None:
    """Where the widgets ask: {url: .../api/widget/<key>}; None when this copy has no address to give."""
    a = weather.address()
    return {"url": a[:a.rindex("/api/weather/")] + f"/api/widget/{weather.key()}"} if a else None


def archive(name: str, link_to: dict) -> bytes:
    """The widget as Tesserae takes it: a .tar.gz of its folder, with its link.json."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for f in sorted((WIDGETS / name).rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                tar.add(f, arcname=f"{name}/{f.relative_to(WIDGETS / name).as_posix()}")
        body = json.dumps(link_to).encode()
        info = tarfile.TarInfo(f"{name}/link.json")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


def version(name: str) -> str:
    return json.loads((WIDGETS / name / "plugin.json").read_text())["version"]


def _mark(name: str) -> Path:
    return config.HOME / f"widget-{name}"


def install() -> list:
    """Put the widgets into Tesserae where it has none, another version, or one that asks at another address.
    Returns the ones installed. client.Away when Tesserae does not take them."""
    to = link()
    if not to:
        return []
    have = {w.get("id"): w.get("version") for w in client.ask("GET", "/widgets?origin=authored").get("widgets") or []}
    done = []
    for name in NAMES:
        want = version(name) + " " + hashlib.sha256(to["url"].encode()).hexdigest()[:16]
        mark = _mark(name)
        if have.get(name) == version(name) and mark.is_file() and mark.read_text().strip() == want:
            continue
        client.ask("POST", f"/widgets/install?id={name}", raw=archive(name, to), timeout=120)
        mark.write_text(want + "\n")
        done.append(name)
        log.info("widgets: %s %s is in Tesserae", name, version(name))
    return done
