"""The lines of a ways list carry icons (block 12, section 5a; his list, item 62).

His answer on 20 September, asked whether the lines under a plan row carry
icons too: "they need to carry icons".  Block 11 put the shared icon on the row
and none on the lines under it.  Every way line now carries ``thing``: the first
thing it names that has a picture - the container it opens, the currency it
spends, the first thing it is made from (in the order its own words list them),
the coin for the trading post - and a line that names nothing keeps its place
empty so the lines stay in a column.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.projects import ways as _ways
from compass.projects.plan import PlanBuilder
from compass.server import way_thing

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


def _item(item_id: int, name: str, icon: str = "", rarity: str = "Fine") -> SimpleNamespace:
    return SimpleNamespace(id=item_id, name=name, icon=icon or f"{name}.png", rarity=rarity)


ITEMS = {i.id: i for i in (
    _item(1, "Heavy Crafting Bag"), _item(2, "Chest of the Obscure"), _item(3, "Gift of the World"),
    _item(4, "Attuned Mist Band (Infused)"), _item(5, "Vicious Fang"), _item(6, "Gift of Amnytas"),
    _item(7, "Nameless Thing", icon="-"),
)}
ITEMS[7].icon = ""                      # the game gives it no picture


def _builder() -> PlanBuilder:
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.graph = SimpleNamespace(reference=SimpleNamespace(
        items=ITEMS,
        currencies={1: "Coin", 61: "Research Note", 73: "Static Charge"},
        currency_icons={1: "coin.png", 61: "note.png", 73: "charge.png"}))
    builder._currency_ids = {}
    return builder


def _line(step: str = "Gift of Something", *, how: str = "", needs=()) -> SimpleNamespace:
    return SimpleNamespace(step=step, how=how, needs=list(needs))


def _plan(*lines) -> SimpleNamespace:
    return SimpleNamespace(lines=list(lines))


class APlanRowsWayNamesItsThingTests(unittest.TestCase):
    def thing(self, words: str, *, key: str = "plan", line=None, plan=None, **way) -> dict:
        line = line or _line()
        return _builder()._way_thing(line, _ways.Way(key=key, words=words, **way), plan or _plan(line))

    def test_the_trading_post_is_the_coin(self) -> None:
        said = self.thing("bought up the sell listings, lowest 1g 97s 05c each")
        self.assertEqual(("Coin", "coin.png", True), (said["name"], said["icon"], said["currency"]))

    def test_opening_names_the_container(self) -> None:
        said = self.thing("open 354x Heavy Crafting Bag: about 0.376 per opening")
        self.assertEqual(("Heavy Crafting Bag", 1), (said["name"], said["item_id"]))

    def test_a_chest_that_pays_it_is_the_container(self) -> None:
        said = self.thing("Light the 45 Starlight Lanterns still dark in Amnytas: finishing them pays the "
                          "Chest of the Obscure, and Gift of Amnytas is inside.")
        self.assertEqual("Chest of the Obscure", said["name"])

    def test_the_first_thing_it_is_made_from_in_the_order_the_words_say(self) -> None:
        # The rows beneath list the band first; the words list the gift first.
        band = SimpleNamespace(step="Attuned Mist Band (Infused)", icon="band.png", currency_id=None,
                               item_id=4, rarity="Ascended")
        line = _line("Conflux", needs=["Attuned Mist Band (Infused)", "Gift of the World"])
        said = self.thing("at a Mystic Forge: 1 Gift of the World + 1 Attuned Mist Band (Infused)",
                          line=line, plan=_plan(line, band))
        self.assertEqual("Gift of the World", said["name"])

    def test_a_first_ingredient_without_a_picture_gives_way_to_the_next(self) -> None:
        said = self.thing("any crafting station: 1 Nameless Thing + 100 Vicious Fang")
        self.assertEqual("Vicious Fang", said["name"])

    def test_the_currency_it_is_paid_in(self) -> None:
        said = self.thing("buy all 5 now from Astral Ward Protector, Wizard's Ascent, "
                          "with 1,250 of your 1,630 Static Charge")
        self.assertEqual(("Static Charge", 73, True, ""), (said["name"], said["currency_id"],
                                                            said["currency"], said["rarity"]))

    def test_the_rest_of_a_line_names_what_its_own_words_pay_with(self) -> None:
        line = _line("Hydrocatalytic Reagent",
                     how="buy 313 now from Abram, District Promenade, with 15,650 of your 15,679 Research Note; "
                         "obtaining the other 440: buy 44x from the vendor")
        said = self.thing("buy 44x from the vendor", line=line)
        self.assertEqual("Research Note", said["name"])

    def test_a_vendor_names_what_it_is_paid_in_or_the_coin(self) -> None:
        self.assertEqual("Research Note", self.thing("Abram, District Promenade", key="vendor:Abram",
                                                     currency="Research Note")["name"])
        self.assertEqual("Coin", self.thing("Miyani, Lion's Arch", key="vendor:Miyani", copper=2500)["name"])

    def test_a_line_that_names_nothing_with_a_picture_carries_nothing(self) -> None:
        self.assertEqual({}, self.thing("Ride up to each waypoint and point of interest"))
        self.assertEqual({}, self.thing("Miyani, Lion's Arch", key="vendor:Miyani"))


class AnOtherWaysRoadNamesItsThingTests(unittest.TestCase):
    """The Item screen's Other ways table, from the road's own legs."""

    def leg(self, name: str, kind: str = "item", **more) -> dict:
        return {"name": name, "kind": kind, "icon": f"{name}.png", "item_id": 9, "rarity": "Fine", **more}

    def test_opening_names_the_container(self) -> None:
        road = {"kind": "open", "children": [self.leg("Heavy Crafting Bag"), self.leg("Ancient Bone")]}
        self.assertEqual("Heavy Crafting Bag", way_thing(road)["name"])

    def test_what_comes_back_is_never_the_thing(self) -> None:
        road = {"kind": "salvage", "children": [self.leg("Bits", kind="recovered"), self.leg("Old Axe")]}
        self.assertEqual("Old Axe", way_thing(road)["name"])

    def test_a_vendor_names_the_currency_leg(self) -> None:
        road = {"kind": "vendor_buy", "children": [self.leg("Bag"), self.leg("Karma", kind="currency",
                                                                                currency=True, currency_id=2)]}
        said = way_thing(road)
        self.assertEqual(("Karma", True, 2), (said["name"], said["currency"], said["currency_id"]))

    def test_a_road_with_no_picture_gives_nothing(self) -> None:
        self.assertEqual({}, way_thing({"kind": "open", "children": [{"name": "Box", "icon": ""}]}))
        self.assertEqual({}, way_thing({"kind": "craft", "children": []}))


class ThePagesDrawItTests(unittest.TestCase):
    def test_the_plan_rows_ways_list_draws_the_shared_icon_or_keeps_the_place(self) -> None:
        said = (WEB / "projects.js").read_text(encoding="utf-8")
        self.assertIn("window.compassIcon.before(what, way.thing || {});", said)

    def test_the_other_ways_table_draws_the_shared_icon_or_keeps_the_place(self) -> None:
        said = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("window.compassIcon.html(r.thing || {}) || \"<span class='nopic' aria-hidden='true'></span>\"",
                      said)

    def test_an_empty_place_is_one_icon_wide(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".nopic{display:inline-block;vertical-align:middle;flex:0 0 26px;width:26px;height:26px", css)


if __name__ == "__main__":
    unittest.main()
