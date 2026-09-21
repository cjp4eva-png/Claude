"""A locked collection's row says WHAT unlocks it (block 13, section 1a).

Block 12 put one blanket sentence - "how to unlock it is behind the i" - on
every locked collection, and Compass's own check went from 45 of 45 to 44 of
45.  The row now carries short words made from the wiki's own sentence (its
lead-in cut off, its first letter lowered); the whole sentence stays behind
the row's "i"; a sentence that starts some other way is carried whole; where
no source says anything, everywhere.py's own words.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.projects import plan as P
from compass.projects.plan import Line, PlanBuilder, what_unlocks_in_short

KEPT = Path(__file__).parent / "data" / "unlock-sentences-2026-09-20.json"


class TheShortWordsTests(unittest.TestCase):
    """The wiki's ways of leading in, each cut off."""

    CASES = {
        "To unlock this collection, you need to loot a victory chest from any of the available Raid encounters.":
            "loot a victory chest from any of the available Raid encounters",
        "Actually, you need to craft Unbound (which requires completing Ad Infinitum III) and then talk to "
        "Kelvei to unlock the collection.":
            "craft Unbound (which requires completing Ad Infinitum III) and then talk to Kelvei to unlock the "
            "collection",
        "The collection itself is unlocked by consuming a Bandit Combat Journal.": "consuming a Bandit Combat Journal",
        "It is unlocked in the collections tab upon consuming a Holiday Display Case.": "consuming a Holiday Display Case",
        "It is unlocked after completing Twice Stricken, the seventh chapter of the Janthir Wilds story.":
            "after completing Twice Stricken, the seventh chapter of the Janthir Wilds story",
        "This collection is unlocked once you've crafted Perfected Longbow.": "once you've crafted Perfected Longbow",
        "The collection is unlocked by crafting the Ectoplasm-Infused Vision Crystal, and upon completion rewards "
        "Eclipse.": "crafting the Ectoplasm-Infused Vision Crystal",
        "Missing Brood is an Inner Nayos: Citadel of Zakiros achievement, unlocked after completing the story "
        "chapter Sovereign of Nayos.": "after completing the story chapter Sovereign of Nayos",
        "Toy Tonic Tippler is a Festival Collections achievement unlocked by consuming the Fancy Holiday Tonic "
        "Cabinet.": "consuming the Fancy Holiday Tonic Cabinet",
        "The achievement is initially hidden and can be unlocked by completing both the Olaf Olafson's Secret and "
        "the Treasure Sleuth collection achievements.":
            "completing both the Olaf Olafson's Secret and the Treasure Sleuth collection achievements",
        "To Unlock: Complete the Envoy Armor I collection, and then speak with a crafter in Lion's Arch.":
            "complete the Envoy Armor I collection, and then speak with a crafter in Lion's Arch",
        "Ad Infinitum II: Upper Bound is a Legendary Backpacks collection achievement that requires items from the "
        "Fractals of the Mists in combination with some specific tasks, and can be unlocked by Kelvei after Ad "
        "Infinitum I: Finite Result.": "by Kelvei after Ad Infinitum I: Finite Result",
        # The second sentence is the one that says it.
        "Jormag Defense Guide is a Rare Collections achievement that requires the player to unlock all of the "
        "skins. It is unlocked in the collections tab upon consuming a Jormag's Claw Fragment.":
            "consuming a Jormag's Claw Fragment",
    }

    def test_each_lead_in_is_cut_off_and_the_first_letter_lowered(self) -> None:
        for sentence, short in self.CASES.items():
            self.assertEqual(short, what_unlocks_in_short(sentence), sentence)

    def test_a_sentence_that_starts_another_way_is_carried_whole(self) -> None:
        for whole in ("Higher tiers will automatically unlock the collection.",
                      "Skyscale Toys is part of the Raising Skyscales achievements to unlock the Skyscale mount."):
            self.assertEqual(whole.rstrip("."), what_unlocks_in_short(whole))

    def test_a_long_whole_sentence_keeps_its_cut_mark(self) -> None:
        long_one = "Mastery " + "and more words " * 30 + "at the end."
        said = what_unlocks_in_short(long_one)
        self.assertTrue(said.endswith("..."), said)
        self.assertLessEqual(len(said), P.PROSE_ON_A_LINE + 3)

    def test_every_sentence_the_load_held_gives_words_never_a_blanket(self) -> None:
        kept = json.loads(KEPT.read_text(encoding="utf-8"))["sentences"]
        self.assertEqual(58, len(kept))
        for name, sentence in kept.items():
            said = what_unlocks_in_short(sentence)
            self.assertTrue(said, name)
            self.assertNotIn("behind the i", said, name)
            self.assertFalse(said.lower().startswith(("to unlock", "it is unlocked", "this collection is",
                                                      "the collection is", "actually,")), name)
        self.assertFalse(hasattr(P, "UNLOCK_BEHIND_THE_I"), "the blanket sentence is gone")


class TheRowTests(unittest.TestCase):
    """The locked collection's row itself."""

    @staticmethod
    def _builder(says: str) -> PlanBuilder:
        builder = PlanBuilder.__new__(PlanBuilder)
        builder.graph = SimpleNamespace(account=SimpleNamespace(area_observed=lambda area: True, achievements={}))
        builder._everywhere = SimpleNamespace(what_unlocks=lambda name: says)
        builder.acquisition_text = {}
        return builder

    def test_coalescence_reads_the_way_the_golden_question_asks(self) -> None:
        builder = self._builder("To unlock this collection, you need to loot a victory chest from any of the "
                                "available [[Raid]] encounters.")
        line = Line(state="READY", kind="collect", step="Coalescence I: Unbridled", need=1, have=0)
        said = builder._not_unlocked({"id": 4035, "name": "Coalescence I: Unbridled",
                                      "flags": ["RequiresUnlock"]}, line)
        self.assertEqual("loot a victory chest from any of the available Raid encounters", said)
        self.assertEqual("To unlock this collection, you need to loot a victory chest from any of the "
                         "available Raid encounters", line.explain)

    def test_nothing_on_record_is_said_through_the_one_lookup(self) -> None:
        from compass.everywhere import NOT_KNOWN_UNLOCK

        builder = self._builder("")
        self.assertEqual(NOT_KNOWN_UNLOCK, builder._not_unlocked({"id": 2268, "name": "Astralaria IV: The Cosmos",
                                                                  "flags": ["RequiresUnlock"]}))


if __name__ == "__main__":
    unittest.main()
