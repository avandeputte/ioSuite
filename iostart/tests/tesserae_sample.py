"""The start page's weather as the tests of the Tesserae part have it (what iostart.weather.current answers)."""
START = {
    "enabled": True, "location": "Brooklyn", "units": "imperial",
    "current": {"text": "Mostly sunny", "icon": 2, "isDay": True, "temp": {"metric": 20.0, "imperial": 68.0},
                "feels": {"metric": 21.1, "imperial": 70.0}, "humidity": 48, "uv": 5,
                "wind": {"metric": 19.3, "imperial": 12.0}, "gust": {"metric": 33.8, "imperial": 21.0}, "windFrom": 270,
                "dew": {"metric": 8.9, "imperial": 48.0}, "pressure": 1016.3, "visibility": 16.1, "cloud": 20,
                "observed": "2026-06-03T14:20:00-04:00"},
    "forecast": {"headline": "Rain on Friday", "days": [
        {"date": "2026-06-03", "min": 14.0, "max": 24.0, "icon": 2, "rain": 10,
         "sunrise": "2026-06-03T05:26:00-04:00", "sunset": "2026-06-03T20:22:00-04:00"},
        {"date": "2026-06-04", "min": 15.0, "max": 26.5, "icon": 6, "rain": 25,
         "sunrise": "2026-06-04T05:26:00-04:00", "sunset": "2026-06-04T20:23:00-04:00"},
        {"date": "2026-06-05", "min": 13.0, "max": 19.0, "icon": 18, "rain": 90, "sunrise": None, "sunset": None}]},
    "hourly": [{"t": "2026-06-03T15:00:00-04:00", "icon": 2, "temp": 21.0, "rain": 5},
               {"t": "2026-06-03T16:00:00-04:00", "icon": 15, "temp": 20.0, "rain": 60},
               {"t": "2026-06-03T17:00:00-04:00", "icon": 99, "temp": 18.5, "rain": 40}],
}
