#!/usr/bin/env python3
"""
Crosspoint AV controller.

Serves the application, Planning Center API endpoints, and the Companion
reverse proxy.
"""
import base64
import json
import os
import socket
import select
import http.client
import sys
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import announcements
import devices
import guides
import kids_calls
import live_feed
import machine
import pin
import plan_annotations
import playbook
import reaper
import room
import spl


# ============================================================
# SETTINGS
# ============================================================

HOST = "0.0.0.0"
PORT = int(os.environ.get("AVCONTROL_PORT") or 8080)      # the Linux version runs both rooms on one computer

# Companion may run on this computer or another. Control proxies it under /companion/
# so older touchscreen browsers only need a plain HTTP connection to this server.
COMPANION_HOST = os.environ.get("COMPANION_HOST", "192.168.0.100")
COMPANION_PORT = int(os.environ.get("COMPANION_PORT", "8000"))
COMPANION_PREFIX = "/companion"

# Credentials come from the environment only. They are never stored in this
# file or in the repository. (The AVControl Mac app reads them from the macOS
# Keychain and passes them to this process; from Terminal, export them first.)
PCO_CLIENT_ID = os.environ.get("PCO_CLIENT_ID", "")
PCO_PAT = os.environ.get("PCO_PAT", "")

# Welcome screen on the touchscreens (Mac app: Configuration). 0 = only when the
# logo is tapped.
try:
    WELCOME_MINUTES = max(0.0, min(240.0, float(os.environ.get("AVCONTROL_WELCOME_MINUTES") or 0)))
except ValueError:
    WELCOME_MINUTES = 0.0
WELCOME_TITLE = os.environ.get("AVCONTROL_WELCOME_TITLE", "").strip()[:60] or "Welcome to Crosspoint"

# Shown in the startup banner. Set by the Mac app; "dev" when run by hand.
APP_VERSION = os.environ.get("AVCONTROL_VERSION", "dev")

PCO_BASE = "https://api.planningcenteronline.com/services/v2"

# BW Worship Services
PCO_SERVICE_TYPE_ID = "651167"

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


NO_PLAN_TITLE = "No upcoming plan found"


def pick_next_plans(plans, today=None):
    """Plans on the next service date, whatever day of the week it falls on.

    That is the earliest date from today onward, so a Thursday Christmas Eve
    service is chosen over the Sunday after it, and an ordinary week still
    resolves to Sunday. Every plan on that date is returned (a day with several
    services has one plan per service).
    """
    cutoff = (today or date.today()).isoformat()
    upcoming = []
    for plan in plans:
        d = plan_date(plan)
        if len(d) == 10 and d >= cutoff:       # ISO dates compare correctly as text
            upcoming.append((d, plan))

    if not upcoming:
        return []

    first = min(d for d, _ in upcoming)
    return [plan for d, plan in upcoming if d == first]


# Old name, kept so anything still calling it keeps working.
pick_sunday_plans = pick_next_plans


def is_sunday(day):
    try:
        return date.fromisoformat(day).weekday() == 6
    except ValueError:
        return False


def service_name(day):
    """Fallback title when a plan has none."""
    return "Sunday Service" if is_sunday(day) else "Service"


def combined_title(titles, day):
    """Title for several plans on one day."""
    if len(titles) == 1:
        return titles[0]
    return "Sunday Services" if is_sunday(day) else "Services"


# ============================================================
# PLANNING CENTER DATA
# ============================================================

def sunday_data():
    plans = fetch_all(
        f"/service_types/{PCO_SERVICE_TYPE_ID}/plans"
        "?filter=future&per_page=100"
    )

    matching = pick_next_plans(plans)

    if not matching:
        return {
            "date": "",
            "times": [],
            "team": [],
            "songs": [],
            "planTitle": NO_PLAN_TITLE,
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
            or service_name(plan_date(plan))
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
        "planTitle": combined_title(titles, plan_date(matching[0])),
    }


def plan_page_data():
    """What the Plan Tools page shows: the full running order and the team.

    Items come from the first plan on the next service date (its services share
    one order). The team is merged across every plan that day and grouped by
    Planning Center team, in the order Planning Center lists the teams.
    """
    plans = fetch_all(
        f"/service_types/{PCO_SERVICE_TYPE_ID}/plans"
        "?filter=future&per_page=100"
    )

    matching = pick_next_plans(plans)

    if not matching:
        return {
            "date": "",
            "planId": "",
            "planTitle": NO_PLAN_TITLE,
            "items": [],
            "teams": [],
        }

    first = matching[0]
    first_attrs = first.get("attributes", {})
    titles = [
        p.get("attributes", {}).get("title")
        or p.get("attributes", {}).get("service_type_name")
        or service_name(plan_date(p))
        for p in matching
    ]

    # ---- running order (BPM lives on the song's arrangement) ----
    included = []
    raw_items = fetch_all(
        f"/service_types/{PCO_SERVICE_TYPE_ID}/plans/{first['id']}"
        "/items?per_page=100&include=arrangement,song",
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

    # Fetch image attachments for each unique song in the plan.
    song_ids = set()
    for raw_item in raw_items:
        song_rel = (raw_item.get("relationships", {}).get("song", {}).get("data") or {})
        if song_rel.get("id"):
            song_ids.add(str(song_rel["id"]))

    artwork_by_song = {}
    image_extensions = (".jpg", ".jpeg", ".png", ".webp", ".gif")
    for song_id in song_ids:
        try:
            attachments = fetch_all(f"/songs/{song_id}/attachments?per_page=100")
            choices = []
            for attachment in attachments:
                attrs = attachment.get("attributes", {})
                mime = str(attrs.get("content_type") or "").lower()
                filename = str(attrs.get("filename") or attrs.get("filetype") or "").lower()
                if not (mime.startswith("image/") or filename.endswith(image_extensions)):
                    continue
                image_url = attrs.get("thumbnail_url") or attrs.get("url") or attrs.get("linked_url") or attrs.get("remote_link")
                if image_url:
                    choices.append((str(attrs.get("page_order") or ""), str(image_url)))
            if choices:
                choices.sort(key=lambda pair: pair[0])
                artwork_by_song[song_id] = choices[0][1]
        except Exception as exc:
            print("Song artwork error for", song_id, ":", repr(exc))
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
            song_rel = (item.get("relationships", {}).get("song", {}).get("data") or {})
            song_id = str(song_rel.get("id") or "")
            if song_id and artwork_by_song.get(song_id):
                entry["artwork"] = artwork_by_song[song_id]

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
        "planTitle": combined_title(titles, plan_date(first)),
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

    def send_json(self, status, payload, extra_headers=None):
        body = json.dumps(payload).encode()

        self._api = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # Pages ask for these many times a second; don't fill the log with them.
        if getattr(self, "path", "").startswith(("/api/live/", "/api/spl?", "/api/devices?", "/api/server?", "/api/room", "/api/calls")):
            return
        super().log_message(fmt, *args)

    def proxy_companion(self):
        """Reverse-proxy Companion, including its WebSocket connection, under /companion/."""
        parsed = urlparse(self.path)
        if not pin.allow_companion(self, parsed.path[len(COMPANION_PREFIX):]):
            return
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
                # this same Control origin. Do not forward upstream frame
                # denial headers that can make the iframe blank even though
                # the proxied URL works when opened as a top-level page.
                if lower_key == "x-frame-options":
                    continue

                # Preserve Companion's other CSP protections, but remove only
                # frame-ancestors: that directive governs who may embed this
                # response and would otherwise override Control's embed.
                if lower_key in ("content-security-policy", "content-security-policy-report-only"):
                    directives = [d.strip() for d in value.split(";") if d.strip()]
                    directives = [d for d in directives if d.split(None, 1)[0].lower() != "frame-ancestors"]
                    if not directives:
                        continue
                    value = "; ".join(directives)

                # If Companion redirects to a root-relative URL, keep the
                # browser inside the /companion/ namespace instead of sending
                # it back to Control's own root.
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
        path = urlparse(self.path).path

        if guides.get(self, path) or playbook.get(self, path):
            return

        if path.rstrip("/") == "/api/announcements":
            announcements._get(self)
            return

        if path == "/api/plan-annotations":
            plan_annotations.get(self)
            return

        if path == "/api/welcome":
            self.send_json(200, {"minutes": WELCOME_MINUTES, "title": WELCOME_TITLE})
            return

        if path == "/api/pin":
            pin.status(self)
            return

        if path == "/api/live/frame":
            live_feed.get_frame(self)
            return

        if path == "/api/live/status":
            live_feed.get_status(self)
            return

        if devices.get(self, path) or spl.get(self, path) or kids_calls.get(self, path) or machine.get(self, path):
            return

        if path == "/display":  # the address CM170 Meter used, for ProPresenter
            self.path = "/sound-display.html"

        if path == COMPANION_PREFIX or path.startswith(COMPANION_PREFIX + "/"):
            self.proxy_companion()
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

        # Never hand out source files over the network.
        if path.endswith(".py") or path in room.ONLY_KIDS:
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
        if devices.post(self, urlparse(self.path).path) or spl.post(self, urlparse(self.path).path):
            return
        if kids_calls.post(self, urlparse(self.path).path) or machine.post(self, urlparse(self.path).path):
            return
        if urlparse(self.path).path == "/api/pin":
            pin.enter(self)
            return
        if urlparse(self.path).path == "/api/reaper/restart":
            reaper.restart(self)        # the button asks for a second tap
            return
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_PUT(self):
        if guides.put(self, urlparse(self.path).path) or playbook.put(self, urlparse(self.path).path):
            return
        if urlparse(self.path).path == "/api/spl/import":
            spl.import_old(self, trusted=devices.who(self) is not None)
            return
        if urlparse(self.path).path.rstrip("/") == "/api/announcements":
            announcements._put(self)
            return
        if urlparse(self.path).path == "/api/plan-annotations":
            plan_annotations.put(self)
            return
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_PATCH(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_DELETE(self):
        if playbook.delete(self, urlparse(self.path).path):
            return
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_OPTIONS(self):
        if urlparse(self.path).path.rstrip("/") == "/api/announcements":
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, PUT, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self._proxy_companion_if_needed():
            self.send_error(405)

    def do_HEAD(self):
        if not self._proxy_companion_if_needed():
            self.send_error(405)


class KidsHandler(Handler):
    """The Kids Room's server: only room.py's pages and controls."""

    def _room(self):
        room.handle(self, self.command, urlparse(self.path).path, super(Handler, self).do_GET)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _room


def also_listen(handler):
    """The same server on port 80 too, so an address needs no :8080 (Linux version). Never stops the real one."""
    extra = os.environ.get("AVCONTROL_ALSO_PORT", "")
    if not extra.isdigit():
        return
    try:
        second = ThreadingHTTPServer((HOST, int(extra)), handler)
    except (OSError, OverflowError) as exc:
        print(f"Can't also use port {extra}: {exc}")
        return
    threading.Thread(target=second.serve_forever, daemon=True).start()
    print(f"Also on port {extra}")


if __name__ == "__main__":
    if room.KIDS:
        httpd = ThreadingHTTPServer((HOST, PORT), KidsHandler)
        room.start()
        also_listen(KidsHandler)
        print(f"AVControl {APP_VERSION}, {room.TITLE}, running at http://{HOST}:{PORT}")
        httpd.serve_forever()

    if not (PCO_CLIENT_ID and PCO_PAT):
        sys.exit(
            "Set the PCO_CLIENT_ID and PCO_PAT environment variables "
            "before starting the server."
        )

    print(f"AVControl {APP_VERSION}")
    print(f"AV controller running at http://{HOST}:{PORT}")
    print(f"Planning Center service type: {PCO_SERVICE_TYPE_ID}")
    print(f"Companion proxy: http://{HOST}:{PORT}{COMPANION_PREFIX}/ -> http://{COMPANION_HOST}:{COMPANION_PORT}/")

    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    kids_calls.begin()
    also_listen(Handler)
    spl.start()                 # only once the port is ours, so two servers never record
    httpd.serve_forever()
