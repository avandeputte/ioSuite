"""Tesserae's own address (iostart/tesserae/public.py): the name it has behind a reverse proxy, in the app's page and in
Tesserae's own settings before it starts."""
import json

import pytest

from iostart.tesserae import api, client, config, public


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    given = {"TESSERAE_OWN_ADDRESS": "", "TESSERAE_ADDRESS": ""}
    monkeypatch.setattr(config, "live", lambda name, default="": given.get(name, default))
    return given


def settings(home_dir):
    return json.loads((home_dir / "data" / "core" / "settings.json").read_text())


def test_the_address_is_the_one_people_are_sent_to(home, tmp_path):
    assert public.address() == ""
    home["TESSERAE_OWN_ADDRESS"] = " https://dash.example.com/ "
    assert public.address() == "https://dash.example.com" and api.address() == "https://dash.example.com"
    home["TESSERAE_OWN_ADDRESS"] = "dash.example.com"   # not an address a link can take
    assert public.address() == ""


def test_tesserae_is_told_before_it_starts_and_keeps_the_rest_of_its_settings(home, tmp_path):
    f = tmp_path / "data" / "core" / "settings.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"app": {"session_secret_secret": "s", "timezone": "system"}, "auth": {"x": 1}}))
    assert public.point() == "" and not public.due()
    home["TESSERAE_OWN_ADDRESS"] = "https://dash.example.com"
    assert public.due()   # a Tesserae that runs is started again for it
    assert public.point() == "https://dash.example.com" and not public.due()
    assert settings(tmp_path) == {"app": {"session_secret_secret": "s", "timezone": "system", "public_url": "https://dash.example.com"}, "auth": {"x": 1}}
    home["TESSERAE_OWN_ADDRESS"] = ""
    assert public.due() and public.point() == "" and "public_url" not in settings(tmp_path)["app"]


def test_one_typed_in_tesserae_itself_is_left_alone(home, tmp_path):
    f = tmp_path / "data" / "core" / "settings.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"app": {"public_url": "https://typed.example.com"}}))
    assert public.point() == "https://typed.example.com"
    assert settings(tmp_path)["app"]["public_url"] == "https://typed.example.com"


def test_a_tesserae_not_set_up_yet_and_one_elsewhere(home, tmp_path):
    home["TESSERAE_OWN_ADDRESS"] = "https://dash.example.com"
    assert public.point() == "https://dash.example.com"   # no settings yet: it finds the address as it first starts
    assert settings(tmp_path) == {"app": {"public_url": "https://dash.example.com"}}
    home["TESSERAE_ADDRESS"] = "http://192.168.1.9:8765"
    assert client.elsewhere() and not public.due() and public.point() == ""
    assert api.address() == "https://dash.example.com"   # the name people use still wins for the link


def test_settings_that_cannot_be_read_do_not_start_it_over_and_over(home, tmp_path):
    f = tmp_path / "data" / "core" / "settings.json"
    f.parent.mkdir(parents=True)
    f.write_text("not json")
    home["TESSERAE_OWN_ADDRESS"] = "https://dash.example.com"
    assert public.point() == "" and not public.due() and f.read_text() == "not json"
