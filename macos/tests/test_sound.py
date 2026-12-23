"""Sound level recording rules (spl.py), with a pretend clock and meter."""
import math
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime

os.environ["TZ"] = "America/Chicago"
time.tzset()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import spl


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()


class RecorderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "sound.sqlite")
        self.opened = []
        self.addCleanup(lambda: [r.db.close() for r in self.opened])
        self.now, self.level = at("2026-12-26 12:00:00"), {"db": 80.0, "weighting": "A"}     # a Saturday
        self.r = self.open()

    def open(self):
        self.opened.append(spl.Recorder(self.path, clock=lambda: self.now, level=lambda: self.level))
        return self.opened[-1]

    def go(self, until, step=1.0):
        until = at(until) if isinstance(until, str) else until
        while self.now < until:
            self.now = min(until, self.now + step)
            self.r.tick()

    def test_sunday_records_itself(self):
        self.go("2026-12-27 05:59:59", 600)
        self.assertIsNone(self.r.active)
        self.assertEqual(self.r.next_start(self.now), at("2026-12-27 06:00:00"))
        self.go("2026-12-27 06:01:00")
        self.assertEqual((self.r.active["kind"], self.r.active["count"]), ("scheduled", 13))
        self.go("2026-12-27 13:00:01", 5)
        self.assertIsNone(self.r.active)
        record = self.r.history()[0]
        self.assertEqual((record["start"], record["end"]), (at("2026-12-27 06:00:00"), at("2026-12-27 13:00:00")))
        self.assertEqual(self.r.next_start(self.now), at("2027-01-03 06:00:00"))

    def test_daylight_saving_keeps_the_clock_time(self):
        self.now = at("2027-03-13 12:00:00")
        self.assertEqual(datetime.fromtimestamp(self.r.next_start(self.now)).strftime("%m-%d %H:%M"), "03-14 06:00")

    def test_starting_late_still_records(self):
        self.now = at("2026-12-27 08:30:00")
        self.r.tick()
        self.assertEqual(self.r.active["until"], at("2026-12-27 13:00:00"))

    def test_stopping_keeps_that_window_quiet_even_after_a_restart(self):
        self.now = at("2026-12-27 08:00:00")
        self.r.tick()
        self.r.stop()
        self.go("2026-12-27 08:10:00", 30)
        self.assertIsNone(self.r.active)
        self.r = self.open()
        self.r.tick()
        self.assertIsNone(self.r.active)
        self.go("2027-01-03 06:00:01", 900)
        self.assertEqual(self.r.active["kind"], "scheduled")

    def test_manual_runs_through_the_window(self):
        self.now = at("2026-12-27 05:55:00")
        self.r.start()
        self.go("2026-12-27 13:05:00", 5)
        self.assertEqual(self.r.active["kind"], "manual")
        self.assertEqual(len(self.r.history()), 1)

    def test_no_meter_leaves_a_gap(self):
        self.r.start()
        self.go(self.now + 10)
        self.level = None
        self.go(self.now + 60)
        self.level = {"db": 90.0, "weighting": "A"}
        self.go(self.now + 10)
        times = [row[0] for row in self.r.samples(self.r.active["id"])]
        self.assertGreater(max(b - a for a, b in zip(times, times[1:])), 50)

    def test_a_short_restart_carries_on(self):
        for kind, moment in (("scheduled", "2026-12-27 08:00:00"), ("manual", "2026-12-28 08:00:00")):
            self.now = at(moment)
            self.r.tick() if kind == "scheduled" else self.r.start()
            self.go(self.now + 60)
            was = self.r.active["id"]
            self.now += 30
            self.r = self.open()
            self.assertEqual((self.r.active["id"], self.r.active["kind"]), (was, kind))
            self.r.stop()

    def test_a_long_restart_closes_it_at_the_last_reading(self):
        self.r.start()
        self.go(self.now + 60)
        last = self.now
        self.now += 600
        self.r = self.open()
        self.assertIsNone(self.r.active)
        self.assertEqual(self.r.history()[0]["end"], last)

    def test_changing_the_schedule(self):
        self.now = at("2026-12-27 08:00:00")
        self.r.tick()
        self.r.set_schedule({"endMinutes": 540})
        self.go("2026-12-27 09:00:01", 5)
        self.assertIsNone(self.r.active)
        self.r.set_schedule({"enabled": False})
        self.assertIsNone(self.r.next_start(self.now))
        self.assertFalse(self.open().schedule["enabled"])
        for bad in ({"startMinutes": 900}, {"weekday": 9}, {"enabled": "yes"}, {"endMinutes": 1e3}):
            self.assertRaises(ValueError, self.r.set_schedule, bad)

    def test_numbers(self):
        got = spl.statistics([(0, 800, "A"), (5, 900, "A"), (10, 700, "A"), (15, 800, "A")])
        self.assertEqual((got["count"], got["mean"], got["median"], got["max"], got["min"]), (4, 80.0, 80.0, 90.0, 70.0))
        self.assertAlmostEqual(got["leq"], 10 * math.log10((2 * 1e8 + 1e9 + 1e7) / 4), places=2)
        self.assertEqual(spl.points([(i * 5, 800, "A") for i in range(5000)])[-1][1], 80.0)
        self.assertLessEqual(len(spl.points([(i * 5, 800, "A") for i in range(5000)])), 601)

    def test_csv(self):
        self.r.start()
        self.go(self.now + 12)
        self.r.stop()
        record = self.r.history()[0]
        lines = spl.as_csv(record, self.r.samples(record["id"])).splitlines()
        self.assertEqual(lines[0], "Timestamp,dB Reading,,Summary,Value")
        self.assertEqual(lines[1], "2026-12-26 12:00:00,80.0,,Recording date,2026-12-26")
        self.assertEqual(lines[5], ",,,Duration (h:mm:ss),0:00:12")

    def test_old_recordings_come_over_once(self):
        old_path = self.path + ".old"
        old = sqlite3.connect(old_path)
        old.executescript(spl._SCHEMA)
        one, going = "11111111-2222-4333-8444-555555555555", "21111111-2222-4333-8444-555555555555"
        old.execute("INSERT INTO recordings VALUES(?,'scheduled',?,?)", (one, self.now - 9000, self.now - 5000))
        old.execute("INSERT INTO recordings VALUES(?,'manual',?,NULL)", (going, self.now - 60))
        old.executemany("INSERT INTO samples(recording_id, ts, db_tenths, weighting) VALUES(?,?,?,'C')",
                        [(one, self.now - 9000 + n * 5, 850 + n) for n in range(10)])
        old.commit()
        old.close()
        self.assertEqual((self.r.bring_in(old_path), self.r.bring_in(old_path)), (1, 0))
        record = self.r.history()[0]
        self.assertEqual((record["id"], record["count"], record["max"], record["weighting"]), (one, 10, 85.9, "C"))
        with open(old_path, "wb") as f:
            f.write(b"not a database, not at all" * 99)
        self.assertRaises(sqlite3.Error, self.r.bring_in, old_path)


if __name__ == "__main__":
    unittest.main()
