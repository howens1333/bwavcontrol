#!/bin/bash
# Runs the Kids Room server on any Mac without installing Control Server.
# For trying things out: it stops when the Terminal window closes.
# Everything goes in ~/KidsRoomServer; delete that folder to remove it.
set -euo pipefail
BRANCH="${KIDS_BRANCH:-kids-lights}"
HOME_DIR="$HOME/KidsRoomServer"
PY=3.12.16 TAG=20261215
case "$(uname -m)" in
  arm64) ARCH=aarch64 SUM=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255 ;;
  *) ARCH=x86_64 SUM=c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995 ;;
esac
mkdir -p "$HOME_DIR/data" && cd "$HOME_DIR"
if [ ! -x python/bin/python3 ]; then
  echo "Getting Python…"
  curl -fL --retry 3 -o python.tgz "https://github.com/astral-sh/python-build-standalone/releases/download/$TAG/cpython-$PY%2B$TAG-$ARCH-apple-darwin-install_only_stripped.tar.gz"
  echo "$SUM  python.tgz" | shasum -a 256 -c - >/dev/null || { echo "That download was damaged. Run this again."; rm -f python.tgz; exit 1; }
  tar -xzf python.tgz && rm python.tgz
fi
echo "Getting the Kids Room server…"
curl -fL --retry 3 -o code.tgz "https://codeload.github.com/howens1333/bwavcontrol/tar.gz/refs/heads/$BRANCH"
rm -rf code && mkdir code && tar -xzf code.tgz -C code --strip-components 1 && rm code.tgz
if /usr/sbin/lsof -nP -iTCP:8080 -sTCP:LISTEN >/dev/null 2>&1; then echo "Something is already using port 8080. Quit it and run this again."; exit 1; fi
printf "Choose a PIN for Admin and Settings (numbers, you won't see it): "
read -rs PIN </dev/tty; echo
echo; echo "Running. Leave this window open. To stop, press Control-C."
for a in $(ifconfig | awk '/inet /{print $2}' | grep -v '^127'); do echo "  http://$a:8080"; done
export AVCONTROL_ROOM=kids AVCONTROL_PIN="$PIN" AVCONTROL_DATA_DIR="$HOME_DIR/data" PYTHONUNBUFFERED=1
# Restart button on the Admin page: the server leaves with 75 to be started again.
while true; do
  code=0; caffeinate -i python/bin/python3 code/server.py || code=$?
  [ "$code" = 75 ] || exit "$code"
done
