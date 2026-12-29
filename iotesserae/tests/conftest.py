"""Tests run against a test MariaDB (iosuite_shared.testing: a Docker container, or the server named by
IOSUITE_TEST_DB=host:port:user:password): a scratch Shared ioSuite database, dropped and recreated per session, never a
live one. Without a test server the database tests are skipped. No Tesserae is fetched or started by the app (the
setting RUN is off): a small stand-in answers as Tesserae does (tests/fake.py), in this process or as a program of its
own where the test is about running one. Every test begins with a fresh admin, alex."""
import pytest

from iosuite_shared import testing as _authtest  # noqa: E402

_s = _authtest.server()
if _s is not None:
    _authtest.app_env("iotesserae", "tesserae_test", RUN="0", TESSERAE_PORT="18765")


def need_db():
    if _s is None:
        pytest.skip(f"{_authtest.server.reason}: the tests need a MariaDB (Docker, or IOSUITE_TEST_DB=host:port:user:password)")


@pytest.fixture(scope="session")
def app():
    need_db()
    from iotesserae.main import app as a
    return a


@pytest.fixture(scope="session")
def _client(app):
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def client(_client):
    from iosuite_shared import apppasswords, credentials, users as shared_users
    from iotesserae import auth, client as tesserae
    _authtest.clean_shared_tables(auth)
    apppasswords.forget()
    shared_users.invalidate()
    credentials.forget()
    tesserae.forget()
    _client.cookies.clear()
    r = _client.post("/api/auth/setup", json={"name": "alex", "password": "secret123"})
    assert r.status_code == 200, r.text
    return _client


@pytest.fixture(autouse=True)
def _no_github(monkeypatch):
    """No test asks GitHub for Tesserae's newest release: it says none, unless a test says otherwise."""
    from iotesserae import program
    monkeypatch.setattr(program, "_newest", lambda: "")
    monkeypatch.setitem(program._latest, "at", 0.0)
    monkeypatch.setitem(program._latest, "version", None)
    monkeypatch.setitem(program._latest, "url", "")


@pytest.fixture(autouse=True)
def _the_time_of_the_weather(monkeypatch):
    """The hours of the tests' weather are ahead (iotesserae/weather.py: ahead), unless a test says what time it is."""
    import datetime as dt
    from iotesserae import weather
    monkeypatch.setattr(weather, "_now", lambda: dt.datetime(2026, 6, 3, 18, 30, tzinfo=dt.timezone.utc))


@pytest.fixture(autouse=True)
def _no_screens_kept(monkeypatch):
    from iotesserae import api
    monkeypatch.setitem(api._screens, "list", None)
