#!/bin/bash
# Installs Control Server on Ubuntu or Debian. Run it with sudo:
#
#   curl -fLO https://raw.githubusercontent.com/howens1333/bwavcontrol/main/linux/install.sh && sudo bash install.sh
#
# It installs the newest published version after checking its signature, then asks
# which rooms this computer runs. Running it again is safe. More in avcontrol.py.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run it with sudo: sudo bash install.sh"; exit 1; }
command -v apt-get >/dev/null && command -v systemctl >/dev/null || { echo "This needs Ubuntu or Debian."; exit 1; }
echo "Getting what it needs…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q >/dev/null
apt-get install -y -q python3 openssl ca-certificates curl avahi-daemon tzdata iputils-ping iputils-arping >/dev/null
systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
TEMP="$(mktemp -d)"; trap 'rm -rf "$TEMP"' EXIT
if [ -n "${AVCONTROL_BRANCH:-}" ]; then      # for trying out work that isn't published
  curl -fsSL "https://codeload.github.com/howens1333/bwavcontrol/tar.gz/refs/heads/$AVCONTROL_BRANCH" | tar -xz -C "$TEMP" --strip-components 1
  python3 -I "$TEMP/linux/avcontrol.py" install --from "$TEMP"
else
  curl -fsSL -o "$TEMP/avcontrol.py" https://raw.githubusercontent.com/howens1333/bwavcontrol/main/linux/avcontrol.py
  python3 -I "$TEMP/avcontrol.py" install
fi
avcontrol setup </dev/tty
echo
echo "Done. It starts by itself whenever this computer does."
