"""The reset rule everywhere, and the plural (block 35, section 4; the check of 5583e8a, Findings 3 and 4, and its
late finding on Do next).

(a) A second test in the one rule: a list read after the reset that is the same as the last read before it is
yesterday's - the one read of his record the first test let through was 28 Sep 00:07 UTC, last_modified 00:02
(after the reset), still 27 Sep's three crafts, its Great Jungle Wurm and its Vault daily until 00:38.
(b) The Command Center's Do next asks the same rule: after the 20:00 reset it said "Daily crafts 5 of 5 done"
while the phone said "Not logged in since the daily reset".
(c) The singular from the table, never a letter cut off: "1 world bosse".

The reads below are his, cut to the rows the rule reads (the facts helper's F5.4 (c), quoted there from
2026-09-27/233616-41aa826c, 2026-09-28/000702-d118eec3 and 2026-09-28/003849-f699c707).
"""

from __future__ import annotations

import datetime as _dt
import shutil
import unittest
import unittest.mock
from pathlib import Path

from compass import resets
from compass.account import AccountState
from compass.command import Mine
from compass.archive import SnapshotWriter
from compass.everywhere import NOT_SINCE_DAILY_RESET
from compass.mcp import live, lookups
from compass.mcp.names import Names
from compass.mcp.tools import _checklist_sentences
from compass.projects.model import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root

UTC = _dt.timezone.utc


def at(text: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(text).replace(tzinfo=UTC)


def objectives(*titles: str) -> list[dict]:
    return [{"id": 60 + n, "title": t, "progress_current": 1, "progress_complete": 1} for n, t in enumerate(titles)]


VAULT_27 = {"meta_progress_current": 5, "meta_progress_complete": 4, "meta_reward_claimed": True,
            "objectives": objectives("Salvage 10 Items", "Complete 3 Events", "Defeat 5 Veteran Enemies",
                                     "Gather 25 Crafting Resources", "Log In")}
VAULT_28 = {"meta_progress_current": 3, "meta_progress_complete": 4, "meta_reward_claimed": False,
            "objectives": objectives("Defeat 25 Enemies", "Break 1 Enemy's Defiance Bar", "Complete 3 Events",
                                     "Defeat 10 Enemies in the Crystal Desert", "Log In")}
WEEKLY = {"meta_progress_current": 7, "meta_progress_complete": 6,
          "objectives": objectives("Defeat 50 Veteran-Rank Enemies", "Complete 10 Events")}
CRAFTS_27 = ["glob_of_elder_spirit_residue", "lump_of_mithrilium", "spool_of_silk_weaving_thread"]


def a_read(root: Path, when: str, last_modified: str, *, crafts, bosses, chests=(), vault=VAULT_27,
           weekly=WEEKLY, raids=()) -> None:
    moment = at(when)
    writer = SnapshotWriter.start(root / "archive" / "market", "account", "d118eec3" + when[-2:], moment)
    writer.write_header({"kind": "account", "job": "account", "started_at": moment.isoformat()})
    rows = [{"kind": "account", "value": {"name": "Made.1234", "last_modified": last_modified}},
            {"kind": "dailycrafting_done", "value": list(crafts)}, {"kind": "worldbosses", "value": list(bosses)},
            {"kind": "mapchests", "value": list(chests)}, {"kind": "dungeons", "value": []},
            {"kind": "raids", "value": list(raids)},
            {"kind": "wizardsvault_daily", "value": vault}, {"kind": "wizardsvault_weekly", "value": weekly}]
    for area in ("account", "dailycrafting", "worldbosses", "mapchests", "dungeons", "raids", "wizardsvault_daily",
                 "wizardsvault_weekly"):
        rows.append({"kind": "area", "area": area, "observed": True})
    writer.write_rows(rows)
    writer.finish({"records": len(rows), "problems": []})


class HisThreeReads:
    """27 Sep 23:36 (yesterday's lists), 28 Sep 00:07 (after the reset, the same lists), 00:38 (the new ones)."""

    READS = (("2026-09-27T23:36:16", "2026-09-27T23:30:00Z", dict(crafts=CRAFTS_27, bosses=["great_jungle_wurm"])),
             ("2026-09-28T00:07:02", "2026-09-28T00:02:00Z", dict(crafts=CRAFTS_27, bosses=["great_jungle_wurm"])),
             ("2026-09-28T00:38:49", "2026-09-28T00:32:00Z", dict(crafts=[], bosses=[], vault=VAULT_28)))

    def as_of(self, moment: str) -> Path:
        """A store holding only the reads taken by then (the record as it stood)."""
        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)                      # type: ignore[attr-defined]
        for when, last_modified, lists in self.READS:
            if when <= moment:
                a_read(root, when, last_modified, **lists)
        return root / "archive"


class TheRule(HisThreeReads, unittest.TestCase):
    def test_the_20_08_read_is_yesterdays_and_the_20_40_read_counts(self) -> None:
        judged = resets.judged(self.as_of("2026-09-28T00:10:00"), at("2026-09-28T00:10:00"))
        self.assertEqual((True, "unchanged"), (judged["daily"].stale, judged["daily"].because))
        self.assertFalse(judged["weekly"].stale)
        judged = resets.judged(self.as_of("2026-09-28T00:40:00"), at("2026-09-28T00:40:00"))
        self.assertFalse(judged["daily"].stale)
        # ...and the read before the reset counts for its own day.
        judged = resets.judged(self.as_of("2026-09-27T23:50:00"), at("2026-09-27T23:50:00"))
        self.assertFalse(judged["daily"].stale)

    def test_the_first_test_stands(self) -> None:
        said = resets.judge("daily", at("2026-09-27T12:00:00"), last_modified="2026-09-26T23:56:00Z",
                            lists_now={"mapchests": ["convergence"]}, lists_before=None)
        self.assertEqual((True, "last_modified"), (said.stale, said.because))
        self.assertEqual(NOT_SINCE_DAILY_RESET.format(clock=at("2026-09-27T00:00:00").astimezone().strftime("%H:%M")),
                         said.sentence())

    def test_any_list_that_moved_shows_a_login(self) -> None:
        # He logged in (a new Vault set) and killed yesterday's boss again: today's list, counted.
        said = resets.judge("daily", at("2026-09-28T01:00:00"), last_modified="2026-09-28T00:32:00Z",
                            lists_now={"worldbosses": ["great_jungle_wurm"], "wizardsvault_daily": VAULT_28},
                            lists_before={"worldbosses": ["great_jungle_wurm"], "wizardsvault_daily": VAULT_27})
        self.assertFalse(said.stale)

    def test_empty_lists_the_same_are_not_yesterdays(self) -> None:
        said = resets.judge("daily", at("2026-09-28T01:00:00"), last_modified="2026-09-28T00:32:00Z",
                            lists_now={"worldbosses": [], "mapchests": []},
                            lists_before={"worldbosses": [], "mapchests": []})
        self.assertFalse(said.stale, "every list empties at the reset: empty after it is today's")

    def test_the_vaults_progress_is_not_its_list(self) -> None:
        moved = dict(VAULT_27, meta_progress_current=1)
        said = resets.judge("daily", at("2026-09-28T00:10:00"), last_modified="2026-09-28T00:02:00Z",
                            lists_now={"wizardsvault_daily": moved}, lists_before={"wizardsvault_daily": VAULT_27})
        self.assertTrue(said.stale, "the same objectives are the same list, whatever their progress")

    def test_the_weekly_track_the_same_way(self) -> None:
        said = resets.judge("weekly", at("2026-09-28T08:00:00"), last_modified="2026-09-28T07:40:00Z",
                            lists_now={"raids": ["vale_guardian"], "wizardsvault_weekly": WEEKLY},
                            lists_before={"raids": ["vale_guardian"], "wizardsvault_weekly": WEEKLY})
        self.assertEqual((True, "unchanged"), (said.stale, said.because))
        self.assertEqual("last week's", said.older)


class ThePhone(HisThreeReads, unittest.TestCase):
    def ask(self, moment: str, area: str) -> str:
        archive = self.as_of(moment)
        servers = live.GameServers(key=None, archive_directory=archive, mode="recorded", now=lambda: at(moment))
        look = lookups.LookUps(None, servers, names=Names(""))
        with unittest.mock.patch("compass.mcp.unlocks._now", return_value=at(moment)):
            return look._plain(area, "")["spoken"]

    def test_the_20_08_read_says_the_sentence_and_the_20_40_read_counts(self) -> None:
        crafts = self.ask("2026-09-28T00:10:00", "daily crafting")
        self.assertIn("Not logged in since the daily reset", crafts)
        self.assertIn("Yesterday's list: 3 daily crafts, ", crafts)
        bosses = self.ask("2026-09-28T00:10:00", "world bosses")
        self.assertIn("Yesterday's list: 1 world boss, great_jungle_wurm", bosses)
        self.assertNotIn("bosse.", bosses)
        vault = self.ask("2026-09-28T00:10:00", "wizard's vault")
        self.assertIn("Wizard's Vault, daily, yesterday's list: 5 of 5 done; the daily meta is done, 5 of 4", vault)
        # Counted, the box's own sentence since block 40 (section 6): none of the five made yet.
        self.assertTrue(self.ask("2026-09-28T00:40:00", "daily crafting").startswith("None made yet today: "))
        self.assertTrue(self.ask("2026-09-28T00:40:00", "world bosses").startswith("Done today: 0 world bosses"))


class DoNext(HisThreeReads, unittest.TestCase):
    def rows(self, moment: str) -> dict:
        archive = self.as_of(moment)
        account = AccountState.load(archive)
        return command.checklist(account, Mine(), ProjectStore(), {}, {}, at(moment), archive=archive)

    def test_before_his_login_the_sentence_where_the_ticks_were(self) -> None:
        said = self.rows("2026-09-28T00:10:00")
        rows = {r["name"]: r for r in said["rows"]}
        sentence = resets.judged(self.as_of("2026-09-28T00:10:00"), at("2026-09-28T00:10:00"))["daily"].sentence()
        # On the row its short form, on one line; the whole sentence on hover and for the phone (block 41, 1g).
        short = "Not counted yet: the game's list is yesterday's."
        self.assertEqual((short, sentence), (rows["Daily crafts"]["state"], rows["Daily crafts"]["state_whole"]))
        self.assertFalse(rows["Daily crafts"]["ok"])
        self.assertTrue(rows["Daily crafts"]["detail"].startswith("yesterday's list: 3 of 5 done"))
        self.assertEqual((short, sentence), (rows["Wizard's Vault, daily"]["state"],
                                             rows["Wizard's Vault, daily"]["state_whole"]))
        self.assertNotIn("Not counted yet", rows["Wizard's Vault, weekly"]["state"])
        self.assertEqual([sentence], said["reset"])
        spoken = _checklist_sentences(said)
        self.assertEqual(sentence, spoken[0])
        self.assertEqual(1, sum("Not logged in" in s for s in spoken), "the sentence once")
        self.assertTrue(spoken[1].startswith("On today's checklist: Wizard's Vault weekly"), spoken)
        self.assertNotIn("Daily crafts 3 of 5 done", " ".join(spoken))

    def test_after_his_login_the_days_ticks(self) -> None:
        said = self.rows("2026-09-28T00:40:00")
        rows = {r["name"]: r for r in said["rows"]}
        self.assertEqual("0 of 5 done", rows["Daily crafts"]["state"])
        self.assertEqual([], said["reset"])
        self.assertTrue(_checklist_sentences(said)[0].startswith("On today's checklist: Daily crafts 0 of 5 done"))

    def test_the_map_chests_and_bosses_he_listed_or_pinned(self) -> None:
        from types import SimpleNamespace

        archive = self.as_of("2026-09-28T00:10:00")
        account = AccountState.load(archive)
        judged = resets.account_judged(account, archive, at("2026-09-28T00:10:00"))
        chest = SimpleNamespace(key="worldboss:great_jungle_wurm")
        state, done = command.api_progress(account, chest, None, judged)
        self.assertEqual((judged["daily"].sentence(), False), (state, done))
        archive = self.as_of("2026-09-28T00:40:00")
        account = AccountState.load(archive)
        judged = resets.account_judged(account, archive, at("2026-09-28T00:40:00"))
        self.assertEqual(("not done today", False), command.api_progress(account, chest, None, judged))


class ThePlurals(unittest.TestCase):
    def test_the_singular_from_the_table(self) -> None:
        self.assertEqual("1 world boss", lookups.counted_of(1, "world bosses"))
        self.assertEqual("2 world bosses", lookups.counted_of(2, "world bosses"))
        self.assertEqual("1 map chest", lookups.counted_of(1, "map chests"))
        self.assertEqual("3 map chests", lookups.counted_of(3, "map chests"))
        self.assertEqual("1 raid encounter", lookups.counted_of(1, "raids"))
        self.assertEqual("2 raid encounters", lookups.counted_of(2, "raids"))
        self.assertEqual("1 daily craft", lookups.counted_of(1, "daily crafting"))
        self.assertEqual("1 dungeon", lookups.counted_of(1, "dungeons"))
        self.assertEqual("novelty", lookups.one_of("novelties"))
        self.assertEqual("pvp hero", lookups.one_of("pvp heroes"))
        for area, one in lookups.ONE_OF.items():
            self.assertIn(area, lookups.AREA_WORDS, area)
            self.assertFalse(area.startswith(one) and len(area) - len(one) == 1 and one + "e" == area[:-1], one)

    def test_no_singular_is_a_letter_cut_off(self) -> None:
        import inspect
        import re

        from compass.screens import map as map_screen

        for module in (lookups, map_screen):
            source = inspect.getsource(module)
            self.assertEqual([], re.findall(r"rstrip\(['\"]s['\"]\)|\[:-1\] if [^\n]*endswith\(['\"]s['\"]\)", source),
                             module.__name__)

    def test_the_map_cards_counts(self) -> None:
        from types import SimpleNamespace

        from compass.maps.places import HERO, MASTERY, VISTA
        from compass.screens.map import places_card

        found = SimpleNamespace(counts=lambda: {VISTA: 1, HERO: 1, MASTERY: 2}, of=lambda kind: [])
        self.assertEqual(["1 vista", "2 mastery points", "1 hero challenge"], places_card(found)["counts"])


if __name__ == "__main__":
    unittest.main()
