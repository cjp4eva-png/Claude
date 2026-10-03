"""Block 44, section 1(c) (his 274; the block-43 check's Finding 9): the refresh job reads the game's legends list
BEFORE the rotations' builds in a pass.

A pass refreshes what is due in the order the sources are registered: the curated ones, the web sources, then the
game's datasets - so at the first pass after block 43's install the rotations (the 23rd of 71) read every build before
api-legends (the 71st) was on disk, and the ten revenant builds said "the game's legends list is not read on this PC
yet" for an hour.  A source now names the datasets it reads while it is made (``reads_first``); when both are due,
those come first.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from gw2api.settings import Settings

from compass.pipeline import Fetched, ReferenceSource, ReferenceStore, Validation
from compass.rotations.source import SnowCrowsRotationsSource

from tests.compass_support import FakeClock, make_settings, temp_root


class Named(ReferenceSource):
    kind = "test"
    confidence = "curated"
    live_filename = "it.json"

    def __init__(self, name: str, reads_first: tuple[str, ...] = ()) -> None:
        self.name = name
        self.reads_first = reads_first

    def fetch(self, staging: Path, settings: Settings) -> Fetched:  # pragma: no cover - never refreshed here
        raise AssertionError("not refreshed in this test")

    def validate(self, path: Path) -> Validation:  # pragma: no cover
        return Validation()


class TheOrderTests(unittest.TestCase):
    def store(self, *sources: ReferenceSource) -> ReferenceStore:
        return ReferenceStore(make_settings(temp_root()), list(sources), clock=FakeClock())

    def test_the_legends_list_comes_before_the_rotations_that_read_it(self) -> None:
        store = self.store(Named("mysticcrafting"), Named("snowcrows-rotations", ("api-legends",)),
                           Named("estreya"), Named("api-legends"))
        due = store.what_is_due()
        self.assertEqual(["mysticcrafting", "api-legends", "snowcrows-rotations", "estreya"], [n for n, _ in due])
        self.assertTrue(all(why == "never loaded" for _, why in due))

    def test_a_dataset_read_first_that_is_not_due_changes_nothing(self) -> None:
        store = self.store(Named("snowcrows-rotations", ("api-legends",)), Named("estreya"))
        self.assertEqual(["snowcrows-rotations", "estreya"], [n for n, _ in store.read_first_order(
            [("snowcrows-rotations", "a"), ("estreya", "b")])])

    def test_two_that_name_each_other_are_each_placed_once(self) -> None:
        store = self.store(Named("estreya", ("api-legends",)), Named("api-legends", ("estreya",)))
        self.assertEqual(["api-legends", "estreya"],
                         [n for n, _ in store.read_first_order([("estreya", "a"), ("api-legends", "b")])])

    def test_the_rotations_source_names_the_legends_list(self) -> None:
        self.assertEqual(("api-legends",), SnowCrowsRotationsSource.reads_first)


if __name__ == "__main__":
    unittest.main()
