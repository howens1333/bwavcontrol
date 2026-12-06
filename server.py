#!/usr/bin/env python3
"""
Crosspoint AV controller: serves the tablet pages and the Planning Center
endpoints (/api/pco/sunday for the Services page, /api/pco/plan for Plan Tools).

Start it with your Planning Center credentials in the environment:

    export PCO_CLIENT_ID="..."
    export PCO_PAT="..."
    python3 server.py

ProPresenter monitor (monitor.html)
-----------------------------------
Browsers cannot play NDI, so this server runs one ffmpeg process that
receives the NDI feed and turns it into JPEG frames. Every tablet then asks
this server for the newest frame. It needs an ffmpeg build with NDI support
(libndi_newtek) and the NDI runtime installed. Also set:

    export NDI_SOURCE="MACHINE-NAME (ProPresenter)"

To list the NDI sources ffmpeg can see, run:

    ffmpeg -f libndi_newtek -find_sources 1 -i dummy

Optional: NDI_FFMPEG (path to ffmpeg), NDI_FPS (default 12), NDI_WIDTH
(default 960), NDI_QUALITY (JPEG 2-31, lower is sharper, default 5),
NDI_STALL (seconds without a frame before restarting, default 8), or
NDI_CMD to replace the whole command (it must write JPEG frames to stdout).

PTZOptics camera preview (also monitor.html)
--------------------------------------------
The camera's RTSP stream goes through the same kind of bridge. This needs
a normal ffmpeg, no NDI support. By default it reads stream 2 (the lighter
SD stream) from 192.168.100.81:

    export CAMERA_URL="rtsp://192.168.100.81:554/2"     # /1 is the HD stream

If the camera has a password set, use rtsp://user:password@192.168.100.81:554/2.
Set CAMERA_URL="" to turn the camera off. Optional: CAMERA_FPS (default 10),
CAMERA_WIDTH (default 960), or CAMERA_CMD to replace the whole command.
NDI_STALL and NDI_QUALITY apply to both video sources.
"""

import atexit
import base64
import json
import os
import re
import shlex
import socket
import select
import http.client
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


# ============================================================
# SETTINGS
# ============================================================

HOST = "0.0.0.0"
PORT = 8080

# Companion runs on the same Mac. AV Control proxies it under /companion/
# so older touchscreen browsers only need a plain HTTP connection to this server.
COMPANION_HOST = os.environ.get("COMPANION_HOST", "192.168.0.100")
COMPANION_PORT = int(os.environ.get("COMPANION_PORT", "8000"))
COMPANION_PREFIX = "/companion"

# Credentials come from the environment so they never sit in a file
# that this server can hand out over the network.
PCO_CLIENT_ID = os.environ.get("PCO_CLIENT_ID", "")
PCO_PAT = os.environ.get("PCO_PAT", "")

PCO_BASE = "https://api.planningcenteronline.com/services/v2"

# BW Worship Services
PCO_SERVICE_TYPE_ID = "651167"

# ProPresenter NDI monitor (see the docstring at the top)
NDI_SOURCE = os.environ.get(
    "NDI_SOURCE",
    "VIDEO-MAC.LOCAL (Video Mac - NDI 1)"
)
NDI_FFMPEG = os.environ.get("NDI_FFMPEG", "/usr/local/bin/ffmpeg")
NDI_FPS = os.environ.get("NDI_FPS", "12")
NDI_WIDTH = os.environ.get("NDI_WIDTH", "960")
NDI_QUALITY = os.environ.get("NDI_QUALITY", "5")
NDI_CMD = os.environ.get("NDI_CMD", "")
CAMERA_URL = os.environ.get("CAMERA_URL", "rtsp://192.168.100.81:554/2")
CAMERA_FPS = os.environ.get("CAMERA_FPS", "10")
CAMERA_WIDTH = os.environ.get("CAMERA_WIDTH", "960")
CAMERA_CMD = os.environ.get("CAMERA_CMD", "")
NDI_STALL = float(os.environ.get("NDI_STALL", "8"))   # no frames this long -> restart
NDI_IDLE_STOP = 30   # seconds with no viewers before the bridge stops
NDI_STALE_AGE = 4    # a frame older than this is never shown as live

# Planning Center is only asked once per this many seconds, however
# many tablets are open. If it fails, the last good answer is reused.
CACHE_SECONDS = 60


# ============================================================
# PLANNING CENTER API
# ============================================================

def pco_get(path):
    credentials = f"{PCO_CLIENT_ID}:{PCO_PAT}"
    auth = base64.b64encode(credentials.encode()).decode()

    req = urllib.request.Request(
        PCO_BASE + path,
        headers={
            "Authorization": "Basic " + auth,
            "Accept": "application/json",
        },
    )

    with urllib.request.urlopen(req, timeout=15) as response:
        return json.load(response)


def fetch_all(path, included=None):
    """Fetch every page of a Planning Center collection.

    If a list is passed as `included`, resources sideloaded with
    ?include=... are appended to it.
    """
    result = []
    url = path

    while url:
        data = pco_get(url)
        result.extend(data.get("data", []))

        if included is not None:
            included.extend(data.get("included", []))

        url = data.get("links", {}).get("next")

        if url and url.startswith(PCO_BASE):
            url = url[len(PCO_BASE):]
        else:
            break

    return result


# ============================================================
# DATE / TIME HELPERS
# ============================================================

def next_sunday():
    today = date.today()
    days = (6 - today.weekday()) % 7
    return today + timedelta(days=days)


def local_dt(value):
    """ISO string from Planning Center -> aware datetime in server-local time."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        ).astimezone()
    except ValueError:
        return None


def parse_time(value):
    dt = local_dt(value)
    return dt.strftime("%-I:%M %p") if dt else ""


def clean_bpm(value):
    """Planning Center stores BPM as a number (sometimes 72.0). 0 or missing -> ''."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number <= 0:
        return ""
    return int(number) if number == int(number) else round(number, 1)


def song_key(item_attrs, arrangement_attrs):
    """Prefer the plan item's selected key over the arrangement's default key."""
    for value in (
        item_attrs.get("key_name"),
        item_attrs.get("key"),
        arrangement_attrs.get("chord_chart_key"),
        arrangement_attrs.get("key"),
    ):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def plan_date(plan):
    value = plan.get("attributes", {}).get("sort_date")
    dt = local_dt(value)
    if dt:
        return dt.date().isoformat()
    return str(value or "")[:10]


def pick_sunday_plans(plans):
    """Plans on the coming Sunday, or on the next Sunday that has any."""
    target = next_sunday().isoformat()

    exact = [p for p in plans if plan_date(p) == target]
    if exact:
        return exact

    sundays = []
    for plan in plans:
        d = plan_date(plan)
        try:
            if date.fromisoformat(d).weekday() == 6 and d >= target:
                sundays.append((d, plan))
        except ValueError:
            pass

    if not sundays:
        return []

    first = min(d for d, _ in sundays)
    return [plan for d, plan in sundays if d == first]


# ============================================================
# PLANNING CENTER DATA
# ============================================================

def sunday_data():
    plans = fetch_all(
        f"/service_types/{PCO_SERVICE_TYPE_ID}/plans"
        "?filter=future&per_page=100"
    )

    matching = pick_sunday_plans(plans)

    if not matching:
        return {
            "date": "",
            "times": [],
            "team": [],
            "songs": [],
            "planTitle": "No Sunday plan found",
        }

    times = []
    team = []
    songs = []
    titles = []
    seen_team = set()
    seen_songs = set()

    for plan in matching:
        plan_id = plan["id"]
        attrs = plan.get("attributes", {})
        base = f"/service_types/{PCO_SERVICE_TYPE_ID}/plans/{plan_id}"

        title = (
            attrs.get("title")
            or attrs.get("service_type_name")
            or "Sunday Service"
        )
        titles.append(title)

        # ---- service times ---------------------------------
        found_times = False

        try:
            for pt in fetch_all(f"{base}/plan_times?per_page=100"):
                a = pt.get("attributes", {})
                starts = a.get("starts_at")
                if not starts:
                    continue

                found_times = True
                times.append({
                    "name": a.get("name") or title,
                    "startsAt": starts,
                    "time": parse_time(starts),
                    "type": a.get("time_type") or "service",
                })
        except Exception as exc:
            print("Plan times error:", repr(exc))

        if not found_times and attrs.get("sort_date"):
            times.append({
                "name": title,
                "startsAt": attrs["sort_date"],
                "time": parse_time(attrs["sort_date"]),
                "type": "service",
            })

        # ---- songs (in running order, with BPM) -----------
        # BPM lives on the song's arrangement, so ask for it alongside
        # the items and match each item to its arrangement.
        plan_songs = []
        included = []

        items = fetch_all(
            f"{base}/items?per_page=100&include=arrangement",
            included,
        )

        bpm_by_arrangement = {
            res["id"]: res.get("attributes", {}).get("bpm")
            for res in included
            if res.get("type") == "Arrangement"
        }

        for item in items:
            a = item.get("attributes", {})

            if "song" not in str(a.get("item_type", "")).lower():
                continue

            name = a.get("title") or a.get("song_title") or ""
            if not name:
                continue

            arrangement = (
                item.get("relationships", {})
                .get("arrangement", {})
                .get("data")
                or {}
            )

            plan_songs.append((
                a.get("sequence") or 0,
                {
                    "name": name,
                    "bpm": clean_bpm(bpm_by_arrangement.get(arrangement.get("id"))),
                },
            ))

        plan_songs.sort(key=lambda pair: pair[0])

        for _, song in plan_songs:
            if song["name"] not in seen_songs:
                seen_songs.add(song["name"])
                songs.append(song)

        # ---- team ------------------------------------------
        for member in fetch_all(f"{base}/team_members?per_page=100"):
            a = member.get("attributes", {})

            name = a.get("name") or a.get("person_name") or ""
            role = a.get("team_position_name") or ""

            if not name or (name, role) in seen_team:
                continue

            seen_team.add((name, role))
            team.append({
                "name": name,
                "role": role,
                # C = confirmed, U = unconfirmed, D = declined
                "status": a.get("status") or "",
            })

    times.sort(key=lambda t: t["startsAt"])

    # Drop exact duplicates (same name and start time).
    unique, seen = [], set()
    for t in times:
        key = (t["name"], t["startsAt"])
        if key not in seen:
            seen.add(key)
            unique.append(t)

    return {
        "date": plan_date(matching[0]),
        "times": unique,
        "team": team,
        "songs": songs,
        "planTitle": "Sunday Services" if len(titles) > 1 else titles[0],
    }


def plan_page_data():
    """What the Plan Tools page shows: the full running order and the team.

    Items come from the first plan on the coming Sunday (its services share
    one order). The team is merged across every plan that day and grouped by
    Planning Center team, in the order Planning Center lists the teams.
    """
    plans = fetch_all(
        f"/service_types/{PCO_SERVICE_TYPE_ID}/plans"
        "?filter=future&per_page=100"
    )

    matching = pick_sunday_plans(plans)

    if not matching:
        return {
            "date": "",
            "planId": "",
            "planTitle": "No Sunday plan found",
            "items": [],
            "teams": [],
        }

    first = matching[0]
    first_attrs = first.get("attributes", {})
    titles = [
        p.get("attributes", {}).get("title")
        or p.get("attributes", {}).get("service_type_name")
        or "Sunday Service"
        for p in matching
    ]

    # ---- running order (BPM lives on the song's arrangement) ----
    included = []
    raw_items = fetch_all(
        f"/service_types/{PCO_SERVICE_TYPE_ID}/plans/{first['id']}"
        "/items?per_page=100&include=arrangement",
        included,
    )

    bpm_by_arrangement = {
        res["id"]: res.get("attributes", {}).get("bpm")
        for res in included
        if res.get("type") == "Arrangement"
    }

    arrangement_attrs = {
        res["id"]: res.get("attributes", {})
        for res in included if res.get("type") == "Arrangement"
    }

    items = []
    raw_items.sort(key=lambda i: i.get("attributes", {}).get("sequence") or 0)

    for item in raw_items:
        a = item.get("attributes", {})
        kind = str(a.get("item_type", "")).lower()
        title = a.get("title") or a.get("song_title") or ""

        if not title:
            continue

        entry = {
            "id": item["id"],
            "type": "song" if "song" in kind else "header" if kind == "header" else "item",
            "title": title,
        }

        if entry["type"] == "song":
            arrangement = (
                item.get("relationships", {})
                .get("arrangement", {})
                .get("data")
                or {}
            )
            entry["bpm"] = clean_bpm(bpm_by_arrangement.get(arrangement.get("id")))
            entry["key"] = song_key(a, arrangement_attrs.get(arrangement.get("id"), {}))

        items.append(entry)

    # ---- team, grouped by Planning Center team ----
    team_info = {}   # team id -> (sequence, name)
    groups = {}      # team id -> list of people
    seen = set()

    for plan in matching:
        included = []
        members = fetch_all(
            f"/service_types/{PCO_SERVICE_TYPE_ID}/plans/{plan['id']}"
            "/team_members?per_page=100&include=team",
            included,
        )

        for res in included:
            if res.get("type") == "Team":
                a = res.get("attributes", {})
                team_info[res["id"]] = (a.get("sequence"), a.get("name") or "Team")

        for member in members:
            a = member.get("attributes", {})
            name = a.get("name") or a.get("person_name") or ""
            role = a.get("team_position_name") or ""
            team_id = (
                member.get("relationships", {})
                .get("team", {})
                .get("data")
                or {}
            ).get("id") or ""

            if not name or (team_id, name, role) in seen:
                continue

            seen.add((team_id, name, role))
            groups.setdefault(team_id, []).append({
                "name": name,
                "role": role,
                # C = confirmed, U = unconfirmed, D = declined
                "status": a.get("status") or "",
            })

    def team_order(team_id):
        sequence, name = team_info.get(team_id, (None, "Team"))
        return (9999 if sequence is None else sequence, name)

    teams = [
        {"name": team_info.get(team_id, (None, "Team"))[1], "people": people}
        for team_id, people in sorted(groups.items(), key=lambda pair: team_order(pair[0]))
    ]

    return {
        "date": plan_date(first),
        "planId": str(first["id"]),
        "planTitle": "Sunday Services" if len(matching) > 1 else titles[0],
        "items": items,
        "teams": teams,
    }


# ============================================================
# CACHE
# ============================================================

_cache = {"at": 0.0, "data": None}
_lock = threading.Lock()


def cached_sunday_data():
    with _lock:
        fresh = (time.time() - _cache["at"]) < CACHE_SECONDS

        if _cache["data"] is not None and fresh:
            return _cache["data"]

        try:
            _cache["data"] = sunday_data()
            _cache["at"] = time.time()
        except Exception as exc:
            print("PCO Error:", repr(exc))
            if _cache["data"] is None:
                raise
            # Planning Center is unreachable: keep serving the last good copy.

        return _cache["data"]


_plan_cache = {"at": 0.0, "data": None}


def cached_plan_data(force=False):
    with _lock:
        fresh = (time.time() - _plan_cache["at"]) < CACHE_SECONDS

        if _plan_cache["data"] is not None and fresh and not force:
            return _plan_cache["data"]

        try:
            _plan_cache["data"] = plan_page_data()
            _plan_cache["at"] = time.time()
        except Exception as exc:
            print("PCO Plan Error:", repr(exc))
            if _plan_cache["data"] is None:
                raise
            # Planning Center is unreachable: keep serving the last good copy.

        return _plan_cache["data"]


# ============================================================
# SOUND OPERATOR ASSIGNMENTS
# ============================================================

OPERATOR_DATA_FILE = os.path.join(
    os.path.expanduser("~"),
    "Library", "Application Support", "Crosspoint AV Control",
    "sound-operator-assignments.json"
)
_operator_data_lock = threading.Lock()


def read_operator_assignments():
    try:
        with open(OPERATOR_DATA_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_operator_assignment(payload):
    plan_id = str(payload.get("planId") or "").strip()
    actual = str(payload.get("actualOperator") or "").strip()
    scheduled = str(payload.get("scheduledOperator") or "").strip()
    notes = str(payload.get("notes") or "").strip()[:2000]
    training = bool(payload.get("training"))

    if not plan_id or not actual:
        raise ValueError("A service plan and actual sound operator are required.")

    assignment = {
        "planId": plan_id,
        "scheduledOperator": scheduled,
        "actualOperator": actual,
        "training": training,
        "notes": notes,
        "savedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
    }

    with _operator_data_lock:
        assignments = read_operator_assignments()
        assignments[plan_id] = assignment
        folder = os.path.dirname(OPERATOR_DATA_FILE)
        os.makedirs(folder, exist_ok=True)
        temporary = OPERATOR_DATA_FILE + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(assignments, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, OPERATOR_DATA_FILE)

    return assignment


# ============================================================
# NDI BRIDGE
# ============================================================

def clean_log(text):
    """Hide any user:password@ that ffmpeg echoes back from a camera URL."""
    return re.sub(r"://[^/@\s]*@", "://***@", text)


class FrameBridge:
    """
    Runs one ffmpeg process that receives a video source (NDI or RTSP) and
    writes JPEG frames, keeps the newest frame in memory, and hands it to
    any number of viewers.

    - One connection to the source no matter how many tablets are watching.
    - Starts when someone asks for a frame, stops after NDI_IDLE_STOP
      seconds with no viewers, so it costs nothing when nobody is looking.
    - If frames stop arriving, the process is killed and restarted.
    """

    def __init__(self, name, build_command):
        self.name = name
        self.build_command = build_command
        self.cond = threading.Condition()
        self.proc = None
        self.frame = None
        self.seq = 0
        self.frame_at = 0.0
        self.started_at = 0.0
        self.last_request = 0.0
        self.state = "idle"
        self.error = ""
        self.fail_count = 0
        self.next_start = 0.0

        atexit.register(self._stop_proc)
        threading.Thread(target=self._supervise, daemon=True).start()

    # ---- configuration ---------------------------------------

    def command(self):
        return self.build_command()

    # ---- supervisor ------------------------------------------

    def _supervise(self):
        while True:
            time.sleep(0.5)
            try:
                self._tick()
            except Exception as exc:
                print(f"[{self.name}] supervisor error:", repr(exc))

    def _tick(self):
        now = time.time()
        cmd = self.command()

        if cmd is None:
            self.state = "not-configured"
            return

        wanted = (now - self.last_request) < NDI_IDLE_STOP
        proc = self.proc

        if proc is not None:
            if proc.poll() is not None:
                self.proc = None
                self._clear_frame()
                self.state = "stopped"
                self.fail_count += 1
                self.next_start = now + min(10, 1 + self.fail_count)
                return

            if not wanted:
                self._stop_proc()
                self.state = "idle"
                return

            if now - max(self.frame_at, self.started_at) > NDI_STALL:
                print(f"[{self.name}] no frames for {NDI_STALL:g}s, restarting")
                self._stop_proc()
                self.state = "stalled"
                self.fail_count += 1
                self.next_start = now + 1
            return

        if wanted and now >= self.next_start:
            self._start(cmd)

    def _start(self, cmd):
        try:
            env = os.environ.copy()
            env["DYLD_LIBRARY_PATH"] = "/Library/NDI SDK for Apple/lib/macOS"

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=env,
            )
        except OSError as exc:
            print(f"[{self.name}] could not start:", exc)
            self.error = clean_log(str(exc))
            self.state = "stopped"
            self.fail_count += 1
            self.next_start = time.time() + min(10, 1 + self.fail_count)
            return

        print(f"[{self.name}] started")
        self.proc = proc
        self.started_at = time.time()
        self.state = "starting"
        self.error = ""

        threading.Thread(target=self._read, args=(proc,), daemon=True).start()
        threading.Thread(target=self._drain_errors, args=(proc,), daemon=True).start()

    def _stop_proc(self):
        proc, self.proc = self.proc, None

        if proc is None:
            return

        try:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        except Exception:
            pass

        self._clear_frame()

    def _clear_frame(self):
        with self.cond:
            self.frame = None

    # ---- reading frames --------------------------------------

    def _read(self, proc):
        """Split ffmpeg's stdout into individual JPEGs (FFD8 ... FFD9)."""
        buf = b""

        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                break

            buf += chunk

            while True:
                start = buf.find(b"\xff\xd8")

                if start < 0:
                    buf = buf[-1:]
                    break

                end = buf.find(b"\xff\xd9", start + 2)

                if end < 0:
                    buf = buf[start:]
                    break

                self._publish(proc, buf[start:end + 2])
                buf = buf[end + 2:]

    def _drain_errors(self, proc):
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if line:
                line = clean_log(line)
                print(f"[{self.name}]", line)
                self.error = line

    def _publish(self, proc, frame):
        if proc is not self.proc:
            return

        with self.cond:
            self.frame = frame
            self.seq += 1
            self.frame_at = time.time()
            self.state = "streaming"
            self.error = ""
            self.fail_count = 0
            self.cond.notify_all()

    # ---- used by the HTTP handler ----------------------------

    def wait_frame(self, after, timeout):
        """Newest frame newer than `after`, or None if nothing arrives in time."""
        self.last_request = time.time()
        deadline = time.time() + timeout

        with self.cond:
            if after > self.seq:
                after = -1   # the server restarted and the counter reset

            while True:
                fresh = (
                    self.frame is not None
                    and time.time() - self.frame_at < NDI_STALE_AGE
                )

                if fresh and self.seq > after:
                    return self.seq, self.frame

                remaining = deadline - time.time()
                if remaining <= 0:
                    return None

                self.cond.wait(remaining)

    def reason(self):
        if self.command() is None:
            return "not-configured"
        if self.state == "streaming":
            return "no-signal"
        if self.state in ("stopped", "stalled"):
            return self.state
        return "starting"

    def error_text(self):
        return re.sub(r"[^\x20-\x7e]", " ", self.error)[:120]

    def status(self):
        age = int((time.time() - self.frame_at) * 1000) if self.frame_at else None
        return {
            "configured": self.command() is not None,
            "state": self.state,
            "running": self.proc is not None,
            "frameAgeMs": age,
            "frames": self.seq,
            "error": self.error_text(),
        }


def ndi_command():
    if NDI_CMD:
        return shlex.split(NDI_CMD)

    if not NDI_SOURCE:
        return None

    return [
        NDI_FFMPEG, "-hide_banner", "-loglevel", "error",
        "-fflags", "nobuffer",
        "-f", "libndi_newtek", "-i", NDI_SOURCE,
        "-an",
        "-vf", f"fps={NDI_FPS},scale={NDI_WIDTH}:-2",
        "-pix_fmt", "yuvj420p",
        "-c:v", "mjpeg", "-q:v", NDI_QUALITY,
        "-f", "image2pipe", "-",
    ]


def camera_command():
    if CAMERA_CMD:
        return shlex.split(CAMERA_CMD)

    if not CAMERA_URL:
        return None

    return [
        NDI_FFMPEG, "-hide_banner", "-loglevel", "error",
        "-rtsp_transport", "tcp",
        "-fflags", "nobuffer", "-flags", "low_delay",
        "-i", CAMERA_URL,
        "-an",
        "-vf", f"fps={CAMERA_FPS},scale={CAMERA_WIDTH}:-2",
        "-pix_fmt", "yuvj420p",
        "-c:v", "mjpeg", "-q:v", NDI_QUALITY,
        "-f", "image2pipe", "-",
    ]


ndi = FrameBridge("ndi", ndi_command)
camera = FrameBridge("camera", camera_command)


# ============================================================
# HTTP SERVER
# ============================================================

class Handler(SimpleHTTPRequestHandler):

    _api = False

    def __init__(self, *args, **kwargs):
        # Serve this project's files regardless of the directory Terminal was
        # in when `python3 server.py` was launched.
        project_dir = os.path.dirname(os.path.abspath(__file__))
        super().__init__(*args, directory=project_dir, **kwargs)

    def end_headers(self):
        # Make sure the tablet always picks up edited pages.
        if not self._api:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send_json(self, status, payload):
        body = json.dumps(payload).encode()

        self._api = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # The monitor polls many times a second; keep the log readable.
        if self.path.startswith(("/api/ndi/", "/api/camera/")):
            return
        super().log_message(fmt, *args)

    def serve_frame(self, bridge):
        try:
            after = int(parse_qs(urlparse(self.path).query).get("after", ["-1"])[0])
        except ValueError:
            after = -1

        result = bridge.wait_frame(after, 1.5)
        self._api = True

        try:
            if result is None:
                self.send_response(204)
                self.send_header("X-Reason", bridge.reason())
                self.send_header("X-Error", bridge.error_text())
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return

            seq, frame = result
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(frame)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Seq", str(seq))
            self.end_headers()
            self.wfile.write(frame)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def proxy_companion(self):
        """Reverse-proxy Companion, including its WebSocket connection, under /companion/."""
        parsed = urlparse(self.path)
        if parsed.path == COMPANION_PREFIX:
            self.send_response(308)
            self.send_header("Location", COMPANION_PREFIX + "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        suffix = parsed.path[len(COMPANION_PREFIX):]
        upstream_path = (suffix or "/")
        if parsed.query:
            upstream_path += "?" + parsed.query

        # Companion's supported subpath mode makes its own assets and API calls
        # include this prefix. This is the same header used in its nginx example.
        upgrade = self.headers.get("Upgrade", "").lower()
        if upgrade == "websocket":
            self.proxy_companion_websocket(upstream_path)
            return

        body = None
        length = self.headers.get("Content-Length")
        if length:
            try:
                body = self.rfile.read(int(length))
            except (ValueError, OSError):
                self.send_error(400, "Invalid request body")
                return

        conn = http.client.HTTPConnection(COMPANION_HOST, COMPANION_PORT, timeout=30)
        hop_headers = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                       "te", "trailers", "transfer-encoding", "upgrade", "host"}
        headers = {k: v for k, v in self.headers.items() if k.lower() not in hop_headers}
        headers["Host"] = self.headers.get("Host", f"{COMPANION_HOST}:{COMPANION_PORT}")
        headers["Companion-custom-prefix"] = COMPANION_PREFIX.lstrip("/")
        headers["X-Forwarded-For"] = self.client_address[0]
        headers["X-Forwarded-Proto"] = "http"
        headers["Connection"] = "close"

        try:
            conn.request(self.command, upstream_path, body=body, headers=headers)
            response = conn.getresponse()
            payload = response.read()
            self.send_response(response.status, response.reason)
            blocked = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                       "te", "trailers", "transfer-encoding", "upgrade", "content-length"}
            for key, value in response.getheaders():
                lower_key = key.lower()
                if lower_key in blocked:
                    continue

                # Companion is intentionally embedded by companion.html on
                # this same AV Control origin. Do not forward upstream frame
                # denial headers that can make the iframe blank even though
                # the proxied URL works when opened as a top-level page.
                if lower_key == "x-frame-options":
                    continue

                # Preserve Companion's other CSP protections, but remove only
                # frame-ancestors: that directive governs who may embed this
                # response and would otherwise override AV Control's embed.
                if lower_key in ("content-security-policy", "content-security-policy-report-only"):
                    directives = [d.strip() for d in value.split(";") if d.strip()]
                    directives = [d for d in directives if d.split(None, 1)[0].lower() != "frame-ancestors"]
                    if not directives:
                        continue
                    value = "; ".join(directives)

                # If Companion redirects to a root-relative URL, keep the
                # browser inside the /companion/ namespace instead of sending
                # it back to AV Control's own root.
                if lower_key == "location" and value.startswith("/") and not value.startswith(COMPANION_PREFIX + "/"):
                    value = COMPANION_PREFIX + value
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD" and payload:
                self.wfile.write(payload)
        except (OSError, http.client.HTTPException) as exc:
            print("Companion proxy error:", repr(exc))
            try:
                self.send_error(502, "Companion is not reachable on its HTTP port")
            except (BrokenPipeError, ConnectionResetError):
                pass
        finally:
            conn.close()

    def proxy_companion_websocket(self, upstream_path):
        """Tunnel a browser WebSocket upgrade to Companion without terminating it."""
        upstream = None
        try:
            upstream = socket.create_connection((COMPANION_HOST, COMPANION_PORT), timeout=10)
            upstream.settimeout(None)
            lines = [f"{self.command} {upstream_path} HTTP/1.1"]
            for key, value in self.headers.items():
                if key.lower() != "host":
                    lines.append(f"{key}: {value}")
            lines.append(f"Host: {self.headers.get('Host', f'{COMPANION_HOST}:{COMPANION_PORT}')}")
            lines.append(f"Companion-custom-prefix: {COMPANION_PREFIX.lstrip('/')}")
            lines.append(f"X-Forwarded-For: {self.client_address[0]}")
            upstream.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))

            handshake = b""
            while b"\r\n\r\n" not in handshake:
                chunk = upstream.recv(4096)
                if not chunk:
                    raise ConnectionError("Companion closed the WebSocket handshake")
                handshake += chunk
                if len(handshake) > 65536:
                    raise ConnectionError("Oversized WebSocket handshake")
            head, remainder = handshake.split(b"\r\n\r\n", 1)
            self.connection.sendall(head + b"\r\n\r\n" + remainder)

            sockets = [self.connection, upstream]
            while True:
                readable, _, exceptional = select.select(sockets, [], sockets, 60)
                if exceptional or not readable:
                    break
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    target = upstream if source is self.connection else self.connection
                    target.sendall(data)
        except (OSError, ConnectionError) as exc:
            print("Companion WebSocket proxy error:", repr(exc))
        finally:
            if upstream is not None:
                try:
                    upstream.close()
                except OSError:
                    pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path == COMPANION_PREFIX or path.startswith(COMPANION_PREFIX + "/"):
            self.proxy_companion()
            return

        bridges = {"/api/ndi": ndi, "/api/camera": camera}

        for prefix, bridge in bridges.items():
            if path == prefix + "/frame.jpg":
                self.serve_frame(bridge)
                return

            if path == prefix + "/status":
                self.send_json(200, bridge.status())
                return

        if path == "/api/pco/sunday":
            try:
                self.send_json(200, cached_sunday_data())
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return

        if path == "/api/pco/plan":
            force = "fresh" in parse_qs(urlparse(self.path).query)
            try:
                self.send_json(200, cached_plan_data(force))
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return

        if path == "/api/sound/operator":
            try:
                plan = cached_plan_data()
                plan_id = str(plan.get("planId") or "")
                assignments = read_operator_assignments()
                self.send_json(200, {
                    "planId": plan_id,
                    "assignment": assignments.get(plan_id),
                })
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return

        # Never hand out source files over the network.
        if path.endswith(".py"):
            self.send_error(404)
            return

        super().do_GET()


    def _proxy_companion_if_needed(self):
        path = urlparse(self.path).path
        if path == COMPANION_PREFIX or path.startswith(COMPANION_PREFIX + "/"):
            self.proxy_companion()
            return True
        return False

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/sound/operator":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 16384:
                    raise ValueError("Invalid request size.")
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                assignment = save_operator_assignment(payload)
                self.send_json(200, {"ok": True, "assignment": assignment})
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self.send_json(400, {"error": str(exc)})
            except Exception as exc:
                self.send_json(500, {"error": str(exc)})
            return

        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_PUT(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_PATCH(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_DELETE(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_OPTIONS(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_HEAD(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)


if __name__ == "__main__":
    if not (PCO_CLIENT_ID and PCO_PAT):
        sys.exit(
            "Set the PCO_CLIENT_ID and PCO_PAT environment variables "
            "before starting the server."
        )

    print(f"AV controller running at http://{HOST}:{PORT}")
    print(f"Planning Center service type: {PCO_SERVICE_TYPE_ID}")
    print(f"Companion proxy: http://{HOST}:{PORT}{COMPANION_PREFIX}/ -> http://{COMPANION_HOST}:{COMPANION_PORT}/")

    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
