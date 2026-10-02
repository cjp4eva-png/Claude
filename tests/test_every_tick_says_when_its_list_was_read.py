"""Every ticked row says when ITS list was read (block 40, section 6; the facts' F1.12 and Finding 4): the area's own
read - never the newest file of any job, which the ten-minute holdings read made up to ten minutes fresher than the
lists - in the box's sentences ("Read at 19:51.", as the picture's crafting row) and in the checklist's details and
subline; and the phone's done-today and this-week answers say the box's sentences, through THE RESET CHECK."""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import tasks
from compass.account import AccountState, AreaStatus
from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command
from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 10, 1, 23, 55, tzinfo=_dt.timezone.utc)
LISTS_READ = "2026-10-01T23:51:48+00:00"          # the account job's read of the slow areas
HOLDINGS_READ = "2026-10-01T23:53:18+00:00"       # a ten-minute holdings read after it


CRAFTS = {43772: "Charged Quartz Crystal", 46744: "Glob of Elder Spirit Residue", 46742: "Lump of Mithrillium",
          46740: "Spool of Silk Weaving Thread", 46745: "Spool of Thick Elonian Cord"}


def local(stamp: str) -> str:
    return f"{_dt.datetime.fromisoformat(stamp).astimezone():%H:%M}"


def a_reference_with_the_crafts() -> Path:
    """A made reference: the game's item list holding the five daily crafts, the refresh job's way (its header line
    first).  The daily crafting list itself holds ids only ("lump_of_mithrilium", one l short of the item's name)."""
    root = temp_root() / "reference"
    (root / "api-items").mkdir(parents=True)
    rows = [{"_compass": {"endpoint": "items"}}] + [{"id": i, "name": n, "rarity": "Ascended"} for i, n in CRAFTS.items()]
    (root / "api-items" / "items.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return root


def an_account() -> AccountState:
    account = AccountState()
    for area in ("dailycrafting", "wizardsvault_daily", "wizardsvault_weekly", "worldbosses", "achievements"):
        account.areas[area] = AreaStatus(area, True, at=LISTS_READ, last_observed=LISTS_READ)
    account.daily_done = {"charged_quartz_crystal"}
    account.wizardsvault_daily = {"meta_progress_current": 1, "meta_progress_complete": 4, "objectives": []}
    account.wizardsvault_weekly = {"meta_progress_current": 5, "meta_progress_complete": 6, "objectives": []}
    account.worldbosses = {"fire_elemental"}
    account.account_at = HOLDINGS_READ
    return account


class TheChecklistSaysItsListsOwnRead(unittest.TestCase):
    def test_each_game_row_and_the_subline(self) -> None:
        said = command.checklist(an_account(), Mine(), ProjectStore([]), {}, {}, NOW, judged={})
        for row in said["rows"]:
            self.assertTrue(row["detail"].endswith(f"read at {local(LISTS_READ)}"), row)
        self.assertIn("read 3 minutes ago", said["subline"],
                      "from 23:51:48, the lists' own read - never the holdings read of 23:53:18, a minute old")


class TheBoxSaysIt(unittest.TestCase):
    def test_a_pinned_boss_and_a_listed_one_say_when_the_bosses_were_read(self) -> None:
        mine = Mine(path=Mine.file(temp_root() / "state"))
        mine.pin("Fire Elemental", kind="world boss", key="worldboss:fire_elemental")
        mine.add("Fire Elemental", kind="world boss", cadence="daily", key="worldboss:fire_elemental")
        box = command.appointments(ProjectStore([]), {}, mine, {}, NOW, account=an_account(), judged={})
        self.assertEqual(f"done today · read at {local(LISTS_READ)}", box["pinned"][0]["tick"])
        self.assertEqual(f"The game ticks it for you. Read at {local(LISTS_READ)}.", box["yours"][0]["said"].split(" ", 2)[2])

    def test_the_task_rows(self) -> None:
        seen = tasks.Seen(None, an_account(), {}, {}, NOW)
        self.assertTrue(tasks.daily_crafting(seen)["said"].endswith(f"Read at {local(LISTS_READ)}."))
        self.assertEqual(f"Read at {local(LISTS_READ)}.", tasks.read_at_words(LISTS_READ))

    def test_before_the_items_are_loaded_the_crafts_keep_their_own_names(self) -> None:
        seen = tasks.Seen(a_reference_with_the_crafts(), an_account(), {}, {}, NOW)
        self.assertEqual("One made today: Charged Quartz Crystal. Not yet: Glob of Elder Spirit Residue, Lump of "
                         "Mithrillium, Spool of Silk Weaving Thread and Spool of Thick Elonian Cord. "
                         f"Read at {local(LISTS_READ)}.", tasks.daily_crafting(seen)["said"],
                         "the game's item list's names - never the ids' words (\"Glob Of ...\", \"Mithrilium\")")


class ThePhoneSaysTheBoxsSentences(unittest.TestCase):
    def test_the_crafts_sentence_and_the_lists_read(self) -> None:
        from compass.mcp.live import Reading
        from compass.mcp.lookups import LookUps

        reading = Reading(address="account/dailycrafting", template="account/dailycrafting",
                          value=["charged_quartz_crystal"], source="record", at=LISTS_READ)
        names = {43772: "Charged Quartz Crystal", 46744: "Glob of Elder Spirit Residue", 46742: "Lump of Mithrillium",
                 46740: "Spool of Silk Weaving Thread", 46745: "Spool of Thick Elonian Cord"}
        look = SimpleNamespace(names=SimpleNamespace(root=temp_root() / "nothing"), item_name=lambda i: names[int(i)],
                               read=lambda address: reading,
                               TRACK_ADDRESSES=LookUps.TRACK_ADDRESSES, AREA_KINDS=LookUps.AREA_KINDS)
        said = LookUps._crafts_sentence(look, reading)
        self.assertEqual("One made today: Charged Quartz Crystal. Not yet: Glob of Elder Spirit Residue, Lump of "
                         "Mithrillium, Spool of Silk Weaving Thread and 1 more", said,
                         "the box's own words, its lists said the phone's way: three at most in one breath")
        self.assertEqual(f"Read at {local(LISTS_READ)}.", LookUps._own_read(look, "daily crafting"))

    def test_asked_before_its_world_is_loaded_the_phone_still_names_the_crafts(self) -> None:
        """Found by the section's truth: the door asked in its first minute, before its world was loaded, said "None
        made yet today:." - the fallback read the daily crafting list, which holds ids, not names."""
        from compass.mcp.live import Reading
        from compass.mcp.lookups import LookUps

        def not_loaded(item_id: object) -> str:
            raise AttributeError("'NoneType' object has no attribute 'reference'")

        reading = Reading(address="account/dailycrafting", template="account/dailycrafting", value=[],
                          source="record", at=LISTS_READ)
        look = SimpleNamespace(names=SimpleNamespace(root=a_reference_with_the_crafts()), item_name=not_loaded)
        self.assertEqual("None made yet today: Charged Quartz Crystal, Glob of Elder Spirit Residue, Lump of "
                         "Mithrillium and 2 more", LookUps._crafts_sentence(look, reading))


if __name__ == "__main__":
    unittest.main()
