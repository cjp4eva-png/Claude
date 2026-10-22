"""A bags' spot names the item the bags watch (block 58, section 3; his 430; the block-57 check's Finding 9).

At 8a96340 a parked spot's row named its first three items - Potato (node): "Dandelion Blossom, Garden Potato Eye,
Potato" - not the items its chip is answered by (Garden Potato Eye and Purple Potato), so nothing on the screen said
what the bags watch.  Now on the 12 bags' spots the row's item words name the watched items first ("watched: Garden
Potato Eye, Purple Potato · also ..."); on the 42 spots that are his own tick, unchanged.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.command import Mine
from compass.everywhere import Way
from compass.projects import ProjectStore
from compass.screens import command
from compass.sources import wiki_spots

from tests.compass_support import temp_root

UTC = _dt.timezone.utc
NOW = _dt.datetime(2026, 10, 13, 23, 55, tzinfo=UTC)
DANDELION, EYE, POTATO, GREEN, PURPLE = 62942, 91838, 12135, 75762, 91788

POTATO_NODE = wiki_spots.Spot(what="Potato (node)", page="Potato (node)", map_name="",
                              gives=[{"item": "Dandelion Blossom", "item_id": DANDELION, "how": "gathered"},
                                     {"item": "Garden Potato Eye", "item_id": EYE, "how": "gathered"},
                                     {"item": "Potato", "item_id": POTATO, "how": "gathered"},
                                     {"item": "Pouch of Green Pigment", "item_id": GREEN, "how": "gathered"},
                                     {"item": "Purple Potato", "item_id": PURPLE, "how": "gathered"}])
CHEST = wiki_spots.Spot(what="Large Chest of Vigilance", page="Large Chest of Vigilance", map_name="Bjora Marches",
                        gives=[{"item": "Azurite Orb", "item_id": 1, "how": "gathered"},
                               {"item": "Cotton Scrap", "item_id": 2, "how": "gathered"},
                               {"item": "Darksteel Ingot", "item_id": 3, "how": "gathered"},
                               {"item": "Eitrite Ingot", "item_id": 4, "how": "gathered"}])
SPOTS = {POTATO_NODE.what: POTATO_NODE, CHEST.what: CHEST}
OWN = {POTATO_NODE.what: (EYE, PURPLE), CHEST.what: ()}


class TheItemWords(unittest.TestCase):
    def test_a_bags_spot_names_the_watched_items_first(self) -> None:
        self.assertEqual("watched: Garden Potato Eye, Purple Potato · also Dandelion Blossom, Potato, Pouch of Green "
                         "Pigment", command.spot_item_words(POTATO_NODE, OWN[POTATO_NODE.what]))

    def test_a_spot_of_his_own_tick_keeps_its_first_three_items(self) -> None:
        self.assertEqual("Azurite Orb, Cotton Scrap, Darksteel Ingot", command.spot_item_words(CHEST, ()))
        self.assertEqual("Azurite Orb, Cotton Scrap, Darksteel Ingot", command.spot_item_words(CHEST, None))

    def test_a_spot_whose_every_item_is_watched_says_no_also(self) -> None:
        self.assertEqual("watched: Garden Potato Eye, Purple Potato",
                         command.spot_item_words(wiki_spots.Spot(what="x", page="x", gives=POTATO_NODE.gives[1:2]
                                                                 + POTATO_NODE.gives[4:]), OWN[POTATO_NODE.what]))


class TheRow(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        for spot in SPOTS.values():
            self.mine.add(spot.what, kind=command.PARKING_KIND, cadence="daily")

    def rows(self, own) -> dict:  # noqa: ANN001
        built = command.build(ProjectStore([]), {}, mine=self.mine, spots=SPOTS, archive=None, now=NOW, own=own)
        return {row["name"]: row["detail"] for row in built["checklist"]["yours"]}

    def test_the_rows_on_your_list(self) -> None:
        rows = self.rows(OWN)
        self.assertEqual(f"{POTATO_NODE.where} · watched: Garden Potato Eye, Purple Potato · also Dandelion Blossom, "
                         "Potato, Pouch of Green Pigment · parked by you", rows[POTATO_NODE.what])
        self.assertEqual(f"{CHEST.where} · Azurite Orb, Cotton Scrap, Darksteel Ingot · parked by you", rows[CHEST.what])

    def test_without_the_own_items_every_row_as_before(self) -> None:
        self.assertEqual(f"{POTATO_NODE.where} · Dandelion Blossom, Garden Potato Eye, Potato · parked by you",
                         self.rows(None)[POTATO_NODE.what])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
