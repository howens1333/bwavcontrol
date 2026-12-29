#!/bin/bash
# Run on the Mac that runs a room now. Puts that room's data in one file on the
# Desktop, for: sudo avcontrol import FILE. Changes nothing on the Mac.
# Left out on purpose: the PIN and the Planning Center login.
set -euo pipefail
APP=app.bwavcontrol.AVControl
SRC="$HOME/Library/Application Support/AVControl"
[ -d "$SRC" ] || { echo "Control Server has never run on this Mac."; exit 1; }
if /usr/sbin/lsof -nP -iTCP:8080 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Quit Control Server first (its menu > Quit), so nothing changes while it is copied. Then run this again."; exit 1
fi
umask 077
TEMP="$(mktemp -d)"; trap 'rm -rf "$TEMP"' EXIT
ROOM="$(defaults read "$APP" room 2>/dev/null || echo auditorium)"
mkdir "$TEMP/data"
rsync -a --exclude 'server.pid' --exclude '*credential*' --exclude '*.unreadable' --exclude '.*' "$SRC/" "$TEMP/data/"
/usr/libexec/PlistBuddy -c 'Clear dict' "$TEMP/s.plist" >/dev/null
/usr/libexec/PlistBuddy -c "Add :room string $ROOM" "$TEMP/s.plist"
for k in welcomeMinutes welcomeTitle mics; do
  if v="$(defaults read "$APP" "$k" 2>/dev/null)"; then plutil -insert "$k" -string "$v" "$TEMP/s.plist"; fi
done
plutil -convert json -o "$TEMP/settings.json" "$TEMP/s.plist"
OUT="$HOME/Desktop/control-$ROOM.tgz"
COPYFILE_DISABLE=1 tar -czf "$OUT" -C "$TEMP" settings.json data
echo "Saved: $OUT"
echo "It lets paired Macs connect, so treat it like a password and delete it when you're done."
