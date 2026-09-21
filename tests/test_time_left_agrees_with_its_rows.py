"""The TIME LEFT box agrees with the rows under it (block 13, section 1b).

His real Obsidian Light Pants, 21 September: the box said "not measured -
nothing in this plan has to wait for a reset" while the Pouch of Stardust row
was WAITING "4 d" (one now from his wallet, the other four one a day from the
Amnytas meta chest).  Block 12 put the days on the row and never told the box.
Now a row that waits on a once-a-day chest counts exactly as a reset-capped
row does, and the box reads the very number the row shows.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass.everywhere import Way
from compass.metatimes import Window
from compass.projects import plan as P
from compass.projects.plan import Line, Plan, PlanBuilder
from compass.screens.projects import _summary_boxes

NOW = _dt.datetime(2026, 9, 21, 12, 0, tzinfo=_dt.timezone.utc)


def _builder(bought: dict[int, int]) -> PlanBuilder:
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.now = NOW
    builder._bought_now = bought
    builder.goal_name = "Obsidian Light Pants"
    builder.graph = SimpleNamespace(account=SimpleNamespace(mapchests=[]))
    facts = SimpleNamespace(meta="The Defense of Amnytas", map="Amnytas", on_a_timer=True, starts="", advance="")
    window = Window(meta="Defense of Amnytas", map="Amnytas", starts=NOW + _dt.timedelta(hours=2),
                    minutes=25, waypoint="[&BDQOAAA=]")
    chest = Way(kind=P.OPEN, words="open it", source="test", place="Amnytas: Hero's Choice Chest")
    builder._everywhere = SimpleNamespace(
        ways=lambda item_id, name: [chest], chest_named=lambda chest: "amnytas_heros_choice_chest",
        meta_of=lambda slug: facts, meta_window=lambda meta, now, map_name="": window,
        currency_named=lambda name: {})
    return builder


class OneDayIsOneDayTests(unittest.TestCase):
    def test_the_box_says_1_day_and_4_days(self) -> None:
        """Block 13's end-of-block sweep found Ad Infinitum's box saying "1 days"."""
        from compass.projects.plan import Summary

        self.assertEqual("1 day", Summary(days_left=1).time_text())
        self.assertEqual("4 days", Summary(days_left=4).time_text())
        self.assertEqual("1 day, about 2 h of play", Summary(days_left=1, play_seconds=7200).time_text())


class TheBoxReadsTheRowsDaysTests(unittest.TestCase):
    def _plan(self, *more: Line) -> tuple[Plan, Line]:
        pouch = Line(state="WAITING", kind="buy", step="Pouch of Stardust", need=5, have=0, item_id=2,
                     time="instant", how="buy 1 now from Astral Ward Mage")
        open_ended = [Line(state="READY", kind="earn", step=f"Open {n}", need=1, have=0, time=P.NOT_MEASURED)
                      for n in range(3)]
        plan = Plan(project="Obsidian Light Pants", lines=[pouch, *open_ended, *more])
        builder = _builder({id(pouch): 1})
        builder._the_chest_and_its_meta(plan)
        builder._summarise(plan, None)
        return plan, pouch

    def test_the_pouch_row_and_the_box_say_the_same_four_days(self) -> None:
        plan, pouch = self._plan()
        self.assertEqual("4 d", pouch.time)
        self.assertEqual(4, pouch.days_waiting)
        self.assertEqual(4, plan.summary.days_left)
        self.assertEqual("Pouch of Stardust", plan.summary.days_set_by)
        box = next(b for b in _summary_boxes(plan) if b["key"] == "time")
        self.assertEqual("4 days", box["value"])
        self.assertEqual("waiting set by Pouch of Stardust; 3 steps are open-ended and your pace has not "
                         "been measured yet", box["sub"])

    def test_a_longer_reset_cap_still_sets_the_box(self) -> None:
        capped = Line(state="WAITING", kind="earn", step="Skirmish Claim Ticket", need=10, have=0,
                      chain_days=9, time="9 d")
        plan, _ = self._plan(capped)
        self.assertEqual((9, "Skirmish Claim Ticket"), (plan.summary.days_left, plan.summary.days_set_by))

    def test_a_row_his_wallet_buys_in_full_adds_no_wait(self) -> None:
        pouch = Line(state="READY", kind="buy", step="Case of Captured Lightning", need=5, have=0, item_id=1,
                     time="instant", how="buy all 5 now")
        plan = Plan(project="x", lines=[pouch])
        builder = _builder({})
        builder._the_chest_and_its_meta(plan)
        builder._summarise(plan, None)
        self.assertEqual(0, plan.summary.days_left)
        box = next(b for b in _summary_boxes(plan) if b["key"] == "time")
        self.assertEqual("nothing in this plan has to wait for a reset", box["sub"])

    def test_a_speed_way_that_changes_the_rows_time_takes_the_days_off_the_box(self) -> None:
        line = Line(state="WAITING", kind="buy", step="Pouch of Stardust", need=5, have=0, time="4 d",
                    days_waiting=4)
        builder = PlanBuilder.__new__(PlanBuilder)
        builder._from_way(line, SimpleNamespace(copper=100, currency="", wants=0, time="instant", words="buy it",
                                               after="", short="", waypoint=""))
        self.assertEqual(0, line.days_waiting)


if __name__ == "__main__":
    unittest.main()
