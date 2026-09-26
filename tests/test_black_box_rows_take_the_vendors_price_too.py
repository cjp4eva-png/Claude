"""Block 25, section 2: the vendor's price for Black Box's own rows too (list item 140).

Block 24 priced Compass's own record rows by the higher of what buyers pay and what
the vendor pays; Black Box's archive rows kept Black Box's own stamped price or none:
1,470 gained rows of things the vendor buys read "not priced" on his combined archive
(95g 58s 84c at the vendor's price, 647 of them junk).  His decision: "Yes" - the same
rule for those rows too: a Black Box row of a thing the vendor buys that Black Box left
unpriced reads the vendor's price with "vendor"; a row Black Box priced keeps the
higher of its price and the vendor's.  One function (``drop_price``), at the one place
an archive row becomes a row of the tab (``read_day``).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from compass import droprecord
from compass.blackbox import Event
from compass.drops import read_day, unpriced_if
from compass.screens import drops as screen
from tests.compass_support import temp_root
from tests.test_a_drops_worth_takes_the_vendors_price import BOOK, ECTO, LEGS, his_graph

DAY = "2026-09-17"


def theirs(item_id: int, unit: int | None, basis: str = "", quantity: int = 1, n: int = 1,
           kind: str = "item") -> Event:
    """A row of Black Box's archive as the archive gives it."""
    return Event(id=n, dedup_key=f"bb:{n}", occurred_at=f"{DAY}T18:01:{n:02d}.0150910+00:00", character="Roba Vieja",
                 entity_kind=kind, entity_id=item_id, quantity=quantity, tradable=True,
                 unit_price_copper=unit, price_basis=basis, name=f"thing {item_id}")


def vendor_of(graph):  # noqa: ANN001, ANN201
    return lambda item_id: droprecord.vendor_pays(graph.reference.items.get(int(item_id)))


class AnArchive:
    def __init__(self, rows: list[Event]) -> None:
        self.rows = rows

    def feed(self, *, day: str = "", limit: int = 500, **_: object) -> list[Event]:
        return list(self.rows)

    def item_types(self, ids):  # noqa: ANN001, ANN201
        return {}


class TheOnePricingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.vendor = vendor_of(his_graph())

    def test_an_unpriced_row_of_a_thing_the_vendor_buys_reads_the_vendors_price(self) -> None:
        row = droprecord.archive_priced(theirs(BOOK, None, quantity=2), self.vendor(BOOK))
        self.assertEqual((6000, droprecord.VENDOR_BASIS, 12000, 6000),
                         (row.unit_price_copper, row.price_basis, row.worth, row.vendor_copper))

    def test_black_boxs_price_above_the_vendors_keeps_its_price_and_basis(self) -> None:
        row = droprecord.archive_priced(theirs(ECTO, 1720, "daily"), self.vendor(ECTO))
        self.assertEqual((1720, "daily", 256), (row.unit_price_copper, row.price_basis, row.vendor_copper))

    def test_black_boxs_price_below_the_vendors_takes_the_vendors(self) -> None:
        row = droprecord.archive_priced(theirs(LEGS, 90, "live"), self.vendor(LEGS))
        self.assertEqual((185, droprecord.VENDOR_BASIS), (row.unit_price_copper, row.price_basis))

    def test_a_tie_is_black_boxs(self) -> None:
        row = droprecord.archive_priced(theirs(LEGS, 185, "daily"), self.vendor(LEGS))
        self.assertEqual((185, "daily"), (row.unit_price_copper, row.price_basis))

    def test_nothing_the_vendor_pays_leaves_the_row_as_black_box_wrote_it(self) -> None:
        for row in (theirs(86181, None), theirs(86181, 500, "daily")):
            self.assertIs(row, droprecord.archive_priced(row, None))

    def test_never_no_buyer_waiting_black_boxs_rows_carry_no_sell_listing(self) -> None:
        row = droprecord.archive_priced(theirs(86181, None), None)
        self.assertEqual((None, "", None), (row.unit_price_copper, row.price_basis, row.sell_copper))
        self.assertEqual(screen.BASIS_NOT_PRICED, screen._basis(row, screen.Verdict("drop", says="")))

    def test_a_currency_row_is_untouched(self) -> None:
        coin = theirs(1, None, kind="currency", quantity=52)
        self.assertIs(coin, droprecord.archive_priced(coin, 6000))

    def test_a_row_found_unsellable_keeps_the_vendors_price_now(self) -> None:
        """unpriced_if took Black Box's price away from a thing Compass knows cannot be
        sold; the vendor's price the row now carries stays (block 24's as_unsellable)."""
        row = droprecord.archive_priced(theirs(BOOK, 7000, "live"), self.vendor(BOOK))
        self.assertEqual((7000, "live"), (row.unit_price_copper, row.price_basis))
        wiped = unpriced_if(row, lambda item_id: True)
        self.assertEqual((False, 6000, droprecord.VENDOR_BASIS), (wiped.tradable, wiped.worth, wiped.price_basis))


class TheTabReadsItTests(unittest.TestCase):
    def test_read_day_prices_black_boxs_rows_and_the_tab_says_vendor(self) -> None:
        graph = his_graph()
        rows = [theirs(BOOK, None, n=1), theirs(ECTO, 1720, "daily", n=2), theirs(LEGS, 90, "live", n=3),
                theirs(86181, None, n=4)]
        judged, _ = read_day(AnArchive(rows), temp_root() / "archive", day=DAY, vendor=vendor_of(graph))
        said = {event.entity_id: screen.row_of(event, verdict) for event, verdict in judged}
        self.assertEqual((6000, screen.BASIS_VENDOR), (said[BOOK]["worth"], said[BOOK]["basis"]))
        self.assertEqual((1720, screen.BASIS_BUY_ORDER), (said[ECTO]["worth"], said[ECTO]["basis"]))
        self.assertEqual((185, screen.BASIS_VENDOR), (said[LEGS]["worth"], said[LEGS]["basis"]))
        self.assertEqual((None, screen.BASIS_NOT_PRICED, screen.NOT_PRICED),
                         (said[86181]["worth"], said[86181]["basis"], said[86181]["worth_text"]))

    def test_without_the_reference_nothing_is_priced_by_the_vendor(self) -> None:
        judged, _ = read_day(AnArchive([theirs(BOOK, None)]), temp_root() / "archive", day=DAY)
        self.assertIsNone(judged[0][0].unit_price_copper)

    def test_the_window_reads_the_day_with_the_references_vendor(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        body = source.split("def _read_the_day", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("vendor=self._vendor_pays", body)


if __name__ == "__main__":
    unittest.main()
