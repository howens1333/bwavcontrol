#!/usr/bin/env python3
"""Which plan does AVControl show? (server.py plan selection, no network.)

Run from the repo root:  python3 macos/tests/test_plan_selection.py
"""
import os
import sys
import unittest
from datetime import date

os.environ.setdefault("PCO_CLIENT_ID", "test")
os.environ.setdefault("PCO_PAT", "test")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import server  # noqa: E402


def plan(pid, day, title=None, hour=17):
    """A Planning Center plan on `day` (YYYY-MM-DD). Mid-day UTC keeps the local date stable."""
    attrs = {"sort_date": f"{day}T{hour:02d}:00:00Z"}
    if title:
        attrs["title"] = title
    return {"id": pid, "attributes": attrs}


MON = date(2026, 12, 21)   # the day this was reported
PLANS = [
    plan("sun27", "2026-12-27"),
    plan("thu24", "2026-12-24", "Christmas Eve"),
    plan("sun3", "2027-01-03"),
]


def ids(result):
    return sorted(p["id"] for p in result)


class PickNextPlans(unittest.TestCase):
    def test_thursday_christmas_eve_beats_the_following_sunday(self):
        self.assertEqual(ids(server.pick_next_plans(PLANS, MON)), ["thu24"])

    def test_after_christmas_eve_it_moves_on_to_sunday(self):
        self.assertEqual(ids(server.pick_next_plans(PLANS, date(2026, 12, 25))), ["sun27"])

    def test_day_of_the_thursday_service_still_shows_it(self):
        self.assertEqual(ids(server.pick_next_plans(PLANS, date(2026, 12, 24))), ["thu24"])

    def test_ordinary_week_still_resolves_to_sunday(self):
        plans = [plan("sun", "2027-02-07"), plan("next", "2027-02-14")]
        self.assertEqual(ids(server.pick_next_plans(plans, date(2027, 2, 3))), ["sun"])

    def test_sunday_with_two_services_returns_both(self):
        plans = [plan("a", "2027-02-07", hour=15), plan("b", "2027-02-07", hour=17), plan("c", "2027-02-14")]
        self.assertEqual(ids(server.pick_next_plans(plans, date(2027, 2, 7))), ["a", "b"])

    def test_past_and_undated_plans_are_ignored(self):
        plans = [plan("old", "2026-12-14"), {"id": "x", "attributes": {}}, plan("sun27", "2026-12-27")]
        self.assertEqual(ids(server.pick_next_plans(plans, MON)), ["sun27"])

    def test_nothing_upcoming(self):
        self.assertEqual(server.pick_next_plans([plan("old", "2026-01-04")], MON), [])
        self.assertEqual(server.pick_next_plans([], MON), [])

    def test_old_function_name_still_works(self):
        self.assertIs(server.pick_sunday_plans, server.pick_next_plans)


class Labels(unittest.TestCase):
    def test_titles(self):
        self.assertEqual(server.service_name("2026-12-24"), "Service")            # Thursday
        self.assertEqual(server.service_name("2026-12-27"), "Sunday Service")     # Sunday
        self.assertEqual(server.combined_title(["Christmas Eve"], "2026-12-24"), "Christmas Eve")
        self.assertEqual(server.combined_title(["A", "B"], "2026-12-27"), "Sunday Services")
        self.assertEqual(server.combined_title(["A", "B"], "2026-12-24"), "Services")


class EndToEnd(unittest.TestCase):
    """sunday_data() and plan_page_data() with a fake Planning Center."""

    def setUp(self):
        self.real_fetch = server.fetch_all
        self.real_today = server.date

        def fake_fetch(path, included=None):
            return list(PLANS) if path.split("?")[0].endswith("/plans") else []
        server.fetch_all = fake_fetch

        class FakeDate(date):
            @classmethod
            def today(cls):
                return MON
        server.date = FakeDate

    def tearDown(self):
        server.fetch_all = self.real_fetch
        server.date = self.real_today

    def test_home_data_shows_christmas_eve(self):
        data = server.sunday_data()
        self.assertEqual(data["date"], "2026-12-24")
        self.assertEqual(data["planTitle"], "Christmas Eve")
        self.assertTrue(data["times"] and data["times"][0]["time"])

    def test_plan_page_shows_christmas_eve(self):
        data = server.plan_page_data()
        self.assertEqual((data["date"], data["planId"], data["planTitle"]), ("2026-12-24", "thu24", "Christmas Eve"))

    def test_no_plans_message(self):
        server.fetch_all = lambda path, included=None: []
        self.assertEqual(server.sunday_data()["planTitle"], "No upcoming plan found")
        self.assertEqual(server.plan_page_data()["planTitle"], "No upcoming plan found")


if __name__ == "__main__":
    unittest.main(verbosity=2)
