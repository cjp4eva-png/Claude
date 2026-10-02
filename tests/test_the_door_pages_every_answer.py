"""(block 42, section 3; THE list item 190, his 156 and 159) Paging in the one shared place, for every phone tool.

The facts of 1 October: compass/mcp/lookups.py cut every look-up's answer at MOST_ROWS = 300 ("rows_not_shown": a
number Claude could not ask past) - 28,345 of his 28,645 buys over 730 days left out - and protocol.fitted cut again
to 60,000 characters a copy.  His rule: "a correct question with full answer not some half assed wrong answer".  Now
every tool takes "start" and "rows", every answer carries "rows_shown" {from, to, of} counted over every row, and an
answer that leaves rows out says so in its spoken part; the page size is the setting door.rows_per_answer (500,
measured: tools/measure_rows_per_answer.py); the trades' rows are lean (the item's name once per page, the side once,
"from": "servers" only where the servers listed it); fitted stays the last guard and says its cut the same way.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from types import SimpleNamespace

from compass.mcp import lookups, paging, words
from compass.mcp.live import GameServers
from compass.mcp.lookups import LookUps
from compass.mcp.names import Names
from compass.mcp.protocol import MOST_ANSWER_CHARACTERS, fitted
from compass.mcp.tools import Questions
from compass.transactions import Transaction
from gw2api.settings import DEFAULT_ROWS_PER_ANSWER, SettingsError, load_settings

from tests.compass_support import paths_inside, temp_root
from tests.test_phone_1_live_layer import NOW, a_store, write_record
from tests.test_phone_1_lookups import FakeState, item, reference_with


def made_rows(n: int) -> list[dict]:
    return [{"section": "made", "n": i + 1} for i in range(n)]


def an_answer(n: int, spoken: str = "One sentence.") -> dict:
    return {"spoken": spoken, "rows": made_rows(n), "read": {}}


class ThePage(unittest.TestCase):
    def test_the_first_page_says_how_to_ask_for_the_next(self) -> None:
        said = paging.paged(an_answer(1234), 1, 500)
        self.assertEqual({"from": 1, "to": 500, "of": 1234}, said["rows_shown"])
        self.assertEqual(list(range(1, 501)), [r["n"] for r in said["rows"]])
        self.assertIn("Rows 1 to 500 of 1,234; ask again with start=501 for the next.", said["spoken"])
        self.assertEqual([], words.problems(said["spoken"]))

    def test_the_next_page_and_the_last(self) -> None:
        second = paging.paged(an_answer(1234), 501, 500)
        self.assertEqual({"from": 501, "to": 1000, "of": 1234}, second["rows_shown"])
        self.assertIn("Rows 501 to 1,000 of 1,234; ask again with start=1001 for the next.", second["spoken"])
        last = paging.paged(an_answer(1234), 1001, 500)
        self.assertEqual({"from": 1001, "to": 1234, "of": 1234}, last["rows_shown"])
        self.assertEqual("One sentence.", last["spoken"], "nothing left out: nothing to say")

    def test_a_page_asked_past_the_end(self) -> None:
        said = paging.paged(an_answer(1234), 2000, 500)
        self.assertEqual({"from": 2000, "to": 1999, "of": 1234}, said["rows_shown"])
        self.assertEqual([], said["rows"])
        self.assertIn("There are 1,234 rows, so start=2000 is past the last of them.", said["spoken"])

    def test_an_answer_with_no_rows_says_so_in_its_numbers(self) -> None:
        said = paging.paged(an_answer(0), 1, 500)
        self.assertEqual({"from": 1, "to": 0, "of": 0}, said["rows_shown"])
        self.assertEqual("One sentence.", said["spoken"])

    def test_six_sentences_still_six_with_the_page_s_and_the_last_kept(self) -> None:
        spoken = "One. Two. Three. Four. Five. From Compass's record."
        said = paging.paged(an_answer(900, spoken), 1, 500)
        sentences = words.sentences(said["spoken"])
        self.assertEqual(6, len(sentences))
        self.assertEqual("From Compass's record.", sentences[-1], "where it came from stays last")
        self.assertIn("Rows 1 to 500 of 900; ask again with start=501 for the next.", sentences)
        self.assertEqual(1, said["sentences_left_out"])

    def test_wrong_arguments_are_the_askers_to_fix(self) -> None:
        for wrong in ({"start": 0}, {"start": -3}, {"start": "x"}, {"start": 2.5}, {"start": True}, {"rows": 0}):
            with self.assertRaises(ValueError, msg=wrong):
                paging.page_of(wrong, 500)
        self.assertEqual((1, 500), paging.page_of({}, 500))
        self.assertEqual((7, 500), paging.page_of({"start": 7, "rows": 900}, 500), "never more than the page")
        self.assertEqual((3, 50), paging.page_of({"start": "3", "rows": 50}, 500))

    def test_the_last_guard_says_its_cut_the_same_way(self) -> None:
        big = {"spoken": "Many rows.", "rows": [{"n": i, "text": "x" * 300} for i in range(400)], "read": {}}
        said = fitted(paging.paged(big, 1, 400))
        self.assertLessEqual(len(json.dumps(said, ensure_ascii=False, default=str)), MOST_ANSWER_CHARACTERS)
        shown = said["rows_shown"]
        self.assertEqual((1, len(said["rows"]), 400), (shown["from"], shown["to"], shown["of"]))
        self.assertEqual(400 - len(said["rows"]), said["rows_left_out"])
        self.assertIn(f"Rows 1 to {shown['to']} of 400; ask again with start={shown['to'] + 1} for the next.",
                      said["spoken"])

    def test_the_names_of_a_page_s_items_once(self) -> None:
        answer = {"spoken": "x.", "rows": [{"item_id": i % 7} for i in range(100)], "read": {},
                  paging.NAMES: {i: f"item {i}" for i in range(50)}}
        said = paging.paged(answer, 1, 5)
        self.assertEqual({"0": "item 0", "1": "item 1", "2": "item 2", "3": "item 3", "4": "item 4"}, said["items"])
        self.assertNotIn(paging.NAMES, said)


def a_world(root, settings=None):  # noqa: ANN001, ANN201
    return SimpleNamespace(state=FakeState(), his=settings or SimpleNamespace(reference=SimpleNamespace(directory="")),
                           loaded=True, error="", wait_ready=lambda seconds: True,
                           settings=SimpleNamespace(storage=SimpleNamespace(state_directory=str(root / "state"))))


class EveryToolTakesStartAndRows(unittest.TestCase):
    def test_every_tool_documents_both(self) -> None:
        tools = Questions(a_world(temp_root())).tools()
        # 18 tools when block 42 began; trades_totals (section 4) the nineteenth.
        self.assertEqual(19, len(tools))
        for tool in tools:
            props = tool.input_schema["properties"]
            self.assertEqual(("integer", 1), (props["start"]["type"], props["start"]["minimum"]), tool.name)
            self.assertEqual(("integer", DEFAULT_ROWS_PER_ANSWER), (props["rows"]["type"], props["rows"]["maximum"]),
                             tool.name)
            self.assertIn("start=M+1", props["start"]["description"], tool.name)

    def test_the_page_size_is_the_setting_read_from_the_file(self) -> None:
        root = temp_root()
        raw = paths_inside(root)
        raw.update({"api_key": None, "api_key_env": "COMPASS_TEST_NO_KEY", "features": [],
                    "door": {"rows_per_answer": 50}})
        path = root / "config.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        settings = load_settings(path)
        self.assertEqual(50, settings.door.rows_per_answer)
        tools = {t.name: t for t in Questions(a_world(root), health_settings=settings).tools()}
        self.assertEqual(50, tools["trades"].input_schema["properties"]["rows"]["maximum"])
        raw["door"] = {"rows_per_answer": 0}
        path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(SettingsError):
            load_settings(path)

    def test_the_old_cut_is_gone(self) -> None:
        self.assertFalse(hasattr(lookups, "MOST_ROWS"))
        said = lookups._answer(["Many."], made_rows(1200))
        self.assertEqual(1200, len(said["rows"]), "every row: the page is cut in the shared place")
        self.assertNotIn("rows_not_shown", said)


ITEMS = {19721: "Glob of Ectoplasm", 24: "Vial of Weak Blood", 83008: "Piece of Rare Unidentified Gear"}


def made_trades(n_buys: int, n_sells: int) -> list[dict]:
    """Made finished trades, newest first: distinct (item, price, quantity, time) each, inside 730 days."""
    rows = []
    for i in range(n_buys + n_sells):
        kind = "history_buy" if i < n_buys else "history_sell"
        when = NOW - _dt.timedelta(hours=3 * i + 1)
        rows.append({"kind": kind, "id": 10_000 + i, "item_id": (19721, 24, 83008)[i % 3], "quantity": 1 + i % 250,
                     "price": 100 + i, "created": when.isoformat(), "purchased": when.isoformat()})
    return rows


def a_trading_look(root, n_buys: int, n_sells: int) -> tuple[LookUps, Questions]:  # noqa: ANN001
    archive = a_store(root)
    write_record(archive, "transactions", made_trades(n_buys, n_sells) +
                 [{"kind": "area", "area": a, "observed": True} for a in ("history_buy", "history_sell")],
                 at=NOW - _dt.timedelta(minutes=5), job="transactions")
    servers = GameServers(key=None, archive_directory=archive, mode="recorded", now=lambda: NOW)
    world = a_world(root)
    world.state.graph.reference.items.update({i: item(i, n) for i, n in ITEMS.items()})
    questions = Questions(world, servers=servers)
    look = LookUps(world, servers, names=Names(reference_with(root)), questions=questions)
    questions._look = look
    return look, questions


class TheTradesWalk(unittest.TestCase):
    def setUp(self) -> None:
        self.look, questions = a_trading_look(temp_root(), 1234, 300)
        self.tool = {t.name: t for t in questions.tools()}["trades"]

    def test_walking_every_page_gives_every_trade_once(self) -> None:
        start, seen, pages = 1, [], 0
        while True:
            said = self.tool.handler({"side": "bought", "days": 730, "start": start})
            pages += 1
            shown = said["rows_shown"]
            self.assertEqual((start, 1234), (shown["from"], shown["of"]))
            seen += [(r["item_id"], r["each"], r["quantity"], r["when"]) for r in said["rows"]]
            if shown["to"] >= shown["of"]:
                break
            self.assertIn(f"ask again with start={shown['to'] + 1} for the next", said["spoken"])
            start = shown["to"] + 1
        self.assertEqual(3, pages, "1,234 rows at 500 a page")
        self.assertEqual(1234, len(seen))
        self.assertEqual(1234, len(set(seen)), "no duplicate")
        whole = {(t["item_id"], t["price"], t["quantity"], _dt.datetime.fromisoformat(t["purchased"])
                  .strftime("%Y-%m-%dT%H:%M:%SZ")) for t in made_trades(1234, 300) if t["kind"] == "history_buy"}
        self.assertEqual(whole, set(seen), "no gap")

    def test_the_summary_is_over_every_trade_never_the_page(self) -> None:
        said = self.tool.handler({"side": "bought", "days": 730, "rows": 10})
        units = sum(t["quantity"] for t in made_trades(1234, 300) if t["kind"] == "history_buy")
        self.assertIn(f"you bought {units:,} of 3 different items", said["spoken"])
        self.assertEqual(10, len(said["rows"]))
        self.assertEqual(1234, said["trades"])

    def test_the_rows_are_lean(self) -> None:
        said = self.tool.handler({"side": "bought", "days": 730})
        row = said["rows"][0]
        self.assertEqual({"item_id", "quantity", "each", "when"}, set(row), "no name, no side, no note on a row")
        self.assertRegex(row["when"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual("bought", said["side"])
        self.assertEqual({"19721": "Glob of Ectoplasm", "24": "Vial of Weak Blood",
                          "83008": "Piece of Rare Unidentified Gear"}, said["items"])
        self.assertIn("every other row is Compass's own record", said["rows_from"])
        both = self.tool.handler({"side": "both", "days": 730})
        self.assertEqual(1534, both["rows_shown"]["of"])
        self.assertIn(both["rows"][0]["section"], ("bought", "sold"))

    def test_a_trade_the_servers_listed_says_so_and_is_never_counted_twice(self) -> None:
        state = FakeState()
        state.graph.reference.items.update({i: item(i, n) for i, n in ITEMS.items()})
        old = [Transaction("history_buy", 24, 5, 300, NOW - _dt.timedelta(days=200), "api", key="9001"),
               Transaction("history_buy", 24, 2, 310, NOW - _dt.timedelta(days=1), "api", key="9002")]
        state.ledger.history = {24: old}
        page = [{"id": 9002, "item_id": 24, "price": 310, "quantity": 2,
                 "created": (NOW - _dt.timedelta(days=1)).isoformat(),
                 "purchased": (NOW - _dt.timedelta(days=1)).isoformat()}]
        servers = SimpleNamespace(read=lambda address, params=None: SimpleNamespace(
            value=page if address.endswith("buys") else [], source="servers", stamp=lambda: {},
            words="from the game's servers just now", why_not_live="", age_minutes=0, template=address))
        world = SimpleNamespace(state=state, his=None, loaded=True, error="", wait_ready=lambda s: True)
        look = LookUps(world, servers, names=Names(""), questions=SimpleNamespace(_not_loaded=lambda: None))
        rows, _ = look._trades_of(("bought",), NOW - _dt.timedelta(days=730), None)
        self.assertEqual([("servers", 2), (None, 5)], [(r.get("from"), r["quantity"]) for r in rows],
                         "the servers' trade once, marked; the record's older one unmarked")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
