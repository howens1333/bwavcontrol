"""Optional PIN for anything that controls equipment.

The PIN comes from the environment only (the Mac app's Configuration window);
never write it in this repository, which is public. With no PIN set, nothing
is locked. Entering it unlocks that one device for UNLOCK_HOURS, or until the
server restarts. Viewing pages never needs it.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from http.cookies import CookieError, SimpleCookie

PIN = os.environ.get("AVCONTROL_PIN", "").strip()
UNLOCK_HOURS = 12
MAX_TRIES = 5
LOCKOUT_SECONDS = 60
COOKIE = "avcontrol_unlock"

_key = secrets.token_bytes(32)
_lock = threading.Lock()
_tries = {}                     # address -> [wrong tries, time of the last one]


def _sign(expires):
    return hmac.new(_key, str(expires).encode(), hashlib.sha256).hexdigest()


def unlocked(handler):
    if not PIN:
        return True
    try:
        value = SimpleCookie(handler.headers.get("Cookie", ""))[COOKIE].value
        expires, signature = value.split(".", 1)
        return (hmac.compare_digest(signature.encode(), _sign(int(expires)).encode())
                and int(expires) > time.time())
    except (KeyError, ValueError, CookieError):
        return False


def allow(handler):
    """True if this device may control equipment; otherwise answers 401."""
    if unlocked(handler):
        return True
    handler.close_connection = True
    handler.send_json(401, {"pinRequired": True, "message": "Enter the PIN."})
    return False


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
    handler.send_json(200, {"message": "Unlocked."}, {
        "Set-Cookie": f"{COOKIE}={expires}.{_sign(expires)}; Path=/; "
                      f"Max-Age={UNLOCK_HOURS * 3600}; HttpOnly; SameSite=Strict"})
