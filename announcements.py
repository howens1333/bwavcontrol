"""Announcement JSON storage endpoints for the main AV Control server.

Imported by server.py; this module is not a separate server/process.
"""
import json
import os
import tempfile
import threading
from datetime import date
from urllib.parse import urlparse

_ROOT = os.path.dirname(os.path.abspath(__file__))
# Where announcements.json lives. Defaults to the project folder (unchanged
# behaviour); the Mac app sets AVCONTROL_DATA_DIR because the app bundle is
# read-only.
_DATA_DIR = os.environ.get("AVCONTROL_DATA_DIR") or _ROOT
_DATA_FILE = os.path.join(_DATA_DIR, "announcements.json")
_LOCK = threading.Lock()
_MAX_ITEMS = 30


def _read():
    try:
        with open(_DATA_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError):
        return []


def _validate(items):
    if not isinstance(items, list) or len(items) > _MAX_ITEMS:
        raise ValueError("You can save up to 30 announcements.")
    cleaned, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid announcement entry.")
        identifier = str(item.get("id", "")).strip()[:80]
        title = str(item.get("title", "")).strip()
        message = str(item.get("message", "")).strip()
        expires = str(item.get("expires", "")).strip()
        enabled = item.get("enabled", True)
        if not identifier or identifier in seen:
            raise ValueError("Each announcement needs a unique ID.")
        if not title or len(title) > 80:
            raise ValueError("Titles must be between 1 and 80 characters.")
        if not message or len(message) > 280:
            raise ValueError("Messages must be between 1 and 280 characters.")
        if expires:
            try:
                date.fromisoformat(expires)
            except ValueError:
                raise ValueError("Expiration dates must be valid dates.")
        if not isinstance(enabled, bool):
            raise ValueError("Show on Home must be enabled or disabled.")
        seen.add(identifier)
        cleaned.append({
            "id": identifier, "title": title, "message": message,
            "expires": expires, "enabled": enabled
        })
    return cleaned


def _get(self):
    with _LOCK:
        self.send_json(200, {"announcements": _read()})


def _put(self):
    try:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 65536:
            raise ValueError("Invalid request size.")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        items = payload.get("announcements") if isinstance(payload, dict) else None
        cleaned = _validate(items)
        with _LOCK:
            os.makedirs(_DATA_DIR, exist_ok=True)
            fd, temporary = tempfile.mkstemp(
                prefix=".announcements-", suffix=".tmp", dir=_DATA_DIR
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(cleaned, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                os.replace(temporary, _DATA_FILE)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        self.send_json(200, {"announcements": cleaned})
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        self.send_json(400, {"error": str(exc)})
    except OSError:
        self.send_json(500, {"error": "Could not write announcements file."})


def install(handler_class):
    """Add the two announcement routes to the existing HTTP handler."""
    original_get = handler_class.do_GET
    original_put = handler_class.do_PUT

    def do_get(self):
        if urlparse(self.path).path == "/api/announcements":
            return _get(self)
        return original_get(self)

    def do_put(self):
        if urlparse(self.path).path == "/api/announcements":
            return _put(self)
        return original_put(self)

    handler_class.do_GET = do_get
    handler_class.do_PUT = do_put
