"""What needs what, and where the data runs out."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.graph import Graph
from compass.projects import (
    DeadEnd,
    Fact,
    Goal,
    RequirementData,
    collection_goals,
    legendary_goals,
    obtainable,
    rank_dead_ends,
    walk_goal,
)

from tests.compass_support import temp_root
from tests.test_graph import build_world


def facts(*rows: tuple[str, str, str | None, str]) -> RequirementData:
    return RequirementData(Fact(page=p, property=prop, value=v, group=g, pulled_at="2026-09-11T02:00:00+00:00")
                           for p, prop, v, g in rows)


class RequirementDataTests(unittest.TestCase):
    def test_facts_are_found_by_the_page_they_came_from(self) -> None:
        data = facts(("Aurora", "Has prerequisite", "Mystic Clover", "prerequisite"))
        self.assertEqual(1, len(data.for_page("Aurora")))
        self.assertEqual([], data.for_page("Vision"))

    def test_a_things_sub_pages_are_facts_about_the_same_thing(self) -> None:
        # The wiki records vendor and collection facts on sub-pages like
        # "Abram#vendor1"; they are facts about Abram.
        data = facts(("Abram#vendor1", "Has requirement", "the festival Wintersday", "requires"),
                     ("Abram#vendor2", "Has requirement", "a full moon", "requires"))
        self.assertEqual(2, len(data.for_page("Abram")))

    def test_a_group_can_be_asked_for_on_its_own(self) -> None:
        data = facts(("X", "Has prerequisite", "Y", "prerequisite"),
                     ("X", "Has vendor", "Z", "acquisition"))
        self.assertEqual(1, len(data.for_page("X", group="acquisition")))

    def test_nothing_loaded_says_so_rather_than_answering_empty(self) -> None:
        self.assertFalse(RequirementData().loaded)
        self.assertTrue(facts(("X", "Has requirement", "y", "requires")).loaded)

    def test_it_reads_the_file_the_pull_writes(self) -> None:
        root = temp_root()
        folder = root / "wiki-requirements"
        folder.mkdir(parents=True)
        rows = [{"_header": {"endpoint": "ask"}},
                {"page": "Aurora", "property": "Has prerequisite", "value": "Mystic Clover",
                 "group": "prerequisite", "pulled_at": "2026-09-11T02:00:00+00:00"}]
        (folder / "requirements.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        data = RequirementData.load(root)
        self.assertEqual(1, len(data))
        self.assertEqual("Mystic Clover", data.for_page("Aurora")[0].value)


class ObtainableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_a_listed_item_has_a_road(self) -> None:
        ok, why = obtainable(self.graph, 1)
        self.assertTrue(ok)
        self.assertEqual("on the trading post", why)

    def test_an_item_with_a_recipe_has_a_road(self) -> None:
        made = next((i for i in self.ref.items if i in self.ref.recipes_by_output), None)
        if made is None:
            self.skipTest("this world has no crafted item")
        self.assertTrue(obtainable(self.graph, made)[0])

    def test_an_unknown_id_is_a_dead_end_that_says_why(self) -> None:
        ok, why = obtainable(self.graph, 987654321)
        self.assertFalse(ok)
        self.assertIn("no item with that id", why)


class WalkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_a_collection_with_no_parts_cannot_be_planned_from(self) -> None:
        achievements = {5: {"id": 5, "name": "Empty Set", "type": "ItemSet"}}
        walk = walk_goal(Goal("collection", "Empty Set", achievement_id=5),
                         graph=self.graph, data=RequirementData(), achievements=achievements)
        self.assertFalse(walk.complete)
        self.assertIn("lists no parts", walk.dead_ends[0].why)

    def test_a_collection_part_that_is_an_item_resolves(self) -> None:
        achievements = {6: {"id": 6, "name": "Quartz Set", "type": "ItemSet",
                            "bits": [{"type": "Item", "id": 1, "text": ""}]}}
        walk = walk_goal(Goal("collection", "Quartz Set", achievement_id=6),
                         graph=self.graph, data=RequirementData(), achievements=achievements)
        self.assertTrue(walk.complete, [s.why for s in walk.dead_ends])

    def test_a_skin_part_with_an_instruction_is_that_instruction(self) -> None:
        # The collection itself says what to do, so it is a step, not a gap.
        achievements = {7: {"id": 7, "name": "Skin Set", "type": "ItemSet",
                            "bits": [{"type": "Skin", "id": 42, "text": "Created in the Mystic Forge."}]}}
        walk = walk_goal(Goal("collection", "Skin Set", achievement_id=7),
                         graph=self.graph, data=RequirementData(), achievements=achievements)
        self.assertEqual([], walk.dead_ends)
        self.assertEqual("in_game", walk.steps[0].kind)
        self.assertIn("Mystic Forge", walk.steps[0].what)

    def test_a_skin_part_with_nothing_behind_it_at_all_is_a_dead_end(self) -> None:
        achievements = {7: {"id": 7, "name": "Skin Set", "type": "ItemSet",
                            "bits": [{"type": "Skin", "id": 42, "text": ""}]}}
        walk = walk_goal(Goal("collection", "Skin Set", achievement_id=7),
                         graph=self.graph, data=RequirementData(), achievements=achievements)
        self.assertEqual(1, len(walk.dead_ends))
        self.assertEqual("skin", walk.dead_ends[0].kind)

    def test_the_wardrobe_data_answers_for_a_skin_with_no_item(self) -> None:
        from compass.projects import Index
        achievements = {7: {"id": 7, "name": "Skin Set", "type": "ItemSet",
                            "bits": [{"type": "Skin", "id": 42, "text": ""}]}}
        index = Index(self.graph, wardrobe={42: "story"})
        walk = walk_goal(Goal("collection", "Skin Set", achievement_id=7),
                         graph=self.graph, data=RequirementData(), achievements=achievements, index=index)
        self.assertEqual([], walk.dead_ends)
        self.assertIn("story", walk.steps[0].what)

    def test_a_prose_requirement_is_a_dead_end_named_as_prose(self) -> None:
        data = facts(("Quartz Crystal", "Has requirement", "Be nice to the local wildlife.", "requires"))
        walk = walk_goal(Goal("item", "Quartz Crystal", item_id=1),
                         graph=self.graph, data=data, achievements={})
        prose = [s for s in walk.dead_ends if s.kind == "text"]
        self.assertEqual(1, len(prose))
        self.assertIn("prose", prose[0].why)

    def test_a_requirement_naming_a_real_item_resolves_to_that_item(self) -> None:
        data = facts(("Charged Quartz Crystal", "Has requirement", "Quartz Crystal", "requires"))
        item = next(i for i in self.ref.items.values() if i.name == "Charged Quartz Crystal")
        walk = walk_goal(Goal("item", item.name, item_id=item.id),
                         graph=self.graph, data=data, achievements={})
        named = [s for s in walk.steps if s.what == "Quartz Crystal"]
        self.assertEqual(1, len(named))
        self.assertTrue(named[0].resolved)

    def test_something_only_the_game_can_confirm_says_that(self) -> None:
        data = facts(("Quartz Crystal", "Has requirement", "Complete the hero point in Snowden", "requires"))
        walk = walk_goal(Goal("item", "Quartz Crystal", item_id=1),
                         graph=self.graph, data=data, achievements={})
        in_game = [s for s in walk.dead_ends if s.kind == "in_game"]
        self.assertEqual(1, len(in_game))
        self.assertIn("only the game can confirm", in_game[0].why)


class RankingTests(unittest.TestCase):
    def test_the_gap_the_most_goals_run_into_leads(self) -> None:
        from compass.projects import Step, Walk
        walks = [
            Walk(Goal("item", "A"), [Step("rare thing", "item", False, "no road on record")]),
            Walk(Goal("item", "B"), [Step("rare thing", "item", False, "no road on record")]),
            Walk(Goal("item", "C"), [Step("odd thing", "text", False, "prose")]),
        ]
        ranked = rank_dead_ends(walks)
        self.assertEqual(["rare thing", "odd thing"], [d.what for d in ranked])
        self.assertEqual({"A", "B"}, ranked[0].goals)
        self.assertEqual(2, ranked[0].weight)

    def test_a_goal_that_resolves_adds_no_dead_end(self) -> None:
        from compass.projects import Step, Walk
        self.assertEqual([], rank_dead_ends([Walk(Goal("item", "A"), [Step("fine", "item", True)])]))


class GoalListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)

    def test_every_legendary_of_every_kind_becomes_a_goal(self) -> None:
        goals = legendary_goals(self.ref.items)
        for goal in goals:
            self.assertEqual("Legendary", self.ref.items[goal.item_id].rarity)

    def test_every_collection_becomes_a_goal(self) -> None:
        rows = [{"id": 1, "name": "A Set", "type": "ItemSet"}, {"id": 2, "name": "Not a set", "type": "Default"}]
        goals = collection_goals(rows)
        self.assertEqual(["A Set"], [g.name for g in goals])


if __name__ == "__main__":
    unittest.main()
