"""What the start page's Tesserae part is set by: the start page's own settings (app.json: the ones that begin with
TESSERAE), and where its things are. It keeps no table: what it keeps is Tesserae's (its program, its browser and its
data, in a folder of the start page's data folder) and three secrets with the suite's keys and tokens (keys.py)."""
from pathlib import Path

from iostart import config as _start

APP = _start.APP
live = _start.live
TZ = _start._own["env"]("TZ")

# The Tesserae this version of the suite installs at first: the one its widgets and its calls were run against. An
# admin moves to a newer release from Settings › Tesserae (program.py: current, latest), and a newer suite that names
# a newer one than the machine has moves to it as it starts.
VERSION = "0.581.0"
RELEASES = "https://github.com/dmellok/tesserae/releases"   # /latest leads to the newest one, /tag/v<version> is its page
SOURCE = "https://github.com/dmellok/tesserae/archive/refs/tags/v{version}.tar.gz"

HOME = Path(_start.DATA_DIR) / "tesserae"   # program-<version>/ (its source and its environment), browsers/, data/, home/
RUN = _start.env_flag("TESSERAE", True)
PORT_OF_TESSERAE = _start._own["env_int"]("TESSERAE_PORT", 8765)
CHROMIUM = _start._own["env"]("TESSERAE_CHROMIUM")
WEATHER = _start.env_flag("TESSERAE_WEATHER", True)   # its weather widgets ask the suite (weather.py), not Open-Meteo
