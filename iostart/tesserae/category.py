"""The suite's widgets under a heading of their own, "ioSuite", in the widget picker of Tesserae's page editor.

Tesserae's picker groups widgets by a fixed list of subjects written in its code (app/widget_picker.py), and its
manifest schema refuses a widget that names any other (schema/plugin.schema.json). So, for the Tesserae this machine
runs, before it starts:

    point()   adds the subject to that list (first) and to the schema's choices; done once per program, and found
              done at the next start
    on()      whether both are in place: only then do the suite's widgets name it (widgets.archive), else each keeps
              the subject of Tesserae's it fits best, as with a Tesserae that runs elsewhere

The catalog of community widgets (Browse catalog) has subjects of its own, from the catalog's index: the suite's
widgets are not in that catalog, so nothing changes there.
"""
import logging

from iostart.tesserae import config, program

log = logging.getLogger("iostart.tesserae.category")
ID, LABEL = "iosuite", "ioSuite"
# (file in Tesserae's source, the text as shipped: once in the file, the text with the subject in it)
CHANGES = (
    ("app/widget_picker.py", 'CATEGORIES: list[tuple[str, str]] = [\n', f'CATEGORIES: list[tuple[str, str]] = [\n    ("{ID}", "{LABEL}"),\n'),
    ("schema/plugin.schema.json", '"enum": ["time", "plans", "weather",', f'"enum": ["{ID}", "time", "plans", "weather",'),
)
_state = {"on": False}


def point() -> bool:
    """Put the subject into Tesserae's two files (see above). True when both have it."""
    done = 0
    if not (config.live("TESSERAE_ADDRESS") or "").strip():
        for path, shipped, wanted in CHANGES:
            try:
                f = program.source() / path
                text = f.read_text(encoding="utf-8")
                if wanted not in text:
                    if text.count(shipped) != 1:
                        log.warning("category: Tesserae's %s is not as this version of the suite knows it", path)
                        break
                    f.write_text(text.replace(shipped, wanted), encoding="utf-8")
                done += 1
            except OSError as e:
                log.warning("category: %s: %s", path, e)
                break
    _state["on"] = done == len(CHANGES)
    if _state["on"]:
        log.info("category: the suite's widgets are under %s in Tesserae's picker", LABEL)
    return _state["on"]


def on() -> bool:
    return _state["on"]
