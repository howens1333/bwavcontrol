"""Talks to a Behringer X Air mixer (XR12) over the network: OSC on UDP 10024.

The mixer's own answers are the only thing reported as its state. Nothing is
sent to it except what someone (or the schedule) asked for; reconnecting only
reads. Faders glide to a new level instead of jumping.
"""
import math
import select
import socket
import struct
import threading
import time

PORT = 10024
OFFLINE_AFTER = 4.0         # seconds without an answer
TICK = 0.02
GLIDE = 0.03                # fader travel per tick: full range in about 0.7 s
# The network can lose messages, so each change is asked about and sent again
# until the mixer agrees. A burst is spread out so the mixer can keep up.
PER_TICK = 6
RETRY_SECONDS = 0.3
TRIES = 8


# ---- OSC messages ----------------------------------------------------------

def _pad(raw):
    return raw + b"\0" * (4 - len(raw) % 4)


def encode(address, *args):
    tags, body = ",", b""
    for a in args:
        if isinstance(a, float):
            tags, body = tags + "f", body + struct.pack(">f", a)
        elif isinstance(a, int):
            tags, body = tags + "i", body + struct.pack(">i", a)
        else:
            tags, body = tags + "s", body + _pad(str(a).encode())
    return _pad(address.encode()) + (_pad(tags.encode()) + body if args else b"")


def decode(packet):
    """(address, [values]); raises ValueError on anything malformed."""
    def text(at):
        end = packet.index(b"\0", at)
        return packet[at:end].decode("utf-8", "replace"), end + 4 - end % 4
    try:
        address, at = text(0)
        if at >= len(packet):
            return address, []
        tags, at = text(at)
        values = []
        for tag in tags[1:]:
            if tag in "fi":
                values.append(struct.unpack_from(">" + tag, packet, at)[0])
                at += 4
            elif tag == "s":
                value, at = text(at)
                values.append(value)
            else:
                break
        return address, values
    except (ValueError, struct.error) as exc:
        raise ValueError("bad OSC packet") from exc


# ---- the mixer's fader scale: 0..1 is -90..+10 dB in four straight pieces ----

def to_db(f):
    if f >= 0.5:
        return f * 40 - 30
    if f >= 0.25:
        return f * 80 - 50
    if f >= 0.0625:
        return f * 160 - 70
    return f * 480 - 90


def from_db(db):
    if db >= -10:
        f = (db + 30) / 40
    elif db >= -30:
        f = (db + 50) / 80
    elif db >= -60:
        f = (db + 70) / 160
    else:
        f = (db + 90) / 480
    return float(max(0.0, min(1.0, f)))


class Mixer:
    def __init__(self, watch):
        self._watch = list(watch)       # addresses kept up to date
        self._lock = threading.RLock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setblocking(False)
        self._to = None
        self._reset()
        threading.Thread(target=self._run, daemon=True).start()

    def _reset(self):
        self._values, self._glides, self._wanted = {}, {}, {}
        self._heard = -1e9
        self._model = ""

    def connect(self, host, port=PORT):
        """Use the mixer at `host`; "" for none."""
        with self._lock:
            self._to = (host, port) if host else None
            self._reset()

    @property
    def online(self):
        return self._to is not None and time.monotonic() - self._heard < OFFLINE_AFTER

    @property
    def model(self):
        return self._model

    def get(self, address):
        """The mixer's last answer, or None if it has not said."""
        return self._values.get(address) if self.online else None

    def set(self, address, value):
        with self._lock:
            self._glides.pop(address, None)
            self._wanted.pop(address, None)         # so it goes to the back of the line
            self._wanted[address] = [value, 0, 0.0]

    def glide(self, address, value):
        with self._lock:
            self._wanted.pop(address, None)
            now = self._values.get(address)
            if now is None:
                self.set(address, float(value))
            else:
                at = self._glides.get(address, (now, 0))[0]
                self._glides[address] = (at, float(value))

    def _send(self, address, *args):
        if self._to:
            try:
                self._sock.sendto(encode(address, *args), self._to)
            except OSError:
                pass                    # shows up as offline

    def _step(self):
        if not self.online:
            self._glides.clear()        # never finish an old change after a dropout
            self._wanted.clear()
            return
        for address, (at, target) in list(self._glides.items()):
            gap = target - at
            at = target if abs(gap) <= GLIDE else at + math.copysign(GLIDE, gap)
            if at == target:
                self.set(address, target)
            else:
                self._send(address, float(at))
                self._values[address] = at
                self._glides[address] = (at, target)
        now, sent = time.monotonic(), 0
        for address, want in list(self._wanted.items()):
            if want[2] > now:
                continue
            if want[1] >= TRIES:
                print("Mixer didn't accept", address, want[0])
                del self._wanted[address]
                continue
            self._send(address, want[0])
            self._send(address)         # its answer is what gets shown
            want[1:] = [want[1] + 1, now + RETRY_SECONDS]
            sent += 1
            if sent >= PER_TICK:
                break

    def _receive(self):
        while select.select([self._sock], [], [], 0)[0]:
            try:
                packet, sender = self._sock.recvfrom(4096)
                address, values = decode(packet)
            except (OSError, ValueError):
                continue
            if not self._to or not self._from_mixer(sender):
                continue
            self._heard = time.monotonic()
            if address == "/xinfo" and len(values) >= 3:
                self._model = values[2]
            elif values and address not in self._glides:
                self._values[address] = values[0]
                want = self._wanted.get(address)
                # Mixers round to their own steps, so close is the same.
                if want and want[1] and not isinstance(values[0], str) and abs(values[0] - want[0]) < 0.01:
                    del self._wanted[address]

    def _from_mixer(self, sender):
        if sender[1] != self._to[1]:
            return False
        try:
            return sender[0] == socket.gethostbyname(self._to[0])
        except OSError:
            return False

    def _run(self):
        renew, turn = 0.0, 0
        while True:
            select.select([self._sock], [], [], TICK)
            time.sleep(TICK / 2)
            with self._lock:
                try:
                    self._receive()
                    self._step()
                    now = time.monotonic()
                    if now >= renew:
                        renew = now + 1.5
                        self._send("/xinfo")
                        self._send("/xremote")      # also be told when others change something
                    for _ in range(2):
                        self._send(self._watch[turn % len(self._watch)])
                        turn += 1
                except Exception as exc:            # keep the link alive whatever arrives
                    print("Mixer error:", repr(exc))


def find(seconds=1.5):
    """X Air mixers on this network: [{"address", "name", "model"}]."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.2)
    found, end = {}, time.monotonic() + seconds
    try:
        s.sendto(encode("/xinfo"), ("255.255.255.255", PORT))
        while time.monotonic() < end:
            try:
                packet, sender = s.recvfrom(4096)
                address, values = decode(packet)
            except (OSError, ValueError):
                continue
            if address == "/xinfo" and len(values) >= 3:
                found[sender[0]] = {"address": sender[0], "name": values[1], "model": values[2]}
    except OSError:
        pass
    finally:
        s.close()
    return list(found.values())
