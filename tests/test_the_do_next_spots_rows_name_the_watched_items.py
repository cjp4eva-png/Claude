"""The Do next spots rows name the watched items (block 59, section 3; his 437; the block-58 report's Finding 4).

At b649fce the "loot your parked spots" line's rows still named each spot's first three items - Potato (node)
"Dandelion Blossom, Garden Potato Eye, Potato" - while Your list's row said "watched: Garden Potato Eye, Purple Potato"
since block 58.  Now those rows use the same words as Your list's row (one function, ``spot_item_words``): the watched
items on the 12 bags' spots, the first three items on the 42 his-own-tick spots, unchanged.
"""

from __future__ import annotations

import unittest

from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root
from tests.test_a_bags_spot_names_the_item_the_bags_watch import CHEST, NOW, OWN, POTATO_NODE, SPOTS


class TheDoNextSpotsRows(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        for spot in SPOTS.values():
            self.mine.add(spot.what, kind=command.PARKING_KIND, cadence="daily")

    def built(self, own) -> dict:  # noqa: ANN001
        return command.build(ProjectStore([]), {}, mine=self.mine, spots=SPOTS, archive=None, now=NOW, own=own)

    def looting(self, built: dict) -> dict:
        line = next(a for a in built["do_next"]["actions"] if a["step"] == command.LOOT_YOUR_SPOTS)
        return {row["step"]: row["how"] for row in line["behind"]}

    def test_the_rows_say_what_your_list_says(self) -> None:
        built = self.built(OWN)
        rows = self.looting(built)
        self.assertEqual(f"{POTATO_NODE.where} · watched: Garden Potato Eye, Purple Potato · also Dandelion Blossom, "
                         "Potato, Pouch of Green Pigment", rows[POTATO_NODE.what])
        self.assertEqual(f"{CHEST.where} · Azurite Orb, Cotton Scrap, Darksteel Ingot", rows[CHEST.what])
        yours = {row["name"]: row["detail"] for row in built["checklist"]["yours"]}
        for what, how in rows.items():
            self.assertEqual(f"{how} · parked by you", yours[what], "the same words as Your list's row")

    def test_without_the_own_items_the_first_three_as_before(self) -> None:
        rows = self.looting(self.built(None))
        self.assertEqual(f"{POTATO_NODE.where} · Dandelion Blossom, Garden Potato Eye, Potato", rows[POTATO_NODE.what])

    def test_the_line_alone_takes_the_own_items(self) -> None:
        line = command.loot_your_spots(self.mine, SPOTS, None, NOW, None, landed={}, own=OWN)
        rows = {row["step"]: row["how"] for row in line.behind}
        self.assertIn("watched: Garden Potato Eye, Purple Potato", rows[POTATO_NODE.what])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
