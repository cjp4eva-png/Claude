"""Block 43, section 1(f) (his 246; the block-42 check's Finding 7): the answers that cut their own lists.

find cut its kinds at 20 items, 8 currencies, 10 of each other list and 10 mastery levels; the item answer showed his 10
newest trades, 12 ways to get it and 12 recipes it goes into, about_item 3 ways and 10 drops, where_am_i the 10 newest
game sessions - with nothing saying a list was cut.  find answers every match now, through the shared page (which says
"Rows N to M of T" when a page leaves rows out); the summaries stay summaries, and the first row of each says how much
it holds: "the 10 newest of 4,012 trades", "3 of 12 ways", "the 10 newest of 68 game sessions".
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from types import SimpleNamespace

from compass.mcp import words
from compass.mcp.lookups import SUMMARY_TRADES, SUMMARY_USES, SUMMARY_WAYS
from compass.mcp.tools import NEWEST_SESSIONS
from compass.transactions import Transaction

from tests.compass_support import temp_root
from tests.test_phone_1_lookups import a_look, item

T0 = _dt.datetime(2026, 10, 1, 12, 0, tzinfo=_dt.timezone.utc)


def sections(said: dict, name: str) -> list[dict]:
    return [r for r in said["rows"] if r.get("section") == name]


class TheWordsTests(unittest.TestCase):
    def test_how_much_a_summary_holds(self) -> None:
        self.assertEqual("the 10 newest of 4,012 trades", words.shown_of(10, 4012, "trade", "trades", "newest"))
        self.assertEqual("3 of 12 ways", words.shown_of(3, 12, "way", "ways"))
        self.assertEqual("all 5 ways", words.shown_of(12, 5, "way", "ways"))
        self.assertEqual("the only trade", words.shown_of(10, 1, "trade", "trades", "newest"))


class FindAnswersEveryMatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.look = a_look(temp_root())
        reference = self.look.world.state.graph.reference
        for n in range(25):
            reference.items[800_000 + n] = item(800_000 + n, f"Mystic Made Item {n:02d}")
        for n in range(10):
            reference.currencies[900 + n] = f"Mystic Made Currency {n}"
        self.tools = {t.name: t for t in self.look.questions.tools()}

    def test_every_item_and_every_currency_that_matches(self) -> None:
        said = self.tools["find"].handler({"name": "Mystic Made"})
        kinds = [r["kind"] for r in said["rows"]]
        self.assertEqual((25, 10), (kinds.count("item"), kinds.count("currency")), "no cut at 20 items or 8 currencies")
        self.assertEqual({"from": 1, "to": 35, "of": 35}, said["rows_shown"])
        self.assertIn("35 things carry Mystic Made in their name", said["spoken"])

    def test_a_smaller_page_says_how_to_ask_for_the_rest(self) -> None:
        said = self.tools["find"].handler({"name": "Mystic Made", "rows": 20})
        self.assertEqual({"from": 1, "to": 20, "of": 35}, said["rows_shown"])
        self.assertIn("Rows 1 to 20 of 35; ask again with start=21 for the next.", said["spoken"])


class TheItemSummariesSayTheirCountsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.look = a_look(temp_root())
        state = self.look.world.state
        trades = [Transaction(kind="history_buy" if n % 3 else "history_sell", item_id=19721, quantity=1 + n,
                              unit_price=1_700 + n, at=T0 - _dt.timedelta(hours=n), source="api", key=str(n))
                  for n in range(15)]
        state.ledger.transactions = lambda item_id: list(trades) if item_id == 19721 else []
        ways = [SimpleNamespace(kind="buy", words=f"made way {n}", place="", chance=None) for n in range(15)]
        state.everywhere = lambda graph: SimpleNamespace(ways=lambda item_id, name: list(ways))
        state.graph.reference.recipes_by_ingredient = {
            19721: [SimpleNamespace(output_item_id=24, kind="craft") for _ in range(14)]}
        self.trades = trades

    def test_each_cut_list_says_how_much_it_holds_in_its_first_row(self) -> None:
        said = self.look.item("Glob of Ectoplasm")
        mine = sections(said, "your trades")
        self.assertEqual({"section": "your trades", "shown": "the 10 newest of 15 trades"}, mine[0])
        self.assertEqual(SUMMARY_TRADES, len(mine) - 1)
        self.assertEqual(self.trades[0].at.isoformat(), mine[1]["when"], "the newest first")
        ways = sections(said, "how to get it")
        self.assertEqual({"section": "how to get it", "shown": f"{SUMMARY_WAYS} of 15 ways"}, ways[0])
        self.assertEqual(SUMMARY_WAYS, len(ways) - 1)
        uses = sections(said, "used in")
        self.assertEqual({"section": "used in", "shown": f"{SUMMARY_USES} of 14 recipes"}, uses[0])
        self.assertEqual((15, 14), (said["ways"], said["used_in"]))

    def test_a_list_shown_whole_says_all(self) -> None:
        self.look.world.state.ledger.transactions = lambda item_id: list(self.trades[:4])
        said = self.look.item("Glob of Ectoplasm")
        self.assertEqual("all 4 trades", sections(said, "your trades")[0]["shown"])


class WhereAmIsSessionsSayTheirCountTests(unittest.TestCase):
    def test_the_newest_ten_of_every_session(self) -> None:
        root = temp_root()
        look = a_look(root)
        path = root / "state" / "positions" / "game-sessions.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps({"kind": "opened" if n % 2 else "closed", "machine": "CHINO-DESKTOP",
                                            "at": (T0 - _dt.timedelta(hours=n)).isoformat(), "character": "Babyrasta",
                                            "map_id": 1517}) + "\n" for n in range(13)), encoding="utf-8")
        rows = look.questions._sessions_rows()
        self.assertEqual({"section": "game session", "shown": "the 10 newest of 13 game sessions"}, rows[0])
        self.assertEqual(NEWEST_SESSIONS, len(rows) - 1)
        self.assertEqual(T0.isoformat(), rows[1]["at"], "the newest first")


if __name__ == "__main__":
    unittest.main()
