"""An item on its way to the bank or storage keeps counting (block 55, section 1; THE list item 200; his 407).

The game's API drops a thing from a character's bags the moment he deposits it and lists it in the bank or material
storage minutes later: on 10 October Gift of Amnytas and Gift of Skywatch Archipelago were in Babyrasta's bags at
22:01:38Z, nowhere in the reads of 22:05:54Z to 22:09:17Z, and in the bank from 22:14:18Z - and the plan went from
"done" back to "have 0" while he stood at the bank.  Units a read lost from a character's bags, with no use of them in
the drops record and the drops record hearing that character between the two reads, keep counting for up to twenty
minutes after the read that lost them, or until a read lists them again, whichever comes first - counted once.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.account import (API_BEHIND_MINUTES, ON_ITS_WAY, ON_ITS_WAY_MINUTES, ON_ITS_WAY_NOTE, ON_ITS_WAY_WORDS,
                             AccountState, Holding, place_words)

from tests.compass_support import temp_root
from tests.every_pc_support import a_snapshot

UTC = _dt.timezone.utc
GIFT, OTHER = 100798, 200
#: The reads of 10 October: the gift in Babyrasta's bags, then nowhere, then in the bank.
LISTED = _dt.datetime(2026, 10, 10, 22, 1, 38, tzinfo=UTC)
LOST = _dt.datetime(2026, 10, 10, 22, 5, 54, tzinfo=UTC)
BANKED = _dt.datetime(2026, 10, 10, 22, 14, 18, tzinfo=UTC)
WHO = "Babyrasta"


def shelf(*rows: dict, failed: tuple[str, ...] = ()) -> list[dict]:
    """A holdings read of every place, ``failed`` ones not read, and the rows given."""
    areas = [{"kind": "area", "area": area, "observed": area not in failed}
             for area in ("materials", "bank", "shared", "characters", f"character:{WHO}", "character:Remamis")]
    return areas + list(rows)


def bags(item: int, count: int, who: str = WHO) -> dict:
    return {"item_id": item, "count": count, "location": "character", "character": who}


def bank(item: int, count: int) -> dict:
    return {"item_id": item, "count": count, "location": "bank"}


def a_drop(at: _dt.datetime, items: list, who: str = WHO) -> dict:
    return {"kind": "drop", "at": at.isoformat(), "character": who, "items": items, "currencies": []}


class OnItsWayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive"
        self.drops = self.root / "state" / "drops" / "drops.jsonl"
        self.drops.parent.mkdir(parents=True)
        self.drops.write_text("", encoding="utf-8")

    def read(self, at: _dt.datetime, *rows: dict, name: str = "rec", failed: tuple[str, ...] = ()) -> None:
        a_snapshot(self.archive / "market" / "holdings", at, shelf(*rows, failed=failed), name=name)

    def heard(self, *lines: dict) -> None:
        with self.drops.open("a", encoding="utf-8") as out:
            for line in lines:
                out.write(json.dumps(line) + "\n")

    def load(self, now: _dt.datetime, *, drops: bool = True) -> AccountState:
        return AccountState.load(self.archive, drops=self.drops if drops else None, now=now)

    def deposit(self) -> None:
        """His 10 October: the gift in the bags, then nowhere, and Babyrasta heard buying with a statuette between."""
        self.read(LISTED, bags(GIFT, 1), bank(OTHER, 5), name="a")
        self.read(LOST, bank(OTHER, 5), name="b")
        self.heard(a_drop(LISTED + _dt.timedelta(minutes=2), [[78474, -1]]))

    def test_a_deposit_keeps_counting_as_the_bank_does_until_a_read_lists_it(self) -> None:
        self.deposit()
        account = self.load(LOST + _dt.timedelta(seconds=10))
        self.assertEqual(1, account.owned(GIFT), "the plans count it")
        self.assertEqual({ON_ITS_WAY: 1}, account.holdings[GIFT].by_location)
        self.assertEqual(1, account.on_its_way_count(GIFT))
        self.assertEqual(LOST + _dt.timedelta(minutes=ON_ITS_WAY_MINUTES), account.on_its_way_ends)
        self.assertEqual("you have 1 (1 on its way to your bank or storage)", account.holdings_note(GIFT))
        self.assertEqual(5, account.owned(OTHER), "nothing else moves")
        # The bank lists it: the hold ends at once, the gift counted once, in the bank.
        self.read(BANKED, bank(GIFT, 1), bank(OTHER, 5), name="c")
        account = self.load(BANKED + _dt.timedelta(seconds=10))
        self.assertEqual(1, account.owned(GIFT))
        self.assertEqual({"bank": 1}, account.holdings[GIFT].by_location)
        self.assertEqual({}, account.on_its_way)
        self.assertIsNone(account.on_its_way_ends)

    def test_every_read_in_between_keeps_it(self) -> None:
        self.deposit()
        for minutes in (1, 3, 5):                    # his presses of 22:06:42, 22:07:31 and 22:09:17
            self.read(LOST + _dt.timedelta(minutes=minutes), bank(OTHER, 5), name=f"m{minutes}")
            account = self.load(LOST + _dt.timedelta(minutes=minutes, seconds=10))
            self.assertEqual(1, account.owned(GIFT), minutes)
            self.assertEqual(LOST.isoformat(), account.on_its_way[GIFT].lost_at, "measured from the read that lost it")

    def test_a_use_in_the_drops_record_is_not_held(self) -> None:
        self.deposit()
        self.heard(a_drop(LOST - _dt.timedelta(minutes=1), [[GIFT, -1]]))
        account = self.load(LOST + _dt.timedelta(seconds=10))
        self.assertEqual(0, account.owned(GIFT))
        self.assertEqual({}, account.on_its_way)

    def test_a_use_the_api_had_not_shown_yet_is_not_held(self) -> None:
        # Used 3 minutes before the read that still listed it: the API is up to five minutes behind the game.
        self.deposit()
        self.heard(a_drop(LISTED - _dt.timedelta(minutes=API_BEHIND_MINUTES - 2), [[GIFT, -1]]))
        self.assertEqual(0, self.load(LOST + _dt.timedelta(seconds=10)).owned(GIFT))

    def test_nothing_heard_of_that_character_is_not_held_as_before(self) -> None:
        self.read(LISTED, bags(GIFT, 1), name="a")
        self.read(LOST, name="b")
        account = self.load(LOST + _dt.timedelta(seconds=10))
        self.assertEqual(0, account.owned(GIFT), "no drop record at all: a deposit cannot be told from a use")
        self.heard(a_drop(LISTED + _dt.timedelta(minutes=2), [[78474, -1]], who="Remamis"))
        self.assertEqual(0, self.load(LOST + _dt.timedelta(seconds=10)).owned(GIFT),
                         "another character heard, not the one whose bags lost it")

    def test_twenty_minutes_after_the_losing_read_the_hold_has_ended(self) -> None:
        self.deposit()
        self.assertEqual(1, self.load(LOST + _dt.timedelta(minutes=19, seconds=59)).owned(GIFT))
        account = self.load(LOST + _dt.timedelta(minutes=21))
        self.assertEqual(0, account.owned(GIFT))
        self.assertEqual({}, account.on_its_way)
        # A read 21 minutes on that does not list it: the same.
        self.read(LOST + _dt.timedelta(minutes=21), bank(OTHER, 5), name="late")
        self.assertEqual(0, self.load(LOST + _dt.timedelta(minutes=21, seconds=10)).owned(GIFT))

    def test_without_the_drops_record_nothing_is_held(self) -> None:
        self.deposit()
        self.assertEqual(0, self.load(LOST + _dt.timedelta(seconds=10), drops=False).owned(GIFT))
        self.assertEqual(0, AccountState.load(self.archive).owned(GIFT))

    def test_what_left_the_bank_or_storage_is_not_on_its_way_there(self) -> None:
        self.read(LISTED, bank(GIFT, 1), {"item_id": GIFT + 1, "count": 3, "location": "materials"}, name="a")
        self.read(LOST, name="b")
        self.heard(a_drop(LISTED + _dt.timedelta(minutes=2), [[78474, -1]]))
        account = self.load(LOST + _dt.timedelta(seconds=10))
        self.assertEqual(0, account.owned(GIFT))
        self.assertEqual(0, account.owned(GIFT + 1))

    def test_from_the_shared_slots_any_character_heard_will_do(self) -> None:
        self.read(LISTED, {"item_id": GIFT, "count": 1, "location": "shared"}, name="a")
        self.read(LOST, name="b")
        self.heard(a_drop(LISTED + _dt.timedelta(minutes=2), [[78474, -1]], who="Remamis"))
        self.assertEqual(1, self.load(LOST + _dt.timedelta(seconds=10)).on_its_way_count(GIFT))

    def test_a_failed_read_is_neither_a_loss_nor_a_count_twice(self) -> None:
        self.deposit()
        # The bank read fails: its rows are carried (block 14) and it is no fall of anything in it.
        self.read(LOST + _dt.timedelta(minutes=2), name="failed", failed=("bank",))
        account = self.load(LOST + _dt.timedelta(minutes=2, seconds=10))
        self.assertEqual(1, account.owned(GIFT))
        self.assertEqual(5, account.owned(OTHER))
        self.assertNotIn(OTHER, account.on_its_way)
        # The bank read again lists the gift: the hold ends, once.
        self.read(BANKED, bank(GIFT, 1), bank(OTHER, 5), name="c")
        account = self.load(BANKED + _dt.timedelta(seconds=10))
        self.assertEqual(1, account.owned(GIFT))
        self.assertEqual({}, account.on_its_way)

    def test_part_of_it_listed_ends_that_part(self) -> None:
        self.read(LISTED, bags(GIFT, 3), name="a")
        self.read(LOST, name="b")
        self.heard(a_drop(LISTED + _dt.timedelta(minutes=2), [[78474, -1]]))
        self.assertEqual(3, self.load(LOST + _dt.timedelta(seconds=10)).owned(GIFT))
        self.read(BANKED, bank(GIFT, 2), name="c")
        account = self.load(BANKED + _dt.timedelta(seconds=10))
        self.assertEqual(3, account.owned(GIFT))
        self.assertEqual({"bank": 2, ON_ITS_WAY: 1}, account.holdings[GIFT].by_location)

    def test_a_thing_worn_or_in_the_armory_is_not_held(self) -> None:
        self.deposit()
        a_snapshot(self.archive / "market" / "account", LOST, [
            {"kind": "area", "area": "characters", "observed": True},
            {"kind": "equipped", "item_id": GIFT, "character": WHO, "slot": "Ring1"}], name="b")
        self.assertEqual(0, self.load(LOST + _dt.timedelta(seconds=10)).on_its_way_count(GIFT))

    def test_the_words_of_the_place(self) -> None:
        self.assertEqual("on its way to your bank or storage", ON_ITS_WAY)
        self.assertEqual("the game lists it there a few minutes late", ON_ITS_WAY_NOTE)
        self.assertEqual(" · 1 on its way to your bank or storage: the game lists it there a few minutes late",
                         ON_ITS_WAY_WORDS.format(count=1))
        self.assertEqual("1 on its way to your bank or storage", place_words(ON_ITS_WAY, 1))
        self.assertEqual("bank 6", place_words("bank", 6))
        self.assertEqual("2 (bank 1, 1 on its way to your bank or storage)",
                         Holding(2, {"bank": 1, ON_ITS_WAY: 1}).describe())


class WhereItShowsTests(unittest.TestCase):
    """The plan line, the place row (do_i_hold and the Item tab read it) and the overlay feed's place words."""

    def held(self, count: int = 1, bank_count: int = 0) -> AccountState:
        from compass.account import AreaStatus, OnItsWay

        account = AccountState()
        by_location = {ON_ITS_WAY: count, **({"bank": bank_count} if bank_count else {})}
        account.holdings[GIFT] = Holding(count + bank_count, by_location)
        account.on_its_way[GIFT] = OnItsWay(count, lost_at=LOST.isoformat(), listed_at=LISTED.isoformat(),
                                            until=LOST + _dt.timedelta(minutes=20), left=(WHO,))
        for area in ("materials", "bank", "shared", "characters"):
            account.areas[area] = AreaStatus(area, True, at=LOST.isoformat())
        account.holdings_at = account.account_at = LOST.isoformat()
        return account

    def on_its_way_words(self, account: AccountState, have: int, reserved: int = 0) -> str:
        from compass.projects.plan import DONE, Line, PlanBuilder

        line = Line(state=DONE, kind="have", step="Gift of Amnytas", need=1, have=have, item_id=GIFT,
                    how="you already hold them, reserved to this project; costs nothing")
        builder = SimpleNamespace(graph=SimpleNamespace(account=account), reserved={GIFT: reserved} if reserved else {})
        PlanBuilder._on_its_way(builder, SimpleNamespace(lines=[line]))
        return line.how

    def test_a_plan_line_whose_have_counts_them_says_so(self) -> None:
        self.assertEqual("you already hold them, reserved to this project; costs nothing · 1 on its way to your bank "
                         "or storage: the game lists it there a few minutes late",
                         self.on_its_way_words(self.held(), have=1))

    def test_a_have_the_bank_covers_says_nothing_more(self) -> None:
        self.assertEqual("you already hold them, reserved to this project; costs nothing",
                         self.on_its_way_words(self.held(1, bank_count=3), have=2))
        self.assertTrue(self.on_its_way_words(self.held(1, bank_count=3), have=4).endswith(
            "1 on its way to your bank or storage: the game lists it there a few minutes late"))
        # The bank's three taken by a project served before this one: this one's one is the one on its way.
        self.assertTrue(self.on_its_way_words(self.held(1, bank_count=3), have=1, reserved=3).endswith(
            ": the game lists it there a few minutes late"))

    def test_the_place_row(self) -> None:
        from compass.graph import Graph
        from compass.position import fifo
        from compass.server import position_payload
        from compass.transactions import Ledger

        from tests.test_graph import NOW, build_world

        ref, market = build_world(temp_root())
        account = self.held()
        account.holdings[1] = account.holdings.pop(GIFT)
        p = position_payload(Graph(ref, market, account=account), Ledger(), ref.items[1], fifo([], held_now=1),
                             holdback=None, material_ids=set(), now=NOW)
        row = next(pl for pl in p["places"] if pl["place"] == ON_ITS_WAY)
        self.assertEqual({"place": "on its way to your bank or storage", "count": 1, "kind": "on its way",
                          "note": "the game lists it there a few minutes late"}, row)
        self.assertEqual(1, p["total"])

    def test_the_overlay_feed_names_the_place(self) -> None:
        from compass.rotations.feed import IN_ONE_PLACE

        self.assertEqual("on its way to your bank or storage", IN_ONE_PLACE[ON_ITS_WAY])

    def test_the_window_loads_the_account_again_when_the_twenty_minutes_are_over(self) -> None:
        from compass.server import AppState

        app = SimpleNamespace(graph=SimpleNamespace(account=self.held()))
        self.assertFalse(AppState.on_its_way_ended(app, LOST + _dt.timedelta(minutes=19)))
        self.assertTrue(AppState.on_its_way_ended(app, LOST + _dt.timedelta(minutes=20)))
        self.assertFalse(AppState.on_its_way_ended(SimpleNamespace(graph=None), LOST))


if __name__ == "__main__":
    unittest.main()
