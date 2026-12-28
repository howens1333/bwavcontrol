"""Calls for help from the Kids Room to the Auditorium.

Two servers, one on each side, and only the Auditorium's ever connects:

    Kids Room    keeps the current call. Its touchscreen starts one, and shows
                 whether anybody downstairs has answered.
    Auditorium   asks the Kids Room for a call every POLL_SECONDS (POST
                 /api/room/calls), and shows it only on the screens switched on
                 for calls on the Devices page. No screen is on by default.

So the Kids Room's router needs one opening (port 8080), and the Auditorium's
needs none. A screen is known by its network address, or in the Control app by
an identifier of its own, which keeps working when the address changes.
"""
import http.client
import json
import os
import re
import secrets
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlparse

import pin

REASONS = {"sound": "Sound", "tv": "TV", "person": "Someone please come up", "test": "This is only a test"}
POLL_SECONDS = 2
LOST_SECONDS = 10               # this long without a word: the other room can't be reached
LATE_SECONDS = 60               # unanswered this long: say so, and show who to phone
END_SECONDS = 15 * 60           # nobody answered; it would only be confusing by now
SEEN_SECONDS = 5 * 60           # how long the Kids Room shows that someone answered
AWAKE_SECONDS = 40              # a screen that hasn't asked for this long isn't showing anything
TOLD_SECONDS = 8                # how long the other screens show who answered
MAX_SCREENS = 100

_lock = threading.RLock()


# ==== Kids Room ===============================================================

_call = {}                      # id, reason, at, got, by, seen
_down = {"at": None, "on": 0, "awake": 0}   # the last word from the Auditorium


def _tidy(now):
    if _call and (now - _call["at"] > END_SECONDS or (_call["seen"] and now - _call["seen"] > SEEN_SECONDS)):
        _call.clear()


def view():
    """For the Kids Room's own screen. can: off = never set up, lost, ready."""
    now = time.monotonic()
    with _lock:
        _tidy(now)
        lost = _down["at"] is None or now - _down["at"] > LOST_SECONDS
        can = "off" if _down["at"] is None or not _down["on"] else "lost" if lost or not _down["awake"] else "ready"
        if not _call:
            return {"can": can, "state": ""}
        state = ("seen" if _call["seen"] else "lost" if can != "ready" and now - _call["at"] > 5
                 else "late" if now - _call["at"] > LATE_SECONDS else "sent" if _call["got"] else "sending")
        return {"can": can, "state": state, "reason": REASONS[_call["reason"]], "by": _call["by"]}


def start(reason):
    """Starts a call; False if nobody downstairs could see it."""
    if reason not in REASONS or reason == "test":
        raise ValueError("Choose what you need help with.")
    with _lock:
        if view()["can"] != "ready":
            return False
        if _call and not _call["seen"]:
            _call["reason"] = reason            # changed their mind; still the same call
        else:
            _call.clear()
            _call.update(id=secrets.token_hex(6), reason=reason, at=time.monotonic(), got=False, by="", seen=None)
    print("Kids Room: call for help:", REASONS[reason])
    return True


def stop():
    with _lock:
        _call.clear()


def answer_auditorium(body):
    """The Auditorium says how many screens are listening, and who answered."""
    now = time.monotonic()
    on, awake, seen = body.get("on"), body.get("awake"), body.get("seen")
    if type(on) is not int or type(awake) is not int:
        raise ValueError("That request isn't readable.")
    with _lock:
        _down.update(at=now, on=on, awake=awake)
        _tidy(now)
        if isinstance(seen, dict) and _call and seen.get("id") == _call["id"] and not _call["seen"]:
            _call.update(seen=now, by=_name(seen.get("by", "")))
        if not _call or _call["seen"]:
            return {"kids": True, "call": None}
        _call["got"] = _call["got"] or awake > 0
        return {"kids": True, "call": {"id": _call["id"], "reason": _call["reason"], "seconds": int(now - _call["at"])}}


# ==== Auditorium ==============================================================

_FILE = os.path.join(os.environ.get("AVCONTROL_DATA_DIR") or os.path.dirname(os.path.abspath(__file__)), "kids_calls.json")
_ADDRESS = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9.-]{0,98}[A-Za-z0-9])?)(?::([0-9]{1,5}))?$")
_APP = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_ID = re.compile(r"^(?:server|app-[A-Za-z0-9-]{8,64}|at-[0-9A-Fa-f.:]{2,45})$")

_config = {"address": "", "screens": {}}    # screens: id -> {"name", "on"}
_here = {}                      # screen id -> {"at", "kind", "address", "name"}
_link = {"state": "unset"}      # unset, trying, ok, down, wrong
_now = {}                       # the call being shown: id, reason, at
_told = {}                      # who answered the last one: id, by, at
_owed = {}                      # an answer the Kids Room hasn't been told yet
_wake = threading.Event()


def _name(text):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text)).strip()[:30]


def _clean(data):
    if not isinstance(data, dict) or not isinstance(data.get("screens", {}), dict):
        raise ValueError("That request isn't readable.")
    address = re.sub(r"^https?://|/+$", "", str(data.get("address", "")).strip(), flags=re.I)
    found = _ADDRESS.match(address)
    if address and not (found and 0 < int(found.group(2) or 8080) < 65536):
        raise ValueError("The address looks like 192.168.1.50.")
    screens = {}
    for key, item in data.get("screens", {}).items():
        if not _ID.match(key) or not isinstance(item, dict):
            raise ValueError("That request isn't readable.")
        screens[key] = {"name": _name(item.get("name", "")), "on": item.get("on") is True}
    if len(screens) > MAX_SCREENS:
        raise ValueError("That's too many screens. Remove some first.")
    return {"address": address, "screens": screens}


def _load():
    try:
        with open(_FILE, encoding="utf-8") as f:
            _config.update(_clean(json.load(f)))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        print("Kids calls settings error:", repr(exc))
        try:
            os.replace(_FILE, _FILE + ".unreadable")
        except OSError:
            pass


def _store(config):
    fd, temp = tempfile.mkstemp(prefix=".kids-calls-", dir=os.path.dirname(_FILE))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, _FILE)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    _config.update(config)


def _counts():
    now = time.monotonic()
    on = [key for key, item in _config["screens"].items() if item["on"]]
    return len(on), sum(1 for key in on if key in _here and now - _here[key]["at"] < AWAKE_SECONDS)


def _ask(address, body):
    host, port = _ADDRESS.match(address).groups()
    connection = http.client.HTTPConnection(host, int(port or 8080), timeout=4)
    try:
        connection.request("POST", "/api/room/calls", json.dumps(body), {"Content-Type": "application/json", "X-AVControl": "1"})
        reply = connection.getresponse()
        raw = reply.read(4000)
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return data if reply.status == 200 and isinstance(data, dict) and data.get("kids") is True else None
    finally:
        connection.close()


def _round():
    """One question to the Kids Room."""
    with _lock:
        address, owed = _config["address"], dict(_owed)
        on, awake = _counts()
    if not address:
        with _lock:
            _link["state"] = "unset"
            if _now.get("reason") != "test":
                _now.clear()
        return
    try:
        reply = _ask(address, dict({"on": on, "awake": awake}, **({"seen": owed} if owed else {})))
        state = "ok" if reply else "wrong"
    except (OSError, http.client.HTTPException, ValueError):
        reply, state = None, "down"
    with _lock:
        if address != _config["address"]:
            return
        if state != _link["state"]:
            print("Kids Room calls:", {"ok": "connected", "down": "can't reach " + address, "wrong": address + " isn't the Kids Room"}[state])
        _link["state"] = state
        if not reply:
            return                              # keep showing a call that already came through
        if owed and _owed == owed:
            _owed.clear()
        call = reply.get("call")
        valid = isinstance(call, dict) and isinstance(call.get("id"), str) and call.get("reason") in REASONS
        # Answered here a moment ago, while this question was on its way.
        if valid and call["id"] != _told.get("id"):
            seconds = call.get("seconds") if type(call.get("seconds")) is int else 0
            if call["id"] != _now.get("id"):
                print("Kids Room needs help:", REASONS[call["reason"]])
                _now.clear()
                _now.update(id=call["id"], at=time.monotonic() - seconds)
            _now["reason"] = call["reason"]
        elif not valid and _now.get("reason") != "test":
            _now.clear()


def _rounds():
    while True:
        try:
            _round()
        except Exception as exc:                # one odd reply must never end this
            print("Kids calls error:", repr(exc))
        with _lock:
            if _now and time.monotonic() - _now["at"] > END_SECONDS:
                _now.clear()
        _wake.wait(POLL_SECONDS)
        _wake.clear()


def begin():
    _load()
    threading.Thread(target=_rounds, daemon=True).start()


def _who(handler, app, name=""):
    """(id, kind, address) of the screen asking."""
    address = handler.client_address[0]
    if app and _APP.match(app):
        return "app-" + app, "Control app", address
    if address == "127.0.0.1" or address == handler.connection.getsockname()[0]:
        return "server", "Browser on the server’s Mac", address
    agent = handler.headers.get("User-Agent", "")
    kind = ("iPhone" if "iPhone" in agent else "iPad" if "iPad" in agent else "Touchscreen" if re.search("Crestron|Android|Linux", agent)
            else "Mac" if "Macintosh" in agent else "Computer" if "Windows" in agent else "Screen")
    return "at-" + address, kind, address


def _label(key):
    item, seen = _config["screens"].get(key) or {}, _here.get(key) or {}
    return item.get("name") or seen.get("name") or seen.get("kind") or "A screen"


def _screen(handler):
    query = parse_qs(urlparse(handler.path).query)
    key, kind, address = _who(handler, query.get("app", [""])[0])
    now = time.monotonic()
    with _lock:
        if "hidden" not in query:               # a tab nobody can see doesn't count
            if key not in _here and len(_here) >= MAX_SCREENS:
                del _here[min(_here, key=lambda k: _here[k]["at"])]
            _here[key] = {"at": now, "kind": kind, "address": address, "name": _name(query.get("name", [""])[0])}
        on = bool((_config["screens"].get(key) or {}).get("on"))
        reply = {"on": on, "every": 3 if on else 10 if _config["address"] else 30, "call": None, "told": None}
        if on and _now:
            reply["call"] = {"id": _now["id"], "reason": REASONS[_now["reason"]], "test": _now["reason"] == "test",
                             "seconds": int(now - _now["at"])}
        elif on and _told and now - _told["at"] < TOLD_SECONDS:
            reply["told"] = {"id": _told["id"], "by": _told["by"], "you": _told["key"] == key}
    handler.send_json(200, reply)


def _listing():
    now = time.monotonic()
    with _lock:
        keys = set(_config["screens"]) | set(_here)
        rows = []
        for key in keys:
            item, seen = _config["screens"].get(key) or {}, _here.get(key) or {}
            rows.append({"id": key, "name": item.get("name", ""), "label": _label(key), "on": bool(item.get("on")), "kind": seen.get("kind", ""),
                         "address": seen.get("address") or (key[3:] if key.startswith("at-") else ""),
                         "awake": bool(seen) and now - seen["at"] < AWAKE_SECONDS})
        rows.sort(key=lambda r: (not r["on"], not r["awake"], r["label"].lower(), r["id"]))
        return {"address": _config["address"], "link": _link["state"], "screens": rows, "calling": bool(_now)}


def _body(handler):
    length = int(handler.headers.get("Content-Length") or 0)
    if not 0 < length <= 30000:
        handler.close_connection = True
        raise ValueError("That request isn't readable.")
    data = json.loads(handler.rfile.read(length))
    if not isinstance(data, dict):
        raise ValueError("That request isn't readable.")
    return data


def _answer(handler, body):
    key = _who(handler, str(body.get("app", "")))[0]
    with _lock:
        if not (_config["screens"].get(key) or {}).get("on"):
            handler.send_json(403, {"message": "This screen isn't set up for Kids Room calls."})
            return
        if _now and body.get("id") == _now["id"]:       # otherwise someone else was quicker
            by, test = _label(key), _now["reason"] == "test"
            _told.clear()
            _told.update(id=_now["id"], by=by, key=key, at=time.monotonic())
            if not test:
                _owed.clear()
                _owed.update(id=_now["id"], by=by)
            _now.clear()
            print("Kids Room call answered on", by)
    _wake.set()
    handler.send_json(200, {})


def _test(handler, body):
    with _lock:
        if not _counts()[0]:
            raise ValueError("Switch on at least one screen first.")
        if _now and _now["reason"] != "test":
            raise ValueError("The Kids Room is calling right now.")
        _now.clear()
        _now.update(id=secrets.token_hex(6), reason="test", at=time.monotonic())
    handler.send_json(200, _listing())


def _save(handler, body):
    config = _clean(body)
    with _lock:
        moved = config["address"] != _config["address"]
        _store(config)
        for key in [k for k in _here if k not in config["screens"] and time.monotonic() - _here[k]["at"] > AWAKE_SECONDS]:
            del _here[key]                      # removed on the page
        if moved:
            _link["state"] = "trying" if config["address"] else "unset"
            _owed.clear()
            if _now.get("reason") != "test":
                _now.clear()
    _wake.set()
    handler.send_json(200, _listing())


def get(handler, path):
    if path == "/api/calls":
        _screen(handler)
    elif path == "/api/calls/screens":
        handler.send_json(200, _listing())
    else:
        return False
    return True


def post(handler, path):
    # Answering is for anyone at a screen that shows the call. The rest needs the PIN.
    action = {"/api/calls/answer": _answer, "/api/calls/test": _test, "/api/calls/screens": _save}.get(path)
    if not action:
        return False
    if handler.headers.get("X-AVControl") != "1":       # another website can't add this
        handler.close_connection = True
        handler.send_json(403, {"message": "Not allowed."})
        return True
    if action is not _answer and not pin.allow(handler):
        return True
    try:
        action(handler, _body(handler))
    except (ValueError, TypeError, AttributeError) as exc:
        said = str(exc) if type(exc) is ValueError else "That request isn't readable."
        handler.send_json(400, {"message": said})
    except OSError as exc:
        print("Kids calls settings error:", repr(exc))
        handler.send_json(500, {"message": "That couldn't be saved on the server."})
    return True
