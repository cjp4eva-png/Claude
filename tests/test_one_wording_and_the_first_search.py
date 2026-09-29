"""The Drops tab: "opened: <box>" both ways, and the first every-day search fast (block 34, section 8; THE list
items 170 and 175; his words of 28 September: "one wording", and "It bothers me just knowing about it now. So
let's fix this.").

(a) A wallet currency's row said "out of Zephyrite Supply Box" when the feed named the box and "opened:
Zephyrite Supply Box" when its message did: the item rows say "opened:" both ways, and so does it now.
(b) The FIRST search of every recorded day in a fresh window read every past day again (10.8 s for his 25
past days); a past day is kept ready now - each row's event and verdict a line, an index of their names - and
a search reads only the rows it matches, priced again from the newest prices read.
"""

from __future__ import annotations

import dataclasses
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import readyday
from compass.blackbox import Event
from compass.drops import KIND_CURRENCY, KIND_DROP, KIND_FOLDED, Verdict, classify
from compass.droprecord import COMPASS
from compass.screens import drops as screen

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]
BOX, SUPPLIES, TOKEN = 88145, 43773, 50
AT = "2026-09-27T22:02:08.9640000+00:00"
TYPES = {BOX: "Container", SUPPLIES: "Consumable"}


def row(n: int, kind: str, entity: int, quantity: int, name: str, *, source: str = "",
        source_id: int | None = None) -> Event:
    return Event(id=0, dedup_key=f"drflive:c:{n // 100}:{kind[0]}:{entity}", occurred_at=AT,
                 character="Supply Side Jesuz", entity_kind=kind, entity_id=entity, quantity=quantity, name=name,
                 source_name=source, source_entity_id=source_id)


class OneWording(unittest.TestCase):
    def test_one_box_the_feed_names_reads_opened(self) -> None:
        tokens = row(100, "currency", TOKEN, 3, "Festival Token", source="Zephyrite Supply Box", source_id=BOX)
        supplies = row(101, "item", SUPPLIES, 1, "Festival Supplies", source="Zephyrite Supply Box", source_id=BOX)
        said = classify(tokens, siblings=[tokens, supplies], item_types=TYPES)
        self.assertEqual((KIND_CURRENCY, "opened: Zephyrite Supply Box"), (said.kind, said.says))
        self.assertEqual(classify(supplies, siblings=[tokens, supplies], item_types=TYPES).says, said.says)

    def test_several_boxes_read_the_same(self) -> None:
        tokens = row(200, "currency", TOKEN, 27, "Festival Token")
        boxes = row(201, "item", BOX, -3, "Zephyrite Supply Box")
        self.assertEqual("opened: Zephyrite Supply Box", classify(tokens, siblings=[tokens, boxes], item_types=TYPES).says)

    def test_a_source_of_no_known_kind_reads_as_the_item_rows_do(self) -> None:
        coin = row(300, "currency", 1, 111, "Coin", source="Half-Eaten Backpack")
        self.assertEqual("out of Half-Eaten Backpack", classify(coin, siblings=[coin], item_types=TYPES).says)


def an_event(n: int, name: str, *, record: bool = True, item: int = 19721, quantity: int = 1,
             unit: int | None = 1500, tradable: bool = True) -> Event:
    return Event(id=n, dedup_key=f"k{n}", occurred_at=f"2026-09-20T12:{n:02d}:00+00:00", character="Ana",
                 entity_kind="item", entity_id=item, quantity=quantity, name=name, tradable=tradable,
                 unit_price_copper=unit, price_basis="buy order" if unit else "", source=COMPASS if record else "",
                 vendor_copper=16)


def a_day() -> list[tuple[Event, Verdict]]:
    return [(an_event(1, "Glob of Ectoplasm", quantity=3), Verdict(KIND_DROP, says="dropped")),
            (an_event(2, "Mystic Coin", item=19976), Verdict(KIND_DROP, says="dropped")),
            (an_event(3, "Glob of Ectoplasm", record=False, unit=1400), Verdict(KIND_DROP, says="opened: a box")),
            (an_event(4, "Pile of Bloodstone Dust", item=24277), Verdict(KIND_FOLDED, folds=("tx1",)))]


class Price(SimpleNamespace):
    pass


class TheDayKeptReady(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root()
        self.pairs = a_day()
        self.said = {"read_at": "2026-09-29T14:00:00+00:00", "counted": 4, "record": 3}
        readyday.keep(self.state, "2026-09-20", "the-key", self.pairs, self.said, {"19721": [1600, 1500]})

    def test_taken_under_its_key_while_the_prices_it_looked_at_stand(self) -> None:
        prices = {19721: Price(sell_price=1600, buy_price=1500)}
        kept = readyday.take(self.state, "2026-09-20", "the-key", prices)
        self.assertEqual((3, 1, {"tx1"}), (kept.read, kept.folded, kept.folds))
        self.assertEqual(self.said, kept.said)
        self.assertIsNone(readyday.take(self.state, "2026-09-20", "another key", prices))
        moved = {19721: Price(sell_price=1650, buy_price=1500)}
        self.assertIsNone(readyday.take(self.state, "2026-09-20", "the-key", moved), "a price its judging looked at moved")

    def test_only_the_rows_a_search_keeps_are_read(self) -> None:
        kept = readyday.take(self.state, "2026-09-20", "the-key", {19721: Price(sell_price=1600, buy_price=1500)})
        found = kept.pairs(lambda kind: True, "glob")
        self.assertEqual([1, 3], [event.id for event, _ in found])
        self.assertEqual(self.pairs[0], found[0], "the event and the verdict as they were kept")
        self.assertEqual([], kept.pairs(lambda kind: kind != KIND_DROP, "glob"))

    def test_a_record_row_is_priced_again_and_black_boxs_keeps_its_own(self) -> None:
        prices = {19721: Price(sell_price=1900, buy_price=1800)}
        record, archive = self.pairs[0][0], self.pairs[2][0]
        self.assertEqual(1800, readyday.repriced(record, prices).unit_price_copper)
        self.assertEqual(1400, readyday.repriced(archive, prices).unit_price_copper)
        unsellable = dataclasses.replace(record, tradable=False, unit_price_copper=16, price_basis="vendor")
        self.assertEqual(16, readyday.repriced(unsellable, prices).unit_price_copper, "a bound thing keeps the vendor's")

    def test_the_screen_reads_the_same_rows_as_a_whole_read(self) -> None:
        prices = {19721: Price(sell_price=1900, buy_price=1800), 19976: Price(sell_price=None, buy_price=None)}
        kept = readyday.take(self.state, "2026-09-20", "the-key", {19721: Price(sell_price=1600, buy_price=1500)})
        whole = [(readyday.repriced(e, prices), v) for e, v in self.pairs]
        for search in ("glob", "", "coin"):
            one = screen.build([("2026-09-20", whole)], since="2026-09-20", until="2026-09-20", search=search,
                               recorded_by_day={"2026-09-20": 4})
            two = screen.build([("2026-09-20", [])], since="2026-09-20", until="2026-09-20", search=search,
                               recorded_by_day={"2026-09-20": 4}, ready={"2026-09-20": kept}, prices=prices)
            self.assertEqual(one["days"], two["days"], search)
            self.assertEqual(one["count"], two["count"])


class TheWindowUsesIt(unittest.TestCase):
    def test_a_day_not_read_yet_is_taken_ready_and_a_day_read_is_kept_ready(self) -> None:
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn("kept_ready = self._ready_day(day, prices, shared) if not self._day_held(day) else None", server)
        self.assertIn("shared = self._ready_marks() if any(", server, "what every day rests on, named once a question")
        self.assertIn("self._keep_ready(day, kept, verdicts, said)", server)
        self.assertIn("prices = self._market_prices()", server[server.index("def drops_screen"):
                                                                server.index("def currency_values")])
        self.assertIn("ready=ready, prices=prices,", server)

    def test_the_files_live_beside_the_kept_verdicts(self) -> None:
        from compass.judged import folder_of

        self.assertEqual(folder_of("S") / "2026-09-20.ready", readyday.path_of("S", "2026-09-20"))
        state = temp_root()
        readyday.keep(state, "2026-09-20", "k", a_day(), {}, {})
        self.assertEqual(["2026-09-20.ready", "2026-09-20.ready.lines"],
                         sorted(path.name for path in folder_of(state).glob("*")))
        index = json.loads(readyday.path_of(state, "2026-09-20").read_text(encoding="utf-8"))
        self.assertEqual(["glob of ectoplasm", "mystic coin", "glob of ectoplasm"], index["names"])


if __name__ == "__main__":
    unittest.main()
