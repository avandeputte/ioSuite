#!/usr/bin/env python3
"""Makes the Home view's icons (main/home_icons.c, main/home_icons.h): a bulb, a thermostat, a lock and the like, as
LVGL A8 alpha masks the firmware tints, in the sizes each board draws them at, so none is resized on the device.

They are glyphs of Google's Material Icons font (Apache License 2.0, main/fonts/MaterialIcons-LICENSE.txt), the same
icons the Android wall has. The font is not kept here; give its file:

    curl -LO https://raw.githubusercontent.com/google/material-design-icons/master/font/MaterialIcons-Regular.ttf
    python3 tools/make_home_icons.py MaterialIcons-Regular.ttf      (needs Pillow)
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent.parent / "main"
SS = 4  # drawn this many times larger and scaled down, for smooth edges

# name in the firmware (HI_<NAME>) -> the glyph
ICONS = {
    "bulb": 0xE0F0, "power": 0xE8AC, "air": 0xEFD8, "thermo": 0xF076, "window": 0xF088, "lock": 0xE897, "speaker": 0xE32D,
    "spark": 0xE65F, "vacuum": 0xF0FF, "person": 0xE7FD, "drop": 0xE798, "list": 0xE6B1, "speed": 0xE9E4, "cloud": 0xE2BD,
    "door": 0xEB4F, "bolt": 0xEA0B, "sun": 0xE430, "sensor": 0xE51E, "tune": 0xE429,
}
# what the screens ask for, in the Tab5's pixels (P() of wall.h brings them to the 7B's: four fifths)
SIZES = {"small": 30, "big": 44}
BOARDS = {"WALL_BOARD_WAVESHARE7B": lambda n: n * 1024 // 1280, "": lambda n: n}


def mask(font_file: str, code: int, px: int) -> bytes:
    font = ImageFont.truetype(font_file, px * SS)
    img = Image.new("L", (px * SS, px * SS), 0)
    ImageDraw.Draw(img).text((px * SS / 2, px * SS / 2), chr(code), fill=255, font=font, anchor="mm")
    return img.resize((px, px), Image.LANCZOS).tobytes()


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    names = list(ICONS)
    h = ["/* Made by tools/make_home_icons.py: do not edit; run it again instead. */", "#pragma once", '#include "lvgl.h"', "",
         "typedef enum {" + ", ".join(f"HI_{n.upper()}" for n in names) + ", HI_COUNT} home_icon_t;",
         "typedef enum {HI_SMALL, HI_BIG} home_icon_size_t;", "",
         "/** An icon of the Home view at one of its two sizes (P(30), P(44): made for this board's screen). */",
         "const lv_image_dsc_t *home_icon(home_icon_t which, home_icon_size_t size);", ""]
    c = ["/* Made by tools/make_home_icons.py: do not edit; run it again instead. Glyphs of Google's Material Icons font,",
         " * Apache License 2.0 (fonts/MaterialIcons-LICENSE.txt). */", '#include "home_icons.h"', ""]
    for i, (macro, to) in enumerate(BOARDS.items()):
        c.append(f"#if defined({macro})" if i == 0 else "#else")
        for size, units in SIZES.items():
            px = to(units)
            for n in names:
                data = mask(sys.argv[1], ICONS[n], px)
                c.append(f"static const uint8_t {n}_{size}_map[] = {{")
                for at in range(0, len(data), 32):
                    c.append("    " + ", ".join(f"0x{b:02x}" for b in data[at:at + 32]) + ",")
                c.append("};")
                c.append(f"static const lv_image_dsc_t {n}_{size} = {{.header = {{.magic = LV_IMAGE_HEADER_MAGIC, .cf = LV_COLOR_FORMAT_A8, "
                         f".w = {px}, .h = {px}, .stride = {px}}}, .data_size = sizeof({n}_{size}_map), .data = {n}_{size}_map}};")
    c.append("#endif")
    c.append("")
    for size in ("small", "big"):
        c.append(f"static const lv_image_dsc_t *const {size}[HI_COUNT] = {{" + ", ".join(f"&{n}_{size}" for n in names) + "};")
    c += ["", "const lv_image_dsc_t *home_icon(home_icon_t which, home_icon_size_t size)", "{",
          "    if (which < 0 || which >= HI_COUNT) which = HI_SENSOR;",
          "    return size == HI_SMALL ? small[which] : big[which];", "}", ""]
    (HERE / "home_icons.h").write_text("\n".join(h))
    (HERE / "home_icons.c").write_text("\n".join(c))
    print(f"{len(names)} icons, {sum(len(line) for line in c) // 1024} KB of source")


if __name__ == "__main__":
    main()
