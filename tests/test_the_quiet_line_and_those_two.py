"""The quiet line's words, and "those two" on yesterday's list (block 36, section 3; the check of cef1e4f, Findings 4
and 5; his 45 and 46).

The Command Center's quiet line ended "nothing sounds, nothing pops up" - written when nothing sounded anywhere; since
block 35 a met watch sounds on the PC he plays on, and the check's still read the line right after one had.  Its note
is now "each part opens its own screen · nothing pops up" (his approval of these words).  And before his first login
after the reset the Daily crafts row read "yesterday's list: 3 of 5 done · ... · none of your projects needs today's
two": the row now knows which list it shows before it words it - "those two" on yesterday's, "today's two" on today's.
"""

from __future__ import annotations

import datetime as dt
import unittest

from compass.account import DAILY_CRAFT_ITEMS
from compass.projects import ProjectStore
from compass.resets import DAILY, Judged
from compass.screens import command as screen

RESET = dt.datetime(2026, 9, 28, 0, 0, tzinfo=dt.timezone.utc)


class AnAccount:
    def __init__(self, done: int) -> None:
        self.daily_done = set(list(DAILY_CRAFT_ITEMS)[:done])

    def area_observed(self, area: str) -> bool:
        return area == "dailycrafting"


def the_row(done: int, *, stale: bool) -> dict:
    judged = Judged(track=DAILY, stale=stale, reset=RESET, because="unchanged" if stale else "")
    return screen.daily_crafts(AnAccount(done), {}, ProjectStore([]), {}, judged)


class TheQuietLinesWords(unittest.TestCase):
    def test_the_note(self) -> None:
        self.assertEqual("each part opens its own screen · nothing pops up", screen.QUIET_NOTE)
        self.assertEqual(screen.QUIET_NOTE, screen.quiet_line(met=1)["note"])

    def test_the_line_after_a_met_watch(self) -> None:
        said = screen.quiet_line(met=1)
        words = " · ".join([p["words"] for p in said["parts"]] + [said["note"]])
        self.assertEqual("1 watch condition met · nothing new on what you watch in the gem store · each part opens "
                         "its own screen · nothing pops up", words)


class TheDailyCraftsRowKnowsWhichListItShows(unittest.TestCase):
    def test_yesterdays_list_says_those_two(self) -> None:
        row = the_row(3, stale=True)
        self.assertTrue(row["reset"])
        # The row's short form since block 41 (section 1g); the whole sentence on hover.
        self.assertEqual("Not counted yet: the game's list is yesterday's.", row["state"])
        self.assertEqual("Not logged in since the daily reset (20:00): the game's list is yesterday's, so nothing is "
                         "counted yet.", row["state_whole"])
        self.assertTrue(row["detail"].startswith("yesterday's list: 3 of 5 done · done: "), row["detail"])
        self.assertTrue(row["detail"].endswith(" · none of your projects needs those two"), row["detail"])
        self.assertNotIn("today's", row["detail"])

    def test_todays_list_says_todays_two_as_before(self) -> None:
        row = the_row(3, stale=False)
        self.assertEqual("3 of 5 done", row["state"])
        self.assertTrue(row["detail"].endswith(" · none of your projects needs today's two"), row["detail"])
        self.assertNotIn("those", row["detail"])

    def test_the_count_word_is_the_same_either_way(self) -> None:
        self.assertTrue(the_row(2, stale=True)["detail"].endswith("needs those three"))
        self.assertTrue(the_row(2, stale=False)["detail"].endswith("needs today's three"))
        self.assertTrue(the_row(4, stale=True)["detail"].endswith("needs that one"), "one left: that one")
        self.assertTrue(the_row(4, stale=False)["detail"].endswith("needs today's one"), "today's as before")
        self.assertTrue(the_row(0, stale=False)["detail"].endswith("needs today's five"))

    def test_one_constant_each_never_a_text_replaced(self) -> None:
        self.assertEqual("none of your projects needs today's {count}", screen.NONE_NEEDS_TODAYS)
        self.assertEqual("none of your projects needs those {count}", screen.NONE_NEEDS_THOSE)
        self.assertEqual("none of your projects needs that one", screen.NONE_NEEDS_THAT_ONE)
        from pathlib import Path

        source = Path(screen.__file__).read_text(encoding="utf-8")
        self.assertNotIn(".replace(\"today's", source)
        self.assertNotIn("none of your projects needs today's {_count_words", source)

    def test_a_row_with_no_verdict_is_todays(self) -> None:
        row = screen.daily_crafts(AnAccount(3), {}, ProjectStore([]), {})
        self.assertTrue(row["detail"].endswith("needs today's two"))


if __name__ == "__main__":
    unittest.main()
