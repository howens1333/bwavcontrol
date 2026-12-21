#!/usr/bin/env bash
# Remove everything AVControl does not need from an extracted Python runtime:
# GUI toolkits, IDLE, test suites, pip, headers, docs, caches.
# The server uses only the standard library (http.server, urllib, ssl, json, …).
set -euo pipefail
P="${1:?usage: prune_python.sh <python-dir>}"
L="$P/lib/python3.12"

rm -rf "$P/include" "$P/share" "$P/lib/pkgconfig"
rm -rf "$P"/lib/libtcl* "$P"/lib/libtk* "$P"/lib/tcl* "$P"/lib/tk* "$P"/lib/itcl* "$P"/lib/thread*
rm -f  "$P"/lib/libpython3.12.tbd.in
rm -rf "$L/test" "$L/tkinter" "$L/idlelib" "$L/turtledemo" "$L/ensurepip" "$L/lib2to3"
rm -rf "$L"/config-3.12-darwin
rm -rf "$L/site-packages"/pip* "$L/site-packages"/setuptools* "$L/site-packages"/pkg_resources \
       "$L/site-packages"/_distutils_hack "$L/site-packages"/wheel*
rm -f  "$L"/lib-dynload/_tkinter*
rm -f  "$P"/bin/2to3* "$P"/bin/idle* "$P"/bin/pip* "$P"/bin/pydoc* "$P"/bin/python3-config "$P"/bin/python3.12-config
find "$P" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$P" -name '.DS_Store' -delete
