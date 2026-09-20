"""(Block 11, section 4b) What opens a collection the game keeps shut.

Ad Infinitum's plan had nineteen steps sitting behind "Legendary Backpack: Ad
Infinitum - not unlocked yet: nothing on record says what unlocks it", while
the collection's own wiki page said exactly what to do.  The wikitext here is
the real thing, copied from the pages this load reads on 2026-09-20.
"""

from __future__ import annotations

import unittest

from compass.sources import wiki_unlocks as unlocks

COALESCENCE_NOTES = ("* To unlock this collection, you need to loot a victory chest from any of "
                     "the available [[Raid]] encounters.")

AD_INFINITUM_NOTES = (
    '* Before unlocking, the achievement has the following instruction text: "To Unlock, '
    'Complete Ad Infinitum III, then talk to Kelvei in the Fractals of the Mists." Actually, '
    'you need to craft [[Unbound]] (which requires completing Ad Infinitum III) and then talk '
    'to Kelvei to unlock the collection.')

#: A page whose Notes mention unlocking something else entirely.  Measured over
#: all 365 pages: the loose test took this one and answered the wrong question.
SAYS_SOMETHING_ELSE = ("* You do not have to craft the weapons yourself; you only have to "
                       "unlock the skins.")


def a_row(**fields) -> dict:
    row = {"page": "Coalescence I: Unbridled", "achievement_id": 3125, "lead": "",
           "notes": COALESCENCE_NOTES, "record_version": unlocks.RECORD_VERSION}
    row.update(fields)
    return row


class WhatThePageSaysTests(unittest.TestCase):
    def test_the_sentence_is_the_pages_own(self) -> None:
        found = unlocks.Unlock.read(a_row())
        self.assertEqual("To unlock this collection, you need to loot a victory chest from any "
                         "of the available Raid encounters.", found.says)

    def test_the_wikis_correction_is_kept_with_the_games_own_words(self) -> None:
        found = unlocks.Unlock.read(a_row(page="Legendary Backpack: Ad Infinitum",
                                          notes=AD_INFINITUM_NOTES))
        self.assertIn("talk to Kelvei", found.says)
        self.assertIn("craft Unbound", found.says)

    def test_a_sentence_about_something_else_is_not_an_answer(self) -> None:
        found = unlocks.Unlock.read(a_row(notes=SAYS_SOMETHING_ELSE))
        self.assertEqual("", found.says)
        self.assertEqual(unlocks.NOT_ON_THE_PAGE, found.said,
                         "never a guess: the honest answer is that nobody wrote it down")

    def test_a_page_with_no_notes_says_so(self) -> None:
        found = unlocks.Unlock.read(a_row(notes="", lead=""))
        self.assertEqual(unlocks.NOT_ON_THE_PAGE, found.said)


class WhichPagesAreReadTests(unittest.TestCase):
    def test_only_the_collections_the_game_keeps_shut(self) -> None:
        import json

        from tests.compass_support import temp_root

        root = temp_root() / "reference"
        (root / "api-achievements").mkdir(parents=True)
        rows = [{"id": 1, "name": "Shut One", "flags": ["RequiresUnlock"]},
                {"id": 2, "name": "Open One", "flags": ["Permanent"]}]
        (root / "api-achievements" / "achievements.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        self.assertEqual({"Shut One": 1}, unlocks.collections_that_need_unlocking(root))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
