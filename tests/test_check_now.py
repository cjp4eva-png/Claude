"""Check now: one item, read from the game this second.

Two requests at interactive priority and nothing else - not the whole market,
not the account - and nothing written to the recorder's archive: that archive is
a record of the recorder's own sweeps, and a row he pressed a button on is not
one of them.  The window keeps the answer for its own screens until a sweep
lands that is newer.

A read that did not happen keeps the figures it had and says why.  An empty row
would be worse than an old one.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import conditions as c
from compass import flips
from compass.screens import market as screen

NOW = _dt.datetime(2026, 9, 15, 6, 50, tzinfo=_dt.timezone.utc)
WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


class Record:
    def __init__(self, payload: dict) -> None:
        self.payload = payload


class Result:
    def __init__(self, rows: list[dict]) -> None:
        self.records = [Record(r) for r in rows]
        self.missing_ids: list[int] = []


class Client:
    """One API client that counts what was asked of it."""

    has_key = True

    def __init__(self, fail: bool = False) -> None:
        self.asked: list[tuple[str, tuple[int, ...]]] = []
        self.kwargs: list[dict] = []
        self.requests_made = 0
        self.fail = fail

    def get_ids(self, endpoint, ids, **kw):
        self.asked.append((endpoint, tuple(ids)))
        self.kwargs.append(dict(kw))
        self.requests_made += 1
        if self.fail:
            raise RuntimeError("transport failure: getaddrinfo failed")
        if endpoint == "commerce/prices":
            return Result([{"id": list(ids)[0],
                            "buys": {"unit_price": 2012, "quantity": 390_000},
                            "sells": {"unit_price": 2174, "quantity": 2_000_000}}])
        return Result([{"id": list(ids)[0],
                        "buys": [{"unit_price": 2012, "quantity": 4000},
                                 {"unit_price": 2011, "quantity": 900}],
                        "sells": [{"unit_price": 2174, "quantity": 800}]}])


class Item:
    id = 19721
    name = "Glob of Ectoplasm"
    icon = ""
    rarity = "Exotic"


class Market:
    def __init__(self) -> None:
        self.prices_at = "2026-09-15T06:31:00+00:00"
        self.prices: dict = {}

    def book(self, item_id):
        return None


class Reference:
    items = {19721: Item()}


class Graph:
    """A world of its own for each test: one shared clock between them made a
    test that moved it on change the answer of the next one."""

    def __init__(self) -> None:
        self.market = Market()
        self.reference = Reference()


def a_state(client: Client, *, viewer: bool = False):
    """The smallest thing that can answer check_now: the method under test, on
    an object carrying only what it touches."""
    import threading

    from compass.server import AppState

    state = AppState.__new__(AppState)
    state.lock = threading.RLock()
    state.log = mock.Mock()
    state.graph = Graph()
    state._checked = {}
    state.viewer = viewer
    state.client = lambda: client
    state.snapshot = lambda: (state.graph, None)
    return state


class OnEveryPCTests(unittest.TestCase):
    """(Block 10, section 8) Prices and the book are public: they need no key.

    On the PC he plays on, Check now answered "this PC has no API key; prices
    are read on DEDICATED-PC and published at 03:21".  His words: "i shouldnt
    have to wait until dedicated pc reads the prices ... if im manually trying
    to update it should."  Prices only: the account is a different question.
    """

    def test_a_viewer_asks_the_game_itself(self) -> None:
        client = Client()
        client.has_key = False
        said = a_state(client, viewer=True).check_now({"item_id": 19721})
        self.assertTrue(said["ok"], said)
        self.assertEqual(2, said["requests"])
        self.assertEqual([("commerce/prices", (19721,)), ("commerce/listings", (19721,))],
                         client.asked)

    def test_the_answer_is_the_same_shape_every_screen_reads(self) -> None:
        client = Client()
        client.has_key = False
        state = a_state(client, viewer=True)
        state.check_now({"item_id": 19721})
        kept = state.checked(19721)
        self.assertEqual(2012, kept["price"].buy_price)
        self.assertEqual(4000, kept["book"].buys[0].quantity)
        self.assertTrue(kept["at"], "and it carries the second it was read")

    def test_no_key_is_asked_for_and_none_is_sent(self) -> None:
        client = Client()
        client.has_key = False
        a_state(client, viewer=True).check_now({"item_id": 19721})
        self.assertEqual([], [call for call in client.kwargs if "api_key" in call],
                         "the endpoints are public; nothing hands a key to them")

    def test_the_account_is_read_on_the_pc_that_asks(self) -> None:
        # Prices only in block 10; the account since block 53, section 2 (his "COMPASS NEEDS TO BE SELF SUFFICIENT
        # FOR ALL PCS" of 7 October): the press reads on any PC whose settings hold a key, and a viewer is never
        # turned away to DEDICATED-PC before the key is looked at.
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def read_account_now")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertNotIn('read_on_the_recording_pc("the account")', body)
        self.assertIn("NO_KEY_HERE", body)

    def test_check_now_no_longer_turns_a_viewer_away(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def check_now")
        body = said[at:said.index(chr(10) + "    # ", at + 10)]
        self.assertNotIn("read_on_the_recording_pc", body)


class TwoRequestsAndNothingElseTests(unittest.TestCase):
    def test_it_asks_for_prices_and_the_book_for_that_one_item(self) -> None:
        client = Client()
        said = a_state(client).check_now({"item_id": 19721})
        self.assertTrue(said["ok"])
        self.assertEqual(2, said["requests"])
        self.assertEqual([("commerce/prices", (19721,)), ("commerce/listings", (19721,))],
                         client.asked)

    def test_the_answer_is_kept_for_the_window_and_written_nowhere(self) -> None:
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        kept = state.checked(19721)
        self.assertIsNotNone(kept)
        self.assertEqual(2012, kept["price"].buy_price)
        self.assertEqual(4000, kept["book"].buys[0].quantity)

    def test_a_sweep_that_is_newer_takes_its_place(self) -> None:
        """The window keeps it until the recorder overtakes it, and no longer.

        The sweep's time is worked out from the read's own, not typed: this
        said "2026-09-15T23:00" and passed until the clock really reached
        23:00 UTC on 15 September, which it did while this block was being
        built.
        """
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        state.graph.market.prices_at = _a_minute_after(state.checked(19721)["at"])
        self.assertIsNone(state.checked(19721))

    def test_an_item_the_data_does_not_know_is_refused_before_any_request(self) -> None:
        client = Client()
        said = a_state(client).check_now({"item_id": 1})
        self.assertIn("no item with id 1", said["error"])
        self.assertEqual([], client.asked)


class AReadThatDidNotHappenTests(unittest.TestCase):
    def test_it_says_so_and_names_the_read_still_on_the_screen(self) -> None:
        state = a_state(Client(fail=True))
        said = state.check_now({"item_id": 19721})
        self.assertFalse(said["ok"])
        self.assertIn("the API did not answer", said["problem"])
        self.assertRegex(said["problem"], r"showing the \d\d:\d\d read")
        self.assertIn("getaddrinfo", said["why"], "and the log line keeps the real reason")

    def test_and_nothing_is_kept_so_the_row_keeps_what_it_had(self) -> None:
        state = a_state(Client(fail=True))
        state.check_now({"item_id": 19721})
        self.assertIsNone(state.checked(19721))


class TheRowIsWorkedOutAgainTests(unittest.TestCase):
    def test_a_watch_row_is_decided_against_the_new_read(self) -> None:
        watch = c.Watch(item_id=19721, name="Glob of Ectoplasm", kind=c.DEPTH, price=2000,
                        units=1000, id="x")
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        fresh = state.checked(19721)
        said = c.decide(watch, book=fresh["book"])
        self.assertTrue(said.met)
        self.assertEqual("buy orders take 4,900 above that price; the highest is 20s 12c",
                         said.decides)

    def test_and_its_age_reads_just_now(self) -> None:
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        fresh = state.checked(19721)
        at = _dt.datetime.fromisoformat(fresh["at"])
        self.assertEqual("just now", screen.read_words(fresh["at"], at))

    def test_a_flip_row_is_worked_out_again_from_the_new_read(self) -> None:
        was = flips.Flip(item_id=19721, name="Glob of Ectoplasm", buy_at=2001, sell_at=2999,
                         each=548, percent=0.27, a_day=900.0, filled_a_day=900.0, could=500,
                         tied_up=1_000_500)
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        fresh = state.checked(19721)
        now = flips.again(was, fresh["price"], fresh["book"])
        self.assertEqual(2013, now.buy_at, "one copper over the new highest buy order")
        self.assertEqual(2173, now.sell_at, "one under the new lowest listing")
        self.assertEqual(flips.gain_of(2013, 2173), now.each)

    def test_a_row_that_no_longer_passes_says_so_rather_than_staying_put(self) -> None:
        was = flips.Flip(item_id=19721, name="Glob of Ectoplasm", buy_at=2001, sell_at=2999,
                         each=548, a_day=900.0, filled_a_day=900.0, could=500)
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        fresh = state.checked(19721)
        now = flips.again(was, fresh["price"], fresh["book"])
        self.assertFalse(now.still_passes, "the gain no longer clears a tenth of the price")


class ItIsOnEveryRowAndOnTheItemScreenTests(unittest.TestCase):
    def test_both_lists_carry_the_control(self) -> None:
        # His watch list lives on the Item tab since block 34 (section 5), with the control.
        from compass.screens import watches

        self.assertIn("check", [key for key, _ in watches.LIST_COLUMNS])
        self.assertIn("check", [key for key, _ in screen.FLIP_COLUMNS])
        self.assertEqual("check now", screen.CHECK_NOW)
        self.assertEqual("check now", watches.CHECK_NOW)

    def test_the_item_screens_price_tiles_carry_it_too(self) -> None:
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="check-now"', markup)
        tiles = markup.index('class="tiles"')
        self.assertGreater(markup.index('id="check-now"'), tiles, "beside the price tiles")

    def test_the_window_asks_the_one_endpoint(self) -> None:
        for name in ("market.js", "app.js"):
            said = (WEB / name).read_text(encoding="utf-8")
            self.assertIn('"/api/check-now"', said, name)

    # test_the_example_row_carries_no_control_at_all left with the Market's example row (block 34,
    # section 5).

class ItMustNotBreakTheItemScreenTests(unittest.TestCase):
    """The fault: the fresh read was a look-alike carrying two prices and no
    quantities, and every GET of that item answered 500 from then until a sweep
    overtook it - "could not open item 19721: 'PriceRead' object has no
    attribute 'buy_quantity'".

    One shape, one reader: what the window keeps is a Price and a Book, the
    same two the screens read everywhere else.
    """

    def test_what_is_kept_is_the_shape_every_screen_reads(self) -> None:
        from compass.graph.loaders import Price
        from compass.graph.model import Book

        state = a_state(Client())
        state.check_now({"item_id": 19721})
        kept = state.checked(19721)
        self.assertIsInstance(kept["price"], Price)
        self.assertIsInstance(kept["book"], Book)

    def test_it_keeps_everything_the_api_answered(self) -> None:
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        price = state.checked(19721)["price"]
        self.assertEqual(2012, price.buy_price)
        self.assertEqual(390_000, price.buy_quantity)
        self.assertEqual(2174, price.sell_price)
        self.assertEqual(2_000_000, price.sell_quantity)
        self.assertEqual(19721, price.item_id)

    def test_the_book_answers_everything_a_book_is_asked(self) -> None:
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        book = state.checked(19721)["book"]
        self.assertEqual(2012, book.best_buy)
        self.assertEqual(2174, book.best_sell)
        self.assertEqual(4900, book.demand)
        self.assertEqual(800, book.supply)
        self.assertEqual(19721, book.item_id)

    def test_the_price_tiles_read_it_without_falling_over(self) -> None:
        """The four figures the tiles show, off the fresh read."""
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        price = state.checked(19721)["price"]
        tiles = {"buy": price.buy_price, "sell": price.sell_price,
                 "wanted": price.buy_quantity, "listed": price.sell_quantity}
        self.assertEqual({"buy": 2012, "sell": 2174, "wanted": 390_000, "listed": 2_000_000},
                         tiles)

    def test_the_screen_says_which_read_the_book_came_from(self) -> None:
        from compass.server import BY_HAND, _which_lane

        self.assertEqual("you pressed check now", _which_lane(BY_HAND))
        self.assertEqual("every 5 min (fast lane)", _which_lane("listings-watch"))
        self.assertEqual("hourly full sweep", _which_lane("listings"))

    def test_a_read_a_sweep_has_overtaken_is_dropped_for_good(self) -> None:
        state = a_state(Client())
        state.check_now({"item_id": 19721})
        state.graph.market.prices_at = _a_minute_after(state.checked(19721)["at"])
        self.assertIsNone(state.checked(19721))
        self.assertEqual({}, state._checked, "and not kept about the place either")


def _a_minute_after(stamp: str) -> str:
    """A sweep time later than the read this test just made.

    Worked out rather than typed.  A date written into a test is true until the
    clock reaches it: these two read "2026-09-15T23:00" and began failing at
    23:00 UTC on 15 September, which is the same fault the Wizard's Vault
    question had - an answer that names a date goes stale the day it passes.
    """
    import datetime as _dt

    at = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return (at + _dt.timedelta(minutes=1)).isoformat()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
