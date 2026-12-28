#!/usr/bin/env bash
# Build "dist/Control.app": the window onto Control Server for the other Macs.
# Runs on Apple Silicon and Intel, macOS 13+. No Python and no server inside.
#
#   macos/scripts/build_client.sh
#
# Environment (all optional):
#   SIGN_IDENTITY   "-" (default, ad-hoc) or "Developer ID Application: …"
#   LAUNCH_CHECK=1  also start the app for a few seconds (CI does)
#
# Building for both processors needs Xcode, not only the Command Line Tools.
set -euo pipefail
[ "$(uname -s)" = "Darwin" ] || { echo "This script builds a macOS app and must run on macOS." >&2; exit 1; }

HERE="$(cd "$(dirname "$0")" && pwd)"
MAC="$(cd "$HERE/.." && pwd)"
ROOT="$(cd "$MAC/.." && pwd)"
APP="$MAC/dist/Control.app"
BUILD="$MAC/build/client"
BUNDLE_ID="app.bwavcontrol.Client"
SIGN_IDENTITY="${SIGN_IDENTITY:--}"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
FEED_URL="https://github.com/howens1333/bwavcontrol/releases/latest/download/appcast-control.xml"
ED_PUBLIC_KEY="$(tr -d '[:space:]' < "$MAC/Resources/sparkle_public_key.txt")"
fail() { echo "CLIENT BUILD FAILED: $*" >&2; exit 1; }

echo "==> Control $VERSION, signing with: $SIGN_IDENTITY"
rm -rf "$BUILD" "$APP"
mkdir -p "$BUILD" "$APP/Contents/MacOS" "$APP/Contents/Resources" "$APP/Contents/Frameworks"

FLAGS=(-c release --arch arm64 --arch x86_64 --package-path "$MAC/AVControlApp" --scratch-path "$MAC/AVControlApp/.build-client")
swift build "${FLAGS[@]}" --product AVControlClient
BINDIR="$(swift build "${FLAGS[@]}" --show-bin-path)"
[ -x "$BINDIR/AVControlClient" ] || fail "no executable at $BINDIR"
cp "$BINDIR/AVControlClient" "$APP/Contents/MacOS/AVControlClient"

SPARKLE_SRC="$BINDIR/Sparkle.framework"
if [ ! -d "$SPARKLE_SRC" ]; then
  SPARKLE_SRC="$(find "$MAC/AVControlApp/.build-client" -type d -name Sparkle.framework -path '*macos*' -print -quit)"
fi
[ -d "$SPARKLE_SRC" ] || fail "Sparkle.framework not found"
ditto "$SPARKLE_SRC" "$APP/Contents/Frameworks/Sparkle.framework"
case "$(otool -l "$APP/Contents/MacOS/AVControlClient")" in
  *"@executable_path/../Frameworks"*) ;;
  *) install_name_tool -add_rpath "@executable_path/../Frameworks" "$APP/Contents/MacOS/AVControlClient" ;;
esac

sed -e "s|@BUNDLE_ID@|$BUNDLE_ID|" -e "s|@VERSION@|$VERSION|" -e "s|@BUILD@|$VERSION|" \
    -e "s|@FEED_URL@|$FEED_URL|" -e "s|@ED_PUBLIC_KEY@|$ED_PUBLIC_KEY|" \
    "$MAC/Resources/Client-Info.plist.template" > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"

ICONSET="$BUILD/AppIcon.iconset"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s             "$MAC/Resources/ClientIcon-1024.png" --out "$ICONSET/icon_${s}x${s}.png"    >/dev/null
  sips -z $((s*2)) $((s*2)) "$MAC/Resources/ClientIcon-1024.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

echo "==> Code signing"
SIGN_ARGS=(--force --sign "$SIGN_IDENTITY")
[ "$SIGN_IDENTITY" = "-" ] || SIGN_ARGS+=(--options runtime --timestamp)
FW="$APP/Contents/Frameworks/Sparkle.framework"
for v in "$FW"/Versions/*; do
  [ -L "$v" ] && continue
  for item in "$v"/XPCServices/*.xpc "$v/Autoupdate" "$v/Updater.app"; do
    [ -e "$item" ] && codesign "${SIGN_ARGS[@]}" --preserve-metadata=entitlements "$item"
  done
done
codesign "${SIGN_ARGS[@]}" --preserve-metadata=entitlements "$FW"
codesign "${SIGN_ARGS[@]}" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"

ARCHS="$(lipo -archs "$APP/Contents/MacOS/AVControlClient")"
case "$ARCHS" in *x86_64*) ;; *) fail "no Intel build: $ARCHS" ;; esac
case "$ARCHS" in *arm64*) ;; *) fail "no Apple Silicon build: $ARCHS" ;; esac

if [ "${LAUNCH_CHECK:-0}" = "1" ]; then
  # The whole path, with a pretend meter: Control -> Control Server -> its web API.
  LOG="$(mktemp)"; DATA="$(mktemp -d)"
  (cd "$ROOT" && PYTHONDONTWRITEBYTECODE=1 PCO_CLIENT_ID=x PCO_PAT=x AVCONTROL_DATA_DIR="$DATA" exec python3 server.py) >"$DATA/server.log" 2>&1 &
  SERVER=$!
  defaults write "$BUNDLE_ID" serverURL "http://127.0.0.1:8080/"
  defaults write "$BUNDLE_ID" shareDevices -bool true
  AVCONTROL_SIMULATE_METER=1 "$APP/Contents/MacOS/AVControlClient" >"$LOG" 2>&1 &
  PID=$!
  sleep 12
  SOUND="$(curl -s http://127.0.0.1:8080/api/spl || true)"
  echo "devices: $(curl -s http://127.0.0.1:8080/api/devices || true)"
  echo "sound: $SOUND"
  SCREENS="$(curl -s http://127.0.0.1:8080/api/calls/screens || true)"
  echo "screens: $SCREENS"
  kill "$SERVER" 2>/dev/null || true
  defaults delete "$BUNDLE_ID" 2>/dev/null || true
  case "$SOUND" in
    *'"status": "live"'*'"simulated": true'*) ;;
    *) cat "$LOG" "$DATA/server.log"; fail "the pretend meter's reading never reached the server" ;;
  esac
  case "$SCREENS" in
    *'"id": "app-'*) ;;
    *) cat "$LOG"; fail "Control never asked the server for Kids Room calls" ;;
  esac
  if ! kill -0 "$PID" 2>/dev/null; then cat "$LOG"; fail "Control exited during launch"; fi
  kill -TERM "$PID"; wait "$PID" 2>/dev/null || true
  echo "launch check: Control shared a meter and stayed up ($ARCHS)"
fi
echo "Built: $APP"
