#!/usr/bin/env bash
# Package a built app into a DMG for first installs.
#
#   macos/scripts/make_dmg.sh "Control Server"  ControlServer-1.5.0-arm64
#   macos/scripts/make_dmg.sh "Control" Control-1.5.0
#
# Optional notarization (needs a Developer ID build and a notarytool profile):
#   NOTARY_PROFILE=my-profile macos/scripts/make_dmg.sh …
set -euo pipefail
NAME="${1:?usage: make_dmg.sh <app name> <file name>}"
FILE="${2:?usage: make_dmg.sh <app name> <file name>}"
MAC="$(cd "$(dirname "$0")/.." && pwd)"
APP="$MAC/dist/$NAME.app"
DMG="$MAC/dist/$FILE.dmg"
STAGE="$MAC/build/dmg"

[ -d "$APP" ] || { echo "Build $NAME first" >&2; exit 1; }
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/$NAME.app"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "$NAME" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

if [ -n "${SIGN_IDENTITY:-}" ] && [ "$SIGN_IDENTITY" != "-" ]; then
  codesign --force --sign "$SIGN_IDENTITY" --timestamp "$DMG"
fi
if [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi
(cd "$MAC/dist" && shasum -a 256 "$FILE.dmg" | tee "$FILE.dmg.sha256")
echo "Created $DMG"
