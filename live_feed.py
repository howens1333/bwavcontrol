"""Live program picture for the touchscreens.

Whichever Mac has the ATEM's USB video pushes small JPEG frames here
(devices.py). Panels then ask for one frame at a time (GET /api/live/frame),
which works on the older Crestron browser and never builds up a delayed
backlog.

Only the newest frame is kept, in memory. Nothing is recorded. A frame older
than STALE_SECONDS is never sent, so a frozen feed shows as "no signal". If two
Macs send a picture, the first keeps the screen until its picture stops.
"""
import collections
import threading
import time
from urllib.parse import parse_qs, urlparse

STALE_SECONDS = 2.0

REASONS = {
    "offline": "Control Server is not sending video.",
    "starting": "Waiting for the first picture from the switcher.",
    "no-device": "The ATEM is not connected by USB to a Mac running Control or Control Server.",
    "no-permission": "{name} is blocking video. On that Mac, allow Control in System Settings, Privacy & Security, Camera.",
    "no-video": "The ATEM is connected but is not sending a picture.",
    "live": "",
}
# With no picture, say what the Mac that came closest has to say.
_CLOSEST = ["no-permission", "no-video", "starting", "no-device", "offline"]

_cond = threading.Condition()
_state = {"frame": None, "at": 0.0, "seq": 0, "owner": None}
_arrivals = collections.deque(maxlen=60)    # (time, size) of recent frames
# viewer -> (last frame sent, when). Without this, a screen that asks a moment
# after a frame arrived waits for the one after it and runs at half speed.
_viewers = {}
VIEWER_SECONDS = 30
MAX_VIEWERS = 200
_reasons = {}                   # link -> its last status word


def _is_live(now):
    return _state["frame"] is not None and now - _state["at"] <= STALE_SECONDS


def _status():
    """Call with _cond held."""
    if _is_live(time.monotonic()):
        return {"live": True, "reason": "live", "message": ""}
    said = [("no-video" if word == "live" else word, link.name) for link, word in _reasons.items()]
    reason, name = min(said or [("offline", "")], key=lambda pair: _CLOSEST.index(pair[0]))
    return {"live": False, "reason": reason, "message": REASONS[reason].replace("{name}", name)}


def report(link, word):
    with _cond:
        _reasons[link] = word


def frame(link, jpeg):
    with _cond:
        now = time.monotonic()
        _reasons[link] = "live"
        if _state["owner"] not in (None, link) and _is_live(now):
            return
        _state.update(frame=jpeg, at=now, owner=link)
        _state["seq"] += 1
        _arrivals.append((now, len(jpeg)))
        _cond.notify_all()


def gone(link):
    with _cond:
        _reasons.pop(link, None)
        if _state["owner"] is link:
            _state.update(frame=None, owner=None)


def owner():
    with _cond:
        return _state["owner"] if _is_live(time.monotonic()) else None


def get_status(handler):
    with _cond:
        payload = _status()
        now = time.monotonic()
        recent = [size for at, size in _arrivals if now - at <= 2]
        # What reaches this server, to tell a slow source from a slow network.
        payload["framesPerSecond"] = len(recent) / 2
        payload["kilobytes"] = round(sum(recent) / len(recent) / 1000) if recent else 0
    handler.send_json(200, payload)


def get_frame(handler):
    """Send the newest frame this viewer hasn't had, waiting for one if need be;
    503 if none arrives within STALE_SECONDS."""
    viewer = parse_qs(urlparse(handler.path).query).get("v", [""])[0][:40]
    with _cond:
        now = time.monotonic()
        seen = _state["seq"]
        if viewer in _viewers and _is_live(now):
            seen = _viewers[viewer][0]
        fresh = _cond.wait_for(lambda: _state["seq"] != seen, STALE_SECONDS)
        picture = _state["frame"] if fresh else None
        if picture and viewer:
            _viewers[viewer] = (_state["seq"], time.monotonic())
            if len(_viewers) > MAX_VIEWERS:
                for old in [v for v, (_, at) in _viewers.items() if now - at > VIEWER_SECONDS]:
                    del _viewers[old]
                while len(_viewers) > MAX_VIEWERS:
                    _viewers.pop(next(iter(_viewers)))
        payload = None if picture else _status()

    if picture is None:
        payload["live"] = False
        handler.send_json(503, payload)
        return

    handler._api = True
    handler.send_response(200)
    handler.send_header("Content-Type", "image/jpeg")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(picture)))
    handler.end_headers()
    try:
        handler.wfile.write(picture)
    except OSError:
        pass                    # the panel left the page mid-frame
