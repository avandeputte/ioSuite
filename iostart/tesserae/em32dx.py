"""The Samsung EM32DX's app, kept here for the panel to fetch. The EM32DX (Samsung's 32 inch colour e-paper sign) runs
the Tesserae client tesserae.em32dx (https://github.com/partridgeworks/tesserae.em32dx), a signed Tizen app. The
panel's own launcher installs and updates it from one address ("Custom app URL" in Samsung's E-Paper app): at every
wake it fetches <address>/sssp_config.xml, which names the version and the size, and then <address>/TessEM32dx.wgt
when that version is newer than the one it has.

The suite is that address: the two files are kept in the start page's data folder (so a suite update keeps them),
given to anyone who asks at /em32dx/install/ (the panel cannot sign in, and the package is signed for one panel), and
replaced by an admin with an app password (PUT /api/tesserae/em32dx/<file>: api.py). The launcher wants a
Content-Length and no chunked answer, which a file answered whole has.

The package goes first and the description after it: the description is what tells the panel there is something new,
so it is only taken when the package it describes is the one kept here. From the page (Settings › Tesserae) the package
is sent alone, and its description is written here from the package itself (publish)."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from iostart.tesserae import config

PACKAGE, DESCRIPTION = "TessEM32dx.wgt", "sssp_config.xml"
TYPES = {PACKAGE: "application/widget", DESCRIPTION: "application/xml"}
WIDGET = "TessEM32dx"   # the package's id: the launcher fetches <widgetname>.wgt
KIND = "samsung_em32dx"   # what Tesserae calls the panel among its screens


class Refused(ValueError):
    """What was sent is not one of the two files, or the two would not fit together. `status`: 400, or 409 when the
    other file has to come first."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def folder() -> Path:
    return config.HOME / "em32dx"


def _described(xml: str) -> dict:
    """{version, size, widget} of an sssp_config.xml. It is a handful of plain fields, so they are read as text."""
    def field(name: str) -> str:
        m = re.search(rf"<{name}>\s*([^<]*?)\s*</{name}>", xml)
        return m.group(1) if m else ""
    size = field("size")
    return {"version": field("ver"), "size": int(size) if size.isdigit() else -1, "widget": field("widgetname")}


def state() -> dict:
    """What the panel finds here: {published, version, size, at, path}. `published` is false until both files are
    there and fit together."""
    package, description = folder() / PACKAGE, folder() / DESCRIPTION
    out = {"published": False, "version": "", "size": package.stat().st_size if package.is_file() else 0, "at": None,
           "path": "/em32dx/install"}
    if description.is_file() and package.is_file():
        d = _described(description.read_text(encoding="utf-8", errors="replace"))
        out.update(published=d["size"] == out["size"], version=d["version"], at=int(description.stat().st_mtime))
    return out


def file(name: str) -> Path | None:
    """The file the panel asked for, or None: nothing is given out until what is kept fits together."""
    return folder() / name if name in TYPES and state()["published"] else None


def _checked(raw: bytes) -> str:
    """A package as the panel would take it; the text of its config.xml."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = set(z.namelist())
            about = z.read("config.xml").decode("utf-8", errors="replace") if "config.xml" in names else None
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):   # not a zip, or one that cannot be read
        raise Refused("That is not a .wgt package") from None
    if about is None:
        raise Refused("That is not a Tizen app: it has no config.xml")
    if not {"author-signature.xml", "signature1.xml"} <= names:
        raise Refused("That package is not signed: the panel would refuse it")
    return about


def _put(name: str, raw: bytes) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    new = folder() / (name + ".new")
    new.write_bytes(raw)
    new.replace(folder() / name)


def keep(name: str, raw: bytes) -> dict:
    """Keep one of the two files, whole or not at all (written beside and then moved into place). Returns state()."""
    if name not in TYPES:
        raise Refused(f"Only {PACKAGE} and {DESCRIPTION} are kept here")
    if name == PACKAGE:
        _checked(raw)
    else:
        d = _described(raw.decode("utf-8", errors="replace"))
        if not d["version"] or d["size"] < 0 or d["widget"] != WIDGET:
            raise Refused(f"That is not the sssp_config.xml of {PACKAGE}")
        package = folder() / PACKAGE
        if not package.is_file() or package.stat().st_size != d["size"]:
            raise Refused(f"Send {PACKAGE} first: the one kept here is not the {d['size']} bytes this file describes", 409)
    _put(name, raw)
    return state()


def publish(raw: bytes) -> dict:
    """Keep a package sent alone, and tell the panel of it: its description is written from the package's own
    config.xml (the version) and its size, as the app's tools/package.sh writes it. Returns state()."""
    about = _checked(raw)
    version = re.search(r"<widget\b[^>]*?\sversion=\"([^\"]*)\"", about, re.S)
    package = re.search(r"<tizen:application\b[^>]*?\spackage=\"([^\"]*)\"", about, re.S)
    if not package or package.group(1) != WIDGET:
        raise Refused(f"That package is another app: the panel's is {WIDGET}")
    if not version or not re.fullmatch(r"\d+(\.\d+){1,2}", version.group(1)):
        raise Refused("That package does not say its version (config.xml: version=\"1.2.3\")")
    _put(PACKAGE, raw)   # the description still names the size of the one before: nothing is given out in between
    _put(DESCRIPTION, ('<?xml version="1.0" encoding="UTF-8"?>\n<widget>\n'
                       f"  <ver>{version.group(1)}</ver>\n  <size>{len(raw)}</size>\n  <widgetname>{WIDGET}</widgetname>\n"
                       "  <webtype>tizen</webtype>\n</widget>\n").encode())
    return state()
