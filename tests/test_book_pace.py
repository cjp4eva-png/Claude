"""How often the order book really changes, measured rather than assumed.

The owner asked the question and the archive answered it: on 15 September,
commerce/listings came back identical across four 5-minute reads while
commerce/prices moved the lowest listing five times in the same window.  The
API serves the book on a schedule of its own.

So the recorder measures its own lanes: for each read, the share of items whose
book differs from the read before it.  Nothing here changes how often anything
is read - the lane's clock is his to set - it is written down so there is
something to decide from.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from compass.market import MarketRecorder
from compass.watchlist import Watchlist

from tests.compass_support import make_settings, temp_root


def a_book(top_buy: int, top_buy_quantity: int = 100) -> dict:
    return {"id": 19721,
            "buys": [{"unit_price": top_buy, "quantity": top_buy_quantity},
                     {"unit_price": top_buy - 1, "quantity": 500}],
            "sells": [{"unit_price": top_buy + 150, "quantity": 800}]}


class BookPaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        client = mock.Mock(requests_made=0, has_key=True,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300,
                                                               "rate_limit_hits": 0}))
        self.recorder = MarketRecorder(client, self.settings,
                                       watchlist=Watchlist(self.settings.market.watchlist_file))

    def file(self) -> Path:
        return (Path(self.settings.storage.state_directory) / "market"
                / MarketRecorder.BOOK_CADENCE)

    def written(self) -> dict:
        return json.loads(self.file().read_text(encoding="utf-8"))

    def read(self, lane: str, rows: list[dict], at: str) -> None:
        marks = {int(r["id"]): self.recorder._book_mark(r) for r in rows}
        self.recorder._note_book_pace(lane, marks, at)

    def test_the_first_read_has_nothing_to_compare_with_and_says_so(self) -> None:
        self.read("listings-watch", [a_book(2000)], "2026-09-15T06:00:00+00:00")
        lane = self.written()["lanes"]["listings-watch"]
        self.assertEqual(1, len(lane["reads"]))
        self.assertIsNone(lane["reads"][0].get("share"))
        self.assertIsNone(lane["share_average"], "one read is not a measurement")

    def test_an_identical_read_is_nought_changed(self) -> None:
        """What the archive showed: four reads of the same book in a row."""
        for minute in ("06:00", "06:05", "06:10", "06:15"):
            self.read("listings-watch", [a_book(2000)], f"2026-09-15T{minute}:00+00:00")
        lane = self.written()["lanes"]["listings-watch"]
        self.assertEqual(3, lane["reads_compared"])
        self.assertEqual(0.0, lane["share_average"])
        self.assertEqual(3, lane["unchanged_reads"])

    def test_a_book_that_moved_is_counted(self) -> None:
        self.read("listings-watch", [a_book(2000)], "2026-09-15T06:00:00+00:00")
        self.read("listings-watch", [a_book(2001)], "2026-09-15T06:05:00+00:00")
        lane = self.written()["lanes"]["listings-watch"]
        self.assertEqual(1.0, lane["share_last"])
        self.assertEqual(1, lane["reads"][-1]["changed"])
        self.assertEqual(1, lane["reads"][-1]["compared"])

    def test_a_tier_deep_in_the_book_counts_as_a_change(self) -> None:
        """Counting only the top would call a book that moved a standing still."""
        self.read("listings-watch", [a_book(2000, 100)], "2026-09-15T06:00:00+00:00")
        self.read("listings-watch", [a_book(2000, 140)], "2026-09-15T06:05:00+00:00")
        self.assertEqual(1.0, self.written()["lanes"]["listings-watch"]["share_last"])

    def test_the_share_is_of_the_items_in_both_reads(self) -> None:
        """A lane whose membership changed is not a lane whose book changed."""
        first = [a_book(2000), {**a_book(2000), "id": 24295}]
        self.read("listings", first, "2026-09-15T06:00:00+00:00")
        self.read("listings", [a_book(2000)], "2026-09-15T07:00:00+00:00")
        read = self.written()["lanes"]["listings"]["reads"][-1]
        self.assertEqual(1, read["compared"])
        self.assertEqual(0, read["changed"])

    def test_each_lane_is_measured_on_its_own(self) -> None:
        self.read("listings", [a_book(2000)], "2026-09-15T06:00:00+00:00")
        self.read("listings", [a_book(2100)], "2026-09-15T07:00:00+00:00")
        self.read("listings-watch", [a_book(2000)], "2026-09-15T06:00:00+00:00")
        self.read("listings-watch", [a_book(2000)], "2026-09-15T06:05:00+00:00")
        lanes = self.written()["lanes"]
        self.assertEqual(1.0, lanes["listings"]["share_average"])
        self.assertEqual(0.0, lanes["listings-watch"]["share_average"])
        self.assertEqual({"listings", "listings-watch"}, set(lanes))

    def test_the_file_says_it_changes_nothing(self) -> None:
        self.read("listings", [a_book(2000)], "2026-09-15T06:00:00+00:00")
        self.assertIn("nothing here changes how often anything is read",
                      self.written()["what"])

    def test_it_says_when_it_began_measuring(self) -> None:
        self.read("listings", [a_book(2000)], "2026-09-15T06:00:00+00:00")
        self.read("listings", [a_book(2100)], "2026-09-15T07:00:00+00:00")
        self.assertEqual("2026-09-15T06:00:00+00:00",
                         self.written()["lanes"]["listings"]["measuring_since"])

    def test_only_the_last_four_hundred_reads_are_kept(self) -> None:
        for n in range(MarketRecorder.CADENCE_KEEPS + 20):
            self.read("listings-watch", [a_book(2000 + n)], f"2026-09-15T06:{n % 60:02d}:00+00:00")
        self.assertEqual(MarketRecorder.CADENCE_KEEPS,
                         len(self.written()["lanes"]["listings-watch"]["reads"]))

    def test_the_line_in_the_log_is_hourly_and_not_every_read(self) -> None:
        self.assertTrue(self.recorder._say_pace("listings-watch", "2026-09-15T06:00:00+00:00"))
        self.assertFalse(self.recorder._say_pace("listings-watch", "2026-09-15T06:05:00+00:00"))
        self.assertTrue(self.recorder._say_pace("listings-watch", "2026-09-15T07:00:00+00:00"))

    def test_nothing_read_is_not_a_measurement_of_nothing(self) -> None:
        self.read("listings", [], "2026-09-15T06:00:00+00:00")
        self.assertFalse(self.file().is_file())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
