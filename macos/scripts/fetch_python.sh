#!/usr/bin/env bash
# Download the pinned standalone CPython for Apple Silicon and Intel, verify each
# SHA-256, prune what AVControl doesn't need, and join the two into one universal
# runtime at <dest>/python.
#
#   fetch_python.sh <dest-dir>
#
# Source: https://github.com/astral-sh/python-build-standalone
# To upgrade Python: change the values below (take both hashes from the
# release's SHA256SUMS file), rebuild, run the tests.
set -euo pipefail

PBS_TAG="20261215"
PY_VERSION="3.12.16"
SHA256_AARCH64="608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255"
SHA256_X86_64="c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995"

DEST="${1:?usage: fetch_python.sh <dest-dir>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CACHE="${AVCONTROL_CACHE:-$HERE/../.cache}"
mkdir -p "$CACHE" "$DEST"

sha256() { shasum -a 256 "$1" | awk '{print $1}'; }

# get <aarch64|x86_64> <sha256> <folder>: leaves a pruned runtime at <folder>/python
get() {
  local archive="cpython-${PY_VERSION}+${PBS_TAG}-$1-apple-darwin-install_only_stripped.tar.gz" actual
  if [ ! -f "$CACHE/$archive" ] || [ "$(sha256 "$CACHE/$archive")" != "$2" ]; then
    echo "Downloading $archive …"
    curl -fL --retry 3 -o "$CACHE/$archive.part" \
      "https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/${archive//+/%2B}"
    mv "$CACHE/$archive.part" "$CACHE/$archive"
  fi
  actual="$(sha256 "$CACHE/$archive")"
  if [ "$actual" != "$2" ]; then
    echo "ERROR: checksum mismatch for $archive" >&2
    echo "  expected $2" >&2
    echo "  actual   $actual" >&2
    rm -f "$CACHE/$archive"
    exit 1
  fi
  echo "Checksum OK: $1"
  rm -rf "$3/python"
  mkdir -p "$3"
  tar -xzf "$CACHE/$archive" -C "$3"
  "$HERE/prune_python.sh" "$3/python"
}

get aarch64 "$SHA256_AARCH64" "$DEST"
get x86_64 "$SHA256_X86_64" "$DEST/intel"

# Both have the same files; only the compiled ones differ in a way that matters.
while IFS= read -r -d '' f; do
  case "$(file -b "$f")" in
    *Mach-O*)
      other="$DEST/intel/python/${f#"$DEST/python/"}"
      [ -f "$other" ] || { echo "ERROR: the Intel runtime has no ${f#"$DEST/"}" >&2; exit 1; }
      mode="$(stat -f %Lp "$f")"
      lipo -create "$f" "$other" -output "$f.both"
      mv -f "$f.both" "$f"
      chmod "$mode" "$f" ;;
  esac
done < <(find "$DEST/python" -type f -print0)
rm -rf "$DEST/intel"
echo "Python $PY_VERSION (Apple Silicon and Intel) ready at $DEST/python"
