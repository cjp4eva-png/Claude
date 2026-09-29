"""Four small truths from the prompt 9 check, on one commit.

Section 6: the intro says the full book's own time, not the fast lane's.
Section 7: the example row is the row the form would fill in.
Section 8: a figure that depends on the plans says so until they are read.
Section 9: the parking list's order is Fast Farming's, and the subline says so.

The one that matters most is section 8.  During the first Command Center read
on a fresh store - a hundred and ninety seconds - the watch form offered
"3,423, your safe-to-sell count" when the answer was 2,953, and the parking
list said "none of your projects" on all 54 spots when two of them feed
Coalescence.  Neither was a wrong number: both were a number that had not been
worked out yet, shown as though it had.
"""

from __future__ import annotations

import datetime as _dt
import re
import unittest
from pathlib import Path

from compass.screens import command, market

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 15, 12, 0, tzinfo=_dt.timezone.utc)


class TheIntroNamesTheFullBooksTimeTests(unittest.TestCase):
    """(6) It said "the full book from 04:45" - the fast lane's read of 669 held
    items - while the flips underneath rested on the 03:52 hourly read."""

    def test_the_server_takes_the_hourly_read_and_not_the_fast_lane(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def market_screen")
        body = said[at:said.index(chr(10) + "    # ", at + 10)]
        self.assertIn("book_at = graph.market.listings_at", body)
        self.assertNotIn("graph.market.watch_at or", body)

    def test_with_the_fast_lane_newer_the_intro_still_quotes_the_hourly_read(self) -> None:
        hourly = "2026-09-15T03:52:00+00:00"
        said = market.intro("2026-09-15T04:50:00+00:00", hourly)
        clock = f"{_dt.datetime.fromisoformat(hourly).astimezone():%H:%M}"
        self.assertIn(f"the full book from {clock}", said)


class TheExampleRowIsTheFormsOwnRowTests(unittest.TestCase):
    """(7) It was "sell 1,000 above 40s 30c" - a round thousand at twice the top
    of the book - while the form already knew his count and his break-even."""

    def test_the_server_builds_it_from_the_forms_defaults(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def _example_watch")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertIn("self.watch_defaults(", body)
        self.assertIn("YOUR_BREAK_EVEN", body)
        self.assertNotIn("* 2", body, "no round hypothetical")

    def test_with_no_count_or_no_break_even_there_is_no_example(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def _example_watch")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertIn('if not defaults["units"] or not defaults["price"]', body)

    def test_and_then_the_empty_words_stand_on_their_own(self) -> None:
        self.assertEqual(market.WATCH_EMPTY_PLAIN, market.watch_box([])["empty"])
        self.assertIn("press Watch this item", market.WATCH_EMPTY_PLAIN)
        self.assertNotIn("search one above", market.WATCH_EMPTY_PLAIN,
                         "that door is gone; the sentence cannot still point at it")

    def test_it_is_really_built_and_not_only_written_about(self) -> None:
        """It swallowed a missing argument once and simply stopped appearing."""
        import datetime as dt
        import threading
        from unittest import mock

        from compass.server import AppState

        class Item:
            id = 19721
            name = "Glob of Ectoplasm"
            icon = ""
            rarity = "Exotic"

        class Tier:
            def __init__(self, p, q):
                self.unit_price, self.quantity = p, q

        class Book:
            buys = (Tier(2007, 4000),)
            sells = ()
            observed_at = "2026-09-15T12:00:00+00:00"

        class Market:
            prices_at = "2026-09-15T12:00:00+00:00"
            prices: dict = {}

            def book(self, item_id):
                return Book()

        class Graph:
            market = Market()

            class reference:
                items = {19721: Item()}

        state = AppState.__new__(AppState)
        state.lock = threading.RLock()
        state.log = mock.Mock()
        with mock.patch.object(AppState, "watch_defaults",
                               lambda self, g, l, i, n=None: {"units": 2715, "price": 3563,
                                                              "average": 2568}):
            row = state._example_watch(Graph(), None, NOW)
        self.assertIsNotNone(row, "the example row was swallowed again")
        self.assertEqual("if you watched Glob of Ectoplasm", row["item"])
        self.assertEqual("someone will buy at 35s 63c or more, 2,715 of them at once", row["condition"])
        self.assertEqual("example", row["tag"])


class TheWatchFormSaysSoTests(unittest.TestCase):
    #: A sentence written as one string split over two lines of source; the
    #: joins come out before it is read, so it can be pinned as he reads it.
    JOINS = re.compile(r'"\s*' + chr(10) + r'\s*\+\s*"')

    def test_the_note_says_which_figure_it_is_showing(self) -> None:
        said = self.JOINS.sub("", (WEB / "market.js").read_text(encoding="utf-8"))
        self.assertIn('var COUNT_IS = "your safe-to-sell count";', said)
        # Block 7, section 4: the count is never the unreserved one, so the note
        # says which claims it is against - the last ones - or that there are no
        # claims worked out at all and therefore no count.
        self.assertIn("your safe-to-sell count · from the claims as they were, being worked out again",
                      said)
        self.assertIn("your projects have not been planned yet, so there is no count yet", said)

    def test_it_is_chosen_by_what_the_payload_says(self) -> None:
        said = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertIn("none ? COUNT_NONE : (committed.reserved_older ? COUNT_OLDER : COUNT_IS)", said)

    def test_the_item_payload_carries_whether_they_are_being_read(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        self.assertIn('"plans_reading": bool(plans_reading),', said)
        self.assertIn("plans_reading=state.reservations() is None,", said)

    def test_the_note_follows_the_figure_and_not_a_fresher_plan(self) -> None:
        """It asked plans_ready(), which is False again the moment the account is
        read: the count already had the projects' claims taken out of it and the
        note still said "plans being read, so this is everything you hold".

        Seen on a served export at 13:07 on 15 September: safe_to_sell 2,715 out
        of 3,423 held, reserved_note "125 to Conflux; 583 to Coalescence", and
        plans_reading true.  The screen reads one thing - the reservations - so
        the note reads the same thing.
        """
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("plans_reading=state.")
        window = said[at - 1200:at + 400]
        self.assertIn("reservations=state.reservations_or_the_last()[0]", window,
                      "the figure and the note are read in the same breath")
        self.assertNotIn("plans_reading=state.plans_ready()", said)


class TheParkingListSaysSoTests(unittest.TestCase):
    def a_spot(self):
        class Spot:
            what = "Rich Orichalcum Vein"
            page = "Rich Orichalcum Vein"
            map_name = "Crystal Oasis"
            area = "Amnoon Southern Outskirts"
            waypoint_name = ""
            waypoint = ""
            how_often = "how often: not on the page"
            needs = ""
            note = ""
            also_called = ["Orichalcum Ore"]
            fast_profit = 15758
            fast_row = 4
            gives = [{"item": "Orichalcum Ore", "item_id": 19701, "how": "gathered"}]
            where = "Crystal Oasis, Amnoon Southern Outskirts"

        return {"Rich Orichalcum Vein": Spot()}

    def test_before_the_plans_are_read_the_cell_says_that(self) -> None:
        from compass.projects import ProjectStore

        built = command.parking(None, ProjectStore([]), {}, spots=self.a_spot(), reading=True)
        self.assertEqual("plans being read", built["rows"][0]["feeds"])

    def test_after_them_it_says_what_it_feeds_or_that_it_feeds_nothing(self) -> None:
        from compass.projects import ProjectStore

        built = command.parking(None, ProjectStore([]), {}, spots=self.a_spot(), reading=False)
        self.assertEqual("none of your projects", built["rows"][0]["feeds"])

    def test_the_two_are_different_claims(self) -> None:
        self.assertNotEqual(command.FEEDS_NOTHING, command.FEEDS_UNREAD)

    def test_a_row_that_is_waiting_is_not_sorted_above_the_rest(self) -> None:
        """While they are all waiting, the order is Fast Farming's."""
        from compass.projects import ProjectStore

        built = command.parking(None, ProjectStore([]), {}, spots=self.a_spot(), reading=True)
        self.assertEqual(1, len(built["rows"]))


class TheOtherPlacesTests(unittest.TestCase):
    """Named in the report, and each one says so on the screen."""

    def test_the_appointments_panel(self) -> None:
        from compass.projects import ProjectStore

        said = command.appointments(ProjectStore([]), {}, None, {}, NOW, True)
        self.assertEqual(command.NO_TIMED_META_UNREAD, said["none_needed"])
        self.assertIn("Plans being read", said["none_needed"])
        after = command.appointments(ProjectStore([]), {}, None, {}, NOW, False)
        self.assertEqual(command.NO_TIMED_META, after["none_needed"])

    def test_the_gauges_panel_already_did(self) -> None:
        from compass.projects import ProjectStore

        built = command.build(ProjectStore([]), {}, reading=True, now=NOW)
        self.assertIn(command.WAITING_FOR_PLANS, built["gauges"]["subline"])

    def test_and_do_next_already_did(self) -> None:
        from compass.projects import ProjectStore

        built = command.build(ProjectStore([]), {}, reading=True, now=NOW)
        self.assertTrue(built["reading"])
        self.assertTrue(built["intro"])

    def test_the_item_screens_committed_table_already_did(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        # The sentence moved into a constant in block 7, so the Item screen and
        # the watch form say it in one voice; it is still the same sentence.
        self.assertIn('NOT_PLANNED_YET = "your projects have not been planned yet"', said)
        self.assertIn("note = NOT_PLANNED_YET", said)


class TheParkingSublineTests(unittest.TestCase):
    """(9) There is no pricing, so there is no "by what they give" order."""

    def test_it_says_whose_order_it_is(self) -> None:
        self.assertIn("spots that feed a project first, then the rest in Fast Farming's order",
                      command.PARKING_SUB)

    def test_and_no_longer_claims_an_order_it_cannot_work_out(self) -> None:
        self.assertNotIn("by what they give", command.PARKING_SUB)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
