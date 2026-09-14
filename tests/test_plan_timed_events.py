"""A plan line that waits for the game's clock.

Some steps are not open-ended and are not gated by a daily reset either: they
happen at half past ten, and again two hours later.  "pace not measured yet" is
the wrong answer for one of those, and so is a duration - the owner cut every
"16 minutes" from every event line and appointment row on 2026-09-13.  What a
line of this kind says is when the next window opens and where to go.

No project on his account needs a timed event today, so the plan that does is
seeded here.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.account import AccountState, AreaStatus
from compass.graph import Graph
from compass.projects import PlanBuilder, Project, ProjectStore
from compass.projects.earned import Earned, EarnedTable
from compass.projects.plan import READY
from compass.screens import command
from compass.sources.estreya import how_often, next_window, when_words, where_words

from tests.compass_support import temp_root
from tests.test_projects_plan import NOW, build_world

#: The schedule's own row for the Chak Gerent, as it stands in the loaded file
#: on this machine: offset 02:30 from the daily reset, every two hours, in
#: Tangled Depths, at the Ley-Line Confluence waypoint.
CHAK = {"name": "Chak Gerent", "offset": "02:30", "repeat": "02:00", "duration": 16,
        "location": "Tangled Depths", "waypoint": "[&BPUHAAA=]"}


def a_plan(events, now, *, item="Gift of Battle", activity="Chak Gerent"):
    """A plan with one earn line pointing at a scheduled event."""
    root = temp_root()
    ref, market = build_world(root)
    account = AccountState()
    account.areas["holdings"] = AreaStatus("holdings", True)
    account.holdings_loaded = True
    earned = EarnedTable([Earned(item=item, activity=activity, confirmed=True)])
    return PlanBuilder(graph=Graph(ref, market, account), earned=earned,
                       events=events, now=now).build(Project(name="Aurora", item_id=5))


class ALineThatWaitsForAClockTests(unittest.TestCase):
    def line(self, now):
        plan = a_plan({"Chak Gerent": CHAK}, now)
        return next(l for l in plan.lines if l.step == "Gift of Battle"), plan

    def test_with_no_schedule_the_line_is_unchanged(self) -> None:
        """A machine without the schedule knows nothing is on at a set time,
        which is not the same as inventing a time for it."""
        plan = a_plan({}, NOW)
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertNotIn("next at", line.time)
        self.assertEqual("", line.start_now_at)

    def test_the_line_says_when_the_next_window_opens(self) -> None:
        # 12:00 UTC: the windows are at 02:30 and every two hours, so the next
        # one opens at 12:30.
        line, _ = self.line(_dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc))
        start = next_window(CHAK, _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc))[0]
        self.assertEqual(f"next at {start.astimezone():%H:%M}", line.time)

    def test_the_line_says_where_to_go_with_a_chip(self) -> None:
        line, _ = self.line(_dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc))
        self.assertIn("Tangled Depths", line.how)
        self.assertIn("[&BPUHAAA=]", line.waypoints)

    def test_no_event_line_carries_a_duration(self) -> None:
        line, _ = self.line(_dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc))
        for word in ("16", "minute", "lasts", " to "):
            self.assertNotIn(word, line.time, line.time)
        self.assertNotIn("16 minutes", line.how)

    def test_a_window_within_the_hour_is_a_line_to_start_now(self) -> None:
        now = _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc)   # 12:30 is 30 min away
        line, plan = self.line(now)
        self.assertTrue(line.start_now_at, "a window this close is happening")
        self.assertIs(plan.lines[0], line, "and it leads the plan")
        self.assertIn(line.start_now_at, line.start_now_because)

    def test_a_window_further_off_waits_its_turn(self) -> None:
        now = _dt.datetime(2026, 9, 13, 11, 0, tzinfo=_dt.timezone.utc)   # 12:30 is ninety minutes off
        line, _ = self.line(now)
        self.assertEqual("", line.start_now_at)
        self.assertTrue(line.time.startswith("next at "), line.time)

    def test_a_window_already_open_says_it_is_on_now(self) -> None:
        now = _dt.datetime(2026, 9, 13, 10, 40, tzinfo=_dt.timezone.utc)  # the 10:30 window is running
        line, _ = self.line(now)
        self.assertEqual("on now", line.time)
        self.assertTrue(line.start_now_at, "something happening now is something to do now")

    def test_the_start_now_chip_says_the_time_rather_than_nought_days(self) -> None:
        now = _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc)
        line, _ = self.line(now)
        self.assertEqual(0, line.start_now_days, "it waits for a clock, not for days")
        self.assertRegex(line.start_now_at, r"^\d\d:\d\d$")


class TheCommandCentreSaysTheSameThingTests(unittest.TestCase):
    def test_the_action_carries_the_clock_and_leads(self) -> None:
        now = _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc)
        plan = a_plan({"Chak Gerent": CHAK}, now)
        store = ProjectStore([Project(name="Aurora", item_id=5)])
        found = command.actions_for(store, {"Aurora": plan})
        first = found[0].to_dict()
        self.assertEqual(0, first["start_now"])
        self.assertRegex(first["start_now_at"], r"^\d\d:\d\d$")
        self.assertIn("the game's clock", first["why"])


class TheScheduleSaysItInWordsTests(unittest.TestCase):
    def test_how_often_and_when_read_as_a_person_says_them(self) -> None:
        now = _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual("every 2 hours", how_often(CHAK))
        said = when_words(CHAK, now)
        self.assertRegex(said, r"^next at \d\d:\d\d, every 2 hours$")
        self.assertEqual(("Tangled Depths", "[&BPUHAAA=]"), where_words(CHAK))

    def test_an_event_with_no_repeat_says_there_is_no_time_on_record(self) -> None:
        self.assertEqual("no time on record", when_words({"offset": "02:30"}, NOW))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
