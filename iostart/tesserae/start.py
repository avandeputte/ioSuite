"""What the Tesserae part takes from the rest of the start page: its weather, the family's headlines and Wikipedia's
On this day. One place for it, so the widgets' data (weather.py, outlook.py, cards.py) is built the same whether the
start page has these or not."""
from iostart import news, onthisday as _otd, weather as _weather


def weather() -> dict:
    """The start page's weather as its own page gets it ({enabled, units, location, current, forecast, hourly,
    warnings}); {enabled: false} until an admin sets it up; with `error` when its source did not answer."""
    try:
        return _weather.current()
    except _weather.WeatherError as e:
        return {"enabled": True, "error": str(e), "current": None, "forecast": None, "units": _weather.settings()["units"],
                "location": _weather.settings()["locationName"]}


def headlines(n: int, days: int) -> dict:
    """The newest articles of the feeds anyone keeps on their start page's card: a panel is nobody's."""
    return news.family(n, days)


def onthisday(tz: str, kind: str, n: int) -> dict:
    return _otd.today(tz, kind, n)
