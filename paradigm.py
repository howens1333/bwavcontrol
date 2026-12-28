"""Turns on presets of an ETC Paradigm lighting processor (P-ACP) over the network.

Uses the requests its own web page (control.html) makes, so nothing has to be
set up in ETC's software. Only one of them changes anything: preset_activate.
Never sent: preset_record, which overwrites a preset, and the macros.

The wall panels keep working, and what they do shows up here too.
"""
import http.client
import json
import re
import threading
import time

EVERY = 2.0                     # seconds between questions
MISSES = 3                      # unanswered questions before it counts as down
# "Altered" is also on: a level differs from the recording. Some presets say so at once.
ON = ("Activated", "Altered")


def read_json(text):
    """The processor writes object keys that are numbers without quotes."""
    return json.loads(re.sub(r"([{,]\s*)(\d+)(\s*:)", r'\1"\2"\3', text))


class Lights:
    def __init__(self):
        self.host, self.port = "", 80
        self.online = None      # None until the first answer or enough misses
        self.presets = []       # [{"id", "name"}] as the processor has them
        self._on = {}
        self._misses = 0
        self._lock = threading.RLock()
        self._wake = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def connect(self, host, port=80):
        with self._lock:
            self.host, self.port = host, port
            self.online, self.presets, self._on, self._misses = None, [], {}, 0
        self._wake.set()

    def is_on(self, preset):
        return bool(self._on.get(preset))

    def _get(self, path, numbers=False):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=3)
        try:
            connection.request("GET", path, headers={"Cache-Control": "no-cache"})
            reply = connection.getresponse()
            text = reply.read(200000).decode("utf-8", "replace")
            if reply.status != 200:
                raise ValueError("answered %d" % reply.status)
            return read_json(text) if numbers else json.loads(text)
        finally:
            connection.close()

    def _ask(self):
        host = self.host
        if not host:
            return
        try:
            presets = None
            if not self.presets or not self.online:
                presets = [{"id": p["id"], "name": str(p["name"])} for p in self._get("/get/presets") if type(p["id"]) is int]
            states = {int(k): v in ON for k, v in self._get("/get/control_status", True)["presets"].items()}
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
            with self._lock:
                if host != self.host:
                    return
                self._misses += 1
                if self._misses >= MISSES and self.online is not False:
                    print("Lights: not answering:", repr(exc))
                    self.online = False
            return
        with self._lock:
            if host != self.host:
                return
            if not self.online:
                print("Lights: connected")
            if presets is not None:
                self.presets = presets
            self.online, self._on, self._misses = True, states, 0

    def _run(self):
        while True:
            self._wake.wait(EVERY)
            self._wake.clear()
            try:
                self._ask()
            except Exception as exc:            # one odd answer must never end this
                print("Lights error:", repr(exc))

    def activate(self, preset):
        """'ok', 'refused' (it answered, but the preset isn't on) or 'down'."""
        result = "down"
        for _ in range(2):                      # turning on what is already on is harmless
            try:
                self._get("/do/preset_activate?id=%d&on=1" % preset)
                time.sleep(0.25)                # its own page waits 0.2 before looking
                state = self._get("/get/preset_status?id=%d" % preset)["state"]
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
                continue
            if state in ON:
                self._ask()
                return "ok"
            result = "refused"
        return result
