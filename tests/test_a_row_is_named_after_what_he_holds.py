"""(Block 11, section 3) The row is the thing he ends up holding.

His two rulings of 20 September, on the picture of his Obsidian Light Pants
plan:

    "you dont have to list every lantern, just tell me i need to light 'x'
    lanterns in map, making each lantern its own step is overkill"

    "the objective for those 'light the lanterns' steps is not to light the
    lanterns, its getting the gifts, and the 'light the lanterns' should be
    under the 'how, who, where' along with the current explanation."

Four rules came out of that, and there is a test here for each:

a. a row is named after what he ends up holding, and what he does for it is the
   how;
b. a collection whose parts are the same action repeated on one map is ONE row
   with a count;
c. a requirement whose own reward is, or contains, the thing wanted is a WAY to
   that thing, and it beats buying the thing after meeting the requirement;
d. "repeated" of 1 or more on a repeatable collection means the requirement is
   met even while "done" is false - and a requirement is named by what it is.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.account import AccountState, AchievementProgress, AreaStatus, Holding
from compass.everywhere import Everywhere
from compass.graph import Graph
from compass.graph.model import Item, Step
from compass.projects import BLOCKED, DONE, Line, Plan, PlanBuilder, Project, READY, WAITING

from tests.compass_support import temp_root
from tests.test_compass_asks_every_source import A_FLOOR, a_page
from tests.test_projects_plan import build_world

#: The collection, as ArenaNet's own record holds it: what it pays, what its
#: parts are, and the sentence it describes itself with.
LANTERNS = {
    "id": 7053,
    "name": "Illuminating Amnytas",
    "requirement": ("Transfer power to  lanterns at points of interest in Amnytas. These "
                    "lanterns will only appear after 100% map exploration"),
    "flags": ["IgnoreNearlyComplete", "Repeatable", "Permanent"],
    "rewards": [{"type": "Item", "id": 100159, "count": 1}],
    "bits": [{"type": "Text", "text": "Akeem's Tower"}],
    "tiers": [{"count": 1, "points": 2}],
}


def an_account(achievement_id: int, current: int, maximum: int, repeated: int = 0) -> AccountState:
    """His account, with the achievements read - a plan that has not read them
    says so rather than showing a zero, which is a different test."""
    account = AccountState(achievements={achievement_id: AchievementProgress(
        achievement_id=achievement_id, current=current, maximum=maximum, done=False,
        repeated=repeated)})
    account.areas["achievements"] = AreaStatus("achievements", True)
    return account


def a_floor(reference: Path) -> None:
    """ArenaNet's map data, one floor of it."""
    path = reference / "api-continents" / "continents.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(A_FLOOR) + "\n", encoding="utf-8")


class WhatACollectionHandsHimTests(unittest.TestCase):
    """Rule c, in the lookup: the reward, and what the reward contains."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.reference = self.root / "reference"
        self.look = Everywhere(reference_dir=self.reference)

    def test_a_collection_whose_reward_is_the_thing(self) -> None:
        record = dict(LANTERNS, rewards=[{"type": "Item", "id": 100798}])
        a_page(self.reference, 100798, {"item": {"id": 100798, "name": "Gift of Amnytas"}})
        self.assertEqual("", self.look.collection_pays(record, 100544),
                         "it pays something else, so it is not a way to this")

    def test_a_collection_whose_reward_contains_the_thing(self) -> None:
        # The gift's own page says what it comes out of, guaranteed.
        a_page(self.reference, 100798, {"acquisitionMethods": [{"containeritem": {
            "id": 5755, "container_id": 906, "output_item_id": 100798,
            "chance_kind": "Guaranteed",
            "container": {"id": 906, "name": "Chest of the Obscure", "item_id": 100159}}}]})
        self.assertEqual("Chest of the Obscure", self.look.collection_pays(LANTERNS, 100798))

    def test_a_chance_of_it_is_not_a_way_to_it(self) -> None:
        a_page(self.reference, 100798, {"acquisitionMethods": [{"containeritem": {
            "id": 5755, "container_id": 906, "output_item_id": 100798,
            "chance_kind": "Chance",
            "container": {"id": 906, "name": "Chest of the Obscure", "item_id": 100159}}}]})
        self.assertEqual([], self.look.contained_in(100798))
        self.assertEqual("", self.look.collection_pays(LANTERNS, 100798))

    def test_every_part_a_place_on_one_map(self) -> None:
        a_floor(self.reference)
        self.assertEqual(("Amnytas", 1), self.look.parts_are_places(LANTERNS))

    def test_a_collection_of_different_things_is_not_one_action(self) -> None:
        a_floor(self.reference)
        record = dict(LANTERNS, bits=[{"type": "Text", "text": "Akeem's Tower"},
                                      {"type": "Item", "id": 99, "text": "Meditation Logbook"}])
        self.assertIsNone(self.look.parts_are_places(record),
                          "a part that is not a place opens the collection up as before")


class TheRowIsTheThingHeHoldsTests(unittest.TestCase):
    """Rules a and c, on the row itself."""

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        self.account = an_account(7053, 10, 55)
        self.graph = Graph(ref, market, self.account)
        self.builder = PlanBuilder(graph=self.graph, achievements={7053: LANTERNS})
        # The map data, because a collection is only one row with a count when
        # every part of it is a place on the map (rule b).
        a_floor(Path(self.root) / "reference")
        self.builder._everywhere = Everywhere(reference_dir=Path(self.root) / "reference",
                                              graph=self.graph, achievements={7053: LANTERNS})
        self.paid = {"record": LANTERNS, "chest": "Chest of the Obscure",
                     "seller": "Gharr Leadclaw", "cost": "13 Pouch of Stardust"}

    def a_row(self) -> Line:
        line = Line(state=WAITING, kind="buy", step="Gift of Amnytas", need=1, have=0,
                    item_id=100798, how="Gharr Leadclaw, Outer Ring; requires Illuminating Amnytas",
                    needs=["Illuminating Amnytas"])
        self.assertTrue(self.builder._the_collection_is_the_way(line, self.paid),
                        "the lanterns are one action over and over, so they settle the row")
        return line

    def test_the_row_is_still_named_after_the_gift(self) -> None:
        line = self.a_row()
        self.assertEqual("Gift of Amnytas", line.step, "the step is what he ends up holding")
        self.assertEqual(1, line.need)
        self.assertEqual("earn", line.kind, "he goes and does it; he does not buy it")

    def test_what_he_does_is_the_how_and_it_counts_down(self) -> None:
        line = self.a_row()
        self.assertIn("Light the 45", line.how)
        self.assertIn("Amnytas", line.how)
        self.assertIn("Chest of the Obscure", line.how)
        self.assertEqual("45 lanterns to light · 10 of 55 are lit", line.get)
        self.assertEqual("seen by the API", line.marked)
        self.assertFalse(line.can_tick, "the API counts the lit ones; he never ticks this")

    def test_the_rest_of_the_explanation_is_behind_the_icon(self) -> None:
        line = self.a_row()
        self.assertIn("guaranteed", line.explain)
        self.assertIn("100 %", line.explain)
        self.assertIn("13 Pouch of Stardust", line.explain,
                      "the other way is still true and is still said")

    def test_the_collection_stops_being_a_step_of_its_own(self) -> None:
        line = self.a_row()
        self.assertNotIn("Illuminating Amnytas", line.needs,
                         "the collection is the way to the gift, not a thing waiting under it")
        self.assertEqual(READY, line.state)
        self.assertTrue(line.other_ways, "buying it is behind 'other ways'")

    def test_a_collection_the_game_has_not_unlocked_blocks_the_row(self) -> None:
        # A collection the game has not given him at all: flagged RequiresUnlock
        # and absent from his achievements, which the API lists once one is
        # started.  Section 4 loads what unlocks each of them.
        locked = dict(LANTERNS, id=7126, name="Illuminating Skywatch Archipelago",
                      flags=["RequiresUnlock"])
        line = Line(state=READY, kind="buy", step="Gift of Skywatch Archipelago", need=1, have=0,
                    item_id=100544, how="Gharr Leadclaw, Outer Ring")
        self.assertTrue(self.builder._the_collection_is_the_way(
            line, {"record": locked, "chest": "Chest of the Obscure", "seller": "", "cost": ""}))
        self.assertEqual(BLOCKED, line.state)
        self.assertIn("not unlocked yet", line.unblock)


class ACollectionOfThingsToGetStaysOnThePlanTests(unittest.TestCase):
    """Rule c, where rule b does not hold: Coalescence II went missing.

    Its parts are Meditation Logbooks and Transcendental Ink - things to go and
    get, not one action repeated on a map - so the collection is the plan's own
    work and stays on it with its parts; the row only stops being a purchase.
    """

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        self.graph = Graph(ref, market, an_account(7053, 10, 55))
        self.builder = PlanBuilder(graph=self.graph, achievements={7053: LANTERNS})
        # No map data: nothing of this collection is a place.
        self.builder._everywhere = Everywhere(reference_dir=Path(self.root) / "reference",
                                              graph=self.graph, achievements={7053: LANTERNS})

    def test_the_row_waits_for_the_collection_instead_of_buying(self) -> None:
        line = Line(state=READY, kind="buy", step="Gift of Amnytas", need=1, have=0,
                    item_id=100798, how="Gharr Leadclaw, Outer Ring; requires Illuminating Amnytas")
        self.builder.paid_by_collection[(100798, "Gift of Amnytas")] = {
            "record": LANTERNS, "chest": "Chest of the Obscure", "seller": "Gharr Leadclaw",
            "cost": "13 Pouch of Stardust"}
        self.assertFalse(self.builder._check_the_requirement(line),
                         "the collection is work of its own, so the row is not settled here")
        self.assertEqual("earn", line.kind, "he does not buy what finishing it hands him")
        self.assertIn("earned, not bought", line.get)
        self.assertIn("finishing it pays the Chest of the Obscure", line.how)
        self.assertIn("Illuminating Amnytas", line.needs, "it waits for the collection")
        self.assertIn(7053, self.builder.asked_for, "and the collection goes on the plan")


class OneRowWithACountTests(unittest.TestCase):
    """Rule b: fifty-five lanterns are one thing to do, with a count."""

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        self.account = an_account(7053, 10, 55)
        self.graph = Graph(ref, market, self.account)
        self.builder = PlanBuilder(graph=self.graph, achievements={7053: LANTERNS})
        a_floor(Path(self.root) / "reference")
        self.builder._everywhere = Everywhere(reference_dir=Path(self.root) / "reference",
                                              graph=self.graph, achievements={7053: LANTERNS})

    def test_the_collection_keeps_one_row_and_carries_the_count(self) -> None:
        heading = Line(state=READY, kind="collect", step="Illuminating Amnytas", need=55, have=10,
                       achievement_id=7053, how="the collection that rewards a vendor's offer")
        self.assertTrue(self.builder._one_action_over_and_over(heading, LANTERNS))
        self.assertIn("lanterns to light", heading.get)
        self.assertIn("Transfer power", heading.how, "ArenaNet's own words for what he does")
        self.assertFalse(heading.heading, "nothing is opened up beneath it")

    def test_a_collection_of_different_parts_is_still_opened_up(self) -> None:
        record = dict(LANTERNS, bits=[{"type": "Text", "text": "Nowhere At All"}])
        heading = Line(state=READY, kind="collect", step="Illuminating Amnytas", need=55, have=10,
                       achievement_id=7053)
        self.assertFalse(self.builder._one_action_over_and_over(heading, record))


class ARequirementIsNamedByWhatItIsTests(unittest.TestCase):
    """Rule d: a collection is not a mastery track, and once round counts."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, market = build_world(self.root)

    def test_a_collection_whose_name_holds_a_track_name_is_not_a_mastery(self) -> None:
        self.ref.mastery_names = [("inner nayos", 39, -1, "Inner Nayos mastery track")]
        self.assertIsNone(self.ref.find_mastery("Illuminating Inner Nayos"),
                          "the collection's name contains the track's; that is all it does")
        self.assertIsNone(self.ref.find_mastery(
            "Demonstrate your fishing skills to the village fishermen"))

    def test_the_track_itself_and_a_numbered_tier_still_match(self) -> None:
        self.ref.mastery_names = [("inner nayos", 39, -1, "Inner Nayos mastery track")]
        self.assertEqual((39, 0, "Inner Nayos mastery track"), self.ref.find_mastery("Inner Nayos"))
        self.assertEqual((39, 2, "Inner Nayos mastery track III"),
                         self.ref.find_mastery("Inner Nayos Mastery III"))

    def test_a_collection_finished_once_before_is_a_requirement_met(self) -> None:
        # His own account on 20 September: Illuminating Inner Nayos, 12 of 43
        # done, and "repeated": 1 - he has been round once already, so the
        # seller it opens is open to him.
        account = an_account(7809, 12, 43, repeated=1)
        record = dict(LANTERNS, id=7809, name="Illuminating Inner Nayos")
        builder = PlanBuilder(graph=Graph(self.ref, None, account), achievements={7809: record})
        line = Line(state=READY, kind="buy", step="Gift of Inner Nayos", need=1, have=0,
                    item_id=101595,
                    how="Gharr Leadclaw, Outer Ring; requires Illuminating Inner Nayos")
        self.assertFalse(builder._check_the_requirement(line))
        self.assertIn("you have finished it once", line.how)
        self.assertEqual(READY, line.state, "the game is not stopping him")

    def test_a_collection_he_has_never_finished_makes_the_row_wait(self) -> None:
        account = an_account(7053, 10, 55)
        builder = PlanBuilder(graph=Graph(self.ref, None, account), achievements={7053: LANTERNS})
        line = Line(state=READY, kind="buy", step="Gift of Amnytas", need=1, have=0,
                    item_id=100798,
                    how="Gharr Leadclaw, Outer Ring; requires Illuminating Amnytas")
        self.assertFalse(builder._check_the_requirement(line))
        self.assertEqual(WAITING, line.state)
        self.assertIn("10 of 55 done", line.how)


class AGiftHeAlreadyHoldsIsDoneTests(unittest.TestCase):
    """(Block 37, section 1; the overlay-1 check's Finding 1) A step he holds enough of is done, whatever road would
    have paid it.  "Earn Gift of Inner Nayos: light the 43 lanterns" sat on his Do next for a gift he held, on the days
    the currency rates made the seller's road the cheaper one: the collection rewrote the row as an earn before the
    rule that a held row is done was ever asked.  The collection's words are for a step he is short of."""

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        # Round the lanterns once already, as he has been round Inner Nayos's.
        self.account = an_account(7053, 0, 55, repeated=1)
        self.graph = Graph(ref, market, self.account)
        self.builder = PlanBuilder(graph=self.graph, achievements={7053: LANTERNS})
        a_floor(Path(self.root) / "reference")
        self.builder._everywhere = Everywhere(reference_dir=Path(self.root) / "reference",
                                              graph=self.graph, achievements={7053: LANTERNS})
        self.builder.paid_by_collection[(100798, "Gift of Amnytas")] = {
            "record": LANTERNS, "chest": "Chest of the Obscure", "seller": "Gharr Leadclaw",
            "cost": "13 Pouch of Stardust"}
        self.plan = Plan(project=Project(name="Obsidian Light Pants", item_id=1))

    def the_seller_s_road(self) -> Step:
        """The road the cost model priced on those days: the seller, who asks for the collection first."""
        return Step("vendor_buy", 100798, "Gift of Amnytas", 1, None, "confirmed",
                    note="requires Illuminating Amnytas", where="Gharr Leadclaw, Outer Ring")

    def test_a_gift_he_holds_is_done_on_the_seller_s_road(self) -> None:
        self.account.holdings[100798] = Holding(total=1, by_location={"bank": 1})
        line = self.builder._line(self.the_seller_s_road(), self.plan)
        self.assertEqual(DONE, line.state, "he holds the gift: the row is done")
        self.assertEqual("have", line.kind)
        self.assertEqual("nothing", line.get)
        self.assertEqual("done", line.marked)
        self.assertNotIn("Light the", line.how, "the lanterns are for a gift he is short of")
        self.assertEqual("", line.explain)

    def test_a_gift_he_is_short_of_still_takes_the_lanterns(self) -> None:
        line = self.builder._line(self.the_seller_s_road(), self.plan)
        self.assertEqual(READY, line.state)
        self.assertEqual("earn", line.kind)
        self.assertEqual("55 lanterns to light · 0 of 55 are lit", line.get)
        self.assertIn("Light the 55", line.how)


class AHeldRowReadsTheHeldWordsOnEveryRoadTests(unittest.TestCase):
    """(Block 39, section 1; his 113 on the block-37 check, its Finding 1) A row he holds enough of reads the same
    words whatever road priced it.  On the days his currency rates made the seller's road the cheaper one, his done
    Gift of Inner Nayos read "Gharr Leadclaw/Weekly, Map Currency & Essence, Outer Ring; in The Wizard's Tower (exact
    spot not on record); requires Illuminating Inner Nayos" - the seller's words, not where he goes - and on the
    other days the owned road's "you already hold them, reserved to this project; costs nothing in gold (cannot be
    sold, so nothing is given up)".  Now both roads read the owned road's own words."""

    HELD = ("you already hold them, reserved to this project; "
            "costs nothing in gold (cannot be sold, so nothing is given up)")

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        # The gift as the game files his: account bound and no vendor value, so it cannot be sold.
        ref.items[100798] = Item(id=100798, name="Gift of Amnytas", type="CraftingMaterial", rarity="Exotic",
                                 level=0, vendor_value=0,
                                 flags=frozenset({"AccountBound", "NoSalvage", "AccountBindOnUse"}))
        ref.currencies[61] = "Research Note"
        self.account = an_account(7053, 0, 55, repeated=1)
        for area in ("materials", "bank", "shared", "characters", "wallet"):
            self.account.areas[area] = AreaStatus(area, True)
        self.account.holdings[100798] = Holding(total=1, by_location={"bank": 1})
        self.account.wallet[61] = 5000
        self.graph = Graph(ref, market, self.account)
        self.builder = PlanBuilder(graph=self.graph, achievements={7053: LANTERNS})
        a_floor(Path(self.root) / "reference")
        self.builder._everywhere = Everywhere(reference_dir=Path(self.root) / "reference",
                                              graph=self.graph, achievements={7053: LANTERNS})
        self.builder.paid_by_collection[(100798, "Gift of Amnytas")] = {
            "record": LANTERNS, "chest": "Chest of the Obscure", "seller": "Gharr Leadclaw",
            "cost": "13 Pouch of Stardust"}
        self.plan = Plan(project=Project(name="Obsidian Light Pants", item_id=1))

    def the_row(self, step: Step) -> Line:
        """The row as the plan shows it: built, then said in plain words as every row of a plan is."""
        line = self.builder._line(step, self.plan)
        self.builder._plain_words(Plan(project=self.plan.project, lines=[line]))
        return line

    def test_a_held_gift_on_the_seller_s_road_reads_the_held_words(self) -> None:
        seller = self.the_row(Step("vendor_buy", 100798, "Gift of Amnytas", 1, None, "confirmed",
                                   note="requires Illuminating Amnytas", where="Gharr Leadclaw, Outer Ring"))
        self.assertEqual((DONE, "have", "nothing", "done"), (seller.state, seller.kind, seller.get, seller.time))
        self.assertEqual(self.HELD, seller.how, "the held row's words, not the seller's")
        owned = self.the_row(self.graph.held_step(self.graph.reference.items[100798], 1))
        self.assertEqual((owned.how, owned.waypoints, owned.explain, owned.unconfirmed),
                         (seller.how, seller.waypoints, seller.explain, seller.unconfirmed),
                         "the same how cell on both roads, the owned road's own")
        self.assertEqual(("owned", DONE), (owned.source, owned.state))
        self.assertEqual("vendor_buy", seller.source, "the road that priced it stays its source")

    def test_a_held_currency_keeps_its_own_words(self) -> None:
        line = self.the_row(Step("currency", None, "Research Note", 50, None, "unknown",
                                 note="earned in Inner Nayos"))
        self.assertEqual((DONE, "have"), (line.state, line.kind))
        self.assertTrue(line.how.startswith("50 Research Note, you hold 5,000"), line.how)
        self.assertNotIn("you already hold them", line.how)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
