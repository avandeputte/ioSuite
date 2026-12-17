"""The apps' manifests (<app>/app.json) and what is made from them, without a database."""
import json
from pathlib import Path

import pytest

from iosuite_shared import catalog, doors, push, related, suite

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def fresh_db():
    """Overrides conftest's autouse database fixture: nothing here needs MariaDB."""
    yield


def test_every_app_folder_has_a_manifest():
    folders = sorted(p.parent.name for p in ROOT.glob("io*/app.json"))
    assert sorted(catalog.APPS) == folders and len(folders) == 13
    for k in catalog.APPS:
        assert (ROOT / k / "__init__.py").is_file() and (ROOT / k / "main.py").is_file(), f"{k} is not a package beside the library"
        assert json.loads((ROOT / k / "app.json").read_text())["key"] == k
        assert not (ROOT / k / "config.env.example").exists() and not (ROOT / k / "setup.sh").exists(), f"{k} has no set-up of its own"


def test_the_lists_read_the_manifests():
    assert suite.FOLDERS["iocalendar"] == "calendar" and "iostart" not in suite.FOLDERS
    assert catalog.install_order()[-1] == "iopix" and set(catalog.install_order()) == set(catalog.APPS)
    assert related.KINDS["note"] == {"app": "ionote", "label": "Note", "plural": "Notes", "href": "#/note/{id}", "id": "uuid"}
    assert {k["kind"] for k in push.KINDS} >= {"events", "tasks", "birthdays", "backups", "updates"}
    assert push.KIND["backups"]["admin"] and push.KIND["backups"]["app"] == "iobackup"
    assert all("port" not in m for m in catalog.APPS.values()), "an app has no port of its own: the copy's three doors"


def test_what_each_app_serves_to_devices():
    assert doors.sync_paths("iocalendar") == ("/dav", "/.well-known/", "/ics/")
    assert doors.sync_paths("iocontact") == ("/dav", "/.well-known/", "/cal/") and doors.sync_paths("iotask") == ("/dav", "/.well-known/")
    assert doors.sync_paths("iohealth") == ("/v1/",) and doors.sync_paths("iostart") == ("/dav/ext",) and doors.sync_paths("iomoney") == ()
    assert not any(doors.page_paths(k) for k in catalog.APPS)  # no page below a sync path: nothing is sent on to the pages
    assert doors.home_only_paths("iocalendar") == ("/.well-known/", "/ics/") and doors.home_only_paths("iocontact") == ("/.well-known/",)
    # of /api/, the calls the native apps make: the apps that have one, and no other
    assert {k for k, m in catalog.APPS.items() if m.get("devices")} == {"iopix", "ionote", "iohealth", "iostart", "iorecipe", "iomoney",
                                                                         "iodocs", "iothings"}
    # ioHealth's app shows what the web app shows: it reads the figures, and writes what a person keeps themselves
    assert doors.device_call("iohealth", "/api/series") and doors.device_call("iohealth", "/api/workouts/AB-12")
    assert doors.device_call("iohealth", "/api/settings", "PUT") and doors.device_call("iohealth", "/api/medicines/7/doses", "POST")
    assert doors.device_call("iohealth", "/api/medicines/7", "PATCH") and not doors.device_call("iohealth", "/api/medicines", "DELETE")
    assert doors.device_call("iohealth", "/api/emergency", "PUT") and not doors.device_call("iohealth", "/api/server")
    # the start page: its sign-in, and the feed reader of its iPhone app (with the feeds' site icons)
    assert all(c in ("POST,DELETE /api/auth/device", "GET /api/bookmarks/site-icon") or c.split(" ")[1].startswith("/api/news") for c in catalog.APPS["iostart"]["devices"])
    assert doors.device_call("iostart", "/api/news/items/7") and doors.device_call("iostart", "/api/news/read", "POST")
    assert not doors.device_call("iostart", "/api/news/opml") and not doors.device_call("iostart", "/api/me/layout")
    # ioRecipe's iPhone app: the recipes, their photos, one's marks, import; no file in or out, and not the shopping list
    assert doors.device_call("iorecipe", "/api/recipes/7", "PATCH") and doors.device_call("iorecipe", "/api/recipes/7/photos/3")
    assert doors.device_call("iorecipe", "/api/import", "POST") and doors.device_call("iorecipe", "/api/books/2/recipes/7", "PUT")
    for path, method in (("/api/export", "GET"), ("/api/recipes/7/export", "GET"), ("/api/import/file", "POST"), ("/api/books", "POST"),
                         ("/api/shopping", "GET"), ("/api/recipes/7/shopping", "POST")):
        assert not doors.device_call("iorecipe", path, method), path
    # ioMoney's iPhone app looks: of what it changes, a transaction's own fields, looked at, and its receipts
    writes = {c for c in catalog.APPS["iomoney"]["devices"] if c.split(" ")[0] != "GET"}
    assert writes == {"POST,DELETE /api/auth/device", "GET,PATCH /api/transactions/*", "POST /api/transactions/review",
                      "POST /api/transactions/*/receipts", "GET,DELETE /api/receipts/*"}
    assert doors.device_call("iomoney", "/api/accounts/3/forecast") and doors.device_call("iomoney", "/api/transactions/9", "PATCH")
    for path, method in (("/api/accounts", "POST"), ("/api/accounts/3", "PATCH"), ("/api/accounts/3/info", "GET"), ("/api/transactions/9", "DELETE"),
                         ("/api/transactions/bulk", "POST"), ("/api/rules", "GET"), ("/api/monarch", "GET"), ("/api/monarch/sync", "POST"),
                         ("/api/settings", "GET"), ("/api/accounts/3/import", "POST"), ("/api/people", "GET"), ("/api/changes/undo", "POST")):
        assert not doors.device_call("iomoney", path, method), path
    # ioDocs' iPhone app: the documents and their scans, read and renewed; not the expiring list, the links or the settings
    assert doors.device_call("iodocs", "/api/documents/4/files/9/read", "POST") and doors.device_call("iodocs", "/api/documents/4/renew", "POST")
    assert doors.device_call("iodocs", "/api/documents/4/files/9") and doors.device_call("iodocs", "/api/documents/4", "DELETE")
    for path, method in (("/api/expiring", "GET"), ("/api/documents/4/files/9/text", "GET"), ("/api/settings", "GET"), ("/api/changes/undo", "POST"),
                         ("/api/documents/4/links", "GET"), ("/api/people", "GET")):
        assert not doors.device_call("iodocs", path, method), path
    # ioThings' iPhone app: the things, their files, places, upkeep and log; no import, export or labels kept
    assert doors.device_call("iothings", "/api/items/4/files", "POST") and doors.device_call("iothings", "/api/upkeep/3/done", "POST")
    assert doors.device_call("iothings", "/api/locations", "POST") and doors.device_call("iothings", "/api/maintenance/5", "DELETE")
    for path, method in (("/api/import/homebox", "POST"), ("/api/import/homebox-server", "POST"), ("/api/export.csv", "GET"), ("/api/export-pdf", "POST"),
                         ("/api/labels", "POST"), ("/api/labels/2", "DELETE"), ("/api/locations/2", "DELETE"), ("/api/items/4/duplicate", "POST"),
                         ("/api/upkeep/lists", "GET"), ("/api/things-settings", "GET")):
        assert not doors.device_call("iothings", path, method), path


def test_validate_refuses_a_home_only_path_outside_the_sync_paths():
    a = {"key": "ioone", "name": "ioOne", "description": "One", "color": "#123456", "order": 1, "folder": "one", "sync": ["/dav"], "homeOnly": ["/ics/"]}
    with pytest.raises(ValueError, match="homeOnly"):
        catalog.validate([a])


def test_validate_refuses_clashes():
    a = {"key": "ioone", "name": "ioOne", "description": "One", "color": "#123456", "order": 1, "folder": "one"}
    b = dict(a, key="iotwo", name="ioTwo", folder="two")
    with pytest.raises(ValueError, match="folder one"):
        catalog.validate([a, dict(b, folder="one")])
    with pytest.raises(ValueError, match="folder 'x'"):
        catalog.validate([dict(a, folder="x")])
    with pytest.raises(ValueError, match="kind event"):
        catalog.validate([dict(a, items=[{"kind": "event", "label": "E", "plural": "Es", "href": "#/e/{id}"}]),
                          dict(b, items=[{"kind": "event", "label": "E", "plural": "Es", "href": "#/e/{id}"}])])
    with pytest.raises(ValueError, match="color"):
        catalog.validate([dict(a, color="red")])
    with pytest.raises(ValueError, match="sync"):
        catalog.validate([dict(a, sync=["/api/x"])])
    with pytest.raises(ValueError, match="sync"):
        catalog.validate([dict(a, sync=["dav"])])
    with pytest.raises(ValueError, match="pages"):
        catalog.validate([dict(a, sync=["/dav"], pages=["/elsewhere/"])])
    for bad in (["/api/thumb/"], ["thumb"], ["/dav/files/"], ["/static/x/"]):
        with pytest.raises(ValueError, match="media"):
            catalog.validate([dict(a, sync=["/dav"], media=bad)])
    assert catalog.validate([dict(a, sync=["/dav"], media=["/thumb/"])])
    # the calls of its API the port for devices serves: methods and a path under /api/, * for one part of it
    for bad in (["/api/sync"], ["GET api/sync"], ["GET /sync"], ["FETCH /api/sync"], ["GET /api/"], ["GET /api/notes/**"], ["GET  /api/sync"],
                ["GET /api/notes/{id}"], ["get /api/sync"], [{"GET": "/api/sync"}], ["GET /api/sync?x=1"], ["GET,/api/sync"]):
        with pytest.raises(ValueError, match="devices"):
            catalog.validate([dict(a, devices=bad)])
    # of an account, a native app's own sign-in and its person's settings: nothing that changes an account
    for bad in (["POST /api/auth/login"], ["POST /api/auth/password"], ["GET,POST /api/auth/app-passwords"], ["DELETE /api/auth/me"],
                ["GET /api/auth/device"], ["POST /api/auth/*"], ["GET /api/auth/accounts"]):
        with pytest.raises(ValueError, match="nothing that changes an account"):
            catalog.validate([dict(a, devices=bad)])
    assert catalog.validate([dict(a, devices=["GET /api/sync", "GET,PUT,DELETE /api/notes/*/attachments/*", "POST,DELETE /api/auth/device",
                                              "GET /api/auth/me", "POST /api/auth/settings"])])
    assert [m["key"] for m in catalog.validate([dict(b, order=0), a])] == ["iotwo", "ioone"]


def test_an_app_store_app_is_a_name_an_apple_address_and_its_devices():
    a = {"key": "ioone", "name": "ioOne", "description": "One", "color": "#123456", "order": 1, "folder": "one"}
    good = {"name": "ioOne", "url": "https://apps.apple.com/app/ioone/id1", "devices": "iPhone", "hint": "The app."}
    assert catalog.validate([dict(a, appstore=good)])
    for bad in (dict(good, url="https://example.com/ioone"), dict(good, url="http://apps.apple.com/app/x"), dict(good, name=""),
                {k: v for k, v in good.items() if k != "devices"}, dict(good, colour="red"), "https://apps.apple.com/app/ioone/id1"):
        with pytest.raises(ValueError, match="appstore"):
            catalog.validate([dict(a, appstore=bad)])
    assert {k for k, m in catalog.APPS.items() if m.get("appstore")} >= {"iohealth", "ionote", "iostart"}
