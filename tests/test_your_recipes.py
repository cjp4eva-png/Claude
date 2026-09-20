"""A recipe the owner tells Compass himself: the second way of knowing one.

The wiki and the addon database are pulled.  This is the third source, and the
only one that can answer on the day a patch adds a legendary nobody has written
up yet.  What these tests hold is everything the owner was promised about it:

* it plans like any other recipe, from the moment it is saved;
* it is never shown as the wiki's;
* a refresh never removes or changes it;
* an item that is not on the list cannot be saved;
* and when the wiki or the addon later carry a different recipe for the same
  thing, the plan says so and his stays until he says which is right.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass.graph import Graph
from compass.projects import PlanBuilder, Project
from compass.recipes import (DISAGREES, MYSTIC_FORGE, SEEN_AND_CONFIRMED, THE_WIKI, YOU_TOLD_ME,
                             Disagreement, Disagreements, Input, RecipeBook, compare_with_others)
from compass.server import _route_source, getmore_payload
from compass.verify import note_recipe_disagreements

from tests.compass_support import make_settings, temp_root
from tests.test_projects_plan import build_world

TOLD_ON = _dt.datetime(2026, 9, 13, 18, 20, tzinfo=_dt.timezone.utc)

#: 2 Beryl Orbs and 3 Beryl Crystals in the forge make one Mystic Clover.  The
#: item data in the test world knows the clover and prices both inputs, and
#: nothing in it knows how a clover is made - which is the case this is for.
CLOVER, ORB, CRYSTAL = 1, 2, 3


def a_book(root: Path) -> RecipeBook:
    return RecipeBook.load(root / "state")


def tell_it(root: Path, *, where: str = MYSTIC_FORGE, source: str = YOU_TOLD_ME,
            inputs: tuple[tuple[int, str, int], ...] = ((ORB, "Beryl Orb", 2), (CRYSTAL, "Beryl Crystal", 3)),
            seen_at: str = "") -> RecipeBook:
    book = a_book(root)
    book.add(output_item_id=CLOVER, output="Mystic Clover",
             inputs=[Input(i, name, q) for i, name, q in inputs], where=where, source=source,
             seen_at=seen_at, now=TOLD_ON)
    return book


class TheFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()

    def test_a_recipe_is_written_down_and_read_back(self) -> None:
        tell_it(self.root)
        again = a_book(self.root)
        self.assertEqual(1, len(again))
        recipe = again.for_output(CLOVER)[0]
        self.assertEqual("Mystic Clover", recipe.output)
        self.assertEqual(MYSTIC_FORGE, recipe.where)
        self.assertEqual(YOU_TOLD_ME, recipe.source)
        self.assertEqual("2 Beryl Orb, 3 Beryl Crystal", recipe.ingredients_said)

    def test_the_file_is_his_to_read_and_says_what_it_is(self) -> None:
        tell_it(self.root)
        lines = RecipeBook.file(self.root / "state").read_text(encoding="utf-8").splitlines()
        self.assertIn("never rewritten", json.loads(lines[0])["what"])
        self.assertEqual("recipe", json.loads(lines[1])["kind"])

    def test_a_second_recipe_is_appended_and_the_first_is_untouched(self) -> None:
        tell_it(self.root)
        path = RecipeBook.file(self.root / "state")
        first = path.read_text(encoding="utf-8")
        book = a_book(self.root)
        book.add(output_item_id=ORB, output="Beryl Orb", inputs=[Input(CRYSTAL, "Beryl Crystal", 3)],
                 where="Jeweler")
        after = path.read_text(encoding="utf-8")
        self.assertTrue(after.startswith(first), "the lines already written are never rewritten")
        self.assertEqual(2, len(a_book(self.root)))

    def test_the_chip_says_who_said_so_and_when(self) -> None:
        book = tell_it(self.root)
        self.assertEqual(f"{YOU_TOLD_ME} · 13 September", book.for_output(CLOVER)[0].told_words)

    def test_a_forge_compass_saw_says_when_it_happened(self) -> None:
        book = tell_it(self.root, source=SEEN_AND_CONFIRMED,
                       seen_at=_dt.datetime(2026, 9, 13, 18, 20, tzinfo=_dt.timezone.utc).isoformat())
        said = book.for_output(CLOVER)[0].told_words
        self.assertTrue(said.startswith("forged on 13 September at "), said)
        self.assertTrue(said.endswith(", you confirmed"), said)

    def test_saying_the_same_thing_twice_is_not_two_recipes(self) -> None:
        # A double-click on Save, or telling Compass again what it already knows.
        tell_it(self.root)
        tell_it(self.root)
        self.assertEqual(1, len(a_book(self.root)))
        lines = [l for l in RecipeBook.file(self.root / "state").read_text(encoding="utf-8").splitlines()
                 if '"kind": "recipe"' in l]
        self.assertEqual(1, len(lines), "and nothing was written the second time")

    def test_the_same_inputs_somewhere_else_is_a_different_recipe(self) -> None:
        tell_it(self.root)
        tell_it(self.root, where="Jeweler")
        self.assertEqual(2, len(a_book(self.root)))

    def test_a_recipe_with_nothing_going_into_it_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            a_book(self.root).add(output_item_id=CLOVER, output="Mystic Clover", inputs=[], where=MYSTIC_FORGE)

    def test_where_decides_which_kind_of_road_it_is(self) -> None:
        forge = tell_it(self.root).for_output(CLOVER)[0]
        self.assertEqual("forge", forge.step_kind)
        craft = tell_it(temp_root(), where="Jeweler").for_output(CLOVER)[0]
        self.assertEqual("craft", craft.step_kind)
        vendor = tell_it(temp_root(), where="Scholar Glenna").for_output(CLOVER)[0]
        self.assertEqual("vendor_buy", vendor.step_kind)


class ItPlansLikeAnyRecipeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)

    def graph(self, book: RecipeBook | None = None, disagreements: Disagreements | None = None) -> Graph:
        return Graph(self.ref, self.market, None, yours=book, disagreements=disagreements)

    def test_with_nothing_told_there_is_no_way_to_make_it(self) -> None:
        result = self.graph().cost(self.ref.items[CLOVER], 1)
        self.assertEqual("unknown", result.method)

    def test_the_moment_it_is_saved_the_cost_model_uses_it(self) -> None:
        result = self.graph(tell_it(self.root)).cost(self.ref.items[CLOVER], 1)
        self.assertEqual("forge", result.method)
        step = result.steps[0]
        # Priced the way any recipe is priced, all the way down: each orb is
        # cheaper crafted from three crystals at 25 than bought at 120, so two
        # orbs cost 150 and the three loose crystals 75.
        self.assertEqual(225, result.total)
        self.assertEqual(["Beryl Orb", "Beryl Crystal"], [c.name for c in step.children])
        self.assertEqual([2, 3], [c.quantity for c in step.children])

    def test_the_way_says_it_is_his_and_never_the_wikis(self) -> None:
        step = self.graph(tell_it(self.root)).cost(self.ref.items[CLOVER], 1).steps[0]
        self.assertEqual(f"{YOU_TOLD_ME} · 13 September", step.told_by)
        # The Item screen's note for that way is his words, not a confidence.
        self.assertEqual(f"{YOU_TOLD_ME} · 13 September", _route_source(step))
        self.assertNotIn("wiki", _route_source(step))

    def test_a_way_of_his_that_loses_money_still_says_it_is_his(self) -> None:
        # Measured on the window: a road that destroys value says so instead of
        # saying where it came from, and his recipe stopped saying it was his.
        from compass.server import _route_row

        step = self.graph(tell_it(self.root)).cost(self.ref.items[CLOVER], 1).steps[0]
        step.opportunity = 10_000               # worth more in than out
        row = _route_row(step, yields=1)
        self.assertTrue(row["note"].startswith(f"{YOU_TOLD_ME} · 13 September · "), row["note"])
        self.assertIn("loses money", row["note"])

    def test_a_discipline_recipe_reads_as_crafting_where_he_said(self) -> None:
        book = tell_it(self.root, where="Jeweler")
        step = self.graph(book).cost(self.ref.items[CLOVER], 1).steps[0]
        self.assertEqual("craft", step.kind)
        self.assertEqual("Jeweler", step.where)
        # How many times to press the button is the row's own sentence now, and
        # the note is where it happens and nothing else (block 11, section 7).
        self.assertEqual("Jeweler", step.note)
        self.assertEqual(1, step.runs)
        self.assertEqual((("Beryl Orb", 2), ("Beryl Crystal", 3)), step.each_run)

    def test_the_plan_line_carries_the_chip(self) -> None:
        plan = PlanBuilder(graph=self.graph(tell_it(self.root))).build(
            Project(name="Mystic Clover", item_id=CLOVER))
        line = next(l for l in plan.lines if l.step == "Mystic Clover")
        self.assertEqual(f"{YOU_TOLD_ME} · 13 September", line.told_by)
        self.assertIn(f"[{YOU_TOLD_ME} · 13 September]", line.cells()["how"],
                      "the printed plan says it too")

    def test_only_a_step_nobody_knows_offers_to_record_it(self) -> None:
        nothing_known = PlanBuilder(graph=self.graph()).build(Project(name="Mystic Clover", item_id=CLOVER))
        clover = next(l for l in nothing_known.lines if l.step == "Mystic Clover")
        self.assertTrue(clover.no_recipe, "nothing anywhere knows how a clover is made")
        told = PlanBuilder(graph=self.graph(tell_it(self.root))).build(
            Project(name="Mystic Clover", item_id=CLOVER))
        self.assertFalse(any(l.no_recipe for l in told.lines),
                         "once he has told Compass, no line asks him to record it again")
        known = PlanBuilder(graph=self.graph()).build(Project(name="Beryl Orb", item_id=ORB))
        self.assertFalse(any(l.no_recipe for l in known.lines),
                         "a thing with a crafting recipe never asks to be recorded")


class WhenSomebodyElseDisagreesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.book = tell_it(self.root)

    def wiki_saying(self, *pairs: tuple[str, int]) -> Any:  # type: ignore[valid-type]
        """The wiki's recipe facts for a Mystic Clover, in the shape it holds them."""
        fact = type("Fact", (), {"extra": {"Has ingredient name": [n for n, _ in pairs],
                                           "Has ingredient quantity": [str(q) for _, q in pairs]}})()
        return type("Data", (), {"for_page": lambda _self, page, group=None: [fact] if page == "Mystic Clover" else []})()

    def test_the_same_list_in_another_order_is_agreement(self) -> None:
        found = compare_with_others(self.book, requirements=self.wiki_saying(("Beryl Crystal", 3), ("Beryl Orb", 2)))
        self.assertEqual([], found)

    def test_a_different_list_is_a_disagreement_in_the_boards_words(self) -> None:
        found = compare_with_others(self.book, requirements=self.wiki_saying(("Beryl Crystal", 5)))
        self.assertEqual(1, len(found))
        self.assertEqual(THE_WIKI, found[0].source)
        self.assertEqual("5 Beryl Crystal", found[0].theirs)
        self.assertEqual("2 Beryl Orb, 3 Beryl Crystal", found[0].mine)
        self.assertEqual(DISAGREES.format(source=THE_WIKI), found[0].words)
        self.assertEqual("the wiki now lists a different recipe for this; yours stays until you say "
                         "which is right", found[0].words)

    def test_a_recipe_nobody_else_carries_says_nothing(self) -> None:
        self.assertEqual([], compare_with_others(self.book, requirements=self.wiki_saying()))

    def test_the_plan_says_so_until_he_decides(self) -> None:
        store = Disagreements(compare_with_others(self.book, requirements=self.wiki_saying(("Beryl Crystal", 5))),
                              path=Disagreements.file(self.root / "state"))
        store.save()
        graph = Graph(self.ref, self.market, None, yours=self.book, disagreements=store)
        line = self.clover_line(graph)
        self.assertEqual(DISAGREES.format(source=THE_WIKI), line.disagrees)
        self.assertIn("· check in game", line.cells()["how"])
        # He keeps his: the line stops asking, and his recipe is still the one planned with.
        self.book.decide(CLOVER, keep_mine=True, against=THE_WIKI)
        line = self.clover_line(Graph(self.ref, self.market, None, yours=self.book, disagreements=store))
        self.assertEqual("", line.disagrees)
        self.assertEqual("forge", line.source)

    def test_using_theirs_stands_his_down_without_rewriting_his_file(self) -> None:
        path = RecipeBook.file(self.root / "state")
        before = path.read_text(encoding="utf-8")
        self.book.decide(CLOVER, keep_mine=False, against=THE_WIKI)
        self.assertEqual((), self.book.for_output(CLOVER), "it is no longer planned with")
        after = path.read_text(encoding="utf-8")
        self.assertTrue(after.startswith(before), "what he said is still in the file, word for word")
        self.assertIn("withdrawn", after)
        # And a fresh read agrees: the decision travels with the file.
        self.assertEqual((), a_book(self.root).for_output(CLOVER))

    def test_a_refresh_never_removes_or_changes_his_file(self) -> None:
        # The one place a refresh touches this subject at all: the comparison it
        # runs when the wiki or the addon is adopted.
        settings = make_settings(self.root)
        path = RecipeBook.file(self.root / "state")
        before = path.read_bytes()
        note_recipe_disagreements(settings, "wiki-requirements")
        note_recipe_disagreements(settings, "mysticcrafting")
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(1, len(a_book(self.root)))

    def clover_line(self, graph: Graph) -> Any:  # type: ignore[valid-type]
        plan = PlanBuilder(graph=graph).build(Project(name="Mystic Clover", item_id=CLOVER))
        return next(l for l in plan.lines if l.step == "Mystic Clover")


class TheFormTests(unittest.TestCase):
    """What the page sends, checked again here: nothing typed free can be saved."""

    def setUp(self) -> None:
        from compass.server import AppState
        from compass.transactions import Ledger

        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.state = AppState(make_settings(self.root))
        self.state.graph = Graph(self.ref, self.market, None, yours=a_book(self.root),
                                 disagreements=Disagreements())
        self.state.ledger = Ledger()
        self.state.loaded_at = TOLD_ON

    def test_a_recipe_from_the_page_is_saved_and_used_at_once(self) -> None:
        answer = self.state.record_recipe({"output_item_id": CLOVER, "output_count": 1, "where": MYSTIC_FORGE,
                                           "inputs": [{"item_id": ORB, "quantity": 2},
                                                      {"item_id": CRYSTAL, "quantity": 3}]})
        self.assertTrue(answer["ok"])
        self.assertIn(YOU_TOLD_ME, answer["told_by"])
        graph, _ = self.state.snapshot()
        self.assertEqual("forge", graph.cost(self.ref.items[CLOVER], 1).method)

    def test_an_item_that_is_not_on_the_list_cannot_be_saved(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.state.record_recipe({"output_item_id": 99999, "where": MYSTIC_FORGE,
                                      "inputs": [{"item_id": ORB, "quantity": 1}]})
        self.assertIn("pick it from the list", str(caught.exception))
        with self.assertRaises(ValueError):
            self.state.record_recipe({"output_item_id": CLOVER, "where": MYSTIC_FORGE,
                                      "inputs": [{"item_id": 99999, "quantity": 1}]})
        self.assertFalse(RecipeBook.file(self.root / "state").exists(), "nothing was written")

    def test_a_recipe_with_no_inputs_and_a_nonsense_quantity_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.state.record_recipe({"output_item_id": CLOVER, "where": MYSTIC_FORGE, "inputs": []})
        with self.assertRaises(ValueError):
            self.state.record_recipe({"output_item_id": CLOVER, "where": MYSTIC_FORGE,
                                      "inputs": [{"item_id": ORB, "quantity": 0}]})

    def test_where_must_be_the_forge_a_discipline_or_a_vendor_on_the_list(self) -> None:
        self.assertEqual(MYSTIC_FORGE, self.state.check_where("mystic forge"))
        self.assertEqual("Jeweler", self.state.check_where("jeweler"))
        with self.assertRaises(ValueError) as caught:
            self.state.check_where("behind the Lion's Arch bank")
        self.assertIn("pick one from the list", str(caught.exception))

    def test_the_where_field_offers_the_forge_and_the_disciplines(self) -> None:
        options = self.state.where_options("")
        self.assertEqual(MYSTIC_FORGE, options["places"][0])
        self.assertIn("Jeweler", options["places"])
        self.assertEqual("Mystic Forge, a crafting discipline, or a vendor's name", options["hint"])

    def test_the_tab_counts_the_ways_on_record_and_names_his_own(self) -> None:
        graph = Graph(self.ref, self.market, None, yours=tell_it(self.root), disagreements=Disagreements())
        payload = getmore_payload(graph, self.ref.items[CLOVER], 1)
        self.assertEqual(1, payload["ways_on_record"])
        self.assertEqual(1, len(payload["yours"]))
        self.assertEqual("2 Beryl Orb, 3 Beryl Crystal", payload["yours"][0]["said"])
        self.assertIn(YOU_TOLD_ME, payload["yours"][0]["told_by"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
