"""(C12.7) The clock, and his list on the game's clock.

Audit B, 16 September, with the clock of a scratch process shifted: three hours
behind, every age read "just now" and a nine-hour-old position "0 s ago"; three
hours ahead, ages were inflated and a recorder named and stamped its snapshots
three hours into the future; nothing compared the clock with the API's.  And the
daily and weekly periods of his own list were this PC's midnight and ISO week,
not the game's resets (his decision: 00:00 UTC, Monday 07:30 UTC).
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

from gw2api.clock import CLOCK_GUARD, ClockGuard, SystemClock, utc_now
from gw2api.testing import Stub

from compass import health
from compass.command import Activity, _week, today
from compass.maps import position as feed
from compass.screens import ages

from tests.test_market import MarketBase

UTC = _dt.timezone.utc


class TheGuardTests(unittest.TestCase):
    def tearDown(self) -> None:
        CLOCK_GUARD.adopt(0.0, None)

    def test_three_hours_apart_is_said_and_the_api_time_is_used(self) -> None:
        guard = ClockGuard()
        local = _dt.datetime(2026, 9, 16, 14, 58, 18, tzinfo=UTC)
        guard.note(local + _dt.timedelta(hours=3), local_time=local)
        self.assertEqual(10800.0, guard.skew_seconds)
        since = (local + _dt.timedelta(hours=3)).astimezone().strftime("%H:%M")
        self.assertEqual(f"this PC's clock is 180 minutes behind the API since {since}", guard.words())
        self.assertAlmostEqual(3 * 3600, (guard.now() - _dt.datetime.now(tz=UTC)).total_seconds(), delta=5)

    def test_within_five_minutes_nothing_changes(self) -> None:
        guard = ClockGuard()
        local = _dt.datetime(2026, 9, 16, 14, 58, tzinfo=UTC)
        guard.note(local + _dt.timedelta(minutes=4), local_time=local)
        self.assertEqual(0.0, guard.skew_seconds)
        self.assertEqual("", guard.words())

    def test_ahead_of_the_api_is_said_that_way_round(self) -> None:
        guard = ClockGuard()
        local = _dt.datetime(2026, 9, 16, 14, 58, tzinfo=UTC)
        guard.note(local - _dt.timedelta(days=1), local_time=local)
        self.assertTrue(guard.words().startswith("this PC's clock is 1,440 minutes ahead of the API since "),
                        guard.words())

    def test_every_api_answer_feeds_the_guard(self) -> None:
        from gw2api import Config, GW2Client
        from gw2api.testing import FakeTransport

        transport = FakeTransport()
        three_hours = _dt.datetime.now(tz=UTC) + _dt.timedelta(hours=3)
        transport.respond("/v2/build", body={"id": 1}, headers={"Date": format_datetime(three_hours, usegmt=True)})
        client = GW2Client(config=Config(), transport=transport, clock=SystemClock())
        client.fetch("build", use_cache=False)
        self.assertAlmostEqual(10800, CLOCK_GUARD.skew_seconds, delta=5)
        self.assertAlmostEqual(3 * 3600, (utc_now() - _dt.datetime.now(tz=UTC)).total_seconds(), delta=5)


class TheRecorderStampsOnTheApiClockTests(MarketBase):
    def tearDown(self) -> None:
        CLOCK_GUARD.adopt(0.0, None)

    def test_a_snapshot_is_named_and_stamped_by_the_api_s_time(self) -> None:
        from compass.market import MarketRecorder

        CLOCK_GUARD.adopt(3 * 3600.0, _dt.datetime.now(tz=UTC))
        recorder = MarketRecorder(self.client, self.settings, watchlist=self.watchlist, clock=SystemClock())
        run = recorder.run_job(recorder.jobs["prices"])
        api_now = utc_now()
        name = Path(run.output).name
        stamp = _dt.datetime.strptime(f"{Path(run.output).parent.name} {name[:6]}", "%Y-%m-%d %H%M%S").replace(tzinfo=UTC)
        self.assertLess(abs((api_now - stamp).total_seconds()), 60, f"{name} is named by the API's time")
        from compass.archive import read_snapshot

        header, rows, trailer = read_snapshot(Path(run.output))
        started = _dt.datetime.fromisoformat(header["started_at"])
        self.assertLess(abs((api_now - started).total_seconds()), 60)
        self.assertTrue(header["started_at"].endswith("+00:00"), "records stay UTC")
        said = recorder.health_payload()["clock"]
        self.assertTrue(said["words"].startswith("this PC's clock is 180 minutes behind the API since "), said)


class NoAgeIsNegativeTests(unittest.TestCase):
    def test_a_stamp_ahead_of_this_pc_reads_ahead(self) -> None:
        now = _dt.datetime(2026, 9, 16, 12, 0, tzinfo=UTC)
        later = now + _dt.timedelta(hours=3)
        clock = later.astimezone().strftime("%H:%M")
        self.assertEqual(f"at {clock} (ahead of this PC's clock)", health.ago(later.isoformat(), now))
        self.assertEqual(f"prices at {clock} (ahead of this PC's clock)", ages.when(later.isoformat(), now))
        self.assertEqual("just now", health.ago((now - _dt.timedelta(seconds=30)).isoformat(), now))

    def test_the_position_says_ahead_too(self) -> None:
        later = utc_now() + _dt.timedelta(hours=9)
        where = feed.Position.from_payload(
            {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1206, "x": 1.0, "z": 2.0},
            arrived_at=later.isoformat())
        clause = feed.health_clause(where, "Mistlock Sanctuary", utc_now())
        self.assertTrue(clause.endswith(f"at {later.astimezone():%H:%M} (ahead of this PC's clock)"), clause)
        self.assertNotIn("0 s ago", clause)

    def test_the_health_window_shows_the_clock_line_on_the_recorder_row(self) -> None:
        from tests.compass_support import make_settings, temp_root
        from compass.processes import Running

        root = temp_root()
        settings = make_settings(root)
        folder = Path(settings.storage.state_directory) / "market"
        folder.mkdir(parents=True)
        now = _dt.datetime.now(tz=UTC)
        said = "this PC's clock is 180 minutes behind the API since 17:58"
        (folder / "market-health.json").write_text(json.dumps({
            "checked_at": now.isoformat(), "jobs": {},
            "clock": {"skew_seconds": 0, "since": None, "words": said}}), encoding="utf-8")
        (folder / "recorder.pid").write_text("TEST pid=1 run\n", encoding="utf-8")
        with mock.patch.object(health, "look_at", return_value=Running(1, now, 60.0)):
            row = health._recorder_row(settings, now).to_dict()
        self.assertEqual(said, row["notes"][0])


class HisListOnTheGamesClockTests(unittest.TestCase):
    def test_the_daily_turns_over_at_midnight_utc_not_at_this_pc_s_midnight(self) -> None:
        # 23:30 on the 15th in New York is 03:30 on the 16th in UTC: the game's
        # day has already turned over, whatever this PC's calendar says.
        before = _dt.datetime(2026, 9, 15, 23, 59, 59, tzinfo=UTC)
        after = _dt.datetime(2026, 9, 16, 0, 0, 0, tzinfo=UTC)
        self.assertEqual("2026-09-15", today(before))
        self.assertEqual("2026-09-16", today(after))
        new_york = _dt.timezone(_dt.timedelta(hours=-4))
        self.assertEqual("2026-09-16", today(_dt.datetime(2026, 9, 15, 23, 30, tzinfo=new_york)))
        tokyo = _dt.timezone(_dt.timedelta(hours=9))
        self.assertEqual("2026-09-15", today(_dt.datetime(2026, 9, 16, 8, 30, tzinfo=tokyo)))

    def test_the_weekly_turns_over_on_monday_at_seven_thirty_utc(self) -> None:
        monday = _dt.datetime(2026, 9, 21, tzinfo=UTC)          # a Monday
        self.assertEqual(0, monday.weekday())
        just_before = monday + _dt.timedelta(hours=7, minutes=29, seconds=59)
        at_reset = monday + _dt.timedelta(hours=7, minutes=30)
        self.assertNotEqual(_week(just_before), _week(at_reset))
        # Local Monday midnight in New York is Monday 04:00 UTC: still last week.
        self.assertEqual(_week(just_before), _week(monday + _dt.timedelta(hours=4)))
        self.assertEqual(_week(at_reset), _week(monday + _dt.timedelta(days=6, hours=23)))

    def test_a_tick_lasts_until_the_game_s_reset(self) -> None:
        activity = Activity(id="a", what="Tequatl", cadence="daily")
        evening = _dt.datetime(2026, 9, 16, 23, 0, tzinfo=UTC)
        activity.ticks.append(activity.period(evening))
        self.assertTrue(activity.ticked(evening + _dt.timedelta(minutes=59)))
        self.assertFalse(activity.ticked(evening + _dt.timedelta(hours=1)), "gone at 00:00 UTC")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
