#!/usr/bin/env bash
# Installs (or updates) trmnl-inky on a Raspberry Pi with a Pimoroni Inky Impression: a TRMNL device that shows a
# TRMNL server's screens, the start page's own among them. Run it on the Pi as a user that can sudo:
#
#   curl -fsSL https://raw.githubusercontent.com/avandeputte/iosuite/main/devices/inky-trmnl/install.sh | bash -s -- --server https://start.example.com
#
# Without --server it asks for the address (the one Settings › TRMNL on the start page gives). Again later: an update
# (the settings file stays). --uninstall removes the service, the program and its key (the settings file stays).
set -euo pipefail

REF="${TRMNL_INKY_REF:-main}"
RAW="https://raw.githubusercontent.com/avandeputte/iosuite/${REF}/devices/inky-trmnl"
DIR=/opt/trmnl-inky
CONF=/etc/trmnl-inky.toml
UNIT=/etc/systemd/system/trmnl-inky.service
USER_NAME=trmnl-inky
SERVER=""
UNINSTALL=0

say() { printf '\033[1m%s\033[0m\n' "$*"; }
die() { printf 'trmnl-inky: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --server) SERVER="${2:-}"; shift 2 ;;
    --server=*) SERVER="${1#*=}"; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) sed -n '2,8p' "$0" 2>/dev/null || true; exit 0 ;;
    *) die "unknown option $1" ;;
  esac
done

[ "$(uname -s)" = Linux ] || die "this is for a Raspberry Pi (Linux)"
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null || die "run as root or install sudo"
  SUDO=sudo
fi

if [ "$UNINSTALL" = 1 ]; then
  $SUDO systemctl disable --now trmnl-inky.service 2>/dev/null || true
  $SUDO rm -rf "$UNIT" "$DIR" /var/lib/trmnl-inky
  $SUDO systemctl daemon-reload
  $SUDO userdel "$USER_NAME" 2>/dev/null || true
  say "trmnl-inky removed ($CONF kept)"
  exit 0
fi

# the server's address: the option, else the settings file's, else asked (from the terminal: stdin is this script)
if [ -z "$SERVER" ] && [ -f "$CONF" ]; then
  SERVER="$(sed -n 's/^server *= *"\(.*\)"/\1/p' "$CONF" | head -n1)"
fi
if [ -z "$SERVER" ]; then
  [ -r /dev/tty ] || die "no terminal to ask in: pass --server https://..."
  printf 'Address of the TRMNL server (the start page, e.g. https://start.example.com): ' >/dev/tty
  read -r SERVER </dev/tty
fi
case "$SERVER" in
  http://*|https://*) SERVER="${SERVER%/}" ;;
  *) die "the address starts with https:// (or http://): $SERVER" ;;
esac

say "1/5 Packages"
$SUDO apt-get update -qq
# numpy and Pillow from Raspberry Pi OS (no compiling them on a small Pi); a compiler for spidev and gpiod
$SUDO apt-get install -y -qq python3 python3-venv python3-dev python3-numpy python3-pil build-essential fonts-dejavu-core curl >/dev/null

say "2/5 SPI and I2C"
BOOT=/boot/firmware/config.txt
[ -f "$BOOT" ] || BOOT=/boot/config.txt
REBOOT=0
if command -v raspi-config >/dev/null; then
  $SUDO raspi-config nonint do_spi 0
  $SUDO raspi-config nonint do_i2c 0
fi
# the Inky Impression 13.3" drives its two chip selects itself (GPIO 26 and 16): SPI without its own chip selects
if [ -f "$BOOT" ] && ! grep -q '^dtoverlay=spi0-0cs' "$BOOT"; then
  echo 'dtoverlay=spi0-0cs' | $SUDO tee -a "$BOOT" >/dev/null
  REBOOT=1
fi
[ -e /dev/spidev0.0 ] || REBOOT=1

say "3/5 The program, in $DIR"
id "$USER_NAME" >/dev/null 2>&1 || $SUDO useradd --system --no-create-home --shell /usr/sbin/nologin "$USER_NAME"
EXTRA_GROUPS=""
for g in gpio spi i2c; do
  if getent group "$g" >/dev/null; then $SUDO usermod -aG "$g" "$USER_NAME"; EXTRA_GROUPS="$EXTRA_GROUPS $g"; fi
done
$SUDO mkdir -p "$DIR"
HERE=""
if [ -f "${BASH_SOURCE[0]:-}" ]; then HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; fi  # empty from curl | bash
if [ -n "$HERE" ] && [ -f "$HERE/trmnl_inky.py" ] && [ "$HERE" != "$DIR" ]; then
  $SUDO install -m 0755 "$HERE/trmnl_inky.py" "$DIR/trmnl_inky.py"   # run from a checkout
else
  TMP="$(mktemp)"
  curl -fsSL "$RAW/trmnl_inky.py" -o "$TMP" || die "could not download $RAW/trmnl_inky.py"
  $SUDO install -m 0755 "$TMP" "$DIR/trmnl_inky.py"
  rm -f "$TMP"
fi
[ -x "$DIR/venv/bin/python" ] || $SUDO python3 -m venv --system-site-packages "$DIR/venv"
$SUDO "$DIR/venv/bin/pip" install -q --upgrade inky

say "4/5 Settings in $CONF"
if [ -f "$CONF" ]; then
  $SUDO sed -i "s|^server *=.*|server = \"$SERVER\"|" "$CONF"
else
  $SUDO tee "$CONF" >/dev/null <<EOF
# trmnl-inky: a TRMNL device on this Pi's Inky Impression. After a change: sudo systemctl restart trmnl-inky

# the TRMNL server: the start page's address, as Settings › TRMNL gives it (or any server of TRMNL's protocol)
server = "$SERVER"

# 180 when the frame hangs upside down as it lies; hung upright (portrait): Settings › TRMNL › the device › Hangs
rotate = 0

# what the device calls itself; by default the TRMNL device with the same panel (13.3": reterminal_e1004)
# model = "reterminal_e1004"

# what the Inky's buttons do (A to D, top to bottom): next (the next screen), function (the button function of
# Settings › TRMNL), or one of TRMNL's: rewind, toggle_hold, identify, restart_playlist, sleep, send_to_me
# use_buttons = true
[buttons]
A = "next"
B = "function"
C = "rewind"
D = "toggle_hold"
EOF
fi
$SUDO chmod 0644 "$CONF"

say "5/5 The service"
$SUDO tee "$UNIT" >/dev/null <<EOF
[Unit]
Description=trmnl-inky: a TRMNL device on the Inky Impression
Wants=network-online.target
After=network-online.target

[Service]
User=$USER_NAME
SupplementaryGroups=${EXTRA_GROUPS# }
ExecStart=$DIR/venv/bin/python $DIR/trmnl_inky.py --config $CONF
StateDirectory=trmnl-inky
StateDirectoryMode=0700
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF
$SUDO systemctl daemon-reload
$SUDO systemctl enable trmnl-inky.service >/dev/null

echo
if [ "$REBOOT" = 1 ]; then
  say "Installed. SPI was just set up: restart the Pi (sudo reboot) and the service starts by itself."
else
  $SUDO systemctl restart trmnl-inky.service
  say "Installed and running."
fi
cat <<EOF
In a minute the Inky shows a code. Type it in the start page's Settings › TRMNL (Add a TRMNL) to pair it.
What it does:  journalctl -u trmnl-inky -f
Settings:      $CONF   (then: sudo systemctl restart trmnl-inky)
Update:        run this same command again.   Remove: ... | bash -s -- --uninstall
EOF
