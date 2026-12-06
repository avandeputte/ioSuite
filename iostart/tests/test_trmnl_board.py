"""The month board's drawing (iostart/trmnl/board.py), from data of its own: no app is asked."""
import datetime as dt

from iostart.trmnl import board, draw as trmnldraw


def data(**more):
    start = dt.date(2026, 11, 30)
    days = {(start + dt.timedelta(days=i)).isoformat(): [{"title": f"Event {i}", "ink": ("red", "blue", "", "green")[i % 4], "allDay": i % 5 == 0,
                                                          "time": "" if i % 5 == 0 else "9:30 AM", "place": "Somewhere" if i % 3 else "",
                                                          "who": [{"initial": "A", "ink": "red"}, {"initial": "E", "ink": "yellow"}][:i % 3]}]
            for i in range(35)}
    days["2026-12-03"] += [{"title": f"More {n}", "ink": "", "allDay": False, "time": f"{n + 1}:00 PM", "place": "", "who": []} for n in range(9)]
    hours = [{"time": f"{h} AM", "temp": 30 + h, "icon": h % 11, "rain": 10 * h} for h in range(1, 13)]
    d = {"month": "December", "year": 2026, "month_n": 12, "today": "2026-12-03", "start": start.isoformat(), "weeks": 5, "updated": "6:10 AM", "days": days,
         "weather": {"place": "Brooklyn", "temp": 31, "text": "Mostly sunny", "icon": 0, "warmth": "blue", "hi": 43, "lo": 29, "feels": 24, "wind": "12 mph",
                     "humidity": "58%", "uv": 7, "sunrise": "7:02 AM", "sunset": "4:28 PM", "air": "Unhealthy", "air_level": 4, "pollen": "Grass high",
                     "note": "Snow from 4 PM", "warning": "Winter Weather Advisory", "headline": "Snow arriving this evening, 1 to 3 inches by Friday",
                     "hours": hours, "days": [{"day": x, "icon": i, "hi": 40 + i, "lo": 25 + i, "rain": 20 * i, "text": "Snow showers, then clearing late"} for i, x in enumerate(("Today", "Fri", "Sat", "Sun", "Mon"))],
                     "imperial": True},
         "headlines": [{"title": "A headline long enough to need two lines in its card, and then some more words", "feed": "A feed"}] * 5,
         "tasks": {"items": [{"title": "Pay the water bill", "when": "Late", "late": True, "ink": ""}] * 6, "overdue": 1, "more": 0,
                   "birthdays": [{"text": "Ava turns 9", "when": "Sat"}], "tasks": True}}
    d.update(more)
    return d


def inks(img) -> set:
    return {rgb for _, rgb in img.convert("RGB").getcolors(16)}


def test_drawn_in_the_inks_alone_standing_and_lying():
    for size in ((1200, 1600), (1600, 1200), (1404, 1872), (1872, 1404)):
        img = board.draw(data(), *size, "color")
        assert img.size == size and img.mode == "P"
        assert inks(img) <= set(trmnldraw.PALETTE) and len(inks(img)) == 6  # every ink, and nothing between them
    today = board.draw(data(), 1200, 1600, "color").convert("RGB").crop((520, 160, 680, 220))  # Thursday the 3rd, in its red square
    assert (255, 0, 0) in {rgb for _, rgb in today.getcolors(64)}


def test_on_a_panel_of_grays():
    for bits, most in ((1, 2), (2, 4)):
        img = board.draw(data(), 1200, 1600, bits)
        assert img.mode == "L" and len(img.getcolors()) <= most


def test_what_is_not_there_gives_its_room():
    full = board.draw(data(), 1200, 1600, "color")
    for gone in ({"weather": None}, {"tasks": None}, {"headlines": None}, {"tasks": None, "headlines": None},
                 {"weather": None, "tasks": None, "headlines": None}, {"days": None}):
        img = board.draw(data(**gone), 1200, 1600, "color")
        assert img.size == (1200, 1600) and img.tobytes() != full.tobytes(), gone
    board.draw(data(days=None, weather=None, tasks=None, headlines=None), 1600, 1200, "color")
    w = data()["weather"]
    board.draw(data(weather={**w, "hours": [], "days": [], "warning": "", "note": "", "headline": "", "feels": None, "uv": None}), 1200, 1600, "color")


def test_text_fits():
    f = board._font(20, 500)
    assert board.fit("short", f, 400) == "short"
    cut = board.fit("a title much too long for its little cell of the month", f, 120)
    assert cut.endswith("…") and f.getlength(cut) <= 120
    lines = board.wrap("one two three four five six seven eight nine ten eleven twelve", f, 150, 2)
    assert len(lines) == 2 and lines[-1].endswith("…")
