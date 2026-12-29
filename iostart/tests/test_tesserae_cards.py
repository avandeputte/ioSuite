"""The suite's smaller widgets for Tesserae: what each one shows (iostart/tesserae/cards.py), read from the other apps as
the suite's reader, at an address only Tesserae has; and the widgets as they are put into Tesserae, each with the
kit they share."""
import datetime as dt
import io
import json
import tarfile
import time

import pytest

from iosuite_shared import links

from iostart.tesserae import cards, config, start as page, weather, widgets

from iostart.tests.tesserae_sample import START

AVA = {"id": 2, "name": "ava", "displayName": "Ava Calloway", "initials": "AC", "color": "#e8336d", "hasFace": False}
NEW = ("iosuite_tasks", "iosuite_agenda", "iosuite_bills", "iosuite_dates", "iosuite_headlines", "iosuite_hourly", "iosuite_daily", "iosuite_onthisday")


@pytest.fixture()
def suite(client, monkeypatch):
    """The apps as the suite's reader gets them: {app: {path: answer}}; `asked` has what was asked."""
    today = dt.date.today()
    on = lambda n: (today + dt.timedelta(days=n)).isoformat()  # noqa: E731
    answers = {
        "iotask": {"/api/tasks": {"items": [
            {"id": 1, "title": "Water the plants", "due": on(0), "dueAllDay": True, "listId": 1, "priority": "none", "members": []},
            {"id": 2, "title": "Renew the passport", "due": on(-3), "dueAllDay": True, "listId": 1, "priority": "high", "members": [AVA]},
            {"id": 3, "title": "Piano", "due": on(2) + "T17:00:00", "dueAllDay": False, "listId": 2, "priority": "none", "members": []},
            {"id": 4, "title": "Some day", "due": None, "dueAllDay": False, "listId": 1, "priority": "none", "members": []},
            {"id": 5, "title": "Next month", "due": on(30), "dueAllDay": True, "listId": 1, "priority": "none", "members": []},
            {"id": 6, "title": "A step of another", "due": on(0), "dueAllDay": True, "listId": 1, "parent": "abc", "members": []}]},
                   "/api/lists": {"items": [{"id": 1, "color": "#2563eb"}, {"id": 2, "color": "#16a34a"}]}},
        "iocalendar": {"/api/suite/tile": {"days": [
            {"date": on(0), "items": [{"title": "Swim", "start": on(0) + "T09:00:00", "allDay": False, "color": "#8e44d6", "calendar": "Family", "who": [{"name": "Ava", "initials": "A", "color": "#e8336d"}]}]},
            {"date": on(2), "items": [{"title": "Theo's birthday", "start": on(2), "allDay": True, "color": "#e0426a", "calendar": "Birthdays", "who": []}]}]}},
        "iomoney": {"/api/bills": {"currency": "USD", "items": [
            {"day": on(3), "merchant": "Internet", "amount": -79.99, "currency": "USD", "paid": False},
            {"day": on(0), "merchant": "Water", "amount": -64, "currency": "USD", "paid": False, "approximate": True},
            {"day": on(1), "merchant": "Paid already", "amount": -10, "currency": "USD", "paid": True},
            {"day": on(2), "merchant": "Salary", "amount": 3000, "currency": "USD", "paid": False}]}},
        "iocontact": {"/api/upcoming": {"items": [
            {"contactId": 1, "fn": "Noah Calloway", "label": "birthday", "date": on(1), "inDays": 1, "turns": 9, "remind": True},
            {"contactId": 2, "fn": "Not reminded", "label": "birthday", "date": on(2), "inDays": 2, "turns": 30, "remind": False},
            {"contactId": 3, "fn": "Priya & Tom", "label": "anniversary", "date": on(8), "inDays": 8, "turns": 15, "remind": None}]}},
        "iostart": {"/api/news/family": {"items": [
            {"title": "Bike  lanes approved", "feed": "Local Ledger", "at": time.time() - 1500},
            {"title": "Deep sea mapped", "feed": "Science Daily", "at": time.time() - 7300}]},
                    "/api/onthisday": {"date": "28 December", "kind": "events", "error": "", "items": [
                        {"year": 2014, "name": "Indonesia AirAsia Flight 8501", "text": "It crashes into the Karimata Strait.", "url": "https://en.wikipedia.org/wiki/x"},
                        {"year": 1895, "name": "A sentence with no article.", "text": "", "url": ""}]},
                    "/api/weather": START},
    }
    asked = []

    def answer(reader, provider, path, **kw):
        asked.append((provider, path))
        return answers[provider][path.split("?")[0]]

    monkeypatch.setattr(config, "TZ", "")
    monkeypatch.setattr(links, "available", lambda provider: provider in answers)
    monkeypatch.setattr(links, "json", answer)
    mine = answers["iostart"]     # the start page's own: asked in the program, not over the network
    monkeypatch.setattr(page, "weather", lambda: mine["/api/weather"])
    monkeypatch.setattr(page, "headlines", lambda n, days: mine["/api/news/family"])
    monkeypatch.setattr(page, "onthisday", lambda tz, kind, n: asked.append(("onthisday", kind, n)) or mine["/api/onthisday"])
    weather.forget()
    yield {"asked": asked, "answers": answers}
    weather.forget()


def test_tasks_come_late_first_then_day_by_day(suite):
    t = cards.tasks({})
    assert [g["label"] for g in t["groups"]][:2] == ["Late", "Today"] and len(t["groups"]) == 3 and t["overdue"] == 1 and t["count"] == 3
    late = t["groups"][0]["items"][0]
    assert late["title"] == "Renew the passport" and late["late"] and late["high"] and late["who"] == [{"name": "Ava Calloway", "initials": "AC", "colour": "#e8336d"}]
    assert t["groups"][2]["items"][0] == {"title": "Piano", "time": "5p", "late": False, "colour": "#16a34a", "high": False, "who": [], "day": ""}
    assert [g["label"] for g in cards.tasks({"range": "today"})["groups"]] == ["Late", "Today"]
    everything = cards.tasks({"range": "all"})
    assert [g["label"] for g in everything["groups"]][-2:] == ["Later", "No date"] and everything["count"] == 5      # a subtask is its task's
    assert ("iotask", "/api/tasks?status=open&limit=400&tz=") in suite["asked"]


def test_the_agenda_has_today_and_the_days_with_something_on(suite):
    a = cards.agenda({"days": "5"})
    assert [d["label"] for d in a["days"]][0] == "Today" and len(a["days"]) == 2 and a["days"][0]["today"]
    swim = a["days"][0]["events"][0]
    assert swim["summary"] == "Swim" and swim["time"] == "9a" and swim["who"][0]["initials"] == "A" and "long" not in swim
    cake = a["days"][1]["events"][0]
    assert cake["summary"] == "Theo" and cake["birthday"] and cake["all_day"]
    assert cards.agenda({"days": "1"})["days"][0]["events"][0]["summary"] == "Swim"


def test_bills_are_the_ones_not_paid_yet_soonest_first(suite):
    b = cards.bills({"days": "14"})
    assert [(x["name"], x["day"], x["amount"], x["soon"]) for x in b["bills"]] == [("Water", "Today", "~$64", True), ("Internet", b["bills"][1]["day"], "$79.99", False)]
    assert b["total"] == "$143.99" and b["more"] == 0 and not b["error"]
    assert cards.money(-1234.5, "EUR") == "€1,234.50" and cards.money(12, "SEK") == "12 SEK"


def test_dates_leave_out_a_birthday_not_to_be_reminded_of(suite):
    d = cards.dates({})
    assert [(x["name"], x["birthday"], x["turns"], x["day"]) for x in d["items"]] == [("Noah Calloway", True, 9, "Tomorrow"), ("Priya & Tom", False, 15, d["items"][1]["day"])]
    assert d["items"][0]["soon"] and d["items"][1]["label"] == "anniversary"


def test_headlines_are_the_familys_or_one_feeds(suite):
    h = cards.headlines({})
    assert [(x["title"], x["feed"], x["ago"]) for x in h["items"]] == [("Bike lanes approved", "Local Ledger", "25m"), ("Deep sea mapped", "Science Daily", "2h")]
    assert h["feeds"] == ["Local Ledger", "Science Daily"]
    assert [x["feed"] for x in cards.headlines({"feed": "science daily"})["items"]] == ["Science Daily"]


def test_on_this_day_is_the_start_pages(suite):
    d = cards.onthisday({"type": "births", "count": "5"})
    assert d["date"] == "28 December" and d["kind"] == "births" and d["error"] == ""
    assert d["items"] == [{"year": 2014, "name": "Indonesia AirAsia Flight 8501", "text": "It crashes into the Karimata Strait."},
                          {"year": 1895, "name": "A sentence with no article.", "text": ""}]
    assert ("onthisday", "births", 5) in suite["asked"]


def test_an_app_that_is_away_says_so(suite, monkeypatch):
    monkeypatch.setattr(links, "available", lambda provider: False)
    for build in (cards.tasks, cards.bills, cards.dates):
        assert "not one of this suite's apps" in build({})["error"]
    assert cards.agenda({})["days"][0]["events"] == []


def test_the_cards_are_served_by_the_key_alone(suite, client):
    client.post("/api/auth/logout")
    key = weather.key()
    assert client.get(f"/api/tesserae/widget/{key}/card/tasks?range=today").json()["count"] == 2
    assert client.get(f"/api/tesserae/widget/{key}/card/bills").json()["total"] == "$143.99"
    assert client.get(f"/api/tesserae/widget/{key}/card/nothing").status_code == 404
    assert client.get("/api/tesserae/widget/wrong/card/tasks").status_code == 404


def test_each_small_widget_carries_the_kit(suite):
    assert set(NEW) <= set(widgets.NAMES)
    for name in NEW:
        with tarfile.open(fileobj=io.BytesIO(widgets.archive(name, {"url": "http://127.0.0.1:1/x"})), mode="r:gz") as tar:
            names = set(tar.getnames())
            manifest = json.loads(tar.extractfile(f"{name}/plugin.json").read())
            server = tar.extractfile(f"{name}/server.py").read().decode()
            page = tar.extractfile(f"{name}/client.js").read().decode()
        assert {f"{name}/{f}" for f in ("plugin.json", "client.js", "server.py", "link.json", "static/kit.js", "static/fonts/archivo-normal-500_900.woff2")} <= names
        assert manifest["render"] == {"dither": "none", "full_bleed": True} and manifest["name"].startswith("ioSuite ")
        assert f'"{name}"' in server and "./static/kit.js" in page
    month = widgets.files("iosuite_month")                         # a widget with its own server.py is as it is
    assert "static/kit.js" not in month and month["server.py"].parent.name == "iosuite_month"
    assert widgets.stamp("iosuite_tasks") != widgets.stamp("iosuite_bills")


def test_the_kit_asks_what_its_folder_names(suite, tmp_path, monkeypatch):
    """The shared server.py, as Tesserae runs it: the cell's options as the manifest declares them, sent as the query."""
    import importlib.util
    here = tmp_path / "iosuite_bills"
    here.mkdir()
    for path, f in widgets.files("iosuite_bills").items():
        if "/" not in path:
            (here / path).write_bytes(f.read_bytes())
    (here / "link.json").write_text(json.dumps({"url": "http://suite.test/api/tesserae/widget/k"}))
    spec = importlib.util.spec_from_file_location("kit_server", here / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    asked = []

    class Answer(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opened(req, timeout=0):
        asked.append(req.full_url)
        return Answer(json.dumps({"bills": [], "total": ""}).encode())

    monkeypatch.setattr(mod.urllib.request, "urlopen", opened)
    got = mod.fetch({"days": "30", "amounts": "true", "ground": "purple"}, {}, ctx={})
    assert got["look"] == {"days": "30", "amounts": True, "title": True, "size": "normal", "ground": "white", "colour": "inks"}
    assert asked == ["http://suite.test/api/tesserae/widget/k/card/bills?days=30&amounts=1&title=1&size=normal&ground=white&colour=inks"]
    (here / "link.json").unlink()
    assert "ioSuite" in mod.fetch({}, {}, ctx={})["error"]
