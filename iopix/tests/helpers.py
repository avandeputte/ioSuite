"""Helpers shared by the test modules: accounts, the external tools a test needs, and the
library probes several modules use (a JPEG with a face, a dated copy, forgetting a photo).

IOPIX_TEST_STRICT=1 turns the skips for a missing exiftool, jpegtran, ffmpeg or Playwright into
failures, for a machine that is supposed to have them all (CI with the tools installed)."""
from iosuite_shared import users as shared_users
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

STRICT = os.environ.get("IOPIX_TEST_STRICT", "").strip() == "1"


def need_tool(name: str, available=None, module_level: bool = False):
    """Skip the test (or the module, with module_level) when the tool `name` is missing: an executable
    on PATH or an importable module, or the caller's own check in `available`. IOPIX_TEST_STRICT=1
    makes it a failure instead, so a test machine that lacks a tool cannot pass quietly."""
    if available is None:
        try:
            available = shutil.which(name) is not None or importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            available = False
    if available:
        return
    msg = f"{name} is not installed here"
    if STRICT:
        pytest.fail(f"{msg} (IOPIX_TEST_STRICT=1: every tool must be present)", pytrace=False)
    pytest.skip(msg, allow_module_level=module_level)


def pixsetting(name: str, value):
    """One of ioPix's settings, in the suite's one home for them (the Shared ioSuite database, declared in
    iopix/app.json): what Settings and `iosuite set iopix NAME VALUE` write. '' puts the default back."""
    from iosuite_shared import db as authdb
    authdb.set_setting(name, value, "iopix")


def clear_accounts(other_process=None):
    """Back to the open mode the app has before the first admin exists: every account in the Shared ioSuite database
    goes (the tests use a database of their own, iopix_test_auth). `other_process` is given for the browser tests'
    server, which shares that database and keeps its own cache: let the cache expire."""
    from iosuite_shared import db as authdb
    from iopix import users
    users.init()
    authdb.ex("DELETE FROM ios_users")
    authdb.ex("ALTER TABLE ios_users AUTO_INCREMENT = 1")
    authdb.ex("DELETE FROM ios_settings")
    from iosuite_shared import testing
    testing.restore_stored()  # what ioPix reads as it starts: a job process started later reads it too
    authdb.set_setting("require_login", "0", "iopix")  # sign-in required is on by default; most tests browse as a visitor once accounts exist
    authdb.ex("DELETE FROM ios_apps")
    from iopix import auth
    auth._registered = False  # the next request registers iopix in the list of apps again
    shared_users.invalidate()  # the accounts cache must not outlive the rows
    if other_process is not None:  # another process (the browser tests' server) keeps its own cache: let it expire
        import time
        time.sleep(shared_users.CACHE_S + 0.2)


def make_admin(target, name: str = "alex", password: str = "correct horse"):
    """Sign `target` in as the admin `name`, creating the account when no users exist yet (POST
    /api/auth/setup; 409 once users exist, then a plain login). `target` is a FastAPI TestClient, a
    Playwright Page (its browser context then carries the session cookie) or a server URL string."""
    body = {"name": name, "password": password}
    if isinstance(target, str):
        import json
        import urllib.error
        import urllib.request
        for path in ("/api/auth/setup", "/api/auth/login"):
            req = urllib.request.Request(target + path, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code != 409:
                    raise
        raise AssertionError("neither setup nor login worked")
    if hasattr(target, "request") and not hasattr(target, "post"):  # a Playwright Page
        base = getattr(target, "base", None) or target.url.split("/#")[0].rstrip("/")
        r = target.request.post(base + "/api/auth/setup", data=body)
        if r.status == 409:
            r = target.request.post(base + "/api/auth/login", data=body)
        assert r.ok, f"sign-in as {name} failed: {r.status} {r.text()[:200]}"
        return r.json()
    r = target.post("/api/auth/setup", json=body)  # a TestClient
    if r.status_code == 409:
        r = target.post("/api/auth/login", json=body)
    assert r.status_code == 200, f"sign-in as {name} failed: {r.status_code} {r.text[:200]}"
    return r.json()


def login(client, name: str, pw: str):
    """A fresh session signed in as `name` with a password (the TestClient's cookies are cleared first); the answer."""
    client.cookies.clear()
    r = client.post("/api/auth/login", json={"name": name, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()


def wait_for(pred, timeout=5.0):
    """Poll pred() until it is truthy or `timeout` seconds pass (a background thread's doing); whether it became so."""
    import time
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


# --- library probes used by more than one module --------------------------------------------------

def library(lib=None):
    """A connection to the library tables (iopix/library), under the names the code uses for them. It is a connection of
    its own that commits each statement, so a test sees what the app wrote a moment ago and the app sees what the test
    wrote; commit() still tells the search index that the library changed. With the browser tests' `lib` it is the
    library of their server (another database, lib["db"])."""
    from iopix.data import appdb
    from iopix.library import tables
    con = tables.connect()
    cls = type(con)
    con.close()
    raw = appdb.connect(cfg=(lib or {}).get("db") or appdb.settings()).raw
    raw.autocommit(True)
    return cls(raw)


def _src(lib):
    """A JPEG the library knows, as it knows it (the size the library has: not rewritten by an earlier test):
    (path, photo id)."""
    con = library(lib)
    try:
        rows = con.execute("SELECT i.id, a.relativePath, i.name, i.fileSize FROM Images i JOIN Albums a ON a.id = i.album "
                           "WHERE i.status = 1 AND i.fileSize > 20000 AND lower(i.name) LIKE '%.jpg' ORDER BY i.id").fetchall()
    finally:
        con.close()
    for pid, rel, name, size in rows:
        path = Path(lib["root"]) / rel.strip("/") / name
        if path.exists() and "zz-" not in str(path) and path.stat().st_size == size:
            return path, pid
    if lib.get("index") and Path(lib["index"]).exists():
        # the browser tests' library: an earlier test (the consistency report's "sync all") can have rewritten every
        # photo, so one the server has indexed as it is now does too (what the import's duplicate test compares with)
        import sqlite3
        idx = sqlite3.connect(f"file:{lib['index']}?mode=ro", uri=True)
        try:
            for pid, path, size in idx.execute("SELECT id, path, size FROM photos WHERE video = 0 AND size > 20000 AND lower(name) LIKE '%.jpg' ORDER BY id"):
                path = Path(path) if Path(path).is_absolute() else Path(lib["root"]) / path.strip("/")
                if path.exists() and "zz-" not in str(path) and path.stat().st_size == size:
                    return path, pid
        finally:
            idx.close()
    raise AssertionError("no JPEG in the test library")


def _dated(lib, tmp_path, stamp="1999:12:31 10:00:00"):
    """A copy of a library photo, taken on another day (a new file: a different size and contents)."""
    from iopix.photos import edits
    p = tmp_path / "trip.jpg"
    shutil.copy(_src(lib)[0], p)
    subprocess.run([*edits.exiftool_cmd(), "-q", "-overwrite_original", f"-exif:DateTimeOriginal={stamp}", f"-exif:CreateDate={stamp}", f"-xmp:DateTimeOriginal={stamp}", f"-xmp:CreateDate={stamp}",
                    "-xmp-dc:Description=import probe", str(p)], check=True)
    return p


def _cleanup(client, lib, rels):
    """Remove the folders `rels` (and their files) the import tests created, then rebuild the index."""
    from iopix.data import index
    root = Path(lib["root"])
    con = library(lib)
    for rel in rels:
        for (aid,) in con.execute("SELECT id FROM Albums WHERE relativePath = ? OR relativePath LIKE ?", (rel, rel + "/%")).fetchall():
            con.execute("DELETE FROM ImageInformation WHERE imageid IN (SELECT id FROM Images WHERE album = ?)", (aid,))
            con.execute("DELETE FROM Images WHERE album = ?", (aid,))
            con.execute("DELETE FROM Albums WHERE id = ?", (aid,))
        shutil.rmtree(root / rel.strip("/"), ignore_errors=True)
    con.commit(); con.close()
    try:
        index.build()
    except Exception:  # the UI tests' server rebuilds its own index when it notices
        pass


def _face_jpeg(lib):
    """(photo id, path, (tagid, rect), (w, h, orientation)) of a JPEG with a confirmed face region."""
    from iopix.data import index
    con = library(lib)
    try:
        for pid in lib["with_faces"]:
            row = con.execute("SELECT i.name, a.relativePath, ii.width, ii.height, ii.orientation FROM Images i JOIN Albums a ON a.id = i.album "
                              "LEFT JOIN ImageInformation ii ON ii.imageid = i.id WHERE i.id = ? AND i.status = 1", (pid,)).fetchone()
            if not row or not row[0].lower().endswith((".jpg", ".jpeg")) or not row[2]:
                continue
            reg = con.execute("SELECT tagid, value FROM ImageTagProperties WHERE imageid = ? AND property = 'tagRegion'", (pid,)).fetchone()
            if not reg:
                continue
            path = Path(lib["root"]) / row[1].strip("/") / row[0]
            if path.exists():
                m = index.RECT_RE.search(reg[1])
                return pid, path, (reg[0], tuple(map(int, m.groups()))), (row[2], row[3], row[4] or 1)
    finally:
        con.close()
    pytest.skip("no JPEG with a face region in the test library")


def _info(lib, pid):
    """(width/height/orientation, fileSize/modificationDate, {tagid: rect}) of a photo in the library."""
    from iopix.data import index
    con = library(lib)
    try:
        ii = con.execute("SELECT width, height, orientation FROM ImageInformation WHERE imageid = ?", (pid,)).fetchone()
        im = con.execute("SELECT fileSize, modificationDate FROM Images WHERE id = ?", (pid,)).fetchone()
        regs = con.execute("SELECT tagid, value FROM ImageTagProperties WHERE imageid = ? AND property = 'tagRegion'", (pid,)).fetchall()
        return tuple(ii) if ii else ii, tuple(im) if im else im, {t: tuple(map(int, index.RECT_RE.search(v).groups())) for t, v in regs}
    finally:
        con.close()


def undo_edits(target, ids):
    """Take back the metadata edits a test made to these photos, the way a person does: Undo in the change log, newest
    first, for every edit since the last one that was undone. `target` is the TestClient, or the address of the browser
    tests' server."""
    import json
    import urllib.error
    import urllib.request

    def call(path, body=None):
        if not isinstance(target, str):
            r = target.get(path) if body is None else target.post(path, json=body)
            return r.json() if r.status_code == 200 else None
        req = urllib.request.Request(target + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json"}, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError:
            return None
    undone = 0
    for pid in ids:
        for e in (call(f"/api/history?photo={int(pid)}&limit=50") or {}).get("entries", []):
            if e["action"] == "restore":
                break
            if e["action"] == "edit" and "undo" in (e.get("restore") or []):
                undone += bool(call(f"/api/history/{e['id']}/restore", {"kind": "undo"}))
    return undone
