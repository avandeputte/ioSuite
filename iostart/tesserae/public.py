"""Tesserae's address for people: the name it has behind a reverse proxy (the setting OWN_ADDRESS, such as
https://dash.example.com), when people do not open it at this machine's address and its port. The app's page links
there, and the Tesserae this machine runs is told it as its own "Public URL" (Settings › Server there), so it builds
its links with that name and takes forms from pages opened at it. A running Tesserae keeps its settings in memory and
writes them over the file, so the file is changed before it starts, and a Tesserae that runs is started again when
the address here is changed (runner.py)."""
import json
import logging

from iostart.tesserae import client, config

log = logging.getLogger("iostart.tesserae.public")


def address() -> str:
    """The address people open Tesserae at, when an admin gave one ('' otherwise)."""
    a = (config.live("TESSERAE_OWN_ADDRESS") or "").strip().rstrip("/")
    return a if a.startswith(("http://", "https://")) else ""


def _file():
    return config.HOME / "data" / "core" / "settings.json"


def _mark():
    return config.HOME / "public-address"


def due() -> bool:
    """Whether the Tesserae this machine runs was started with another address than the one given here now."""
    if client.elsewhere():
        return False
    return address() != (_mark().read_text().strip() if _mark().is_file() else "")


def point() -> str:
    """Before the Tesserae this machine runs starts: its "Public URL" is the address an admin gave here. Without one
    here, the one this wrote before is taken out again, and one typed in Tesserae itself is left alone. Returns the
    address now in its settings."""
    if client.elsewhere():
        return ""
    want, wrote = address(), (_mark().read_text().strip() if _mark().is_file() else "")
    try:
        data = json.loads(_file().read_text(encoding="utf-8")) if _file().is_file() else {}
        if not isinstance(data, dict):
            raise ValueError("its settings are not as expected")
        app = data.get("app") if isinstance(data.get("app"), dict) else {}
        has = str(app.get("public_url") or "")
        if want and has != want:
            app["public_url"] = want
        elif not want and wrote and has == wrote:
            app.pop("public_url", None)
        else:
            return has
        data["app"] = app
        _file().parent.mkdir(parents=True, exist_ok=True)
        tmp = _file().with_suffix(".json.new")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(_file())
        log.info("Tesserae's public address is %s", want or "its own again")
        return want
    except (OSError, ValueError) as e:
        log.warning("Tesserae's public address could not be set in its settings: %s", e)
        return ""
    finally:
        try:   # what it was started with, right or not: due() asks for one more start only when the setting changes
            _mark().parent.mkdir(parents=True, exist_ok=True)
            _mark().write_text(want)
        except OSError:
            pass
