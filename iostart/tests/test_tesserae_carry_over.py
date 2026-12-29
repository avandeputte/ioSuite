"""tools/tesserae_into_start.py: what the app ioTesserae had (Tesserae's folder, its three secrets, its settings, its
place in the suite's list) is where the start page keeps it now."""
import importlib.util
from pathlib import Path

import pytest

from iosuite_shared import config as machine, credentials, db as shared, suite
from iostart.tesserae import keys


@pytest.fixture()
def tool(monkeypatch):
    spec = importlib.util.spec_from_file_location("tesserae_into_start", Path(__file__).resolve().parents[2] / "tools" / "tesserae_into_start.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(machine, "load_file", lambda path=None: None)   # the tests' own machine settings stand
    monkeypatch.setattr(shared, "init", lambda: None)
    return m


def test_the_folder_the_secrets_the_settings_and_the_tile_are_carried_over(client, tool, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(machine, "DATA_DIR", tmp_path)
    old, new = tmp_path / "iotesserae", tmp_path / "iostart" / "tesserae"
    (old / "data" / "core").mkdir(parents=True)
    (old / "data" / "core" / "settings.json").write_text("{}")
    (new / "data").mkdir(parents=True)          # the newer start page began one of its own since
    credentials.declare("iotesserae", [{"name": n, "label": n} for n in tool.KEYS])
    credentials.put("iotesserae", "admin_password", "the-old-one")
    credentials.put("iotesserae", "weather_key", "k" * 24)
    credentials.put("iostart", keys.PASSWORD, "made-since")
    shared.set_setting("OWN_ADDRESS", "https://dash.example.com", "iotesserae")
    shared.set_setting("WEATHER", "0", "iotesserae")
    shared.set_setting("TESSERAE_WEATHER", "1", "iostart")   # set on the start page since: stays
    suite.register("iotesserae", "ioTesserae", url="https://home.example.com/tesserae", version="1.0", admin_tool=True)

    assert tool.main([]) == 0                      # without --write it only says
    assert "would: move" in capsys.readouterr().out and old.is_dir() and credentials.get("iostart", keys.PASSWORD) == "made-since"

    assert tool.main(["--write"]) == 0
    assert not old.exists() and (new / "data" / "core" / "settings.json").exists()
    aside = [p for p in new.parent.iterdir() if p.name.startswith("tesserae.set-aside-")]
    assert len(aside) == 1 and (aside[0] / "data").is_dir()                        # set aside, not deleted
    assert credentials.get("iostart", keys.PASSWORD) == "the-old-one" and credentials.get("iostart", keys.WEATHER) == "k" * 24
    mine = shared.settings_of("iostart")
    assert mine["TESSERAE_OWN_ADDRESS"] == "https://dash.example.com" and mine["TESSERAE_WEATHER"] == "1"
    assert "iotesserae" not in {a["app"] for a in suite.apps()}

    assert tool.main(["--write"]) == 0             # again: nothing left
    assert "Nothing to carry over" in capsys.readouterr().out


def test_a_tesserae_that_still_runs_is_not_moved(client, tool, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(machine, "DATA_DIR", tmp_path)
    (tmp_path / "iotesserae" / "data").mkdir(parents=True)
    monkeypatch.setattr(tool, "running", lambda home: 4242 if home.name == "iotesserae" else None)
    assert tool.main(["--write"]) == 1 and (tmp_path / "iotesserae" / "data").is_dir()
    assert "Stop the suite first" in capsys.readouterr().err
