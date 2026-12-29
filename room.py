"""Kids Room: one touchscreen, a Behringer XR12, an Apple TV and a TV.

Used only when AVCONTROL_ROOM=kids (the Mac app's Configuration window); then
server.py serves this room's pages and nothing from the Auditorium.

The mixer is spoken to directly (xair.py) so the sliders show its real levels.
The TV and Apple TV go through Companion buttons, chosen in Room Settings.
The lights are presets of an ETC Paradigm, turned on directly (paradigm.py).

Volunteers' controls need no PIN and can't pass the limits set for each input,
which are enforced here. Admin and settings need the PIN, and lock again after
ADMIN_SECONDS without a change.
"""
import http.client
import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from datetime import datetime

import kids_calls
import paradigm
import pin
import xair

KIDS = os.environ.get("AVCONTROL_ROOM", "").strip().lower() == "kids"
TITLE = "Kids Room"
# Never fall back to the Auditorium's Companion.
COMPANION_HOST = os.environ.get("COMPANION_HOST", "").strip() or "127.0.0.1"
COMPANION_PORT = int(os.environ.get("COMPANION_PORT") or 8000)
ADMIN_SECONDS = 300
CHECK_SECONDS = 10
WINDOW = 10 * 60                    # a nightly job missed by more than this waits for tomorrow
DEMO = "demo"                       # as the mixer address: pretend equipment

_DATA_FILE = os.path.join(os.environ.get("AVCONTROL_DATA_DIR") or os.path.dirname(os.path.abspath(__file__)),
                          "kids_room.json")

# Input id -> mixer channels. 5 to 12 are used as stereo pairs.
CHANNELS = {"1": (1,), "2": (2,), "3": (3,), "4": (4,), "5-6": (5, 6), "7-8": (7, 8), "9-10": (9, 10), "11-12": (11, 12)}
MAIN = "main"
MAX_LIGHTS = 4                      # what fits in a row on the touchscreen
KEYS = ("up", "down", "left", "right", "ok", "back", "play")
BUTTONS = ("tvOn", "tvOff", "wake", "playlister") + KEYS
LOGO_MINUTES = (0, 2, 5, 10, 20, 30, 60)       # 0 = only when the logo is tapped
PLACE = re.compile(r"^[1-9]\d?/\d{1,2}/\d{1,2}$")
CLOCK = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
HOST = re.compile(r"^[A-Za-z0-9.-]{0,100}$")

PAGES = {"/": "/kids.html", "/index.html": "/kids.html", "/setup": "/kids-setup.html"}
FILES = {"/kids.html", "/kids.css", "/kids.js", "/kids-setup.html", "/kids-setup.js", "/pin.js", "/ui.js", "/welcome.js"}
# What the Auditorium's server must not hand out as plain files.
ONLY_KIDS = {f for f in FILES if f.startswith("/kids")}
ASSET = re.compile(r"^/assets/[\w-]+\.(?:png|webp)$")


# ---- settings ----------------------------------------------------------------

# The Help page until someone edits it in Room Settings. The limits are what
# still fits the touchscreen without scrolling.
HELP_TOPICS, HELP_STEPS, HELP_TITLE, HELP_STEP = 6, 5, 30, 100
_WALL = "Check that the speaker switch on the wall is on."
HELP = [
    {"title": "No sound from the mic", "steps": ["Check that the switch on the mic is on.", "On the Room page, make sure it says On, not Muted.",
                                                 "Put fresh batteries in the mic.", _WALL]},
    {"title": "Nothing on the TV", "steps": ["On the Room page, press TV on or off, then Turn on. Give it 30 seconds.", "Press Reopen Playlister.",
                                             "Press the power button on the TV’s own remote."]},
    {"title": "Video has no sound", "steps": ["On the Room page, make sure Playlister says On.", "Slide Playlister up a little.", _WALL]},
    {"title": "Loud squeal", "steps": ["Mute the mic right away.", "Move the mic away from the speakers.", "Turn the mic down a little, then unmute it."]},
    {"title": "Something else", "steps": ["On the Room page, press Back to normal.", "Turn the TV off, then turn it on again.",
                                          "Press Reopen Playlister and give it a minute."]},
]


def _default_input(name="", show=False, lo=-30, hi=0):
    # normal/muted/eq/lowCut stay None until someone saves a normal: nothing made up is ever sent.
    return {"name": name, "show": show, "lo": lo, "hi": hi, "normal": None, "muted": None, "eq": None, "lowCut": None}


def _defaults():
    inputs = {i: _default_input() for i in CHANNELS}
    inputs["1"] = _default_input("Microphone", True)
    inputs["5-6"] = _default_input("Playlister", True)
    inputs[MAIN] = _default_input("Speakers")
    return {"mixer": "", "appleTV": "", "contact": "", "tvOffAt": "21:00", "soundAt": "03:00", "logoAfter": 5, "help": HELP,
            "inputs": inputs, "buttons": {b: "" for b in BUTTONS}, "lights": {"address": "", "presets": []}}


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError("A level is out of range.")
    return round(float(value), 1)


def _text(value, limit):
    if not isinstance(value, str):
        raise ValueError("Something in the settings isn't text.")
    return " ".join(value.split())[:limit]


def _whole(value, limit, what):
    """Like _text, but says so instead of cutting an instruction short."""
    text = _text(value, 1000)
    if len(text) > limit:
        raise ValueError("Help page: shorten “%s…” to %d letters. %s is too long to fit." % (text[:24], limit, what))
    return text


def _clean_help(topics):
    if not isinstance(topics, list):
        raise ValueError("The Help page isn't readable.")
    out = []
    for topic in topics:
        title = _whole(topic.get("title", ""), HELP_TITLE, "The problem")
        steps = [s for s in (_whole(step, HELP_STEP, "The step") for step in topic.get("steps", [])) if s]
        if not title and not steps:
            continue
        if not title:
            raise ValueError("Help page: every problem needs a name.")
        if not 1 <= len(steps) <= HELP_STEPS:
            raise ValueError("Help page: “%s” needs 1 to %d steps." % (title, HELP_STEPS))
        out.append({"title": title, "steps": steps})
    if not 1 <= len(out) <= HELP_TOPICS:
        raise ValueError("The Help page needs 1 to %d problems." % HELP_TOPICS)
    return out


def _clean_lights(given):
    if not isinstance(given, dict) or not isinstance(given.get("presets", []), list):
        raise ValueError("The Lights settings aren't readable.")
    address, presets = _text(given.get("address", ""), 100), []
    if not HOST.match(address):
        raise ValueError("The lights address isn't valid.")
    for item in given.get("presets", [])[:100]:
        number, name, show = item.get("id"), _text(item.get("name", ""), 16), item.get("show") is True
        if type(number) is not int or not 0 <= number <= 9999 or number in [p["id"] for p in presets]:
            raise ValueError("The Lights settings aren't readable.")
        if show and not name:
            raise ValueError("Lights: give every preset on the touchscreen a name.")
        presets.append({"id": number, "name": name, "show": show, "ask": item.get("ask") is True})
    if sum(p["show"] for p in presets) > MAX_LIGHTS:
        raise ValueError("Lights: only %d presets fit on the touchscreen." % MAX_LIGHTS)
    return {"address": address, "presets": presets}


def _clean(data):
    """Checked settings; raises ValueError with something a person can act on."""
    out = _defaults()
    if not isinstance(data, dict):
        raise ValueError("The settings aren't readable.")
    for key, label in (("mixer", "mixer"), ("appleTV", "Apple TV")):
        out[key] = _text(data.get(key, ""), 100)
        if not HOST.match(out[key]):
            raise ValueError("The %s address isn't valid." % label)
    out["contact"] = _text(data.get("contact", ""), 80)
    out["logoAfter"] = data.get("logoAfter", out["logoAfter"])
    if type(out["logoAfter"]) is not int or out["logoAfter"] not in LOGO_MINUTES:
        raise ValueError("Choose when the logo shows from the list.")
    out["help"] = _clean_help(data.get("help", HELP))
    out["lights"] = _clean_lights(data.get("lights", {}))
    for key in ("tvOffAt", "soundAt"):
        out[key] = _text(data.get(key, out[key]), 5)
        if out[key] and not CLOCK.match(out[key]):
            raise ValueError("Times look like 21:00.")
    for key in BUTTONS:
        place = _text((data.get("buttons") or {}).get(key, ""), 9)
        if place and not PLACE.match(place):
            raise ValueError("Companion buttons look like 1/0/3: page, row, column.")
        out["buttons"][key] = place
    for key, item in out["inputs"].items():
        given = (data.get("inputs") or {}).get(key)
        if given is None:
            continue
        item["name"] = _text(given.get("name", ""), 14)
        item["show"] = given.get("show") is True and key != MAIN
        if item["show"] and not item["name"]:
            raise ValueError("Give input %s a name so volunteers know what it is." % key)
        item["lo"], item["hi"] = _number(given.get("lo"), -60, 10), _number(given.get("hi"), -60, 10)
        if item["lo"] >= item["hi"]:
            raise ValueError("%s: Quietest has to be lower than Loudest." % (item["name"] or key))
        if given.get("normal") is not None:
            level = _number(given["normal"], -90, 10)
            item["normal"] = max(item["lo"], min(item["hi"], level)) if item["show"] else level
            item["muted"] = given.get("muted") is True
        if isinstance(given.get("eq"), list) and len(given["eq"]) == 4:
            item["eq"] = [_number(g, -15, 15) for g in given["eq"]]
        if isinstance(given.get("lowCut"), bool):
            item["lowCut"] = given["lowCut"]
    return out


_lock = threading.RLock()
_settings = _defaults()


def _load():
    global _settings
    try:
        with open(_DATA_FILE, encoding="utf-8") as f:
            _settings = _clean(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as exc:
        # Keep the unreadable file for a person to look at rather than overwrite it.
        print("Kids Room settings error:", repr(exc))
        try:
            os.replace(_DATA_FILE, _DATA_FILE + ".unreadable")
        except OSError:
            pass


def _store(settings):
    global _settings
    folder = os.path.dirname(_DATA_FILE)
    fd, temp = tempfile.mkstemp(prefix=".kids-room-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, _DATA_FILE)
    except OSError:
        if os.path.exists(temp):
            os.unlink(temp)
        raise
    _settings = settings


# ---- the mixer -----------------------------------------------------------------

def _paths(key, what):
    return ["/lr" + what] if key == MAIN else ["/ch/%02d%s" % (n, what) for n in CHANNELS[key]]


FADER, ON, EQ_ON, LOW_CUT = "/mix/fader", "/mix/on", "/eq/on", "/preamp/hpon"


def _band(n):
    return "/eq/%d/g" % (n + 1)


def _watched():
    watch = []
    for key in list(CHANNELS) + [MAIN]:
        watch += [_paths(key, FADER)[0], _paths(key, ON)[0]]
        if key != MAIN:
            watch += [_paths(key, w)[0] for w in [LOW_CUT] + [_band(n) for n in range(4)]]
    return watch


mixer = None                        # set by start()
_fake = None


def _connect():
    global _fake
    host = _settings["mixer"]
    if host.lower() == DEMO:
        import xair_sim
        _fake = _fake or xair_sim.FakeMixer()
        mixer.connect("127.0.0.1", _fake.port)
    else:
        mixer.connect(host)


def _demo():
    return _settings["mixer"].lower() == DEMO


def _db(key):
    fader = mixer.get(_paths(key, FADER)[0])
    return None if fader is None else xair.to_db(fader)


def _muted(key):
    on = mixer.get(_paths(key, ON)[0])
    return None if on is None else not on


def _set_db(key, db):
    silent = _muted(key)                # nobody hears it move, so be there before any unmute
    for path in _paths(key, FADER):
        (mixer.set if silent else mixer.glide)(path, xair.from_db(db))


def _set_muted(key, muted):
    for path in _paths(key, ON):
        mixer.set(path, 0 if muted else 1)


def _set_eq(key, band, db):
    for path in _paths(key, EQ_ON):
        mixer.set(path, 1)
    for path in _paths(key, _band(band)):
        mixer.set(path, float((db + 15) / 30))


def _set_low_cut(key, on):
    for path in _paths(key, LOW_CUT):
        mixer.set(path, 1 if on else 0)


def _eq(key):
    gains = [mixer.get(_paths(key, _band(n))[0]) for n in range(4)]
    return None if None in gains else [round(g * 30 - 15, 1) for g in gains]


def _saved():
    return any(i["normal"] is not None for i in _settings["inputs"].values())


def back_to_normal():
    """Every input that has a saved normal goes back to it."""
    if not mixer.online:
        return False
    for key, item in _settings["inputs"].items():
        if item["normal"] is None:
            continue
        if item["muted"]:
            _set_muted(key, True)       # quieter first, louder last
        _set_db(key, item["normal"])
        if key != MAIN:
            for n, gain in enumerate(item["eq"] or []):
                _set_eq(key, n, gain)
            if item["lowCut"] is not None:
                _set_low_cut(key, item["lowCut"])
        if not item["muted"]:
            _set_muted(key, False)
    return True


def save_normal():
    """The mixer as it is now becomes normal. Limits widen if they have to."""
    with _lock:
        settings = json.loads(json.dumps(_settings))
        for key, item in settings["inputs"].items():
            db, muted = _db(key), _muted(key)
            if db is None or muted is None:
                return False
            item["normal"], item["muted"] = round(db, 1), muted
            if item["show"]:
                db = max(-60.0, round(db, 1))
                item["normal"], item["lo"], item["hi"] = db, min(item["lo"], db), max(item["hi"], db)
                if item["lo"] == item["hi"]:
                    item["lo"], item["hi"] = max(-60.0, db - 5), min(10.0, db + 5)
            if key != MAIN:
                item["eq"] = _eq(key)
                low_cut = mixer.get(_paths(key, LOW_CUT)[0])
                item["lowCut"] = None if low_cut is None else bool(low_cut)
        _store(settings)
    return True


# ---- lights ------------------------------------------------------------------------

lights = None                       # set by start()
_fake_lights = None


def _connect_lights():
    global _fake_lights
    if _demo():
        import paradigm_sim
        _fake_lights = _fake_lights or paradigm_sim.FakeParadigm()
        lights.connect("127.0.0.1", _fake_lights.port)
    else:
        lights.connect(_settings["lights"]["address"])


def _light_buttons():
    """The presets volunteers see: the ones chosen, or the first few until someone chooses."""
    chosen = _settings["lights"]["presets"]
    if chosen:
        return [p for p in chosen if p["show"]]
    return [{"id": p["id"], "name": p["name"], "ask": False} for p in lights.presets[:MAX_LIGHTS]]


# ---- TV and Apple TV, through Companion ------------------------------------------

_reach = {"companion": None, "appleTV": None}       # None = not set up or not checked yet
_misses = {"companion": 0, "appleTV": 0}
_sequence = 0


def press(name):
    """'ok', 'unset' (no such button) or 'down'."""
    if _demo():
        return "ok"
    place = _settings["buttons"][name]
    if not place:
        return "unset"
    conn = http.client.HTTPConnection(COMPANION_HOST, COMPANION_PORT, timeout=4)
    try:
        conn.request("POST", "/api/location/%s/press" % place, headers={"Content-Length": "0"})
        status = conn.getresponse().status
        return "ok" if status == 200 else "unset" if status == 204 else "down"
    except (OSError, http.client.HTTPException):
        return "down"
    finally:
        conn.close()


def _then(*steps):
    """Press more buttons after each pause, unless a newer request comes first."""
    global _sequence
    with _lock:
        _sequence += 1
        mine = _sequence

    def run():
        for pause, name in steps:
            time.sleep(pause)
            if mine != _sequence:
                return
            press(name)
    threading.Thread(target=run, daemon=True).start()


def tv(on):
    result = press("tvOn" if on else "tvOff")
    if result == "ok":
        _then(*(((3, "wake"), (4, "playlister")) if on else ()))
    return result


def playlister():
    if press("wake") == "down":
        return "down"
    if _settings["buttons"]["wake"]:
        _then((2, "playlister"))
        return "ok"
    return press("playlister")


def _listening(host, port):
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def _check():
    # An Apple TV answers AirPlay's port even while it sleeps.
    targets = {"companion": (COMPANION_HOST, COMPANION_PORT) if any(_settings["buttons"].values()) else None,
               "appleTV": (_settings["appleTV"], 7000) if _settings["appleTV"] else None}
    for name, target in targets.items():
        if target is None or _demo():
            _reach[name], _misses[name] = None, 0
        elif _listening(*target):
            _reach[name], _misses[name] = True, 0
        else:
            _misses[name] += 1
            if _misses[name] >= 2:              # one missed check is not a problem
                _reach[name] = False


def _checks():
    while True:
        try:
            _check()
        except Exception as exc:
            print("Kids Room check error:", repr(exc))
        time.sleep(CHECK_SECONDS)


# ---- every night -------------------------------------------------------------------

_done = {}


def nightly(now):
    """Run what is due at `now`; each job once a day, retried for WINDOW if it fails."""
    for name, job in (("soundAt", back_to_normal), ("tvOffAt", lambda: tv(False) != "down")):
        at = _settings[name]
        if not at or _done.get(name) == now.date():
            continue
        due = now.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
        if 0 <= (now - due).total_seconds() < WINDOW and job():
            _done[name] = now.date()


def _nights():
    while True:
        try:
            nightly(datetime.now())
        except Exception as exc:
            print("Kids Room schedule error:", repr(exc))
        time.sleep(20)


def start():
    global mixer, lights
    _load()
    mixer = xair.Mixer(_watched())
    _connect()
    lights = paradigm.Lights()
    _connect_lights()
    for job in (_checks, _nights):
        threading.Thread(target=job, daemon=True).start()


# ---- what the pages see ---------------------------------------------------------------

def _view():
    s = _settings
    inputs = []
    for key in CHANNELS:
        item = s["inputs"][key]
        if not item["show"]:
            continue
        span, db = item["hi"] - item["lo"], _db(key)

        def level(d):
            return None if d is None else round(max(0.0, min(100.0, (d - item["lo"]) / span * 100)), 1)
        inputs.append({"id": key, "name": item["name"], "level": level(db), "normal": level(item["normal"]), "muted": _muted(key)})
    demo = _demo()
    return {"title": TITLE, "demo": demo, "contact": s["contact"], "help": s["help"], "logoAfter": s["logoAfter"],
            "call": dict(kids_calls.view(), issues=[{"id": k, "name": v} for k, v in kids_calls.ISSUES.items()
                                                    if k != "mixer" or (s["mixer"] and not mixer.online)]),
            "mixer": "unset" if not s["mixer"] else "ok" if mixer.online else "down",
            "inputs": inputs, "normal": _saved(),
            "lights": None if not lights.host else {
                "state": {None: "reading", True: "ok", False: "down"}[lights.online],
                "presets": [{"id": p["id"], "name": p["name"], "ask": p["ask"], "on": lights.is_on(p["id"])} for p in _light_buttons()]},
            "remote": {k: demo or bool(s["buttons"][k]) for k in KEYS},
            "tv": demo or bool(s["buttons"]["tvOn"] and s["buttons"]["tvOff"]),
            "playlister": demo or bool(s["buttons"]["playlister"]),
            "apple": "down" if _reach["appleTV"] is False else "ok",
            "companion": "down" if _reach["companion"] is False else "ok"}


def _admin_view(until):
    strips = []
    for key in list(CHANNELS) + [MAIN]:
        item, db = _settings["inputs"][key], _db(key)
        low_cut = mixer.get(_paths(key, LOW_CUT)[0]) if key != MAIN else None
        strips.append({"id": key, "name": item["name"], "show": item["show"], "lo": item["lo"], "hi": item["hi"],
                       "db": None if db is None else round(db, 1), "muted": _muted(key),
                       "eq": _eq(key) if key != MAIN else None, "lowCut": None if low_cut is None else bool(low_cut)})
    return {"online": mixer.online, "strips": strips, "left": max(0, int(until - time.monotonic()))}


def _setup_view():
    return {"settings": _settings,
            "help": {"original": HELP, "topics": HELP_TOPICS, "steps": HELP_STEPS, "title": HELP_TITLE, "step": HELP_STEP},
            "lights": {"found": lights.presets, "most": MAX_LIGHTS},
            "status": {"lights": "unset" if not lights.host else {None: "unset", True: "ok", False: "down"}[lights.online],
                       "calls": kids_calls.view()["can"], "mixer": "unset" if not _settings["mixer"] else "ok" if mixer.online else "down",
                       "model": mixer.model, "demo": _demo(),
                       "companion": {None: "unset", True: "ok", False: "down"}[_reach["companion"]],
                       "appleTV": {None: "unset", True: "ok", False: "down"}[_reach["appleTV"]],
                       "companionAddress": "%s:%d" % (COMPANION_HOST, COMPANION_PORT)}}


# ---- requests ------------------------------------------------------------------------------

_admin = {"tokens": {}}


def _admin_ok(handler, extend):
    token = handler.headers.get("X-AVControl-Admin", "")
    now = time.monotonic()
    with _lock:
        until = _admin["tokens"].get(token, 0)
        if until <= now:
            _admin["tokens"].pop(token, None)
            handler.send_json(401, {"pinRequired": True, "message": "Enter the PIN."})
            return False
        if extend:
            until = _admin["tokens"][token] = now + ADMIN_SECONDS
        handler.admin_until = until
    return True


def _unlock(handler):
    if not pin.PIN:
        handler.send_json(403, {"message": "Set a PIN in Control Server's Configuration first."})
    elif not pin.take_pass(handler):
        handler.send_json(401, {"pinRequired": True, "message": "Enter the PIN."})
    else:
        token, now = secrets.token_urlsafe(24), time.monotonic()
        with _lock:
            for old in [t for t, end in _admin["tokens"].items() if end <= now]:
                del _admin["tokens"][old]
            _admin["tokens"][token] = now + ADMIN_SECONDS
        handler.send_json(200, {"token": token, "seconds": ADMIN_SECONDS})


_SAID = {"unset": (409, "That button isn't set up yet."), "down": (502, "Couldn't reach Companion.")}


def _answer(handler, result, message="Sent."):
    status, text = _SAID.get(result, (200, message))
    handler.send_json(status, {"message": text})


def _volunteer(handler, action, body):
    if action == "call":
        if kids_calls.start(body.get("reason")):
            handler.send_json(200, _view())
        else:
            handler.send_json(503, {"message": "Nobody downstairs can see a call right now."})
        return
    if action in ("stopcall", "solved", "still"):
        if action == "stopcall":
            kids_calls.stop()
        else:
            (kids_calls.solved if action == "solved" else kids_calls.still)(body.get("id"))
        handler.send_json(200, _view())
        return
    if action == "lights":
        chosen = next((p for p in _light_buttons() if p["id"] == body.get("id")), None)
        if not chosen or type(body["id"]) is not int:
            raise ValueError("That isn't a control in this room.")
        result = lights.activate(chosen["id"])
        if result == "ok":
            handler.send_json(200, _view())
        else:
            handler.send_json(502, {"message": "The lights didn't change. Use the wall panel." if result == "refused"
                                    else "The lights aren't answering. Use the wall panel."})
        return
    if action in ("key", "tv", "playlister", "retry"):
        if action == "key" and body.get("key") in KEYS:
            _answer(handler, press(body["key"]))
        elif action == "tv" and isinstance(body.get("on"), bool):
            _answer(handler, tv(body["on"]), "Turning on the TV and Playlister." if body["on"] else "Turning off the TV.")
        elif action == "playlister":
            _answer(handler, playlister(), "Opening Playlister.")
        elif action == "retry":
            _check()
            handler.send_json(200, _view())
        else:
            raise ValueError("That isn't a control in this room.")
        return
    if not mixer.online:
        handler.send_json(503, {"message": "The mixer isn't answering."})
        return
    if action == "normal":
        back_to_normal()
        handler.send_json(200, {"message": "Sound is back to normal."})
        return
    item = _settings["inputs"].get(body.get("id"))
    if not item or not item["show"]:
        raise ValueError("That isn't a control in this room.")
    if action == "level":
        _set_db(body["id"], item["lo"] + (item["hi"] - item["lo"]) * _number(body.get("level"), 0, 100) / 100)
    elif isinstance(body.get("muted"), bool):
        if not body["muted"]:                   # never unmute louder than volunteers may go
            db = _db(body["id"])
            if db is not None and db > item["hi"]:
                _set_db(body["id"], item["hi"])
        _set_muted(body["id"], body["muted"])
    else:
        raise ValueError("Muted must be true or false.")
    handler.send_json(200, {})


def _change(handler, action, body):
    """Admin and settings, once unlocked."""
    if action == "find":
        handler.send_json(200, {"mixers": xair.find()})
        return
    if action == "test":
        if body.get("button") not in BUTTONS:
            raise ValueError("There is no such button.")
        _answer(handler, press(body["button"]))
        return
    if action == "restart":
        handler.send_json(200, {"message": "Restarting Control Server."})
        print("Restart asked for from the Admin page.")
        threading.Timer(0.5, os._exit, (75,)).start()       # the Mac app starts it again
        return
    if not mixer.online:
        handler.send_json(503, {"message": "The mixer isn't answering."})
        return
    if action == "save":
        if not save_normal():
            handler.send_json(503, {"message": "Still reading the mixer. Try again in a few seconds."})
            return
        muted = [i["name"] for i in _settings["inputs"].values() if i["show"] and i["muted"]]
        handler.send_json(200, {"message": "Saved as normal." + (" Muted: %s." % ", ".join(muted) if muted else "")})
        return
    key = body.get("id")
    if key not in _settings["inputs"]:
        raise ValueError("There is no such input.")
    if action == "fader":
        _set_db(key, _number(body.get("db"), -90, 10))
    elif action == "mute" and isinstance(body.get("muted"), bool):
        _set_muted(key, body["muted"])
    elif action == "eq" and key != MAIN and body.get("band") in (0, 1, 2, 3):
        _set_eq(key, body["band"], _number(body.get("db"), -15, 15))
    elif action == "lowcut" and key != MAIN and isinstance(body.get("on"), bool):
        _set_low_cut(key, body["on"])
    elif action == "limits" and key != MAIN:
        with _lock:
            settings = json.loads(json.dumps(_settings))
            settings["inputs"][key].update(lo=body.get("lo"), hi=body.get("hi"))
            _store(_clean(settings))
    else:
        raise ValueError("That isn't something Admin can change.")
    handler.send_json(200, {})


def _save_settings(handler, body):
    settings = _clean(body)
    with _lock:
        moved = settings["mixer"] != _settings["mixer"]
        relit = moved or settings["lights"]["address"] != _settings["lights"]["address"]
        _store(settings)
        if moved:
            _connect()
        if relit:
            _connect_lights()
        _reach.update(companion=None, appleTV=None)
        _misses.update(companion=0, appleTV=0)
    threading.Thread(target=_check, daemon=True).start()
    handler.send_json(200, dict(_setup_view(), message="Saved."))


def _body(handler):
    length = int(handler.headers.get("Content-Length") or 0)
    if not 0 <= length <= 20000:
        raise ValueError("That request is too big.")
    body = json.loads(handler.rfile.read(length).decode("utf-8") or "{}")
    if not isinstance(body, dict):
        raise ValueError("That request isn't readable.")
    return body


def handle(handler, method, path, send_file):
    """Answer every request in this room."""
    if method == "GET":
        if path == "/api/room":
            handler.send_json(200, _view())
        elif path == "/api/welcome":
            title = os.environ.get("AVCONTROL_WELCOME_TITLE", "").strip()[:60] or "Welcome to Crosspoint"
            handler.send_json(200, {"minutes": _settings["logoAfter"], "title": title})
        elif path == "/api/room/admin":
            if _admin_ok(handler, False):
                handler.send_json(200, _admin_view(handler.admin_until))
        elif path == "/api/room/setup":
            if _admin_ok(handler, False):
                handler.send_json(200, _setup_view())
        elif path == "/api/pin":
            pin.status(handler)
        else:
            path = PAGES.get(path, path)
            if path in FILES or ASSET.match(path):
                handler.path = path
                send_file()
            else:
                handler.send_error(404)
        return

    if path == "/api/pin" and method == "POST":
        pin.enter(handler)
        return
    # Another website can't add this header, so it can't press anything here.
    if handler.headers.get("X-AVControl") != "1":
        handler.close_connection = True
        handler.send_json(403, {"message": "Use the Control page."})
        return
    try:
        body = _body(handler)
        volunteer = re.match(r"^/api/room/(level|mute|normal|key|tv|playlister|retry|call|stopcall|solved|still|lights)$", path)
        admin = re.match(r"^/api/room/admin/([a-z]+)$", path)
        if method == "POST" and volunteer:
            _volunteer(handler, volunteer.group(1), body)
        elif method == "POST" and path == "/api/room/calls":        # the Auditorium's server
            handler.send_json(200, kids_calls.answer_auditorium(body))
        elif method == "POST" and path == "/api/room/unlock":
            _unlock(handler)
        elif method == "POST" and admin:
            if _admin_ok(handler, True):
                _change(handler, admin.group(1), body)
        elif method == "PUT" and path == "/api/room/setup":
            if _admin_ok(handler, True):
                _save_settings(handler, body)
        else:
            handler.close_connection = True
            handler.send_error(405)
    except (ValueError, TypeError, AttributeError) as exc:
        said = str(exc) if type(exc) is ValueError else "That request isn't readable."
        handler.close_connection = True
        handler.send_json(400, {"message": said})
    except OSError as exc:
        print("Kids Room settings error:", repr(exc))
        handler.send_json(500, {"message": "Couldn't save on this Mac."})
