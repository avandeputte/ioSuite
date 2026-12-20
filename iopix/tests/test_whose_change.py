"""Whose change to the library it was. A page sends an id of its own with every call; a change it asks for is kept with
that id, and /api/status tells each page whether the last such change was its own. What a job or the file scanner
changes names nobody, so no page takes it for someone else's."""
from iopix import libraries, runtime
from iopix.library import tables, writes
from iopix.tests.helpers import undo_edits, wait_for

ME, OTHER = {"x-client": "a" * 24}, {"x-client": "b" * 24}


def _count() -> int:
    return int(tables.info()["version"])


def _news(client, who: dict) -> dict:
    assert wait_for(lambda: not client.get("/api/status", headers=who).json()["behind"], 30), "the index takes the change in"
    return client.get("/api/status", headers=who).json()["changed"]


def test_a_page_is_told_its_own_change_from_someone_elses(client, lib):
    pid = lib["ids"][0]
    try:
        before = _count()
        assert client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 4}}, headers=ME).status_code == 200
        n = _count()
        assert n > before
        # everything the one edit did to the library is this page's: the values, and the stamp of the files it wrote after them
        assert _news(client, ME) == {"n": n, "mine": True}
        assert _news(client, OTHER) == {"n": n, "mine": False}
        assert client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 2}}, headers=OTHER).status_code == 200
        assert _news(client, ME) == {"n": _count(), "mine": False} and _news(client, OTHER)["mine"] is True
        # a caller that names no page (an app, a tool) is someone else to every page; so is one that sends something else
        for headers in ({}, {"x-client": "not an id"}):
            assert client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 3}}, headers=headers).status_code == 200
            assert _news(client, ME)["mine"] is False and _news(client, OTHER)["mine"] is False
    finally:
        undo_edits(client, [pid])


def test_what_a_job_changes_names_nobody(client, lib):
    pid = lib["ids"][0]
    try:
        assert client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 5}}, headers=ME).status_code == 200
        mine = _news(client, ME)
        assert mine == {"n": _count(), "mine": True}
        assert libraries.client.get() == "", "work nobody asked for from a page"
        with writes.write_transaction() as con:
            con.execute("UPDATE pix_photos SET rating = 1 WHERE id = ?", (pid,))
        assert _count() == mine["n"] + 1, "the library changed"
        runtime.refresh()
        assert _news(client, ME) == mine and _news(client, OTHER) == {"n": mine["n"], "mine": False}, "and the last change a page asked for is still that one"
    finally:
        with writes.write_transaction() as con:
            con.execute("UPDATE pix_photos SET rating = 5 WHERE id = ?", (pid,))
        undo_edits(client, [pid])


def test_a_change_is_news_once_the_index_holds_it(client, lib):
    pid = lib["ids"][0]
    try:
        assert client.post("/api/edit", json={"ids": [pid], "changes": {"rating": 4}}, headers=ME).status_code == 200
        n = _count()
        token = libraries.client.set(ME["x-client"])
        try:
            assert tables.news(f"library:{n - 1}") == {"behind": True}, "an index made before the change: nothing to say about it yet"
            assert tables.news(f"library:{n}") == {"behind": False, "changed": {"n": n, "mine": True}}
            assert tables.news(None) == {"behind": True}, "no index yet"
        finally:
            libraries.client.reset(token)
        assert tables.news(f"library:{n}")["changed"] == {"n": n, "mine": False}, "asked by nobody's page"
    finally:
        undo_edits(client, [pid])


def test_a_library_of_ones_own_keeps_its_own_record():
    """A person's own library counts its changes apart from the family's, and so says apart who made the last one."""
    assert tables._by(libraries.FAMILY) == "by" and tables._by(7) == "by.7"
    assert tables._version({"version": "41", "version.7": "12", "tags": "3"}, 7) == "library:u7.12.3"
    assert tables._COUNT.match("library:u7.12.3").group(1) == "12" and tables._COUNT.match("library:41").group(1) == "41"
