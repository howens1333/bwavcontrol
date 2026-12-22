"""Live program picture for the touchscreens.

The Mac app captures the ATEM's USB video and pushes small JPEG frames to this
server over one long loopback request (POST /api/live/ingest). Panels then ask
for one frame at a time (GET /api/live/frame), which works on the older
Crestron browser and never builds up a delayed backlog.

Only the newest frame is kept, in memory. Nothing is recorded. A frame older
than STALE_SECONDS is never sent, so a frozen feed shows as "no signal".

Ingest messages after the request headers: 1 byte type, 4 byte big-endian
length, payload. Type F = JPEG frame, S = status word (see REASONS).
"""
import hmac
import os
import struct
import threading
import time

TOKEN = os.environ.get("AVCONTROL_LIVE_TOKEN", "")
STALE_SECONDS = 2.0
INGEST_TIMEOUT = 8.0            # the app reports its status every 2 seconds
MAX_FRAME = 4 * 1024 * 1024
MAX_STATUS = 64

REASONS = {
    "offline": "The AVControl Mac app is not sending video.",
    "starting": "Waiting for the first picture from the switcher.",
    "no-device": "The ATEM is not connected to the Mac by USB.",
    "no-permission": "The Mac is blocking video. Allow AVControl in System Settings, Privacy & Security, Camera.",
    "no-video": "The ATEM is connected but is not sending a picture.",
    "live": "",
}

_cond = threading.Condition()
_state = {"frame": None, "at": 0.0, "seq": 0, "reason": "offline", "source": 0}


def _is_live(now):
    return _state["frame"] is not None and now - _state["at"] <= STALE_SECONDS


def _status():
    """Call with _cond held."""
    live = _is_live(time.monotonic())
    reason = "live" if live else _state["reason"]
    if reason == "live" and not live:
        reason = "no-video"
    return {"live": live, "reason": reason, "message": REASONS[reason]}


def get_status(handler):
    with _cond:
        payload = _status()
    handler.send_json(200, payload)


def get_frame(handler):
    """Send the next frame to arrive; 503 if none does within STALE_SECONDS."""
    with _cond:
        seen = _state["seq"]
        fresh = _cond.wait_for(lambda: _state["seq"] != seen, STALE_SECONDS)
        frame = _state["frame"] if fresh else None
        payload = None if frame else _status()

    if frame is None:
        payload["live"] = False
        handler.send_json(503, payload)
        return

    handler._api = True
    handler.send_response(200)
    handler.send_header("Content-Type", "image/jpeg")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(frame)))
    handler.end_headers()
    try:
        handler.wfile.write(frame)
    except OSError:
        pass                    # the panel left the page mid-frame


def _read_exact(stream, count):
    data = b""
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def ingest(handler):
    """Receive frames from the Mac app on this same Mac. Never from the network."""
    handler.close_connection = True
    given = handler.headers.get("X-AVControl-Token", "")
    if (handler.client_address[0] != "127.0.0.1" or not TOKEN
            or not hmac.compare_digest(given.encode(), TOKEN.encode())):
        handler.send_error(403)
        return

    with _cond:
        _state["source"] += 1
        me = _state["source"]   # a newer connection replaces an older one
        _state["reason"] = "starting"

    handler.connection.settimeout(INGEST_TIMEOUT)
    try:
        while True:
            kind, size = struct.unpack(">cI", _read_exact(handler.rfile, 5))
            if size > (MAX_FRAME if kind == b"F" else MAX_STATUS):
                raise ValueError("oversized message")
            body = _read_exact(handler.rfile, size)
            with _cond:
                if _state["source"] != me:
                    return
                if kind == b"F" and body[:2] == b"\xff\xd8":
                    _state.update(frame=body, at=time.monotonic(), reason="live")
                    _state["seq"] += 1
                    _cond.notify_all()
                elif kind == b"S":
                    word = body.decode("ascii", "replace")
                    if word in REASONS:
                        _state["reason"] = word
                else:
                    raise ValueError("unexpected message")
    except (EOFError, OSError):
        pass
    except ValueError as exc:
        print("Live feed error:", exc)
    finally:
        with _cond:
            if _state["source"] == me:
                _state.update(frame=None, reason="offline")
