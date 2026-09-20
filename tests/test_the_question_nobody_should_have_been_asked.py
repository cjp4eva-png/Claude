"""(Block 10, section 1) The forge question is asked only when nothing on record makes the thing.

On his first night of using Compass the band asked him seven questions and every
one of them was a question it should never have asked: a runestone Historian
Meliza sells, a legendary relic that never left his account at all, a Quip he had
bought on the trading post two hours earlier, and three gifts whose recipes the
data already knew.  He answered No to all seven in sixteen seconds.

So: what a character wears is no part of this watch, nothing in the Legendary
Armory ever leaves, and before anything is asked every way on record is
consulted - his own recipes, the addon's, ArenaNet's, a vendor who is not
historical, and his own trades.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.archive import SnapshotWriter
from compass.forgewatch import (ForgeWatch, Matched, OnRecordIngredient, OnRecordRecipe, Question,
                                Questions, Quiet, api_recipes_by_output, armory_counts, counts_from)
from compass.recipes import Input, RecipeBook

from tests.compass_support import temp_root

RIFLE, RELIC, DEADEYE = 97377, 101582, 101637
RUNESTONE, ECTO, NOTE, CLOVER = 109666, 19721, 100135, 19675
NAMES = {RIFLE: ("Aurene's Persuasion", "Legendary"), RELIC: ("Legendary Relic", "Legendary"),
         DEADEYE: ("Relic of the Deadeye", "Legendary"),
         RUNESTONE: ("Seer Runestone", "Legendary"), ECTO: ("Glob of Ectoplasm", "Rare"),
         NOTE: ("Research Note", "Basic"), CLOVER: ("Mystic Clover", "Legendary")}

FIRST = _dt.datetime(2026, 9, 17, 20, 52, tzinfo=_dt.timezone.utc)
LATER = _dt.datetime(2026, 9, 17, 21, 2, tzinfo=_dt.timezone.utc)


def a_watch(root: Path, **over):  # type: ignore[no-untyped-def]
    options = {"names": NAMES, "archive_root": root / "archive"}
    options.update(over)
    return ForgeWatch(root / "state", **options)


class WhatHeWearsIsNoPartOfThisTests(unittest.TestCase):
    """Item 4 of his list: "legendaries dont 'leave' my account"."""

    def setUp(self) -> None:
        self.root = temp_root()

    def test_a_legendary_worn_out_of_the_armory_is_counted_once(self) -> None:
        # The rows the recorder reads on one cycle: the bank, and the character
        # wearing the same legendary out of the armory.  Only the bank's row is
        # what he holds; the armory is counted on its own.
        counts = counts_from([{"item_id": 5, "count": 2, "location": "bank"},
                              {"kind": "equipped", "item_id": RELIC, "count": 1,
                               "character": "El Chavo Del Ochö",
                               "location": "EquippedFromLegendaryArmory"}])
        self.assertEqual({5: 2}, counts)

    def test_changing_a_relics_effect_is_not_a_forge(self) -> None:
        # Exactly what happened at 21:02 on 17 September: the rifle's equipped row
        # went, the relic slot came back as "Relic of the Deadeye", and he was
        # asked whether he had forged a relic out of his rifle.  The armory held
        # both all along, and the bags never changed.
        watch = a_watch(self.root)
        bags = {ECTO: 2_432}
        armory = {RIFLE: 1, RELIC: 1}
        watch.look(bags, armory=armory, now=FIRST)
        self.assertIsNone(watch.look(bags, armory=armory, now=LATER))
        self.assertEqual([], Questions.load(self.root / "state").questions)

    def test_nothing_in_the_armory_ever_leaves(self) -> None:
        # A legendary that stops being in the armory's read is not a departure:
        # it cannot be spent, and an armory that answered short is not an empty
        # one.  Something else arriving in the same interval is not a forge.
        watch = a_watch(self.root)
        watch.look({ECTO: 250}, armory={RIFLE: 1}, now=FIRST)
        seen = watch.look({ECTO: 250, CLOVER: 1}, armory={}, now=LATER)
        self.assertIsNone(seen, "the armory losing a row is not an ingredient leaving")

    def test_an_armory_nobody_read_is_not_an_empty_armory(self) -> None:
        watch = a_watch(self.root)
        watch.look({ECTO: 250}, armory={RIFLE: 1}, now=FIRST)
        watch.look({ECTO: 250}, armory={}, now=LATER)
        _, kept, _ = watch.last_seen()
        self.assertEqual({RIFLE: 1}, kept, "the last armory that was read is carried forward")

    def test_a_legendary_deposited_into_the_armory_has_not_left(self) -> None:
        watch = a_watch(self.root)
        watch.look({RIFLE: 1, ECTO: 250}, armory={}, now=FIRST)
        seen = watch.look({ECTO: 250, CLOVER: 1}, armory={RIFLE: 1}, now=LATER)
        self.assertIsNone(seen, "it went from his bags into the armory; it did not leave him")

    def test_the_armory_can_still_make_something_arrive(self) -> None:
        # A legendary forged straight into the armory never touches a bag, and
        # that is the one case this catches at all.
        watch = a_watch(self.root)
        watch.look({ECTO: 250, CLOVER: 30}, armory={}, now=FIRST)
        question = watch.look({ECTO: 100}, armory={RIFLE: 1}, now=LATER)
        self.assertIsInstance(question, Question)
        self.assertEqual(RIFLE, question.item_id)


class EveryWayOnRecordKeepsItQuietTests(unittest.TestCase):
    """Item 1 of his list: "you have the recipe already ... this shouldnt even have come up"."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"

    def before(self) -> dict[int, int]:
        return {ECTO: 2_432, NOTE: 1_000}

    def after(self) -> dict[int, int]:
        return {RUNESTONE: 1, ECTO: 2_422, NOTE: 750}

    def ask(self, **over):  # type: ignore[no-untyped-def]
        watch = a_watch(self.root, **over)
        watch.look(self.before(), now=FIRST)
        return watch.look(self.after(), now=LATER)

    def test_with_nothing_on_record_he_is_asked_and_it_names_what_left(self) -> None:
        question = self.ask()
        self.assertIsInstance(question, Question)
        self.assertEqual("Seer Runestone", question.item)
        self.assertEqual("Seer Runestone appeared, and 250 Research Note and 10 Glob of Ectoplasm "
                         "left. Did you forge Seer Runestone from these?", question.words)
        self.assertEqual([question.id], [q.id for q in Questions.load(self.state).questions])

    def test_a_vendor_who_sells_it_keeps_it_quiet(self) -> None:
        seen = self.ask(sold_for=lambda item_id: ("Historian Meliza",))
        self.assertIsInstance(seen, Quiet)
        self.assertEqual("Seer Runestone arrived; Historian Meliza sells it; not asked", seen.words)
        self.assertEqual([], Questions.load(self.state).questions)
        self.assertFalse(RecipeBook.file(self.state).exists(), "nothing was written down")

    def test_several_vendors_are_counted_in_the_line(self) -> None:
        seen = self.ask(sold_for=lambda item_id: ("Historian Meliza", "Steward Brizio"))
        self.assertIn("Historian Meliza and 1 other(s) sells it", seen.words)

    def test_his_own_recipe_with_an_ingredient_leaving_is_written_down(self) -> None:
        book = RecipeBook.load(self.state)
        book.add(output_item_id=RUNESTONE, output="Seer Runestone", where="Mystic Forge",
                 inputs=[Input(NOTE, "Research Note", 250), Input(ECTO, "Glob of Ectoplasm", 10)])
        seen = self.ask(recipes_for=book.for_output)
        self.assertIsInstance(seen, Matched)
        self.assertEqual("your own recipe", seen.whose)

    def test_an_addon_recipe_nobody_was_seen_using_keeps_it_quiet(self) -> None:
        # The addon knows how a Quip is made; he bought his.  The data knowing the
        # recipe is not the same as having watched him use it, so nothing is
        # written down - and he is not asked either.
        recipe = OnRecordRecipe(output_item_id=RUNESTONE,
                                ingredients=(OnRecordIngredient(5, 1), OnRecordIngredient(6, 1)))
        seen = self.ask(recipes_for=lambda item_id: (recipe,))
        self.assertIsInstance(seen, Quiet)
        self.assertIn("a recipe the data already knows makes it", seen.because)
        self.assertFalse(RecipeBook.file(self.state).exists())

    def test_arenanets_own_crafting_recipes_count_as_on_record(self) -> None:
        recipe = OnRecordRecipe(output_item_id=RUNESTONE,
                                ingredients=(OnRecordIngredient(NOTE, 250),))
        seen = self.ask(recipes_for=lambda item_id: (recipe,))
        self.assertIsInstance(seen, Matched)

    def test_a_way_on_record_for_something_else_does_not_keep_it_quiet(self) -> None:
        question = self.ask(sold_for=lambda item_id: () if item_id == RUNESTONE else ("Somebody",))
        self.assertIsInstance(question, Question)


class HisOwnTradesTests(unittest.TestCase):
    """Item 5 of his list: a purchase collected later is never asked about."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"

    def write(self, rows: list[dict], at: _dt.datetime) -> None:
        writer = SnapshotWriter.start(self.root / "archive" / "market", "transactions", "t" * 32, at)
        writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
        writer.write_rows(rows)
        writer.finish({"records": len(rows)})

    def ask(self):  # type: ignore[no-untyped-def]
        watch = a_watch(self.root)
        watch.look({ECTO: 2_432}, now=FIRST)
        return watch.look({RUNESTONE: 1, ECTO: 2_000}, now=LATER)

    def test_a_purchase_inside_the_fortnight_keeps_it_quiet(self) -> None:
        at = LATER - _dt.timedelta(days=13)
        self.write([{"kind": "history_buy", "id": 5, "item_id": RUNESTONE, "price": 100,
                     "quantity": 1, "created": at.isoformat(), "purchased": at.isoformat()}], at)
        seen = self.ask()
        self.assertIsInstance(seen, Quiet)
        self.assertIn("you bought it on the trading post", seen.because)

    def test_a_purchase_outside_the_fortnight_does_not(self) -> None:
        at = LATER - _dt.timedelta(days=15)
        self.write([{"kind": "history_buy", "id": 5, "item_id": RUNESTONE, "price": 100,
                     "quantity": 1, "created": at.isoformat(), "purchased": at.isoformat()}], at)
        self.assertIsInstance(self.ask(), Question)

    def test_the_delivery_box_keeps_it_quiet(self) -> None:
        # The Quip: bought at 21:00, filled at 23:07, in the delivery box at 23:10,
        # taken out after the read at 23:12.  The purchase is older than the
        # interval and the delivery row is what says where it came from.
        at = LATER - _dt.timedelta(minutes=12)
        self.write([{"kind": "delivery", "item_id": RUNESTONE, "quantity": 1}], at)
        seen = self.ask()
        self.assertIsInstance(seen, Quiet)
        self.assertEqual("Seer Runestone arrived; it was in your delivery box; not asked", seen.words)

    def test_somebody_elses_purchase_is_not_his(self) -> None:
        at = LATER - _dt.timedelta(hours=1)
        self.write([{"kind": "history_buy", "id": 5, "item_id": ECTO, "price": 100, "quantity": 1,
                     "created": at.isoformat(), "purchased": at.isoformat()}], at)
        self.assertIsInstance(self.ask(), Question)


class TheOnesAlreadyWaitingTests(unittest.TestCase):
    """The rule changed under the questions that were already waiting."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        watch = a_watch(self.root)
        watch.look({ECTO: 2_432, NOTE: 1_000}, now=FIRST)
        self.question = watch.look({RUNESTONE: 1, ECTO: 2_422, NOTE: 750}, now=LATER)
        self.assertIsInstance(self.question, Question)

    def test_one_the_rule_would_not_ask_today_is_closed_and_never_shown(self) -> None:
        watch = a_watch(self.root, sold_for=lambda item_id: ("Historian Meliza",))
        questions = Questions.load(self.state)
        waiting = questions.waiting[0]
        because = watch.not_asked_any_more(waiting)
        self.assertEqual("Historian Meliza sells it", because)
        waiting.not_asked_any_more = because
        questions.save()
        again = Questions.load(self.state)
        self.assertEqual([], again.waiting)
        self.assertIsNone(again.first(), "the band has nothing to show")
        self.assertEqual(1, len(again.questions), "and the question itself is kept")

    def test_one_the_rule_would_still_ask_is_left_alone(self) -> None:
        watch = a_watch(self.root)
        self.assertEqual("", watch.not_asked_any_more(Questions.load(self.state).waiting[0]))

    def test_an_answered_question_is_not_touched(self) -> None:
        questions = Questions.load(self.state)
        questions.answer(self.question.id, False)
        watch = a_watch(self.root, sold_for=lambda item_id: ("Historian Meliza",))
        self.assertEqual("", watch.not_asked_any_more(Questions.load(self.state).questions[0]))

    def test_the_recorder_closes_them_on_its_next_cycle(self) -> None:
        from tests.test_market import MarketBase

        base = MarketBase("run")
        base.setUp()
        recorder = base.recorder()
        state = Path(base.settings.storage.state_directory)
        queue = Questions.load(state)
        queue.add(Question(id="one", item_id=RUNESTONE, item="Seer Runestone",
                           seen_at=LATER.isoformat()))
        recorder._close_the_ones_nobody_asks(
            a_watch(self.root, sold_for=lambda item_id: ("Historian Meliza",)), state)
        self.assertEqual([], Questions.load(state).waiting)


class ArenaNetsRecipesAreReadOffTheDiskTests(unittest.TestCase):
    def test_the_file_is_read_into_recipes_by_what_they_make(self) -> None:
        from tests.test_projects_plan import write_jsonl

        root = temp_root()
        write_jsonl(root / "api-recipes" / "recipes.jsonl", "recipes", [
            {"id": 1, "output_item_id": 900, "output_item_count": 1, "type": "Refinement",
             "disciplines": ["Artificer"], "min_rating": 0, "time_to_craft_ms": 1000, "flags": [],
             "ingredients": [{"type": "Item", "id": 101, "count": 2},
                             {"type": "Currency", "id": 1, "count": 500}]},
            {"id": 2, "output_item_id": 901, "output_item_count": 1, "type": "Refinement",
             "disciplines": ["Artificer"], "min_rating": 0, "time_to_craft_ms": 1000, "flags": [],
             "ingredients": [{"type": "Item", "id": 102, "count": 1}]},
        ])
        found = api_recipes_by_output(root)
        self.assertEqual({900, 901}, set(found))
        self.assertEqual([(101, 2)], [(i.item_id, i.quantity) for i in found[900][0].ingredients],
                         "a currency is not an item that can be seen leaving")

    def test_a_reference_folder_without_them_answers_nothing(self) -> None:
        self.assertEqual({}, api_recipes_by_output(temp_root()))


class TheArmoryIsStillReadFromTheSnapshotsTests(unittest.TestCase):
    def test_the_newest_snapshot_that_asked_is_the_one(self) -> None:
        root = temp_root()
        for at, rows in ((FIRST, [{"kind": "armory", "item_id": RELIC, "count": 1},
                                  {"kind": "area", "area": "armory", "observed": True}]),
                         (LATER, [{"kind": "wallet", "id": 1, "value": 5},
                                  {"kind": "area", "area": "wallet", "observed": True}])):
            writer = SnapshotWriter.start(root / "archive" / "market", "account", "a" * 32, at)
            writer.write_header({"kind": "account", "started_at": at.isoformat()})
            writer.write_rows(rows)
            writer.finish({"records": len(rows)})
        self.assertEqual({RELIC: 1}, armory_counts(root / "archive"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
