#!/usr/bin/env python3
"""Calls for help, with both rooms' real servers running and talking to each other.

    python3 macos/tests/test_kids_calls.py          (ports 8080 and 18081 must be free)

It plays several screens, so a Mac first needs: sudo ifconfig lo0 alias 127.0.0.2 (and .3, .4, .5, .9)
"""
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KIDS = """import sys; sys.path.insert(0, %r)
import server, room
from http.server import ThreadingHTTPServer
httpd = ThreadingHTTPServer(("127.0.0.1", 18081), server.KidsHandler)
room.start(); httpd.serve_forever()""" % ROOT
failed = total = 0


def check(name, ok, detail=""):
    global failed, total
    total += 1
    failed += not ok
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  [%s]" % (detail,)))


def call(port, method, path, body=None, source="127.0.0.1", **headers):
    h = {"X-AVControl": "1", "Content-Type": "application/json"}
    h.update({k.replace("_", "-"): v for k, v in headers.items()})
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=(source, 0))
    try:
        connection.request(method, path, None if method == "GET" else json.dumps(body or {}), {k: v for k, v in h.items() if v})
        reply = connection.getresponse()
        raw = reply.read()
        try:
            return reply.status, json.loads(raw)
        except ValueError:
            return reply.status, raw
    finally:
        connection.close()


def until(test, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.1)
    return bool(test())


def run(args, folder, **env):
    env = dict(os.environ, AVCONTROL_DATA_DIR=folder, AVCONTROL_PIN="2468", PCO_CLIENT_ID="x", PCO_PAT="x", PYTHONDONTWRITEBYTECODE="1", **env)
    return subprocess.Popen([sys.executable] + args, cwd=ROOT, env=env, stdout=open(os.path.join(folder, "log"), "a"), stderr=subprocess.STDOUT)


def answers(port, path):
    try:
        return call(port, "GET", path)[0] == 200
    except OSError:
        return False


def main():
    hall, kids = tempfile.mkdtemp(), tempfile.mkdtemp()
    with open(os.path.join(kids, "kids_room.json"), "w") as f:
        f.write('{"mixer": "demo"}')
    up = lambda: run(["-c", KIDS], kids, AVCONTROL_ROOM="kids")
    down = lambda: run(["server.py"], hall)
    room_server, hall_server = up(), down()
    booth, stage, mac = "127.0.0.2", "127.0.0.3", "11111111-2222-3333-4444-555555555555"
    room = lambda: call(18081, "GET", "/api/room")[1]["call"]
    screen = lambda source: call(8080, "GET", "/api/calls", source=source)[1]
    app = lambda: call(8080, "GET", "/api/calls?app=%s&name=Booth%%20Mac" % mac)[1]
    ask = lambda reason="mic": call(18081, "POST", "/api/room/call", {"reason": reason})
    listing = lambda: call(8080, "GET", "/api/calls/screens")[1]
    row = lambda key: next((s for s in listing()["screens"] if s["id"] == key), None)
    try:
        check("both servers start", until(lambda: answers(18081, "/api/room") and answers(8080, "/api/calls/screens"), 15))
        check("nothing about calls until it is set up", room()["can"] == "off" and room()["state"] == "" and ask()[0] == 503)

        # ---- choosing screens
        check("a new screen gets nothing", screen(booth) == {"on": False, "every": 5, "call": None, "told": None, "version": "dev", "touch": False, "refresh": False}, screen(booth))
        screen(stage), app()
        check("screens are listed, all off", {s["id"] for s in listing()["screens"]} == {"at-" + booth, "at-" + stage, "app-" + mac} and not any(s["on"] for s in listing()["screens"]), listing())
        check("the Mac app goes by its own name", row("app-" + mac)["label"] == "Booth Mac")
        call(8080, "GET", "/api/calls?notify=blocked&app=" + mac)
        check("a Mac says whether notifications are allowed", row("app-" + mac)["notify"] == "blocked" and row("at-" + booth)["notify"] == "")
        call(8080, "GET", "/api/calls?notify=%3Cb%3E&app=" + mac)
        check("only in words we know", row("app-" + mac)["notify"] == "blocked")
        call(8080, "GET", "/api/calls?hidden=1", source="127.0.0.9")
        check("a tab nobody can see isn't listed", row("at-127.0.0.9") is None)
        setup = {"address": "127.0.0.1:18081", "screens": {"at-" + booth: {"name": "Booth left", "on": True}, "app-" + mac: {"name": "", "on": True}}}
        check("choosing screens needs the PIN", call(8080, "POST", "/api/calls/screens", setup)[0] == 401 and call(8080, "POST", "/api/calls/test", {})[0] == 401)
        unlock = call(8080, "POST", "/api/pin", {"pin": "2468"})[1]["unlock"]
        save = lambda s: call(8080, "POST", "/api/calls/screens", s, X_AVControl_Unlock=unlock)
        for bad in ("a b", "http://:80", "1.2.3.4:99999", "x/y", "-a"):
            check("a bad address is refused: " + bad, save(dict(setup, address=bad))[0] == 400)
        check("odd screens are refused", [save(dict(setup, screens=s))[0] for s in ({"../x": {}}, {"at-1.2.3.4": 5}, [1])] == [400] * 3)
        check("another website can't change it", call(8080, "POST", "/api/calls/screens", setup, X_AVControl="", X_AVControl_Unlock=unlock)[0] == 403)
        check("it saves", save(dict(setup, address="http://127.0.0.1:18081/"))[1]["address"] == "127.0.0.1:18081")
        check("the rooms connect", until(lambda: listing()["link"] == "ok" and room()["can"] == "ready"), (listing(), room()))

        # ---- touchscreens: added by address, refreshed from the Devices page
        panel, page = {"User-Agent": "Mozilla/5.0 (Linux; Android 5.1; Crestron)"}, lambda n, **h: call(8080, "GET", "/api/calls?page=" + n, source="127.0.0.4", **h)[1]
        added = dict(setup["screens"], **{"at-127.0.0.4": {"name": "Lobby", "kind": "Touchscreen", "on": False}, "at-127.0.0.5": {"name": "Gone", "kind": "Touchscreen"}})
        check("an address that can't exist is refused", save(dict(setup, screens={"at-1.2.3": {}}))[0] == 400 and save(dict(setup, screens={"at-300.1.1.1": {}}))[0] == 400)
        check("a touchscreen can be added before it is on", save(dict(setup, screens=added))[0] == 200 and row("at-127.0.0.4")["kind"] == "Touchscreen" and not row("at-127.0.0.4")["awake"])
        check("one that is on the network but not showing Control is noticed", until(lambda: row("at-127.0.0.4")["network"] is True, 15), row("at-127.0.0.4"))
        refresh = lambda key, **h: call(8080, "POST", "/api/calls/refresh", {"id": key}, **h)
        check("refreshing needs the PIN", refresh("at-127.0.0.4")[0] == 401)
        check("one that is off can't be refreshed", refresh("at-127.0.0.4", X_AVControl_Unlock=unlock)[0] == 400 and refresh("at-9.9.9.9", X_AVControl_Unlock=unlock)[0] == 400 and refresh(5, X_AVControl_Unlock=unlock)[0] == 400)
        check("it stays a touchscreen whatever its browser says", page("one")["refresh"] is False and row("at-127.0.0.4")["kind"] == "Touchscreen" and page("one")["touch"] is True)
        check("refreshing tells that screen only", refresh("at-127.0.0.4", X_AVControl_Unlock=unlock)[0] == 200 and page("one")["refresh"] is True and screen(booth)["refresh"] is False and row("at-127.0.0.4")["refresh"] == "going")
        check("it's done once the page is a new one", page("two")["refresh"] is False and row("at-127.0.0.4")["refresh"] == "done" and page("two")["refresh"] is False)
        check("a page from before this version says so", call(8080, "GET", "/api/calls", source="127.0.0.4")[0] == 200 and "Reload it once" in refresh("at-127.0.0.4", X_AVControl_Unlock=unlock)[1]["message"])
        check("a Crestron is a touchscreen without being added", call(8080, "GET", "/api/calls", source="127.0.0.5", **panel)[1]["touch"] is True)
        check("back to two screens", save(setup)[0] == 200)

        # ---- a call
        check("an unknown reason is refused", ask("pizza")[0] == 400 and ask("test")[0] == 400 and ask("sound")[0] == 400)
        check("the Kids Room can call", ask()[1]["call"]["state"] == "sending")
        check("it reaches the chosen screens", until(lambda: (screen(booth)["call"] or {}).get("reason") == "No sound from the microphone") and app()["call"]["reason"] == "No sound from the microphone")
        check("the Kids Room sees it was sent", room()["state"] == "sent")
        check("a screen that is off shows nothing", screen(stage)["call"] is None and screen(stage)["on"] is False)
        first = screen(booth)["call"]["id"]
        ask("blank")
        check("changing the reason is still one call", until(lambda: screen(booth)["call"]["reason"] == "TV is green or blank") and screen(booth)["call"]["id"] == first)
        check("a screen that is off can't answer", call(8080, "POST", "/api/calls/answer", {"id": first}, source=stage)[0] == 403)
        check("another website can't answer", call(8080, "POST", "/api/calls/answer", {"id": first}, source=booth, X_AVControl="")[0] == 403)
        check("answering needs no PIN", call(8080, "POST", "/api/calls/answer", {"id": first}, source=booth)[0] == 200)
        check("it clears on every screen at once", screen(booth)["call"] is None and app()["call"] is None)
        check("the others hear who has it", app()["told"]["by"] == "Booth left" and not app()["told"]["you"] and screen(booth)["told"]["you"])
        check("the Kids Room sees who answered", until(lambda: room()["state"] == "seen") and room()["by"] == "Booth left")
        time.sleep(4.5)
        check("and it doesn't come back", screen(booth)["call"] is None and room()["state"] == "seen")
        check("answering twice does nothing", call(8080, "POST", "/api/calls/answer", {"id": first, "app": mac})[0] == 200 and room()["by"] == "Booth left")
        ask("person")
        check("they can call again", until(lambda: (app()["call"] or {}).get("reason") == "Someone please come up"))
        call(18081, "POST", "/api/room/stopcall")
        check("Never mind clears it downstairs", until(lambda: app()["call"] is None) and room()["state"] == "")

        # ---- suggesting a fix
        ids = lambda: [i["id"] for i in room()["issues"]]
        check("the mixer is offered only while it isn't answering", ids() == ["nosound", "mic", "playlister", "blank", "tvapp", "backtv", "lights", "person"], ids())
        reply = lambda how, id: call(18081, "POST", "/api/room/" + how, {"id": id})
        ask("mic")
        until(lambda: screen(booth)["call"])
        first = screen(booth)["call"]
        check("downstairs gets ideas for that problem", first["fixes"] and "Put fresh batteries in the microphone." in first["ideas"] and first["tried"] == [], first)
        check("an empty suggestion is refused", call(8080, "POST", "/api/calls/answer", {"id": first["id"], "fix": "  "}, source=booth)[0] == 400 and screen(booth)["call"])
        check("a screen that is off can't suggest", call(8080, "POST", "/api/calls/answer", {"id": first["id"], "fix": "x"}, source=stage)[0] == 403)
        batteries = "Put fresh batteries in the microphone."
        check("a suggestion is sent", call(8080, "POST", "/api/calls/answer", {"id": first["id"], "fix": batteries}, source=booth)[0] == 200)
        check("the Kids Room sees it", until(lambda: room()["state"] == "fix") and room()["fix"] == batteries and room()["by"] == "Booth left", room())
        check("the other screens see what was suggested", app()["call"] is None and app()["told"]["kind"] == "fix" and app()["told"]["text"] == batteries, app())
        reply("still", "something else")
        check("an answer to another call does nothing", room()["state"] == "fix")
        reply("still", room()["id"])
        check("Still need help calls again, saying what was tried", until(lambda: screen(booth)["call"]) and screen(booth)["call"]["tried"] == [batteries]
              and screen(booth)["call"]["id"] != first["id"] and batteries not in screen(booth)["call"]["ideas"], screen(booth))
        call(8080, "POST", "/api/calls/answer", {"id": screen(booth)["call"]["id"], "fix": "a <b>\n" + "x" * 300, "app": mac})
        check("typed text is one line that fits", until(lambda: room()["state"] == "fix") and room()["fix"].startswith("a <b> xxx") and len(room()["fix"]) == 140)
        reply("solved", room()["id"])
        check("Resolved ends it", room()["state"] == "" and until(lambda: (screen(booth)["told"] or {}).get("kind") == "solved") and screen(booth)["told"]["text"] == "No sound from the microphone", screen(booth))
        time.sleep(9)
        check("and downstairs is told once", screen(booth)["told"] is None and app()["told"] is None)
        ask("backtv"); until(lambda: screen(booth)["call"])
        call(8080, "POST", "/api/calls/answer", {"id": screen(booth)["call"]["id"]}, source=booth)
        until(lambda: room()["state"] == "seen")
        reply("still", room()["id"])
        check("nothing to try means nothing to try again", room()["state"] == "seen")
        reply("solved", room()["id"])
        check("it can be resolved before anyone gets there", until(lambda: (app()["told"] or {}).get("kind") == "solved"))
        old = lambda **more: call(18081, "POST", "/api/room/calls", dict({"on": 1, "awake": 1}, **more))[1]["call"]["reason"]
        call(8080, "GET", "/api/calls", source=booth)
        ask("backtv")
        check("an Auditorium that hasn't updated still understands", old() == "tv" and old(fixes=True) == "backtv")
        call(18081, "POST", "/api/room/stopcall"); until(lambda: screen(booth)["call"] is None)

        # ---- things going wrong
        ask()
        until(lambda: app()["call"])
        hall_server.kill(); hall_server.wait()
        check("the Kids Room is told when downstairs goes away", until(lambda: room() == dict(room(), can="lost", state="lost"), 15), room())
        hall_server = down()
        until(lambda: answers(8080, "/api/calls/screens"), 15)
        check("the chosen screens survive a restart", row("at-" + booth)["on"] and row("at-" + booth)["name"] == "Booth left" and row("at-" + stage) is None)
        check("a Mac that is closed is still listed as one", row("app-" + mac)["kind"] == "Control app" and not row("app-" + mac)["awake"], row("app-" + mac))
        time.sleep(3)
        check("no open screen means nobody is listening", room()["can"] == "lost", room())
        check("a waiting call comes through after a restart", until(lambda: (screen(booth)["call"] or {}).get("reason") == "No sound from the microphone") and until(lambda: room()["state"] == "sent"))
        waiting = screen(booth)["call"]["id"]
        room_server.kill(); room_server.wait()
        check("a lost connection is shown", until(lambda: listing()["link"] == "down"))
        check("a call already on screen stays there", screen(booth)["call"]["id"] == waiting)
        call(8080, "POST", "/api/calls/answer", {"id": waiting}, source=booth)
        room_server = up()
        check("the rooms find each other again", until(lambda: listing()["link"] == "ok", 15) and until(lambda: room()["can"] == "ready"))
        ask("blank")
        check("and calls work", until(lambda: (screen(booth)["call"] or {}).get("reason") == "TV is green or blank"))
        call(18081, "POST", "/api/room/stopcall"); until(lambda: screen(booth)["call"] is None)

        # ---- test calls
        unlock = call(8080, "POST", "/api/pin", {"pin": "2468"})[1]["unlock"]
        check("a test call shows on the chosen screens only", call(8080, "POST", "/api/calls/test", {}, X_AVControl_Unlock=unlock)[0] == 200 and screen(booth)["call"]["test"] and screen(stage)["call"] is None)
        time.sleep(2.5)
        check("the Kids Room never sees a test", room()["state"] == "" and screen(booth)["call"]["test"])
        ask()
        check("a real call replaces a test", until(lambda: not screen(booth)["call"]["test"]))
        check("a test can't replace a real call", call(8080, "POST", "/api/calls/test", {}, X_AVControl_Unlock=unlock)[0] == 400)
        call(18081, "POST", "/api/room/stopcall")
        save({"address": "127.0.0.1:8080", "screens": setup["screens"]})
        check("the wrong address is noticed", until(lambda: listing()["link"] == "wrong"), listing()["link"])
        save({"address": "127.0.0.1:18081", "screens": {}})
        check("no screens chosen hides the button upstairs", until(lambda: room()["can"] == "off"))
        check("odd requests are refused", [call(18081, "POST", "/api/room/calls", b)[0] for b in ({}, {"on": "1", "awake": 1}, {"on": True, "awake": 1})] == [400] * 3)
        check("the Kids Room serves none of the Auditorium's side", call(18081, "GET", "/api/calls/screens")[0] == 404 and call(18081, "GET", "/api/calls")[0] == 404)

        code = re.sub(r"/\*.*?\*/", "", open(os.path.join(ROOT, "calls.js"), encoding="utf-8").read(), flags=re.S)
        found = re.search(r"=>|\?\.[A-Za-z(\[]|\?\?|^\s*(?:const|let|async|class)\s|`|[;{]gap:|var\(--|inset:", code, re.M)
        check("calls.js runs on the older touchscreen browser", not found, found and found.group())
        check("no errors in either log", not re.search("Traceback|calls error", open(os.path.join(hall, "log")).read() + open(os.path.join(kids, "log")).read()))
    finally:
        for p in (room_server, hall_server):
            if p.poll() is None:
                p.kill()
    print("\n%d/%d checks passed" % (total - failed, total))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
