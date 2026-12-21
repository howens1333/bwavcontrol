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
KIND="$(file -b "$APP/Contents/MacOS/AVControl")"
case "$KIND" in *arm64*) ;; *) fail "app executable is not arm64: $KIND" ;; esac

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
echo "verify_app: OK"
