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

    def test_with_no_sentence_the_part_that_opens_it_is_named(self) -> None:
        """Block 14, section 4a: the collection's own parts are asked."""
        from compass.everywhere import NOT_KNOWN_UNLOCK, PartThatOpens

        builder = self._builder("")
        part = PartThatOpens(name="Astralaria Vol. 4", item_id=72051,
                             words="its part Astralaria Vol. 4: purchasable after crafting The Mechanism and "
                                   "training the Scholar of Secrets mastery (Grandmaster Craftsman Hobbs, "
                                   "Lion's Arch)",
                             whole="Astralaria Vol. 4: Purchasable after crafting The Mechanism and training the "
                                   "Scholar of Secrets mastery; Vendor Area Zone Cost Notes.")
        builder._everywhere = SimpleNamespace(what_unlocks=lambda name: "", parts_that_open=lambda record: [part])
        line = Line(state="READY", kind="collect", step="Astralaria IV: The Cosmos", need=54, have=0)
        said = builder._not_unlocked({"id": 2268, "name": "Astralaria IV: The Cosmos",
                                      "flags": ["RequiresUnlock"]}, line)
        self.assertEqual(f"{NOT_KNOWN_UNLOCK} · its part Astralaria Vol. 4: purchasable after crafting The "
                         "Mechanism and training the Scholar of Secrets mastery (Grandmaster Craftsman Hobbs, "
                         "Lion's Arch)", said)
        self.assertIn("Astralaria Vol. 4: Purchasable after crafting The Mechanism", line.explain,
                      "the whole text goes behind the i")


class ThePartsAreAskedTests(unittest.TestCase):
    """everywhere.parts_that_open, on a world of its own."""

    COLLECTION = "Astralaria IV: The Cosmos"

    def _look(self, *, vol4_requires: str = "Scholar of Secrets", text: str | None = None):  # noqa: ANN202
        from compass.everywhere import Everywhere
        from compass.projects.requirements import Fact, RequirementData

        names = {76841: "Incomplete Star Charts", 72051: "Astralaria Vol. 4", 70965: "Weighted Golem Cube"}
        items = {i: SimpleNamespace(id=i, name=n) for i, n in names.items()}
        by_name = {n: items[i] for i, n in names.items()}

        def offer(requirement: str):  # noqa: ANN202
            return SimpleNamespace(vendor_name="Grandmaster Craftsman Hobbs", requirement=requirement,
                                   locations=("Trader's Forum",), x=48845.0, y=30966.5)

        offers = {72051: [offer(vol4_requires)], 76841: [offer("")], 70965: [offer(self.COLLECTION)]}
        graph = SimpleNamespace(reference=SimpleNamespace(items=items, by_name=lambda n: by_name.get(n)),
                                curated=SimpleNamespace(vendor_offers=lambda i: offers.get(int(i), [])),
                                places=SimpleNamespace(resolve_map=lambda locations, x, y:
                                                       SimpleNamespace(name="Lion's Arch")))
        facts = [Fact(page="Weighted Golem Cube", property="Is part of collection", value=self.COLLECTION,
                      group="collection", pulled_at="")]
        look = Everywhere(reference_dir=Path("nowhere"), graph=graph, data=RequirementData(facts))
        look._acquisition = {"Astralaria Vol. 4": text if text is not None else (
            "Purchasable after crafting The Mechanism and training the Scholar of Secrets mastery; Vendor Area "
            "Zone Cost Notes. Grandmaster Craftsman Hobbs Trader's Forum Lion's Arch 80 Requires the mastery "
            "Scholar of Secrets and the skin The Mechanism"),
            "Incomplete Star Charts": "Found in the chest inside the treasure room of the Collapsed Observatory"}
        record = {"id": 2268, "name": self.COLLECTION,
                  "bits": [{"type": "Item", "id": 76841}, {"type": "Item", "id": 72051}]}
        return look.parts_that_open(record)

    def test_the_part_sold_behind_a_requirement_of_its_own_is_the_one_named(self) -> None:
        found = self._look()
        self.assertEqual(["Astralaria Vol. 4"], [p.name for p in found])
        self.assertEqual("its part Astralaria Vol. 4: purchasable after crafting The Mechanism and training the "
                         "Scholar of Secrets mastery (Grandmaster Craftsman Hobbs, Lion's Arch)", found[0].words)
        self.assertTrue(found[0].whole.startswith("Astralaria Vol. 4: Purchasable after crafting"))

    def test_a_part_the_collection_itself_is_asked_for_is_not_what_opens_it(self) -> None:
        """Weighted Golem Cube, a part by the wiki's facts, is sold only with the collection open."""
        self.assertNotIn("Weighted Golem Cube", [p.name for p in self._look()])

    def test_a_part_with_a_page_but_no_requirement_is_not_named(self) -> None:
        """Incomplete Star Charts has a page and a seller of its own: what he gets once it is open."""
        self.assertNotIn("Incomplete Star Charts", [p.name for p in self._look()])

    def test_with_no_page_of_its_own_the_offer_says_it(self) -> None:
        found = self._look(text="")
        self.assertEqual("its part Astralaria Vol. 4: sold by Grandmaster Craftsman Hobbs, requires Scholar of "
                         "Secrets (Lion's Arch)", found[0].words)

    def test_nothing_sold_behind_a_requirement_names_nothing(self) -> None:
        self.assertEqual([], self._look(vol4_requires=""))


if __name__ == "__main__":
    unittest.main()
