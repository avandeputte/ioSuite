"""Approximate dates (iopix/photos/dateprecision.py): only the year (or the month) is known, or nothing. The photo keeps
a full placeholder date where one is required (the library, the XMP dates other programs read), how much of it is
true beside it in the library, and the known part in XMP photoshop:DateCreated, which a sidecar read again gives back;
no keyword is added for it. ioPix shows "1992" or "Date unknown", and the change log undoes it."""
import time

from iopix.data import index
from iopix.photos import dateprecision
from test_metadata_roundtrip import _diff, _photo, _read
from helpers import library, undo_edits


def _tags(side: dict) -> list:
    """The tag paths a sidecar read by exiftool carries (lr:hierarchicalSubject, levels joined by |)."""
    v = side.get("HierarchicalSubject") or []
    return [t.replace("|", "/") for t in ([v] if isinstance(v, str) else v)]


def _detail(client, pid, want):
    for _ in range(40):
        d = client.get(f"/api/photo/{pid}").json()
        if d.get("datePrecision") == want:
            return d
        time.sleep(0.25)
    return d


def _db(lib, pid):
    """(the photo's date, how much of it is known: "year", "month", "unknown", or None for an exact date)."""
    con = library(lib)
    try:
        when, prec = con.execute("SELECT taken_at, taken_precision FROM pix_photos WHERE id = ?", (pid,)).fetchone()
    finally:
        con.close()
    return when, dateprecision.NAMES.get(prec)


def _no_date_keyword(lib, pid, side):
    """Nothing about the date among the photo's tags, in the library or in its sidecar."""
    con = library(lib)
    try:
        names = [r[0] for r in con.execute("SELECT t.name FROM pix_photo_tags it JOIN pix_tags t ON t.id = it.tag_id WHERE it.photo_id = ?", (pid,))]
        assert not con.execute("SELECT 1 FROM pix_tags WHERE name = 'Date approximate'").fetchone()
    finally:
        con.close()
    return not {"Year only", "Month and year", "Unknown"} & set(names) and not any("Date approximate" in t for t in _tags(side))


def test_placeholders():
    assert dateprecision.placeholder("year", "1992") == "1992-01-01T00:00:00"
    assert dateprecision.placeholder("month", "1992-05") == "1992-05-01T00:00:00"
    assert dateprecision.placeholder("month", "1992-05-17T10:11:12") == "1992-05-01T00:00:00"
    assert dateprecision.placeholder("unknown", "1974-01-01T00:00:00") == "1974-01-01T00:00:00", "an unknown date stays where it is"
    assert dateprecision.placeholder("year", "") is None
    assert dateprecision.xmp_date("year", "1992-01-01T00:00:00") == "1992" and dateprecision.xmp_date("unknown", "x") == ""
    assert dateprecision.of_date_created("1992") == "year" and dateprecision.of_date_created(1992) == "year"
    assert dateprecision.of_date_created("1992:05") == "month" and dateprecision.of_date_created("1992-05") == "month"
    assert dateprecision.of_date_created("1992:05:17 10:11:12") is None and dateprecision.of_date_created(None) is None


def test_year_only_month_and_unknown_round_trip_and_undo(client, lib):
    p = _photo(lib)
    before_db, _ = _db(lib, p["id"])
    try:
        # only the year: 1 January in every full date, "1992" in IPTC Core's Date Created, the mark beside the date
        r = client.post("/api/edit", json={"ids": [p["id"]], "changes": {"date_precision": "year", "taken": "1992"}})
        assert r.status_code == 200 and r.json()["edited"] == 1, r.text
        side = _read(p["path"] + ".xmp", "-XMP-exif:DateTimeOriginal", "-XMP-photoshop:DateCreated", "-XMP-lr:HierarchicalSubject")
        assert side["DateTimeOriginal"] == "1992:01:01 00:00:00", side
        assert str(side["DateCreated"]) == "1992", side
        assert _no_date_keyword(lib, p["id"], side)
        d = _detail(client, p["id"], "year")
        assert d["datePrecision"] == "year" and d["taken"].startswith("1992-01-01"), d
        when, prec = _db(lib, p["id"])
        assert str(when).startswith("1992-01-01") and prec == "year", (when, prec)
        assert _diff(p) == {}, _diff(p)
        index.build()
        con = index.open_index()
        row = con.execute("SELECT dprec, md FROM photos WHERE id = ?", (p["id"],)).fetchone()
        con.close()
        assert row == (2, None), "year only, and no day for On this day"
        grid = client.get("/api/photos", params={"album": d["album"]["id"]}).json()
        assert grid["dp"][str(grid["id"].index(p["id"]))] == 2

        # the month becomes known: the 1st of it
        assert client.post("/api/edit", json={"ids": [p["id"]], "changes": {"date_precision": "month", "taken": "1992-05"}}).json()["edited"] == 1
        side = _read(p["path"] + ".xmp", "-XMP-exif:DateTimeOriginal", "-XMP-photoshop:DateCreated", "-XMP-lr:HierarchicalSubject")
        assert side["DateTimeOriginal"] == "1992:05:01 00:00:00" and str(side["DateCreated"]) == "1992:05", side
        assert _db(lib, p["id"])[1] == "month" and _no_date_keyword(lib, p["id"], side)
        assert _diff(p) == {}, _diff(p)
        # the sidecar read again (as after a restore of the files) says the same: the short Date Created is the mark
        assert client.post(f"/api/metadata/{p['id']}/reread").status_code == 200
        when, prec = _db(lib, p["id"])
        assert str(when).startswith("1992-05-01") and prec == "month", (when, prec)

        # unknown: the date stays (where it sorts), Date Created goes, the library says unknown
        assert client.post("/api/edit", json={"ids": [p["id"]], "changes": {"date_precision": "unknown"}}).json()["edited"] == 1
        side = _read(p["path"] + ".xmp", "-XMP-exif:DateTimeOriginal", "-XMP-photoshop:DateCreated", "-XMP-lr:HierarchicalSubject")
        assert side["DateTimeOriginal"] == "1992:05:01 00:00:00" and "DateCreated" not in side, side
        assert _detail(client, p["id"], "unknown")["datePrecision"] == "unknown"
        when, prec = _db(lib, p["id"])
        assert str(when).startswith("1992-05-01") and prec == "unknown", (when, prec)
        assert _diff(p) == {}, _diff(p)
        # no standard field says "unknown": a sidecar read again keeps the library's mark
        assert client.post(f"/api/metadata/{p['id']}/reread").status_code == 200
        assert _db(lib, p["id"])[1] == "unknown"
        index.build()
        # off the timeline (the whole library, either order), still in its folder, and found by Date unknown
        for _ in range(40):
            if p["id"] in client.get("/api/photos", params={"dated": "0"}).json()["id"]:
                break
            time.sleep(0.25)
        undated = client.get("/api/photos", params={"dated": "0"}).json()
        assert p["id"] in undated["id"] and set(undated["dp"].values()) == {3} and len(undated["dp"]) == undated["count"], undated
        for sort in ("new", "old"):
            assert p["id"] not in client.get("/api/photos", params={"sort": sort}).json()["id"], sort
        assert p["id"] not in client.get("/api/photos").json()["id"]
        assert p["id"] in client.get("/api/photos", params={"album": d["album"]["id"]}).json()["id"]
        f = client.get("/api/facets").json()
        assert f["extras"]["undated"] >= 1 and f["count"] == len(client.get("/api/photos").json()["id"]), f["extras"]
        assert client.get("/api/facets", params={"dated": "0"}).json()["extras"]["undated"] >= 1

        # the change log takes it back to month and year
        e = client.get("/api/history", params={"photo": p["id"], "action": "edit"}).json()["entries"][0]
        assert e["action"] == "edit" and "unknown" in e["summary"], e
        assert client.post(f"/api/history/{e['id']}/restore", json={"kind": "undo"}).status_code == 200
        side = _read(p["path"] + ".xmp", "-XMP-photoshop:DateCreated", "-XMP-lr:HierarchicalSubject")
        assert str(side.get("DateCreated")) == "1992:05" and _db(lib, p["id"])[1] == "month", side
        assert _diff(p) == {}, _diff(p)

        # an exact date again: every mark comes off
        assert client.post("/api/edit", json={"ids": [p["id"]], "changes": {"date_precision": "exact", "taken": "1992-05-17T10:11:12"}}).json()["edited"] == 1
        side = _read(p["path"] + ".xmp", "-XMP-photoshop:DateCreated", "-XMP-lr:HierarchicalSubject")
        assert str(side["DateCreated"]).startswith("1992:05:17 10:11:12"), side
        assert _db(lib, p["id"])[1] is None and _no_date_keyword(lib, p["id"], side)
        assert _diff(p) == {}, _diff(p)
    finally:
        client.post("/api/edit", json={"ids": [p["id"]], "changes": {"date_precision": "exact", "taken": str(before_db)[:19]}})
        index.build()


def test_batch_keeps_each_photos_own_year(client, lib):
    con = index.open_index()
    rows = con.execute("SELECT id, taken FROM photos WHERE video = 0 AND taken IS NOT NULL ORDER BY id DESC LIMIT 2").fetchall()
    con.close()
    ids = [r[0] for r in rows]
    try:
        r = client.post("/api/edit", json={"ids": ids, "changes": {"date_precision": "year"}})
        assert r.status_code == 200 and r.json()["edited"] == 2, r.text
        for pid, taken in rows:
            now = _db(lib, pid)
            assert str(now[0]).startswith(f"{taken[:4]}-01-01T00:00:00") and now[1] == "year", (now, taken)
    finally:
        undo_edits(client, ids)


def test_bad_precision_is_refused(client, lib):
    assert client.post("/api/edit", json={"ids": [lib["ids"][0]], "changes": {"date_precision": "decade"}}).status_code == 400
    assert client.post("/api/edit", json={"ids": [lib["ids"][0]], "changes": {"date_precision": "year", "taken": "92"}}).status_code == 400


def test_the_mcp_tool_counts_then_marks_by_year(client, lib):
    from iopix.mcp import admin, current_user
    current_user.set({"id": 0, "name": "test", "role": "admin"})  # the tool acts as an admin (over HTTP the gate sets it)
    con = index.open_index()
    pid, taken = con.execute("SELECT id, taken FROM photos WHERE video = 0 AND taken IS NOT NULL ORDER BY id LIMIT 1").fetchone()
    n_year = con.execute("SELECT count(*) FROM photos WHERE substr(taken, 1, 4) = ?", (taken[:4],)).fetchone()[0]
    con.close()
    r = admin.set_date_precision("unknown", years=[int(taken[:4])])
    assert r["photos"] == n_year and r["per_year"] == {taken[:4]: n_year} and "started" not in r, r
    try:
        r = admin.set_date_precision("unknown", ids=[pid], dry_run=False)
        assert r["started"] == 1, r
        for _ in range(100):
            if not admin.precision_job["running"]:
                break
            time.sleep(0.1)
        assert admin.precision_job["done"] == 1 and not admin.precision_job["error"], admin.precision_job
        now = _db(lib, pid)
        assert str(now[0]).startswith(taken[:19]) and now[1] == "unknown", now
    finally:
        undo_edits(client, [pid])
