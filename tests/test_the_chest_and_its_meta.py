"""(Block 11, section 6) The material, its chest, the chest's meta, the meta's clock.

His words: *"you should tell me WHAT TIME THE METAS HAPPEN AND HOW LONG I HAVE
UNTIL THEY START ... this is where we use this information"*, and *"we already
have them somewhere but havent understood what the information means."*

Every piece was on his disk and nothing put them together: the chest in the
item's own page, which meta pays that chest in the wiki load of section 4, the
times in the timers feed, and the chest he has already taken in the account
record.  The clock here is a fixed one, so the same run answers the same way
before a meta, during it, and after he has taken the chest.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.metatimes import Window, for_map, for_meta, windows

#: The timers feed, as gw2.app writes it (copied 2026-09-20).
A_FEED = {
    "sections": [
        {"code": "SOTO", "name": "Secrets of the Obscure", "timers": [
            {"id": 1030, "name": "Amnytas", "map": True, "events": [
                {"occurrence": [{"every": {"hour": 2}, "startAt": {}}],
                 "phases": [{"name": "Defense of Amnytas", "offset": {},
                             "duration": {"minute": 25}, "waypoint": "[&BDQOAAA=]"}]}]},
            {"id": 1010, "name": "Skywatch Archipelago", "map": True, "events": [
                {"occurrence": [{"every": {"hour": 2}, "startAt": {"hour": 1}}],
                 "phases": [{"name": "Unlocking the Wizard's Tower", "offset": {},
                             "duration": {"minute": 25}, "waypoint": "[&BL4NAAA=]"}]}]}]}]}


def at(hour: int, minute: int = 0) -> _dt.datetime:
    return _dt.datetime(2026, 9, 20, hour, minute, tzinfo=_dt.timezone.utc)


class WhenTheMetaRunsTests(unittest.TestCase):
    def test_before_it_starts(self) -> None:
        found = for_meta(A_FEED, "The Defense of Amnytas", at(13, 8))
        self.assertIsNotNone(found)
        self.assertEqual(at(14, 0), found.starts, "every two hours on the hour")
        self.assertFalse(found.on_now(at(13, 8)))
        self.assertEqual("in 52 m", found.how_long_until(at(13, 8)))
        self.assertEqual("every 2 hours", found.how_often())
        self.assertEqual("[&BDQOAAA=]", found.waypoint)

    def test_while_it_is_on(self) -> None:
        found = for_meta(A_FEED, "The Defense of Amnytas", at(14, 10))
        self.assertTrue(found.on_now(at(14, 10)))
        self.assertEqual("on now", found.when(at(14, 10)))
        self.assertEqual("", found.how_long_until(at(14, 10)))

    def test_after_it_has_ended(self) -> None:
        found = for_meta(A_FEED, "The Defense of Amnytas", at(14, 40))
        self.assertEqual(at(16, 0), found.starts, "the one after, not the one that has gone")
        self.assertFalse(found.on_now(at(14, 40)))

    def test_a_series_anchored_at_an_odd_hour(self) -> None:
        # 13:00, 15:00, 17:00: at 13:08 that run is on, which is what the row
        # says rather than the next one.
        found = for_meta(A_FEED, "Unlocking the Wizard's Tower", at(13, 8))
        self.assertEqual(at(13, 0), found.starts)
        self.assertTrue(found.on_now(at(13, 8)))
        self.assertEqual(at(15, 0), for_meta(A_FEED, "Unlocking the Wizard's Tower",
                                             at(13, 40)).starts)
        # And just after midnight, the next one is the 01:00 run.
        self.assertEqual(at(1, 0), for_meta(A_FEED, "Unlocking the Wizard's Tower",
                                            at(0, 30)).starts)

    def test_the_wikis_name_and_the_feeds_name_are_the_same_meta(self) -> None:
        # The wiki says "The Defense of Amnytas"; the feed's phase is called
        # "Defense of Amnytas".
        self.assertIsNotNone(for_meta(A_FEED, "Defense of Amnytas", at(13, 0)))
        self.assertIsNotNone(for_meta(A_FEED, "The Defense of Amnytas", at(13, 0)))
        self.assertIsNone(for_meta(A_FEED, "Something Else Entirely", at(13, 0)))

    def test_a_map_can_be_asked_for_instead(self) -> None:
        self.assertEqual("Defense of Amnytas", for_map(A_FEED, "Amnytas", at(13, 0)).meta)

    def test_every_meta_in_the_feed_is_read(self) -> None:
        self.assertEqual({"Defense of Amnytas", "Unlocking the Wizard's Tower"},
                         {one.meta for one in windows(A_FEED, at(13, 0))})

    def test_a_feed_that_is_not_there_answers_nothing(self) -> None:
        self.assertEqual([], windows(None, at(13, 0)))
        self.assertIsNone(for_meta({}, "Defense of Amnytas", at(13, 0)))


class WhatTheRowSaysTests(unittest.TestCase):
    """The words the row carries, with the chest and the meta on it."""

    def setUp(self) -> None:
        from compass.projects.plan import Line

        self.line = Line(state="READY", kind="buy", step="Case of Captured Lightning",
                         need=5, have=0, item_id=100267,
                         how="buy all 5 now from Astral Ward Protector, Wizard's Ascent")

    def test_the_row_carries_the_meta_and_its_time(self) -> None:
        window = for_meta(A_FEED, "Unlocking the Wizard's Tower", at(13, 40))
        self.line.meta = "Unlocking the Wizard's Tower"
        self.line.meta_at = window.starts.isoformat()
        self.line.meta_waypoint = window.waypoint
        from compass.screens.command import _when_the_meta_runs

        self.assertEqual("next at " + window.starts.astimezone().strftime("%H:%M"),
                         _when_the_meta_runs(self.line, at(13, 40)))
        self.assertEqual("on now", _when_the_meta_runs(self.line, at(15, 5)))

    def test_a_row_with_no_meta_time_says_so(self) -> None:
        from compass.screens.command import NO_TIME, _when_the_meta_runs

        self.line.meta, self.line.meta_at = "The Road to Heitor", ""
        self.assertEqual(NO_TIME, _when_the_meta_runs(self.line, at(13, 8)))


class TheAppointmentsBoxTests(unittest.TestCase):
    """What his plans need at a set time, and what drops off once it is taken."""

    def a_plan(self, taken: bool = False, state: str = "WAITING"):
        from compass.projects.model import Project
        from compass.projects.plan import Line, Plan

        plan = Plan(project=Project(name="Obsidian Light Pants"))
        # A row that waits for the chest: his wallet buys 1 of the 5 now and the
        # rest come one a day.  A row his wallet buys in full is READY, and the
        # chest is only its other way (block 12, section 6e).
        line = Line(state=state, kind="buy", step="Case of Captured Lightning", need=5,
                    have=0, item_id=100267,
                    how="buy all 5 now" if state == "READY" else "buy 1 now")
        line.meta = "Unlocking the Wizard's Tower"
        line.meta_at = at(15, 0).isoformat()
        line.meta_waypoint = "[&BL4NAAA=]"
        line.chest_taken = taken
        plan.lines = [line]
        return plan

    def a_store(self):
        from compass.projects.model import Project, ProjectStore

        store = ProjectStore()
        store.projects = [Project(name="Obsidian Light Pants", kind="item", item_id=101501)]
        return store

    def test_the_meta_his_plan_needs_is_an_appointment(self) -> None:
        from compass.screens.command import appointments

        box = appointments(self.a_store(), {"Obsidian Light Pants": self.a_plan()}, None,
                           {}, at(13, 8))
        self.assertEqual(1, len(box["needed"]), box["needed"])
        said = box["needed"][0]
        self.assertEqual("Unlocking the Wizard's Tower", said["what"])
        self.assertIn("next at", said["when"])
        self.assertEqual("[&BL4NAAA=]", said["waypoint"])
        self.assertIn("Case of Captured Lightning", said["why"])

    def test_a_row_his_wallet_buys_in_full_is_no_appointment(self) -> None:
        # Block 12, section 6e: "He buys all five now; the meta is only the other
        # way."  Today does not ask him to be at the meta for it.
        from compass.screens.command import NO_TIMED_META, appointments

        box = appointments(self.a_store(), {"Obsidian Light Pants": self.a_plan(state="READY")},
                           None, {}, at(13, 8))
        self.assertEqual([], box["needed"])
        self.assertEqual(NO_TIMED_META, box["none_needed"])

    def test_a_chest_he_has_already_taken_today_drops_off(self) -> None:
        from compass.screens.command import NO_TIMED_META, appointments

        box = appointments(self.a_store(), {"Obsidian Light Pants": self.a_plan(taken=True)},
                           None, {}, at(13, 8))
        self.assertEqual([], box["needed"])
        self.assertEqual(NO_TIMED_META, box["none_needed"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
