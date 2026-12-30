"""The start page's wall display can show the viewer's favorites, one album or a smart album: /api/random takes fav,
ualbum and search, and the suite tile answers kind favorites, album:<id>, smart:<id>, several of the two joined by commas, and
albums (the list to pick from)."""
from iopix import users
from iopix.data import state
from helpers import login as _login


def _clear():
    con = state.connect()
    for t in ("pix_favorite_photos", "pix_album_photos", "pix_albums", "pix_saved_searches"):
        con.execute(f"DELETE FROM {t}")
    con.commit(); con.close()
    state._taken = False


def _ids(r) -> set:
    return {it["id"] for it in r["items"]}


def test_favorites_and_an_album_for_the_wall(client, fresh, lib):
    _clear()
    users.create("alex", "admin-pass1", "admin"); users.create("vi", "viewer-pass", "member")
    p1, p2, p3 = lib["ids"][:3]
    try:
        _login(client, "alex", "admin-pass1")
        assert client.post("/api/favorites", json={"ids": [p1, p2]}).status_code == 200
        assert set(client.get("/api/random?n=60&fav=1").json()["id"]) == {p1, p2}
        r = client.get("/api/suite/tile?kind=favorites&n=24").json()
        assert r["kind"] == "favorites" and _ids(r) == {p1, p2}

        mine = client.post("/api/ualbums", json={"name": "Wall", "shared": False, "ids": [p3]}).json()["id"]
        assert client.get(f"/api/random?n=60&ualbum={mine}").json()["id"] == [p3]
        r = client.get(f"/api/suite/tile?kind=album:{mine}&n=24").json()
        assert r["kind"] == f"album:{mine}" and _ids(r) == {p3}
        assert {"id": mine, "name": "Wall", "n": 1} in client.get("/api/suite/tile?kind=albums").json()["albums"]

        # someone else: none of alex's favorites, and alex's private album is not theirs to see: the library's photos
        _login(client, "vi", "viewer-pass")
        assert client.get("/api/random?n=60&fav=1").json()["id"] == []
        r = client.get(f"/api/suite/tile?kind=album:{mine}&n=24").json()
        assert r["kind"] == "rediscover" and r["items"]
        assert client.get("/api/suite/tile?kind=favorites&n=24").json()["kind"] == "rediscover"
        assert all(a["id"] != mine for a in client.get("/api/suite/tile?kind=albums").json()["albums"])
    finally:
        _clear()


def test_a_smart_album_for_the_wall(client, fresh, lib):
    """A smart album runs its saved search live; the wall takes its stills whatever type or order the search asked
    for, and one no longer there shows the library's photos instead."""
    _clear()
    users.create("alex", "admin-pass1", "admin")
    p1, p2 = lib["ids"][:2]
    try:
        _login(client, "alex", "admin-pass1")
        art = client.post("/api/ualbums", json={"name": "Art", "shared": True, "ids": [p1, p2]}).json()["id"]
        sid = client.post("/api/searches", json={"name": "Art pictures", "query": f"ualbum={art}&type=video&sort=old"}).json()["id"]
        assert set(client.get(f"/api/random?n=60&search={sid}").json()["id"]) == {p1, p2}
        r = client.get(f"/api/suite/tile?kind=smart:{sid}&n=24").json()
        assert r["kind"] == f"smart:{sid}" and _ids(r) == {p1, p2}
        assert {"id": sid, "name": "Art pictures"} in client.get("/api/suite/tile?kind=albums").json()["smart"]

        # several albums and smart albums: the photos of all of them, each once; one no longer there adds nothing
        p3 = lib["ids"][2]
        more = client.post("/api/ualbums", json={"name": "More", "shared": True, "ids": [p2, p3]}).json()["id"]
        r = client.get(f"/api/suite/tile?kind=smart:{sid},album:{more},album:999999&n=24").json()
        assert r["kind"] == f"smart:{sid},album:{more},album:999999" and _ids(r) == {p1, p2, p3} and len(r["items"]) == 3
        assert len(client.get(f"/api/suite/tile?kind=album:{art},album:{more}&n=2").json()["items"]) == 2
        assert client.get("/api/suite/tile?kind=album:999998,album:999999&n=24").json()["kind"] == "rediscover"

        assert client.post(f"/api/searches/{sid}", json={"delete": True}).status_code == 200
        assert client.get(f"/api/random?n=60&search={sid}").json()["id"] == []
        r = client.get(f"/api/suite/tile?kind=smart:{sid}&n=24").json()
        assert r["kind"] == "rediscover" and r["items"]
    finally:
        _clear()
