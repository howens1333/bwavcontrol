#!/usr/bin/env bash
# Download the pinned standalone CPython (Apple Silicon), verify its SHA-256,
# extract it to <dest>/python and prune what AVControl doesn't need.
#
#   fetch_python.sh <dest-dir>
#
# Source: https://github.com/astral-sh/python-build-standalone
# To upgrade Python: change the three values below (take the hash from the
# release's SHA256SUMS file), rebuild, run the tests.
set -euo pipefail

PBS_TAG="20261215"
PY_VERSION="3.12.16"
SHA256="608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"

ARCHIVE="cpython-${PY_VERSION}+${PBS_TAG}-aarch64-apple-darwin-install_only_stripped.tar.gz"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${ARCHIVE//+/%2B}"

DEST="${1:?usage: fetch_python.sh <dest-dir>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CACHE="${AVCONTROL_CACHE:-$HERE/../.cache}"
mkdir -p "$CACHE" "$DEST"

sha256() { if command -v shasum >/dev/null; then shasum -a 256 "$1" | awk '{print $1}'; else sha256sum "$1" | awk '{print $1}'; fi; }

if [ ! -f "$CACHE/$ARCHIVE" ] || [ "$(sha256 "$CACHE/$ARCHIVE")" != "$SHA256" ]; then
  echo "Downloading $ARCHIVE …"
  curl -fL --retry 3 -o "$CACHE/$ARCHIVE.part" "$URL"
  mv "$CACHE/$ARCHIVE.part" "$CACHE/$ARCHIVE"
fi
ACTUAL="$(sha256 "$CACHE/$ARCHIVE")"
if [ "$ACTUAL" != "$SHA256" ]; then
  echo "ERROR: checksum mismatch for $ARCHIVE" >&2
  echo "  expected $SHA256" >&2
  echo "  actual   $ACTUAL" >&2
  rm -f "$CACHE/$ARCHIVE"
  exit 1
fi
echo "Checksum OK."

rm -rf "$DEST/python"
tar -xzf "$CACHE/$ARCHIVE" -C "$DEST"
"$HERE/prune_python.sh" "$DEST/python"
echo "Python $PY_VERSION ready at $DEST/python"
