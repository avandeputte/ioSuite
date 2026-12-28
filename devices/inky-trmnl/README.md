# A TRMNL device on a Raspberry Pi with an Inky Impression

`trmnl_inky.py` makes a Raspberry Pi with a [Pimoroni Inky Impression 13.3"](https://shop.pimoroni.com/products/inky-impression)
(Spectra 6, 1600 × 1200) a TRMNL device: it asks the start page's TRMNL server what to show, the way TRMNL's own
firmware does, and shows it on the Inky with [Pimoroni's inky library](https://github.com/pimoroni/inky). It pairs,
moves through the playlist, keeps quiet hours, and has the button functions of Settings › TRMNL, like any TRMNL device
there.

It calls itself a **Seeed reTerminal E1004**, the TRMNL device with the same 13.3" panel, so the server draws the
screens in colour at 1600 × 1200 with nothing to set up there. (An Inky Impression 7.3" Spectra 6 calls itself a
reTerminal E1002.) Settings › TRMNL lists it as a reTerminal E1004; rename it there.

**Always up to date.** A Pi does not sleep, so between two looks the device holds a question open at the start page
(`/api/trmnl/wait`) and is answered the moment the screen it shows changes: a new event, a task ticked off, the
weather. The panel is redrawn then, and only then. How often it moves on to the next entry of its playlist is still
Settings › TRMNL › Looks every. A server other than the start page does not know the question; the device notices
and looks at its refresh rate alone.

**Hung upright** (portrait): choose it under Settings › TRMNL › the device › Hangs, "Upright, its top to the right"
or "to the left", whichever side the Inky's top edge went to. The server then lays the screens out standing
(1200 × 1600) and sends them turned to fit the panel, so nothing changes on the Pi. If the picture comes out upside
down, pick the other side there.

## Install

On the Pi (Raspberry Pi OS Bookworm or later, any Pi with the 40-pin header, the Inky on it), as a user that can sudo:

```sh
curl -fsSL https://raw.githubusercontent.com/avandeputte/iosuite/main/devices/inky-trmnl/install.sh | bash -s -- --server https://start.example.com
```

`--server` is the start page's address as Settings › TRMNL › Add a TRMNL gives it; without it the script asks.
The script:

1. installs Python, numpy and Pillow from Raspberry Pi OS, and a compiler for the inky library's GPIO and SPI parts;
2. turns on SPI and I2C, and adds `dtoverlay=spi0-0cs` to `/boot/firmware/config.txt` (the 13.3" drives its two chip
   selects itself). The first time, it then asks for a restart: `sudo reboot`;
3. puts the program in `/opt/trmnl-inky`, with the inky library in its own Python environment there;
4. writes the settings to `/etc/trmnl-inky.toml` (kept on an update);
5. installs and starts the service `trmnl-inky`, run as its own user `trmnl-inky`.

A minute after it starts the Inky shows a six-letter code: type it in the start page under Settings › TRMNL to pair.

The same command again updates it. Remove it with `... | bash -s -- --uninstall`.

## Settings

`/etc/trmnl-inky.toml`, then `sudo systemctl restart trmnl-inky`:

| Setting | |
| --- | --- |
| `server` | the start page's address |
| `rotate` | `180` when the frame hangs upside down as it lies (hung upright: Settings › TRMNL › Hangs instead) |
| `model` | what it calls itself (`reterminal_e1004` by default for the 13.3") |
| `id` | the MAC address it is known by (by default Wi-Fi's, else the wired port's) |
| `live` | `false`: it looks at its refresh rate alone. By default it also asks the start page to say when its screen changes, and shows the change within half a minute |
| `use_buttons` | `false` leaves the buttons alone (another program uses them) |
| `[buttons]` | what A to D (top to bottom) do: `next`, `function` (the button function of Settings › TRMNL), or one of TRMNL's `rewind`, `toggle_hold`, `identify`, `restart_playlist`, `sleep`, `send_to_me`. By default A next, B function, C rewind, D toggle_hold |

The device's key, its code and the name of the picture on its screen are in `/var/lib/trmnl-inky/state.json`.

## How it works

- `GET /api/setup` with the Pi's MAC address gives the device's key and the code; `GET /api/display` with that key
  gives the picture to show and how long until the next look (`refresh_rate`, the device's setting in Settings ›
  TRMNL, or until the quiet hours end). Each request carries what the firmware sends: `ID`, `Access-Token`, `Model`,
  `Width`/`Height` (1200 × 1600, as the E1004 says), `FW-Version`, `RSSI`, and `Update-Source` (`timer`, `button`,
  `boot`).
- The picture is drawn only when its filename changed: the server keeps the name of a picture that did not change, so
  the panel (about 40 seconds a refresh) only refreshes for something new.
- Every pixel goes to the nearest of the panel's six inks, as the firmware does. The server's pictures have only those
  colours already (its photos come dithered to them), so nothing is dithered again.
- A press of a button wakes it at once. `next` asks with `Update-Source: button` (the next screen, even in quiet hours,
  as a TRMNL's button); the others send TRMNL's `Special-Function`. A press made while it is busy (asking the server, or the 40 seconds the panel takes to draw) is not lost: the last one counts as soon as the panel is done.
- When the server cannot be reached three times in a row, the Inky says so (once, not at every try) and the program
  tries again, first after a minute, then up to every 15 minutes. What went wrong is sent to the server's log of the
  device (Settings › TRMNL) once it answers again.
- When the server no longer knows its key (the device was removed there), it asks for a new key and shows a new code.
  A device someone still has, that lost its key (a new SD card), shows "Not paired": choose Pair again in Settings ›
  TRMNL and it takes a new key at its next try.

## Without a panel

```sh
python3 trmnl_inky.py --config my.toml --state ./state --simulate out.png --once
```

writes what it would show to `out.png` instead (needs Pillow and numpy only). `--forget` drops the key, so the next
run sets up again with a new code. `journalctl -u trmnl-inky -f` shows what the service does.
