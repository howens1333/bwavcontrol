"""The Server card on the Devices page: what runs here, restarting it, and updates.

    GET  /api/server            what is running, and the last thing that was asked
    POST /api/server/do         {"do": one of DOES}; needs the PIN every time
    POST /api/server/check      looks for a new version now

This server has no rights of its own to restart or update anything. On Linux it leaves a
request in its data folder, and a small root service (linux/avcontrol.py, helper) does it,
if it is one of a few fixed words, and writes how it went in JOB. On a Mac there is no
helper: Control Server updates itself, so those buttons aren't offered.
"""
import importlib.util
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time

import pin

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("AVCONTROL_DATA_DIR") or HERE
ASK = os.path.join(DATA, "ask.json")
JOB = os.environ.get("AVCONTROL_JOB_FILE", "/run/avcontrol/job.json")
HELPER = os.environ.get("AVCONTROL_HELPER_FILE", "/etc/systemd/system/avcontrol-helper.path")
VERSION = os.environ.get("AVCONTROL_VERSION", "dev")
LINUX = sys.platform.startswith("linux")
DOES = ("update", "restart auditorium", "restart kids", "restart companion")
CHECK_SECONDS = 6 * 3600        # how often it looks for a new version while someone has the page open
ASK_SECONDS = 20                # the helper starts within a second or two
JOB_SECONDS = 15 * 60           # nothing takes this long
BOOT = secrets.token_hex(4)     # a new one each time this server starts

_lock = threading.RLock()
_asked = {}                     # id, do, at: what the helper hasn't started on yet
_update = {"state": "unknown", "version": "", "message": "", "at": None}    # unknown, checking, newest, ready, failed
_companion = {"up": None, "at": 0.0, "busy": False}


# ---- about this computer ------------------------------------------------------------

def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read(4000).strip()
    except (OSError, ValueError):
        return ""


def _uptime():
    try:
        return int(float(_read("/proc/uptime").split()[0]))
    except (IndexError, ValueError):
        return None


def _heat():
    """The processor's temperature in Fahrenheit, or None."""
    best = None
    try:
        zones = sorted(os.listdir("/sys/class/thermal"))
    except OSError:
        return None
    for zone in zones:
        folder = "/sys/class/thermal/" + zone
        value = _read(folder + "/temp") if zone.startswith("thermal_zone") else ""
        if re.fullmatch(r"[0-9]{4,6}", value) and 5000 < int(value) < 130000:
            fahrenheit = round(int(value) / 1000 * 9 / 5 + 32)
            if _read(folder + "/type") == "x86_pkg_temp":
                return fahrenheit
            best = best or fahrenheit
    return best


def _address(handler):
    own = handler.connection.getsockname()[0]
    if own.startswith("127."):
        try:                                    # nothing is sent; this only asks which way out there is
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 9))
                own = s.getsockname()[0]
        except OSError:
            pass
    return own


# ---- Companion ------------------------------------------------------------------------

def _where():
    return os.environ.get("COMPANION_HOST", "192.168.0.100"), int(os.environ.get("COMPANION_PORT", "8000"))   # as in server.py


def _knock():
    try:
        with socket.create_connection(_where(), timeout=3):
            up = True
    except (OSError, ValueError):
        up = False
    with _lock:
        _companion.update(up=up, at=time.monotonic(), busy=False)


def _companion_now():
    """What we last knew, and asks again behind the page's back."""
    with _lock:
        if not _companion["busy"] and (_companion["up"] is None or time.monotonic() - _companion["at"] > 3):
            _companion["busy"] = True
            threading.Thread(target=_knock, daemon=True).start()
        up = _companion["up"]
    host, port = _where()
    here = host in ("127.0.0.1", "localhost", "::1")
    version = re.match(r"[0-9]+\.[0-9]+\.[0-9]+", _read("/opt/companion/BUILD").lstrip("v")) if here and LINUX else None
    return {"up": up, "host": "" if here else host, "port": port, "version": version.group() if version else "",
            "restart": helper() and here and os.path.exists("/etc/systemd/system/companion.service")}


# ---- updates ----------------------------------------------------------------------------

def _tool():
    """linux/avcontrol.py, which knows where updates are."""
    spec = importlib.util.spec_from_file_location("avcontrol_linux", os.path.join(HERE, "linux", "avcontrol.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _look():
    try:
        tool = _tool()
        try:
            version = tool.newest()[0]
            ready = bool(tool.numbers(VERSION)) and tool.numbers(version) > tool.numbers(VERSION)
            found = {"state": "ready" if ready else "newest", "version": version, "message": ""}
        except tool.Stop as stop:
            found = {"state": "failed", "version": "", "message": str(stop)}
    except Exception as exc:                    # never leave the page waiting
        print("Update check error:", repr(exc))
        found = {"state": "failed", "version": "", "message": "Can’t look for updates right now."}
    with _lock:
        _update.update(found, at=time.monotonic())


def check(now=False):
    with _lock:
        old = _update["at"] is None or time.monotonic() - _update["at"] > (600 if _update["state"] == "failed" else CHECK_SECONDS)
        if not LINUX or _update["state"] == "checking" or not (now or old):
            return
        _update.update(state="checking")
    threading.Thread(target=_look, daemon=True).start()


# ---- asking the helper --------------------------------------------------------------------

def helper():
    return LINUX and os.path.exists(HELPER)


def job():
    """The newest thing that was asked: id, do, state (working, done, failed), step, message, version, before."""
    try:
        last = json.loads(_read(JOB) or "{}")
        if not isinstance(last, dict):
            last = {}
    except ValueError:
        last = {}
    with _lock:
        if _asked and last.get("id") == _asked["id"]:
            _asked.clear()
        if _asked:
            waited = time.monotonic() - _asked["at"]
            if waited > ASK_SECONDS:
                try:
                    os.unlink(ASK)
                except OSError:
                    pass
            return {"id": _asked["id"], "do": _asked["do"], "step": 0, "state": "failed" if waited > ASK_SECONDS else "working",
                    "message": "The server didn’t start on it. Restart the server computer, then try again." if waited > ASK_SECONDS else ""}
    if not last:
        return None
    if last.get("state") == "working" and time.time() - float(last.get("at") or 0) > JOB_SECONDS:
        last.update(state="failed", message="That stopped partway. Restart the server computer, then try again.")
    return {k: last.get(k, "") for k in ("id", "do", "state", "step", "message", "version", "before")}


def _do(handler, body):
    what = body.get("do")
    if what not in DOES:
        raise ValueError("That request isn't readable.")
    if not helper():
        raise ValueError("This server can’t do that from here.")
    with _lock:
        if (job() or {}).get("state") == "working":
            handler.send_json(409, {"message": "Something is already restarting. Wait for it to finish."})
            return
        asked = {"id": secrets.token_hex(8), "do": what}
        fd, temp = tempfile.mkstemp(prefix=".ask-", dir=DATA)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(asked, f)
            os.replace(temp, ASK)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        _asked.update(asked, at=time.monotonic())
    print("Devices page:", what)
    handler.send_json(200, {"job": job()})


def _check(handler, body):
    check(now=True)
    handler.send_json(200, view(handler))


def view(handler):
    check()
    with _lock:
        update = {k: _update[k] for k in ("state", "version", "message")}
    return {"version": VERSION, "boot": BOOT, "linux": LINUX, "helper": helper(), "pin": bool(pin.PIN),
            "address": _address(handler), "uptime": _uptime() if LINUX else None, "heat": _heat() if LINUX else None,
            "update": update, "companion": _companion_now(), "job": job()}


def get(handler, path):
    if path != "/api/server":
        return False
    handler.send_json(200, view(handler))
    return True


def post(handler, path):
    action = {"/api/server/do": _do, "/api/server/check": _check}.get(path)
    if not action:
        return False
    if handler.headers.get("X-AVControl") != "1":       # another website can't add this
        handler.close_connection = True
        handler.send_json(403, {"message": "Not allowed."})
        return True
    # Restarting is as disruptive as power, so it needs a fresh PIN each time.
    if action is _do and pin.PIN and not pin.take_pass(handler):
        handler.close_connection = True
        handler.send_json(401, {"pinRequired": True, "message": "Enter the PIN."})
        return True
    try:
        length = int(handler.headers.get("Content-Length") or 0)
        if not 0 < length <= 1000:
            handler.close_connection = True
            raise ValueError("That request isn't readable.")
        body = json.loads(handler.rfile.read(length))
        if not isinstance(body, dict):
            raise ValueError("That request isn't readable.")
        action(handler, body)
    except json.JSONDecodeError:
        handler.send_json(400, {"message": "That request isn't readable."})
    except ValueError as exc:
        handler.send_json(400, {"message": str(exc)})
    except OSError as exc:
        print("Devices page error:", repr(exc))
        handler.send_json(500, {"message": "That couldn’t be asked on the server."})
    return True
