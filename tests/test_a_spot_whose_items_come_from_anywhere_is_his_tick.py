"""A spot whose items come from anywhere is his own tick (block 57, section 4; his 425; the block-56 report's Finding 4
and its check's Finding 13).

At 8ea4030 "the loot landed today" meant any of the spot's items rose between the day's first and last read: for Large
Chest of Vigilance (15 items: Cotton Scrap, Iron Ingot, Sapphire Crystal, three kinds of unidentified gear among them)
10 of the 15 rose on 9 Oct and 12 on 11 Oct, so the chip said "landed" on any day he played.  Now the bags answer for a
spot only by an item nothing else in the game's data gives - every way on record of getting it (``Everywhere.every_way``:
the wiki's item-keyed facts, gw2.app's item pages, the recipes, the vendors, the achievements, the trading post, Get
more's drop and salvage research) is the spot itself - and for every other spot the chip is his own tick
(BAGS_CANNOT_SAY, "☐ I did this today", pressable).
"""

from __future__ import annotations

import datetime as _dt
import threading
import unittest
from types import SimpleNamespace

from compass.command import Mine
from compass.everywhere import Everywhere, Way
from compass.projects import ProjectStore
from compass.screens import command
from compass.sources import wiki_spots

from tests.compass_support import temp_root
from tests.every_pc_support import a_snapshot

UTC = _dt.timezone.utc
RESET = _dt.datetime(2026, 10, 12, 0, 0, tzinfo=UTC)
SCRAP, SHARD, LEAF, ORE = 19741, 88045, 91715, 19701

CHEST = wiki_spots.Spot(what="Large Chest of Vigilance", page="Large Chest of Vigilance", map_name="Bjora Marches",
                        also_called=["Large Chest of Essence"],
                        gives=[{"item": "Cotton Scrap", "item_id": SCRAP, "how": "gathered"},
                               {"item": "Eternal Ice Shard", "item_id": SHARD, "how": "gathered"}])
CILANTRO = wiki_spots.Spot(what="Varietal Cilantro", page="Varietal Cilantro", also_called=["Varietal Cilantro Seed"],
                           gives=[{"item": "Cultivated Cilantro Leaf", "item_id": LEAF, "how": "gathered"},
                                  {"item": "Orichalcum Ore", "item_id": ORE, "how": "gathered"}])
SPOTS = {CHEST.what: CHEST, CILANTRO.what: CILANTRO}


def a_way(place: str, source: str = "the wiki's facts") -> Way:
    return Way(kind="earn", words=f"gather it from {place}", source=source, place=place)


#: Every way on record, by item: each item of the chest comes from elsewhere too; the leaf only from its own node.
WAYS = {SCRAP: [a_way("Large Chest of Vigilance#gather1"), a_way("Bag of Booty", "the drop research")],
        SHARD: [a_way("Large Chest of Vigilance"), Way(kind="earn", words="a reward of X", source="gw2.app's page")],
        LEAF: [a_way("Varietal Cilantro#gather1")],
        ORE: [a_way("Varietal Cilantro"), a_way("Rich Orichalcum Vein")]}


def ways_of(item_id: int, name: str) -> list[Way]:
    return WAYS.get(item_id, [])


class OwnItemsTests(unittest.TestCase):
    def test_a_spot_whose_every_item_comes_from_elsewhere_has_none(self) -> None:
        self.assertEqual((), command.own_items(CHEST, ways_of))

    def test_an_item_whose_only_way_is_the_spot_is_its_own(self) -> None:
        self.assertEqual((LEAF,), command.own_items(CILANTRO, ways_of))

    def test_the_spot_is_its_page_its_name_or_fast_farmings_name(self) -> None:
        self.assertTrue(command.is_the_spot("Large Chest of Vigilance#gather1", CHEST))
        self.assertTrue(command.is_the_spot("large chest of essence", CHEST))
        self.assertFalse(command.is_the_spot("Large Chest of Resilience", CHEST))
        self.assertFalse(command.is_the_spot("", CHEST))

    def test_by_spot(self) -> None:
        self.assertEqual({CHEST.what: (), CILANTRO.what: (LEAF,)}, command.own_items_by_spot(SPOTS, ways_of))


class TheChipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive"
        self.mine = Mine(path=Mine.file(self.root / "state"))
        for spot in SPOTS.values():
            self.mine.add(spot.what, kind=command.PARKING_KIND, cadence="daily")

    def read(self, at: _dt.datetime, name: str, **held: int) -> None:
        a_snapshot(self.archive / "market" / "holdings", at,
                   [{"item_id": i, "count": n, "location": "bank"} for i, n in held.items()], name=name)

    def chips(self, now: _dt.datetime) -> dict:
        own = command.own_items_by_spot(SPOTS, ways_of)
        built = command.build(ProjectStore([]), {}, mine=self.mine, spots=SPOTS, archive=self.archive, now=now, own=own)
        return {row["name"]: row for row in built["checklist"]["yours"]}

    def test_the_chests_items_rose_its_chip_is_his_own_tick(self) -> None:
        self.read(RESET + _dt.timedelta(minutes=10), "first", **{str(SCRAP): 1, str(SHARD): 1})
        self.read(RESET + _dt.timedelta(hours=2), "later", **{str(SCRAP): 9, str(SHARD): 4})
        row = self.chips(RESET + _dt.timedelta(hours=3))[CHEST.what]
        self.assertEqual(command.BAGS_CANNOT_SAY, row["state"])
        self.assertEqual({"state": command.YOUR_TICKED, "ticked": True}, row["pressed"], "pressable: his own tick")
        self.assertNotIn("by_the_bags", row)

    def test_a_spot_with_an_item_of_its_own_keeps_the_bags_chip(self) -> None:
        self.read(RESET + _dt.timedelta(minutes=10), "first", **{str(LEAF): 1, str(ORE): 1})
        self.read(RESET + _dt.timedelta(hours=2), "later", **{str(LEAF): 1, str(ORE): 5})
        row = self.chips(RESET + _dt.timedelta(hours=3))[CILANTRO.what]
        self.assertEqual(command.LOOT_NOT_YET, row["state"], "the ore rose, but the ore comes from anywhere")
        self.read(RESET + _dt.timedelta(hours=4), "leaf", **{str(LEAF): 3, str(ORE): 5})
        row = self.chips(RESET + _dt.timedelta(hours=5))[CILANTRO.what]
        self.assertEqual(command.LOOT_LANDED, row["state"])
        self.assertTrue(row["by_the_bags"])

    def test_without_own_every_item_is_asked_as_before(self) -> None:
        self.read(RESET + _dt.timedelta(minutes=10), "first", **{str(SCRAP): 1})
        self.read(RESET + _dt.timedelta(hours=2), "later", **{str(SCRAP): 2})
        now = RESET + _dt.timedelta(hours=3)
        self.assertTrue(command.landed_by_spot(self.mine, SPOTS, self.archive, now)[CHEST.what],
                        "no sources given: every item, the old answer")
        said = command.landed_by_spot(self.mine, SPOTS, self.archive, now, own={CHEST.what: (), CILANTRO.what: ()})
        self.assertIsNone(said.get(CHEST.what), "no item of its own: not asked, cannot say")


class EveryWayTests(unittest.TestCase):
    def a_graph(self, *, tradable: bool) -> SimpleNamespace:
        items = {LEAF: SimpleNamespace(id=LEAF, name="Cultivated Cilantro Leaf"),
                 500: SimpleNamespace(id=500, name="Bag of Herbs"), 600: SimpleNamespace(id=600, name="Old Herb")}
        drops = SimpleNamespace(containers_for=lambda i: [(SimpleNamespace(container_id=500, source="GW2 Wiki: x"), 1.0),
                                                          (SimpleNamespace(container_id=LEAF, source="self"), 1.0)])
        salvage = SimpleNamespace(sources_for=lambda i: [(600, SimpleNamespace(source="s"), 1.0), (LEAF, None, 1.0)])
        return SimpleNamespace(reference=SimpleNamespace(items=items), drops=drops, salvage=salvage,
                               tradable=lambda item: (tradable, ""))

    def every(self, graph: SimpleNamespace) -> list[Way]:
        look = Everywhere(reference_dir=temp_root() / "reference", graph=graph)
        look.ways = lambda **kw: (a_way("Varietal Cilantro"),)
        return list(look.every_way(item_id=LEAF, name="Cultivated Cilantro Leaf"))

    def test_the_trading_post_the_drop_research_and_the_salvage_research_are_ways_too(self) -> None:
        said = self.every(self.a_graph(tradable=True))
        self.assertEqual(["the wiki's facts", "the trading post", "the drop research", "the salvage research"],
                         [w.source for w in said])
        self.assertEqual(["Varietal Cilantro", "", "Bag of Herbs", "Old Herb"], [w.place for w in said],
                         "never the item itself as its own container or salvage")

    def test_a_bound_item_has_no_trading_post_way(self) -> None:
        self.assertNotIn("the trading post", [w.source for w in self.every(self.a_graph(tradable=False))])


class TheWindowKeepsItTests(unittest.TestCase):
    """``AppState.spots_own``: once per one lookup, and none answered for by the bags when it cannot be worked out."""

    def a_state(self, everywhere: object) -> SimpleNamespace:
        state = SimpleNamespace(lock=threading.Lock(), log=SimpleNamespace(warning=lambda *a: None),
                                snapshot=lambda: (SimpleNamespace(), None), spots=lambda: SPOTS)
        state.everywhere = lambda graph=None: everywhere
        return state

    def test_measured_once_per_one_lookup(self) -> None:
        from compass.server import AppState

        asked = []

        class Look:
            def every_way(self, *, item_id, name):  # noqa: ANN001, ANN201
                asked.append(item_id)
                return ways_of(item_id, name)

        look = Look()
        state = self.a_state(look)
        self.assertEqual({CHEST.what: (), CILANTRO.what: (LEAF,)}, AppState.spots_own(state))
        first = len(asked)
        AppState.spots_own(state)
        self.assertEqual(first, len(asked), "kept")
        state.everywhere = lambda graph=None: Look()
        AppState.spots_own(state)
        self.assertEqual(2 * first, len(asked), "a new one lookup: measured again")

    def test_an_error_is_no_spot_answered_by_the_bags(self) -> None:
        from compass.server import AppState

        class Broken:
            def every_way(self, **kw):  # noqa: ANN003, ANN201
                raise RuntimeError("no")

        self.assertEqual({}, AppState.spots_own(self.a_state(Broken())))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
