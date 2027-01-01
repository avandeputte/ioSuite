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
so it is only taken when the package it describes is the one kept here."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from iostart.tesserae import config

PACKAGE, DESCRIPTION = "TessEM32dx.wgt", "sssp_config.xml"
TYPES = {PACKAGE: "application/widget", DESCRIPTION: "application/xml"}
WIDGET = "TessEM32dx"   # the package's id: the launcher fetches <widgetname>.wgt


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


def keep(name: str, raw: bytes) -> dict:
    """Keep one of the two files, whole or not at all (written beside and then moved into place). Returns state()."""
    if name not in TYPES:
        raise Refused(f"Only {PACKAGE} and {DESCRIPTION} are kept here")
    if name == PACKAGE:
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            raise Refused("That is not a .wgt package") from None
        if "config.xml" not in names:
            raise Refused("That is not a Tizen app: it has no config.xml")
        if not {"author-signature.xml", "signature1.xml"} <= names:
            raise Refused("That package is not signed: the panel would refuse it")
    else:
        d = _described(raw.decode("utf-8", errors="replace"))
        if not d["version"] or d["size"] < 0 or d["widget"] != WIDGET:
            raise Refused(f"That is not the sssp_config.xml of {PACKAGE}")
        package = folder() / PACKAGE
        if not package.is_file() or package.stat().st_size != d["size"]:
            raise Refused(f"Send {PACKAGE} first: the one kept here is not the {d['size']} bytes this file describes", 409)
    folder().mkdir(parents=True, exist_ok=True)
    new = folder() / (name + ".new")
    new.write_bytes(raw)
    new.replace(folder() / name)
    return state()
