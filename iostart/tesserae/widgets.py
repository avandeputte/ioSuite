"""The suite's own widgets in the Tesserae it runs (widgets_src/): put in through Tesserae's management API when
it has none or another version of them, each with the address it asks the suite at.

A widget's server part runs inside Tesserae and cannot sign in to the suite, so it asks this app at an address with
the suite's key in it (iostart/tesserae/weather.py: key; the routes are /api/tesserae/widget/<key>/...). That address travels with
the widget as its link.json, written into what is installed; when it changes (a new key, another port) the widget is
installed again.
"""
import hashlib
import io
import json
import logging
import tarfile
from pathlib import Path

from iostart.tesserae import category, client, config, weather

log = logging.getLogger("iostart.tesserae.widgets")
WIDGETS = Path(__file__).resolve().parent / "widgets_src"
NAMES = ("iosuite_month", "iosuite_photos", "iosuite_weather", "iosuite_tasks", "iosuite_agenda", "iosuite_bills", "iosuite_dates",
         "iosuite_headlines", "iosuite_hourly", "iosuite_daily", "iosuite_onthisday")
KIT = WIDGETS / "_kit"   # what the smaller widgets share: put into each one that has no server.py of its own


def link() -> dict | None:
    """Where the widgets ask: {url: .../api/tesserae/widget/<key>}; None when this copy has no address to give."""
    a = weather.address()
    return {"url": a[:a.rindex("/api/tesserae/weather/")] + f"/api/tesserae/widget/{weather.key()}"} if a else None


def files(name: str) -> dict:
    """{path in the widget: the file}: its own folder, and for a widget without a server.py of its own the kit's
    (server.py beside the manifest; the page script's kit.js and the face under static/, which is what Tesserae
    serves of a widget besides client.js)."""
    own = {f.relative_to(WIDGETS / name).as_posix(): f for f in sorted((WIDGETS / name).rglob("*")) if f.is_file() and "__pycache__" not in f.parts}
    if "server.py" not in own:
        own["server.py"] = KIT / "server.py"
        own["static/kit.js"] = KIT / "kit.js"
        for f in sorted((KIT / "static").rglob("*")):
            if f.is_file():
                own["static/" + f.relative_to(KIT / "static").as_posix()] = f
    return own


def manifest(name: str) -> bytes:
    """The widget's plugin.json as installed: under the suite's own heading in the picker where Tesserae has it
    (category.py), else under the subject of Tesserae's that the file names."""
    m = json.loads((WIDGETS / name / "plugin.json").read_text(encoding="utf-8"))
    if category.on():
        m["category"] = category.ID
    return (json.dumps(m, indent=2, ensure_ascii=False) + "\n").encode()


def archive(name: str, link_to: dict) -> bytes:
    """The widget as Tesserae takes it: a .tar.gz of its files, with its link.json."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path, f in sorted(files(name).items()):
            if path != "plugin.json":
                tar.add(f, arcname=f"{name}/{path}")
        for path, body in (("plugin.json", manifest(name)), ("link.json", json.dumps(link_to).encode())):
            info = tarfile.TarInfo(f"{name}/{path}")
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return out.getvalue()


def stamp(name: str) -> str:
    """What changes when any file of the widget does (the kit's too, which no widget's version says)."""
    h = hashlib.sha256()
    for path, f in sorted(files(name).items()):
        h.update(path.encode() + b"\0" + (manifest(name) if path == "plugin.json" else f.read_bytes()) + b"\0")
    return h.hexdigest()[:16]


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
        want = version(name) + " " + hashlib.sha256(to["url"].encode()).hexdigest()[:16] + " " + stamp(name)
        mark = _mark(name)
        if have.get(name) == version(name) and mark.is_file() and mark.read_text().strip() == want:
            continue
        client.ask("POST", f"/widgets/install?id={name}", raw=archive(name, to), timeout=120)
        mark.write_text(want + "\n")
        done.append(name)
        log.info("widgets: %s %s is in Tesserae", name, version(name))
    return done
