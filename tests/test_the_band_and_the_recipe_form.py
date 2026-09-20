"""(Block 11, section 10) The band's three answers, and a recipe paid for in karma.

His ruling of 20 September: three buttons, not two.

``Yes, I forged it``
    As it always was: the recipe form opens filled in, and what he saves is his.
``No, I got it another way``
    Records nothing about how it is made, and never asks about THAT ITEM again -
    not this ten minutes, not next month.  Before today a No was about the event
    alone, so the same legendary arriving again asked again.
``Later``
    Not an answer.  The band goes away so it is not on every screen while he
    plays, and the question comes back the next time Compass opens.  Nothing is
    written down, which is exactly why a restart brings it back.

And the recipe form's ingredient list now offers the wallet's currencies beside
the items, because a recipe can cost 35,000 Karma the way ArenaNet's own
Amalgamated Rift Essence does.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.account import AccountState, AreaStatus
from compass.forgewatch import ANOTHER_WAY, LATER, NO, WHAT_THEY_DO, YES, Question, Questions
from compass.graph import Graph
from compass.graph.loaders import ReferenceData
from compass.projects import PlanBuilder, Project
from compass.recipes import MYSTIC_FORGE, YOU_TOLD_ME, Input, RecipeBook

from tests.compass_support import temp_root
from tests.test_projects_plan import NOW, build_world, write_jsonl

SEEN_AT = _dt.datetime(2026, 9, 20, 11, 5, tzinfo=_dt.timezone.utc).isoformat()

#: The clover of the other recipe tests, and the two things the test world
#: prices.  Karma is currency 2, the game's own id for it - the same number the
#: real currency list carries.
CLOVER, ORB, CRYSTAL, KARMA = 1, 2, 3, 2
#: Vision is made from three clovers: it is here so a recipe of his can be seen
#: one step down from the thing being planned.
VISION = 6


def a_question(queue: Questions, item_id: int = CLOVER, item: str = "Mystic Clover") -> Question:
    question = Question(id=f"q{item_id}-{len(queue.questions)}", item_id=item_id, item=item,
                        seen_at=SEEN_AT)
    queue.questions.append(question)
    queue.save()
    return question


class TheThreeAnswersTests(unittest.TestCase):
    """The words, and what each answer does to the queue on disk."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.state.mkdir(parents=True, exist_ok=True)

    def queue(self) -> Questions:
        return Questions.load(self.state)

    def test_the_three_buttons_say_what_they_do(self) -> None:
        self.assertEqual("Yes, I forged it", YES)
        self.assertEqual("No, I got it another way", NO)
        self.assertEqual("Later", LATER)
        self.assertIn("never asks about this item again", WHAT_THEY_DO)
        self.assertIn("until the next time Compass opens", WHAT_THEY_DO)

    def test_another_way_closes_the_question_and_records_no_recipe(self) -> None:
        queue = self.queue()
        asked = a_question(queue)
        queue.got_it_another_way(asked.item_id, asked.id)
        self.assertEqual([], queue.waiting)
        self.assertEqual(ANOTHER_WAY, queue.get(asked.id).not_asked_any_more)
        # Nothing about how it is made: he has just said Compass does not know.
        self.assertFalse(RecipeBook.file(self.state).is_file(),
                         "a No writes no recipe at all")

    def test_the_same_item_is_never_asked_about_again_across_restarts(self) -> None:
        queue = self.queue()
        asked = a_question(queue)
        queue.got_it_another_way(asked.item_id, asked.id)

        # A new day, a new run of Compass, the same legendary arriving again.
        later = self.queue()
        self.assertEqual({CLOVER}, later.never_ask, "it is on the file, not only in memory")
        a_question(later, CLOVER, "Mystic Clover")
        self.assertEqual([], later.waiting, "the item, not the event: it is not asked again")

        # And again, from disk once more.
        third = self.queue()
        self.assertEqual([], third.waiting)
        # Another item is still asked about: it is this one he settled.
        a_question(third, 4242, "Gift of Battle")
        self.assertEqual(["Gift of Battle"], [q.item for q in third.waiting])

    def test_the_file_says_which_items_he_settled(self) -> None:
        queue = self.queue()
        asked = a_question(queue)
        queue.got_it_another_way(asked.item_id, asked.id)
        written = json.loads(Questions.file(self.state).read_text(encoding="utf-8"))
        self.assertEqual([CLOVER], written["never_ask"])
        self.assertIn("questions", written, "it is a field of the questions file, not a new file")


class LaterComesBackTests(unittest.TestCase):
    """Later hides the band for this run of Compass and nothing more."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.queue = Questions.load(self.state)
        self.asked = a_question(self.queue)

    def a_window(self):
        """A stand-in for the running window: what it holds while it is open."""

        class Window:
            def __init__(self) -> None:
                self.later: set[str] = set()

            def band(self, queue: Questions):
                waiting = [q for q in queue.waiting if q.id not in self.later]
                return waiting[0] if waiting else None

        return Window()

    def test_later_takes_the_band_off_the_screen(self) -> None:
        window = self.a_window()
        self.assertIsNotNone(window.band(self.queue))
        window.later.add(self.asked.id)
        self.assertIsNone(window.band(self.queue), "the band is gone while he plays")

    def test_nothing_is_written_down_so_the_next_open_asks_again(self) -> None:
        window = self.a_window()
        window.later.add(self.asked.id)
        again = Questions.load(self.state)
        self.assertEqual([self.asked.id], [q.id for q in again.waiting],
                         "the question is untouched on disk")
        self.assertEqual(set(), again.never_ask)
        self.assertIsNotNone(self.a_window().band(again), "the next open asks it again")


class ARecipeThatCostsKarmaTests(unittest.TestCase):
    """A recipe of his with a currency in it plans and prices like ArenaNet's own."""

    def setUp(self) -> None:
        self.root = temp_root()
        _, self.market = build_world(self.root)
        # The test world knows only Coin; this one knows karma too, as the game
        # does, so a currency ingredient has a name to be called by.
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                    [{"id": 1, "name": "Coin", "order": 1},
                     {"id": KARMA, "name": "Karma", "order": 2}])
        self.ref = ReferenceData.load(self.root / "reference")
        self.book = RecipeBook.load(self.root / "state")
        self.book.add(output_item_id=CLOVER, output="Mystic Clover",
                      inputs=[Input(ORB, "Beryl Orb", 2),
                              Input(0, "Karma", 35000, KARMA)],
                      where=MYSTIC_FORGE, now=NOW)

    def an_account(self, karma: int) -> AccountState:
        account = AccountState(wallet={KARMA: karma})
        account.areas["wallet"] = AreaStatus("wallet", True)
        return account

    def a_graph(self, karma: int = 100000) -> Graph:
        return Graph(self.ref, self.market, self.an_account(karma), yours=self.book,
                     currency_overrides={"karma": 0.02})

    def test_the_currency_is_written_down_and_read_back(self) -> None:
        again = RecipeBook.load(self.root / "state").for_output(CLOVER)[0]
        karma = [i for i in again.inputs if i.is_currency]
        self.assertEqual([(KARMA, "Karma", 35000)],
                         [(i.currency_id, i.name, i.quantity) for i in karma])
        self.assertEqual("2 Beryl Orb, 35,000 Karma", again.ingredients_said)

    def test_the_line_of_his_file_carries_the_currency(self) -> None:
        line = [json.loads(l) for l in
                RecipeBook.file(self.root / "state").read_text(encoding="utf-8").splitlines()
                if '"kind": "recipe"' in l][0]
        self.assertEqual([{"item_id": ORB, "name": "Beryl Orb", "quantity": 2},
                          {"item_id": 0, "name": "Karma", "quantity": 35000, "currency_id": KARMA}],
                         line["inputs"])

    def test_it_is_planned_and_priced_like_arenanets_own(self) -> None:
        result = self.a_graph().cost(self.ref.items[CLOVER], 1)
        self.assertEqual("forge", result.method)
        step = result.steps[0]
        karma = [c for c in step.children if c.name == "Karma"]
        self.assertEqual(1, len(karma), "the currency is a child of the row, like an item")
        self.assertEqual(35000, karma[0].quantity)
        self.assertIn("paid from your wallet", karma[0].note)
        self.assertEqual(35000, karma[0].have, "the wallet covers it")
        self.assertEqual(0, karma[0].total, "karma is not bought with gold")
        self.assertTrue(karma[0].opportunity, "what those 35,000 would have earned is counted")

    def test_what_the_wallet_cannot_cover_stops_the_row(self) -> None:
        result = self.a_graph(karma=10000).cost(self.ref.items[CLOVER], 1)
        karma = [c for c in result.steps[0].children if c.name == "Karma"][0]
        self.assertEqual(10000, karma.have)
        self.assertEqual("short of Karma: needs 35,000, you have 10,000 - earn the rest in game",
                         karma.blocked)
        self.assertIn("the other 25,000 cannot be bought with gold", karma.note)

    def test_the_row_says_what_goes_in_each_time(self) -> None:
        step = self.a_graph().cost(self.ref.items[CLOVER], 1).steps[0]
        self.assertIn(("Karma", 35000), step.each_run,
                      "the recipe on the row names the karma, as it names the orbs")

    def test_the_chip_says_it_is_his_wherever_the_recipe_is_used(self) -> None:
        # Vision is three clovers, so his clover recipe is a step UNDER the
        # thing being planned.  On his own data that row read "at a Mystic
        # Forge: 1 Essence of Carnage + 35,000 Karma" with no chip at all: every
        # place that rebuilds a child step copied the note and the recipe and
        # left whose recipe it was behind (block 11, section 10).
        plan = PlanBuilder(graph=self.a_graph()).build(Project(name="Vision", item_id=VISION))
        clover = next(l for l in plan.lines if l.step == "Mystic Clover")
        self.assertEqual(f"{YOU_TOLD_ME} · 11 September", clover.told_by)
        self.assertIn(f"[{YOU_TOLD_ME}", clover.cells()["how"], "the printed plan says it too")
        self.assertIn("Karma", clover.how)

    def test_the_same_recipe_twice_is_still_one_recipe(self) -> None:
        book = RecipeBook.load(self.root / "state")
        book.add(output_item_id=CLOVER, output="Mystic Clover",
                 inputs=[Input(ORB, "Beryl Orb", 2), Input(0, "Karma", 35000, KARMA)],
                 where=MYSTIC_FORGE, now=NOW)
        self.assertEqual(1, len(RecipeBook.load(self.root / "state")))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
