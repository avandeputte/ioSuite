"""Photos kept out of memories and walls (iopix/data/surfaced.py): On this day, Rediscover and the suite tile the start
page, the walls and the TRMNL screens read leave out the photos with a tag, a person or a date the admin chose, while
browsing, search and an album chosen for a wall still have them."""
from iopix import users
from iopix.data import state
from iopix.runtime import db
from helpers import login as _login


def _index(sql, *params):
    con = db()
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _photos():
    return {r[0] for r in _index("SELECT id FROM photos WHERE video = 0")}


def _rules(client, **rules):
    r = client.post("/api/settings", json={"not_surfaced": {"tags": [], "people": [], "ranges": [], **rules}})
    assert r.status_code == 200, r.text
    return r.json()["not_surfaced"]


def _random(client, url="/api/random?n=60", rounds=8) -> set:
    got = set()
    for _ in range(rounds):  # random picks: enough rounds to see most of a small library
        got |= set(client.get(url).json()["id"])
    return got


def test_tags_people_and_dates_are_kept_out_of_memories_and_walls(client, fresh, lib):
    users.create("alex", "admin-pass1", "admin")
    _login(client, "alex", "admin-pass1")
    everything = _photos()
    tag = _index("SELECT t.id FROM tags t WHERE t.person = 0 AND t.n_all > 0 AND t.name NOT LIKE '\\_%' ESCAPE '\\' "
                 "AND t.n_all < (SELECT count(*) FROM photos) / 2 ORDER BY t.n_all DESC LIMIT 1")[0][0]
    person = _index("SELECT f.tag_id FROM faces f WHERE f.kind = 'confirmed' GROUP BY f.tag_id ORDER BY count(*) LIMIT 1")[0][0]
    day, md = _index("SELECT day, md FROM photos WHERE video = 0 AND day IS NOT NULL AND (dprec IS NULL OR dprec = 0) ORDER BY ts LIMIT 1")[0]
    tagged = {r[0] for r in _index("SELECT photo_id FROM photo_tags WHERE tag_id IN (SELECT tag FROM tag_closure WHERE anc = ?)", tag)}
    of_person = {r[0] for r in _index("SELECT photo_id FROM faces WHERE kind = 'confirmed' AND tag_id = ?", person)}
    on_day = {r[0] for r in _index("SELECT id FROM photos WHERE day = ? AND video = 0", day)}
    out = (tagged | of_person | on_day) & everything
    assert tagged and of_person and on_day and everything - out
    try:
        # the rules are cleaned as they are saved: a range in order, ids as numbers, nonsense dropped
        assert _rules(client, tags=[str(tag), "x"], people=[person], ranges=[[day, day], ["2020-01-01", "nope"]]) == \
            {"tags": [tag], "people": [person], "ranges": [[day, day]]}
        assert client.get("/api/tools").json()["notSurfaced"]["tags"] == [tag]

        # Rediscover and the walls' pick: none of them
        seen = _random(client)
        assert seen and not seen & out
        r = client.get("/api/suite/tile?kind=rediscover&n=60").json()
        assert r["items"] and not {it["id"] for it in r["items"]} & out

        # On this day: the Explore page's and the apps' (/api/explore) leave the day out; browsing the day has it all
        assert not set(client.get(f"/api/photos?md={md}&surface=1").json()["id"]) & out
        assert on_day <= set(client.get(f"/api/photos?md={md}").json()["id"])
        otd = client.get(f"/api/explore?md={md}").json()["onThisDay"]
        assert not set(otd["id"]) & out
        assert not set(client.get(f"/api/explore?md={md}").json()["random"]["id"]) & out

        # browsing a tag and a person still finds them
        assert tagged <= set(client.get(f"/api/photos?tag={tag}").json()["id"])

        # the viewer's favorites on a wall leave them out too; an album chosen for a wall shows all its photos
        kept = sorted(out)[:2]
        assert client.post("/api/favorites", json={"ids": kept}).status_code == 200
        assert client.get("/api/random?n=60&fav=1").json()["id"] == []
        album = client.post("/api/ualbums", json={"name": "Soccer", "shared": False, "ids": kept}).json()["id"]
        assert set(client.get(f"/api/random?n=60&ualbum={album}").json()["id"]) == set(kept)

        # rules changed: the cached answers follow at once
        _rules(client)
        assert on_day <= set(client.get(f"/api/photos?md={md}&surface=1").json()["id"])
        assert _random(client, rounds=20) & out
    finally:
        _rules(client)
        con = state.connect()
        for t in ("pix_favorite_photos", "pix_album_photos", "pix_albums"):
            con.execute(f"DELETE FROM {t}")
        con.commit(); con.close()
        state._taken = False
