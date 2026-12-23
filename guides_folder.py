"""Guides from a folder on this computer, such as one OneDrive keeps in sync.

Point AVCONTROL_GUIDES_DIR (Configuration, Guides) at a folder of PDFs. Each
subfolder is a section. The folder is only ever read: guides are added, changed
and removed there, by whatever syncs it, and the Guides page follows.
"""
import hashlib
import os
import re
import stat
import threading
import time

ROOT = os.environ.get("AVCONTROL_GUIDES_DIR", "").strip()
PREFIX = "folder"           # these ids can't be mistaken for guides added on the page
DEEPEST = 5
MOST = 1000
FRESH_SECONDS = 5
_DATALESS = 0x40000000      # macOS: the file is online only, not on this disk

_lock = threading.Lock()
_seen = (0.0, [], None)


def _online_only(info):
    return bool(getattr(info, "st_flags", 0) & _DATALESS)


def _tidy(name, limit):
    return re.sub(r"[_\s]+", " ", name).strip()[:limit].strip()


def _scan():
    if not os.path.isdir(ROOT):
        return [], "The guides folder can't be found. Check it in Control Server's Configuration."
    root, found, others = os.path.realpath(ROOT), [], 0
    refused = []
    for folder, below, files in os.walk(root, onerror=refused.append):
        parts = [] if folder == root else os.path.relpath(folder, root).split(os.sep)
        below[:] = sorted(d for d in below if not d.startswith(".")) if len(parts) < DEEPEST else []
        for name in sorted(files):
            if name.startswith((".", "~$")):
                continue
            path = os.path.join(folder, name)
            if not name.lower().endswith(".pdf"):
                others += 1
                continue
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode) or len(found) >= MOST:
                continue
            relative = "/".join(parts + [name])
            # "02 - Stage Setup" sorts well in OneDrive but reads better without the number.
            section = re.sub(r"^\d+\s*[-_.)]*\s*", "", parts[0]) or parts[0] if parts else "General"
            found.append({
                "id": PREFIX + hashlib.sha256(relative.encode("utf-8", "surrogatepass")).hexdigest()[:20],
                "title": _tidy(name[:-4], 120) or "Guide",
                "section": _tidy(section, 60) or "General",
                "path": path,
                "version": f"{info.st_mtime_ns}-{info.st_size}",
                "online": _online_only(info),
            })
    if refused and not found:
        return [], ("Control Server isn't allowed to read the guides folder. On its Mac, allow it in "
                    "System Settings, Privacy & Security, Files and Folders.")
    if not found:
        return [], "There are no PDFs in the guides folder yet." + (
            " Only PDFs are shown; it has other kinds of files." if others else "")
    return found, None


def current():
    """(guides, problem). Looks at the disk at most every few seconds."""
    global _seen
    if not ROOT:
        return [], None
    with _lock:
        checked, found, problem = _seen
        if not checked or time.monotonic() - checked > FRESH_SECONDS:
            found, problem = _scan()
            _seen = (time.monotonic(), found, problem)
        return found, problem


def find(identifier):
    return next((item for item in current()[0] if item["id"] == identifier), None)
