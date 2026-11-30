"""Writes docs/docs/reference/configuration.md from ioPix's app.json, so the page lists exactly the settings the
program has, with their defaults and hints. Run by build.sh before MkDocs; the page is not kept in git."""
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = json.loads((HERE.parent / "iopix" / "app.json").read_text())
OUT = HERE / "docs" / "docs" / "reference" / "configuration.md"

INTRO = """# Configuration

ioPix has no file of settings. The machine's one file (`config.env` in the program folder) says how to reach the
Shared ioSuite database and which apps run there; everything else is kept in that database. ioPix's admins change its
settings under **Settings** (Display, Editing, Library, AI and This app), suite admins every app's under
**Settings › Apps › All settings**, or from a shell in the program folder. A change takes hold at once, except for the
few the screen marks, which apply when the app starts again.

```sh
iosuite settings iopix                                     # what may be set, with the value stored now
iosuite set iopix PUBLIC_URL https://photos.example.com    # no value: back to the default
```

The suite's own settings (its address, the time zone, the three ports, the database connection) are in the ioSuite
guide's [Configuration](https://iosuite.iothing.net/docs/reference/configuration/).

## Every setting

| Setting | Default | Meaning |
| --- | --- | --- |
"""

OUTRO = """
Passwords and keys are not settings: the password of a digiKam database on MariaDB (Settings › Library › digiKam
database) and the Google keys (Settings › Display › Map provider) are kept with the suite's keys and tokens, written and
never shown back.
"""


def cell(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def main():
    rows = [
        "| `PUBLIC_URL`, `SYNC_URL`, `MCP_URL` | | an address of its own for the pages, for devices and for MCP clients (`https://photos.example.com`), beside its folder `/pix/` at the suite's address |",
        "| `DATA_DIR` | | where ioPix writes on its own. Empty: `iopix/` in the machine's data folder |",
        "| `DB_NAME` | `iopix` | the name of its database on the suite's database server |",
    ]
    for s in APP["settings"]:
        default = s.get("default")
        if s.get("type") in ("bool", "switch", "check", "boolean") and default is not None:
            default = "on" if str(default).lower() in ("1", "true", "on") else "off"
        meaning = s.get("label", "")
        if s.get("hint"):
            meaning = f"{meaning}. {s['hint']}" if meaning else s["hint"]
        if s.get("choices"):
            labels = [f"`{c[0]}`: {c[1]}" if isinstance(c, list) else f"`{c}`" for c in s["choices"] if (c[0] if isinstance(c, list) else c)]
            meaning += " (" + ", ".join(labels) + ")"
        rows.append(f"| `{s['name']}` | {cell('`' + str(default) + '`') if default not in (None, '') else ''} | {cell(meaning)} |")
    OUT.write_text(INTRO + "\n".join(rows) + "\n" + OUTRO)


if __name__ == "__main__":
    main()
