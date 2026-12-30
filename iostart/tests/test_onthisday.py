"""On this day in history (iostart/onthisday.py): Wikipedia's entries of the day as the card and the e-ink widget
take them, read once and kept."""
import pytest

from iostart import onthisday

FEED = [{"year": 2014, "text": "Indonesia AirAsia Flight 8501 crashes into the Karimata Strait  en route to Singapore.",
         "pages": [{"normalizedtitle": "Indonesia AirAsia Flight 8501", "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Indonesia_AirAsia_Flight_8501"}}}]},
        {"year": 1895, "text": "The Lumière brothers show a film to a paying audience.", "pages": [{"title": "Auguste_and_Louis_Lumière", "content_urls": {"desktop": {"page": "javascript:alert(1)"}}}]},
        {"year": -44, "text": "Something with no article.", "pages": []},
        {"text": ""}, "not an entry"]


@pytest.fixture
def feed(monkeypatch):
    asked = []
    monkeypatch.setattr(onthisday, "_days", {})
    monkeypatch.setattr(onthisday, "_read", lambda kind, month, day: asked.append((kind, month, day)) or FEED)
    return asked


def test_the_entries_of_the_day(client, feed):
    d = client.get("/api/onthisday?tz=America/New_York").json()
    assert d["kind"] == "events" and d["error"] == "" and d["date"]
    assert d["items"] == [
        {"year": 2014, "name": "Indonesia AirAsia Flight 8501", "text": "Indonesia AirAsia Flight 8501 crashes into the Karimata Strait en route to Singapore.",
         "url": "https://en.wikipedia.org/wiki/Indonesia_AirAsia_Flight_8501"},
        {"year": 1895, "name": "Auguste and Louis Lumière", "text": "The Lumière brothers show a film to a paying audience.", "url": ""},   # no address but Wikipedia's own kind
        {"year": -44, "name": "Something with no article.", "text": "", "url": ""}]   # no article: the sentence is its name
    assert len(client.get("/api/onthisday?n=1&tz=America/New_York").json()["items"]) == 1
    assert len(feed) == 1   # read once, then kept
    assert client.get("/api/onthisday?type=births&tz=America/New_York").json()["kind"] == "births" and feed[-1][0] == "births"
    assert client.get("/api/onthisday?type=else&tz=America/New_York").json()["kind"] == "events"


def test_wikipedia_away(client, monkeypatch):
    monkeypatch.setattr(onthisday, "_days", {})

    def away(kind, month, day):
        raise OSError("no way out")
    monkeypatch.setattr(onthisday, "_read", away)
    d = client.get("/api/onthisday").json()
    assert d["items"] == [] and d["error"] == "Wikipedia does not answer"


def test_the_card_is_one_a_page_can_hold(client):
    got = client.put("/api/me/layout", json={"cards": ["news", "history", "bookmarks"]}).json()
    assert got["cards"] == ["news", "history", "bookmarks"]
