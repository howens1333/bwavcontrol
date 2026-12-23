"""Quit and reopen REAPER, for the touchscreen button.

REAPER can be on another Mac. If Control shares that Mac's devices, it is found
by itself and asked over its connection (devices.py). Or run Control Server there
too, with the same PIN, and set its address (Configuration, or REAPER_HOST). No Mac password or Apple ID is involved.

Runs two fixed commands and takes no input from the network, so Companion's
"run shell commands" setting can stay off.

REAPER is asked to quit normally and is never force-quit: if it is waiting on
a "save changes?" question, that is reported and REAPER is left alone.
"""
import http.client
import json
import os
import subprocess
import sys
import threading
import time

import devices
import pin

HOST = os.environ.get("REAPER_HOST", "").strip()
PORT = 8080
QUIT = ["/usr/bin/osascript", "-e", 'tell application id "com.cockos.reaper" to quit']
OPEN = ["/usr/bin/open", "-b", "com.cockos.reaper"]
RUNNING = ["/usr/bin/pgrep", "-x", "REAPER"]
QUIT_SECONDS = 15
OPEN_SECONDS = 15

_busy = threading.Lock()


def _running():
    return subprocess.run(RUNNING, stdout=subprocess.DEVNULL, timeout=5).returncode == 0


def _wait(want, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if _running() == want:
            return True
        time.sleep(0.5)
    return _running() == want


def _restart():
    """Returns (HTTP status, message for the touchscreen)."""
    if _running():
        asked = subprocess.Popen(QUIT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            _, err = asked.communicate(timeout=QUIT_SECONDS)
        except subprocess.TimeoutExpired:
            asked.kill()
            asked.communicate()
            err = ""
        if "-1743" in err:          # macOS: not allowed to send Apple events
            return 409, ("macOS is blocking this. On the Mac: System Settings, Privacy & Security, "
                         "Automation, then turn on REAPER under Control Server.")
        if not _wait(False, 3):
            return 409, "REAPER did not quit. Look at the Mac: it may be asking to save."

    opened = subprocess.run(OPEN, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30)
    if opened.returncode != 0:
        print("REAPER open error:", opened.stderr.strip())
        return 502, "REAPER could not be opened. Is it installed on this Mac?"
    if not _wait(True, OPEN_SECONDS):
        return 502, "REAPER did not reopen. Check the Mac."
    return 200, "REAPER was restarted."


def _ask_other_mac():
    where = f"The Reaper Mac ({HOST})"

    def post(path, body, headers):
        conn = http.client.HTTPConnection(HOST, PORT, timeout=70)
        try:
            conn.request("POST", path, body, headers)
            reply = conn.getresponse()
            return reply.status, reply.read(10000), reply.getheader("Set-Cookie", "")
        finally:
            conn.close()

    headers = {"X-AVControl": "1", "X-AVControl-Forwarded": "1"}
    try:
        if pin.PIN:
            status, _, cookie = post("/api/pin", json.dumps({"pin": pin.PIN}), {})
            if status in (403, 429):
                return 502, where + " has a different PIN. Set the same one on both Macs."
            headers["Cookie"] = cookie.split(";")[0]
        status, body, _ = post("/api/reaper/restart", b"", headers)
        if status == 401:
            return 502, where + " has a PIN but this Mac doesn't. Set the same one on both."
        if status in (404, 405):
            return 502, where + " needs the latest Control Server."
        return status, str(json.loads(body)["message"])
    except (OSError, http.client.HTTPException) as exc:
        print("Reaper Mac error:", repr(exc))
        return 502, where + " can't be reached. Is Control Server running on it?"
    except (ValueError, KeyError, TypeError):
        return 502, where + " gave an unexpected answer. Update Control Server on it."


def restart(handler):
    # A custom header can't be sent by another website without permission this
    # server never gives, so a web page elsewhere can't trigger a restart.
    if handler.headers.get("X-AVControl") != "1":
        handler.send_json(403, {"message": "Not allowed."})
        return
    # A forwarded request is always done here, so two Macs never pass it in circles.
    remote = bool(HOST) and handler.headers.get("X-AVControl-Forwarded") != "1"
    # Without an address set, whichever connected Mac has REAPER does it.
    link = None if remote or _running() else devices.reaper_link()
    if link and link.id == devices.SERVER_ID:
        link = None
    if not remote and not link and sys.platform != "darwin":
        handler.send_json(501, {"message": "This only works on the Mac."})
        return
    if not _busy.acquire(blocking=False):
        handler.send_json(409, {"message": "REAPER is already restarting."})
        return
    try:
        if link:
            status, message = link.ask("restart-reaper", 45)
        else:
            status, message = _ask_other_mac() if remote else _restart()
    except (OSError, subprocess.SubprocessError) as exc:
        print("REAPER restart error:", repr(exc))
        status, message = 500, "Could not restart REAPER. Check the Mac."
    finally:
        _busy.release()
    print("REAPER restart:", message)
    handler.send_json(status, {"message": message})
