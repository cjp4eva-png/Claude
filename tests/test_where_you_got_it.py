"""The Item screen's record of where a thing came from.

The game's API says the account holds forty Vials of Powerful Blood.  It has
never been able to say that one of them dropped in Bjora Marches on the tenth
and another came out of a Black Lion Delivery Box two days before.  This is the
only place that answer exists.
"""

from __future__ import annotations

import unittest

from compass import blackbox
from compass.drops import where_you_got_it

from tests.compass_support import temp_root
from tests.test_blackbox_reader import an_archive


class TheSectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = blackbox.Archive(an_archive(self.root))

    def test_it_says_when_who_where_and_out_of_what(self) -> None:
        said = where_you_got_it(self.archive, 24295)
        self.assertEqual("Where you got it", said["title"])
        self.assertEqual(1, len(said["rows"]))
        row = said["rows"][0]
        self.assertEqual("Babyrasta", row["character"])
        self.assertEqual("Hearth's Glow", row["map"])
        self.assertEqual(1, row["quantity"])
        self.assertIn("Half-Eaten Backpack", row["from"])
        self.assertTrue(row["when"].startswith("2026-09-14"), row["when"])

    def test_a_container_is_opened_and_not_merely_a_source(self) -> None:
        """The board's word for it.  The archive's own item type is what says
        which verb is true; it is never guessed from the shape."""
        self.assertTrue(where_you_got_it(self.archive, 24295)["rows"][0]["from"]
                        .startswith("opened: "))

    def test_a_thing_that_only_ever_moved_never_appears(self) -> None:
        """An infusion taken out of one character and put into another is not
        somewhere he got one."""
        self.assertEqual([], where_you_got_it(self.archive, 39620)["rows"])

    def test_a_thing_never_seen_says_so_with_the_date_the_archive_begins(self) -> None:
        said = where_you_got_it(self.archive, 999999)
        self.assertEqual([], said["rows"])
        self.assertIn("never seen dropping on your account since Black Box began recording",
                      said["none"])
        self.assertIn("2026-09-14", said["none"], "and says from when it has been looking")

    def test_an_archive_that_cannot_be_read_says_so_rather_than_crashing(self) -> None:
        said = where_you_got_it(blackbox.Archive(self.root / "nowhere.db"), 24295)
        self.assertEqual([], said["rows"])
        self.assertIn("never seen", said["none"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
