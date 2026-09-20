"""A forge Compass saw on the account, and the one question it asks.

Two consecutive reads of the account are the whole mechanism, so these drive it
with two faked reads in a scratch state directory and check both answers, and
the three cases where Compass must keep quiet: something bought on the trading
post, something that arrived with nothing leaving, and anything that is not a
legendary or a project's goal.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.forgewatch import (ASKS, LEAD, NO, SUB, YES, ForgeWatch, Matched, Questions, Left,
                                Quiet, counts_from, name_list)
from compass.recipes import RecipeBook, SEEN_AND_CONFIRMED

from tests.compass_support import make_settings, temp_root

#: The owner's own example, from the board.
CONFLUX, WORLD, BAND, TRIBUTE, CONQUERING = 1, 2, 3, 4, 5
NAMES = {CONFLUX: ("Conflux", "Legendary"), WORLD: ("Gift of the World", "Legendary"),
         BAND: ("Attuned Mist Band (Infused)", "Ascended"), TRIBUTE: ("Mystic Tribute", "Legendary"),
         CONQUERING: ("Gift of Conquering", "Legendary"), 9: ("Mithril Ore", "Basic")}

FIRST = _dt.datetime(2026, 9, 13, 18, 10, tzinfo=_dt.timezone.utc)
LATER = _dt.datetime(2026, 9, 13, 18, 20, tzinfo=_dt.timezone.utc)


def a_watch(root: Path, **over) -> ForgeWatch:  # type: ignore[no-untyped-def]
    options = {"names": NAMES, "goals": (), "archive_root": root / "archive"}
    options.update(over)
    return ForgeWatch(root / "state", **options)


class TwoLooksAtTheAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.watch = a_watch(self.root)

    def before(self) -> dict[int, int]:
        return {WORLD: 1, BAND: 1, TRIBUTE: 1, CONQUERING: 1, 9: 250}

    def test_the_first_look_asks_nothing_because_there_is_nothing_to_compare(self) -> None:
        self.assertIsNone(self.watch.look(self.before(), now=FIRST))
        self.assertEqual([], Questions.load(self.root / "state").questions)

    def test_a_legendary_arriving_while_its_inputs_leave_is_asked_about(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        question = self.watch.look({CONFLUX: 1, 9: 250}, now=LATER)
        self.assertIsNotNone(question)
        self.assertEqual("Conflux", question.item)
        self.assertEqual(LEAD.format(clock=question.clock), question.lead)
        # With no recipe on record the things that left are named biggest first,
        # then by name: there is no other order that means anything.
        self.assertEqual("Conflux appeared, and an Attuned Mist Band (Infused), a Gift of Conquering, "
                         "a Gift of the World and a Mystic Tribute left. Did you forge Conflux from these?",
                         question.words)
        self.assertEqual(SUB, question.sub)
        self.assertEqual(YES, question.for_screen()["yes"])
        self.assertEqual(NO, question.for_screen()["no"])

    def test_a_recipe_on_record_is_never_a_question(self) -> None:
        # His own recipe asks for two tributes and one left.  Until block 10 that
        # was a question naming the difference; two snapshots ten minutes apart
        # cannot tell "one left" from "two left and one came back", so it is not
        # a difference anybody can trust.  A recipe on record with an ingredient
        # seen leaving is a forge, written down, and he is not asked.
        from compass.recipes import Input

        book = RecipeBook.load(self.root / "state")
        book.add(output_item_id=CONFLUX, output="Conflux", where="Mystic Forge",
                 inputs=[Input(WORLD, "Gift of the World", 1), Input(BAND, "Attuned Mist Band (Infused)", 1),
                         Input(TRIBUTE, "Mystic Tribute", 2), Input(CONQUERING, "Gift of Conquering", 1)])
        watch = a_watch(self.root, recipes_for=book.for_output)
        watch.look(self.before(), now=FIRST)
        seen = watch.look({CONFLUX: 1, 9: 250}, now=LATER)
        self.assertIsInstance(seen, Matched)
        self.assertEqual("Conflux", seen.item)
        self.assertEqual([], Questions.load(self.root / "state").questions)

    def test_it_names_what_left_in_that_interval_and_nothing_else(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        question = self.watch.look({CONFLUX: 1, 9: 250}, now=LATER)
        self.assertEqual({WORLD, BAND, TRIBUTE, CONQUERING}, {l.item_id for l in question.left})
        self.assertNotIn(9, {l.item_id for l in question.left}, "the mithril did not move")

    def test_something_arriving_with_nothing_leaving_is_not_a_forge(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        self.assertIsNone(self.watch.look({**self.before(), CONFLUX: 1}, now=LATER))

    def test_nobody_is_asked_about_mithril(self) -> None:
        self.watch.look({WORLD: 1}, now=FIRST)
        self.assertIsNone(self.watch.look({9: 250}, now=LATER),
                          "an ore arriving while a gift leaves is not worth a question")

    def test_a_project_goal_is_asked_about_whatever_its_rarity(self) -> None:
        watch = a_watch(self.root, goals=(BAND,))
        watch.look({WORLD: 1}, now=FIRST)
        question = watch.look({BAND: 1}, now=LATER)
        self.assertIsNotNone(question)
        self.assertEqual("Attuned Mist Band (Infused)", question.item)

    def test_a_legendary_bought_on_the_trading_post_is_not_asked_about(self) -> None:
        self.write_purchase(CONFLUX, LATER - _dt.timedelta(minutes=2))
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look({CONFLUX: 1, 9: 250}, now=LATER)
        self.assertIsInstance(seen, Quiet)
        self.assertIn("you bought it on the trading post", seen.because)
        self.assertEqual([], Questions.load(self.root / "state").questions)

    def test_a_purchase_two_days_old_still_silences_it(self) -> None:
        # The purchase and the collecting are two different days often enough:
        # he bought a Quip at 21:00 and took it out of the delivery box at 23:10,
        # and the ten minutes between two reads say nothing about either.
        self.write_purchase(CONFLUX, FIRST - _dt.timedelta(days=2))
        self.watch.look(self.before(), now=FIRST)
        self.assertIsInstance(self.watch.look({CONFLUX: 1, 9: 250}, now=LATER), Quiet)

    def test_a_purchase_older_than_a_fortnight_does_not_silence_it(self) -> None:
        self.write_purchase(CONFLUX, FIRST - _dt.timedelta(days=20))
        self.watch.look(self.before(), now=FIRST)
        question = self.watch.look({CONFLUX: 1, 9: 250}, now=LATER)
        self.assertIsNotNone(question)
        self.assertIn("Did you forge Conflux from these?", question.words)

    def test_the_last_look_is_remembered_so_one_event_is_asked_about_once(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        self.assertIsNotNone(self.watch.look({CONFLUX: 1, 9: 250}, now=LATER))
        again = self.watch.look({CONFLUX: 1, 9: 250}, now=LATER + _dt.timedelta(minutes=10))
        self.assertIsNone(again, "nothing changed between the second and third look")
        self.assertEqual(1, len(Questions.load(self.root / "state").questions))

    def test_the_recipes_own_inputs_are_what_is_written_down(self) -> None:
        book = RecipeBook.load(self.root / "state")
        from compass.recipes import Input

        book.add(output_item_id=CONFLUX, output="Conflux", where="Mystic Forge",
                 inputs=[Input(WORLD, "Gift of the World", 1), Input(TRIBUTE, "Mystic Tribute", 2)])
        watch = a_watch(self.root, recipes_for=book.for_output)
        watch.look(self.before(), now=FIRST)
        seen = watch.look({CONFLUX: 1, 9: 250}, now=LATER)
        self.assertIsInstance(seen, Matched)
        # Only the one seen leaving in the number the recipe asks for: one tribute
        # left where the recipe wants two, so it is not evidence of anything.
        self.assertEqual({WORLD}, {l.item_id for l in seen.left})

    def write_purchase(self, item_id: int, at: _dt.datetime) -> None:
        from compass.archive import SnapshotWriter

        writer = SnapshotWriter.start(self.root / "archive" / "market", "transactions", "t" * 32, at)
        writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
        writer.write_rows([{"kind": "history_buy", "id": 5, "item_id": item_id, "price": 100,
                            "quantity": 1, "created": at.isoformat(), "purchased": at.isoformat()}])
        writer.finish({"records": 1})


class WhatTheBandSaysTests(unittest.TestCase):
    def test_ten_is_the_fold(self) -> None:
        many = [Left(i, f"Thing {i}", 1) for i in range(1, 15)]
        said = name_list(many)
        self.assertIn("a Thing 10", said)
        self.assertTrue(said.endswith("and 4 more"), said)

    def test_a_number_is_said_when_more_than_one_left(self) -> None:
        self.assertEqual("3 Mystic Clover", name_list([Left(1, "Mystic Clover", 3)]))

    def test_the_words_are_the_boards_words(self) -> None:
        self.assertEqual("Seen on your account at 14:20", LEAD.format(clock="14:20"))
        self.assertEqual("{made} appeared, and {left} left. Did you forge {made} from these?", ASKS)
        self.assertEqual("Yes opens the recipe with these items filled in, for you to confirm or "
                         "correct before it is saved. No records nothing and does not ask again.", SUB)
        self.assertEqual("Yes, I forged it", YES)
        # Three buttons since 20 September, and a No is about the ITEM: "No, I
        # got it another way" means never ask about this one again (block 11,
        # section 10).
        from compass.forgewatch import LATER, WHAT_THEY_DO

        self.assertEqual("No, I got it another way", NO)
        self.assertEqual("Later", LATER)
        self.assertIn("never asks about this item again", WHAT_THEY_DO)
        self.assertIn("until the next time Compass opens", WHAT_THEY_DO)


class HisAnswerTests(unittest.TestCase):
    """Yes is a recipe; no is a no, and the event is never asked about again."""

    def setUp(self) -> None:
        from compass.graph import Graph
        from compass.server import AppState
        from compass.transactions import Ledger

        from tests.test_projects_plan import build_world

        self.root = temp_root()
        ref, market = build_world(self.root)
        self.state = AppState(make_settings(self.root))
        self.state.graph = Graph(ref, market, None, yours=RecipeBook.load(self.root / "state"))
        self.state.ledger = Ledger()
        self.state.loaded_at = LATER
        watch = a_watch(self.root)
        watch.look({WORLD: 1, TRIBUTE: 1}, now=FIRST)
        self.question = watch.look({CONFLUX: 1}, now=LATER)

    def test_the_band_shows_the_oldest_unanswered_question(self) -> None:
        shown = self.state.forge_question()
        self.assertEqual(self.question.id, shown["id"])
        self.assertIn("Did you forge Conflux from these?", shown["words"])

    def test_yes_on_its_own_records_nothing(self) -> None:
        # Yes opens the form; the form is what saves.  A yes with no recipe
        # behind it is a question still waiting, not a recipe.
        with self.assertRaises(ValueError):
            self.state.answer_forge_question({"id": self.question.id, "yes": True})
        self.assertFalse(RecipeBook.file(self.root / "state").exists())
        self.assertIsNotNone(self.state.forge_question(), "the band is still there")

    def test_the_form_he_confirmed_is_what_is_recorded(self) -> None:
        # He corrected it: one of the two was not an input, and the other was
        # two of them.  What is written down is what he confirmed, not what
        # Compass guessed.
        self.state.answer_forge_question({
            "id": self.question.id, "yes": True,
            "recipe": {"output_item_id": CONFLUX, "output_count": 1, "where": "Mystic Forge",
                       "inputs": [{"item_id": WORLD, "quantity": 2}]}})
        book = RecipeBook.load(self.root / "state")
        recipe = book.for_output(CONFLUX)[0]
        self.assertEqual(SEEN_AND_CONFIRMED, recipe.source)
        # The name is the item data's, not the question's: what is saved is an
        # item id, and the file says what that id is called.
        self.assertEqual([("Beryl Orb", 2)], [(i.name, i.quantity) for i in recipe.inputs])
        self.assertTrue(recipe.told_words.startswith("forged on 13 September at "))
        self.assertTrue(recipe.told_words.endswith(", you confirmed"))
        self.assertIsNone(self.state.forge_question(), "and the band is gone")

    def test_no_records_nothing_and_never_asks_again(self) -> None:
        self.state.answer_forge_question({"id": self.question.id, "yes": False})
        self.assertFalse(RecipeBook.file(self.root / "state").exists(), "nothing was written down")
        self.assertIsNone(self.state.forge_question())
        # The no itself is kept, so the same event cannot come back.
        queue = Questions.load(self.root / "state")
        self.assertEqual("no", queue.questions[0].answered)
        self.assertEqual([], queue.waiting)

    def test_answering_twice_changes_nothing(self) -> None:
        self.state.answer_forge_question({"id": self.question.id, "yes": False})
        again = self.state.answer_forge_question({
            "id": self.question.id, "yes": True,
            "recipe": {"output_item_id": CONFLUX, "where": "Mystic Forge",
                       "inputs": [{"item_id": WORLD, "quantity": 1}]}})
        self.assertEqual("no", again["already"])
        self.assertFalse(RecipeBook.file(self.root / "state").exists())

    def test_a_question_nobody_is_waiting_on_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.state.answer_forge_question({"id": "not a question", "yes": True})

    def test_they_queue_in_order_one_band_at_a_time(self) -> None:
        watch = a_watch(self.root)
        second = watch.look({TRIBUTE: 1}, now=LATER + _dt.timedelta(minutes=10))
        third = watch.look({CONQUERING: 1}, now=LATER + _dt.timedelta(minutes=20))
        self.assertIsNotNone(second)
        self.assertIsNotNone(third)
        for waiting in (self.question, second, third):
            self.assertEqual(waiting.id, self.state.forge_question()["id"],
                             "one band at a time, oldest first")
            self.state.answer_forge_question({"id": waiting.id, "yes": False})
        self.assertIsNone(self.state.forge_question(), "and then there is no band")


class WhatTheRecorderReadsTests(unittest.TestCase):
    def test_what_he_holds_is_the_bags_and_what_he_wears_is_not(self) -> None:
        # Block 10, section 1: what a character WEARS is no part of this watch.
        # A legendary worn out of the armory is in the armory's rows and in the
        # equipped ones at the same time, and counting both read as a forge on
        # every gear change.
        counts = counts_from([{"item_id": 1, "count": 2, "location": "bank"},
                              {"kind": "area", "area": "bank", "observed": True},
                              {"item_id": 1, "count": 1, "location": "materials"},
                              {"kind": "equipped", "item_id": 7, "count": 1, "character": "Babyrasta"}])
        self.assertEqual({1: 3}, counts)

    def test_the_armory_is_read_from_the_newest_snapshot_that_asked(self) -> None:
        from compass.archive import SnapshotWriter
        from compass.forgewatch import armory_counts

        root = temp_root()
        for at, rows in ((FIRST, [{"kind": "armory", "item_id": CONFLUX, "count": 1},
                                  {"kind": "area", "area": "armory", "observed": True}]),
                         (LATER, [{"kind": "wallet", "id": 1, "value": 5},
                                  {"kind": "area", "area": "wallet", "observed": True}])):
            writer = SnapshotWriter.start(root / "archive" / "market", "account", "a" * 32, at)
            writer.write_header({"kind": "account", "started_at": at.isoformat()})
            writer.write_rows(rows)
            writer.finish({"records": len(rows)})
        # The newest snapshot never asked about the armory; the one before it did.
        self.assertEqual({CONFLUX: 1}, armory_counts(root / "archive"))

    def test_the_last_counts_are_kept_in_a_file_he_can_read(self) -> None:
        root = temp_root()
        a_watch(root).look({CONFLUX: 1}, now=FIRST)
        held = json.loads((root / "state" / "recipes" / "last-seen.json").read_text(encoding="utf-8"))
        self.assertEqual({"1": 1}, held["counts"])
        self.assertEqual(FIRST.isoformat(), held["at"])
        self.assertIn("when the recorder last looked", held["what"])


class TheRecorderNoticesTests(unittest.TestCase):
    """The holdings cycle's new duty, driven through the real job.

    The recorder is the only thing that reads the account every ten minutes, so
    the comparison belongs there; this drives two real cycles and checks that the
    question reaches the file the window reads.
    """

    def setUp(self) -> None:
        from tests.test_market import MarketBase
        from tests.test_projects_plan import write_jsonl

        self.base = MarketBase("run")
        self.base.setUp()
        write_jsonl(Path(self.base.settings.reference.directory) / "api-items" / "items.jsonl", "items", [
            {"id": 777, "name": "Conflux", "type": "Trinket", "rarity": "Legendary", "level": 80,
             "vendor_value": 0, "flags": ["AccountBound"]},
            {"id": 2, "name": "Gift of the World", "type": "Trophy", "rarity": "Legendary", "level": 0,
             "vendor_value": 0, "flags": []},
            {"id": 19721, "name": "Glob of Ectoplasm", "type": "CraftingMaterial", "rarity": "Rare",
             "level": 0, "vendor_value": 24, "flags": []},
            {"id": 9, "name": "Mithril Ore", "type": "CraftingMaterial", "rarity": "Basic", "level": 0,
             "vendor_value": 8, "flags": []},
            {"id": 5, "name": "Pile of Crystalline Dust", "type": "CraftingMaterial", "rarity": "Rare",
             "level": 0, "vendor_value": 16, "flags": []},
        ])

    def test_two_cycles_with_a_legendary_arriving_write_the_question(self) -> None:
        from gw2api.testing import Stub

        recorder = self.base.recorder()
        first = recorder.run_job(recorder.jobs["holdings"])
        self.assertTrue(first.ok, first.error)
        state_dir = Path(self.base.settings.storage.state_directory)
        self.assertIsNone(Questions.load(state_dir).first(), "one look is not a comparison")

        # Ten minutes later: the gift and the ectoplasm have gone, and a legendary
        # is in the bank.
        self.base.clock.advance(seconds=600)
        self.base.transport.handle("/v2/account/bank", lambda c: Stub(body=[{"id": 777, "count": 1}]), instead=True)
        self.base.transport.handle("/v2/account/materials", lambda c: Stub(body=[]), instead=True)
        self.base.transport.handle("/v2/account/inventory", lambda c: Stub(body=[]), instead=True)
        self.base.transport.handle("/v2/characters?ids=", lambda c: Stub(body=[{
            "name": "Bearington", "profession": "Warrior", "race": "Norn", "level": 80,
            "crafting": [{"discipline": "Armorsmith", "rating": 500, "active": True}],
            "bags": [{"id": 8932, "size": 20, "inventory": [None]}]}]), instead=True)
        second = recorder.run_job(recorder.jobs["holdings"])
        self.assertTrue(second.ok, second.error)

        question = Questions.load(state_dir).first()
        self.assertIsNotNone(question, "the cycle noticed it")
        self.assertEqual("Conflux", question.item)
        self.assertIn("Gift of the World", question.words)
        self.assertIn("Did you forge Conflux from these?", question.words)

    def test_a_cycle_with_nothing_arriving_asks_nothing(self) -> None:
        recorder = self.base.recorder()
        recorder.run_job(recorder.jobs["holdings"])
        self.base.clock.advance(seconds=600)
        recorder.run_job(recorder.jobs["holdings"])
        self.assertIsNone(Questions.load(Path(self.base.settings.storage.state_directory)).first())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
