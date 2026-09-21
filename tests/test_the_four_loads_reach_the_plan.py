"""(Block 11, section 4) What the four one-time wiki loads change on a row.

Each of these facts sits on the wiki's own pages and on no file he had:

b. what unlocks a collection the game keeps shut - nineteen steps of his Ad
   Infinitum plan were behind one of those;
c. the rank an offer wants - the plan called General's Wings of War "waiting"
   while the game stops him at rank 200 and he is 107;
d. what an "all eleven" achievement is counting - his four Ascension rows read
   "0 of 0 done".

The rows here are the real ones, written into a scratch reference folder in the
shape the loads write them.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.account import AccountState, AchievementProgress, AreaStatus
from compass.everywhere import Everywhere
from compass.graph import Graph
from compass.projects import BLOCKED, Line, PlanBuilder

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world

HEADER = {"_compass": {"endpoint": "test", "fetched_at": "2026-09-20T00:00:00+00:00"}}


def a_dataset(reference: Path, name: str, filename: str, rows: list[dict]) -> None:
    """One of the four loads, as its own fetch writes it."""
    folder = reference / name
    folder.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(HEADER)] + [json.dumps(row) for row in rows]
    (folder / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")


class ARankTheGameWantsTests(unittest.TestCase):
    """(c) A rank he has not reached is the game stopping him, not a queue."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.reference = self.root / "reference"
        a_dataset(self.reference, "wiki-ranks", "ranks.jsonl", [
            {"page": "General's Wings of War", "item_id": 81288,
             "acquisition": "* Only available if you are at least WvW rank 200.",
             "lead": "", "notes": "", "record_version": "1"}])
        ref, market = build_world(self.root)
        self.account = AccountState(account_record={"wvw_rank": 107})
        self.account.areas["account"] = AreaStatus("account", True)
        self.graph = Graph(ref, market, self.account)
        self.builder = PlanBuilder(graph=self.graph)
        self.builder._everywhere = Everywhere(reference_dir=self.reference, graph=self.graph)

    def a_row(self) -> Line:
        line = Line(state="READY", kind="buy", step="General's Wings of War", need=1, have=0,
                    item_id=81288, how="Legendary Retired Commander Burn Razor, Armistice Bastion")
        self.builder._rank_gate(line)
        return line

    def test_the_row_is_blocked_and_says_how_far_off_he_is(self) -> None:
        line = self.a_row()
        self.assertEqual(BLOCKED, line.state)
        self.assertIn("reach WvW rank 200", line.unblock)
        self.assertIn("you are 107, 93 to go", line.unblock)

    def test_it_also_says_where_rank_comes_from(self) -> None:
        self.assertIn("World versus World", self.a_row().unblock)

    def test_a_rank_he_already_has_says_nothing(self) -> None:
        self.account.account_record["wvw_rank"] = 400
        line = self.a_row()
        self.assertEqual("READY", line.state)
        self.assertEqual("", line.unblock)
        self.assertNotIn("rank", line.how, "a requirement he meets is not news")

    def test_an_offer_with_no_rank_rule_is_untouched(self) -> None:
        line = Line(state="READY", kind="buy", step="Something Else", need=1, have=0, item_id=999,
                    how="a seller")
        self.builder._rank_gate(line)
        self.assertEqual("READY", line.state)
        self.assertEqual("a seller", line.how)


class WhatUnlocksACollectionTests(unittest.TestCase):
    """(b) A collection the game keeps shut says what opens it."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.reference = self.root / "reference"
        a_dataset(self.reference, "wiki-unlocks", "unlocks.jsonl", [
            {"page": "Legendary Backpack: Ad Infinitum", "achievement_id": 2963, "lead": "",
             "notes": ("* Actually, you need to craft [[Unbound]] and then talk to Kelvei to "
                       "unlock the collection."),
             "record_version": "1"}])
        ref, market = build_world(self.root)
        account = AccountState()
        account.areas["achievements"] = AreaStatus("achievements", True)
        self.graph = Graph(ref, market, account)
        self.builder = PlanBuilder(graph=self.graph)
        self.builder._everywhere = Everywhere(reference_dir=self.reference, graph=self.graph)

    def test_the_row_says_what_the_wiki_says(self) -> None:
        # Block 13, section 1a: the row says WHAT unlocks it in short words made
        # from the wiki's sentence, and the whole sentence, cleaned of its
        # markup, is behind the row's "i" (block 12, section 6c).
        from compass.projects.plan import Line

        line = Line(state="READY", kind="collect", step="Legendary Backpack: Ad Infinitum", need=1, have=0)
        said = self.builder._not_unlocked({"id": 2963, "name": "Legendary Backpack: Ad Infinitum",
                                           "flags": ["RequiresUnlock"]}, line)
        self.assertEqual("craft Unbound and then talk to Kelvei to unlock the collection", said)
        self.assertIn("talk to Kelvei", line.explain)
        self.assertIn("craft Unbound", line.explain)
        self.assertNotIn("[[", line.explain)

    def test_a_collection_nobody_wrote_about_says_so_and_nothing_else(self) -> None:
        from compass.everywhere import NOT_KNOWN_UNLOCK

        said = self.builder._not_unlocked({"id": 99, "name": "Nobody Wrote This Down",
                                           "flags": ["RequiresUnlock"]})
        self.assertEqual(NOT_KNOWN_UNLOCK, said)


class AnAchievementThatCountsOthersTests(unittest.TestCase):
    """(d) Eleven, from the last tier - and the eleven named."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.reference = self.root / "reference"
        a_dataset(self.reference, "wiki-achievement-parts", "achievement-parts.jsonl", [
            {"achievement_id": 2738, "page": "Year of the Ascension Part I",
             "parts": [{"id": 2690, "name": "League Recruit"},
                       {"id": 2707, "name": "League Conqueror"}],
             "record_version": "1"}])
        ref, market = build_world(self.root)
        self.account = AccountState(achievements={
            2690: AchievementProgress(achievement_id=2690, current=1, maximum=1, done=True),
            2707: AchievementProgress(achievement_id=2707, current=2, maximum=5, done=False)})
        self.account.areas["achievements"] = AreaStatus("achievements", True)
        self.graph = Graph(ref, market, self.account)
        self.record = {"id": 2738, "name": "Path of the Ascension I: The Thrill of Battle",
                       "requirement": "Complete all 11 Path of Ascension I achievements.",
                       "tiers": [{"count": 1}, {"count": 5}, {"count": 11}]}
        self.builder = PlanBuilder(graph=self.graph, achievements={2738: self.record})
        self.builder._everywhere = Everywhere(reference_dir=self.reference, graph=self.graph)

    def test_the_total_is_the_last_tier_not_zero(self) -> None:
        line = self.builder._collection_line(self.record, because="The Thrill of Battle")
        self.assertEqual(11, line.need, "'0 of 0 done' was the row before this")
        self.assertEqual(0, line.have)

    def test_the_ones_it_counts_are_named_with_his_own_progress(self) -> None:
        line = self.builder._collection_line(self.record, because="The Thrill of Battle")
        self.assertIn("It counts 2 achievements", line.explain)
        self.assertIn("League Recruit (done)", line.explain)
        self.assertIn("League Conqueror (2 of 5)", line.explain)

    def test_a_collection_with_parts_of_its_own_is_left_alone(self) -> None:
        record = dict(self.record, bits=[{"type": "Text", "text": "a part"}])
        line = self.builder._collection_line(record, because="something")
        self.assertEqual("", line.explain)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
