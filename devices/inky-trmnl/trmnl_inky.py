#!/usr/bin/env python3
"""A TRMNL device on a Raspberry Pi with a Pimoroni Inky Impression: asks a TRMNL server (the start page's own, or
any other that speaks TRMNL's firmware protocol) what to show, and shows it on the Inky.

It does what TRMNL's firmware does, in the same requests:

    GET  /api/setup      ID: <MAC>                 -> {api_key, friendly_id, image_url}: its key, and a code to pair
    GET  /api/display    ID, Access-Token, ...     -> {image_url, filename, refresh_rate, reset_firmware, ...}
    POST /api/log        ID, Access-Token          what went wrong while the server could not be reached

and calls itself the TRMNL device with the same panel, so the server draws a picture at the right size and in
colour with nothing to change there: an Inky Impression 13.3" (EL133UF1, Spectra 6, 1600 x 1200) is a Seeed
reTerminal E1004, a 7.3" Spectra 6 one (800 x 480) a reTerminal E1002. `model` in the settings file says otherwise.

A picture whose filename is the one on the screen is not drawn again (the server keeps the name of a picture that
did not change), so the panel only refreshes when there is something new: a refresh of the 13.3" takes about 40 s.

Between two looks it stays awake (a Pi does not sleep), and asks the start page to say when its screen changes:

    GET  /api/trmnl/wait?have=<filename>&timeout=120   held open -> {changed, image_url, filename}

so a change shows within half a minute, not at the next look. That question is the start page's own, not TRMNL's: a
server that does not know it (TRMNL's) is asked once, and the device then looks at its refresh rate alone, as before.
`live = false` in the settings file never asks.

The Inky's four buttons (A to D, top to bottom) wake it at once, as the TRMNL's button does: by default A shows the
next screen, B does what Settings › TRMNL gives the device's button (a double press on a TRMNL), C goes back to the
screen before, D holds the screen it shows (until D again).

    trmnl_inky.py                      run (the service does this)
    trmnl_inky.py --once               one look, then stop
    trmnl_inky.py --simulate out.png   no panel: write what it would show to out.png
    trmnl_inky.py --forget             drop the key: set up and pair again on the next run
"""
import argparse
import datetime
import io
import json
import logging
import os
import pathlib
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

from PIL import Image, ImageDraw, ImageFont

__version__ = "1.1.0"
log = logging.getLogger("trmnl-inky")

CONFIG = "/etc/trmnl-inky.toml"
STATE = "/var/lib/trmnl-inky"
# the inks of a Spectra 6 panel, as the server's pictures have them, and the TRMNL firmware's way with any other
# colour: the nearest ink, no dithering (a photo comes dithered from the server already)
INKS = [(0, 0, 0), (255, 255, 255), (255, 255, 0), (255, 0, 0), (0, 0, 255), (0, 255, 0)]
# what the device calls itself, by its panel: the TRMNL device with the same one
MODELS = {(1600, 1200): ("reterminal_e1004", 1200, 1600), (800, 480): ("reterminal_e1002", 800, 480)}
# the Inky Impression's buttons (BCM numbers, A to D); C is GPIO 25 on the 13.3" (16 is its second chip select)
BUTTON_PINS = {"A": 5, "B": 6, "C": 25, "D": 24}
BUTTONS = {"A": "next", "B": "function", "C": "rewind", "D": "toggle_hold"}
RETRY = (60, 120, 300, 600, 900)  # seconds between tries while the server cannot be reached
TIMEOUT = 40
LIVE_HOLD = 120   # seconds one question about a change is held open
LIVE_RETRY = 60   # seconds before asking again after the server could not be reached
MAX_PICTURE = 16 * 1024 * 1024


class Gone(Exception):
    """The server does not know this device or its key (a 404)."""


# ---- settings and what it keeps --------------------------------------------------------------------------------------

def settings(path: str) -> dict:
    conf = {}
    p = pathlib.Path(path)
    if p.exists():
        if tomllib is None:
            raise SystemExit("Reading the settings file needs Python 3.11 or later")
        conf = tomllib.loads(p.read_text())
    if os.environ.get("TRMNL_SERVER"):
        conf["server"] = os.environ["TRMNL_SERVER"]
    if not conf.get("server"):
        raise SystemExit(f"No server: put server = \"https://...\" in {path}")
    conf["server"] = conf["server"].rstrip("/")
    conf.setdefault("rotate", 0)
    if conf["rotate"] not in (0, 180):
        raise SystemExit("rotate is 0 or 180")
    conf["buttons"] = {**BUTTONS, **{k.upper(): v for k, v in (conf.get("buttons") or {}).items()}}
    return conf


class State:
    """The device's key, its pairing code and the picture on its screen, in state.json."""

    def __init__(self, folder: str):
        self.path = pathlib.Path(folder) / "state.json"
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}

    def get(self, k, default=None):
        return self.data.get(k, default)

    def set(self, **kw):
        self.data.update(kw)
        for k in [k for k, v in self.data.items() if v is None]:
            del self.data[k]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)


def mac_address(conf: dict) -> str:
    """The MAC address it is known by: the setting, else Wi-Fi's, else the wired port's."""
    if conf.get("id"):
        return str(conf["id"]).upper()
    for nic in ("wlan0", "eth0", "end0"):
        try:
            mac = pathlib.Path(f"/sys/class/net/{nic}/address").read_text().strip().upper()
        except OSError:
            continue
        if re.fullmatch(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}", mac) and mac != "00:00:00:00:00:00":
            return mac
    import uuid
    n = uuid.getnode()
    return ":".join(f"{(n >> s) & 0xff:02X}" for s in range(40, -1, -8))


def rssi():
    """Wi-Fi signal in dBm, as /proc/net/wireless has it (None on a wire)."""
    try:
        for line in pathlib.Path("/proc/net/wireless").read_text().splitlines()[2:]:
            parts = line.split()
            if len(parts) > 3:
                return int(float(parts[3]))
    except (OSError, ValueError):
        pass
    return None


# ---- the panel --------------------------------------------------------------------------------------------------------

class Panel:
    """The Inky (inky.auto finds it by its EEPROM, else the 13.3"), or with simulate, a PNG file."""

    def __init__(self, simulate: str = None):
        self.simulate = simulate
        if simulate:
            self.inky, self.size = None, (1600, 1200)
            return
        from inky.auto import auto
        inky = None
        try:
            inky = auto()
        except Exception as e:  # noqa: BLE001 - no EEPROM to read: assume the 13.3"
            log.info("No Inky EEPROM read (%s): taking it for the 13.3\"", e)
        if inky is None:
            from inky.inky_el133uf1 import Inky
            inky = Inky()
        self.inky, self.size = inky, (inky.width, inky.height)

    def show(self, img: Image.Image) -> None:
        img = inked(img)
        if self.simulate:
            img.save(self.simulate)
            log.info("Drew %s", self.simulate)
            return
        started = time.monotonic()
        # the picture has the inks' own colours only, so set_image's dithering (with saturation 0 its palette is
        # those very colours) leaves every pixel as it is
        self.inky.set_image(img, saturation=0.0)
        self.inky.show()
        log.info("Panel refreshed in %.0f s", time.monotonic() - started)


def fit(img: Image.Image, size: tuple, rotate: int = 0) -> Image.Image:
    """The picture at the panel's size: one standing as tall as the panel is wide is turned (as the firmware does),
    another size is scaled to fit on white."""
    img = img.convert("RGB")
    w, h = size
    if img.size == (h, w) and w != h:
        img = img.transpose(Image.Transpose.ROTATE_90)
    if img.size != (w, h):
        k = min(w / img.width, h / img.height)
        small = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.Resampling.LANCZOS)
        img = Image.new("RGB", (w, h), "white")
        img.paste(small, ((w - small.width) // 2, (h - small.height) // 2))
    if rotate == 180:
        img = img.transpose(Image.Transpose.ROTATE_180)
    return img


def inked(img: Image.Image) -> Image.Image:
    """Every pixel as the nearest of the panel's inks."""
    import numpy
    px = numpy.asarray(img.convert("RGB"), dtype=numpy.int32)
    best = numpy.full(px.shape[:2], 1 << 30, dtype=numpy.int32)
    nearest = numpy.zeros(px.shape[:2], dtype=numpy.uint8)
    for i, ink in enumerate(INKS):  # one ink at a time: a 13.3" picture stays a few MB on a small Pi
        dist = ((px - numpy.array(ink, dtype=numpy.int32)) ** 2).sum(axis=2)
        closer = dist < best
        best[closer], nearest[closer] = dist[closer], i
    return Image.fromarray(numpy.array(INKS, dtype=numpy.uint8)[nearest], "RGB")


def notice(size: tuple, title: str, lines: list) -> Image.Image:
    """A screen of words of its own (the server cannot be reached, or does not know the device)."""
    w, h = size
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)

    def font(px, bold=False):
        f = f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf"
        if os.path.exists(f):
            return ImageFont.truetype(f, px)
        try:
            return ImageFont.load_default(size=px)
        except TypeError:  # Pillow before 10.1
            return ImageFont.load_default()
    k = w / 800
    d.rectangle([0, 0, w, round(70 * k)], fill=(255, 0, 0))
    d.text((round(30 * k), round(16 * k)), title, font=font(round(34 * k), True), fill="white")
    y = round(110 * k)
    for line in lines:
        d.text((round(30 * k), y), line, font=font(round(24 * k)), fill="black")
        y += round(40 * k)
    d.text((round(30 * k), h - round(50 * k)), time.strftime("%a %d %b %H:%M") + f"  ·  trmnl-inky {__version__}",
           font=font(round(18 * k)), fill="black")
    return img


# ---- the buttons ------------------------------------------------------------------------------------------------------

class Buttons:
    """The Inky's buttons by gpiod: wait() sleeps until a press or the time is up. None of it when they cannot be
    had (no gpiod, the pins in use): then it only sleeps."""

    def __init__(self, enabled: bool = True):
        self.req, self.by_line, self.last = None, {}, 0  # last: when the press acted on was made (ns, the kernel's clock)
        if not enabled:
            return
        try:
            import gpiod
            import gpiodevice
            from gpiod.line import Bias, Direction, Edge
            chip = gpiodevice.find_chip_by_platform()
            self.by_line = {chip.line_offset_from_id(pin): name for name, pin in BUTTON_PINS.items()}
            setting = gpiod.LineSettings(direction=Direction.INPUT, bias=Bias.PULL_UP, edge_detection=Edge.FALLING,
                                         debounce_period=datetime.timedelta(milliseconds=20))
            self.req = chip.request_lines(consumer="trmnl-inky", config=dict.fromkeys(self.by_line, setting))
        except Exception as e:  # noqa: BLE001
            log.warning("Buttons not in use: %s", e)
            self.req = None

    def take(self):
        """A press made while it was busy (asking the server, drawing: 40 s on the 13.3"), to act on now: the last of
        them, or None. What a button does as it is let go (contacts bounce) within a second of the press acted on is
        no press."""
        got = None
        while self.req is not None and self.req.wait_edge_events(0):
            for ev in self.req.read_edge_events():
                if ev.timestamp_ns - self.last > 1_000_000_000 and ev.line_offset in self.by_line:
                    got, self.last = self.by_line[ev.line_offset], ev.timestamp_ns
        return got

    def wait(self, seconds: float):
        """The button pressed (A..D), or None when the time ran out."""
        end = time.monotonic() + max(1.0, seconds)
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            if self.req is None:
                time.sleep(min(left, 60))
                continue
            if self.req.wait_edge_events(min(left, 60)):
                for ev in self.req.read_edge_events():
                    if ev.line_offset in self.by_line and ev.timestamp_ns - self.last > 300_000_000:
                        self.last = ev.timestamp_ns
                        return self.by_line[ev.line_offset]


# ---- the device -------------------------------------------------------------------------------------------------------

class Device:
    def __init__(self, conf: dict, state: State, panel: Panel, buttons: Buttons):
        self.conf, self.state, self.panel, self.buttons = conf, state, panel, buttons
        self.mac = mac_address(conf)
        model, self.width, self.height = MODELS.get(panel.size, ("inky", *panel.size))
        self.model = conf.get("model") or model
        self.failures, self.told, self.logs = 0, None, []
        self.live = bool(conf.get("live", True))  # ask the server to say when the screen changes (rest)
        self.waited = False  # the server answered that question once: it has it

    # what it sends with every request, as the firmware does
    def headers(self, source="timer", function=None) -> dict:
        h = {"ID": self.mac, "FW-Version": __version__, "Model": self.model, "Width": str(self.width),
             "Height": str(self.height), "Refresh-Rate": str(self.state.get("refresh", 900)), "Update-Source": source,
             "USB-Connected": "true", "User-Agent": f"trmnl-inky/{__version__}", "Accept": "application/json"}
        if self.state.get("api_key"):
            h["Access-Token"] = self.state.get("api_key")
        r = rssi()
        if r is not None:
            h["RSSI"] = str(r)
        if function:
            h["Special-Function"] = function
        return h

    def url(self, path: str) -> str:
        return urllib.parse.urljoin(self.conf["server"] + "/", path.lstrip("/"))

    def request(self, path: str, headers: dict, body: dict = None, timeout: float = TIMEOUT) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        if data:
            headers = {**headers, "Content-Type": "application/json"}
        req = urllib.request.Request(self.url(path), data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                text = r.read(1024 * 1024)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                try:
                    msg = json.loads(e.read(65536)).get("message")
                except (ValueError, AttributeError):
                    msg = None
                raise Gone(msg or "The server does not know this device") from None
            raise
        try:
            out = json.loads(text or b"{}")
        except ValueError:
            raise ValueError(f"{path}: not JSON (a sign-in page in the way?)") from None
        if not isinstance(out, dict):
            raise ValueError(f"{path}: an answer that is not an object")
        if out.get("status") in (404, "404"):
            raise Gone(out.get("message") or "The server does not know this device")
        return out

    def picture(self, url: str) -> Image.Image:
        req = urllib.request.Request(self.url(url), headers={"User-Agent": f"trmnl-inky/{__version__}", "ID": self.mac,
                                                               "Access-Token": self.state.get("api_key", "")})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read(MAX_PICTURE + 1)
        if len(body) > MAX_PICTURE:
            raise ValueError("picture too large")
        img = Image.open(io.BytesIO(body))
        img.load()
        return img

    def show(self, url: str, filename: str = None, pressed: bool = False) -> None:
        """Draws the picture, unless the screen has it already (the same filename)."""
        if filename and filename == self.state.get("filename"):
            log.info("Unchanged: %s%s", filename, " (a press got the screen it shows: a playlist of one, or held)" if pressed else "")
            return
        img = self.picture(url)
        self.panel.show(fit(img, self.panel.size, self.conf["rotate"]))
        self.state.set(filename=filename or None, notice=None)

    def tell(self, title: str, lines: list) -> None:
        """A notice on the panel, once for the same words (each refresh is 40 s of a panel that wears)."""
        key = json.dumps([title, lines])
        if self.state.get("notice") == key:
            return
        self.panel.show(fit(notice(self.panel.size, title, lines), self.panel.size, self.conf["rotate"]))
        self.state.set(notice=key, filename=None)

    def setup(self) -> None:
        log.info("Asking %s for a key as %s (%s)", self.conf["server"], self.mac, self.model)
        out = self.request("/api/setup", self.headers())
        if not out.get("api_key"):
            raise ValueError(out.get("message") or "/api/setup gave no key")
        self.state.set(api_key=out["api_key"], friendly_id=out.get("friendly_id"), filename=None)
        log.info("Set up: code %s (the next look shows it)", out.get("friendly_id"))

    def look(self, source="timer", function=None) -> int:
        """One look: the next picture. The seconds until the next."""
        if not self.state.get("api_key"):
            self.setup()
        try:
            out = self.request("/api/display", self.headers(source, function))
        except Gone:
            log.info("The server does not know this key: setting up again")
            self.setup()
            out = self.request("/api/display", self.headers(source, function))
        rate = int(out.get("refresh_rate") or 900)
        self.state.set(refresh=rate)
        if out.get("reset_firmware"):
            log.info("Told to reset: the key is dropped")
            self.state.set(api_key=None, friendly_id=None, filename=None)
            return 5
        if out.get("image_url"):
            self.show(out["image_url"], out.get("filename"), source == "button")
        self.send_logs()
        return max(30, rate)

    def send_logs(self) -> None:
        if not self.logs:
            return
        try:
            self.request("/api/log", self.headers(), {"logs": self.logs[-20:]})
            self.logs = []
        except Exception as e:  # noqa: BLE001
            log.info("Log not sent: %s", e)

    def failed(self, e: Exception) -> int:
        """Something went wrong: kept for the server's log, shown after three tries in a row, retried later."""
        self.failures += 1
        text = str(e) or e.__class__.__name__
        log.warning("Try %d: %s", self.failures, text)
        self.logs = (self.logs + [{"log_message": text[:300], "creation_timestamp": int(time.time()), "level": "error"}])[-20:]
        host = urllib.parse.urlsplit(self.conf["server"]).netloc
        wait = RETRY[min(self.failures, len(RETRY)) - 1]
        if isinstance(e, Gone):
            self.tell("Not paired", [text[:70], text[70:140], "", f"Server: {host}", f"Device: {self.mac}",
                                     f"Trying again every {RETRY[-1] // 60} minutes"])
            return RETRY[-1]
        if self.failures >= 3:
            self.tell("Can't reach the server", [f"{host}", text[:70], "",
                                                 f"Device: {self.mac}", "Trying again every few minutes"])
        return wait

    def ok(self) -> None:
        self.failures = 0

    def run(self, once: bool = False) -> None:
        source, function = "boot", None
        while True:
            try:
                wait = self.look(source, function)
                self.ok()
            except (Gone, OSError, ValueError, urllib.error.URLError, socket.timeout) as e:
                wait = self.failed(e)
            if once:
                return
            pressed = self.buttons.take()  # pressed while it was busy: at once
            if pressed is None:
                pressed = self.rest(wait)
            source, function = ("timer", None) if pressed is None else self.pressed(pressed)

    def rest(self, seconds: float):
        """Until the next look: the button pressed (A..D), or None when the time ran out. Meanwhile the server is
        asked to say when the screen changes (one question held open at a time, on a thread of its own so a press
        is never kept waiting), and a changed screen is drawn as it comes."""
        end = time.monotonic() + max(1.0, seconds)
        asked, got, again = None, {}, 0.0
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            ask = self.live and self.failures == 0 and self.state.get("api_key") and self.state.get("filename")
            if not ask:
                return self.buttons.wait(left)
            if asked is None and time.monotonic() >= again and left > 5:
                got = {}
                asked = threading.Thread(target=self.changed, args=(min(LIVE_HOLD, int(left)), got), daemon=True)
                asked.start()
            pressed = self.buttons.wait(1)
            if pressed is not None:
                return pressed  # (a question still open gives way at the server to the next one)
            if asked is not None and not asked.is_alive():
                asked = None
                if got.get("gone"):
                    return None  # the server no longer knows the key: the next look sets up again
                if got.get("failed"):
                    again = time.monotonic() + LIVE_RETRY
                elif got.get("image_url"):
                    try:
                        self.show(got["image_url"], got.get("filename"))
                    except (OSError, ValueError, urllib.error.URLError, socket.timeout) as e:
                        log.warning("The changed screen could not be drawn: %s", e)
                        again = time.monotonic() + LIVE_RETRY

    def changed(self, hold: int, got: dict) -> None:
        """Asks the server whether the screen changed, held open for `hold` seconds: got = {image_url, filename} when
        it did, {failed} when the server could not be reached, {gone} when it no longer knows the key. A server
        that does not have the question at all (not the start page) is not asked again."""
        q = urllib.parse.urlencode({"have": self.state.get("filename") or "", "timeout": hold})
        try:
            out = self.request(f"/api/trmnl/wait?{q}", self.headers("wait"), timeout=hold + TIMEOUT)
        except Gone as e:
            if self.waited:  # it answered before: the device was removed since
                got["gone"] = True
            else:
                log.info("This server does not say when a screen changes (%s): looking at the refresh rate alone", e)
                self.live = False
            return
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 405, 501) and not self.waited:
                log.info("This server does not say when a screen changes (HTTP %d): looking at the refresh rate alone", e.code)
                self.live = False
            else:
                got["failed"] = True
            return
        except (OSError, ValueError, urllib.error.URLError, socket.timeout) as e:
            log.debug("Waiting for a change: %s", e)
            got["failed"] = True
            return
        self.waited = True
        if out.get("changed") and out.get("image_url"):
            log.info("The screen changed: %s", out.get("filename"))
            got.update(image_url=out["image_url"], filename=out.get("filename"))

    def pressed(self, button: str):
        """What a press asks the server: the next screen, or one of the firmware's special functions."""
        what = self.conf["buttons"].get(button, "next")
        log.info("Button %s: %s", button, what)
        if what == "next":
            return "button", None
        if what == "function":  # the device's own button function, as a double press of the TRMNL's
            return "button", "true"
        return "button", what


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="A TRMNL device on a Raspberry Pi with an Inky Impression")
    ap.add_argument("--config", default=os.environ.get("TRMNL_CONFIG", CONFIG))
    ap.add_argument("--state", default=os.environ.get("STATE_DIRECTORY", STATE))
    ap.add_argument("--once", action="store_true", help="one look, then stop")
    ap.add_argument("--simulate", metavar="PNG", help="no panel: write what it would show to this file")
    ap.add_argument("--forget", action="store_true", help="drop the key: set up and pair again")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(levelname)s %(message)s", stream=sys.stdout)
    state = State(a.state)
    if a.forget:
        state.set(api_key=None, friendly_id=None, filename=None, notice=None)
        print("Key dropped: the device sets up again and shows a new code to pair")
        return
    conf = settings(a.config)
    dev = Device(conf, state, Panel(a.simulate), Buttons(enabled=not a.simulate and conf.get("use_buttons", True)))
    log.info("trmnl-inky %s: %s, as %s %dx%d, server %s", __version__, dev.mac, dev.model, dev.width, dev.height, conf["server"])
    dev.run(once=a.once)


if __name__ == "__main__":
    main()
