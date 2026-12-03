"""The month board's drawing (iostart/trmnl/board.py), from data of its own: no app is asked."""
import datetime as dt

from PIL import Image

from iostart.trmnl import board, draw as trmnldraw


def data(**more):
    start = dt.date(2026, 11, 30)
    days = {(start + dt.timedelta(days=i)).isoformat(): [{"title": f"Event {i}", "ink": ("red", "blue", "", "green")[i % 4], "allDay": i % 5 == 0}]
            for i in range(35)}
    days["2026-12-03"] += [{"title": f"More {n}", "ink": "", "allDay": False} for n in range(6)]
    d = {"month": "December", "year": 2026, "month_n": 12, "today": "2026-12-03", "start": start.isoformat(), "weeks": 5, "updated": "6:10 AM", "days": days,
         "weather": {"place": "Brooklyn", "temp": "38°", "ink": "blue", "text": "Partly cloudy", "icon": 3, "hi": "44°", "lo": "31°", "note": "Snow from 4 PM",
                     "days": [{"day": d, "icon": i, "hi": "40°", "lo": "30°"} for i, d in enumerate(("Today", "Fri", "Sat", "Sun", "Mon"))]},
         "home": {"name": "Home", "climate": [{"name": "Downstairs", "now": 68, "target": 70, "action": "heating"}],
                  "items": [{"name": "Front door", "text": "Locked", "on": None}, {"name": "Porch light", "text": "On", "on": True}], "alerts": ["Garage: Open"]},
         "headlines": [{"title": "A headline long enough to need two lines in its card, and then some more words", "feed": "A feed"}] * 4,
         "tasks": {"items": [{"title": "Pay the water bill", "when": "Late", "late": True, "ink": ""}], "overdue": 1, "more": 0, "birthdays": ["Ava turns 9 · Thu"], "tasks": True},
         "photo": {"id": "7", "caption": "2019 · 7 years ago"}}
    d.update(more)
    return d


def test_cards_take_the_place_of_those_not_there():
    assert board.cards(data()) == ["weather", "home", "headlines", "photo"]
    assert board.cards(data(home=None)) == ["weather", "tasks", "headlines", "photo"]
    assert board.cards(data(home=None, headlines=None)) == ["weather", "tasks", None, "photo"]
    assert board.cards(data(home=None, tasks=None, photo=None)) == ["weather", None, "headlines", None]


def test_drawn_in_the_inks_alone_standing_and_lying():
    photo = Image.new("RGB", (400, 300), (40, 90, 200))
    for size in ((1200, 1600), (1600, 1200), (1404, 1872)):
        img = board.draw(data(), *size, "color", photo)
        assert img.size == size and img.mode == "P"
        assert {rgb for _, rgb in img.convert("RGB").getcolors(16)} <= set(trmnldraw.PALETTE)
    img = board.draw(data(), 1200, 1600, "color", photo)
    assert img.getpixel((600, 1400)) is not None
    today = img.convert("RGB").crop((520, 190, 680, 240))  # Thursday the 3rd, in its red square
    assert (255, 0, 0) in {rgb for _, rgb in today.getcolors(64)}


def test_on_a_panel_of_grays():
    for bits, most in ((1, 2), (2, 4)):
        img = board.draw(data(), 1200, 1600, bits, Image.new("RGB", (400, 300), (200, 120, 40)))
        assert img.mode == "L" and len(img.getcolors()) <= most


def test_without_any_app():
    img = board.draw(data(days=None, weather=None, home=None, headlines=None, tasks=None, photo=None), 1200, 1600, "color")
    assert img.size == (1200, 1600)


def test_text_fits():
    f = board._font(20, 500)
    assert board.fit("short", f, 400) == "short"
    cut = board.fit("a title much too long for its little cell of the month", f, 120)
    assert cut.endswith("…") and f.getlength(cut) <= 120
    lines = board.wrap("one two three four five six seven eight nine ten eleven twelve", f, 150, 2)
    assert len(lines) == 2 and lines[-1].endswith("…")
