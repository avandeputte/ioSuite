"""The MariaDB the tests run ioPix's database on: the suite's test server (iosuite_shared.testing).

ioPix's database (the library, settings, favorites, albums, the edit log, AI results) is MariaDB-only, so the
tests need a server. Two ways, the same as in every app of the suite:

- IOSUITE_TEST_DB=host:port:user:password names one (CI uses a MariaDB service this way). The user must be
  allowed to CREATE and DROP databases: every run starts from empty databases of its own.
- Otherwise a container is started with Docker, `iosuite-test-mariadb` on a free local port, and left running
  for the next run (`docker rm -f iosuite-test-mariadb` throws it away). Without Docker and without
  IOSUITE_TEST_DB the whole suite is skipped with a message that says so.

A session uses two databases: `iopix_test` for the API tests (the app imported in-process) and `iopix_test_ui`
for the browser tests' own server (a second process, tests/ui/conftest.py). Both are dropped and created again at
the start of every session, never shared with anything real.
"""
from iosuite_shared import testing

API_DB, UI_DB = "iopix_test", "iopix_test_ui"
server = testing.server  # {host, port, user, password} of a reachable MariaDB, or None (the reason in server.reason)


def fresh_database(name: str) -> dict:
    """Drop and create `name` on the test server; the connection settings for it (appdb's KEYS)."""
    return {"type": "mysql", **testing.fresh_database(name)}
