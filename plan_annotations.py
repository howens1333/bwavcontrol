"""Shared per-item Planning Center annotations for all Control panels."""
import json
import os
import tempfile
import threading
from urllib.parse import parse_qs, urlparse

_ROOT = os.path.dirname(os.path.abspath(__file__))
# Defaults to the project folder (unchanged behaviour); the Mac app sets
# AVCONTROL_DATA_DIR because the app bundle is read-only.
_DATA_DIR = os.environ.get("AVCONTROL_DATA_DIR") or _ROOT
_DATA_FILE = os.path.join(_DATA_DIR, "plan_annotations.json")
_LOCK = threading.Lock()
# Used until mics are set in Control Server's Configuration.
_DEFAULT_MICS = ["HH1", "HH2", "HH3", "HH4", "WL", "Mac", "LAV 1", "LAV 2", "LAV 3", "Meredith", "Billy"]
_PADS = ["Pad C", "Pad C#/Db", "Pad D", "Pad D#/Eb", "Pad E", "Pad F", "Pad F#/Gb",
         "Pad G", "Pad G#/Ab", "Pad A", "Pad A#/Bb", "Pad B"]
_MOST_TAGS = 60


def _mics():
    """[{"name", "pack"}] from AVCONTROL_MICS, in order. The name is what gets saved
    on a plan item; the pack is only shown under it."""
    try:
        wanted = json.loads(os.environ.get("AVCONTROL_MICS", "") or "[]")
    except ValueError:
        wanted = []
    mics, seen = [], set()
    for item in wanted if isinstance(wanted, list) else []:
        if not isinstance(item, dict):
            continue
        name, pack = (" ".join(str(item.get(key) or "").split())[:24].strip() for key in ("name", "pack"))
        # "Pad ..." is how the page tells a pad from a mic.
        if name and name not in seen and not name.startswith("Pad "):
            seen.add(name)
            mics.append({"name": name, "pack": pack})
    return mics or [{"name": name, "pack": ""} for name in _DEFAULT_MICS]


MICS = _mics()
_ALLOWED = {mic["name"] for mic in MICS} | set(_DEFAULT_MICS) | set(_PADS)

def _read():
    try:
        with open(_DATA_FILE, "r", encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}

def _write(value):
    os.makedirs(_DATA_DIR, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".plan-annotations-", suffix=".tmp", dir=_DATA_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(temp, _DATA_FILE)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def get(handler):
    plan_id = parse_qs(urlparse(handler.path).query).get("planId", [""])[0]
    if not plan_id or len(plan_id) > 100:
        handler.send_json(400, {"error": "A valid planId is required."})
        return
    with _LOCK:
        annotations = _read().get(plan_id, {})
    handler.send_json(200, {"planId": plan_id, "annotations": annotations, "mics": MICS})

def put(handler):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if length <= 0 or length > 8192:
            raise ValueError("Invalid request size.")
        payload = json.loads(handler.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Invalid request.")
        plan_id = str(payload.get("planId", "")).strip()
        item_id = str(payload.get("itemId", "")).strip()
        tags = payload.get("tags")
        if not plan_id or len(plan_id) > 100 or not item_id or len(item_id) > 100:
            raise ValueError("A valid plan and item are required.")
        if not isinstance(tags, list) or len(tags) > _MOST_TAGS:
            raise ValueError("Invalid assignment list.")
        with _LOCK:
            data = _read()
            # A mic since renamed or removed stays on the items that already have it.
            kept = data.get(plan_id, {}).get(item_id, [])
            cleaned = []
            for tag in tags:
                if not isinstance(tag, str) or tag not in _ALLOWED and tag not in kept:
                    raise ValueError("An assignment is not recognized.")
                if tag not in cleaned:
                    cleaned.append(tag)
            plan = data.setdefault(plan_id, {})
            plan[item_id] = cleaned
            _write(data)
        handler.send_json(200, {"planId": plan_id, "itemId": item_id, "tags": cleaned})
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        handler.send_json(400, {"error": str(exc)})
    except OSError:
        handler.send_json(500, {"error": "Could not save item assignments."})
