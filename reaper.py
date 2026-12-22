"""Quit and reopen REAPER on this Mac, for the touchscreen button.

Runs two fixed commands and takes no input from the network, so Companion's
"run shell commands" setting can stay off.

REAPER is asked to quit normally and is never force-quit: if it is waiting on
a "save changes?" question, that is reported and REAPER is left alone.
"""
import subprocess
import sys
import threading
import time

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
                         "Automation, then turn on REAPER under AVControl.")
        if not _wait(False, 3):
            return 409, "REAPER did not quit. Look at the Mac: it may be asking to save."

    opened = subprocess.run(OPEN, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30)
    if opened.returncode != 0:
        print("REAPER open error:", opened.stderr.strip())
        return 502, "REAPER could not be opened. Is it installed on this Mac?"
    if not _wait(True, OPEN_SECONDS):
        return 502, "REAPER did not reopen. Check the Mac."
    return 200, "REAPER was restarted."


def restart(handler):
    # A custom header can't be sent by another website without permission this
    # server never gives, so a web page elsewhere can't trigger a restart.
    if handler.headers.get("X-AVControl") != "1":
        handler.send_json(403, {"message": "Not allowed."})
        return
    if sys.platform != "darwin":
        handler.send_json(501, {"message": "This only works on the Mac."})
        return
    if not _busy.acquire(blocking=False):
        handler.send_json(409, {"message": "REAPER is already restarting."})
        return
    try:
        status, message = _restart()
    except (OSError, subprocess.SubprocessError) as exc:
        print("REAPER restart error:", repr(exc))
        status, message = 500, "Could not restart REAPER. Check the Mac."
    finally:
        _busy.release()
    print("REAPER restart:", message)
    handler.send_json(status, {"message": message})
