"""Optional PIN for power buttons, and for what could lose work or let someone in.

The PIN comes from the environment only (the Mac app's Configuration window);
never write it in this repository, which is public. With no PIN set, nothing
is locked. Viewing pages and pressing ordinary buttons (cameras, slides,
recording, Reaper) never needs it.

Every power button needs the PIN every single time. Each correct PIN gives one
short-lived, single-use pass. Changing guides, letting in a Mac and Companion's
own admin pages need it once: entering it unlocks that one device for
UNLOCK_HOURS, or until the server restarts.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import unquote, urlparse

PIN = os.environ.get("AVCONTROL_PIN", "").strip()
UNLOCK_HOURS = 12
MAX_TRIES = 5
LOCKOUT_SECONDS = 60
COOKIE = "avcontrol_unlock"
# Browsers share cookies between every program at one address, whatever its port.
# Look only for ours: Python's own parser gives up on them all if one is odd.
_COOKIE = re.compile(r"(?:^|;)\s*" + COOKIE + r"=([0-9]{1,12}\.[0-9a-f]{64})\s*(?=;|$)")
PASS_SECONDS = 30
# Companion page 1, row 0 is all power: Main Rack, Lighting, Screens and Whole
# System (see control.js). Any other power button has to be added here too.
EVERY_TIME = re.compile(r"^/api/location/0*1/0*0/")
PRESS = re.compile(r"/api/location/[0-9]{1,3}/[0-9]{1,3}/[0-9]{1,3}/press")

_key = secrets.token_bytes(32)
_lock = threading.Lock()
_tries = {}                     # address -> [wrong tries, time of the last one]
_passes = {}                    # single-use pass -> time it expires


def _sign(expires):
    return hmac.new(_key, str(expires).encode(), hashlib.sha256).hexdigest()


def unlocked(handler):
    if not PIN:
        return True
    given = _COOKIE.findall("; ".join(handler.headers.get_all("Cookie") or []))
    # The page also sends it itself, for browsers that don't keep cookies.
    given += _COOKIE.findall(COOKIE + "=" + handler.headers.get("X-AVControl-Unlock", ""))
    for value in given:
        expires, signature = value.split(".")
        if hmac.compare_digest(signature, _sign(int(expires))) and int(expires) > time.time():
            return True
    return False


def allow(handler):
    """True if this device is unlocked; otherwise answers 401."""
    if unlocked(handler):
        return True
    handler.close_connection = True
    handler.send_json(401, {"pinRequired": True, "message": "Enter the PIN."})
    return False


def _from_our_page(handler):
    """Browsers say which site a press comes from; another website's isn't ours."""
    origin = handler.headers.get("Origin")
    return not origin or urlparse(origin).netloc.lower() == handler.headers.get("Host", "").lower()


def allow_companion(handler, path):
    """Ordinary button presses are open, power needs a fresh PIN,
    and the rest of Companion (its admin pages can change anything) allow()."""
    plain = unquote(path)
    if (handler.command == "POST" and PRESS.fullmatch(plain) and not EVERY_TIME.match(plain)
            and not handler.headers.get("Upgrade") and _from_our_page(handler)):
        return True
    if not allow(handler):
        return False
    if not PIN or not EVERY_TIME.match(plain):
        return True
    if take_pass(handler):
        return True
    handler.close_connection = True
    handler.send_json(401, {"pinRequired": True, "message": "Enter the PIN."})
    return False


def take_pass(handler):
    """Uses up the single-use pass a correct PIN gave; False if there wasn't one."""
    with _lock:
        expires = _passes.pop(handler.headers.get("X-AVControl-Pass", ""), 0)
    return expires > time.monotonic()


def status(handler):
    handler.send_json(200, {"required": bool(PIN)})


def enter(handler):
    address = handler.client_address[0]
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= 200:
            raise ValueError
        given = json.loads(handler.rfile.read(length).decode("utf-8"))["pin"]
        if not isinstance(given, str):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        handler.send_json(400, {"message": "Enter the PIN."})
        return

    now = time.monotonic()
    with _lock:
        wrong, last = _tries.get(address, (0, 0.0))
        if now - last >= LOCKOUT_SECONDS:
            wrong = 0
        if wrong >= MAX_TRIES:
            handler.send_json(429, {"message": "Too many tries. Wait a minute."})
            return
        correct = not PIN or hmac.compare_digest(given.encode(), PIN.encode())
        if correct:
            _tries.pop(address, None)
        else:
            _tries[address] = (wrong + 1, now)

    if not correct:
        handler.send_json(403, {"message": "Wrong PIN."})
        return
    expires = int(time.time()) + UNLOCK_HOURS * 3600
    one_time = secrets.token_urlsafe(24)
    with _lock:
        for old in [key for key, end in _passes.items() if end <= now]:
            del _passes[old]
        _passes[one_time] = now + PASS_SECONDS
    unlock = f"{expires}.{_sign(expires)}"
    handler.send_json(200, {"message": "Unlocked.", "pass": one_time, "unlock": unlock}, {
        "Set-Cookie": f"{COOKIE}={unlock}; Path=/; "
                      f"Max-Age={UNLOCK_HOURS * 3600}; HttpOnly; SameSite=Strict"})
