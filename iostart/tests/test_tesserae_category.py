"""The suite's own heading in Tesserae's widget picker (iostart/tesserae/category.py)."""
import io
import json
import tarfile

import pytest

from iostart.tesserae import category, config, program, widgets

PICKER = '''CATEGORIES: list[tuple[str, str]] = [
    ("time", "Time & dates"),
]
'''
SCHEMA = '{"category": {"enum": ["time", "plans", "weather", "utility"]}}'


@pytest.fixture
def source(tmp_path, monkeypatch):
    given = {"TESSERAE_ADDRESS": ""}
    monkeypatch.setattr(config, "live", lambda name, default="": given.get(name, default))
    monkeypatch.setattr(program, "source", lambda version=None: tmp_path)
    monkeypatch.setitem(category._state, "on", False)
    (tmp_path / "app").mkdir()
    (tmp_path / "schema").mkdir()
    (tmp_path / "app" / "widget_picker.py").write_text(PICKER)
    (tmp_path / "schema" / "plugin.schema.json").write_text(SCHEMA)
    return given


def plugin(name):
    with tarfile.open(fileobj=io.BytesIO(widgets.archive(name, {"url": "http://x"}))) as tar:
        names = tar.getnames()
        assert names.count(f"{name}/plugin.json") == 1
        return json.load(tar.extractfile(f"{name}/plugin.json"))


def test_the_heading_is_put_first_in_the_picker_and_allowed_by_the_schema_once(source, tmp_path):
    assert category.point() and category.on()
    first = (tmp_path / "app" / "widget_picker.py").read_text()
    assert first.index('("iosuite", "ioSuite")') < first.index('("time"')
    assert json.loads((tmp_path / "schema" / "plugin.schema.json").read_text())["category"]["enum"][0] == "iosuite"
    assert category.point() and (tmp_path / "app" / "widget_picker.py").read_text() == first   # found done, not done twice
    assert plugin("iosuite_tasks")["category"] == "iosuite" and plugin("iosuite_month")["category"] == "iosuite"


def test_a_tesserae_that_is_not_as_known_or_runs_elsewhere_keeps_its_own_subjects(source, tmp_path):
    before = widgets.stamp("iosuite_tasks")
    (tmp_path / "schema" / "plugin.schema.json").write_text('{"category": {"enum": ["other"]}}')
    assert not category.point() and not category.on()
    assert plugin("iosuite_tasks")["category"] == "plans" and widgets.stamp("iosuite_tasks") == before
    (tmp_path / "schema" / "plugin.schema.json").write_text(SCHEMA)
    source["TESSERAE_ADDRESS"] = "http://tesserae.example.com:8765"
    assert not category.point() and SCHEMA == (tmp_path / "schema" / "plugin.schema.json").read_text()
    source["TESSERAE_ADDRESS"] = ""
    assert category.point() and widgets.stamp("iosuite_tasks") != before   # so the widgets are installed again under it
