"""Photos kept out of what ioPix brings up by itself: On this day, Rediscover, and the photos of the start page, its
wall displays (the wall page, the Tab5 and 7B displays, the ioWall tablets) and the TRMNL screens, which all pick
through /api/random and the suite tile. Those picks add surface=1 to their filters; browsing, search and albums never
do, so the photos stay everywhere else.

The rules are the family's, one list for everyone (the photos are all the family's), set by an admin in Settings ›
Display › Memories and walls and kept as one setting (NOT_SURFACED, byApp): {tags: [tag id], people: [tag id],
ranges: [[from, to]]} with days as YYYY-MM-DD, both ends included. A tag counts with the tags under it; a person counts
whether named on a face or tagged.
"""
import hashlib
import json
import re

from iopix import config

SETTING = "NOT_SURFACED"
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX = 200  # of each kind: far more than anyone keeps


def _ids(v) -> list[int]:
    out = []
    for x in v if isinstance(v, list) else []:
        try:
            if int(x) > 0 and int(x) not in out:
                out.append(int(x))
        except (TypeError, ValueError):
            pass
    return out[:MAX]


def clean(value) -> dict:
    """The rules as they are kept: unknown keys dropped, ids as numbers, each range in order with valid days."""
    d = value if isinstance(value, dict) else {}
    ranges = []
    for r in d.get("ranges") if isinstance(d.get("ranges"), list) else []:
        if isinstance(r, (list, tuple)) and len(r) == 2 and all(isinstance(x, str) and DAY.match(x) for x in r):
            lo, hi = sorted(r)
            if [lo, hi] not in ranges:
                ranges.append([lo, hi])
    return {"tags": _ids(d.get("tags")), "people": _ids(d.get("people")), "ranges": ranges[:MAX]}


def rules() -> dict:
    try:
        return clean(json.loads(config.live(SETTING, "") or "{}"))
    except ValueError:
        return clean({})


def key() -> str:
    """Changes when the rules do: part of the cache keys (and ETags) of answers filtered with surface=1."""
    return hashlib.blake2b(json.dumps(rules(), sort_keys=True).encode(), digest_size=6).hexdigest()


def clauses() -> list[str]:
    """SQL over photos that leaves the excluded ones out (ids and days checked above, so safe to inline)."""
    r = rules()
    out = []
    tags = r["tags"] + r["people"]
    if tags:
        ids = ",".join(map(str, tags))
        out.append(f"id NOT IN (SELECT photo_id FROM photo_tags WHERE tag_id IN (SELECT tag FROM tag_closure WHERE anc IN ({ids})))")
    if r["people"]:
        out.append(f"id NOT IN (SELECT photo_id FROM faces WHERE kind = 'confirmed' AND tag_id IN ({','.join(map(str, r['people']))}))")
    for lo, hi in r["ranges"]:
        out.append(f"(day IS NULL OR day NOT BETWEEN '{lo}' AND '{hi}')")
    return out
