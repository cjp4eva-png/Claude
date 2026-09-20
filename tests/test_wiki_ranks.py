"""(Block 11, section 4c) The rank the game wants before a seller will talk.

His words when two of the Warbringer wings read "waiting" while the game was
stopping him outright: *"so then compass is not doing the correct thing? it
should know this!"*  The wikitext here is the real thing, copied from the
wings' own pages on 2026-09-20.
"""

from __future__ import annotations

import unittest

from compass.sources import wiki_ranks as ranks

RECRUIT = """{{back item infobox
| level = 80
| rarity = Fine
| id = 81455
}}

[[Recruit's Wings of War]] is the first tier WvW [[back item]] reward.

== Acquisition ==
* Only available if you are at least WvW rank 50.
{{Sold by}}
"""

GENERAL = """[[General's Wings of War]] is the third tier WvW [[back item]] reward.

== Acquisition ==
* Only available if you are at least WvW rank 200 and have unlocked [[Soldier's Wings of War]].
{{Sold by}}
"""

#: The legendary's own page says it the other way round, and that spelling has
#: to read the same: "Must have a [[World Experience|World rank]] of 50".
THE_LEGENDARY = ": Must have a [[World Experience|World rank]] of 100"

NO_RANK = """[[Triumphant Hero's Breastplate]] is a piece of armor.

== Acquisition ==
{{Sold by}}
"""


def a_row(**fields) -> dict:
    row = {"page": "Recruit's Wings of War", "item_id": 81455, "lead": "",
           "acquisition": RECRUIT, "notes": "", "record_version": ranks.RECORD_VERSION}
    row.update(fields)
    return row


class WhatThePageSaysTests(unittest.TestCase):
    def test_the_rank_and_the_sentence_come_off_the_page(self) -> None:
        found = ranks.RankRule.read(a_row())
        self.assertEqual(50, found.rank)
        self.assertIn("at least WvW rank 50", found.says)

    def test_the_four_wings_read_50_100_200_and_350(self) -> None:
        self.assertEqual(200, ranks.RankRule.read(a_row(acquisition=GENERAL)).rank)
        self.assertEqual(100, ranks.RankRule.read(a_row(acquisition=THE_LEGENDARY)).rank,
                         "the legendary's own table says 'World rank of 100'")
        self.assertEqual(350, ranks.RankRule.read(a_row(
            acquisition="* Only available if you are at least WvW rank 350.")).rank)

    def test_an_offer_with_no_rank_has_none(self) -> None:
        found = ranks.RankRule.read(a_row(page="Triumphant Hero's Breastplate", item_id=1,
                                          acquisition=NO_RANK))
        self.assertIsNone(found.rank)
        self.assertEqual("", found.says)


class TheLoadItselfTests(unittest.TestCase):
    """Twenty titles to a request: asking 888 times is not politeness."""

    class AFakeWiki:
        def __init__(self) -> None:
            self.requests = 0

            class Clock:
                def now(self):
                    import datetime as _dt
                    return _dt.datetime(2026, 9, 20, 12, 0, tzinfo=_dt.timezone.utc)

            self.clock = Clock()

        def get_json(self, url: str):
            self.requests += 1
            return {"query": {"pages": [
                {"title": "Recruit's Wings of War",
                 "revisions": [{"slots": {"main": {"content": RECRUIT}}}]},
                {"title": "General's Wings of War",
                 "revisions": [{"slots": {"main": {"content": GENERAL}}}]},
            ]}}

    def test_two_offers_in_one_request(self) -> None:
        from tests.compass_support import temp_root

        from compass.sources.arenanet import read_rows

        root = temp_root()
        wiki = self.AFakeWiki()
        source = ranks.WikiRanksSource(http=wiki, wanted={"Recruit's Wings of War": 81455,
                                                          "General's Wings of War": 81288})

        class Settings:
            class reference:
                directory = str(root / "reference")
                wiki_api_url = "https://wiki.example/api.php"

        got = source.fetch(root / "staging", Settings())
        self.assertEqual(1, wiki.requests, "both titles went in one request")
        self.assertEqual({"offers": 2, "with_a_rank": 2}, source.validate(got.path).counts)
        by_id = {ranks.RankRule.read(r).item_id: ranks.RankRule.read(r) for r in read_rows(got.path)}
        self.assertEqual(50, by_id[81455].rank)
        self.assertEqual(200, by_id[81288].rank)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
