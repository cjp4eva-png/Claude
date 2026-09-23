"""A way whose source shares the row's own name says which is which (block 15,
section 1d; list item 91).

"Dragon's Stand: Commander's Choice Chest ... it comes out of Dragon's Stand:
Commander's Choice Chest (container)" was true - the Gizmo 104906 comes out of
the Container 104894, two items with one name - and read as nonsense.
"""

from __future__ import annotations

import unittest

from compass.everywhere import Everywhere, _plain_page


class _Data:
    """The wiki's facts, as far as this needs them: a page's game id."""

    def __init__(self, ids: dict[str, int]) -> None:
        self.by_page = {page: [type("Fact", (), {"property": "Has game id", "value": str(game_id)})()]
                        for page, game_id in ids.items()}


def a_lookup(ids: dict[str, int]) -> Everywhere:
    found = Everywhere.__new__(Everywhere)
    found._data = _Data(ids)
    return found


class TheSentenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.lookup = a_lookup({"Dragon's Stand: Commander's Choice Chest (container)": 104894})

    def test_a_source_of_another_name_is_said_as_it_was(self) -> None:
        self.assertEqual("it comes out of Amnytas: Hero's Choice Chest",
                         self.lookup.source_words("it comes out of", "Amnytas: Hero's Choice Chest",
                                                  row_name="Pouch of Stardust", item_id=1))

    def test_the_container_of_the_same_name_says_which_is_which(self) -> None:
        self.assertEqual("it comes out of the container of the same name (a different item, 104894)",
                         self.lookup.source_words("it comes out of", "Dragon's Stand: Commander's Choice Chest (container)",
                                                  row_name="Dragon's Stand: Commander's Choice Chest", item_id=104906))

    def test_the_gw2app_way_says_it_too(self) -> None:
        self.assertEqual("open the container of the same name (a different item, 104894)",
                         self.lookup.source_words("open", "Dragon's Stand: Commander's Choice Chest",
                                                  row_name="Dragon's Stand: Commander's Choice Chest", item_id=104906,
                                                  source_id=104894))

    def test_with_no_id_on_record_it_still_says_it_is_another_item(self) -> None:
        self.assertEqual("it comes out of the container of the same name (a different item)",
                         a_lookup({}).source_words("it comes out of", "A Chest (container)",
                                                   row_name="A Chest", item_id=5))

    def test_a_place_or_a_vendor_of_the_same_name_is_not_an_item(self) -> None:
        # Raven Egg is gathered from the Raven Egg node: the node is no item, so
        # "(a different item)" was wrong of it (the six-plan sweep, 23 September).
        self.assertEqual("gather it from the place of the same name (not the item itself)",
                         a_lookup({}).source_words("gather it from", "Raven Egg", row_name="Raven Egg", item_id=7))
        self.assertEqual("sold by the vendor of the same name (not the item itself)",
                         a_lookup({}).source_words("sold by", "Bandit Crest", row_name="Bandit Crest", item_id=8))

    def test_the_wikis_disambiguator_is_not_part_of_the_name(self) -> None:
        self.assertEqual("Dragon's Stand: Commander's Choice Chest",
                         _plain_page("Dragon's Stand: Commander's Choice Chest (container)"))
        self.assertEqual("Mystic Coin", _plain_page("Mystic Coin"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
