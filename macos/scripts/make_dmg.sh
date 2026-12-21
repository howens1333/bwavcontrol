#!/usr/bin/env bash
# Package dist/AVControl.app into dist/AVControl-<version>-arm64.dmg
#
# Optional notarization (needs a Developer ID build and a notarytool profile):
#   NOTARY_PROFILE=my-profile macos/scripts/make_dmg.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
MAC="$(cd "$HERE/.." && pwd)"
ROOT="$(cd "$MAC/.." && pwd)"
APP="$MAC/dist/AVControl.app"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
DMG="$MAC/dist/AVControl-$VERSION-arm64.dmg"
STAGE="$MAC/build/dmg"

[ -d "$APP" ] || { echo "Build the app first: macos/scripts/build_app.sh" >&2; exit 1; }
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/AVControl.app"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "AVControl $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"

if [ -n "${SIGN_IDENTITY:-}" ] && [ "$SIGN_IDENTITY" != "-" ]; then
  codesign --force --sign "$SIGN_IDENTITY" --timestamp "$DMG"
fi
if [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "$DMG" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi
shasum -a 256 "$DMG" | tee "$DMG.sha256"
echo "Created $DMG"
