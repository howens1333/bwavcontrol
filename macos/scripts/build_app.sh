#!/usr/bin/env bash
# Build "dist/Control Server.app"  (Apple Silicon and Intel, macOS 13+).
#
#   macos/scripts/build_app.sh
#
# (Control, the app for the other Macs, is build_client.sh.) The bundle id
# stays app.bwavcontrol.AVControl from before the rename: it is how macOS finds
# the settings and how installed copies recognize their update.
#
# Environment (all optional):
#   SIGN_IDENTITY   "-" (default, ad-hoc) or e.g. "Developer ID Application: Name (TEAMID)"
#   BUNDLE_ID       default app.bwavcontrol.AVControl
#   BUILD_NUMBER    default: git commit count
#   SKIP_TESTS=1    skip the server smoke test at the end
#
# Needs: macOS, Xcode (building for both processors needs more than the Command
# Line Tools), curl, rsync, git.
# Does NOT need Python, Homebrew or anything else installed on the Mac.
set -euo pipefail

[ "$(uname -s)" = "Darwin" ] || { echo "This script builds a macOS app and must run on macOS." >&2; exit 1; }

HERE="$(cd "$(dirname "$0")" && pwd)"
MAC="$(cd "$HERE/.." && pwd)"
ROOT="$(cd "$MAC/.." && pwd)"
BUILD="$MAC/build"
DIST="$MAC/dist"
APP="$DIST/Control Server.app"
BUNDLE_ID="${BUNDLE_ID:-app.bwavcontrol.AVControl}"
SIGN_IDENTITY="${SIGN_IDENTITY:--}"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
# Sparkle decides "is this newer?" by comparing CFBundleVersion. Using the
# semantic version itself (1.0.9 < 1.0.10 < 1.1.0) keeps that independent of
# git history depth (CI checkouts are shallow unless told otherwise).
BUILD_NUMBER="${BUILD_NUMBER:-$VERSION}"
FEED_URL="${FEED_URL:-https://github.com/howens1333/bwavcontrol/releases/latest/download/appcast.xml}"
ED_PUBLIC_KEY="$(tr -d '[:space:]' < "$MAC/Resources/sparkle_public_key.txt")"
[ -n "$ED_PUBLIC_KEY" ] || { echo "macos/Resources/sparkle_public_key.txt is empty" >&2; exit 1; }

echo "==> Control Server $VERSION ($BUILD_NUMBER), signing with: $SIGN_IDENTITY"
rm -rf "$BUILD" "$APP"
mkdir -p "$BUILD" "$DIST"

echo "==> Python runtime"
"$HERE/fetch_python.sh" "$BUILD"

echo "==> Swift (release, arm64 and x86_64)"
FLAGS=(-c release --arch arm64 --arch x86_64 --package-path "$MAC/AVControlApp" --scratch-path "$MAC/AVControlApp/.build-server")
swift build "${FLAGS[@]}" --product AVControl
BIN="$(swift build "${FLAGS[@]}" --show-bin-path)/AVControl"
[ -x "$BIN" ] || { echo "Swift build produced no executable at $BIN" >&2; exit 1; }

echo "==> Assembling bundle"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/AVControl"
sed -e "s|@BUNDLE_ID@|$BUNDLE_ID|" -e "s|@VERSION@|$VERSION|" -e "s|@BUILD@|$BUILD_NUMBER|" \
    -e "s|@FEED_URL@|$FEED_URL|" -e "s|@ED_PUBLIC_KEY@|$ED_PUBLIC_KEY|" \
    "$MAC/Resources/Info.plist.template" > "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"
cp -R "$BUILD/python" "$APP/Contents/Resources/python"

# Sparkle (auto-update). SwiftPM leaves the framework next to the executable.
BINDIR="$(dirname "$BIN")"
SPARKLE_SRC="$BINDIR/Sparkle.framework"
if [ ! -d "$SPARKLE_SRC" ]; then
  SPARKLE_SRC="$(find "$MAC/AVControlApp/.build-server" -type d -name Sparkle.framework -path '*macos*' -print -quit)"
fi
[ -d "$SPARKLE_SRC" ] || { echo "Sparkle.framework not found after swift build" >&2; exit 1; }
mkdir -p "$APP/Contents/Frameworks"
ditto "$SPARKLE_SRC" "$APP/Contents/Frameworks/Sparkle.framework"
RPATHS="$(otool -l "$APP/Contents/MacOS/AVControl")"
case "$RPATHS" in
  *"@executable_path/../Frameworks"*) ;;
  *) install_name_tool -add_rpath "@executable_path/../Frameworks" "$APP/Contents/MacOS/AVControl" ;;
esac

# Server files: everything in the repo root except development/runtime clutter.
# (An exclude list, so new pages or scripts you add later are picked up.)
mkdir -p "$APP/Contents/Resources/server"
rsync -a \
  --exclude '.git' --exclude '.github' --exclude '.gitignore' --exclude '.DS_Store' \
  --exclude 'macos' --exclude 'tools' --exclude 'README*' --exclude 'VERSION' \
  --exclude '__pycache__' --exclude '*.pyc' \
  --exclude 'announcements.json' --exclude 'plan_annotations.json' --exclude '/guides' --exclude '/playbook' \
  --exclude '.announcements-*' --exclude '.plan-annotations-*' \
  --exclude '.env' --exclude '*.env' --exclude '*.pem' --exclude '*.key' \
  "$ROOT/" "$APP/Contents/Resources/server/"

# Icon
ICONSET="$BUILD/AppIcon.iconset"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s           "$MAC/Resources/AppIcon-1024.png" --out "$ICONSET/icon_${s}x${s}.png"    >/dev/null
  sips -z $((s*2)) $((s*2)) "$MAC/Resources/AppIcon-1024.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

echo "==> Secret scan"
if grep -rIlE 'pco_pat_[0-9a-f]{20,}' "$APP" ; then
  echo "ERROR: a Planning Center token appears in the bundle (files listed above). Remove it from the source." >&2
  exit 1
fi

echo "==> Precompiling Python (so the read-only bundle never needs to write bytecode)"
PY="$APP/Contents/Resources/python/bin/python3"
"$PY" -I -m compileall -q -j 0 --invalidation-mode unchecked-hash \
  "$APP/Contents/Resources/python/lib/python3.12" "$APP/Contents/Resources/server"

echo "==> Code signing"
if [ "$SIGN_IDENTITY" = "-" ]; then
  SIGN_ARGS=(--force --sign -)
else
  SIGN_ARGS=(--force --sign "$SIGN_IDENTITY" --options runtime --timestamp --entitlements "$MAC/Resources/entitlements.plist")
fi
# Inside-out: every Mach-O in the bundled Python first, then the app itself.
while IFS= read -r -d '' f; do
  kind="$(file -b "$f")"
  case "$kind" in *Mach-O*) codesign "${SIGN_ARGS[@]}" "$f" ;; esac
done < <(find "$APP/Contents/Resources/python" -type f -print0)
# Sparkle's nested helpers must be signed before the framework, and the
# framework before the app.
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

echo "==> Verifying"
"$HERE/verify_app.sh" "$APP"

echo
echo "Built: $APP"
du -sh "$APP" | awk '{print "Size: "$1}'
