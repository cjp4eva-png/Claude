""""1 drop among them" (block 28, section 4; list item 162; the check of block 27, Finding 4).

The Drops tab's lines and headings said "drops" whatever the number - the check's one-new-day
run read "today · 1 of 732 recorded · 1 drops among them" - the same since 18 September.  The
counted noun that changes with its number is worked out by one small function now, used by
every line that counts: the count line, the three day headings and the search's sentence.
"shown", "recorded", "read", "folded" and the fold's "N more" say the same for one as for many,
and stay as they are.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.screens import drops as screen

NOW = _dt.datetime(2026, 9, 26, 23, 30, tzinfo=_dt.timezone.utc)
TODAY = screen.today(NOW)


class TheOnePluralRuleTests(unittest.TestCase):
    def test_the_rule(self) -> None:
        self.assertEqual("drop", screen.plural(1, screen.DROP_WORD))
        self.assertEqual("drops", screen.plural(0, screen.DROP_WORD))
        self.assertEqual("drops", screen.plural(2, screen.DROP_WORD))
        self.assertEqual("drops", screen.plural(1234, screen.DROP_WORD))

    def test_a_day_heading_with_0_1_and_2_drops(self) -> None:
        def heading(drops: int, **kw) -> str:  # noqa: ANN003
            said = dict(shown=1, read=732, recorded=732)
            said.update(kw)
            return screen.day_heading(TODAY, drops=drops, now=NOW, **said)

        self.assertEqual("today · 1 of 732 recorded · 1 drop among them", heading(1))
        self.assertEqual("today · 1 of 732 recorded · 2 drops among them", heading(2))
        self.assertEqual("today · 1 of 732 recorded · 0 drops among them", heading(0))
        # Every row of the day on the screen: the day's drops.
        self.assertEqual("today · 1 recorded · 1 drop", heading(1, shown=1, read=1, recorded=1))
        self.assertEqual("today · 2 recorded · 2 drops", heading(2, shown=2, read=2, recorded=2))
        # A day too big to read whole.
        self.assertEqual("today · 1 of the newest 5,000 read, out of 9,000 recorded that day · 1 drop among them",
                         heading(1, shown=1, read=5000, recorded=9000))

    def test_the_count_line_with_0_1_and_2_drops(self) -> None:
        def count(rows: int, drops: int) -> str:
            return screen.count_words(rows=rows, drops=drops, since=TODAY, until=TODAY, now=NOW)

        self.assertEqual("1 shown today · 1 drop among them", count(1, 1))
        self.assertEqual("2 shown today · 2 drops among them", count(2, 2))
        self.assertEqual("1 shown today · 0 drops among them", count(1, 0))

    def test_the_search_sentence_by_the_same_rule(self) -> None:
        def found(rows: int) -> str:
            return screen.count_words(rows=rows, drops=0, since=TODAY, until=TODAY, now=NOW, search="Quartz Crystal")

        self.assertEqual("1 row matches Quartz Crystal today", found(1))
        self.assertEqual("2 rows match Quartz Crystal today", found(2))
        self.assertEqual("nothing matches Quartz Crystal today", found(0))

    def test_the_fold_and_the_other_counts_say_the_same_for_one(self) -> None:
        # Listed: the fold's button and its muted words, and the participles of the headings.
        self.assertEqual("1 more", screen.more_words(1))
        self.assertEqual("300 more", screen.more_words(301))
        self.assertEqual("1 folded today", screen.folded_words(1, is_today=True))
        self.assertEqual("1 folded that day", screen.folded_words(1, is_today=False))
        for words in (screen.MORE, screen.FOLDED_TODAY, screen.FOLDED_THAT_DAY):
            self.assertNotIn("drops", words)

    def test_no_line_says_drops_on_its_own(self) -> None:
        source = (Path(screen.__file__)).read_text(encoding="utf-8")
        for name in ("COUNT", "DAY_ALL", "DAY_SOME", "DAY_CAPPED"):
            self.assertIn("{drop_word}", getattr(screen, name), name)
            self.assertNotIn(":,} drops", getattr(screen, name), name)
        self.assertNotIn("SEARCH_ONE", source, "the one-row sentence is the rule's, not a second sentence")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
