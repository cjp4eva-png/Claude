"""The Drops tab's words by kind: chests and bags "opened:", salvage items "salvaged:", the rest "used:" (block 36,
section 1; the check of cef1e4f, Finding 1; his 42).

Block 35 chose the verb of the "from" cell by the source item's type alone: a Container opened, gear salvaged,
anything else of a known type used.  So a chest the game files as a Gizmo read "used: Castora: Hero's Choice
Chest", and a salvage item filed as a Trophy "used: Salvageable Hide".  The API's own record says what they are:
the chest's description begins "Double-click to open.", the salvage item's is "Salvage Item".  The verb is now
the type's AND those words' - one rule, ``drops.verb_of`` - and the words are read with the reference, in the
same pass that loads every item (``ReferenceData.ways``).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.blackbox import Event
from compass.drops import (KIND_COIN, KIND_DROP, OPENED, SALVAGED, USED, classify, classify_all, verb_of, way_of,
                           where_you_got_it)

AT = "2026-09-28T02:11:31.0000000+00:00"
#: The API's own ids, types and descriptions (reference api-items, read 30 September).
BOX, CASTORA, HIDE, KR, MOTE, AXE, BOOST, GLOB = 88145, 105822, 22331, 86374, 89140, 30684, 78599, 19721
TYPES = {BOX: "Container", CASTORA: "Gizmo", HIDE: "Trophy", KR: "Consumable", MOTE: "CraftingMaterial",
         AXE: "Weapon", BOOST: "Gizmo", GLOB: "Trophy"}
SAID = {BOX: "Double-click to open.", CASTORA: "Double-click to open.\nContains materials from Castora.",
        HIDE: "Salvage Item", KR: "Double-click to gain 200 karma.", MOTE: "Can be refined into piles of lucent crystals.",
        AXE: "", BOOST: "Double-click for more information. <br><br><c=@flavor>For advanced players.</c>",
        GLOB: "Salvage Item"}
WAYS = {i: way_of(words) for i, words in SAID.items() if way_of(words)}
NAMES = {BOX: "Zephyrite Supply Box", CASTORA: "Castora: Hero's Choice Chest", HIDE: "Salvageable Hide",
         KR: "Karmic Retribution", MOTE: "Lucent Mote", AXE: "Axe of the Unseen", BOOST: "Level-80 Boost",
         GLOB: "Glob of Ectoplasm"}


def row(n: int, kind: str, entity: int, quantity: int, name: str, *, source_id: int | None = None,
        source: str = "") -> Event:
    return Event(id=0, dedup_key=f"drflive:c:{n}:{kind[0]}:{entity}", occurred_at=AT, character="Sal De Frutas",
                 entity_kind=kind, entity_id=entity, quantity=quantity, name=name,
                 source_name=source or (NAMES.get(source_id, "") if source_id is not None else ""),
                 source_entity_id=source_id)


def says(event: Event) -> str:
    return classify(event, siblings=[event], item_types=TYPES, item_ways=WAYS).says


class TheRecordsOwnWords(unittest.TestCase):
    def test_what_the_first_sentence_says(self) -> None:
        self.assertEqual(OPENED, way_of("Double-click to open.\nContains materials from Castora."))
        self.assertEqual(OPENED, way_of("Double-click to open. Contains:\n• Fallen Balthazar Outfit"))
        self.assertEqual(OPENED, way_of("Double-click to open."))
        self.assertEqual(SALVAGED, way_of("Salvage Item"))
        self.assertEqual(SALVAGED, way_of("Salvage Item\n<c=@Flavor> Elona's cobblers are probably deserving of more "
                                          "praise</c>"), "Mostly-Digested Boots: a line of flavour under it")
        for words in ("Double-click to open the Mystic Forge.", "Double-click to open a rift to the Mists.",
                      "Double-click to open a carton of rotten eggs.", "Double-click to gain 200 karma.",
                      "Awards your choice of items. Double-click to open.", "Salvage Items for you", "", None):
            self.assertEqual("", way_of(words), words)

    def test_the_one_rule(self) -> None:
        self.assertEqual(OPENED, verb_of("Container"))
        self.assertEqual(OPENED, verb_of("Gizmo", OPENED))
        self.assertEqual(OPENED, verb_of("Consumable", OPENED))
        self.assertEqual(SALVAGED, verb_of("Weapon"))
        self.assertEqual(SALVAGED, verb_of("Trophy", SALVAGED))
        self.assertEqual(USED, verb_of("Trophy"))
        self.assertEqual(USED, verb_of("CraftingMaterial"))
        self.assertEqual("", verb_of(""), "no type on record: no verb")


class TheThreeBeginningsHeChose(unittest.TestCase):
    """Block 37, section 3 (the check of f5bae75, Finding 2; his 76): of the 55 things that still read "used:", the
    seven he named are opened - their descriptions begin "Contains", "Double-click to pick your choice of rewards" or
    "Sift through", as the API writes them (reference api-items, read 30 September)."""

    SEVEN = {
        "Bava Nisos: Commander's Choice Chest": "Double-click to pick your choice of rewards.",
        "Convergence: Nexus of Eternity Commander's Choice Chest": "Double-click to pick your choice of rewards.",
        "Package of Old Equipment": "Contains previously equipped items. Can be opened after ending level boost.",
        "Bag of Fractal Relics": "Contains 15 Fractal Relics.",
        "Handful of Fractal Relics": "Contains 3 Fractal Relics. Right-click to consume them all.",
        "Pile of Silky Sand": "Sift through 10 piles of sand for a chance to find something valuable.",
        "Birthday Card": "Contains 5000 Karma.",
    }

    def test_the_seven_are_opened(self) -> None:
        for name, words in self.SEVEN.items():
            self.assertEqual(OPENED, way_of(words), name)

    def test_what_he_did_not_choose_stays_used(self) -> None:
        for words in ("Double-click to exchange for items. Available in Black Lion Chests.",
                      "Double-click to exchange for items, or take this ticket to a Black Lion Weapons Specialist.",
                      "Consume to deposit into wallet.", "Double-click to gain 50 luck.",
                      "Collect enough scraps to turn in at a Black Lion Weapon Specialist to receive a Claim Ticket.",
                      "This item only has value as part of a collection.", "A sugary, delicious, chewy treat."):
            self.assertEqual("", way_of(words), words)

    def test_a_row_out_of_a_consumable_bag_reads_opened(self) -> None:
        bag = 75919
        relic = row(14, "currency", 7, 15, "Fractal Relic", source_id=bag, source="Bag of Fractal Relics")
        said = classify(relic, siblings=[relic], item_types={bag: "Consumable"},
                        item_ways={bag: way_of("Contains 15 Fractal Relics.")})
        self.assertEqual("opened: Bag of Fractal Relics", said.says)


class OneRowOfEachRule(unittest.TestCase):
    def test_a_container_is_opened(self) -> None:
        self.assertEqual("opened: Zephyrite Supply Box", says(row(1, "item", MOTE, 1, "Lucent Mote", source_id=BOX)))

    def test_a_gizmo_chest_is_opened_by_its_own_words(self) -> None:
        self.assertEqual("opened: Castora: Hero's Choice Chest",
                         says(row(2, "item", MOTE, 3, "Lucent Mote", source_id=CASTORA)))

    def test_a_trophy_salvage_item_is_salvaged(self) -> None:
        self.assertEqual("salvaged: Salvageable Hide",
                         says(row(3, "item", 19732, 2, "Hardened Leather Section", source_id=HIDE)))

    def test_a_consumable_he_uses_is_used(self) -> None:
        self.assertEqual("used: Karmic Retribution", says(row(4, "currency", 2, 200, "Karma", source_id=KR)))

    def test_a_crafting_material_is_used(self) -> None:
        self.assertEqual("used: Lucent Mote", says(row(5, "item", 89271, 1, "Pile of Lucent Crystal", source_id=MOTE)))

    def test_gear_is_salvaged(self) -> None:
        self.assertEqual("salvaged: Axe of the Unseen", says(row(6, "item", GLOB, 1, "Glob of Ectoplasm", source_id=AXE)))

    def test_a_thing_with_no_type_says_only_what_it_came_out_of(self) -> None:
        self.assertEqual("out of Something New",
                         says(row(7, "item", MOTE, 1, "Lucent Mote", source_id=999999, source="Something New")))

    def test_a_gizmo_whose_words_open_nothing_is_used(self) -> None:
        self.assertEqual("used: Level-80 Boost", says(row(8, "item", AXE, 1, "Axe of the Unseen", source_id=BOOST)))

    def test_a_coin_row_out_of_a_gizmo_chest_reads_the_same(self) -> None:
        coin = row(9, "currency", 1, 125, "Coin", source_id=CASTORA)
        said = classify(coin, siblings=[coin], item_types=TYPES, item_ways=WAYS)
        self.assertEqual((KIND_COIN, "opened: Castora: Hero's Choice Chest"), (said.kind, said.says))

    def test_without_the_words_it_reads_as_block_35_did(self) -> None:
        drop = row(10, "item", MOTE, 3, "Lucent Mote", source_id=CASTORA)
        self.assertEqual("used: Castora: Hero's Choice Chest",
                         classify(drop, siblings=[drop], item_types=TYPES).says)

    def test_the_whole_day_hands_the_words_to_every_row(self) -> None:
        rows = [row(11, "item", MOTE, 1, "Lucent Mote", source_id=CASTORA),
                row(12, "item", 19732, 1, "Hardened Leather Section", source_id=HIDE)]
        said = [verdict.says for _, verdict in classify_all(rows, item_types=TYPES, item_ways=WAYS)]
        self.assertEqual(["opened: Castora: Hero's Choice Chest", "salvaged: Salvageable Hide"], said)
        self.assertEqual(KIND_DROP, classify_all(rows, item_types=TYPES, item_ways=WAYS)[0][1].kind)

    def test_where_you_got_it_says_it_the_same_way(self) -> None:
        drop = row(13, "item", MOTE, 2, "Lucent Mote", source_id=CASTORA)

        class Archive:
            def history_for(self, item_id, limit=50):  # noqa: ANN001, ANN201
                return [drop]

            def first_day(self) -> str:
                return "2026-08-11"

            def item_types(self, ids):  # noqa: ANN001, ANN201
                return {i: TYPES[i] for i in ids if i in TYPES}

        said = where_you_got_it(Archive(), MOTE, item_ways=WAYS)
        self.assertEqual(["opened: Castora: Hero's Choice Chest"], [r["from"] for r in said["rows"]])


class TheChestsOwnRow(unittest.TestCase):
    """Block 39, section 2 (the block-37 check's FINDING 3; his 115): what comes out of a chest reads "opened: Bag of
    Fractal Relics" since blocks 36 and 37, but the chest's own row - the chest leaving his bags - read "used: it gave
    Fractal Relic" for every source, Containers too ("21:44:03 Bag of Fractal Relics -5 · used: it gave Fractal
    Relic").  Its verb is now the chest's own way, by the rule the rows of what came out of it are said by
    (``verb_of``): "opened: it gave ..." for a thing that is opened, "salvaged: it gave ..." for gear, "used: it
    gave ..." for the rest."""

    BAG, CHOICE, RELIC, URSUS = 75919, 101848, 7, 100589
    MORE_TYPES = {BAG: "Consumable", CHOICE: "Gizmo"}
    MORE_WAYS = {BAG: way_of("Contains 15 Fractal Relics."),
                 CHOICE: way_of("Double-click to pick your choice of rewards.")}

    def judged(self, *rows: Event, ways: dict | None = None) -> dict:
        types = {**TYPES, **self.MORE_TYPES}
        ways = {**WAYS, **self.MORE_WAYS} if ways is None else ways
        return {(e.entity_id, e.quantity): v.says
                for e, v in classify_all(list(rows), item_types=types, item_ways=ways)}

    def test_a_bag_that_contains_things_reads_opened_it_gave(self) -> None:
        said = self.judged(row(20, "item", self.BAG, -5, "Bag of Fractal Relics"),
                           row(20, "currency", self.RELIC, 75, "Fractal Relic", source_id=self.BAG,
                               source="Bag of Fractal Relics"))
        self.assertEqual("opened: it gave Fractal Relic", said[(self.BAG, -5)])
        self.assertEqual("opened: Bag of Fractal Relics", said[(self.RELIC, 75)], "the same verb as what came out")

    def test_a_choice_chest_reads_opened_it_gave(self) -> None:
        said = self.judged(row(21, "item", self.CHOICE, -1, "Bava Nisos: Commander's Choice Chest"),
                           row(21, "item", self.URSUS, 75, "Ursus Oblige", source_id=self.CHOICE,
                               source="Bava Nisos: Commander's Choice Chest"))
        self.assertEqual("opened: it gave Ursus Oblige", said[(self.CHOICE, -1)])

    def test_a_container_that_gave_only_coin_reads_opened_it_gave(self) -> None:
        said = self.judged(row(22, "item", BOX, -1, NAMES[BOX]), row(22, "currency", 1, 500, "Coin", source_id=BOX))
        self.assertEqual("opened: it gave 500 copper", said[(BOX, -1)])

    def test_gear_reads_salvaged_it_gave(self) -> None:
        said = self.judged(row(23, "item", AXE, -1, NAMES[AXE]),
                           row(23, "item", GLOB, 1, "Glob of Ectoplasm", source_id=AXE))
        self.assertEqual("salvaged: it gave Glob of Ectoplasm", said[(AXE, -1)])

    def test_a_thing_he_uses_reads_used_it_gave(self) -> None:
        said = self.judged(row(24, "item", KR, -1, NAMES[KR]), row(24, "currency", 2, 200, "Karma", source_id=KR))
        self.assertEqual("used: it gave Karma", said[(KR, -1)])

    def test_a_thing_with_no_type_on_record_reads_used_it_gave_as_before(self) -> None:
        said = self.judged(row(25, "item", 999999, -1, "Something New"),
                           row(25, "item", MOTE, 1, "Lucent Mote", source_id=999999, source="Something New"))
        self.assertEqual("used: it gave Lucent Mote", said[(999999, -1)])

    def test_without_the_words_a_bag_reads_as_its_type_says(self) -> None:
        said = self.judged(row(26, "item", self.BAG, -5, "Bag of Fractal Relics"),
                           row(26, "currency", self.RELIC, 75, "Fractal Relic", source_id=self.BAG,
                               source="Bag of Fractal Relics"), ways={})
        self.assertEqual("used: it gave Fractal Relic", said[(self.BAG, -5)], "a Consumable, no words read: used")


class TheWordsAreReadWithTheReference(unittest.TestCase):
    def test_the_reference_holds_the_words_of_the_things_that_say_them(self) -> None:
        from compass.graph.loaders import ReferenceData
        from tests.compass_support import temp_root

        root = temp_root() / "reference"
        (root / "api-items").mkdir(parents=True)
        lines = [json.dumps({"id": i, "name": NAMES[i], "type": TYPES[i], "rarity": "Rare", "description": SAID[i]})
                 for i in SAID]
        (root / "api-items" / "items.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        data = ReferenceData.load(root)
        self.assertEqual({BOX: OPENED, CASTORA: OPENED, HIDE: SALVAGED, GLOB: SALVAGED}, data.ways)
        self.assertEqual(len(SAID), len(data.items))

    def test_the_window_hands_them_to_every_judging(self) -> None:
        from types import SimpleNamespace

        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        app = AppState(make_settings(temp_root()))
        self.assertEqual({}, app._ways(), "before the reference is in: none")
        app.graph = SimpleNamespace(reference=SimpleNamespace(ways=dict(WAYS), items={}))
        self.assertEqual(WAYS, app._ways())
        source = Path(__file__).resolve().parents[1].joinpath("compass", "server.py").read_text(encoding="utf-8")
        self.assertEqual(4, source.count("ways=self._ways()"),
                         "a day read whole, the kept day's inputs, a drop judged at once, Where you got it: one map")


if __name__ == "__main__":
    unittest.main()
