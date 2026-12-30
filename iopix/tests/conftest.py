"""Test harness: a small photo library made from scratch, ioPix's own data folder under a temporary
directory, and one FastAPI test client.

Everything the app reads is stored (iosuite_shared.testing.app_env) BEFORE iopix.config
is imported, so no test can touch a real library. Background analysis,
content search, thumbnail prewarming and captions are off; what they would
compute is tested on their own with scratch inputs.
"""
import os
import shutil
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
APP = HERE.parent

_tmp = Path(tempfile.mkdtemp(prefix="iopix-tests-"))
_lib = _tmp / "lib"
_data = _tmp / "data"

import mariadb  # noqa: E402  (tests/mariadb.py: the MariaDB ioPix's database runs on, iosuite_shared.testing's; Docker or IOSUITE_TEST_DB)

if mariadb.server() is None:
    print(f"\n{mariadb.server.reason}: ioPix's database is MariaDB-only, so every test needs one (Docker, or IOSUITE_TEST_DB=host:port:user:password)")
    pytest.exit("no MariaDB for the tests", returncode=5)
_data.mkdir(parents=True, exist_ok=True)
(_lib / "photos").mkdir(parents=True)
# the machine's settings point at fresh databases (the Shared ioSuite database among them, never the suite's `iosuite`),
# and ioPix's stored settings at the scratch library: set BEFORE iopix.config is imported
SETTINGS = {
    "DATA_DIR": str(_data), "PHOTOS_ROOT": str(_lib / "photos"),
    "PREWARM": "0", "SEMANTIC": "0", "ANALYSIS": "0", "CAPTIONS": "0",
    "BG_THREADS": "2", "JOBS_PROCESS": "0",  # the jobs run in this process, where the tests can reach into them (test_jobproc.py turns the job process on)
    "SCANNER_LOOP": "0",
}
os.environ["HF_HUB_OFFLINE"] = "1"
# a log of the session's own, in the scratch data folder (the log viewer and the server_log tool answer from it)
mariadb.testing.app_env("iopix", mariadb.API_DB, log_file=str(_data / "iosuite.log"), **SETTINGS)

from iopix import config  # noqa: E402

assert config.DATA_DIR.resolve() == _data.resolve() and config.PHOTOS_ROOT.resolve() == (_lib / "photos").resolve(), "the stored settings were not picked up"

from iopix.data import appdb  # noqa: E402

appdb.init()
assert not appdb.error, appdb.error
import synthetic  # noqa: E402  (tests/ on sys.path through pytest's rootdir conftest import)

LIB = synthetic.build(_lib)  # the library every test reads, in the test database's own library tables


@pytest.fixture(scope="session")
def lib():
    """Facts about the scratch library: ids, which have faces/tags/gps, videos."""
    return LIB


@pytest.fixture(scope="session")
def client(lib):
    """One test client for the session; the app's startup builds the index from the scratch library."""
    from fastapi.testclient import TestClient
    from iopix.main import app
    with TestClient(app) as c:
        # the index is built in a background thread at startup; wait for it
        import time
        for _ in range(600):
            s = c.get("/api/status").json()
            if s.get("index") and not s.get("building"):
                break
            time.sleep(0.1)
        yield c


@pytest.fixture
def photo_id(lib):
    return lib["ids"][0]


@pytest.fixture(scope="session", autouse=True)
def _cleanup():
    yield
    shutil.rmtree(_tmp, ignore_errors=True)


@pytest.fixture(autouse=True)
def _no_users_by_default():
    """Most tests run in the open (no users) mode the app has before the first admin is created."""
    from helpers import clear_accounts
    clear_accounts()
    yield


@pytest.fixture
def fresh(client):
    """No accounts and no session cookie before and after: the open mode the app has before the
    first admin exists, for tests that create their own accounts."""
    from helpers import clear_accounts
    def clear():
        clear_accounts()
        client.cookies.clear()
    clear(); yield; clear()
