"""ioPix's photos for a Tesserae widget (widgets_src/iosuite_photos): one photo for a cell of a dashboard, and the
albums to choose from.

A photo is picked as the start page picks one for a wall or an e-ink screen: from ioPix's tile for the source asked
(rediscover, on this day, an album or a smart album), the ones of the cell's shape first, and not one of the last
shown again while there are others. ioPix is read as the suite's reader of this app, so it is what every member of
the family may see, without the photos kept out of memories and walls. The photo goes to the widget inside the
answer, made no larger than the cell needs: what draws it may be a browser that cannot reach ioPix.
"""
import base64
import io
import logging
import random
import re
import threading
from urllib.parse import urlencode

from iosuite_shared import links

from iostart.tesserae import config

log = logging.getLogger("iostart.tesserae.photos")
PROVIDER = "iopix"
SOURCE = re.compile(r"rediscover|onthisday|(album|smart):\d{1,12}")
SEEN = 12           # the last photos shown, per source: not again while there are others
LARGEST = 2400      # the longest side sent, whatever the cell asks
_seen: dict = {}
_lock = threading.Lock()


def sources() -> list:
    """[{value, label}] for the widget's choice: the two kinds every library has, then its albums and smart albums."""
    out = [{"value": "rediscover", "label": "Rediscover: from the whole library"},
           {"value": "onthisday", "label": "On this day, in earlier years"}]
    if not links.available(PROVIDER):
        return out
    try:
        got = links.json(config.APP, PROVIDER, "/api/suite/tile?kind=albums", timeout=20)
    except Exception as e:  # noqa: BLE001  it is away: the two kinds are still there to choose
        log.warning("photos: ioPix's albums: %s", e)
        return out
    out += [{"value": f"album:{a['id']}", "label": f"Album: {a['name']}" + (f" ({a['n']})" if a.get("n") else "")}
            for a in got.get("albums") or [] if a.get("id") and a.get("name")]
    out += [{"value": f"smart:{s['id']}", "label": f"Smart album: {s['name']}"} for s in got.get("smart") or [] if s.get("id") and s.get("name")]
    return out


def _size(query: dict) -> tuple[int, int]:
    def n(v):
        try:
            return max(0, min(int(float(v)), 8000))
        except (TypeError, ValueError):
            return 0
    return n(query.get("w")), n(query.get("h"))


def choose(items: list, source: str, w: int, h: int) -> dict:
    """One of the items: of the cell's shape and not shown lately, else not shown lately, else of its shape, else any."""
    with _lock:
        seen = _seen.setdefault(source, [])
        fits = lambda x: not (w and h and x.get("w") and x.get("h")) or (x["w"] >= x["h"]) == (w >= h)  # noqa: E731
        new = [x for x in items if str(x["id"]) not in seen]
        pool = [x for x in new if fits(x)] or new or [x for x in items if fits(x)] or items
        one = random.choice(pool)
        seen[:] = ([s for s in seen if s != str(one["id"])] + [str(one["id"])])[-SEEN:]
        return one


def _smaller(body: bytes, w: int, h: int) -> tuple[bytes, int, int]:
    """(JPEG, width, height): the photo upright, no larger than covers the cell (or LARGEST)."""
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(body)))
    img = img.convert("RGB") if img.mode != "RGB" else img
    if w and h:
        k = max(w / img.width, h / img.height)          # as large as fills the cell
        want = (max(1, round(img.width * k)), max(1, round(img.height * k)))
    else:
        want = img.size
    k = min(1.0, LARGEST / max(want), max(img.size) / max(want))   # never made larger than it is
    want = (max(1, round(want[0] * k)), max(1, round(want[1] * k)))
    if want != img.size:
        img = img.resize(want, Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue(), img.width, img.height


def pick(query: dict) -> dict:
    """{id, kind, year, yearsAgo, w, h, image (a data: address), error}: a photo for a cell of w by h."""
    source = str(query.get("source") or "rediscover")
    source = source if SOURCE.fullmatch(source) else "rediscover"
    w, h = _size(query)
    if not links.available(PROVIDER):
        return {"error": "ioPix is not one of this suite's apps"}
    try:
        q = urlencode({"tz": config.TZ or "", "kind": source, "n": 24})
        tile = links.json(config.APP, PROVIDER, f"/api/suite/tile?{q}", timeout=30)
        items = [x for x in tile.get("items") or [] if x.get("id") is not None]
        if not items:
            return {"error": "ioPix has no photos to show here"}
        one = choose(items, source, w, h)
        with links.get(config.APP, PROVIDER, f"/api/suite/items/photo/{one['id']}/image?p=preview", timeout=60, accept="image/*") as r:
            body = r.read()
        jpeg, pw, ph = _smaller(body, w, h)
    except Exception as e:  # noqa: BLE001  it is away, or the file is one Pillow cannot read
        log.warning("photos: %s", e)
        return {"error": f"ioPix does not answer ({e})"}
    return {"id": one["id"], "kind": tile.get("kind") or source, "year": one.get("year"), "yearsAgo": one.get("yearsAgo"),
            "w": pw, "h": ph, "image": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode(), "error": ""}
