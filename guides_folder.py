"""Guides from folders on this computer, such as ones OneDrive keeps in sync.

Point AVCONTROL_GUIDES_DIR (Configuration, Guides) at a folder of PDFs. Each
subfolder is a section. More folders, such as Training, go in
AVCONTROL_GUIDES_MORE as [{"name": ..., "path": ...}]; each is its own tab. The
folders are only ever read: guides are added, changed and removed there, by
whatever syncs them, and the Guides page follows.
"""
import hashlib
import json
import os
import re
import stat
import threading
import time

MAIN = "Guides"             # the tab for the first folder and for guides added on the page
PREFIX = "folder"           # these ids can't be mistaken for guides added on the page
DEEPEST = 5
MOST = 1000
FRESH_SECONDS = 5
_DATALESS = 0x40000000      # macOS: the file is online only, not on this disk

_lock = threading.Lock()


def _folders():
    """[(tab, path)], the main folder first. A folder listed twice counts once."""
    main = os.environ.get("AVCONTROL_GUIDES_DIR", "").strip()
    folders = [(MAIN, main)] if main else []
    try:
        more = json.loads(os.environ.get("AVCONTROL_GUIDES_MORE", "") or "[]")
    except ValueError:
        more = []
    seen = {os.path.realpath(path) for _, path in folders}
    for item in more if isinstance(more, list) else []:
        path = str(item.get("path") or "").strip() if isinstance(item, dict) else ""
        if not path or os.path.realpath(path) in seen:
            continue
        seen.add(os.path.realpath(path))
        name = str(item.get("name") or "").strip() or os.path.basename(path.rstrip("/"))
        folders.append((_tidy(name, 30) or "More", path))
    return folders


_seen = (0.0, [], None)


def _online_only(info):
    return bool(getattr(info, "st_flags", 0) & _DATALESS)


def _tidy(name, limit):
    return re.sub(r"[_\s]+", " ", name).strip()[:limit].strip()


def _scan(tab, chosen, main, elsewhere):
    """One folder's PDFs. `elsewhere` holds the other chosen folders: one that sits
    inside this one has its own tab, so it isn't listed here as well."""
    called = "guides" if main else tab
    if not os.path.isdir(chosen):
        return [], f"The {called} folder can't be found. Check it in Control Server's Configuration."
    root, found, others = os.path.realpath(chosen), [], 0
    refused = []
    for folder, below, files in os.walk(root, onerror=refused.append):
        parts = [] if folder == root else os.path.relpath(folder, root).split(os.sep)
        below[:] = sorted(d for d in below if not d.startswith(".")
                          and os.path.join(folder, d) not in elsewhere) if len(parts) < DEEPEST else []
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
            # The main folder's ids stay as they always were, so its saved text still counts.
            relative = "/".join(([] if main else [root]) + parts + [name])
            # "02 - Stage Setup" sorts well in OneDrive but reads better without the number.
            section = re.sub(r"^\d+\s*[-_.)]*\s*", "", parts[0]) or parts[0] if parts else "General"
            found.append({
                "id": PREFIX + hashlib.sha256(relative.encode("utf-8", "surrogatepass")).hexdigest()[:20],
                "title": _tidy(name[:-4], 120) or "Guide",
                "section": _tidy(section, 60) or "General",
                "tab": tab,
                "main": main,
                "path": path,
                "version": f"{info.st_mtime_ns}-{info.st_size}",
                "online": _online_only(info),
            })
    if refused and not found:
        return [], (f"Control Server isn't allowed to read the {called} folder. On its Mac, allow it in "
                    "System Settings, Privacy & Security, Files and Folders.")
    if not found:
        return [], f"There are no PDFs in the {called} folder yet." + (
            " Only PDFs are shown; it has other kinds of files." if others else "")
    return found, None


FOLDERS = _folders()


def tabs():
    """The tabs to show, in order. An empty or missing folder keeps its tab."""
    return list(dict.fromkeys([MAIN] + [tab for tab, _ in FOLDERS]))


def _scan_all():
    roots = [os.path.realpath(path) for _, path in FOLDERS]
    found, problems = [], []
    for number, (tab, path) in enumerate(FOLDERS):
        main = number == 0 and bool(os.environ.get("AVCONTROL_GUIDES_DIR", "").strip())
        some, problem = _scan(tab, path, main, set(roots) - {roots[number]})
        found += some
        if problem:
            problems.append(problem)
    return found, " ".join(problems) or None


def current():
    """(guides, problem). Looks at the disk at most every few seconds."""
    global _seen
    if not FOLDERS:
        return [], None
    with _lock:
        checked, found, problem = _seen
        if not checked or time.monotonic() - checked > FRESH_SECONDS:
            found, problem = _scan_all()
            _seen = (time.monotonic(), found, problem)
        return found, problem


def find(identifier):
    return next((item for item in current()[0] if item["id"] == identifier), None)
