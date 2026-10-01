"""Block 40, section 1(b) (the check of f77132c, Finding 3; his 150): the Drops search also matches what a source
gave.

"Ursus Oblige" on 16 September listed the 33 rows named Ursus Oblige and not "Bava Nisos: Commander's Choice Chest -1
· opened: it gave Ursus Oblige", which appeared only for "Bava Nisos": the search matched each row's own name.  A
search finds a row by its name or by the names its "it gave" words show - in the tab's rows and in the past days kept
ready, by one rule.
"""

from __future__ import annotations

import json
import unittest

from compass import readyday
from compass.blackbox import Event
from compass.drops import KIND_DROP, KIND_USED, Verdict, what_it_gave
from compass.screens import drops as screen

from tests.compass_support import temp_root

CHEST = "Bava Nisos: Commander's Choice Chest"


def an_event(n: int, name: str, quantity: int = 1, item: int = 100) -> Event:
    return Event(id=n, dedup_key=f"k{n}", occurred_at=f"2026-09-16T22:02:{n:02d}+00:00", character="Ana",
                 entity_kind="item", entity_id=item, quantity=quantity, name=name)


def a_day() -> list[tuple[Event, Verdict]]:
    return [(an_event(1, "Ursus Oblige", 75, 101), Verdict(KIND_DROP, says=f"opened: {CHEST}")),
            (an_event(2, CHEST, -1, 102), Verdict(KIND_USED, says="opened: it gave Ursus Oblige")),
            (an_event(3, "Bava Nisos Hoard", -1, 103),
             Verdict(KIND_USED, says="opened: it gave Ursus Oblige, Piece of Unidentified Gear and 1 more")),
            (an_event(4, "Glob of Ectoplasm", 2, 104), Verdict(KIND_DROP, says="salvaged: Holosmith's Sword")),
            (an_event(5, "Holosmith's Sword", -1, 105),
             Verdict(KIND_USED, says="salvaged: it gave Glob of Ectoplasm, Mithril Ore"))]


class WhatItGaveTests(unittest.TestCase):
    def test_the_names_the_words_show(self) -> None:
        self.assertEqual("Ursus Oblige", what_it_gave("opened: it gave Ursus Oblige"))
        self.assertEqual("Ursus Oblige, Piece of Unidentified Gear",
                         what_it_gave("opened: it gave Ursus Oblige, Piece of Unidentified Gear and 1 more"))
        self.assertEqual("Glob of Ectoplasm, Mithril Ore", what_it_gave("salvaged: it gave Glob of Ectoplasm, Mithril Ore"))
        self.assertEqual("52 copper", what_it_gave("opened: it gave 52 copper"))

    def test_a_row_that_gave_nothing(self) -> None:
        for says in ("", "dropped", f"opened: {CHEST}", "salvaged: Holosmith's Sword", "used: it went into Gift"):
            self.assertEqual("", what_it_gave(says), says)


class TheTabsSearchTests(unittest.TestCase):
    def rows(self, search: str) -> list[str]:
        made = [screen.row_of(event, verdict) for event, verdict in a_day()]
        return [row["name"] for row in made if screen.matches(row, search=search)]

    def test_ursus_oblige_finds_the_chest_that_gave_it(self) -> None:
        self.assertEqual(["Ursus Oblige", CHEST, "Bava Nisos Hoard"], self.rows("Ursus Oblige"))
        self.assertEqual(["Ursus Oblige", CHEST, "Bava Nisos Hoard"], self.rows("ursus oblige"), "any case")

    def test_its_own_name_as_before(self) -> None:
        self.assertEqual([CHEST, "Bava Nisos Hoard"], self.rows("Bava Nisos"))

    def test_the_names_behind_and_n_more_are_not_shown_so_not_matched(self) -> None:
        self.assertEqual([], self.rows("and 1 more"))

    def test_a_salvage_gave_what_came_out(self) -> None:
        self.assertEqual(["Glob of Ectoplasm", "Holosmith's Sword"], self.rows("Ectoplasm"))
        self.assertEqual(["Holosmith's Sword"], self.rows("Mithril"))

    def test_the_verb_and_the_from_words_are_not_a_name(self) -> None:
        self.assertEqual([], self.rows("opened"))
        self.assertEqual([], self.rows("it gave"))


class TheDaysKeptReadyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root()
        readyday.keep(self.state, "2026-09-16", "the-key", a_day(), {"read": 5}, {})

    def found(self, search: str) -> list[str]:
        kept = readyday.take(self.state, "2026-09-16", "the-key", {})
        self.assertIsNotNone(kept)
        return [event.name for event, _ in kept.pairs(lambda kind: True, search)]

    def test_the_same_rule_as_the_tab(self) -> None:
        self.assertEqual(["Ursus Oblige", CHEST, "Bava Nisos Hoard"], self.found("Ursus Oblige"))
        self.assertEqual([CHEST, "Bava Nisos Hoard"], self.found("Bava Nisos"))
        self.assertEqual(["Glob of Ectoplasm", "Holosmith's Sword"], self.found("ectoplasm"))
        self.assertEqual([], self.found("and 1 more"))

    def test_the_index_keeps_what_each_row_gave(self) -> None:
        index = json.loads(readyday.path_of(self.state, "2026-09-16").read_text(encoding="utf-8"))
        self.assertEqual(2, index["version"])
        self.assertEqual(["", "ursus oblige", "ursus oblige, piece of unidentified gear", "",
                          "glob of ectoplasm, mithril ore"], index["gave"])

    def test_a_day_kept_in_the_old_shape_is_read_whole_again(self) -> None:
        path = readyday.path_of(self.state, "2026-09-16")
        index = json.loads(path.read_text(encoding="utf-8"))
        index["version"] = 1
        del index["gave"]
        path.write_text(json.dumps(index), encoding="utf-8")
        self.assertIsNone(readyday.take(self.state, "2026-09-16", "the-key", {}),
                          "the old shape is not taken: the day is read whole and kept anew, once")


if __name__ == "__main__":
    unittest.main()
