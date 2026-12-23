"""Sound level from the Galaxy Audio CM170: live reading, recordings, history.

The meter is plugged into any Mac running Control or Control Server, which sends
its readings here (devices.py). This is the recording side of the old CM170
Meter app, with the same rules and the same database layout, so its recordings
can be brought over (PUT /api/spl/import):

  * One recording at a time. One reading every 5 seconds, saved at once.
  * Only real readings are saved. With no meter there is a gap, never a guess.
  * A scheduled recording ends when its window does. A manual one ends only when
    someone stops it, and the schedule doesn't start a second one beside it.
  * Stopping during a window keeps the schedule quiet for the rest of it.
  * After a restart of under 2 minutes, a recording carries on where it was.
    After a longer gap it is closed at its last reading.
"""
import csv
import io
import json
import math
import os
import sqlite3
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pin

FILE = os.path.join(os.environ.get("AVCONTROL_DATA_DIR") or os.path.dirname(os.path.abspath(__file__)), "sound.sqlite")
SAMPLE_SECONDS = 5
FRESH_SECONDS = 5               # an older reading is no reading
RESUME_SECONDS = 120
MAX_IMPORT = 300 * 1024 * 1024
STATES = ("live", "connecting", "disconnected", "notResponding", "accessDenied", "error", "busy")
# Sunday 6 AM to 1 PM. Weekday 1 is Sunday, times are minutes after midnight.
SCHEDULE = {"enabled": True, "weekday": 1, "startMinutes": 360, "endMinutes": 780}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS recordings(
    id TEXT PRIMARY KEY NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('manual','scheduled')),
    start_ts REAL NOT NULL,
    end_ts REAL);
CREATE TABLE IF NOT EXISTS samples(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recording_id TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    ts REAL NOT NULL,
    db_tenths INTEGER NOT NULL,
    weighting TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS samples_by_recording ON samples(recording_id, ts);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_recording ON recordings((1)) WHERE end_ts IS NULL;
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL);
"""


# ---------- the live reading ----------

_meters = {}                    # link -> {"status", "reading", "at"}
_meter_lock = threading.Lock()
_owner = None


def _fresh(meter, now):
    return meter is not None and meter["status"] == "live" and meter["reading"] is not None and now - meter["at"] <= FRESH_SECONDS


def report(link, message):
    """What a Mac says about its meter: a status, with a reading if it has one."""
    global _owner
    status = message.get("status") if message.get("status") in STATES else "error"
    level = message.get("db")
    now = time.monotonic()
    with _meter_lock:
        meter = _meters.setdefault(link, {"status": status, "reading": None, "at": 0.0})
        meter["status"] = status
        if status != "live":
            meter["reading"] = None
        elif isinstance(level, (int, float)) and not isinstance(level, bool) and 0 <= level <= 200:
            meter["reading"] = {"db": round(float(level), 1),
                                "weighting": "C" if message.get("weighting") == "C" else "A",
                                "speed": "SLOW" if message.get("speed") == "SLOW" else "FAST",
                                "over": message.get("over") is True, "under": message.get("under") is True,
                                "simulated": message.get("simulated") is True}
            meter["at"] = now
            if not _fresh(_meters.get(_owner), now):
                _owner = link   # the first meter keeps its place until it stops


def gone(link):
    with _meter_lock:
        _meters.pop(link, None)


def owner():
    with _meter_lock:
        return _owner if _fresh(_meters.get(_owner), time.monotonic()) else None


def reading():
    with _meter_lock:
        meter = _meters.get(_owner)
        return meter["reading"] if _fresh(meter, time.monotonic()) else None


def _status():
    """(status word, name of the Mac it's about)"""
    now = time.monotonic()
    with _meter_lock:
        if _fresh(_meters.get(_owner), now):
            return "live", _owner.name
        said = [("stale" if m["status"] == "live" else m["status"], link.name) for link, m in _meters.items()]
    order = ["busy", "accessDenied", "stale", "notResponding", "error", "connecting", "disconnected"]
    return min(said or [("disconnected", None)], key=lambda pair: order.index(pair[0]))


# ---------- recording ----------

class Recorder:
    def __init__(self, path, clock=time.time, level=reading):
        self.clock, self.level = clock, level
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=5)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(_SCHEMA)
        self.active = None      # {"id", "kind", "start", "until", "count", "next"}
        self.error = None
        self._finished = {}     # id -> its numbers, once they can't change
        self.schedule = dict(SCHEDULE)
        try:
            self.schedule = self._clean(json.loads(self._setting("schedule") or "{}"))
        except ValueError:
            pass
        self.quiet = float(self._setting("suppressedWindowStart") or 0)
        self._recover()

    def _setting(self, key):
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _save_setting(self, key, value):
        self.db.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    @staticmethod
    def _clean(given):
        """A schedule made only of valid values; anything missing keeps its default."""
        if not isinstance(given, dict):
            raise ValueError
        new = {key: given.get(key, default) for key, default in SCHEDULE.items()}
        numbers = (new["weekday"], new["startMinutes"], new["endMinutes"])
        if not isinstance(new["enabled"], bool) or not all(type(n) is int for n in numbers):
            raise ValueError
        if not (1 <= numbers[0] <= 7 and 0 <= numbers[1] < numbers[2] <= 1439):
            raise ValueError
        return new

    def _window_on(self, day):
        """That day's (start, end), or None. Wall-clock times, so it follows daylight saving."""
        if day.isoweekday() % 7 + 1 != self.schedule["weekday"]:
            return None
        at = lambda minutes: datetime(day.year, day.month, day.day, minutes // 60, minutes % 60).timestamp()
        return at(self.schedule["startMinutes"]), at(self.schedule["endMinutes"])

    def window(self, now):
        found = self._window_on(datetime.fromtimestamp(now))
        return found if found and found[0] <= now < found[1] else None

    def next_start(self, now):
        if not self.schedule["enabled"]:
            return None
        today = datetime.fromtimestamp(now).replace(hour=12)
        starts = [self._window_on(today + timedelta(days=n)) for n in range(8)]
        return next((s[0] for s in starts if s and s[0] > now), None)

    def _recover(self):
        now, window = self.clock(), self.window(self.clock())
        for identifier, kind, start in self.db.execute(
                "SELECT id, kind, start_ts FROM recordings WHERE end_ts IS NULL").fetchall():
            last, count = self.db.execute("SELECT MAX(ts), COUNT(*) FROM samples WHERE recording_id = ?", (identifier,)).fetchone()
            last = max(last or start, start)
            in_time = kind == "manual" or (self.schedule["enabled"] and window and window[0] <= start)
            if now - last < RESUME_SECONDS and in_time:
                self.active = {"id": identifier, "kind": kind, "start": start, "count": count, "next": now,
                               "until": window[1] if kind == "scheduled" else None}
            else:
                self.db.execute("UPDATE recordings SET end_ts = ? WHERE id = ?", (last, identifier))

    def _begin(self, kind, now, until=None):
        identifier = str(uuid.uuid4()).upper()
        self.db.execute("INSERT INTO recordings VALUES(?,?,?,NULL)", (identifier, kind, now))
        self.active = {"id": identifier, "kind": kind, "start": now, "count": 0, "next": now, "until": until}

    def _end(self, at):
        self.db.execute("UPDATE recordings SET end_ts = ? WHERE id = ?", (max(at, self.active["start"]), self.active["id"]))
        self.active = None

    def tick(self):
        with self.lock:
            now = self.clock()
            try:
                if self.active and self.active["until"] and now >= self.active["until"]:
                    self._end(self.active["until"])
                window = self.window(now) if self.schedule["enabled"] and not self.active else None
                if window and abs(window[0] - self.quiet) >= 1:
                    self._begin("scheduled", now, window[1])
                level = self.level() if self.active and now >= self.active["next"] else None
                if level:
                    self.db.execute("INSERT INTO samples(recording_id, ts, db_tenths, weighting) VALUES(?,?,?,?)",
                                    (self.active["id"], now, round(level["db"] * 10), level["weighting"]))
                    self.active["count"] += 1
                    late = now - self.active["next"] > 0.5
                    self.active["next"] = (now if late else self.active["next"]) + SAMPLE_SECONDS
                self.error = None
            except sqlite3.Error as exc:
                if not self.error:
                    print("Sound level recording error:", exc)
                self.error = "The sound level recording can't be saved on the server."

    def run(self):
        while True:
            self.tick()
            time.sleep(0.25)

    def start(self):
        with self.lock:
            if not self.active:
                self._begin("manual", self.clock())
        self.tick()

    def stop(self):
        with self.lock:
            now = self.clock()
            if self.active:
                self._end(now)
                window = self.window(now)
                if window:
                    self.quiet = window[0]
                    self._save_setting("suppressedWindowStart", str(window[0]))

    def set_schedule(self, given):
        with self.lock:
            new = self._clean({**self.schedule, **given})
            if new == self.schedule:
                return
            self.schedule = new
            self._save_setting("schedule", json.dumps(new))
            self.quiet = 0
            self._save_setting("suppressedWindowStart", "0")
            if self.active and self.active["kind"] == "scheduled":
                window = self.window(self.clock()) if new["enabled"] else None
                if window:
                    self.active["until"] = window[1]
                else:
                    self._end(self.clock())

    def state(self):
        with self.lock:
            now = self.clock()
            active = self.active and {"id": self.active["id"], "kind": self.active["kind"], "start": self.active["start"],
                                      "seconds": now - self.active["start"], "count": self.active["count"]}
            return {"active": active, "schedule": self.schedule, "next": self.next_start(now), "error": self.error}

    # ---------- history ----------

    def samples(self, identifier):
        return self.db.execute("SELECT ts, db_tenths, weighting FROM samples WHERE recording_id = ? ORDER BY ts, id",
                               (identifier,)).fetchall()

    def _describe(self, row):
        identifier, kind, start, end = row
        known = self._finished.get(identifier)
        if known:
            return known
        numbers = {"id": identifier, "kind": kind, "start": start, "end": end,
                   "seconds": max(0, (end or self.clock()) - start), **statistics(self.samples(identifier))}
        if end:
            self._finished[identifier] = numbers
        return numbers

    def history(self):
        with self.lock:
            rows = self.db.execute("SELECT id, kind, start_ts, end_ts FROM recordings ORDER BY start_ts DESC").fetchall()
            return [self._describe(row) for row in rows]

    def find(self, identifier):
        with self.lock:
            row = self.db.execute("SELECT id, kind, start_ts, end_ts FROM recordings WHERE id = ?", (identifier,)).fetchone()
            return self._describe(row) if row else None

    def bring_in(self, path):
        """Copies finished recordings from a CM170 Meter database. Ones already
        here are left alone, so doing it twice changes nothing."""
        old = sqlite3.connect("file:" + path.replace("?", "%3f").replace("#", "%23") + "?mode=ro", uri=True)
        added = 0
        try:
            if old.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("damaged")
            for identifier, kind, start, end in old.execute("SELECT id, kind, start_ts, end_ts FROM recordings").fetchall():
                identifier, start = str(identifier).upper(), float(start)
                rows = [(identifier, float(ts), int(level), "C" if weighting == "C" else "A") for ts, level, weighting in
                        old.execute("SELECT ts, db_tenths, weighting FROM samples WHERE recording_id = ? ORDER BY ts, id", (identifier,))]
                last = rows[-1][1] if rows else start
                if end is None and self.clock() - last < 86400:
                    continue    # still going in the old app
                uuid.UUID(identifier)
                with self.lock:
                    if self.db.execute("SELECT 1 FROM recordings WHERE id = ?", (identifier,)).fetchone():
                        continue
                    self.db.execute("BEGIN")
                    try:
                        self.db.execute("INSERT INTO recordings VALUES(?,?,?,?)",
                                        (identifier, "manual" if kind == "manual" else "scheduled", start, float(end) if end else last))
                        self.db.executemany("INSERT INTO samples(recording_id, ts, db_tenths, weighting) VALUES(?,?,?,?)", rows)
                        self.db.execute("COMMIT")
                    except BaseException:
                        self.db.execute("ROLLBACK")
                        raise
                added += 1
        finally:
            old.close()
        return added


def statistics(samples):
    """`leq` is the energy average; `mean` is the plain average of the readings."""
    levels = sorted(row[1] for row in samples)
    count = len(levels)
    if not count:
        return {"count": 0, "mean": None, "median": None, "max": None, "min": None, "leq": None, "weighting": None}
    weightings = {row[2] for row in samples}
    middle = (levels[(count - 1) // 2] + levels[count // 2]) / 20
    leq = 10 * math.log10(sum(10 ** (level / 100) for level in levels) / count)
    return {"count": count, "mean": round(sum(levels) / count / 10, 2), "median": round(middle, 2), "max": levels[-1] / 10,
            "min": levels[0] / 10, "leq": round(leq, 2), "weighting": weightings.pop() if len(weightings) == 1 else "mixed"}


def points(samples, most=600):
    """[seconds from the first reading, average, highest] for a chart of up to `most` points."""
    if not samples:
        return []
    first, width = samples[0][0], max(SAMPLE_SECONDS, (samples[-1][0] - samples[0][0]) / most)
    groups = {}
    for ts, level, _ in samples:
        groups.setdefault(int((ts - first) / width), []).append(level)
    return [[round(slot * width, 1), round(10 * math.log10(sum(10 ** (v / 100) for v in levels) / len(levels)), 1), max(levels) / 10]
            for slot, levels in sorted(groups.items())]


def as_csv(record, samples):
    """Readings in columns A-B, the summary beside them in D-E."""
    stamp = lambda ts: datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    number = lambda value, digits: "" if value is None else f"{value:.{digits}f}"
    seconds = round(record["seconds"])
    weighting = record["weighting"]
    summary = [("Recording date", stamp(record["start"])[:10]), ("Recording type", record["kind"].title()),
               ("Start", stamp(record["start"])), ("End", stamp(record["end"]) if record["end"] else "In progress"),
               ("Duration (h:mm:ss)", f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"),
               ("Reading count", str(record["count"])), ("Average dB (Leq, by energy)", number(record["leq"], 2)),
               ("Mean dB (plain average)", number(record["mean"], 2)), ("Median dB", number(record["median"], 1)),
               ("Maximum dB", number(record["max"], 1)), ("Minimum dB", number(record["min"], 1)),
               ("Frequency weighting", "" if not weighting else "Mixed" if weighting == "mixed" else "dB" + weighting)]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Timestamp", "dB Reading", "", "Summary", "Value"])
    for i in range(max(len(samples), len(summary))):
        left = [stamp(samples[i][0]), f"{samples[i][1] / 10:.1f}"] if i < len(samples) else ["", ""]
        writer.writerow(left + [""] + list(summary[i] if i < len(summary) else ("", "")))
    return out.getvalue()


# ---------- the web side ----------

_recorder = None


def start():
    """Called once, when the server starts."""
    global _recorder
    try:
        _recorder = Recorder(FILE)
    except (sqlite3.Error, OSError) as exc:
        print("Sound level recordings are unavailable:", exc)
        return
    threading.Thread(target=_recorder.run, daemon=True, name="sound-recorder").start()


def snapshot():
    """The same fields as CM170 Meter's /api/current, plus where the meter is."""
    status, name = _status()
    now = reading() if status == "live" else None
    return {"status": status, "source": name, "connected": status == "live", "available": now is not None,
            "decibels": now and now["db"], "weighting": now and now["weighting"], "unit": now and "dB" + now["weighting"],
            "timeWeighting": now and now["speed"], "overRange": bool(now and now["over"]), "underRange": bool(now and now["under"]),
            "simulated": bool(now and now["simulated"]),
            "recorder": _recorder.state() if _recorder else None}


def _file(handler, data, kind, name):
    handler._api = True
    handler.send_response(200)
    handler.send_header("Content-Type", kind)
    handler.send_header("Content-Disposition", f'attachment; filename="{name}"')
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def get(handler, path):
    if path != "/api/spl" and not path.startswith("/api/spl/"):
        return False
    if path == "/api/spl":
        handler.send_json(200, snapshot())
        return True
    if not _recorder:
        handler.send_json(503, {"message": "Recordings are unavailable on the server."})
        return True
    if path == "/api/spl/history":
        handler.send_json(200, {"recordings": _recorder.history()})
        return True
    record = _recorder.find((parse_qs(urlparse(handler.path).query).get("id") or [""])[0])
    if not record or path not in ("/api/spl/recording", "/api/spl/csv"):
        handler.send_json(404, {"message": "That recording isn't here."})
        return True
    with _recorder.lock:
        samples = _recorder.samples(record["id"])
    if path == "/api/spl/csv":
        name = datetime.fromtimestamp(record["start"]).strftime("Sound level %Y-%m-%d %H.%M.csv")
        _file(handler, as_csv(record, samples).encode(), "text/csv; charset=utf-8", name)
    else:
        handler.send_json(200, dict(record, points=points(samples)))
    return True


def _read(handler, most):
    length = int(handler.headers.get("Content-Length", "0"))
    if not 0 < length <= most:
        handler.close_connection = True
        raise ValueError
    return length


def post(handler, path):
    if path not in ("/api/spl/start", "/api/spl/stop", "/api/spl/schedule"):
        return False
    if handler.headers.get("X-AVControl") != "1":     # see devices.post
        handler.close_connection = True
        handler.send_json(403, {"message": "Not allowed."})
        return True
    if not pin.allow(handler):
        return True
    if not _recorder:
        handler.send_json(503, {"message": "Recordings are unavailable on the server."})
        return True
    try:
        if path == "/api/spl/start":
            _recorder.start()
        elif path == "/api/spl/stop":
            _recorder.stop()
        else:
            given = json.loads(handler.rfile.read(_read(handler, 2000)))
            if not isinstance(given, dict):
                raise ValueError
            _recorder.set_schedule(given)
        handler.send_json(200, snapshot())
    except ValueError:
        handler.send_json(400, {"message": "The end has to be later than the start, on the same day."})
    except sqlite3.Error as exc:
        print("Sound level recording error:", exc)
        handler.send_json(500, {"message": "That couldn't be saved on the server."})
    return True


def import_old(handler, trusted):
    """PUT /api/spl/import: a CM170 Meter database, from its Mac or from the page."""
    if not trusted and not pin.allow(handler):
        return
    temporary = None
    try:
        left = _read(handler, MAX_IMPORT)
        with tempfile.NamedTemporaryFile(prefix="cm170-", suffix=".sqlite", delete=False) as out:
            temporary = out.name
            while left:
                chunk = handler.rfile.read(min(left, 1 << 20))
                if not chunk:
                    raise ConnectionError("upload ended early")
                left -= len(chunk)
                out.write(chunk)
        if not _recorder:
            handler.send_json(503, {"message": "Recordings are unavailable on the server."})
            return
        added = _recorder.bring_in(temporary)
        if added:
            print(f"Sound level: brought in {added} recordings from CM170 Meter")
        handler.send_json(200, {"added": added})
    except (sqlite3.Error, ValueError, TypeError, OverflowError):
        handler.send_json(400, {"message": "That isn't a CM170 Meter recordings file."})
    except OSError:
        handler.close_connection = True
        handler.send_json(500, {"message": "The recordings couldn't be saved on the server."})
    finally:
        for name in (temporary, temporary and temporary + "-wal", temporary and temporary + "-shm"):
            if name and os.path.exists(name):
                os.unlink(name)
