"""Nothing is a dead end until every source has been asked."""

from __future__ import annotations

import unittest

from compass.graph import Graph
from compass.projects import (
    Earned,
    EarnedTable,
    Fact,
    Goal,
    Index,
    RequirementData,
    inputs_of,
    load_wiki_item_ids,
    obtainable,
    rank_dead_ends,
    tree_of,
    walk_goal,
)

from tests.compass_support import temp_root
from tests.test_graph import build_world


def facts(*rows) -> RequirementData:
    out = []
    for row in rows:
        page, prop, value, group = row[:4]
        extra = row[4] if len(row) > 4 else {}
        out.append(Fact(page=page, property=prop, value=value, group=group,
                        pulled_at="2026-09-11T02:00:00+00:00", extra=extra))
    return RequirementData(out)


class UnionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)
        self.lost = next(i.id for i in self.ref.items.values()
                         if not obtainable(self.graph, i.id)[0])

    def test_with_no_source_at_all_it_is_a_dead_end(self) -> None:
        ok, why = obtainable(self.graph, self.lost, Index(self.graph))
        self.assertFalse(ok)
        self.assertIn("nothing says where it comes from", why)

    def test_the_wiki_answering_is_enough(self) -> None:
        name = self.ref.items[self.lost].name
        data = facts((name, "Sells item", name, "acquisition", {"Has vendor": ["Alisa"]}))
        ok, why = obtainable(self.graph, self.lost, Index(self.graph, requirements=data))
        self.assertTrue(ok)
        self.assertIn("Alisa", why)

    def test_gw2app_answering_is_enough(self) -> None:
        index = Index(self.graph, gw2app={self.lost: "containeritem Black Lion Chest"})
        ok, why = obtainable(self.graph, self.lost, index)
        self.assertTrue(ok)
        self.assertIn("gw2.app", why)

    def test_the_earned_table_answering_is_enough(self) -> None:
        name = self.ref.items[self.lost].name
        table = EarnedTable([Earned(item=name, activity="world completion", where="Central Tyria", hours=40)])
        ok, why = obtainable(self.graph, self.lost, Index(self.graph, earned=table))
        self.assertTrue(ok)
        self.assertIn("world completion", why)

    def test_an_unconfirmed_row_still_answers_and_says_it_is_unconfirmed(self) -> None:
        row = Earned(item="Gift of Battle", activity="the Gift of Battle reward track", confirmed=False)
        self.assertIn("check in game", row.describe())
        confirmed = Earned(item="Gift of Battle", activity="the Gift of Battle reward track", confirmed=True)
        self.assertNotIn("check in game", confirmed.describe())


class Gw2AppLoaderTests(unittest.TestCase):
    """The puller's own files, read in the shape it actually writes."""

    def test_it_reads_the_shape_the_puller_writes(self) -> None:
        import json
        from compass.projects import load_gw2app_sources
        root = temp_root()
        folder = root / "gw2app" / "items"
        folder.mkdir(parents=True)
        (folder / "10000.json").write_text(json.dumps({
            "item_id": 10000,
            "data": {"acquisitionMethods": [{"mysticforgerecipe": {"id": 1700, "output_item_id": 10000}}]},
        }), encoding="utf-8")
        (folder / "100008.json").write_text(json.dumps({
            "item_id": 100008,
            "data": {"acquisitionMethods": [{"containeritem": {"container_id": 5}},
                                            {"vendoritem": {"vendor_name": "Miyani"}}]},
        }), encoding="utf-8")
        (folder / "100.json").write_text(json.dumps({"item_id": 100, "data": {"acquisitionMethods": []}}),
                                         encoding="utf-8")
        found = load_gw2app_sources(root)
        self.assertIn("Mystic Forge", found[10000])
        self.assertIn("container", found[100008])
        self.assertIn("Miyani", found[100008])
        self.assertNotIn(100, found, "an item with no acquisition says nothing rather than an empty answer")

    def test_nothing_there_is_not_an_error(self) -> None:
        from compass.projects import load_gw2app_sources
        self.assertEqual({}, load_gw2app_sources(temp_root()))


class TreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_what_an_item_is_made_of_comes_from_its_recipe(self) -> None:
        made = next((i for i in self.ref.recipes_by_output), None)
        if made is None:
            self.skipTest("this world crafts nothing")
        self.assertTrue(inputs_of(self.graph, made), "a crafted item has inputs")

    def test_the_tree_reaches_past_the_first_level(self) -> None:
        made = next((i for i in self.ref.recipes_by_output), None)
        if made is None:
            self.skipTest("this world crafts nothing")
        direct = inputs_of(self.graph, made)
        whole = tree_of(self.graph, made)
        self.assertTrue(direct <= whole, "the tree holds at least the direct inputs")
        self.assertNotIn(made, whole, "and never itself")

    def test_a_gap_deep_in_a_tree_counts_for_the_goal_above_it(self) -> None:
        from compass.projects import Step, Walk
        deep = [Walk(Goal("item", "Legendary A"), [Step("a missing ingredient", "item", False, "no road")]),
                Walk(Goal("item", "Legendary B"), [Step("a missing ingredient", "item", False, "no road")])]
        ranked = rank_dead_ends(deep)
        self.assertEqual(2, ranked[0].weight, "a shared node counts once per goal above it")


class AchievementTextIsTheStepTests(unittest.TestCase):
    """A part with no instruction falls back to what the achievement itself says."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_the_achievements_own_requirement_becomes_the_step(self) -> None:
        # The renown-heart collections: unnamed tier parts, and the achievement's
        # own requirement is what the owner actually does.
        achievements = {11: {"id": 11, "name": "Untamed Crags Renown Mastery", "type": "ItemSet",
                             "requirement": "Gain favor with the norn hunters to grow your friendship.",
                             "bits": [{"type": "Item", "id": 999999, "text": ""}]}}
        walk = walk_goal(Goal("collection", "Untamed Crags Renown Mastery", achievement_id=11),
                         graph=self.graph, data=RequirementData(), achievements=achievements)
        self.assertEqual([], walk.dead_ends, [s.why for s in walk.dead_ends])
        # The name of the thing is the step; what to do about it is the note
        # beside it, because the step column is 300px wide and holds a name.
        self.assertIn("norn hunters", walk.steps[0].note)
        self.assertNotIn("norn hunters", walk.steps[0].what)
        self.assertEqual("in_game", walk.steps[0].kind)

    def test_the_parts_own_instruction_still_wins_when_it_has_one(self) -> None:
        achievements = {12: {"id": 12, "name": "Set", "type": "ItemSet",
                             "requirement": "the achievement's own words",
                             "bits": [{"type": "Item", "id": 999999, "text": "the part's own words"}]}}
        walk = walk_goal(Goal("collection", "Set", achievement_id=12),
                         graph=self.graph, data=RequirementData(), achievements=achievements)
        self.assertIn("the part's own words", walk.steps[0].note)


class CollectionHintTests(unittest.TestCase):
    def test_the_wikis_hint_is_used_when_the_game_gives_no_instruction(self) -> None:
        root = temp_root()
        ref, market = build_world(root)
        graph = Graph(ref, market)
        lost = next(i for i in ref.items.values() if not obtainable(graph, i.id)[0])
        data = facts((lost.name, "Has collection hint",
                      "Read the book in the Durmand Priory in Lornar's Pass.", "collection"))
        index = Index(graph, requirements=data)
        achievements = {13: {"id": 13, "name": "Book Set", "type": "ItemSet",
                             "bits": [{"type": "Item", "id": lost.id, "text": ""}]}}
        walk = walk_goal(Goal("collection", "Book Set", achievement_id=13),
                         graph=graph, data=data, achievements=achievements, index=index)
        self.assertEqual([], walk.dead_ends)
        self.assertIn("Durmand Priory", walk.steps[0].note)
        self.assertEqual(lost.name, walk.steps[0].what)


class WikiIdentityTests(unittest.TestCase):
    def test_the_wiki_gives_the_api_id_of_a_page(self) -> None:
        data = facts(("Reinforced Lens", "Has game id", "105601", "identity"),
                     ("Karka Hatchling", "Has game id", "69815", "identity"))
        ids = load_wiki_item_ids(data)
        self.assertEqual(105601, ids["Reinforced Lens"])
        self.assertEqual(69815, ids["Karka Hatchling"])

    def test_an_id_the_item_endpoint_refuses_is_still_named(self) -> None:
        root = temp_root()
        ref, market = build_world(root)
        graph = Graph(ref, market)
        index = Index(graph, wiki_ids={"Reinforced Lens": 105601})
        achievements = {9: {"id": 9, "name": "Lens Set", "type": "ItemSet",
                            "bits": [{"type": "Item", "id": 105601, "text": ""}]}}
        walk = walk_goal(Goal("collection", "Lens Set", achievement_id=9),
                         graph=graph, data=RequirementData(), achievements=achievements, index=index)
        self.assertEqual("Reinforced Lens", walk.steps[0].what,
                         "the wiki knows the name even when the item endpoint will not answer")


class EarnedTableTests(unittest.TestCase):
    def test_the_seed_holds_what_the_owner_has_named(self) -> None:
        table = EarnedTable.seeded()
        self.assertIsNotNone(table.by_item("Gift of Exploration"))
        self.assertIsNotNone(table.by_item("Gift of Battle"))
        waiting = [r.item for r in table.rows if not r.confirmed]
        self.assertEqual(["Gift of Exploration", "Gift of Battle"], waiting,
                         "a seeded row waits for him unless he has already said it")
        # The two he named on 2026-09-12 are his words already, so they do not.
        self.assertEqual(["Legendary Insight", "WvW Skirmish Claim Ticket"],
                         [r.item for r in table.confirmed])

    def test_it_survives_a_round_trip_through_the_file(self) -> None:
        root = temp_root()
        table = EarnedTable.seeded()
        table.rows[0].confirmed = True
        table.save(root)
        again = EarnedTable.load(root)
        self.assertEqual(len(table), len(again))
        self.assertEqual([r.item for r in table.confirmed], [r.item for r in again.confirmed])

    def test_a_seed_row_the_file_has_never_heard_of_is_merged_in(self) -> None:
        # The seed lives in the code, so adding one costs nobody an edit to a
        # file - and a row the file already has is his, and wins.
        from compass.projects.earned import SEED, Earned

        root = temp_root()
        EarnedTable([Earned(item="Gift of Battle", activity="his own words", confirmed=True)]).save(root)
        again = EarnedTable.load(root)
        self.assertEqual(len(SEED), len(again), "the rest of the seed came in")
        self.assertEqual("his own words", again.by_item("Gift of Battle").activity,
                         "what the file says wins; the seed does not overwrite him")

    def test_nothing_about_it_runs_on_a_timer(self) -> None:
        import inspect
        from compass.projects import earned
        text = inspect.getsource(earned)
        self.assertNotIn("cadence", text)
        self.assertIn("edited by hand", text)


if __name__ == "__main__":
    unittest.main()
