#!/usr/bin/env python3
"""Control Server on Linux: one computer can run the Auditorium, the Kids Room, or both.

    sudo avcontrol setup      choose the rooms, the PINs and the Planning Center login
    sudo avcontrol network    set up the second network port, for the upstairs switch
    sudo avcontrol import F   bring over a room's data from its Mac (export-from-mac.command)
    sudo avcontrol update     install the newest published version
    avcontrol status          what is running, and at which address
    avcontrol logs [room]     what the servers say; Control-C to leave

Each room is its own server and systemd service, with its own port, settings and data,
exactly as if it were on its own Mac. Updates are the same signed files the Macs get.

    /opt/avcontrol/versions/X   the program      /etc/avcontrol/ROOM.env    settings, only root can read
    /opt/avcontrol/current      the one in use   /var/lib/avcontrol/ROOM/   data
"""
import argparse
import base64
import getpass
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

REPO = "https://github.com/howens1333/bwavcontrol"
FEED = REPO + "/releases/latest/download/appcast.xml"
# The same key the Mac apps check updates with (macos/Resources/sparkle_public_key.txt).
PUBLIC_KEY = "d5p0jG0vBWL56roXB0zTPcHw3a0FO9Os2z3MBiNYJaM="
ROOMS = {"auditorium": ("Auditorium", 8080), "kids": ("Kids Room", 8081)}
OPT, ETC, DATA = "/opt/avcontrol", "/etc/avcontrol", "/var/lib/avcontrol"
CURRENT = OPT + "/current"
USER = "avcontrol"
UNIT = "/etc/systemd/system/avcontrol@.service"
NETPLAN = "/etc/netplan/90-avcontrol.yaml"
HELPER = "/etc/systemd/system/avcontrol-helper"
ASK = DATA + "/auditorium/ask.json"
JOB = "/run/avcontrol/job.json"
UPSTAIRS = "10.101.90.50"
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,98}[A-Za-z0-9])?")

SERVICE = """[Unit]
Description=Control Server (%i)
After=network.target
StartLimitIntervalSec=0

[Service]
User=avcontrol
EnvironmentFile=/etc/avcontrol/%i.env
WorkingDirectory=/var/lib/avcontrol/%i
ExecStart=/usr/bin/python3 -s /opt/avcontrol/current/server.py
# Always: after a crash, and after the Restart button on the Admin page.
Restart=always
RestartSec=2
# Port 80, so the address needs no :8080. Nothing else that root can do.
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=/var/lib/avcontrol/%i

[Install]
WantedBy=multi-user.target
"""

# The Devices page can restart things and update, but the server itself has no such rights. It leaves
# a request in its data folder; this does it as root, if it is one of a few fixed words (helper()).
HELPER_PATH = """[Unit]
Description=Control Server: requests from the Devices page

[Path]
PathExists=%s

[Install]
WantedBy=multi-user.target
""" % ASK
HELPER_SERVICE = """[Unit]
Description=Control Server: does what the Devices page asked
StartLimitIntervalSec=0

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /opt/avcontrol/current/linux/avcontrol.py helper
RuntimeDirectory=avcontrol
RuntimeDirectoryMode=0755
RuntimeDirectoryPreserve=yes
"""


class Stop(Exception):
    """Something the person can fix; shown without a traceback."""


def run(*command, check=True, quiet=False):
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if check and done.returncode:
        raise Stop("This didn't work: %s\n%s" % (" ".join(command), done.stdout.strip()))
    return done.returncode if quiet else done.stdout


def write(path, text, mode=0o644):
    """All of the file or none of it, and never readable by others on the way."""
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(temp, mode)
    os.replace(temp, path)


# ---- settings --------------------------------------------------------------------

def read_env(room):
    values = {}
    try:
        with open("%s/%s.env" % (ETC, room)) as f:
            for line in f:
                name, equals, value = line.rstrip("\n").partition("=")
                if equals and not name.startswith("#"):
                    values[name] = value[1:-1] if value[:1] == "'" == value[-1:] else value
    except FileNotFoundError:
        pass
    return values


def write_env(room, values):
    for name, value in values.items():
        if "'" in value or "\n" in value:
            raise Stop("%s can't contain a ' or a new line." % name)
    text = "# Written by: sudo avcontrol setup\n" + "".join("%s='%s'\n" % (k, v) for k, v in values.items() if v != "")
    write("%s/%s.env" % (ETC, room), text, 0o600)


def base_env(room, version):
    return {"AVCONTROL_ROOM": room, "AVCONTROL_PORT": str(ROOMS[room][1]), "AVCONTROL_VERSION": version,
            "AVCONTROL_DATA_DIR": "%s/%s" % (DATA, room), "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8", "LANG": "C.UTF-8"}


def installed():
    return [r for r in ROOMS if os.path.exists("%s/%s.env" % (ETC, r))]


def version_of(folder):
    try:
        with open(os.path.join(folder, "VERSION")) as f:
            return f.read().strip()
    except OSError:
        return ""


def ask(question, default="", secret=False, valid=None, problem="That isn't valid."):
    while True:
        words = question + (" [%s]" % ("keep the current one" if secret else default) if default else "") + ": "
        answer = (getpass.getpass(words) if secret else input(words)).strip() or default
        if valid is None or valid(answer):
            return answer
        print("  " + problem)


def questions():
    """Asks everything; returns {"rooms": {room: {setting: value}}, "timezone": …}."""
    have = installed()
    now = "both" if len(have) == 2 else have[0] if have else "both"
    names = {"1": "auditorium", "2": "kids", "3": "both", "auditorium": "auditorium", "kids": "kids", "both": "both"}
    print("\nWhich rooms does this computer run?\n  1  Auditorium\n  2  Kids Room\n  3  Both")
    chosen = names[ask("Room", now, valid=lambda a: a.lower() in names, problem="Type 1, 2 or 3.").lower()]
    answers = {"rooms": {}}
    for room in (ROOMS if chosen == "both" else [chosen]):
        old = read_env(room)
        print("\n--- %s ---" % ROOMS[room][0])
        new = {"AVCONTROL_PIN": ask("PIN (numbers only; you won't see it)", old.get("AVCONTROL_PIN", ""), True,
                                    lambda a: re.fullmatch(r"[0-9]{3,12}", a), "Use 3 to 12 numbers.")}
        if room == "auditorium":
            print("The Planning Center login is on the Mac, in Control Server > Configuration.")
            token = lambda a: re.fullmatch(r"[A-Za-z0-9_-]{8,200}", a)
            new["PCO_CLIENT_ID"] = ask("Planning Center Client ID", old.get("PCO_CLIENT_ID", ""), valid=token)
            new["PCO_PAT"] = ask("Planning Center secret (you won't see it)", old.get("PCO_PAT", ""), True, token)
            reaper = ask("Address of the Reaper Mac (Enter if there is none)", old.get("REAPER_HOST", ""),
                         valid=lambda a: not a or HOST.fullmatch(a))
            new["REAPER_HOST"] = reaper
        new["COMPANION_HOST"] = ask("Address of Companion (127.0.0.1 is this computer)", old.get("COMPANION_HOST", "127.0.0.1"),
                                    valid=lambda a: HOST.fullmatch(a))
        answers["rooms"][room] = new
    zone = run("timedatectl", "show", "-p", "Timezone", "--value", check=False).strip()
    answers["timezone"] = ask("\nTime zone", "America/Chicago" if zone in ("", "Etc/UTC", "UTC") else zone,
                              valid=lambda a: re.fullmatch(r"[A-Za-z0-9_+/-]+", a) and os.path.exists("/usr/share/zoneinfo/" + a))
    return answers


# ---- the program and its services --------------------------------------------------

def healthy(room, seconds=40):
    url = "http://127.0.0.1:%d%s" % (ROOMS[room][1], "/api/room" if room == "kids" else "/")
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=5) as reply:
                if reply.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


def switch(folder):
    temp = CURRENT + ".new"
    if os.path.lexists(temp):
        os.unlink(temp)
    os.symlink(folder, temp)
    os.replace(temp, CURRENT)


def restart(rooms):
    for room in rooms:
        run("systemctl", "restart", "avcontrol@" + room)
    return [room for room in rooms if not healthy(room)]


def set_version(version):
    for room in installed():
        write_env(room, dict(read_env(room), AVCONTROL_VERSION=version))


def short_address(rooms):
    """The Auditorium, or the only room, is also on port 80. Returns the rooms whose settings changed."""
    changed = []
    for room in rooms:
        env, port = read_env(room), "80" if room == rooms[0] else ""
        if env.get("AVCONTROL_ALSO_PORT", "") != port:
            write_env(room, dict(env, AVCONTROL_ALSO_PORT=port))
            changed.append(room)
    return changed


def units(again=False):
    """Writes the services, so an update can also improve them. again: restart rooms that need it."""
    try:
        with open(UNIT) as f:
            same = f.read() == SERVICE
    except OSError:
        same = False
    changed = short_address(installed())
    write(UNIT, SERVICE)
    write(HELPER + ".service", HELPER_SERVICE)
    write(HELPER + ".path", HELPER_PATH)
    run("systemctl", "daemon-reload")
    if "auditorium" in installed():
        run("systemctl", "enable", "--now", "avcontrol-helper.path")
    else:
        run("systemctl", "disable", "--now", "avcontrol-helper.path", check=False)
    if again:
        restart([r for r in (changed if same else installed()) if run("systemctl", "is-active", "avcontrol@" + r, check=False).strip() == "active"])


def install_from(source, step=lambda n: None):
    """Puts the program in place. If a room doesn't come back, the old version returns."""
    version = version_of(source) or "dev"
    for needed in ("server.py", "linux/avcontrol.py"):
        if not os.path.exists(os.path.join(source, needed)):
            raise Stop("Version %s doesn't include Linux yet." % version)
    os.makedirs(OPT + "/versions", exist_ok=True)
    old = os.path.realpath(CURRENT) if os.path.lexists(CURRENT) else None
    target = tempfile.mkdtemp(prefix=version + "-", dir=OPT + "/versions")
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", ".github", "macos", "__pycache__", "*.command"))
    write(target + "/VERSION", version + "\n")
    run("chown", "-R", "root:root", target)
    run("chmod", "-R", "u=rwX,go=rX", target)
    switch(target)
    rooms = [r for r in installed() if run("systemctl", "is-enabled", "avcontrol@" + r, check=False).strip() == "enabled"]
    before = version_of(old) if old else ""
    set_version(version)
    step(2)
    for room in rooms:
        run("systemctl", "restart", "avcontrol@" + room, check=False)
    step(3)
    failed = [room for room in rooms if not healthy(room)]
    if failed and old:
        switch(old)
        set_version(before)
        restart(rooms)
        shutil.rmtree(target, ignore_errors=True)
        raise Stop("Version %s didn't start for: %s. Version %s is running again." % (version, ", ".join(failed), before))
    for name in os.listdir(OPT + "/versions"):          # keep this one and the one before
        path = os.path.join(OPT, "versions", name)
        if path not in (target, old):
            shutil.rmtree(path, ignore_errors=True)
    write("/usr/local/bin/avcontrol", '#!/bin/sh\nexec /usr/bin/python3 -I %s/linux/avcontrol.py "$@"\n' % CURRENT, 0o755)
    if rooms:                                           # by the new version, which knows its own services best
        run("/usr/local/bin/avcontrol", "units", check=False)
    return version


def announce(rooms):
    """The Control app on the Macs finds servers by this."""
    for room, (title, port) in ROOMS.items():
        path = "/etc/avahi/services/avcontrol-%s.service" % room
        if room in rooms:
            write(path, """<?xml version="1.0" standalone='no'?>
<!DOCTYPE service-group SYSTEM "avahi-service.dtd">
<service-group><name>%s</name><service><type>_avcontrol._tcp</type><port>%d</port></service></service-group>
""" % (title, port))
        elif os.path.exists(path):
            os.unlink(path)


def apply(answers):
    version = version_of(CURRENT)
    if not version:
        raise Stop("The program isn't installed yet. Run install.sh.")
    rooms = [r for r in ROOMS if r in answers["rooms"]]
    if not rooms:
        raise Stop("Choose at least one room.")
    if run("id", USER, check=False, quiet=True):
        run("useradd", "--system", "--home-dir", DATA, "--shell", "/usr/sbin/nologin", USER)
    os.makedirs(ETC, exist_ok=True)
    for room in rooms:
        folder = "%s/%s" % (DATA, room)
        os.makedirs(folder, exist_ok=True)
        # Anything set some other way, such as an import, stays.
        write_env(room, dict(read_env(room), **dict(answers["rooms"][room], **base_env(room, version))))
    calls = DATA + "/auditorium/kids_calls.json"
    if len(rooms) == 2 and not os.path.exists(calls):   # both rooms here, so they can already find each other
        write(calls, json.dumps({"address": "127.0.0.1:%d" % ROOMS["kids"][1], "screens": {}}))
    for room in rooms:
        own(room)
    for room in ROOMS:
        if room not in rooms and room in installed():
            run("systemctl", "disable", "--now", "avcontrol@" + room, check=False)
            os.rename("%s/%s.env" % (ETC, room), "%s/%s.env.off" % (ETC, room))
    units()
    announce(rooms)
    if answers.get("timezone"):
        run("timedatectl", "set-timezone", answers["timezone"])
    for room in rooms:
        run("systemctl", "enable", "avcontrol@" + room)
    failed = restart(rooms)
    if failed:
        raise Stop("Didn't start: %s. Look at: avcontrol logs %s" % (", ".join(failed), failed[0]))


def own(room):
    folder = "%s/%s" % (DATA, room)
    run("chown", "-R", USER + ":" + USER, folder)
    run("chmod", "-R", "u=rwX,go=", folder)


# ---- updates -------------------------------------------------------------------------

def signed(path, signature):
    """Whether the file was signed with the project's own key."""
    with tempfile.TemporaryDirectory() as temp:
        with open(temp + "/key", "wb") as f:            # an Ed25519 public key, as openssl reads one
            f.write(bytes.fromhex("302a300506032b6570032100") + base64.b64decode(PUBLIC_KEY))
        try:
            raw = base64.b64decode(signature, validate=True)
        except ValueError:
            return False
        with open(temp + "/signature", "wb") as f:
            f.write(raw)
        return len(raw) == 64 and run("openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey", temp + "/key",
                                      "-rawin", "-in", path, "-sigfile", temp + "/signature", check=False, quiet=True) == 0


def numbers(version):
    return tuple(int(n) for n in re.findall(r"\d+", version)[:3])


def newest():
    """(version, address, signature) of the newest published version."""
    try:
        with urllib.request.urlopen(FEED, timeout=30) as reply:
            item = ET.fromstring(reply.read(200000)).find("channel/item")
        ns = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
        file = item.find("enclosure")
        version, url, signature = item.findtext(ns + "shortVersionString"), file.get("url"), file.get(ns + "edSignature")
    except (OSError, ET.ParseError, AttributeError) as exc:
        if getattr(exc, "code", None) == 404:       # published, but GitHub hasn't finished building it
            raise Stop("A new version is still being built. Try again in about 20 minutes.")
        raise Stop("Can't look for updates right now (%s)." % exc)
    if not version or not signature or not url.startswith(REPO + "/releases/download/"):
        raise Stop("The update list isn't readable.")
    return version, url, signature


def download(url, signature, folder, step=lambda n: None):
    """Fetches a published version, checks its signature and unpacks the server into folder."""
    path = os.path.join(folder, "update.zip")
    try:
        with urllib.request.urlopen(url, timeout=60) as reply, open(path, "wb") as f:
            shutil.copyfileobj(reply, f)
    except OSError as exc:
        raise Stop("The download didn't finish (%s). Try again." % exc)
    step(1)
    if not signed(path, signature):
        raise Stop("That download isn't signed by this project, so nothing was installed.")
    out, inside = os.path.join(folder, "server"), ".app/Contents/Resources/server/"
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            before, found, name = info.filename.partition(inside)
            if not found or "/" in before or info.is_dir():
                continue
            target = os.path.realpath(os.path.join(out, name))
            if not target.startswith(os.path.realpath(out) + os.sep):
                raise Stop("That download isn't readable.")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as source, open(target, "wb") as f:
                shutil.copyfileobj(source, f)
    return out


def update(first=False, step=lambda n: None):
    version, url, signature = newest()
    have = version_of(CURRENT)
    if not first and have and numbers(version) <= numbers(have):
        if installed():
            units(again=True)
        print("This is the newest version (%s)." % have)
        return have
    print("Getting version %s…" % version)
    with tempfile.TemporaryDirectory() as folder:
        source = download(url, signature, folder, step)
        write(os.path.join(source, "VERSION"), version + "\n")
        install_from(source, step)
        print("Version %s is %s." % (version, "running" if installed() else "installed"))
    return version


# ---- what the Devices page asks for --------------------------------------------------------

def request():
    """What was asked, or None. The server's own user can write that folder, so nothing in it is trusted."""
    try:
        fd = os.open(ASK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            text = f.read(400) if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else b""
    except OSError:
        text = b""
    try:
        os.unlink(ASK)
    except IsADirectoryError:
        shutil.rmtree(ASK, ignore_errors=True)
    except FileNotFoundError:
        pass
    try:
        asked = json.loads(text)
        if re.fullmatch(r"[0-9a-f]{16}", asked["id"]) and asked["do"] in ("update", "restart auditorium", "restart kids", "restart companion"):
            return {"id": asked["id"], "do": asked["do"]}
    except (ValueError, KeyError, TypeError):
        pass
    return None


def companion_answers(seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen("http://127.0.0.1:8000/", timeout=5):
                return True
        except OSError:
            time.sleep(1)
    return False


def helper():
    asked = request()
    if not asked:
        return
    os.makedirs(os.path.dirname(JOB), exist_ok=True)
    now = dict(asked, state="working", step=0, message="", version="", before=version_of(CURRENT))

    def tell(**change):
        now.update(change, at=time.time())
        write(JOB, json.dumps(now))
    tell()
    print("Asked for:", asked["do"])
    try:
        verb, _, what = asked["do"].partition(" ")
        if verb == "update":
            tell(version=update(step=lambda n: tell(step=n)))
        elif what == "companion":
            run("systemctl", "restart", "companion")
            if not companion_answers():
                raise Stop("Companion didn't start again.")
        elif what not in installed():
            raise Stop("This computer doesn't run the %s." % ROOMS[what][0])
        elif restart([what]):
            raise Stop("The %s didn't start again." % ROOMS[what][0])
        tell(state="done")
    except Stop as stop:
        print(stop)
        tell(state="failed", message=str(stop).splitlines()[0][:300])
    except Exception as exc:
        tell(state="failed", message="Something went wrong on the server.")
        raise exc


# ---- bringing a room over from its Mac ---------------------------------------------------

# Settings that aren't secret. PINs and logins are typed in setup instead.
CARRIED = {"welcomeMinutes": "AVCONTROL_WELCOME_MINUTES", "welcomeTitle": "AVCONTROL_WELCOME_TITLE", "mics": "AVCONTROL_MICS"}


def bring(path):
    try:
        with tarfile.open(path) as t, tempfile.TemporaryDirectory() as temp:
            for member in t.getmembers():
                name = os.path.normpath(member.name)
                if not (member.isfile() or member.isdir()) or name.startswith(("/", "..")):
                    raise Stop("That file isn't an export from Control Server.")
                if member.isfile():
                    os.makedirs(os.path.dirname(os.path.join(temp, name)), exist_ok=True)
                    with t.extractfile(member) as source, open(os.path.join(temp, name), "wb") as f:
                        shutil.copyfileobj(source, f)
            try:
                with open(temp + "/settings.json") as f:
                    settings = json.load(f)
                room = settings["room"]
            except (OSError, ValueError, KeyError, TypeError):
                raise Stop("That file isn't an export from Control Server.")
            if room not in installed():
                raise Stop("This computer doesn't run the %s. Run: sudo avcontrol setup" % ROOMS.get(room, ("room",))[0])
            folder = "%s/%s" % (DATA, room)
            run("systemctl", "stop", "avcontrol@" + room)
            if os.listdir(folder):
                kept = "%s.before-import-%s" % (folder, time.strftime("%Y%m%d-%H%M%S"))
                shutil.copytree(folder, kept)
                run("chmod", "-R", "go=", kept)
                print("What was here before is kept in", kept)
            if os.path.isdir(temp + "/data"):
                shutil.copytree(temp + "/data", folder, dirs_exist_ok=True)
            env = read_env(room)
            for key, name in CARRIED.items():
                value = str(settings.get(key, "") or "").replace("'", "\u2019").replace("\n", " ")
                if value:
                    env[name] = value
            write_env(room, env)
            calls = folder + "/kids_calls.json"
            if room == "auditorium" and "kids" in installed() and os.path.exists(calls):
                with open(calls) as f:
                    saved = json.load(f)
                saved["address"] = "127.0.0.1:%d" % ROOMS["kids"][1]      # the Kids Room is on this computer now
                write(calls, json.dumps(saved))
            own(room)
    except (tarfile.TarError, OSError) as exc:
        raise Stop("That file can't be read (%s)." % exc)
    if restart([room]):
        raise Stop("The data is here, but the server didn't start. Look at: avcontrol logs " + room)
    print("The %s's data is here now." % ROOMS[room][0])


# ---- the second network port ---------------------------------------------------------------

def ports():
    """Real network ports: [(name, is the main one, plugged in)]."""
    main = {r.get("dev") for r in json.loads(run("ip", "-j", "route", "show", "default") or "[]")}
    found = []
    for name in sorted(os.listdir("/sys/class/net")):
        path = "/sys/class/net/" + name
        if os.path.exists(path + "/device") and not os.path.exists(path + "/wireless"):
            try:
                with open(path + "/carrier") as f:
                    plugged = f.read().strip() == "1"
            except OSError:
                plugged = False
            found.append((name, name in main, plugged))
    return found


def netplan(port, address):
    return """# Written by: sudo avcontrol network. The upstairs switch: lights, mixer and touchscreen.
network:
  version: 2
  ethernets:
    %s:
      dhcp4: false
      dhcp6: false
      optional: true
      addresses: [%s/16]
""" % (port, address)


def network():
    if not shutil.which("netplan"):
        raise Stop("This Linux doesn't use netplan. Give the second port %s, mask 255.255.0.0, no gateway, by hand." % UPSTAIRS)
    spare = [p for p in ports() if not p[1]]
    if not spare:
        raise Stop("There's no second network port. The one in use is for the main network, so it was left alone.")
    print("Network ports that aren't the main one:")
    for name, _, plugged in spare:
        print("  %s  (%s)" % (name, "cable in" if plugged else "no cable"))
    port = ask("Which one goes to the upstairs switch", next((p[0] for p in spare if p[2]), spare[0][0]),
               valid=lambda a: a in [p[0] for p in spare])
    run("ip", "link", "set", port, "up")
    time.sleep(3)
    if shutil.which("arping") and run("arping", "-D", "-q", "-c", "3", "-I", port, UPSTAIRS, check=False, quiet=True) == 1:
        raise Stop("Something upstairs already uses %s, probably the iMac. Unplug its network cable, then run this again." % UPSTAIRS)
    write(NETPLAN, netplan(port, UPSTAIRS), 0o600)
    run("netplan", "apply")
    time.sleep(3)
    print("Done. %s is %s." % (port, UPSTAIRS))
    for name, address in (("Lights", "10.101.10.101"), ("Touchscreen", "10.101.9.51"), ("Mixer", "10.101.90.60")):
        print("  %-12s %-15s %s" % (name, address, "answers" if run("ping", "-c", "1", "-W", "2", address, check=False, quiet=True) == 0 else "no answer"))
    if "kids" in installed():
        print("On the touchscreen, change the page address to http://%s:%d" % (UPSTAIRS, ROOMS["kids"][1]))


# ---- looking -------------------------------------------------------------------------------

def addresses():
    return [a["local"] for i in json.loads(run("ip", "-j", "-4", "addr", "show", "scope", "global") or "[]") for a in i.get("addr_info", [])]


def status():
    print("Control Server", version_of(CURRENT) or "isn't installed")
    for room, (title, port) in ROOMS.items():
        state = run("systemctl", "is-active", "avcontrol@" + room, check=False).strip()
        if run("systemctl", "is-enabled", "avcontrol@" + room, check=False).strip() != "enabled":
            continue
        print("\n%s: %s" % (title, "running" if state == "active" and healthy(room, 3) else "NOT RUNNING (%s)" % state))
        if room == installed()[0]:
            print("  http://%s.local" % socket.gethostname().split(".")[0])
        for address in addresses():
            print("  http://%s:%d" % (address, port))


def main(argv=None):
    p = argparse.ArgumentParser(prog="avcontrol", description="Control Server on Linux.")
    s = p.add_subparsers(dest="command", required=True, metavar="command")
    s.add_parser("setup", help="choose the rooms, PINs and logins").add_argument("--answers", help=argparse.SUPPRESS)
    s.add_parser("network", help="set up the port for the upstairs switch")
    s.add_parser("import", help="bring over a room's data from its Mac").add_argument("file")
    s.add_parser("update", help="install the newest version")
    s.add_parser("status", help="what is running, and where")
    s.add_parser("restart", help="restart every room on this computer")
    s.add_parser("logs", help="what the servers say").add_argument("room", nargs="?", choices=list(ROOMS))
    s.add_parser("units", help=argparse.SUPPRESS)
    s.add_parser("helper", help=argparse.SUPPRESS)
    s.add_parser("install", help=argparse.SUPPRESS).add_argument("--from", dest="source")
    a = p.parse_args(argv)
    try:
        if a.command not in ("status", "logs") and os.geteuid() != 0:
            raise Stop("Put sudo in front: sudo avcontrol " + a.command)
        if a.command == "install":
            print("Version %s is installed." % install_from(a.source)) if a.source else update(first=True)
        elif a.command == "setup":
            if a.answers:
                with open(a.answers) as f:
                    apply(json.load(f))
            else:
                apply(questions())
            status()
        elif a.command == "network":
            network()
        elif a.command == "import":
            bring(a.file)
        elif a.command == "update":
            update()
        elif a.command == "units":
            units(again=True)
        elif a.command == "helper":
            helper()
        elif a.command == "restart":
            failed = restart(installed())
            if failed:
                raise Stop("Didn't start: " + ", ".join(failed))
            status()
        elif a.command == "logs":
            units = [x for r in ([a.room] if a.room else ROOMS) for x in ("-u", "avcontrol@" + r)]
            os.execvp("journalctl", ["journalctl", "-n", "60", "-f", "-o", "cat"] + units)
        else:
            status()
    except Stop as exc:
        print("\n" + str(exc), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Nothing more was changed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
