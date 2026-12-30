"""The suite's standard endpoints (/api/suite/*), answered through ioCalendar's own API as the viewer."""


def test_search_item_and_tiles(client):
    r = client.post("/api/events", json={"title": "Dentist", "start": "2099-01-01T10:00", "location": "Town"})
    assert r.status_code in (200, 201), r.text
    eid = r.json()["id"]
    got = client.get("/api/suite/search", params={"q": "dentist", "tz": "Europe/Brussels"}).json()
    x = got["items"][0]
    assert (x["kind"], x["id"], x["title"], x["text"], x["done"]) == ("event", str(eid), "Dentist", "Town", False)
    assert x["href"].startswith(f"#/event/{eid}") and x["when"].startswith("2099-01-01") and x["color"]
    assert client.get(f"/api/suite/items/event/{eid}").json()["title"] == "Dentist"
    assert client.get("/api/suite/items/event/999999").status_code == 404
    assert set(client.get("/api/suite/tile", params={"tz": "Europe/Brussels"}).json()) == {"today", "more", "next"}
    assert set(client.get("/api/suite/tile", params={"kind": "week"}).json()) == {"days", "more"}


def test_tile_events_carry_their_details(client):
    """What the wall display shows of a tapped event: who of the family it is for, its calendar, its notes."""
    import datetime as dt
    # two days on, not one: the tile's week starts tomorrow in its own zone, which in the evening in the Americas is
    # already the day after the test process's tomorrow
    day = dt.date.today() + dt.timedelta(days=2)
    r = client.post("/api/events", json={"title": "Swimming", "start": f"{day.isoformat()}T10:00", "notes": "Bring goggles"})
    assert r.status_code in (200, 201), r.text
    ev = client.get("/api/suite/tile", params={"kind": "week"}).json()["days"][0]["items"][0]
    assert ev["title"] == "Swimming" and ev["notes"] == "Bring goggles" and ev["calendar"]
    assert "who" not in ev and "people" not in ev  # nobody on it
    start, end = day.isoformat(), (day + dt.timedelta(days=1)).isoformat()
    assert "notes" not in client.get("/api/occurrences", params={"start": start, "end": end}).json()["items"][0]
    assert client.get("/api/occurrences", params={"start": start, "end": end, "notes": 1}).json()["items"][0]["notes"] == "Bring goggles"


def test_the_week_of_one_member(client, family_id):
    """The start page's "This week" card for one member of the family: kind week:<their id>."""
    import datetime as dt
    from iosuite_shared import testing
    from iocalendar import members
    members.tags.ttl = 0
    assert testing.add_account(client, {"name": "emma", "password": "emmapass99", "role": "viewer", "displayName": "Emma"}).status_code == 200
    emma = next(m for m in client.get("/api/members").json()["items"] if m["name"] == "emma")
    day = (dt.date.today() + dt.timedelta(days=2)).isoformat()
    client.post(f"/api/events?calendar={family_id}", json={"title": "Swimming", "start": f"{day}T16:00", "members": ["emma"]})
    client.post(f"/api/events?calendar={family_id}", json={"title": "Dinner", "start": f"{day}T19:00"})
    titles = lambda kind: [o["title"] for d in client.get("/api/suite/tile", params={"kind": kind}).json()["days"] for o in d["items"]]  # noqa: E731
    assert titles("week") == ["Swimming", "Dinner"] and titles(f"week:{emma['id']}") == ["Swimming"] and titles("week:987654") == []
    # whose it is, as the start page's Today card badges it: their initials on their colour
    swim = next(o for d in client.get("/api/suite/tile", params={"kind": "week"}).json()["days"] for o in d["items"] if o["title"] == "Swimming")
    assert swim["who"] == [{"name": "Emma", "initials": emma["initials"], "color": emma["color"]}]
