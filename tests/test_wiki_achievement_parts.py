"""(Block 11, section 4d) Which achievements an "all eleven" achievement counts.

His four Ascension rows read "0 of 0 done" because ArenaNet's record gives the
four no bits at all - only tiers at 1, 5 and 11 and the sentence "Complete all
11 Path of Ascension I achievements."  The eleven are named on the category's
own wiki page, and the wikitext here is the real thing (2026-09-20).
"""

from __future__ import annotations

import unittest

from compass.sources import wiki_achievement_parts as parts

A_CATEGORY = """{{Achievement category infobox
| id = 126
}}
[[Year of the Ascension Part I]] is an [[achievement]] category.

{{Achievement table header}}
{{Achievement table row
| id = 2738
| name = Path of the Ascension I: The Thrill of Battle
| type = meta
| description = Complete all 11 Path of Ascension I achievements.
| tiers = Completed 1 Achievements;3
Completed 5 Achievements;5
Completed 11 Achievements;10
| reward = The Thrill of Battle
| objectives = [[Year of the Ascension Part I#achievement2690|League Recruit]]
[[Year of the Ascension Part I#achievement2707|League Conqueror-Recruit]]
[[Year of the Ascension Part I#achievement2709|League Dominator-Recruit]]
[[Year of the Ascension Part I#achievement2758|League Slayer-Recruit]]
[[Year of the Ascension Part I#achievement2677|League Professional-Recruit]]
[[Year of the Ascension Part I#achievement2698|League Top Stats-Recruit]]
[[Year of the Ascension Part I#achievement2672|League Rank Earner-Recruit]]
[[Year of the Ascension Part I#achievement2750|Essence Collector-Recruit]]
[[Year of the Ascension Part I#achievement2737|Mystic Essence Collector-Recruit]]
[[Year of the Ascension Part I#achievement2689|Wings of Glory-Recruit]]
[[Year of the Ascension Part I#achievement2759|Daily League Participator-Recruit]]
}}
{{Achievement table row
| id = 2740
| name = Beginning "The Ascension" Journey
| type = meta
| tiers = ;0
}}
"""


class ReadingTheCategoryPageTests(unittest.TestCase):
    def test_the_eleven_that_count_are_named_with_their_ids(self) -> None:
        found = parts.parts_in(A_CATEGORY, 2738)
        self.assertEqual(11, len(found))
        self.assertEqual((2690, "League Recruit"), found[0])
        self.assertEqual((2759, "Daily League Participator-Recruit"), found[-1])

    def test_an_achievement_with_no_objectives_field_counts_nothing(self) -> None:
        self.assertEqual([], parts.parts_in(A_CATEGORY, 2740))

    def test_an_achievement_that_is_not_on_the_page_counts_nothing(self) -> None:
        self.assertEqual([], parts.parts_in(A_CATEGORY, 9999))

    def test_a_stored_row_reads_back_as_its_parts(self) -> None:
        row = {"achievement_id": 2738, "page": "Year of the Ascension Part I",
               "parts": [{"id": 2690, "name": "League Recruit"}],
               "record_version": parts.RECORD_VERSION}
        found = parts.Counted.read(row)
        self.assertEqual(2738, found.achievement_id)
        self.assertEqual(("League Recruit",), found.names)


class WhichAchievementsAreReadTests(unittest.TestCase):
    def test_only_the_ones_that_count_others_and_have_no_bits(self) -> None:
        import json

        from tests.compass_support import temp_root

        root = temp_root() / "reference"
        (root / "api-achievements").mkdir(parents=True)
        (root / "api-achievement-categories").mkdir(parents=True)
        rows = [{"id": 2738, "name": "Path of the Ascension I",
                 "requirement": "Complete all 11 Path of Ascension I achievements."},
                {"id": 7053, "name": "Illuminating Amnytas", "requirement": "Transfer power",
                 "bits": [{"type": "Text", "text": "a place"}]},
                {"id": 99, "name": "With bits", "requirement": "Complete all of them",
                 "bits": [{"type": "Text", "text": "one"}]}]
        (root / "api-achievements" / "achievements.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        (root / "api-achievement-categories" / "achievements-categories.jsonl").write_text(
            json.dumps({"id": 126, "name": "Year of the Ascension Part I",
                        "achievements": [{"id": 2738}, {"id": 2740}]}), encoding="utf-8")
        self.assertEqual({2738: "Year of the Ascension Part I"},
                         parts.achievements_that_count_others(root))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
