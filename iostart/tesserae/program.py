"""Tesserae's program on this machine: put in place by the suite, in the app's data folder.

    <data>/program-<version>/src     the source as released (github.com/dmellok/tesserae, the tag v<version>)
    <data>/program-<version>/venv    a Python environment of its own: its packages and the suite's never meet
    <data>/program-<version>/ready   written last: a folder without it was cut short, and is made again
    <data>/browsers                  the Chromium it draws with (Playwright's download), unless the settings name one
    <data>/data                      what Tesserae keeps: its settings, dashboards, widgets, screens
    <data>/home                      its home folder (the account the suite runs as has none)

    <data>/version                   the release an admin moved to from the app's page, when there was one

The version is the suite's choice at first (config.VERSION): the one its calls and its widgets were run against. An
admin moves to Tesserae's newest release from the app's page (latest() finds it, the runner installs it and writes
<data>/version); the newer of that and the suite's own is the one that runs (current()). A new version is put beside
the old one, which is removed once the new one is whole; what Tesserae keeps is not touched. Nothing here runs as root: the system libraries Chromium needs are the app's `system`
packages (app.json), which the suite's installer and update.sh install.
"""
import ctypes
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from iostart.tesserae import config

log = logging.getLogger("iostart.tesserae.program")
STEP_S = 1800   # the longest one step may take (the packages on a small machine, the browser on a slow line)


try:  # found now, not in the new process: nothing is loaded between the fork and the program's start
    _LIBC = ctypes.CDLL("libc.so.6")
except OSError:  # not Linux
    _LIBC = None


def ends_with_the_copy():
    """In a new process, before its program starts: the system ends it when the copy goes without stopping it
    (Linux), so neither Tesserae nor a step of putting it in place outlives the copy that started it."""
    if _LIBC is not None:
        _LIBC.prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


class Failed(Exception):
    """A step did not finish; str() says which, with what it said last."""


VERSION = re.compile(r"\d{1,4}\.\d{1,5}\.\d{1,5}")
ASK_S = 6 * 3600     # how long what GitHub said of the newest release is kept
_latest = {"at": 0.0, "version": None, "url": ""}
_asking = threading.Lock()


def _parts(version: str) -> tuple:
    return tuple(int(x) for x in version.split("."))


def newer(a: str, b: str) -> bool:
    """Whether release a is newer than release b."""
    return _parts(a) > _parts(b)


def current() -> str:
    """The version this machine runs: the one an admin moved to, unless the suite's own is newer."""
    try:
        chosen = (config.HOME / "version").read_text().strip()
    except OSError:
        return config.VERSION
    return chosen if VERSION.fullmatch(chosen) and newer(chosen, config.VERSION) else config.VERSION


def choose(version: str) -> None:
    (config.HOME / "version").write_text(version + "\n")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _newest() -> str:
    """The newest release's version: where GitHub's /releases/latest leads (a page address, not its API, which
    allows a server few calls an hour)."""
    req = urllib.request.Request(config.RELEASES + "/latest", headers={"User-Agent": "ioSuite"}, method="HEAD")
    try:
        with urllib.request.build_opener(_Stay).open(req, timeout=10) as r:
            to = r.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        to = e.headers.get("Location") or ""
    return to.rsplit("/tag/v", 1)[-1] if "/tag/v" in to else ""


def latest(again: bool = False) -> dict:
    """{version, url} of Tesserae's newest release (asked every few hours; `again`: now). version is None when
    GitHub did not say."""
    with _asking:
        if again or time.time() - _latest["at"] > ASK_S:
            _latest["at"] = time.time()
            try:
                tag = _newest()
                if VERSION.fullmatch(tag):
                    _latest.update(version=tag, url=f"{config.RELEASES}/tag/v{tag}")
                else:
                    log.info("Tesserae's newest release could not be read")
            except OSError as e:
                log.info("Tesserae's newest release could not be asked: %s", e)
        return {"version": _latest["version"], "url": _latest["url"]}


def folder(version: str = None) -> Path:
    return config.HOME / f"program-{version or current()}"


def python(version: str = None) -> Path:
    return folder(version) / "venv" / "bin" / "python"


def source(version: str = None) -> Path:
    return folder(version) / "src"


def ready(version: str = None) -> bool:
    return (folder(version) / "ready").is_file() and python(version).exists()


def env(more: dict = None) -> dict:
    """What Tesserae's processes are started with: where its browser and its home are, the time zone and the proxy
    of the copy, and nothing else of the copy's own (its environment names the suite's database)."""
    keep = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
            "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "PIP_INDEX_URL", "PIP_CERT", "UV_INDEX_URL")
    out = {k: os.environ[k] for k in keep if os.environ.get(k)}
    out.update({"HOME": str(config.HOME / "home"), "PYTHONUNBUFFERED": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
    if config.TZ:
        out["TZ"] = config.TZ
    if config.CHROMIUM:
        out["TESSERAE_CHROMIUM_PATH"] = config.CHROMIUM
    else:
        out["PLAYWRIGHT_BROWSERS_PATH"] = str(config.HOME / "browsers")
    if any(k.lower().endswith("_proxy") and k.lower() != "no_proxy" for k in out):   # what it asks of this machine
        for k in ("NO_PROXY", "no_proxy"):                                             # (the suite's weather) goes direct
            out[k] = ",".join(dict.fromkeys([*(h for h in out.get(k, "").split(",") if h), "127.0.0.1", "localhost", "::1"]))
    out.update(more or {})
    return out


def _run(what: str, cmd: list, say, cwd=None) -> None:
    say(what)
    log.info("%s: %s", what, " ".join(str(c) for c in cmd))
    try:
        got = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env(), capture_output=True, text=True, timeout=STEP_S,
                             preexec_fn=ends_with_the_copy)
    except subprocess.TimeoutExpired:
        raise Failed(f"{what}: it did not finish in {STEP_S // 60} minutes") from None
    except OSError as e:
        raise Failed(f"{what}: {e}") from None
    if got.returncode != 0:
        said = [ln for ln in (got.stderr or got.stdout or "").strip().splitlines() if not ln.lstrip().startswith("at ")]  # not a stack's frames
        tail = "\n".join(said[-6:])
        raise Failed(f"{what} failed:\n{tail}")


def fetch(version: str, to: Path, say) -> None:
    """The release's source, unpacked into `to` (the archive's one top folder left out)."""
    url = config.SOURCE.format(version=version)
    say(f"Fetching Tesserae {version}")
    log.info("fetching %s", url)
    packed = to.parent / "source.tar.gz"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ioSuite"}), timeout=120) as r, open(packed, "wb") as f:
            shutil.copyfileobj(r, f)
        with tarfile.open(packed) as t:
            top = {m.name.split("/", 1)[0] for m in t.getmembers()}
            if len(top) != 1:
                raise Failed("Tesserae's release is not laid out as expected")
            t.extractall(to.parent / "unpacked", filter="data")
        (to.parent / "unpacked" / top.pop()).rename(to)
    except (OSError, tarfile.TarError) as e:
        raise Failed(f"Tesserae {version} could not be fetched from {url}: {e}") from None
    finally:
        packed.unlink(missing_ok=True)
        shutil.rmtree(to.parent / "unpacked", ignore_errors=True)
    if not (to / "pyproject.toml").is_file() or not (to / "app" / "main.py").is_file():
        raise Failed("what was fetched is not Tesserae's source")


def install(say=lambda text: None, version: str = None) -> None:
    """Put this version in place, whole or not at all: its source, its environment with its packages, its browser.
    Minutes the first time (a few hundred megabytes come down); `say` is told each step."""
    version = version or current()
    here = folder(version)
    shutil.rmtree(here, ignore_errors=True)
    for d in (here, config.HOME / "home", config.HOME / "data"):
        d.mkdir(parents=True, exist_ok=True)
    fetch(version, source(version), say)
    venv, py = here / "venv", python(version)
    if shutil.which("uv"):  # as the suite's installer does: much faster, and no need of the system's venv package
        _run("Making its Python environment", ["uv", "venv", "-q", "-p", sys.executable, venv], say)
        _run("Installing its Python packages", ["uv", "pip", "install", "-q", "-p", py, "-e", source(version)], say)
    else:
        _run("Making its Python environment", [sys.executable, "-m", "venv", venv], say)
        _run("Installing its Python packages", [py, "-m", "pip", "install", "-q", "-e", source(version)], say)
    if not config.CHROMIUM:
        _run("Fetching the browser it draws with", [py, "-m", "playwright", "install", "chromium"], say)
    (here / "ready").write_text(version + "\n")
    log.info("Tesserae %s is in place (%s)", version, here)
    if newer(version, current()):
        choose(version)             # from here on this is the version that runs
    else:
        tidy()


def tidy() -> None:
    """Remove the versions that no longer run, once the one that does is whole. A newer one is put in place while
    the old one still runs, so the old one goes at the next start."""
    if ready():
        for old in config.HOME.glob("program-*"):
            if old != folder():
                shutil.rmtree(old, ignore_errors=True)


def forget() -> None:
    """The program is put in place again at the next start (its data stays)."""
    (folder() / "ready").unlink(missing_ok=True)


def command(port: int) -> list:
    return [str(python()), "-m", "app.main", "--host", "0.0.0.0", "--port", str(port)]


def run_env() -> dict:
    return env({"TESSERAE_DATA_ROOT": str(config.HOME / "data")})
