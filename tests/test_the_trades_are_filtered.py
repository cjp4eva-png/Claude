"""(block 42, section 5; THE list item 190, his 158) The filters, for the trades' totals and their rows alike.

The fact of 1 October: the trades look-up filtered by one item NAME, nothing else.  Now both tools take, optionally,
"item" (a name or an id), "items" (a list of ids), "type" (the game's item type, the API's words) and "rarity" (Junk to
Legendary); the filters combine (type Weapon with rarity Exotic is every exotic weapon); an unknown type or rarity is
refused with the list of the known ones; a name that matches several items asks which, the existing way.  The made
items here carry made types and rarities; the trades are made too.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.graph.model import Item
from compass.mcp import words
from compass.mcp.live import GameServers
from compass.mcp.lookups import RARITIES, LookUps
from compass.mcp.names import Names
from compass.mcp.tools import Questions

from tests.compass_support import temp_root
from tests.test_phone_1_live_layer import NOW, a_store, write_record
from tests.test_phone_1_lookups import reference_with
from tests.test_the_door_pages_every_answer import a_world

#: Made items: (id, name, type, rarity).
MADE = ((19721, "Glob of Ectoplasm", "Trophy", "Exotic"),
        (83008, "Piece of Rare Unidentified Gear", "Container", "Rare"),
        (900001, "Made Exotic Sword", "Weapon", "Exotic"),
        (900002, "Made Exotic Sword of Embers", "Weapon", "Exotic"),
        (900003, "Made Rare Sword", "Weapon", "Rare"),
        (900004, "Made Exotic Helm", "Armor", "Exotic"))


def filtered_trades() -> list[dict]:
    """Made finished buys of every made item, and a few sells, newest first: distinct each, inside 730 days."""
    rows = []
    for i in range(600):
        kind = "history_buy" if i < 540 else "history_sell"
        when = NOW - _dt.timedelta(hours=5 * i + 2)
        rows.append({"kind": kind, "id": 20_000 + i, "item_id": MADE[i % len(MADE)][0], "quantity": 1 + i % 40,
                     "price": 1_000 + 7 * i, "created": when.isoformat(), "purchased": when.isoformat()})
    return rows


class TheFilters(unittest.TestCase):
    def setUp(self) -> None:
        root = temp_root()
        archive = a_store(root)
        write_record(archive, "transactions", filtered_trades() +
                     [{"kind": "area", "area": a, "observed": True} for a in ("history_buy", "history_sell")],
                     at=NOW - _dt.timedelta(minutes=5), job="transactions")
        servers = GameServers(key=None, archive_directory=archive, mode="recorded", now=lambda: NOW)
        world = a_world(root)
        world.state.graph.reference.items.clear()
        world.state.graph.reference.items.update(
            {i: Item(id=i, name=n, type=t, rarity=r, level=80, vendor_value=0, flags=frozenset())
             for i, n, t, r in MADE})
        questions = Questions(world, servers=servers)
        questions._look = LookUps(world, servers, names=Names(reference_with(root)), questions=questions)
        tools = {t.name: t for t in questions.tools()}
        self.totals, self.trades = tools["trades_totals"], tools["trades"]
        self.buys = [t for t in filtered_trades() if t["kind"] == "history_buy"]

    def bought(self, ids: set[int]) -> list[dict]:
        return [t for t in self.buys if t["item_id"] in ids]

    def test_type_and_rarity_combine_every_exotic_weapon(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "type": "Weapon", "rarity": "Exotic"})
        self.assertEqual({900001, 900002}, {l["item_id"] for l in said["rows"]}, "the two exotic weapons, nothing else")
        mine = self.bought({900001, 900002})
        total = said["totals"]["bought"]
        self.assertEqual((len(mine), 2, sum(t["quantity"] for t in mine), sum(t["quantity"] * t["price"] for t in mine)),
                         (total["trades"], total["items"], total["quantity"], total["coins"]))
        self.assertEqual("exotic weapons", said["filter"])
        self.assertIn(f"you bought {total['quantity']:,} of 2 different items (exotic weapons) for "
                      f"{words.gold(total['coins'])} in all", said["spoken"])
        rows = self.trades.handler({"side": "bought", "days": 730, "type": "Weapon", "rarity": "Exotic"})
        self.assertEqual({900001, 900002}, {r["item_id"] for r in rows["rows"]})
        self.assertEqual({"from": 1, "to": len(mine), "of": len(mine)}, rows["rows_shown"])
        self.assertIn(f"you bought {total['quantity']:,} of 2 different items (exotic weapons) for "
                      f"{words.gold(total['coins'])} in all", rows["spoken"], "the rows' summary is the totals' grand total")

    def test_the_words_may_be_any_case(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "type": "weapon", "rarity": "EXOTIC"})
        self.assertEqual({900001, 900002}, {l["item_id"] for l in said["rows"]})

    def test_one_filter_alone(self) -> None:
        weapons = self.totals.handler({"side": "bought", "days": 730, "type": "Weapon"})
        self.assertEqual({900001, 900002, 900003}, {l["item_id"] for l in weapons["rows"]})
        self.assertEqual("weapons", weapons["filter"])
        exotic = self.totals.handler({"side": "bought", "days": 730, "rarity": "Exotic"})
        self.assertEqual({19721, 900001, 900002, 900004}, {l["item_id"] for l in exotic["rows"]})
        self.assertEqual("exotic items", exotic["filter"])

    def test_a_list_of_ids_gives_their_lines(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "items": [19721, 83008]})
        self.assertEqual(2, len(said["rows"]))
        for line in said["rows"]:
            mine = self.bought({line["item_id"]})
            self.assertEqual((len(mine), sum(t["quantity"] for t in mine), sum(t["quantity"] * t["price"] for t in mine)),
                             (line["trades"], line["quantity"], line["coins"]), line["item"])
        self.assertEqual("2 listed items", said["filter"])
        rows = self.trades.handler({"side": "bought", "days": 730, "items": [19721, 83008]})
        self.assertEqual({19721, 83008}, {r["item_id"] for r in rows["rows"]})

    def test_one_item_by_name_or_by_id_says_its_name(self) -> None:
        by_name = self.trades.handler({"side": "bought", "days": 730, "item": "Glob of Ectoplasm"})
        by_id = self.trades.handler({"side": "bought", "days": 730, "item": 19721})
        units = sum(t["quantity"] for t in self.bought({19721}))
        self.assertIn(f"you bought {units:,} Glob of Ectoplasm for", by_name["spoken"])
        self.assertEqual(by_name["rows"], by_id["rows"])
        self.assertEqual({19721}, {r["item_id"] for r in by_id["rows"]})
        totals = self.totals.handler({"side": "bought", "days": 730, "item": "19721"})
        self.assertEqual([19721], [l["item_id"] for l in totals["rows"]])

    def test_the_filters_and_the_list_combine(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "items": [19721, 900001, 900003], "rarity": "Exotic"})
        self.assertEqual({19721, 900001}, {l["item_id"] for l in said["rows"]})

    def test_an_unknown_rarity_is_refused_with_the_known_ones(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "rarity": "Purple"})
        self.assertEqual([], said["rows"])
        self.assertEqual(list(RARITIES), said["known_rarities"])
        self.assertIn("There is no rarity called Purple", said["spoken"])
        self.assertEqual("There is no rarity called Purple. The game's rarities are Junk, Basic, Fine and 5 more. "
                         "All of them are in known_rarities.", said["spoken"])
        self.assertNotIn("totals", said, "a refusal, never a total of nothing")
        rows = self.trades.handler({"side": "bought", "days": 730, "rarity": "Purple"})
        self.assertEqual(said["spoken"], rows["spoken"])

    def test_an_unknown_type_is_refused_with_the_known_ones(self) -> None:
        said = self.trades.handler({"side": "bought", "days": 730, "type": "Sword"})
        self.assertEqual([], said["rows"])
        self.assertEqual(["Armor", "Container", "Trophy", "Weapon"], said["known_types"], "the types the items carry")
        self.assertIn("There is no item type called Sword", said["spoken"])
        self.assertEqual("There is no item type called Sword. The game's item types are Armor, Container, Trophy and 1 "
                         "more. All of them are in known_types.", said["spoken"])

    def test_a_name_that_matches_several_asks_which(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "item": "Sword"})
        self.assertEqual(3, said["choices"])
        self.assertIn("3 items match Sword", said["spoken"])
        self.assertIn("Ask again with the full name", said["spoken"])
        self.assertEqual({900001, 900002, 900003}, {r["item_id"] for r in said["rows"]})
        self.assertNotIn("totals", said)

    def test_a_filter_with_no_trades_says_so_plainly(self) -> None:
        said = self.totals.handler({"side": "sold", "days": 730, "type": "Weapon", "rarity": "Rare"})
        sold = [t for t in filtered_trades() if t["kind"] == "history_sell" and t["item_id"] == 900003]
        self.assertEqual(bool(sold), bool(said["rows"]))
        none = self.totals.handler({"side": "sold", "from": "2020-01-01", "to": "2020-01-31", "type": "Weapon"})
        self.assertTrue(none["spoken"].startswith("No trades sold of weapons from 1 January 2020 to 31 January 2020"),
                        none["spoken"])
        rows = self.trades.handler({"side": "bought", "from": "2020-01-01", "to": "2020-01-31", "rarity": "Exotic"})
        self.assertTrue(rows["spoken"].startswith("No trades of exotic items from 1 January 2020 to 31 January 2020"),
                        rows["spoken"])

    def test_both_tools_take_the_four_filters(self) -> None:
        for tool in (self.totals, self.trades):
            props = tool.input_schema["properties"]
            for name in ("item", "items", "type", "rarity"):
                self.assertIn(name, props, f"{tool.name} lacks {name}")
            self.assertEqual("integer", props["items"]["items"]["type"])
            self.assertIn("Weapon", props["type"]["description"])
            self.assertIn("Legendary", props["rarity"]["description"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
