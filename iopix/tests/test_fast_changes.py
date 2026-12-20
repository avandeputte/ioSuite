"""A change made here shows up fast: the search index takes a new person in right after the request."""
import time

from helpers import library, wait_for


def test_new_person_is_in_the_index_right_away(client, lib):
    t0 = time.time()
    r = client.post("/api/faces/person", json={"name": "Zz Fast Person", "parent": 0})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert wait_for(lambda: any(t["id"] == tid for t in client.get("/api/meta").json()["tags"]), 5), "the person is in the index"
    people = client.get("/api/people/list").json()["people"]
    assert any(p["id"] == tid and p["name"] == "Zz Fast Person" for p in people), "and in the list the Suite panel links accounts from"
    assert time.time() - t0 < 5
    con = library(lib)
    try:
        assert con.execute("SELECT 1 FROM pix_tags WHERE id = ?", (tid,)).fetchone(), "and in the library"
    finally:
        con.close()
