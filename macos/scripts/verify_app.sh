#!/usr/bin/env bash
# Checks a built AVControl.app. Runs the server smoke test with the *bundled*
# Python in an empty environment, so it fails if anything depends on a
# system-wide Python or Homebrew.
set -euo pipefail
APP="${1:?usage: verify_app.sh <AVControl.app>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="$APP/Contents/Resources/python/bin/python3"
SERVER="$APP/Contents/Resources/server"
fail() { echo "VERIFY FAILED: $*" >&2; exit 1; }

[ -x "$APP/Contents/MacOS/AVControl" ] || fail "main executable missing"
[ -x "$PY" ] || fail "bundled python missing"
[ -f "$SERVER/server.py" ] || fail "server.py missing"
# Everything compiled has to run on Apple Silicon and on Intel.
while IFS= read -r -d '' f; do
  case "$(file -b "$f")" in *Mach-O*) ;; *) continue ;; esac
  lipo "$f" -verify_arch arm64 x86_64 || fail "not built for both processors: $f ($(lipo -archs "$f"))"
done < <(find "$APP" -type f \( -perm -u+x -o -name '*.so' -o -name '*.dylib' \) -print0)

# 0. Auto-update wiring: framework embedded, runtime path set, feed + key present.
[ -d "$APP/Contents/Frameworks/Sparkle.framework" ] || fail "Sparkle.framework missing from the bundle"
case "$(otool -l "$APP/Contents/MacOS/AVControl")" in
  *"@executable_path/../Frameworks"*) ;;
  *) fail "app has no @executable_path/../Frameworks rpath (it would crash at launch)" ;;
esac
PLIST="$APP/Contents/Info.plist"
FEED="$(/usr/libexec/PlistBuddy -c 'Print :SUFeedURL' "$PLIST")"
KEY="$(/usr/libexec/PlistBuddy -c 'Print :SUPublicEDKey' "$PLIST")"
WANT_KEY="$(tr -d '[:space:]' < "$HERE/../Resources/sparkle_public_key.txt")"
case "$FEED" in https://*) ;; *) fail "SUFeedURL is not https: $FEED" ;; esac
[ "$KEY" = "$WANT_KEY" ] || fail "SUPublicEDKey in the app does not match macos/Resources/sparkle_public_key.txt"
echo "update feed: $FEED"

# 1. No library outside the system or the bundle (Homebrew, /usr/local, build paths).
BAD="$(find "$APP" -type f \( -name '*.so' -o -name '*.dylib' -o -path '*/python/bin/python3.*' -o -path '*/MacOS/*' \) -print0 \
  | xargs -0 otool -L 2>/dev/null \
  | grep -E '^[[:space:]]+/' | grep -vE '^[[:space:]]+(/usr/lib/|/System/Library/)' | grep -vE '^[[:space:]]+@' || true)"
[ -z "$BAD" ] || fail "binaries link to libraries outside the system/bundle:
$BAD"

# 2. No development-machine paths or secrets in text files.
if grep -rIlE '/Users/[A-Za-z0-9._-]+/' "$SERVER" 2>/dev/null; then fail "hard-coded /Users/ path in server files"; fi
if grep -rIlE 'pco_pat_[0-9a-f]{20,}' "$APP"; then fail "Planning Center token in bundle"; fi

# 3. Python starts with an empty environment and has what the server imports.
env -i "$PY" -I -c "import ssl, json, http.server, http.client, urllib.request, socket, select, threading, tempfile, base64, datetime; print('stdlib OK', ssl.OPENSSL_VERSION)"
env -i "$PY" -I -c "import ssl, sys; p=ssl.get_default_verify_paths(); print('CA file:', p.cafile); sys.exit(0 if p.cafile and __import__('os').path.exists(p.cafile) else 1)" \
  || echo "note: default CA file not found; the app sets SSL_CERT_FILE=/etc/ssl/cert.pem at launch"

# 4. Server smoke test (port 8080 must be free).
if [ "${SKIP_TESTS:-0}" != "1" ]; then
  python3_for_test="$PY"
  "$python3_for_test" -I "$HERE/../tests/server_smoke_test.py" --python "$PY" --server-dir "$SERVER"
fi
# 4b. The same test on Intel, through Rosetta.
INTEL=0
if [ "$(uname -m)" = "arm64" ]; then
  if arch -x86_64 /usr/bin/true 2>/dev/null; then INTEL=1
  elif [ "${LAUNCH_CHECK:-0}" = "1" ]; then fail "Rosetta is missing, so the Intel side can't be checked"
  else echo "note: Rosetta isn't installed, so the Intel side wasn't run"; fi
fi
if [ "$INTEL" = "1" ] && [ "${SKIP_TESTS:-0}" != "1" ]; then
  WRAP="$(mktemp -d)/python3"
  printf '#!/bin/sh\nexec /usr/bin/arch -x86_64 "%s" "$@"\n' "$(cd "$(dirname "$PY")" && pwd)/python3" > "$WRAP"
  chmod +x "$WRAP"
  echo "intel python: $("$WRAP" -I -c "import platform, ssl; print(platform.machine(), ssl.OPENSSL_VERSION)")"
  case "$("$WRAP" -I -c "import platform; print(platform.machine())")" in x86_64) ;; *) fail "that wasn't Intel" ;; esac
  "$PY" -I "$HERE/../tests/server_smoke_test.py" --python "$WRAP" --server-dir "$SERVER"
fi

# 5. The app really launches (catches a missing framework / bad signature that
#    would only crash on a user's Mac). CI sets LAUNCH_CHECK=1.
if [ "${LAUNCH_CHECK:-0}" = "1" ]; then
  launch() {
    local log pid
    log="$(mktemp)"
    /usr/bin/arch "-$1" "$APP/Contents/MacOS/AVControl" >"$log" 2>&1 &
    pid=$!
    sleep 8
    if ! kill -0 "$pid" 2>/dev/null; then cat "$log"; fail "AVControl exited during launch ($1)"; fi
    kill -TERM "$pid"; wait "$pid" 2>/dev/null || true
    echo "launch check: app stayed up for 8s ($1)"
  }
  launch "$(uname -m)"
  if [ "$INTEL" = "1" ]; then sleep 2; launch x86_64; fi
fi
echo "verify_app: OK"
