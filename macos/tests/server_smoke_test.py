#!/usr/bin/env python3
"""Smoke test for the AVControl *server* as the Mac app launches it.

This does NOT test the Swift menu bar app. It tests the thing the Swift app
launches: the Python interpreter + server.py, run the way ServerProcessManager
runs them (clean environment, read-only server directory, separate writable
data directory, unbuffered output, no bytecode writing).

Usage:
    server_smoke_test.py --python /path/to/python3 --server-dir /path/to/server

Exit status is 0 only if every check passed. Port 8080 must be free.
"""
import argparse
import json
import re
import os
import shutil
import signal
import socket
import socketserver
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8080
FAKE_ID = "smoketest-client-id-0000"
FAKE_PAT = "smoketest-pat-secret-9999"
LIVE_TOKEN = "smoketest-live-token"
COMPANION_PORT = 18000

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail and not ok else ""))


# --------------------------------------------------------------------------
# Mock Companion upstream (records what AVControl's proxy sends it)
# --------------------------------------------------------------------------
seen = []


class MockCompanion(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        if self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/emulator/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"mock companion ok"
        self.send_response(200)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET


class MockWebSocket(socketserver.BaseRequestHandler):
    def handle(self):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            data += chunk
        seen.append(("WS " + data.split(b"\r\n", 1)[0].decode(), {
            line.split(b":", 1)[0].decode().lower(): line.split(b":", 1)[1].strip().decode()
            for line in data.split(b"\r\n")[1:] if b":" in line}))
        self.request.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                             b"Connection: Upgrade\r\n\r\n")
        while True:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            self.request.sendall(chunk)


class Router(MockCompanion):
    """Port 18000 serves HTTP; websocket upgrades are detected and tunnelled."""

    def do_GET(self):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            seen.append(("WS GET " + self.path, {k.lower(): v for k, v in self.headers.items()}))
            self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                             b"Connection: Upgrade\r\n\r\n")
            self.wfile.flush()
            self.connection.settimeout(5)
            try:
                while True:
                    chunk = self.connection.recv(4096)
                    if not chunk:
                        break
                    self.connection.sendall(chunk)
            except OSError:
                pass
            self.close_connection = True
            return
        super().do_GET()


# --------------------------------------------------------------------------
def http(path, method="GET", body=None, headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=body, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def port_open(host="127.0.0.1", port=PORT):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def wait_port(proc, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            return False
        if port_open():
            return True
        time.sleep(0.2)
    return False


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except OSError:
        ip = None
    finally:
        s.close()
    return ip if ip and not ip.startswith("127.") else None


def clean_env(data_dir):
    # Mirrors ServerProcessManager.makeEnvironment(): nothing inherited.
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": data_dir,
        "LANG": "en_US.UTF-8",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "AVCONTROL_DATA_DIR": data_dir,
        "AVCONTROL_VERSION": "smoke-test",
        "COMPANION_HOST": "127.0.0.1",
        "COMPANION_PORT": str(COMPANION_PORT),
        "AVCONTROL_LIVE_TOKEN": LIVE_TOKEN,
    }
    return env


def launch(py, server_py, env):
    return subprocess.Popen([py, "-u", server_py], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, cwd=env["AVCONTROL_DATA_DIR"], text=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", required=True)
    ap.add_argument("--server-dir", required=True)
    args = ap.parse_args()

    if port_open():
        print(f"Port {PORT} is already in use; stop whatever is using it and retry.")
        return 2

    work = tempfile.mkdtemp(prefix="avcontrol-smoke-")
    server_dir = os.path.join(work, "server")      # stands in for AVControl.app/Contents/Resources/server
    data_dir = os.path.join(work, "data")           # stands in for ~/Library/Application Support/AVControl
    shutil.copytree(args.server_dir, server_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    os.makedirs(data_dir)
    # Make the "bundle" read-only, as a signed .app effectively is.
    for root, dirs, files in os.walk(server_dir):
        for name in dirs + files:
            p = os.path.join(root, name)
            os.chmod(p, os.stat(p).st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    os.chmod(server_dir, os.stat(server_dir).st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    server_py = os.path.join(server_dir, "server.py")

    up = ThreadingHTTPServer(("127.0.0.1", COMPANION_PORT), Router)
    threading.Thread(target=up.serve_forever, daemon=True).start()

    proc = None
    try:
        # 1. Missing credentials: must refuse to start, with a clear message.
        env = clean_env(data_dir)
        p0 = launch(args.python, server_py, env)
        out0, _ = p0.communicate(timeout=20)
        check("exits with a clear error when credentials are missing",
              p0.returncode not in (0, None) and "PCO_CLIENT_ID" in out0, out0[-200:])

        # 2. Normal start.
        shelf = os.path.join(data_dir, "OneDrive Guides")
        for name, body in {"02 - Stage Setup/Keys Setup.PDF": b"%PDF-1.4 keys", "Systems/Main Rack.pdf": b"%PDF-1.4 rack",
                           "Read_Me First.pdf": b"%PDF-1.4 hi", "Systems/notes.docx": b"x", ".hidden/x.pdf": b"%PDF-"}.items():
            os.makedirs(os.path.dirname(os.path.join(shelf, name)), exist_ok=True)
            with open(os.path.join(shelf, name), "wb") as f:
                f.write(body)
        os.symlink("/etc/hosts", os.path.join(shelf, "secret.pdf"))
        env["AVCONTROL_MICS"] = json.dumps([{"name": "HH1", "pack": ""}, {"name": " Guest  1 ", "pack": "OTE 1"},
                                            {"name": "HH1"}, {"name": ""}, {"name": "Pad C"}, "x"])
        with open(os.path.join(data_dir, "plan_annotations.json"), "w") as f:
            json.dump({"p1": {"i2": ["Old Mic"]}}, f)
        env["AVCONTROL_GUIDES_DIR"] = shelf
        # More folders: one elsewhere, one inside the main folder, one that isn't there.
        training, inside = os.path.join(data_dir, "Volunteer Training"), os.path.join(shelf, "Projects")
        for path, body in ((os.path.join(training, "Audio", "Main Rack.pdf"), b"%PDF-1.4 train"),
                           (os.path.join(inside, "Lobby TVs.pdf"), b"%PDF-1.4 lobby")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(body)
        env["AVCONTROL_GUIDES_MORE"] = json.dumps([
            {"name": "Training", "path": training}, {"name": " ", "path": inside},
            {"name": "Twice", "path": training}, {"name": "Lost", "path": os.path.join(data_dir, "nowhere")}, 7])
        env.update({"PCO_CLIENT_ID": FAKE_ID, "PCO_PAT": FAKE_PAT})
        proc = launch(args.python, server_py, env)
        check("server starts and listens on 8080", wait_port(proc))
        if proc.poll() is not None:
            print(proc.stdout.read())
            return 1

        st, h, b = http("/")
        check("GET / returns 200", st == 200, st)
        for page in ("/index.html", "/home.css", "/home-tiles.js", "/home-expand.js", "/playbook.html", "/playbook-control.js", "/playbook-control.css", "/manifest.json", "/assets/app-icon-180.png", "/companion.html", "/plan.html", "/services.html", "/live.html", "/live.js", "/pin.js", "/home-look.css", "/welcome.js", "/control.js", "/theme.css", "/ui.js",
                     "/desktop.js", "/desktop.css", "/sermon.html", "/sermon.js", "/sermon.css", "/sermon-audio.js", "/sermon-worker.js", "/lame.js",
                     "/slides.html", "/slides.js", "/slides-python.js", "/slides.css",
                     "/sound.html", "/sound.js", "/devices.html", "/devices.js", "/sound-display.html", "/guides.html", "/guides.js", "/guides.css", "/vendor/pdf.min.mjs", "/vendor/pdf.worker.min.mjs"):
            st, _, _ = http(page)
            check(f"GET {page} returns 200", st == 200, st)
        st, _, _ = http("/assets/crosspoint-white-mark-only.png")
        check("static asset served", st == 200, st)
        check("source files are not served (/server.py -> 404)", http("/server.py")[0] == 404)
        check("data files are not served statically (/announcements.json -> 404)",
              http("/announcements.json")[0] == 404)

        # 3. Bound to all interfaces, not just loopback.
        ip = lan_ip()
        if ip:
            check(f"reachable on non-loopback address {ip}:8080 (bound to 0.0.0.0)", port_open(ip))
        else:
            check("reachable on non-loopback address", True, "skipped: no non-loopback interface")

        # 4. API routes + writes go to the data dir, not the read-only server dir.
        st, _, b = http("/api/announcements")
        check("GET /api/announcements returns []", st == 200 and json.loads(b) == {"announcements": []}, b[:100])
        payload = json.dumps({"announcements": [
            {"id": "a1", "title": "Hello", "message": "Smoke test", "expires": "", "enabled": True}]}).encode()
        st, _, b = http("/api/announcements", "PUT", payload, {"Content-Type": "application/json"})
        check("PUT /api/announcements succeeds with read-only server dir", st == 200, f"{st} {b[:120]}")
        check("announcements.json written to data dir",
              os.path.exists(os.path.join(data_dir, "announcements.json")))
        check("announcements.json NOT written into server dir",
              not os.path.exists(os.path.join(server_dir, "announcements.json")))
        st, _, b = http("/api/announcements")
        check("announcement round-trips", st == 200 and json.loads(b)["announcements"][0]["id"] == "a1")

        # A synced folder: sections from subfolders, read-only, following changes.
        shelf = os.path.join(data_dir, "OneDrive Guides")
        full = lambda: json.loads(http("/api/guides")[2])
        others = {(g["tab"], g["section"], g["title"]): g for g in full()["guides"] if g["tab"] != "Guides"}
        check("each extra folder is its own tab", full()["tabs"] == ["Guides", "Training", "Projects", "Lost"]
              and set(others) == {("Training", "Audio", "Main Rack"), ("Projects", "General", "Lobby TVs")}, full())
        check("a missing extra folder is named and hides nothing", "The Lost folder can't be found" in full()["folderProblem"])
        twin = others[("Training", "Audio", "Main Rack")]
        check("the same file name in two folders stays two guides", http(f"/guides/{twin['id']}.pdf")[2] == b"%PDF-1.4 train")
        listing = lambda: (lambda all: dict(all, guides=[g for g in all["guides"] if g["tab"] == "Guides"]))(full())
        by_title = lambda: {g["title"]: g for g in listing()["guides"]}
        got = by_title()
        check("folder guides are listed by subfolder", {t: g["section"] for t, g in got.items()}
              == {"Main Rack": "Systems", "Read Me First": "General", "Keys Setup": "Stage Setup"}, got)
        rack = got["Main Rack"]
        check("a folder PDF is served", http(f"/guides/{rack['id']}.pdf")[2] == b"%PDF-1.4 rack")
        check("a link inside the folder can't lead out of it", "secret" not in got)
        send = lambda text, version: http(f"/api/guides/{rack['id']}.json", "PUT", text, {"X-Guide-Version": version})[0]
        send(b'["old"]', "stale")
        check("text for an older version is ignored", json.loads(http("/api/guides/text")[2])[rack["id"]] == [])
        send(b'["breaker 4"]', rack["version"]); send(b'["tampered"]', rack["version"])
        check("folder text is saved once", json.loads(http("/api/guides/text")[2])[rack["id"]] == ["breaker 4"])
        check("a folder guide can't be replaced from the page", http(f"/api/guides/{rack['id']}.pdf", "PUT", b"%PDF-x")[0] == 404)
        link = {"guides": [{"id": "abcdef999999", "title": "main rack", "section": "Systems", "url": "https://example.com/a"}]}
        saved = [g for g in json.loads(http("/api/guides", "PUT", json.dumps(link).encode())[2])["guides"] if g["tab"] == "Guides"]
        check("a folder PDF takes over a saved link", saved[0]["replaced"] is True and len(saved) == 4)
        with open(os.path.join(shelf, "Systems", "Main Rack.pdf"), "wb") as f:
            f.write(b"%PDF-1.4 rack, revised")
        os.unlink(os.path.join(shelf, "Read_Me First.pdf"))
        time.sleep(5.5)
        got = by_title()
        check("changes in the folder are followed", "Read Me First" not in got and got["Main Rack"]["read"] is False
              and http(f"/guides/{rack['id']}.pdf")[2] == b"%PDF-1.4 rack, revised")
        shutil.rmtree(shelf)
        time.sleep(5.5)
        gone = listing()
        check("a missing folder is explained", "can't be found" in gone["folderProblem"]
              and [g["replaced"] for g in gone["guides"]] == [False])
        http("/api/guides", "PUT", b'{"guides": []}')
        shutil.rmtree(training)
        time.sleep(5.5)

        gid, pdf = "abcdef012345", b"%PDF-1.4 smoke"
        entry = {"guides": [{"id": gid, "title": "Main Rack", "section": "Systems", "url": ""}]}
        st, _, b = http("/api/guides", "PUT", json.dumps(entry).encode())
        check("guide list is saved", st == 200 and json.loads(b)["guides"][0]["pdf"] is False, f"{st} {b[:120]}")
        check("guide PDF is saved", http(f"/api/guides/{gid}.pdf", "PUT", pdf)[0] == 200)
        st, h, b = http(f"/guides/{gid}.pdf")
        check("guide PDF is served", st == 200 and b == pdf, st)
        check("a file that isn't a PDF is refused", http(f"/api/guides/{gid}.pdf", "PUT", b"<html>")[0] == 400)
        check("guide text is saved", http(f"/api/guides/{gid}.json", "PUT", b'["no sound"]')[0] == 200
              and json.loads(http("/api/guides/text")[2]) == {gid: ["no sound"]})
        check("only PDFs come from the guides folder", http("/guides/index.json")[0] == 404
              and http(f"/guides/{gid}.json")[0] == 404 and http("/guides/../credentials.json")[0] == 404
              and http("/api/guides/..%2Fx.pdf", "PUT", pdf)[0] == 404)
        bad = {"guides": [dict(entry["guides"][0], url="javascript:alert(1)")]}
        check("a link must be a web address", http("/api/guides", "PUT", json.dumps(bad).encode())[0] == 400)
        http("/api/guides", "PUT", b'{"guides": []}')
        check("a removed guide is kept in the removed folder", http(f"/guides/{gid}.pdf")[0] == 404
              and len(os.listdir(os.path.join(data_dir, "guides", "removed"))) == 1)

        payload = json.dumps({"planId": "p1", "itemId": "i1", "tags": ["HH1", "Pad C"]}).encode()
        st, _, b = http("/api/plan-annotations", "PUT", payload, {"Content-Type": "application/json"})
        check("PUT /api/plan-annotations succeeds", st == 200, f"{st} {b[:120]}")
        check("plan_annotations.json written to data dir",
              os.path.exists(os.path.join(data_dir, "plan_annotations.json")))
        st, _, b = http("/api/plan-annotations?planId=p1")
        check("annotation round-trips", st == 200 and json.loads(b)["annotations"].get("i1") == ["HH1", "Pad C"])

        check("the mic list comes from Configuration, tidied", json.loads(b)["mics"]
              == [{"name": "HH1", "pack": ""}, {"name": "Guest 1", "pack": "OTE 1"}], b[:200])
        assign = lambda item, tags: http("/api/plan-annotations", "PUT", json.dumps({"planId": "p1", "itemId": item, "tags": tags}).encode(),
                                         {"Content-Type": "application/json"})[0]
        check("a listed mic can be assigned, an unknown one can't", assign("i1", ["Guest 1"]) == 200 and assign("i1", ["Nobody"]) == 400)
        check("a mic no longer listed stays where it was, and only there",
              assign("i2", ["Old Mic", "HH1"]) == 200 and assign("i1", ["Old Mic"]) == 400)

        # 5. Planning Center route fails cleanly (fake credentials / no network), never leaks them.
        st, _, b = http("/api/pco/plan")
        check("PCO route returns a JSON error, not a crash", st == 500 and b"error" in b, f"{st} {b[:100]}")
        check("PCO error body does not contain credentials", FAKE_PAT.encode() not in b and FAKE_ID.encode() not in b)

        # 6. Companion proxy.
        seen.clear()
        st, h, b = http("/companion/emulator/foo?x=1")
        check("proxy forwards GET /companion/emulator/foo?x=1 -> /emulator/foo?x=1",
              st == 200 and b == b"mock companion ok" and seen and seen[0][0] == "/emulator/foo?x=1", f"{st} {seen[:1]}")
        check("proxy sends Companion-custom-prefix: companion",
              seen and seen[0][1].get("companion-custom-prefix") == "companion")
        hl = {k.lower(): v for k, v in h.items()}
        check("proxy strips X-Frame-Options", "x-frame-options" not in hl)
        check("proxy strips only frame-ancestors from CSP",
              hl.get("content-security-policy") == "default-src 'self'", hl.get("content-security-policy"))
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/companion/redir")

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        try:
            urllib.request.build_opener(NoRedirect).open(req, timeout=10)
            loc = None
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
        check("proxy keeps root-relative redirects under /companion/", loc == "/companion/emulator/", loc)

        seen.clear()
        s = socket.create_connection(("127.0.0.1", PORT), timeout=5)
        s.sendall(b"GET /companion/socket.io/?EIO=4 HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\n"
                  b"Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                  b"Sec-WebSocket-Version: 13\r\n\r\n")
        resp = b""
        while b"\r\n\r\n" not in resp:
            resp += s.recv(4096)
        s.sendall(b"ping-through-proxy")
        echo = b""
        s.settimeout(5)
        try:
            while len(echo) < 18:
                echo += s.recv(4096)
        except OSError:
            pass
        s.close()
        check("WebSocket upgrade tunnels through proxy (101)", resp.startswith(b"HTTP/1.1 101"), resp[:60])
        check("WebSocket bytes pass both directions", echo == b"ping-through-proxy", echo)
        check("WebSocket path prefix stripped + prefix header sent",
              seen and seen[0][0] == "WS GET /socket.io/?EIO=4" and
              seen[0][1].get("companion-custom-prefix") == "companion", seen[:1])

        # The older Crestron panel runs a browser that stops at the first piece of
        # newer JavaScript, which leaves every button on the page dead.
        newer = re.compile(r"=>|\?\.[A-Za-z(\[]|\?\?|^\s*(?:const|let|async|class)\s|`", re.M)
        for page in ("index", "services", "plan", "live", "companion"):
            html = http("/%s.html" % page)[2].decode()
            code = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
            code += [http("/" + src)[2].decode() for src in re.findall(r'<script src="([^"?]+)', html)]
            found = newer.search(re.sub(r"/\*.*?\*/", "", "\n".join(code), flags=re.S))
            check(page + " runs on the older touchscreen browser", not found, found and found.group())

        st, _, b = http("/api/welcome")
        check("welcome screen is off unless set", st == 200 and json.loads(b) == {"minutes": 0, "title": "Welcome to Crosspoint"}, b)

        # 6b. Live program picture.
        def live_reason():
            return json.loads(http("/api/live/status")[2])["reason"]

        def link(headers):
            """A Mac connecting its devices; .lines gets what the server says back."""
            c = socket.create_connection(("127.0.0.1", PORT), timeout=5)
            c.sendall(("POST /api/devices/link HTTP/1.1\r\nHost: x\r\n"
                       + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n").encode())
            return c

        def ingest(token):
            return link({"X-AVControl-Token": token, "X-AVControl-Name": "Lighting%20Mac"})

        def say(c, **words):
            c.sendall(msg(b"J", json.dumps(words).encode()))

        def msg(kind, body):
            return struct.pack(">cI", kind, len(body)) + body

        check("live: offline before the app connects", live_reason() == "offline")
        c = ingest("wrong")
        check("live: wrong token refused", b" 403 " in c.recv(200))
        c.close()
        c = ingest(LIVE_TOKEN)
        say(c, program="no-device", reaper="none")
        time.sleep(0.3)
        check("live: reports why there is no picture", live_reason() == "no-device")
        check("live: no frame -> 503", http("/api/live/frame")[0] == 503)
        jpeg = b"\xff\xd8" + b"x" * 50000 + b"\xff\xd9"
        got = []
        t = threading.Thread(target=lambda: got.append(http("/api/live/frame")))
        t.start()
        time.sleep(0.3)
        c.sendall(msg(b"F", jpeg))
        t.join(5)
        check("live: a waiting panel gets the next frame intact",
              bool(got) and got[0][0] == 200 and got[0][2] == jpeg)
        check("live: status is live", live_reason() == "live")
        time.sleep(2.3)
        check("live: a frozen feed is not reported as live", live_reason() == "no-video")
        check("live: a stale frame is never served", http("/api/live/frame")[0] == 503)
        c.close()
        time.sleep(0.3)
        check("live: offline after the app disconnects", live_reason() == "offline")

        # 6b. The Server card. On a Mac nothing can be restarted from the page: Control Server updates itself.
        st, _, b = http("/api/server")
        card = json.loads(b)
        check("server card: version, address and Companion", st == 200 and card["version"] and card["address"] and "up" in card["companion"], card)
        check("server card: nothing to restart without the Linux helper", card["helper"] is False and
              http("/api/server/do", "POST", b'{"do": "restart auditorium"}', {"X-AVControl": "1"})[0] in (400, 401))
        check("server card: another website can't ask", http("/api/server/do", "POST", b'{"do": "update"}', {})[0] == 403)

        # 6c. Another Mac holding devices: let in once, then both ways on one connection.
        ours = {"X-AVControl": "1"}
        post = lambda path, body=b"{}", headers=ours: http(path, "POST", body, headers)
        me = json.dumps({"id": "booth-imac-0001", "name": "Booth iMac"}).encode()
        check("devices: another website can't let itself in", post("/api/devices/pair", me, {})[0] == 403)
        st, _, b = post("/api/devices/pair", me)
        key = json.loads(b)["key"]
        with open(os.path.join(data_dir, "devices.json")) as f:
            check("devices: a Mac is let in, and its key isn't kept", st == 200 and key not in f.read())
        mine = {"X-AVControl-Device": "booth-imac-0001", "X-AVControl-Key": key}
        c = link({**mine, "X-AVControl-Key": "wrong"})
        check("devices: a wrong key is refused", b" 403 " in c.recv(200))
        c.close()
        post("/api/spl/schedule", b'{"enabled": false}')
        post("/api/spl/stop")
        now = lambda: json.loads(http("/api/spl")[2])
        check("sound: no meter means no number", now()["decibels"] is None and now()["status"] == "disconnected")
        c = link(mine)
        down = c.makefile("rb")
        while down.readline().strip():
            pass
        meter = {"status": "live", "db": 84.26, "weighting": "C", "speed": "SLOW"}
        say(c, app="Control 1.7.0", program="no-device", reaper="open", meter=meter, beat=True)
        check("devices: the server answers on the same connection", down.readline() == b"\n")
        got = now()
        check("sound: the reading comes from the other Mac",
              (got["decibels"], got["unit"], got["source"]) == (84.3, "dBC", "Booth iMac"), got)
        st, _, b = post("/api/spl/start")
        time.sleep(0.6)
        check("sound: recording starts and saves readings", now()["recorder"]["active"]["count"] == 1, b)
        post("/api/spl/stop")
        past = json.loads(http("/api/spl/history")[2])["recordings"]
        check("sound: the recording is in the history", len(past) == 1 and past[0]["max"] == 84.3 and past[0]["end"], past)
        st, h, b = http("/api/spl/csv?id=" + past[0]["id"])
        check("sound: CSV downloads", st == 200 and b"84.3" in b and ".csv" in h.get("Content-Disposition", ""))
        copy = os.path.join(work, "copy.sqlite")
        whole = sqlite3.connect(os.path.join(data_dir, "sound.sqlite"))
        whole.execute("VACUUM INTO ?", (copy,))
        whole.close()
        with open(copy, "rb") as f:
            check("sound: bringing in old recordings needs a real file, and never doubles them",
                  json.loads(http("/api/spl/import", "PUT", f.read(), mine)[2]) == {"added": 0}
                  and http("/api/spl/import", "PUT", b"junk" * 500, mine)[0] == 400)
        check("sound: ProPresenter's old address works", b"Sound level display" in http("/display")[2])

        got = []
        t = threading.Thread(target=lambda: got.append(post("/api/reaper/restart", b"")))
        t.start()
        order = json.loads(down.readline())
        say(c, answer=order["id"], status=200, message="REAPER was restarted.")
        t.join(5)
        check("devices: REAPER restarts on the Mac that has it",
              order["do"] == "restart-reaper" and got and got[0][0] == 200, got)

        c.sendall(msg(b"F", jpeg))
        time.sleep(0.2)
        other = ingest(LIVE_TOKEN)
        say(other, program="no-device", reaper="none", meter={"status": "disconnected"})
        time.sleep(0.2)
        macs = {d["name"]: d for d in json.loads(http("/api/devices")[2])["devices"]}
        check("devices: both Macs are listed", set(macs) == {"Lighting Mac", "Booth iMac"}
              and macs["Booth iMac"]["sending"] == {"meter": True, "program": True}
              and macs["Lighting Mac"]["sending"] == {"meter": False, "program": False}, macs)
        check("live: the picture can come from the other Mac", live_reason() == "live")
        post("/api/devices/forget", b'{"id": "booth-imac-0001"}')
        time.sleep(0.4)
        check("devices: a removed Mac is cut off", down.read() == b"" and now()["decibels"] is None
              and [d["name"] for d in json.loads(http("/api/devices")[2])["devices"]] == ["Lighting Mac"])
        again = link(mine)
        check("devices: and can't come back by itself", b" 403 " in again.recv(200))
        for s in (again, other, c):
            s.close()

        # 6d. A plain cross-site style request must not restart REAPER.
        check("reaper: restart refused without the app's header",
              http("/api/reaper/restart", "POST", b"")[0] == 403)

        # 7. Clean output, no bytecode written into the read-only bundle.
        check("no __pycache__ created in server dir",
              not any("__pycache__" in d for _, ds, _ in os.walk(server_dir) for d in ds))

        # 8. Graceful stop + immediate restart on the same port.
        t0 = time.time()
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
            check("SIGTERM stops the server within 5s", True)
        except subprocess.TimeoutExpired:
            check("SIGTERM stops the server within 5s", False)
            proc.kill()
        out = proc.stdout.read()
        check("port released after stop", not port_open())
        check("output never contains credentials", FAKE_PAT not in out and FAKE_ID not in out)
        check("live requests stay out of the log", "/api/live/" not in out)
        check("startup banner shows version", "AVControl smoke-test" in out, out[:200])
        check("output is line-flushed (banner visible after stop)", "AV controller running at" in out)

        env.update({"AVCONTROL_PIN": "2468", "AVCONTROL_WELCOME_MINUTES": "30", "AVCONTROL_WELCOME_TITLE": "Hello"})
        proc = launch(args.python, server_py, env)
        check("restart immediately rebinds 8080 (no TIME_WAIT failure)", wait_port(proc))

        check("the Kids Room is not part of this server", [http(p)[0] for p in
              ("/kids.html", "/kids.js", "/kids.css", "/kids-setup.html", "/kids-setup.js", "/setup", "/api/room", "/api/room/setup")] == [404] * 8
              and http("/api/room/normal", "POST", b"{}", {"X-AVControl": "1"})[0] == 405 and b"kids" not in http("/")[2].lower())
        check("welcome screen uses the settings", json.loads(http("/api/welcome")[2]) == {"minutes": 30, "title": "Hello"})

        # 8b. With a PIN set (this server was restarted with one).
        def try_pin(value):
            return http("/api/pin", "POST", json.dumps({"pin": value}).encode())

        press = "/companion/api/location/1/2/4/press"      # a camera angle
        power = ["/companion/api/location/1/0/%d/press" % n for n in (1, 2, 3, 4, 5, 7, 8)]
        whole_off = "/companion/api/location/1/0/8/press"
        seen.clear()
        check("pin: viewing stays open", http("/live.html")[0] == 200 and http("/api/announcements")[0] == 200)
        codes = [http(p, "POST", b"")[0] for p in (*power, "/companion/api/location/01/0/%38/press",
                 "/companion/api/location/1/0/8/down", "/companion/api/location/1/0/4/down", "/companion/press/bank/1/8", "/companion/api/location/1/2/4/press/../../../0/8/press")]
        check("pin: every power button and the rest of Companion are refused without it", codes == [401] * 12 and http("/companion/")[0] == 401, codes)
        check("pin: another website can't press buttons", http(press, "POST", b"", {"Origin": "http://elsewhere.example"})[0] == 401)
        check("pin: a made-up unlock cookie is refused",
              http("/companion/", headers={"Cookie": "avcontrol_unlock=9999999999.abc"})[0] == 401)
        check("pin: nothing reached Companion while locked", not seen, seen)
        check("pin: ordinary buttons don't need it", http(press, "POST", b"")[0] != 401 and len(seen) == 1
              and http(press, "POST", b"", {"Origin": "http://127.0.0.1:8080"})[0] != 401, seen)
        check("pin: recording doesn't need it", all(http("/api/spl/" + p, "POST", b"", {"X-AVControl": "1"})[0] == 200 for p in ("start", "stop")))
        check("pin: wrong PIN refused", try_pin("0000")[0] == 403)
        st, h, _ = try_pin("2468")
        cookie = h.get("Set-Cookie", "")
        check("pin: right PIN unlocks", st == 200 and "HttpOnly" in cookie)
        # Playbook guides: PIN to change, two people can't overwrite each other, deleting keeps a copy.
        book, one = "/api/playbook/smoke-test-guide", lambda title: json.dumps({"id": "smoke-test-guide", "title": title, "blocks": []}).encode()
        key = {"Cookie": cookie.split(";")[0]}
        check("playbook: saving needs the PIN", http(book, "PUT", one("A"))[0] == 401 and http(book, "DELETE")[0] == 401)
        st, made = http(book, "PUT", one("A"), key)[::2]
        rev = json.loads(made).get("rev", "")
        check("playbook: saves and lists a guide", st == 200 and [g["title"] for g in json.loads(http("/api/playbook")[2])["guides"]] == ["A"]
              and http(book)[2] == one("A") and http("/playbook/smoke-test-guide.json")[0] == 404)
        check("playbook: an older version can't overwrite a newer one", http(book, "PUT", one("B"), {**key, "X-Playbook-Rev": rev})[0] == 200
              and http(book, "PUT", one("C"), {**key, "X-Playbook-Rev": rev})[0] == 409 and json.loads(http(book)[2])["title"] == "B")
        check("playbook: bad guides are refused", http(book, "PUT", b"[]", key)[0] == 400 and http("/api/playbook/../server.py", "PUT", one("A"), key)[0] != 200)
        check("playbook: deletes", http(book, "DELETE", None, key)[0] == 200 and http(book)[0] == 404)
        locked = lambda headers: http("/api/guides", "PUT", b"{}", headers)[0] == 401
        ours = cookie.split(";")[0]
        odd = ['j={"x":1}; ', "p=a b; ", "alone; ", "a@b=1; ", "avcontrol_unlock=1.old; "]
        check("pin: another program's cookies don't lock us out", not any(locked({"Cookie": o + ours}) for o in odd))
        check("pin: works without cookies", not locked({"X-AVControl-Unlock": json.loads(_)["unlock"]})
              and locked({"X-AVControl-Unlock": "9999999999." + "0" * 64}))
        check("pin: unlocked device reaches Companion",
              http("/companion/", headers={"Cookie": cookie.split(";")[0]})[0] == 200)
        unlocked = {"Cookie": cookie.split(";")[0]}
        codes = [http(p, "POST", b"", unlocked)[0] for p in
                 (*power, "/companion/api/location/01/0/%38/press")]
        check("pin: every power button needs the PIN again on an unlocked device", codes == [401] * 8, codes)
        once = json.loads(try_pin("2468")[2])["pass"]
        check("letting in a Mac and importing recordings need the PIN", all(http(p, "POST", b'{"id":"booth-imac-0001"}', {"X-AVControl": "1"})[0] == 401
              for p in ("/api/devices/pair", "/api/devices/forget"))
              and http("/api/spl/import", "PUT", b"x")[0] == 401)
        check("changing guides needs the PIN", http("/api/guides", "PUT", b'{"guides": []}')[0] == 401)
        withpass = dict(unlocked, **{"X-AVControl-Pass": once})
        first, second = (http(whole_off, "POST", b"", withpass)[0] for _ in range(2))
        check("pin: each PIN entry works for one power command only", first != 401 and second == 401, (first, second))
        codes = [try_pin("1111")[0] for _ in range(6)]
        check("pin: guessing is locked out after 5 tries", codes == [403] * 5 + [429], codes)
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)
        proc.stdout.read()
        proc = None

        # 9. Port already taken -> server must fail loudly (the Swift app relies on this).
        blocker = socket.socket()
        blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        blocker.bind(("0.0.0.0", PORT))
        blocker.listen(1)
        p1 = launch(args.python, server_py, env)
        try:
            out1, _ = p1.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            p1.kill()
            out1 = ""
        blocker.close()
        check("exits non-zero with 'Address already in use' when 8080 is taken",
              p1.returncode not in (0, None) and "Address already in use" in out1, out1[-160:])
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        up.shutdown()
        for root, dirs, files in os.walk(work):
            for name in dirs + files:
                try:
                    os.chmod(os.path.join(root, name), 0o700)
                except OSError:
                    pass
        shutil.rmtree(work, ignore_errors=True)

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
