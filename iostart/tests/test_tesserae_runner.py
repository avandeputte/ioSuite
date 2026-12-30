"""Tesserae put in place and run by the app: a stand-in program (tests/tesserae_fake.py) started for real beside the tests,
watched, started again, and stopped."""
import io
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

from iosuite_shared import credentials

from iostart.tesserae import api, client as tesserae, config, keys, program, runner
from iostart.tests import tesserae_fake as fake


def until(what, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(0.1)
    raise AssertionError("it did not happen in time")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A data folder with a program in place: the stand-in as Tesserae's app.main, this Python as its environment's."""
    monkeypatch.setattr(config, "HOME", tmp_path)
    src = program.source()
    (src / "app").mkdir(parents=True)
    (src / "app" / "__init__.py").write_text("")
    shutil.copy(Path(fake.__file__), src / "app" / "main.py")
    program.python().parent.mkdir(parents=True)
    program.python().symlink_to(sys.executable)
    (program.folder() / "ready").write_text(config.VERSION)
    return tmp_path


@pytest.fixture()
def port(monkeypatch):
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
    monkeypatch.setattr(config, "PORT_OF_TESSERAE", p)
    return p


def test_it_is_started_watched_started_again_and_stopped(client, home, port, monkeypatch):
    monkeypatch.setattr(runner, "AGAIN_S", 0.2)
    r = runner.Runner().start()
    try:
        until(lambda: r.stage == "up" and credentials.get("iostart", keys.PASSWORD))
        first = r.state()["pid"]
        assert first and tesserae.up() and any("stand-in" in line for line in r.lines)
        assert (home / "data" / "fake.json").exists() and (home / "pid").read_text() == str(first)   # its data is in the app's folder
        assert tesserae.signed_in() == ""              # the suite set it up and signs in as its admin
        monkeypatch.setattr(api, "RUNNER", r)
        o = client.get("/api/tesserae/overview").json()
        assert o["stage"] == "up" and o["pid"] == first and o["password"] is True and o["signIn"] == ""
        assert [d["name"] for d in o["screens"]] == ["Kitchen"] and o["elsewhere"] is False
        # the page's repeated looks do not ask Tesserae's management API again (each ask shows there as an agent at work);
        # the runner's own asks, for the widgets it puts in place once Tesserae is up, are not the page's
        asks = []
        real = tesserae.ask
        monkeypatch.setattr(tesserae, "ask", lambda *a, **k: (asks.append(a[1]) if a[1] == "/devices" else None, real(*a, **k))[1])
        again = client.get("/api/tesserae/overview?screens=0").json()
        assert [d["name"] for d in again["screens"]] == ["Kitchen"] and asks == []
        assert client.get("/api/tesserae/overview").json()["screens"] and len(asks) == 1
        monkeypatch.setattr(tesserae, "ask", real)
        # it ends by itself: started again, and its password is the one it had (its data stayed)
        os.kill(first, signal.SIGKILL)
        second = until(lambda: r.stage == "up" and r.state()["pid"] not in (None, first) and r.state()["pid"])
        assert tesserae.up() and tesserae.signed_in() == ""
        # asked from the page
        assert client.post("/api/tesserae/restart", json={}).json() == {"ok": True}
        third = until(lambda: r.stage == "up" and r.state()["pid"] not in (None, first, second) and r.state()["pid"])
        assert tesserae.up()
        # nobody knows its password any more (the suite's keys were lost, or it was changed and forgotten): a new one
        was = credentials.get("iostart", keys.PASSWORD)
        credentials.put("iostart", keys.PASSWORD, "")
        tesserae.forget()
        assert "not known to the suite" in client.get("/api/tesserae/overview").json()["signIn"]
        assert client.post("/api/tesserae/password/new").json() == {"ok": True}
        third = until(lambda: r.stage == "up" and r.state()["pid"] not in (None, first, second, third) and r.state()["pid"])
        until(lambda: credentials.get("iostart", keys.PASSWORD))
        assert credentials.get("iostart", keys.PASSWORD) != was and tesserae.signed_in() == ""
        assert "Clearing its admin password" in r.lines
    finally:
        r.close()
    until(lambda: not os.path.exists(f"/proc/{third}") and not tesserae.up(1))
    until(lambda: r.stage == "off")


def test_a_tesserae_left_running_by_a_copy_that_was_killed_is_ended(client, home, port):
    left = subprocess.Popen(program.command(port), cwd=str(program.source()), env=program.run_env(), start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (home / "pid").write_text(str(left.pid))
    until(tesserae.up)
    r = runner.Runner().start()
    try:
        until(lambda: r.stage == "up" and r.state()["pid"] not in (None, left.pid))
        assert left.wait(timeout=5) is not None
    finally:
        r.close()
    # a pid file that names somebody else's process ends nothing
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        (home / "pid").write_text(str(other.pid))
        runner.Runner()._kill_left_behind()
        assert other.poll() is None
    finally:
        other.kill()


def test_one_that_cannot_start_says_why(client, home, port, monkeypatch):
    monkeypatch.setattr(runner, "AGAIN_S", 30)
    (program.source() / "app" / "main.py").write_text("import sys; print('the port is taken'); sys.exit(3)")
    r = runner.Runner().start()
    try:
        until(lambda: r.stage == "failed")
        assert "exit code 3" in r.error and "the port is taken" in r.error
    finally:
        r.close()


def test_elsewhere_nothing_is_started(client, home, monkeypatch):
    with fake.running() as t:
        monkeypatch.setattr(tesserae, "elsewhere", lambda: t.url)
        monkeypatch.setattr(runner, "LOOK_S", 0.2)
        r = runner.Runner().start()
        try:
            until(lambda: r.stage == "elsewhere" and not r.error)
            assert r.proc is None and not (home / "pid").exists()
        finally:
            r.close()
    r2 = runner.Runner().start()   # and one that does not answer says so
    try:
        until(lambda: r2.stage == "elsewhere" and "does not answer" in r2.error)
    finally:
        r2.close()


def test_what_tesserae_is_started_with(home, monkeypatch):
    """Its own folders, the copy's time zone and proxy, and nothing of the copy that names the suite's database."""
    monkeypatch.setenv("IOSUITE_DB_PASSWORD", "the suite's")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.com:3128")
    monkeypatch.setattr(config, "TZ", "America/New_York")
    env = program.run_env()
    assert not [k for k in env if "IOSUITE" in k or "DB_" in k]
    assert env["TESSERAE_DATA_ROOT"] == str(home / "data") and env["HOME"] == str(home / "home") and env["TZ"] == "America/New_York"
    assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(home / "browsers") and env["HTTPS_PROXY"] == "http://proxy.example.com:3128"
    monkeypatch.setattr(config, "CHROMIUM", "/usr/bin/chromium")
    env = program.run_env()
    assert env["TESSERAE_CHROMIUM_PATH"] == "/usr/bin/chromium" and "PLAYWRIGHT_BROWSERS_PATH" not in env
    assert program.command(8765)[1:] == ["-m", "app.main", "--host", "0.0.0.0", "--port", "8765"]


def _release(path: Path, good: bool = True):
    with tarfile.open(path, "w:gz") as t:
        for name, text in (("tesserae-9.9.9/pyproject.toml", "[project]\nname = 'tesserae'\n"), ("tesserae-9.9.9/app/main.py" if good else "tesserae-9.9.9/readme", "print('hi')\n")):
            info = tarfile.TarInfo(name)
            info.size = len(text)
            t.addfile(info, io.BytesIO(text.encode()))


def test_the_program_is_put_in_place_whole_or_not_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path / "data")
    monkeypatch.setattr(config, "VERSION", "9.9.9")
    monkeypatch.setattr(config, "SOURCE", f"file://{tmp_path}/v{{version}}.tar.gz")
    monkeypatch.setattr(program.shutil, "which", lambda name: None)   # no uv on this machine
    _release(tmp_path / "v9.9.9.tar.gz")
    old = tmp_path / "data" / "program-0.1.0"
    old.mkdir(parents=True)
    ran, said = [], []

    def run(what, cmd, say, cwd=None):
        say(what)
        ran.append([str(c) for c in cmd])
        if "venv" in cmd:
            program.python().parent.mkdir(parents=True)
            program.python().write_text("")
    monkeypatch.setattr(program, "_run", run)
    assert not program.ready()
    program.install(said.append)
    here = tmp_path / "data" / "program-9.9.9"
    assert program.ready() and (here / "src" / "app" / "main.py").is_file() and not old.exists()
    assert ran == [[sys.executable, "-m", "venv", str(here / "venv")],
                   [str(here / "venv/bin/python"), "-m", "pip", "install", "-q", "-e", str(here / "src")],
                   [str(here / "venv/bin/python"), "-m", "playwright", "install", "chromium"]]
    assert said == ["Fetching Tesserae 9.9.9", "Making its Python environment", "Installing its Python packages", "Fetching the browser it draws with"]
    assert (tmp_path / "data" / "home").is_dir() and not list((tmp_path / "data").glob("**/source.tar.gz"))
    # a Chromium of this machine: none is fetched
    monkeypatch.setattr(config, "CHROMIUM", "/usr/bin/chromium")
    ran.clear()
    program.install()
    assert len(ran) == 2 and program.ready()
    # a step that fails leaves nothing that looks whole, and says what it said last

    def fails(what, cmd, say, cwd=None):
        raise program.Failed(f"{what} failed:\nNo matching distribution found for flask")
    monkeypatch.setattr(program, "_run", fails)
    with pytest.raises(program.Failed, match="No matching distribution"):
        program.install()
    assert not program.ready()
    # what was fetched is not Tesserae
    _release(tmp_path / "v9.9.9.tar.gz", good=False)
    with pytest.raises(program.Failed, match="not Tesserae's source"):
        program.install()
    (tmp_path / "v9.9.9.tar.gz").unlink()
    with pytest.raises(program.Failed, match="could not be fetched"):
        program.install()
    program.forget()


def test_a_step_that_fails_says_what_it_said_last(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    with pytest.raises(program.Failed, match="(?s)Installing failed:.*line 6"):
        program._run("Installing", [sys.executable, "-c", "import sys; [print('line', i, file=sys.stderr) for i in range(7)]; sys.exit(2)"], lambda text: None)
    program._run("Fine", [sys.executable, "-c", "pass"], lambda text: None)


def test_the_version_that_runs_is_the_newer_of_the_suites_and_the_chosen_one(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "VERSION", "0.581.0")
    assert program.current() == "0.581.0" and program.folder().name == "program-0.581.0"
    program.choose("0.582.0")
    assert program.current() == "0.582.0" and program.folder().name == "program-0.582.0"
    assert program.newer("0.1000.0", "0.999.9") and not program.newer("0.581.0", "0.581.0")
    monkeypatch.setattr(config, "VERSION", "0.590.0")     # a newer suite names a newer one than was chosen
    assert program.current() == "0.590.0"
    (tmp_path / "version").write_text("../../etc\n")       # not a version: the suite's own
    assert program.current() == "0.590.0"


def test_the_newest_release_is_asked_seldom(monkeypatch):
    asked = []
    monkeypatch.setattr(program, "_newest", lambda: asked.append(1) or "0.582.0")
    assert program.latest() == {"version": "0.582.0", "url": "https://github.com/dmellok/tesserae/releases/tag/v0.582.0"}
    assert program.latest()["version"] == "0.582.0" and len(asked) == 1
    assert program.latest(again=True)["version"] == "0.582.0" and len(asked) == 2
    monkeypatch.setattr(program, "_newest", lambda: "<html>")     # GitHub said something else: what was known stays
    assert program.latest(again=True)["version"] == "0.582.0"


def test_a_newer_version_is_put_beside_the_one_that_runs_then_run(client, home, port, monkeypatch):
    monkeypatch.setattr(runner, "AGAIN_S", 0.2)
    new = "9.9.9"

    def install(say, version):
        say(f"Fetching Tesserae {version}")
        here = home / f"program-{version}"
        shutil.copytree(program.source().parent, here, symlinks=True)
        (here / "ready").write_text(version)
        program.choose(version)
    monkeypatch.setattr(program, "install", install)
    r = runner.Runner().start()
    try:
        until(lambda: r.stage == "up")
        first, old = r.state()["pid"], program.folder()
        assert r.state()["version"] == config.VERSION
        r.update(new)
        until(lambda: r.state()["version"] == new and r.stage == "up" and r.state()["pid"] not in (None, first))
        assert not r.updating and not r.update_error and not old.exists() and program.folder().name == f"program-{new}"
        with open(f"/proc/{r.state()['pid']}/cmdline", "rb") as f:
            assert f"program-{new}".encode() in f.read()
        # one that cannot be put in place changes nothing

        def fails(say, version):
            raise program.Failed("Fetching Tesserae failed")
        monkeypatch.setattr(program, "install", fails)
        pid = r.state()["pid"]
        r.update("9.9.10")
        until(lambda: r.update_error)
        assert "9.9.10 could not be put in place, so 9.9.9 runs on" in r.update_error and r.state()["pid"] == pid and r.stage == "up"
    finally:
        r.close()
