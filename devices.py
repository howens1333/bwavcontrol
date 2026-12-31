"""Devices held by other Macs.

A Mac doesn't need to run the server to hold a device. Control (and Control
Server's own app) keeps one connection open here, POST /api/devices/link, and
uses it both ways:

    up      the sound level, the ATEM's picture, whether REAPER is open
    down    things to do on that Mac, such as restarting REAPER

Up, after the request headers: 1 byte type, 4 byte big-endian length, payload.
Type F is a JPEG frame, J is a JSON object (see _take). Down: one JSON object
per line; an empty line only says "still here".

A Mac is let in once, with the PIN if one is set (POST /api/devices/pair), and
gets its own key. Only the key's hash is kept, in devices.json in the data
folder. Control Server's own app uses the token it launched this server with.
"""
import hashlib
import hmac
import itertools
import json
import os
import re
import secrets
import struct
import tempfile
import threading
import time
from urllib.parse import unquote

import live_feed
import pin
import spl

TOKEN = os.environ.get("AVCONTROL_LIVE_TOKEN", "")
FILE = os.path.join(os.environ.get("AVCONTROL_DATA_DIR") or os.path.dirname(os.path.abspath(__file__)), "devices.json")
SERVER_ID = "server"
QUIET_SECONDS = 8.0             # every Mac reports at least every 2 seconds
MAX_FRAME = 4 * 1024 * 1024
MAX_JSON = 64 * 1024
MAX_PAIRED = 50
_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")

_lock = threading.RLock()
_links = {}                     # device id -> Link
_numbers = itertools.count(1)


class Link:
    """One connected Mac."""

    def __init__(self, handler, identifier, name):
        self.handler, self.id, self.name = handler, identifier, name
        self.program, self.meter, self.reaper = "starting", "disconnected", "none"
        self.app = ""
        self._write = threading.Lock()
        self._answers = {}

    def say(self, message=None):
        line = (json.dumps(message) if message else "") + "\n"
        with self._write:
            self.handler.wfile.write(line.encode())
            self.handler.wfile.flush()

    def ask(self, what, seconds):
        """Has that Mac do something; returns (HTTP status, message)."""
        number, done = str(next(_numbers)), threading.Event()
        self._answers[number] = [done, None]
        try:
            self.say({"do": what, "id": number})
            if done.wait(seconds):
                return self._answers[number][1]
            return 504, f"{self.name} didn't answer."
        except OSError:
            return 502, f"{self.name} just disconnected."
        finally:
            del self._answers[number]

    def answered(self, number, status, message):
        waiting = self._answers.get(str(number))
        if waiting:
            waiting[1] = (status if status in range(200, 600) else 500, str(message)[:300])
            waiting[0].set()

    def hang_up(self):
        for waiting in list(self._answers.values()):
            waiting[1] = (502, f"{self.name} disconnected.")
            waiting[0].set()


# ---------- which Macs are let in ----------

def _paired():
    try:
        with open(FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(paired):
    folder = os.path.dirname(FILE)
    fd, temporary = tempfile.mkstemp(prefix=".devices-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(paired, handle, indent=2)
        os.replace(temporary, FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _name(text):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text)).strip()[:60] or "A Mac"


def who(handler):
    """(id, name) of the Mac making this request, or None."""
    given = handler.headers.get("X-AVControl-Token", "")
    if given:
        local = handler.client_address[0] == "127.0.0.1"
        if local and TOKEN and hmac.compare_digest(given.encode(), TOKEN.encode()):
            return SERVER_ID, _name(unquote(handler.headers.get("X-AVControl-Name", "")) or "Control Server")
        return None
    identifier, key = handler.headers.get("X-AVControl-Device", ""), handler.headers.get("X-AVControl-Key", "")
    with _lock:
        entry = _paired().get(identifier)
    if entry and hmac.compare_digest(str(entry.get("key", "")), _hash(key)):
        return identifier, entry.get("name", "A Mac")
    return None


def _pair(handler):
    data = _json(handler)
    identifier = str(data.get("id"))
    if not _ID.match(identifier):
        raise ValueError
    key = secrets.token_urlsafe(32)
    with _lock:
        paired = _paired()
        if identifier not in paired and len(paired) >= MAX_PAIRED:
            handler.send_json(409, {"message": "Too many Macs. Remove one on the Devices page first."})
            return
        paired[identifier] = {"name": _name(data.get("name", "")), "key": _hash(key), "added": int(time.time())}
        _save(paired)
    handler.send_json(200, {"key": key})


def _forget(handler):
    identifier = str(_json(handler).get("id"))
    with _lock:
        paired = _paired()
        if paired.pop(identifier, None):
            _save(paired)
        link = _links.get(identifier) if identifier != SERVER_ID else None
    if link:
        _close(link)
    handler.send_json(200, listing())


def _json(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if not 0 < length <= 4000:
        handler.close_connection = True
        raise ValueError
    data = json.loads(handler.rfile.read(length))
    if not isinstance(data, dict):
        raise ValueError
    return data


# ---------- the connection ----------

def _close(link):
    try:
        link.handler.connection.shutdown(2)
    except OSError:
        pass


def _read_exact(stream, count):
    data = b""
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def _take(link, message):
    if not isinstance(message, dict):
        raise ValueError("unexpected message")
    if "app" in message:
        link.app = _name(message["app"])
    if message.get("program") in live_feed.REASONS:
        link.program = message["program"]
        live_feed.report(link, link.program)
    if isinstance(message.get("meter"), dict):
        link.meter = str(message["meter"].get("status"))
        spl.report(link, message["meter"])
    if message.get("reaper") in ("none", "closed", "open"):
        link.reaper = message["reaper"]
    if "answer" in message:
        link.answered(message["answer"], message.get("status"), message.get("message", ""))
    if message.get("beat"):
        link.say()


def _link(handler):
    handler.close_connection = True
    known = who(handler)
    if not known:
        handler.send_json(403, {"message": "This Mac needs to be let in again."})
        return
    link = Link(handler, *known)
    handler._api = True
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    with _lock:
        old = _links.get(link.id)
        _links[link.id] = link
    if old:
        _close(old)             # that Mac reconnected; the newest connection counts
    handler.connection.settimeout(QUIET_SECONDS)
    print(f"Devices: {link.name} connected")
    try:
        while True:
            kind, size = struct.unpack(">cI", _read_exact(handler.rfile, 5))
            if size > (MAX_FRAME if kind == b"F" else MAX_JSON):
                raise ValueError("oversized message")
            body = _read_exact(handler.rfile, size)
            if _links.get(link.id) is not link:
                return
            if kind == b"F" and body[:2] == b"\xff\xd8":
                live_feed.frame(link, body)
            elif kind == b"J":
                _take(link, json.loads(body))
            else:
                raise ValueError("unexpected message")
    except (EOFError, OSError):
        pass
    except (ValueError, TypeError) as exc:
        print(f"Devices: {link.name}:", exc)
    finally:
        with _lock:
            if _links.get(link.id) is link:
                del _links[link.id]
        link.hang_up()
        live_feed.gone(link)
        spl.gone(link)
        print(f"Devices: {link.name} disconnected")


# ---------- for the rest of the server ----------

def reaper_link():
    """The connected Mac with REAPER: one where it's open, else one that has it.
    This Mac comes first. None if nobody has it."""
    with _lock:
        links = sorted(_links.values(), key=lambda link: link.id != SERVER_ID)
    for state in ("open", "closed"):
        for link in links:
            if link.reaper == state:
                return link
    return None


def listing():
    with _lock:
        links, paired = dict(_links), _paired()
    result = []
    if SERVER_ID not in links and TOKEN:        # only a Mac's server has an app beside it
        result.append({"id": SERVER_ID, "name": "Control Server", "online": False, "server": True})
    for identifier in [SERVER_ID] + sorted(paired, key=lambda key: str(paired[key].get("name", "")).lower()):
        link = links.get(identifier)
        if link:
            result.append({"id": identifier, "name": link.name, "online": True, "server": identifier == SERVER_ID,
                           "app": link.app, "meter": link.meter, "program": link.program, "reaper": link.reaper,
                           "sending": {"meter": spl.owner() is link, "program": live_feed.owner() is link}})
        elif identifier != SERVER_ID:
            result.append({"id": identifier, "name": paired[identifier].get("name", "A Mac"), "online": False, "server": False})
    return {"devices": result}


def get(handler, path):
    if path != "/api/devices":
        return False
    handler.send_json(200, listing())
    return True


def post(handler, path):
    if path == "/api/devices/link":
        _link(handler)
        return True
    action = {"/api/devices/pair": _pair, "/api/devices/forget": _forget}.get(path)
    if not action:
        return False
    # A custom header can't be sent by another website without permission this
    # server never gives.
    if handler.headers.get("X-AVControl") != "1":
        handler.close_connection = True
        handler.send_json(403, {"message": "Not allowed."})
    elif pin.allow(handler):
        try:
            action(handler)
        except (ValueError, TypeError):
            handler.send_json(400, {"message": "That request wasn't understood."})
        except OSError:
            handler.send_json(500, {"message": "That couldn't be saved on the server."})
    return True
