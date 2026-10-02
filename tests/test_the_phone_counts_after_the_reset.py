"""The phone counts a tick only after the reset (block 34, section 9; the tracking helper's REPORT.md, its trap).

The game updates the account's daily and weekly lists only while he is logged in: after the daily reset
(00:00 UTC, 20:00 his time) or the weekly (Monday 07:30 UTC, 03:30 his) they keep the day's or the week's
before until he logs in.  On 27 September the map chests stayed 26 September's [convergence, inner_nayos]
from 00:02 until 22:05 UTC and changed only when the account's last_modified moved from 26 Sep 23:56 to 27
Sep 22:00.  So every "done today" / "done this week" answer compares last_modified with the last reset, and
before it says so - the design chat's sentences, in everywhere.py, for his yes.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace
from unittest import mock

from compass.everywhere import NOT_SINCE_DAILY_RESET, NOT_SINCE_WEEKLY_RESET, SENTENCES
from compass.mcp import lookups
from compass.mcp.live import Reading
from compass.mcp.unlocks import last_daily_reset, last_weekly_reset

UTC = _dt.timezone.utc


def at(text: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(text).replace(tzinfo=UTC)


def a_look(values: dict[str, object], read_at: str = "2026-09-27T21:00:00+00:00") -> lookups.LookUps:
    look = lookups.LookUps.__new__(lookups.LookUps)
    look.names = SimpleNamespace(name=lambda kind, v, default: default)

    def read(address: str, params=None) -> Reading:
        if address not in values:
            return Reading(address=address, template=address, source="none", problem="not recorded")
        return Reading(address=address, template=address, value=values[address], source="record",
                       at=read_at, age_minutes=5)

    look.read = read
    return look


def daily_clock() -> str:
    return last_daily_reset(at("2026-09-27T12:00:00")).astimezone().strftime("%H:%M")


class TheResets(unittest.TestCase):
    def test_the_last_resets_by_the_utc_rule(self) -> None:
        self.assertEqual(at("2026-09-27T00:00:00"), last_daily_reset(at("2026-09-27T21:59:00")))
        self.assertEqual(at("2026-09-28T07:30:00"), last_weekly_reset(at("2026-09-28T07:31:00")))
        self.assertEqual(at("2026-09-21T07:30:00"), last_weekly_reset(at("2026-09-28T07:29:00")))

    def test_the_sentences_live_in_the_one_lookup(self) -> None:
        self.assertIn(NOT_SINCE_DAILY_RESET, SENTENCES)
        self.assertIn(NOT_SINCE_WEEKLY_RESET, SENTENCES)
        self.assertEqual("Not logged in since the daily reset (20:00): the game's list is yesterday's, so nothing is "
                         "counted yet.", NOT_SINCE_DAILY_RESET.format(clock="20:00"))
        self.assertEqual("Not logged in since the weekly reset (Monday 03:30): the game's list is last week's, so "
                         "nothing is counted yet.", NOT_SINCE_WEEKLY_RESET.format(day="Monday", clock="03:30"))


class TheMapChestsOf27September(unittest.TestCase):
    """His record's shape that day: the chests of the 26th, and last_modified 26 Sep 23:56 until 22:00."""

    def answer(self, now: str, last_modified: str, chests: list[str]) -> dict:
        look = a_look({"account/mapchests": chests, "account": {"last_modified": last_modified}})
        with mock.patch("compass.mcp.unlocks._now", return_value=at(now)):
            return look._plain("map chests", "")

    def test_before_he_logs_in_the_sentence_and_yesterdays_list(self) -> None:
        said = self.answer("2026-09-27T12:00:00", "2026-09-26T23:56:00Z", ["convergence", "inner_nayos"])
        spoken = said["spoken"]
        self.assertTrue(spoken.startswith(NOT_SINCE_DAILY_RESET.format(clock=daily_clock())), spoken)
        self.assertIn("Yesterday's list: 2 map chests, convergence and inner_nayos", spoken)
        self.assertNotIn("Done today", spoken)
        self.assertEqual("yesterday's", said["rows"][0]["the_list_is"])

    def test_after_he_logs_in_the_count_as_today(self) -> None:
        said = self.answer("2026-09-27T22:06:00", "2026-09-27T22:00:00Z", ["tangled_depths"])
        self.assertTrue(said["spoken"].startswith("Done today: 1 map chest"), said["spoken"])
        self.assertNotIn("Not logged in", said["spoken"])

    def test_every_daily_area_and_the_raids(self) -> None:
        for area, address in (("world bosses", "account/worldbosses"), ("dungeons", "account/dungeons"),
                              ("daily crafting", "account/dailycrafting")):
            look = a_look({address: ["a"], "account": {"last_modified": "2026-09-26T23:56:00Z"}})
            with mock.patch("compass.mcp.unlocks._now", return_value=at("2026-09-27T01:00:00")):
                self.assertIn("Not logged in since the daily reset", look._plain(area, "")["spoken"], area)
        look = a_look({"account/raids": ["vale_guardian"], "account": {"last_modified": "2026-09-28T05:06:00Z"}})
        with mock.patch("compass.mcp.unlocks._now", return_value=at("2026-09-28T08:00:00")):
            spoken = look._plain("raids", "")["spoken"]
        self.assertIn("Not logged in since the weekly reset (", spoken)
        self.assertIn("Last week's list: 1 raid encounter", spoken)
        self.assertNotIn("1 raid encounters", spoken, "plurals are words")

    def test_the_wizards_vault_says_each_track(self) -> None:
        daily = {"meta_progress_current": 3, "meta_progress_complete": 4, "objectives": []}
        weekly = {"meta_progress_current": 2, "meta_progress_complete": 8, "objectives": []}
        # Read at 08:55, after his login at 05:06 (block 40, section 2: a list read before the reset - this fixture's
        # 27 Sep 21:00 - is the previous day's by the reset check's second guard).
        look = a_look({"account/wizardsvault/daily": daily, "account/wizardsvault/weekly": weekly,
                       "account": {"last_modified": "2026-09-28T05:06:00Z"}}, read_at="2026-09-28T08:55:00+00:00")
        with mock.patch("compass.mcp.unlocks._now", return_value=at("2026-09-28T09:00:00")):
            spoken = look._plain("wizard's vault", "")["spoken"]
        self.assertIn("Not logged in since the weekly reset", spoken)
        self.assertNotIn("daily reset", spoken, "logged in at 05:06, after the daily reset at 00:00")
        # The checklist's own words since block 41 (section 1f), each track's list said as the list it is.
        self.assertIn("Wizard's Vault, weekly, last week's list: 0 of 0 done; the weekly meta is 2 of 8", spoken)
        self.assertIn("Wizard's Vault, daily: 0 of 0 done; the daily meta is 3 of 4", spoken)

    def test_nothing_saying_when_he_logged_in_changes_nothing(self) -> None:
        look = a_look({"account/mapchests": ["convergence"]})
        with mock.patch("compass.mcp.unlocks._now", return_value=at("2026-09-27T12:00:00")):
            self.assertTrue(look._plain("map chests", "")["spoken"].startswith("Done today: 1 map chest"))


if __name__ == "__main__":
    unittest.main()
