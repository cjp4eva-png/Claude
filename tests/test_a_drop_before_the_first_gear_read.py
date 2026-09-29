"""A drop before the first gear read on record is judged by that read (block 34, section 11b; the check of
3ac3cd2, Finding 1, its second part).

Block 33 judged a past day by its own reads until the day settled.  On 10 September no read of what is worn
existed yet - the first came on 11 September at 16:10, 35 hours later - so six rows of gathering tools that
left his bags at 05:28 read "used: it gave <the other tool>", where the first gear read holds each tool worn:
"put into your gear", as they read before.  A day with no read of what is worn at all - a day before the
first one on record - is now judged by that first one.
"""

from __future__ import annotations

import unittest

from compass.drops import Holdings, PUT_INTO, YOUR_GEAR, classify_all

from tests.compass_support import temp_root
from tests.test_drops_what_it_is import an_event
from tests.test_the_drops_tab_joins_new_and_old import a_snapshot

PICK = 100789                                         # an Earthshaker Mining Tool, as on 10 September


def bags(root, day: str, when: str, held: dict[int, int]) -> None:  # noqa: ANN001
    a_snapshot(root / "market" / "holdings" / day, when,
               [{"item_id": i, "count": c, "location": "character"} for i, c in held.items()], "holdings")


def gear(root, day: str, when: str, worn: dict[int, str]) -> None:  # noqa: ANN001
    rows = [{"kind": "equipped", "item_id": i, "count": 1, "character": "Supply Side Jesus", "slot": slot,
             "location": "Equipped"} for i, slot in worn.items()]
    a_snapshot(root / "market" / "account" / day, when, rows, "account")


def a_row(n: int, when: str):  # noqa: ANN201
    return an_event(id=n, dedup_key=f"drflive:ab:{n}:i:{PICK}", occurred_at=when, character="Supply Side Jesus",
                    entity_id=PICK, quantity=-1, name="Earthshaker Mining Tool", tradable=False)


class TheFirstGearReadOnRecord(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "archive"
        bags(self.root, "2026-09-10", "2026-09-10T05:20:00+00:00", {PICK: 1})
        bags(self.root, "2026-09-10", "2026-09-10T05:35:00+00:00", {})
        gear(self.root, "2026-09-10", "2026-09-10T05:20:01+00:00", {})         # an account read with no gear yet
        bags(self.root, "2026-09-11", "2026-09-11T16:10:03+00:00", {})
        gear(self.root, "2026-09-11", "2026-09-11T16:10:03+00:00", {PICK: "Pick"})

    def test_a_day_before_it_is_judged_by_it(self) -> None:
        held = Holdings.over(self.root, ["2026-09-10"])
        self.assertEqual(1, len(held.gear_times), "the first gear read on record, 35 hours on")
        judged = [v for _, v in classify_all([a_row(1, "2026-09-10T05:28:06+00:00")], holdings=held)]
        self.assertEqual(PUT_INTO.format(piece=YOUR_GEAR), judged[0].says)

    def test_the_first_read_is_found_once_and_is_the_earliest_with_gear(self) -> None:
        found = Holdings.first_gear_read(self.root)
        self.assertEqual("161003-account.jsonl.gz", found.name)
        gear(self.root, "2026-09-12", "2026-09-12T09:00:00+00:00", {PICK: "Pick"})
        self.assertEqual(found, Holdings.first_gear_read(self.root), "a later read is never the first")

    def test_a_day_with_reads_of_its_own_keeps_to_them(self) -> None:
        from unittest import mock

        gear(self.root, "2026-09-13", "2026-09-13T11:00:00+00:00", {PICK: "Pick"})
        bags(self.root, "2026-09-13", "2026-09-13T10:00:00+00:00", {})
        with mock.patch.object(Holdings, "first_gear_read", side_effect=AssertionError("looked for")):
            held = Holdings.over(self.root, ["2026-09-13"])
        self.assertEqual(["2026-09-13 11:00:00+00:00"], [str(t) for t in held.gear_times if t.day == 13],
                         "the first read on record is only for a day with no read of its own")

    def test_no_gear_read_on_record_changes_nothing(self) -> None:
        root = temp_root() / "archive"
        bags(root, "2026-09-10", "2026-09-10T05:20:00+00:00", {PICK: 1})
        gear(root, "2026-09-10", "2026-09-10T05:20:01+00:00", {})
        self.assertIsNone(Holdings.first_gear_read(root))
        self.assertEqual([], Holdings.over(root, ["2026-09-10"]).gear_times)


if __name__ == "__main__":
    unittest.main()
