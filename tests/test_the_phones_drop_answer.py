"""Block 40, section 1(d) (the check of f77132c, Finding 7; his 154): the phone's drop question.

Asked for one item on one day it answered that item's rows of every recorded day (106 Box of Lab Equipment rows of 10
to 29 September when asked for 20 September); its summary called the chests' rows "used" ("It also has 56 other lines:
used.") while each row said "opened: it gave ..."; and it said "1 other lines".  A day asked for is that day's rows
only, every recorded day only when no day is asked (and the answer says so); the summary counts the other lines by the
verbs they say themselves with; one line is "1 other line".
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.mcp import words
from compass.mcp.lookups import LookUps, own_verb

from tests.compass_support import temp_root
from tests.test_phone_1_lookups import a_look


def a_row(name: str, kind: str, says: str, quantity: int = 1, worth=None, day: str = "2026-09-20") -> dict:  # noqa: ANN001
    return {"name": name, "kind": kind, "from": says, "quantity": quantity, "worth": worth, "day": day,
            "time": "23:06:11", "who": "Babyrasta · Lowland Shore", "item_id": 1}


class TheTab:
    """The Drops tab as far as the phone is concerned: what it was asked, and the rows of a made day."""

    def __init__(self, rows: list[dict], searched: bool = False) -> None:
        self.rows, self.searched, self.asked = rows, searched, []

    def __call__(self, since: str = "", until: str = "", search: str = "", dates_set: bool = False) -> dict:
        self.asked.append({"since": since, "until": until, "search": search, "dates_set": dates_set})
        every = bool(search) and not dates_set and self.searched
        return {"days": [{"day": "2026-09-20", "rows": self.rows}],
                "since": "2026-08-11" if every else (since or "2026-10-01"),
                "until": "2026-09-30" if every else (until or since or "2026-10-01"),
                "searched": "every recorded day" if every else "", "subline": "the Drops tab"}


def asked(tab: TheTab, **question: str) -> tuple[str, dict]:
    look = a_look(temp_root())
    look.world.state.drops_screen = tab
    said = LookUps.drops(look, **question)
    return said["spoken"], said


LAB = [a_row("Box of Lab Equipment", "used", "opened: it gave Coin, Piece of Unidentified Gear and 2 more", -1),
       a_row("Box of Lab Equipment", "used", "opened: it gave Coin and Piece of Unidentified Gear", -1),
       a_row("Ectoplasm Jar", "used", "used: it gave Glob of Ectoplasm", -1),
       a_row("Piece of Unidentified Gear", "drop", "opened: Box of Lab Equipment", 1, 152)]


class ADayAskedForTests(unittest.TestCase):
    def test_a_day_asked_for_is_that_days_rows_only(self) -> None:
        tab = TheTab(LAB, searched=True)
        spoken, _ = asked(tab, day="2026-09-20", item="Box of Lab Equipment")
        self.assertEqual([{"since": "2026-09-20", "until": "2026-09-20", "search": "Box of Lab Equipment",
                           "dates_set": True}], tab.asked)
        self.assertTrue(spoken.startswith("Compass's drop record for 2026-09-20 has 1 drop."), spoken)

    def test_no_day_asked_is_every_recorded_day_and_it_says_so(self) -> None:
        tab = TheTab(LAB, searched=True)
        spoken, _ = asked(tab, item="Box of Lab Equipment")
        self.assertFalse(tab.asked[0]["dates_set"])
        self.assertTrue(spoken.startswith("Compass's drop record for every recorded day, 2026-08-11 to 2026-09-30, "
                                          "has 1 drop."), spoken)

    def test_no_day_and_no_item_is_today(self) -> None:
        tab = TheTab(LAB)
        spoken, _ = asked(tab)
        self.assertEqual(("", False), (tab.asked[0]["since"], tab.asked[0]["dates_set"]))
        self.assertTrue(spoken.startswith("Compass's drop record for 2026-10-01 has 1 drop."), spoken)


class TheOtherLinesByTheirOwnVerbsTests(unittest.TestCase):
    def test_the_verbs_and_their_counts(self) -> None:
        spoken, said = asked(TheTab(LAB), day="2026-09-20")
        self.assertIn("It also has 3 other lines: 2 opened, 1 used.", spoken)
        self.assertEqual([], words.problems(spoken))

    def test_one_other_line(self) -> None:
        spoken, _ = asked(TheTab(LAB[2:]), day="2026-09-20")
        self.assertIn("It also has 1 other line: 1 used.", spoken)
        self.assertNotIn("1 other lines", spoken)

    def test_one_biggest_is_said_as_one(self) -> None:
        spoken, _ = asked(TheTab(LAB[3:]), day="2026-09-20")
        self.assertIn("The biggest is Piece of Unidentified Gear for", spoken)

    def test_more_verbs_than_one_breath_holds(self) -> None:
        rows = ([a_row("A", "used", "opened: it gave X")] * 4 + [a_row("B", "used", "used: it gave Y")] * 3
                + [a_row("C", "purchase", "bought 1 on the trading post · 1g each")] * 2
                + [a_row("D", "sale", "sold to a vendor")] + [a_row("E", "spent", "spent 5 Karma")])
        spoken, _ = asked(TheTab(rows), day="2026-09-20")
        self.assertIn("It also has 11 other lines: 4 opened, 3 used, 2 bought and 2 more.", spoken)
        self.assertEqual([], words.problems(spoken))


class ARowsOwnVerbTests(unittest.TestCase):
    def test_the_verb_before_the_colon_or_the_first_word_else_the_kind(self) -> None:
        cases = [("opened: it gave Ursus Oblige", "used", "opened"), ("salvaged: it gave Glob of Ectoplasm", "used",
                  "salvaged"), ("used: it went into the Mystic Forge", "used", "used"),
                 ("bought 100 on the trading post · 1g each", "purchase", "bought"), ("sold to a vendor", "sale", "sold"),
                 ("spent 1,250 Ursus Oblige", "spent", "spent"),
                 ("the feed does not say where it came from", "currency", "currency changes"),
                 ("the feed does not say where it came from", "coin", "coin changes"),
                 ("not a drop · moved", "move", "moves"),
                 ("taken out of your bags", "taken out", "taken out"),
                 ("opened: Bava Nisos: Commander's Choice Chest", "currency", "opened")]
        for says, kind, verb in cases:
            self.assertEqual(verb, own_verb(SimpleNamespace(get={"from": says, "section": kind}.get)), says)


class TheKindsWithNoVerbAreSaidInWordsTests(unittest.TestCase):
    """Block 43, section 1(a) (his 202): the drop answer said "971 currency, 103 used, 93 coin" for 20 September -
    the bare kinds of the rows whose words carry no verb.  They are "currency changes" and "coin changes" now."""

    def test_the_currency_and_coin_lines_are_changes(self) -> None:
        rows = ([a_row("Karma", "currency", "the feed does not say where it came from")] * 5
                + [a_row("Box of Lab Equipment", "used", "opened: it gave Coin")] * 2
                + [a_row("Coin", "coin", "the feed does not say where it came from")] * 3)
        spoken, _ = asked(TheTab(rows), day="2026-09-20")
        self.assertIn("It also has 10 other lines: 5 currency changes, 3 coin changes, 2 opened.", spoken)
        self.assertNotIn("5 currency,", spoken)
        self.assertEqual([], words.problems(spoken))

    def test_one_change_is_still_counted_by_its_words(self) -> None:
        spoken, _ = asked(TheTab([a_row("Karma", "currency", "the feed does not say where it came from")]),
                          day="2026-09-20")
        self.assertIn("It also has 1 other line: 1 currency change.", spoken)


if __name__ == "__main__":
    unittest.main()
