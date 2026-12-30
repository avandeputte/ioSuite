"""Approximate dates: a photo whose day (or month, or year) nobody knows, like an old print scanned decades later.

A photo has one full date (pix_photos.taken_at), and so do EXIF and IPTC, so it keeps a full placeholder date where a
full date is required: the 1st of January of the year, or the 1st of the month. How much of it is true is stored
beside the date (pix_photos.taken_precision), and said in the sidecar the way IPTC Core allows: XMP
photoshop:DateCreated (which may be cut short) holds only the known part, "1992" or "1992-05", and is left out when
nothing is known; programs that read IPTC Core see the honest date.

An unknown date keeps the photo's date as it is (where it sorts now), only marked as unknown; that mark is the
library's alone, as no standard field says it.
"""
import re
from iosuite_shared.errors import Invalid

LEVELS = {"month": 1, "year": 2, "unknown": 3}  # pix_photos.taken_precision and the index's photos.dprec; NULL = an exact date
NAMES = {v: k for k, v in LEVELS.items()}
CHOICES = ("exact", *LEVELS)


def of_date_created(value) -> str:
    """The precision a sidecar's photoshop:DateCreated says: "year" for "1992", "month" for "1992-05" (or
    "1992:05", as exiftool prints it), None for a full date or none."""
    v = str(value or "").strip()
    if re.fullmatch(r"\d{4}", v):
        return "year"
    if re.fullmatch(r"\d{4}[-:]\d{2}", v):
        return "month"
    return None


def placeholder(precision: str, taken: str):
    """The full date written for a photo of this precision whose date (or the known part of it) is `taken`
    ("YYYY-MM-DDTHH:MM:SS", or just "YYYY" / "YYYY-MM"). None when there is no date to go on."""
    if not taken or not re.match(r"^\d{4}", taken):
        return None
    y, m = taken[:4], (taken[5:7] if re.match(r"^\d{4}-\d{2}", taken) else "01")
    if precision == "year":
        return f"{y}-01-01T00:00:00"
    if precision == "month":
        return f"{y}-{m}-01T00:00:00"
    return taken[:19] if len(taken) >= 19 else None  # exact or unknown: the date stays as it is


def xmp_date(precision: str, taken: str):
    """photoshop:DateCreated for this precision: the known part only, "" (removed) when nothing is known, None when
    there is nothing to write (an exact date with no date given)."""
    if precision == "unknown":
        return ""
    if not taken:
        return None
    return {"year": taken[:4], "month": taken[:7]}.get(precision, taken[:19])


def prepare(photos: list, precision: str, known: str, ch: dict, per_photo: dict, now: dict):
    """Fill an edit (ch, and per_photo {id: {taken}}) that sets this precision on these photos [{id, path}]: the
    precision itself and each photo's full placeholder date, from the part `known` ("YYYY", "YYYY-MM", a full date,
    or "") with the rest from the photo's own date in `now` {id: taken}. Invalid when a year or month is asked for a
    photo with no date and none was given."""
    ch["date_precision"] = precision
    ch.pop("taken", None)
    for p in photos:
        own = now.get(p["id"]) or ""
        given = known + own[len(known):] if known else own  # the known part given, the rest from the photo's date
        t = placeholder(precision, given if len(given) >= 19 else known)
        if t:
            per_photo[p["id"]] = {"taken": t}
        elif precision in ("year", "month"):
            raise Invalid("Give the year: the photo has no date to take it from")
