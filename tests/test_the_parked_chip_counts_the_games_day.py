"""The parked spot's chip counts from the game's reset, and says "cannot say" on one read (block 57, section 3; his 423
and 424; the block-56 report's Findings 2 and 3).

At 8ea4030 the chip's "today" began at his PC's midnight, not at the game's daily reset (00:00 UTC, 20:00 his clock in
summer time), so between 20:00 and midnight loot from before the reset counted as today's; and with only one read of
the day it compared that read with itself and said "☐ nothing of it in your bags yet", where its own description
promises "the bags cannot say".  Now the day is the game's (``resets.last_daily_reset``, the rule the Wizard's Vault and
the daily lists use), and with fewer than two reads of the game's day every answer is None - the chip says
BAGS_CANNOT_SAY, "☐ I did this today", pressable, his own tick.  All moments here in UTC: the answer no longer depends
on the PC's zone.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.account import landed_today, landed_today_for
from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root
from tests.every_pc_support import a_snapshot
from tests.test_parking_spots import SPOTS, VEIN

UTC = _dt.timezone.utc
#: The reset that began the game's 12 Oct: 00:00 UTC, 20:00 his clock on 11 Oct.
RESET = _dt.datetime(2026, 10, 12, 0, 0, tzinfo=UTC)
ORE = 19701


def bags(ore: int) -> list[dict]:
    return [{"item_id": ORE, "count": ore, "location": "character", "character": "Babyrasta"}]


class TheGamesDayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.archive = temp_root() / "archive"
        self.folder = self.archive / "market" / "holdings"

    def read(self, at: _dt.datetime, ore: int, name: str) -> None:
        a_snapshot(self.folder, at, bags(ore), name=name)

    def a_day_with_loot_before_the_reset(self, *, up_to: _dt.datetime) -> None:
        """The game's 11 Oct: its first read at 04:10 UTC (00:10 his clock - his own day's first read too), the ore up
        1 -> 2 at 15:00 UTC (11:00 his clock); then the game's 12 Oct: reads at 00:10 and 03:00 UTC (20:10 and 23:00 his
        clock), nothing more of the ore.  Only the reads made by ``up_to`` - the archive as it stood then."""
        made = [(RESET - _dt.timedelta(hours=19, minutes=50), 1, "d1first"),
                (RESET - _dt.timedelta(hours=9), 2, "d1loot"),
                (RESET - _dt.timedelta(minutes=10), 2, "d1last"),
                (RESET + _dt.timedelta(minutes=10), 2, "d2first"),
                (RESET + _dt.timedelta(hours=3), 2, "d2later")]
        for at, ore, name in made:
            if at <= up_to:
                self.read(at, ore, name)

    def test_1959_his_clock_the_loot_of_the_games_day_landed(self) -> None:
        now = RESET - _dt.timedelta(minutes=1)
        self.a_day_with_loot_before_the_reset(up_to=now)
        self.assertTrue(landed_today(self.archive, [ORE], now))

    def test_2001_his_clock_no_read_of_the_new_game_day_yet_cannot_say(self) -> None:
        now = RESET + _dt.timedelta(minutes=1)
        self.a_day_with_loot_before_the_reset(up_to=now)
        self.assertIsNone(landed_today(self.archive, [ORE], now), "the loot of 15:00 UTC is the day before's")

    def test_2359_his_clock_the_loot_before_the_reset_is_not_todays(self) -> None:
        now = RESET + _dt.timedelta(hours=3, minutes=59)
        self.a_day_with_loot_before_the_reset(up_to=now)
        self.assertFalse(landed_today(self.archive, [ORE], now), "two reads of the game's day, the ore the same")

    def test_one_read_of_the_games_day_cannot_say(self) -> None:
        now = RESET + _dt.timedelta(minutes=30)
        self.a_day_with_loot_before_the_reset(up_to=RESET + _dt.timedelta(minutes=10))
        self.assertIsNone(landed_today(self.archive, [ORE], now),
                          "one read compared with itself is not 'nothing of it yet'")
        self.assertEqual({"a": None, "b": None}, landed_today_for(self.archive, {"a": [ORE], "b": [ORE]}, now))

    def test_two_reads_of_the_games_day_answer(self) -> None:
        self.read(RESET - _dt.timedelta(hours=1), 1, "before")
        self.read(RESET + _dt.timedelta(minutes=10), 1, "first")
        self.read(RESET + _dt.timedelta(minutes=20), 1, "second")
        self.assertFalse(landed_today(self.archive, [ORE], RESET + _dt.timedelta(minutes=25)))
        self.read(RESET + _dt.timedelta(minutes=30), 3, "third")
        self.assertTrue(landed_today(self.archive, [ORE], RESET + _dt.timedelta(minutes=35)))

    def test_the_day_is_the_reset_rule_the_vault_uses(self) -> None:
        import inspect

        from compass import account

        source = inspect.getsource(account.landed_today_for)
        self.assertIn("last_daily_reset(", source)
        self.assertNotIn(".astimezone().date()", source, "never the PC's own midnight")


class TheChipOnOneReadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive"
        self.mine = Mine(path=Mine.file(self.root / "state"))
        self.mine.add(VEIN.what, kind=command.PARKING_KIND, cadence="daily")
        ids = [g["item_id"] for g in VEIN.gives if g.get("item_id") is not None]
        self.rows = [{"item_id": i, "count": 1, "location": "character", "character": "Babyrasta"} for i in ids]

    def chip(self, now: _dt.datetime) -> dict:
        built = command.build(ProjectStore([]), {}, mine=self.mine, spots=SPOTS, archive=self.archive, now=now)
        return next(row for row in built["checklist"]["yours"] if row["name"] == VEIN.what)

    def test_one_read_says_i_did_this_today_and_is_his_own_tick(self) -> None:
        a_snapshot(self.archive / "market" / "holdings", RESET - _dt.timedelta(hours=2), self.rows, name="before")
        a_snapshot(self.archive / "market" / "holdings", RESET + _dt.timedelta(minutes=3), self.rows, name="first")
        row = self.chip(RESET + _dt.timedelta(minutes=5))
        self.assertEqual(command.BAGS_CANNOT_SAY, row["state"])
        self.assertEqual("☐ I did this today", row["state"])
        self.assertNotEqual(command.LOOT_NOT_YET, row["state"])
        self.assertEqual({"state": command.YOUR_TICKED, "ticked": True}, row["pressed"], "pressable: his own tick")
        self.assertNotIn("by_the_bags", row)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
