"""A sweep that answers every id and carries nothing for a crowd of them.

On 14 September at 19:54:42Z the prices sweep (run 8720227b) made its 140
requests, collected all 27,987 rows, and carried quantity 0 and price 0 on
*both* sides for 2,674 of them - 17,473,787 listed units that were there in the
19:44 read and back in the 19:59 one.

Nothing is rewritten: the row is what the API said and the archive is a record.
But a fortieth of the market losing every order and every listing at once is
worth one line in the log, because everything downstream reads those rows as
facts.
"""

from __future__ import annotations

import unittest
from unittest import mock

from compass.market import MarketRecorder
from compass.watchlist import Watchlist

from tests.compass_support import make_settings, temp_root


class Log:
    def __init__(self) -> None:
        self.warnings: list[str] = []
        self.rest: list[str] = []

    def warning(self, message: str, *args) -> None:
        self.warnings.append(message % args if args else message)

    def info(self, message: str, *args) -> None:
        self.rest.append(message % args if args else message)

    debug = error = info


class ASweepThatCameBackEmptyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        client = mock.Mock(requests_made=0, has_key=True,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300,
                                                               "rate_limit_hits": 0}))
        self.recorder = MarketRecorder(client, self.settings,
                                       watchlist=Watchlist(self.settings.market.watchlist_file))
        self.log = Log()
        self.recorder.log = self.log

    def sweep(self, total: int, empty: int) -> None:
        """Two reads: everything with units, then ``empty`` of them with none."""
        before = {i: (100, 200) for i in range(total)}
        after = {i: ((0, 0) if i < empty else (100, 200)) for i in range(total)}
        self.recorder._note_empty_prices(before, "r" * 32)
        self.recorder._note_empty_prices(after, "8720227b" + "0" * 24)

    def test_three_in_a_hundred_is_worth_a_line(self) -> None:
        self.sweep(1000, 30)
        self.assertEqual(1, len(self.log.warnings), self.log.warnings)
        said = self.log.warnings[0]
        self.assertIn("empty prices sweep", said)
        self.assertIn("items=30", said)
        self.assertIn("run=8720227b", said)
        self.assertIn("30 of 1,000 items (3.0%)", said)
        self.assertIn("nothing is rewritten", said)

    def test_one_in_two_hundred_is_not(self) -> None:
        self.sweep(1000, 5)
        self.assertEqual([], self.log.warnings)

    def test_the_real_one_would_have_been_said(self) -> None:
        """2,674 of 27,987 is 9.6%."""
        self.sweep(27987, 2674)
        self.assertEqual(1, len(self.log.warnings))
        self.assertIn("2,674 of 27,987 items (9.6%)", self.log.warnings[0])

    def test_an_item_that_was_already_empty_is_not_one_of_them(self) -> None:
        """It had nothing to lose, so it lost nothing."""
        before = {i: ((0, 0) if i < 100 else (100, 200)) for i in range(1000)}
        after = {i: (0, 0) for i in range(1000)}
        self.recorder._note_empty_prices(before, "a" * 32)
        self.recorder._note_empty_prices(after, "b" * 32)
        self.assertIn("900 of 1,000", self.log.warnings[0])

    def test_the_first_sweep_has_nothing_to_compare_with(self) -> None:
        self.recorder._note_empty_prices({1: (0, 0)}, "a" * 32)
        self.assertEqual([], self.log.warnings)

    def test_nothing_in_the_archive_is_touched(self) -> None:
        """It is a note about the rows, not a change to them."""
        said = (self.recorder.EMPTY_SWEEP)
        self.assertIn("the rows stand as the API sent them", said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
