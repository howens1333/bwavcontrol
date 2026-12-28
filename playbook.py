"""Playbook: the guide editor's saved guides (playbook.html).

Kept in the data folder, never in this public repository:

    playbook/<id>.json          one guide, just as the editor saves it
    playbook/removed/           guides that were deleted (nothing is erased)

Anyone on the network can read them; changing them needs the PIN, if one is set.
A save says which version it started from. If someone else has saved since, it is
refused (409) and the editor keeps both, so nobody's work is overwritten.
"""
import hashlib
import json
import os
import re
import threading
import time

import guides
import pin

FOLDER = os.path.join(os.environ.get("AVCONTROL_DATA_DIR") or os.path.dirname(os.path.abspath(__file__)), "playbook")
MAX_GUIDE = 100 * 1024 * 1024
_ONE = re.compile(r"^/api/playbook/([A-Za-z0-9-]{8,64})$")
_lock = threading.Lock()
_known = {}                     # path -> ((time, size), what the list says about it)


def _path(identifier):
    return os.path.join(FOLDER, identifier + ".json")


def _version(data):
    return hashlib.sha256(data).hexdigest()[:20]


def _read(identifier):
    try:
        with open(_path(identifier), "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def _parse(data, identifier):
    guide = json.loads(data)
    if not isinstance(guide, dict) or guide.get("id") != identifier or not isinstance(guide.get("blocks"), list):
        raise ValueError("That isn't a guide.")
    return guide


def _about(guide, data):
    updated = guide.get("updated")
    return {"id": guide["id"], "title": str(guide.get("title") or "Untitled Guide"), "version": guide.get("version"),
            "updated": updated if isinstance(updated, (int, float)) else 0, "count": len(guide["blocks"]),
            "splFingerprint": guide.get("splFingerprint"), "rev": _version(data)}


def _listing():
    found = []
    try:
        names = os.listdir(FOLDER)
    except FileNotFoundError:
        return found
    for name in names:
        identifier, kind = os.path.splitext(name)
        if kind != ".json" or name.startswith("."):
            continue
        path = os.path.join(FOLDER, name)
        try:
            info = os.stat(path)
            stamp = (info.st_mtime_ns, info.st_size)
            known = _known.get(path)
            if not known or known[0] != stamp:
                data = _read(identifier)
                known = _known[path] = (stamp, _about(_parse(data, identifier), data))
            found.append(known[1])
        except (OSError, ValueError, TypeError) as error:
            print("Playbook: can't read", name, error)
    return found


def get(handler, path):
    if path == "/api/playbook":
        with _lock:
            listing = _listing()
        handler.send_json(200, {"guides": listing, "unlocked": pin.unlocked(handler)})
        return True
    if path == "/playbook" or path.startswith("/playbook/"):
        handler.send_error(404)     # the folder itself is never served
        return True
    match = _ONE.match(path)
    if not match:
        return False
    data = _read(match.group(1))
    if data is None:
        handler.send_json(404, {"message": "That guide isn't here any more."})
        return True
    handler._api = True
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("X-Playbook-Rev", _version(data))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)
    return True


def put(handler, path):
    match = _ONE.match(path)
    if not match:
        return False
    if not pin.allow(handler):
        return True
    identifier = match.group(1)
    try:
        data = b"".join(guides._body(handler, guides._length(handler, MAX_GUIDE)))
        _parse(data, identifier)
        with _lock:
            now = _read(identifier)
            if now is not None and now != data and handler.headers.get("X-Playbook-Rev", "") != _version(now):
                handler.send_json(409, {"message": "Someone else changed this guide."})
                return True
            guides.write_file(FOLDER, identifier + ".json", [data])
        handler.send_json(200, {"rev": _version(data)})
    except ValueError as error:
        handler.send_json(400, {"message": str(error) if type(error) is ValueError else "That isn't a guide."})
    except OSError:
        handler.close_connection = True
        handler.send_json(500, {"message": "The guide couldn't be saved on the server."})
    return True


def delete(handler, path):
    match = _ONE.match(path)
    if not match:
        return False
    if not pin.allow(handler):
        return True
    identifier = match.group(1)
    try:
        with _lock:
            if os.path.exists(_path(identifier)):
                os.makedirs(os.path.join(FOLDER, "removed"), exist_ok=True)
                os.replace(_path(identifier), os.path.join(FOLDER, "removed", f"{identifier} {int(time.time())}.json"))
        handler.send_json(200, {"removed": True})
    except OSError:
        handler.send_json(500, {"message": "The guide couldn't be deleted on the server."})
    return True
