"""Carry the Tesserae of the app ioTesserae over to the start page.

At first an app of its own, ioTesserae, installed and ran Tesserae (the server of the e-ink panels). The start page
does that now (iostart/tesserae; Settings › Tesserae), and keeps Tesserae's things in a folder of its own data folder,
its three secrets among its own keys and its settings among its own settings.

A fresh install needs nothing. On an install where ioTesserae ran, this carries over what it had, so the Tesserae the
start page runs is the same one: its dashboards, its paired screens and its admin password.

  - Tesserae's folder (its program, its browser, its data): <data>/iotesserae becomes <data>/iostart/tesserae. A
    folder the newer start page already made there (a Tesserae with nothing in it yet) is set aside beside it, not
    deleted.
  - Its admin password, its token and its key to the suite, kept with the suite's keys and tokens: from ioTesserae's
    to the start page's. They belong to the folder, so they replace what the start page made since.
  - ioTesserae's settings that were changed (Tesserae's own address, one that runs elsewhere, its port, a Chromium,
    the two switches), under the names the start page has for them.
  - ioTesserae leaves the suite's list of apps, so its tile and its place in the app switchers go.

It is not part of the program: nothing in the suite runs it. Stop the suite first (Tesserae stops with it), and start
it again after:

    cd /opt/iosuite
    systemctl stop iosuite
    .venv/bin/python tools/tesserae_into_start.py            # say what would be carried over
    .venv/bin/python tools/tesserae_into_start.py --write     # do it
    systemctl start iosuite

Running it twice does no harm: the second run finds nothing left to carry.
"""
import argparse
import sys
import time
from pathlib import Path

OLD, NEW = "iotesserae", "iostart"
KEYS = {"admin_password": "tesserae_password", "token": "tesserae_token", "weather_key": "tesserae_key"}
SETTINGS = {"RUN": "TESSERAE", "ADDRESS": "TESSERAE_ADDRESS", "OWN_ADDRESS": "TESSERAE_OWN_ADDRESS",
            "WEATHER": "TESSERAE_WEATHER", "TESSERAE_PORT": "TESSERAE_PORT", "CHROMIUM": "TESSERAE_CHROMIUM"}


def running(home: Path) -> int | None:
    """The process id of a Tesserae that still runs from this folder (its pid file), else nothing."""
    try:
        pid = int((home / "pid").read_text().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return pid if b"app.main" in f.read() else None
    except (OSError, ValueError):
        return None


def folders(config, db) -> tuple[Path, Path]:
    """Where ioTesserae kept Tesserae, and where the start page keeps it."""
    def data_of(app: str) -> Path:
        return Path(db.settings_of(app).get("DATA_DIR") or config.DATA_DIR / app).expanduser().resolve()
    return data_of(OLD), data_of(NEW) / "tesserae"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true", help="carry it over (without it, only say what would be)")
    a = ap.parse_args(argv)

    from iosuite_shared import config, credentials, db, suite
    config.load_file()
    db.init()
    old, new = folders(config, db)
    todo = 0
    say = (lambda s: print(("" if a.write else "would: ") + s))

    for home in (old, new):
        pid = running(home)
        if pid:
            print(f"Tesserae still runs from {home} (process {pid}). Stop the suite first (systemctl stop iosuite), then run this again.", file=sys.stderr)
            return 1

    carried_folder = False
    if old.is_dir() and any(old.iterdir()):
        todo += 1
        aside = None
        if new.exists():
            aside = new.with_name(f"tesserae.set-aside-{time.strftime('%Y%m%d-%H%M%S')}")
            say(f"set aside {new} as {aside.name} (the Tesserae the start page began since: delete it when all is well)")
        say(f"move {old} to {new}")
        if a.write:
            new.parent.mkdir(parents=True, exist_ok=True)
            if aside:
                new.rename(aside)
            old.rename(new)
        carried_folder = True
    else:
        print(f"{old}: nothing there to carry over.")

    for was, now in KEYS.items():
        v = credentials.get(OLD, was)
        if not v:
            continue
        have = credentials.get(NEW, now)
        if have == v:
            continue
        if have and not carried_folder:
            print(f"{now}: the start page has one of its own and no folder was carried: left alone.")
            continue
        todo += 1
        say(f"keep ioTesserae's {was} as the start page's {now}" + (" (in the place of the one made since)" if have else ""))
        if a.write:
            credentials.declare(NEW, [{"name": now, "label": now}])   # its row; the start page names it properly as it starts
            credentials.put(NEW, now, v, by="tools/tesserae_into_start.py")

    stored, mine = db.settings_of(OLD), db.settings_of(NEW)
    for was, now in SETTINGS.items():
        if was not in stored or mine.get(now) == stored[was]:
            continue
        if now in mine:
            print(f"{now}: the start page has it set already ({mine[now]!r}): left alone (ioTesserae had {stored[was]!r}).")
            continue
        todo += 1
        say(f"set the start page's {now} to {stored[was]!r} (ioTesserae's {was})")
        if a.write:
            db.set_setting(now, stored[was], NEW)

    if any(x["app"] == OLD for x in suite.apps()):
        todo += 1
        say("take ioTesserae out of the suite's list of apps")
        if a.write:
            suite.forget(OLD)

    if not todo:
        print("Nothing to carry over.")
    elif not a.write:
        print("\nRun it again with --write to do it.")
    else:
        print("\nDone. Start the suite again: Tesserae is under the start page's Settings › Tesserae.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
