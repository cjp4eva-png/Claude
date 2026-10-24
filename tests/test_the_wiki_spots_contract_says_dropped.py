"""One contract's words (block 59, section 4; his 438; the block-58 check's Finding 10).

Since block 58 the spots' reader takes the wiki's "Drops item" too (sources/wiki_spots.py GIVING_FACTS), yet the
contract wiki-spots still said what each spot gives "comes from the wiki's own gathered-and-contained facts".
"""

from __future__ import annotations

import unittest

from compass.contracts.contract import load_contracts
from compass.sources import wiki_spots


class TheWikiSpotsContractSaysDropped(unittest.TestCase):
    def test_the_words(self) -> None:
        what = load_contracts()["wiki-spots"].what
        self.assertIn("what each one gives comes from the wiki's own gathered, contained and dropped facts", what)
        self.assertNotIn("gathered-and-contained", what)

    def test_the_words_name_every_fact_the_reader_takes(self) -> None:
        self.assertEqual({"gathered", "contained", "dropped"}, set(wiki_spots.GIVING_FACTS.values()))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
