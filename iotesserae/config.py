"""Settings: kept in the Shared ioSuite database, the suite's one home for them (Settings › Apps › All settings and
the app's own Settings page change them; app.json lists the app's own). The app has no database of its own: what it
keeps is Tesserae's (its program, its browser and its data, in the app's data folder) and two secrets with the suite's
keys and tokens (iotesserae/keys.py). The settings every app of the suite shares come from
iosuite_shared.config.standard."""
from pathlib import Path

from iosuite_shared import config as shared

# APP, env, env_flag, env_int, what every app has (APP_DIR, DATA_DIR, PUBLIC_URL...) and the MAX_<NAME>_BYTES of
# app.json's limits: iosuite_shared.config.of_app says what each is
_own = shared.of_app(__package__)
globals().update(_own)
live, live_flag, live_int = _own["live"], _own["live_flag"], _own["live_int"]
env, env_int = _own["env"], _own["env_int"]

TZ = env("TZ")

# The Tesserae this version of the suite installs at first: the one its widgets and its calls were run against. An
# admin moves to a newer release from the app's page (iotesserae/program.py: current, latest), and a newer suite that
# names a newer one than the machine has moves to it as it starts.
VERSION = "0.581.0"
RELEASES = "https://github.com/dmellok/tesserae/releases"   # /latest leads to the newest one, /tag/v<version> is its page
SOURCE = "https://github.com/dmellok/tesserae/archive/refs/tags/v{version}.tar.gz"

HOME = Path(_own["DATA_DIR"])   # program-<version>/ (its source and its environment), browsers/, data/, home/
RUN = _own["env_flag"]("RUN", True)
PORT_OF_TESSERAE = env_int("TESSERAE_PORT", 8765)
CHROMIUM = env("CHROMIUM")
WEATHER = _own["env_flag"]("WEATHER", True)   # its weather widgets ask the suite (iotesserae/weather.py), not Open-Meteo
