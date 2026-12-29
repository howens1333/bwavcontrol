#!/usr/bin/env python3
"""Kids Room server, run as the Mac app runs it, against a stand-in mixer and Companion.

    python3 macos/tests/test_kids_room.py          (port 8080 must be free)
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import xair          # noqa: E402
import xair_sim      # noqa: E402
import paradigm      # noqa: E402
import paradigm_sim  # noqa: E402

failed = total = 0
pressed = []


def check(name, ok, detail=""):
    global failed, total
    total += 1
    failed += not ok
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  [%s]" % (detail,)))


class Companion(BaseHTTPRequestHandler):
    def do_POST(self):
        pressed.append(self.path)
        self.send_response(204 if "/9/9/" in self.path else 200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


def call(method, path, body=None, **headers):
    h = {"X-AVControl": "1", "Content-Type": "application/json"}
    h.update({k.replace("_", "-"): v for k, v in headers.items()})
    data = None if method == "GET" else json.dumps(body or {}).encode()
    req = urllib.request.Request("http://127.0.0.1:8080" + path, data=data, method=method,
                                 headers={k: v for k, v in h.items() if v})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


def until(test, seconds=6):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.05)
    return bool(test())


def main():
    companion = ThreadingHTTPServer(("127.0.0.1", 18001), Companion)
    threading.Thread(target=companion.serve_forever, daemon=True).start()
    # A second loopback address stands in for the mixer, on its real port.
    sim = xair_sim.FakeMixer(xair.PORT, "127.0.0.1")
    data = tempfile.mkdtemp()
    env = {"PATH": "/usr/bin:/bin", "HOME": data, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "AVCONTROL_ROOM": "kids", "AVCONTROL_DATA_DIR": data, "AVCONTROL_PIN": "2468",
           "COMPANION_HOST": "127.0.0.1", "COMPANION_PORT": "18001"}

    def launch():
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], env=env, cwd=data,
                             stdout=open(os.path.join(data, "log"), "a"), stderr=subprocess.STDOUT)

        def up():
            try:
                return call("GET", "/api/room")[0] == 200
            except OSError:
                return False
        check("starts without Planning Center", until(up, 15), open(os.path.join(data, "log")).read()[-300:])
        return p

    def unlock():
        return call("POST", "/api/room/unlock", X_AVControl_Pass=call("POST", "/api/pin", {"pin": "2468"})[1]["pass"])[1]["token"]

    proc = launch()
    try:
        room = lambda: call("GET", "/api/room")[1]
        db = lambda ch="01": xair.to_db(sim.values["/ch/%s/mix/fader" % ch])
        check("a new install says it isn't set up", room()["mixer"] == "unset" and not room()["tv"])
        time.sleep(1)
        check("nothing is sent to a mixer nobody chose", sim.received == [])
        check("the touchscreen page opens", b"kids.js" in call("GET", "/")[1])
        for path in ("/room.py", "/server.py", "/kids_room.json", "/plan.html", "/api/pco/plan", "/companion/", "/assets/../room.py", "/.git/config"):
            check("not served here: " + path, call("GET", path)[0] == 404)

        check("settings need the PIN", call("GET", "/api/room/setup")[0] == 401)
        check("settings can't be saved without it", call("PUT", "/api/room/setup", {})[0] == 401)
        check("admin needs the PIN", call("POST", "/api/room/admin/fader", {"id": "1", "db": 0})[0] == 401)
        check("a wrong PIN gives nothing", call("POST", "/api/pin", {"pin": "1111"})[0] == 403)
        check("a made-up pass is refused", call("POST", "/api/room/unlock", X_AVControl_Pass="x")[0] == 401)
        check("other websites can't press anything", call("POST", "/api/room/normal", X_AVControl="")[0] == 403)
        once = call("POST", "/api/pin", {"pin": "2468"})[1]["pass"]
        admin = call("POST", "/api/room/unlock", X_AVControl_Pass=once)[1]["token"]
        check("a pass works once", call("POST", "/api/room/unlock", X_AVControl_Pass=once)[0] == 401)

        setup = call("GET", "/api/room/setup", X_AVControl_Admin=admin)[1]["settings"]
        save = lambda s: call("PUT", "/api/room/setup", s, X_AVControl_Admin=admin)
        for what, change in {"address": {"mixer": "a b;c"}, "button": {"buttons": {"tvOn": "first one"}}, "time": {"soundAt": "25:00"}}.items():
            check("a bad %s is explained" % what, save(dict(setup, **change))[0] == 400)
        upside = json.loads(json.dumps(setup))
        upside["inputs"]["1"]["lo"] = 5
        check("limits the wrong way round are explained", "Quietest" in save(upside)[1]["message"])
        check("the Help page starts with the built-in problems", len(room()["help"]) == 5 and room()["help"][0]["title"] == "No sound from the mic")
        for what, topics, words in (("too many steps", [{"title": "A", "steps": ["x"] * 6}], "1 to 5 steps"), ("no steps", [{"title": "A", "steps": [" "]}], "1 to 5 steps"),
                                    ("no name", [{"title": "", "steps": ["x"]}], "needs a name"), ("too many problems", [{"title": "A", "steps": ["x"]}] * 7, "1 to 6 problems"),
                                    ("a step that is too long", [{"title": "A", "steps": ["x" * 101]}], "too long"), ("an empty page", [], "1 to 6 problems")):
            reply = save(dict(setup, help=topics))
            check("Help page: %s is explained" % what, reply[0] == 400 and words in reply[1]["message"], reply)
        check("the logo's time comes from Room Settings", save(dict(setup, logoAfter=20))[0] == 200 and room()["logoAfter"] == 20 and call("GET", "/api/welcome")[1]["minutes"] == 20)
        check("an odd time is refused", [save(dict(setup, logoAfter=n))[0] for n in (3, "5", True, -1)] == [400] * 4)
        check("Help page: something unreadable is refused", [save(dict(setup, help=h))[0] for h in ("x", ["x"], [{"title": "A", "steps": 5}])] == [400] * 3)
        setup["help"] = [{"title": "  Projector <b>off</b> ", "steps": ["Press  power.", ""]}, {"title": "", "steps": [""]}]
        setup["mixer"] = "127.0.0.1"
        setup["contact"] = "Test Person"
        check("settings save", save(setup)[0] == 200)
        check("the mixer connects", until(lambda: room()["mixer"] == "ok"))
        until(lambda: all(i["level"] is not None for i in room()["inputs"]))
        check("connecting changes nothing on the mixer", sim.received == [], sim.received[:3])
        first = room()["inputs"][0]
        check("it shows the mixer's own level", abs(first["level"] - 22 / 30 * 100) < 1 and first["muted"] is False, first)
        check("no made-up normal", room()["normal"] is False and first["normal"] is None)
        call("POST", "/api/room/normal")
        time.sleep(0.3)
        check("Back to normal does nothing before one is saved", sim.received == [])

        call("POST", "/api/room/level", {"id": "1", "level": 100})
        check("full volume stops at the limit", until(lambda: abs(db()) < 0.1), db())
        moves = [v for a, v in sim.received if a == "/ch/01/mix/fader"]
        check("it glides there", len(moves) > 4 and max(b - a for a, b in zip(moves, moves[1:])) < 0.04, moves)
        for bad in (101, -1, "50", None, True):
            check("level %r is refused" % (bad,), call("POST", "/api/room/level", {"id": "1", "level": bad})[0] == 400)
        for key in ("2", "main", "99", None):
            check("volunteers can't reach input %s" % key, call("POST", "/api/room/level", {"id": key, "level": 50})[0] == 400)
        call("POST", "/api/room/mute", {"id": "5-6", "muted": True})
        check("mute covers both sides of Playlister", until(lambda: sim.values["/ch/05/mix/on"] == sim.values["/ch/06/mix/on"] == 0))
        check("and the page shows it", until(lambda: room()["inputs"][1]["muted"] is True))

        do = lambda action, **body: call("POST", "/api/room/admin/" + action, body, X_AVControl_Admin=admin)
        call("POST", "/api/room/mute", {"id": "1", "muted": True})
        until(lambda: room()["inputs"][0]["muted"])
        do("fader", id="1", db=9)
        check("admin can pass the limit", until(lambda: abs(db() - 9) < 0.1), db())
        until(lambda: call("GET", "/api/room/admin", X_AVControl_Admin=admin)[1]["strips"][0]["db"] > 8)
        sim.received.clear()
        call("POST", "/api/room/mute", {"id": "1", "muted": False})
        until(lambda: sim.values["/ch/01/mix/on"] == 1)
        check("unmuting never starts louder than the limit", db() <= 0.05 and sim.received[0][0].endswith("fader"), sim.received)

        do("fader", id="1", db=-12)
        do("eq", id="1", band=2, db=6)
        do("lowcut", id="1", on=False)
        do("mute", id="5-6", muted=False)
        until(lambda: abs(db() + 12) < 0.1 and sim.values["/ch/01/eq/3/g"] > 0.6 and sim.values["/ch/06/mix/on"] == 1)
        check("EQ is right on the mixer", abs(sim.values["/ch/01/eq/3/g"] * 30 - 15 - 6) < 0.01)
        time.sleep(2)
        check("saving a normal works", do("save")[0] == 200 and room()["normal"] is True)
        saved = dict(sim.values)
        for path in ("/ch/01/mix/fader", "/ch/05/mix/fader", "/ch/06/mix/fader", "/lr/mix/fader"):
            sim.values[path] = 0.9
        sim.values.update({"/ch/01/mix/on": 0, "/lr/mix/on": 0, "/ch/01/eq/3/g": 0.1, "/ch/01/preamp/hpon": 1})
        time.sleep(2)
        sim.lose = 3                    # and on a network that loses every third message
        call("POST", "/api/room/normal")
        same = lambda: all(abs(sim.values[k] - v) < 0.003 for k, v in saved.items())
        check("Back to normal puts everything back, even with messages lost", until(same, 10), {k: (v, sim.values[k]) for k, v in saved.items() if abs(sim.values[k] - v) >= 0.003})

        sim.lose = 0
        limits = call("GET", "/api/room/setup", X_AVControl_Admin=admin)[1]["settings"]["inputs"]["1"]
        do("limits", id="1", lo=-20, hi=-10)
        call("POST", "/api/room/level", {"id": "1", "level": 100})
        check("a new limit counts right away", until(lambda: abs(db() + 10) < 0.1), db())
        check("bad limits are refused", do("limits", id="1", lo=0, hi=-10)[0] == 400, limits)

        # ---- TV and Apple TV ----
        check("a button that isn't made yet says so", call("POST", "/api/room/key", {"key": "ok"})[0] == 409)
        check("nothing was pressed", pressed == [])
        setup = call("GET", "/api/room/setup", X_AVControl_Admin=admin)[1]["settings"]
        setup["buttons"].update(tvOn="1/0/1", tvOff="1/0/2", wake="1/0/3", playlister="1/0/4", ok="1/1/5", up="9/9/9")
        save(setup)
        check("OK presses its button", call("POST", "/api/room/key", {"key": "ok"})[0] == 200 and pressed[-1] == "/api/location/1/1/5/press")
        check("an empty Companion button says so", call("POST", "/api/room/key", {"key": "up"})[0] == 409)
        check("only this room's buttons can be pressed", call("POST", "/api/room/key", {"key": "tvOn"})[0] == 400)
        pressed.clear()
        call("POST", "/api/room/tv", {"on": True})
        check("TV on, then the Apple TV, then Playlister", until(lambda: len(pressed) == 3, 10) and
              [p.split("/")[-2] for p in pressed] == ["1", "3", "4"], pressed)
        pressed.clear()
        call("POST", "/api/room/tv", {"on": True})
        call("POST", "/api/room/tv", {"on": False})
        time.sleep(8)
        check("turning it off again cancels the rest", [p.split("/")[-2] for p in pressed] == ["1", "2"], pressed)

        # ---- when things go wrong ----
        sim.answering = False
        check("a dead mixer is reported", until(lambda: room()["mixer"] == "down", 8))
        check("its last level isn't shown as current", room()["inputs"][0]["level"] is None)
        check("changes are refused, not queued", call("POST", "/api/room/level", {"id": "1", "level": 0})[0] == 503)
        check("the TV still works", call("POST", "/api/room/key", {"key": "ok"})[0] == 200)
        sim.received.clear()
        sim.answering = True
        check("it reconnects by itself", until(lambda: room()["mixer"] == "ok"))
        time.sleep(1)
        check("reconnecting changes nothing", sim.received == [], sim.received[:3])

        check("restart is asked for", do("restart")[0] == 200)
        check("the server exits for the app to start again", proc.wait(timeout=5) == 75)
        proc = launch()
        until(lambda: room()["mixer"] == "ok")
        check("an edited Help page survives a restart", room()["help"] == [{"title": "Projector <b>off</b>", "steps": ["Press power."]}], room()["help"])
        check("settings survive a restart", room()["contact"] == "Test Person" and room()["normal"] is True)
        check("old admin sessions don't", call("GET", "/api/room/admin", X_AVControl_Admin=admin)[0] == 401)
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)

        with open(os.path.join(data, "kids_room.json"), "w") as f:
            f.write("{broken")
        proc = launch()
        check("a damaged settings file is kept aside, not lost", os.path.exists(os.path.join(data, "kids_room.json.unreadable")))
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)

        env["AVCONTROL_PIN"] = ""
        proc = launch()
        check("with no PIN, admin stays locked and says why",
              call("POST", "/api/room/unlock")[0] == 403 and "PIN" in call("POST", "/api/room/unlock")[1]["message"])

        # ---- in this process: the schedule and demo mode ----
        os.environ.update(AVCONTROL_ROOM="kids", AVCONTROL_DATA_DIR=data)
        import room as r
        ran = []
        r.back_to_normal, r.tv = (lambda: ran.append("sound") or len(ran) > 1), (lambda on: ran.append(on) or "ok")
        for clock in ("02:59", "03:00", "03:01", "03:02", "03:11", "20:59", "21:05", "21:06"):
            r.nightly(datetime(2026, 12, 27, int(clock[:2]), int(clock[3:])))
        check("nightly jobs run once, and retry if they fail", ran == ["sound", "sound", False], ran)
        r.nightly(datetime(2026, 12, 28, 9, 0))
        check("a missed job waits for the next night", ran == ["sound", "sound", False], ran)

        # ---- lights, against a pretend Paradigm that answers as the real one was recorded doing ----
        check("numbers as keys are readable", paradigm.read_json('{"presets":{0:"Altered",12:"Activated"},"walls":{}}') == {"presets": {"0": "Altered", "12": "Activated"}, "walls": {}})
        fake = paradigm_sim.FakeParadigm()
        lights = paradigm.Lights()
        lights.connect("127.0.0.1", fake.port)
        check("lights: it finds the presets", until(lambda: lights.online) and [p["name"] for p in lights.presets] == ["Preset 1", "Preset 2", "Preset 3", "Preset 4"])
        check("lights: Altered counts as on", lights.is_on(0) and not lights.is_on(1))
        check("lights: a preset turns on", lights.activate(1) == "ok" and fake.on == 1 and lights.is_on(1) and not lights.is_on(0))
        fake.on = 2
        check("lights: the wall panel shows up here", until(lambda: lights.is_on(2) and not lights.is_on(1)))
        fake.ignore = True
        check("lights: a preset that doesn't come on is reported", lights.activate(3) == "refused")
        check("lights: only preset_activate is ever sent", fake.asked and all(re.fullmatch(r"/do/preset_activate\?id=\d&on=1", a) for a in fake.asked), fake.asked)
        port = fake.port
        fake.close()
        check("lights: losing it is noticed", until(lambda: lights.online is False, 15) and lights.activate(0) == "down")
        fake = paradigm_sim.FakeParadigm(port)
        check("lights: it reconnects by itself", until(lambda: lights.online))
        fake.close()

        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)
        env["AVCONTROL_PIN"] = "2468"
        proc = launch()
        room = lambda: call("GET", "/api/room")[1]
        check("lights: hidden until they are set up", room()["lights"] is None and call("POST", "/api/room/lights", {"id": 0})[0] == 400)
        code = call("POST", "/api/pin", {"pin": "2468"})[1]["pass"]
        token = call("POST", "/api/room/unlock", X_AVControl_Pass=code)[1]["token"]
        put = lambda s: call("PUT", "/api/room/setup", s, X_AVControl_Admin=token)
        setup = call("GET", "/api/room/setup", X_AVControl_Admin=token)[1]["settings"]
        setup["mixer"] = "demo"
        put(setup)
        check("lights: the first presets show before anyone chooses", until(lambda: len((room()["lights"] or {}).get("presets", [])) == 4), room()["lights"])
        one = {"id": 1, "name": "Dim", "show": True, "ask": True}
        for what, presets in (("no name", [dict(one, name=" ")]), ("five shown", [dict(one, id=i) for i in range(5)]), ("the same one twice", [one, one]), ("an odd id", [dict(one, id="1")])):
            check("lights: refused: " + what, put(dict(setup, lights={"address": "", "presets": presets}))[0] == 400)
        check("lights: a bad address is refused", put(dict(setup, lights={"address": "a/b", "presets": []}))[0] == 400)
        put(dict(setup, lights={"address": "", "presets": [one, {"id": 2, "name": "Off", "show": False, "ask": False}]}))
        check("lights: only the chosen ones show", [p["name"] for p in room()["lights"]["presets"]] == ["Dim"], room()["lights"])
        check("lights: a hidden preset can't be pressed", call("POST", "/api/room/lights", {"id": 2})[0] == 400 and call("POST", "/api/room/lights", {"id": True})[0] == 400)
        until(lambda: room()["lights"]["state"] == "ok")
        reply = call("POST", "/api/room/lights", {"id": 1})
        check("lights: volunteers need no PIN", reply[0] == 200 and reply[1]["lights"]["presets"][0]["on"], reply)

        for page in ("kids", "kids-setup"):
            code = open(os.path.join(ROOT, page + ".js"), encoding="utf-8").read()
            found = re.search(r"=>|\?\.[A-Za-z(\[]|\?\?|^\s*(?:const|let|async|class)\s|`", re.sub(r"/\*.*?\*/", "", code, flags=re.S), re.M)
            check(page + ".js runs on the older touchscreen browser", not found, found and found.group())
        css = open(os.path.join(ROOT, "kids.css"), encoding="utf-8").read()
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        found = re.search(r"display:grid|[;{]gap:|var\(|inset:|clamp\(", css)
        check("kids.css too", not found, found and found.group())
    finally:
        if proc.poll() is None:
            proc.kill()
    print("\n%d/%d checks passed" % (total - failed, total))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
