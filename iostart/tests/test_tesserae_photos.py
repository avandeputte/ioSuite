"""ioPix's photos for Tesserae: a photo for a cell of a dashboard inside the answer, and the albums to choose from."""
import base64
import io

import pytest
from PIL import Image

from iosuite_shared import links

from iostart.tesserae import config, photos, weather


def _jpeg(w, h):
    out = io.BytesIO()
    Image.new("RGB", (w, h), "#336699").save(out, "JPEG")
    return out.getvalue()


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture()
def pix(client, monkeypatch):
    """ioPix as the suite's reader gets it: wide photos 1 and 2, tall photo 3; `asked` has the paths."""
    asked = []
    items = [{"id": 1, "year": 2021, "w": 4000, "h": 3000}, {"id": 2, "year": 2019, "w": 4000, "h": 3000}, {"id": 3, "year": 2020, "w": 3000, "h": 4000}]

    def json(reader, provider, path, **kw):
        asked.append(path)
        if "kind=albums" in path:
            return {"kind": "albums", "albums": [{"id": 4, "name": "Holidays", "n": 12}, {"id": 5, "name": "", "n": 1}], "smart": [{"id": 9, "name": "The dog"}]}
        return {"kind": "onthisday" if "onthisday" in path else "rediscover", "items": items}

    def get(reader, provider, path, **kw):
        asked.append(path)
        return _Answer(_jpeg(3000, 4000) if "/photo/3/" in path else _jpeg(4000, 3000))

    monkeypatch.setattr(config, "TZ", "")
    monkeypatch.setattr(links, "available", lambda provider: True)
    monkeypatch.setattr(links, "json", json)
    monkeypatch.setattr(links, "get", get)
    photos._seen.clear()
    yield asked
    photos._seen.clear()


def test_a_photo_of_the_cells_shape_no_larger_than_it_needs(pix):
    p = photos.pick({"source": "rediscover", "w": "600", "h": "800"})
    assert p["id"] == 3 and p["year"] == 2020 and p["error"] == "" and (p["w"], p["h"]) == (600, 800)
    assert pix == ["/api/suite/tile?tz=&kind=rediscover&n=24", "/api/suite/items/photo/3/image?p=preview"]
    img = Image.open(io.BytesIO(base64.b64decode(p["image"].split(",", 1)[1])))
    assert p["image"].startswith("data:image/jpeg;base64,") and img.size == (600, 800)
    wide = photos.pick({"source": "rediscover", "w": "1600", "h": "480"})         # a wide strip: the photo covers it
    assert wide["id"] in (1, 2) and (wide["w"], wide["h"]) == (1600, 1200)
    assert max(photos.pick({"w": "8000", "h": "6000"})["w"], 1) <= photos.LARGEST


def test_not_the_same_photo_again_while_there_are_others(pix):
    got = [photos.pick({"w": "800", "h": "480"})["id"] for _ in range(3)]
    assert sorted(got) == [1, 2, 3] and got[2] == 3          # the two wide ones first, then the one left
    assert photos.pick({"w": "800", "h": "480"})["id"] in (1, 2)      # all were shown: one of its shape again


def test_the_source_is_one_ioPix_knows(pix):
    photos.pick({"source": "album:4"})
    photos.pick({"source": "drop table"})
    assert photos.pick({"source": "onthisday"})["kind"] == "onthisday"
    kinds = [p.split("kind=")[1].split("&")[0] for p in pix if "/tile?" in p]
    assert kinds == ["album%3A4", "rediscover", "onthisday"]


def test_the_albums_to_choose_from(pix, monkeypatch):
    assert [s["value"] for s in photos.sources()] == ["rediscover", "onthisday", "album:4", "smart:9"]
    assert photos.sources()[2]["label"] == "Album: Holidays (12)"
    monkeypatch.setattr(links, "available", lambda provider: False)
    assert [s["value"] for s in photos.sources()] == ["rediscover", "onthisday"]
    assert "ioPix" in photos.pick({})["error"]


def test_no_photos_or_no_answer_is_said(pix, monkeypatch):
    monkeypatch.setattr(links, "json", lambda *a, **kw: {"kind": "rediscover", "items": []})
    assert photos.pick({})["error"] == "ioPix has no photos to show here"

    def away(*a, **kw):
        raise RuntimeError("iopix does not answer")
    monkeypatch.setattr(links, "json", away)
    assert "does not answer" in photos.pick({})["error"] and [s["value"] for s in photos.sources()] == ["rediscover", "onthisday"]


def test_the_address_has_the_suites_key(client, pix):
    k = weather.key()
    client.cookies.clear()
    assert client.get(f"/api/tesserae/widget/{k}/photo?w=800&h=480").json()["id"] in (1, 2)
    assert len(client.get(f"/api/tesserae/widget/{k}/photo-sources").json()["sources"]) == 4
    assert client.get("/api/tesserae/widget/not-the-key/photo").status_code == 404
    assert client.get("/api/tesserae/widget/not-the-key/photo-sources").status_code == 404
