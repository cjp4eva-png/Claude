"""(Step 6, block 4, section 1.3) Compass stops asking what the data already knows.

Until now the forge watch asked about every legendary that arrived while things
left, even when a recipe for it was on record: the recipe only narrowed the list of
things it named.  From now on, when what left matches a recipe on record - his own,
the addon's, the API's or the wiki's - nothing is asked.  The forge is written into
his recipes file as "seen on your account, matched the known recipe", the step a
project was waiting on reads done, and the Command Center says it once.

A question is asked only when nothing on record matches, or when what left does not
match the recipe - and then it names the difference.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.forgewatch import ForgeWatch, Matched, Question, Questions, write_down
from compass.recipes import MATCHED_THE_RECIPE, Input, RecipeBook, forged_at, forged_words

from tests.compass_support import temp_root

DARKNESS, DUST, RUNESTONE, ECTO, ORE = 900, 101, 102, 103, 9
NAMES = {DARKNESS: ("Gift of Darkness", "Legendary"), DUST: ("Pile of Crystalline Dust", "Basic"),
         RUNESTONE: ("Mystic Runestone", "Fine"), ECTO: ("Glob of Ectoplasm", "Fine"),
         ORE: ("Mithril Ore", "Basic")}

FIRST = _dt.datetime(2026, 9, 17, 18, 16, tzinfo=_dt.timezone.utc)
LATER = _dt.datetime(2026, 9, 17, 18, 26, tzinfo=_dt.timezone.utc)


def the_recipe(dust: int = 250, runestones: int = 250, ectos: int = 250):  # noqa: ANN201
    return [Input(DUST, "Pile of Crystalline Dust", dust),
            Input(RUNESTONE, "Mystic Runestone", runestones),
            Input(ECTO, "Glob of Ectoplasm", ectos)]


class AForgeTheDataExplains(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.book = RecipeBook.load(self.state)
        self.book.add(output_item_id=DARKNESS, output="Gift of Darkness", where="Mystic Forge",
                      inputs=the_recipe(), now=FIRST - _dt.timedelta(days=3))
        self.watch = ForgeWatch(self.state, archive_root=self.root / "archive", names=NAMES,
                                recipes_for=self.book.for_output)

    def before(self) -> dict[int, int]:
        return {DUST: 250, RUNESTONE: 250, ECTO: 250, ORE: 1_000}

    def after(self, kept: dict[int, int] | None = None) -> dict[int, int]:
        """What the account holds after the forge, with anything he kept back."""
        return {DARKNESS: 1, ORE: 1_000, **(kept or {})}

    # -- the match ---------------------------------------------------------------

    def test_nothing_is_asked_when_the_recipe_explains_it(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look(self.after(), now=LATER)
        self.assertIsInstance(seen, Matched)
        self.assertEqual("Gift of Darkness", seen.item)
        self.assertEqual([], Questions.load(self.state).questions, "and nothing is waiting on him")

    def test_it_says_what_happened_in_his_words(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look(self.after(), now=LATER)
        self.assertEqual(f"Gift of Darkness forged at {_clock(LATER)}, matched the known recipe",
                         seen.words)

    def test_the_line_it_writes_carries_the_recipes_own_inputs_and_the_time(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look(self.after(), now=LATER)
        recipe = write_down(self.state, seen, now=LATER)
        self.assertEqual(MATCHED_THE_RECIPE, recipe.source)
        self.assertEqual(LATER.isoformat(), recipe.seen_at)
        self.assertEqual([(DUST, 250), (RUNESTONE, 250), (ECTO, 250)],
                         [(i.item_id, i.quantity) for i in recipe.inputs])
        again = RecipeBook.load(self.state)
        self.assertEqual(2, len(again.recipes), "his own recipe, and the forge that matched it")
        self.assertEqual({"Gift of Darkness": LATER.isoformat()}, forged_at(self.state))
        self.assertEqual(f"Gift of Darkness forged at {_clock(LATER)}, matched the known recipe",
                         forged_words([r for r in again.recipes
                                       if r.source == MATCHED_THE_RECIPE][0]))

    def test_more_than_the_recipe_asked_for_leaving_is_still_the_same_forge(self) -> None:
        # He sold two globs in the same ten minutes.  The recipe still explains it.
        self.watch.look({**self.before(), ECTO: 260}, now=FIRST)
        seen = self.watch.look(self.after(), now=LATER)
        self.assertIsInstance(seen, Matched)

    def test_two_forges_of_one_recipe_are_two_lines(self) -> None:
        self.watch.look(self.before(), now=FIRST)
        first = self.watch.look(self.after(), now=LATER)
        write_down(self.state, first, now=LATER)
        self.watch.look(self.before(), now=LATER + _dt.timedelta(minutes=10))
        second = self.watch.look(self.after(), now=LATER + _dt.timedelta(minutes=20))
        write_down(self.state, second, now=LATER + _dt.timedelta(minutes=20))
        matched = [r for r in RecipeBook.load(self.state).recipes if r.source == MATCHED_THE_RECIPE]
        self.assertEqual(2, len(matched), "each forge is a thing that happened, with its own time")

    # -- the near miss, which is not a miss any more ------------------------------

    def test_two_runestones_short_is_not_a_difference_worth_asking_about(self) -> None:
        # Block 10, section 1.  Until then this asked "the recipe says 250 Mystic
        # Runestone; 248 left".  Two snapshots ten minutes apart cannot tell 248
        # leaving from 250 leaving and 2 arriving, so the difference was never a
        # fact; the dust and the ectos left in full, and that is the forge.
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look(self.after({RUNESTONE: 2}), now=LATER)
        self.assertIsInstance(seen, Matched)
        self.assertEqual({DUST, ECTO}, {l.item_id for l in seen.left})
        self.assertEqual([], Questions.load(self.state).questions, "and nothing is waiting on him")

    def test_the_line_it_writes_names_every_ingredient_of_the_recipe(self) -> None:
        # Even the one that was not seen leaving: what is written down is the
        # recipe, not the difference between two reads.
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look(self.after({RUNESTONE: 2}), now=LATER)
        recipe = write_down(self.state, seen, now=LATER)
        self.assertEqual([(DUST, 250), (RUNESTONE, 250), (ECTO, 250)],
                         [(i.item_id, i.quantity) for i in recipe.inputs])
        self.assertEqual(["Pile of Crystalline Dust", "Mystic Runestone", "Glob of Ectoplasm"],
                         [i.name for i in recipe.inputs])

    def test_nothing_on_record_still_asks_about_everything_that_left(self) -> None:
        watch = ForgeWatch(self.state, archive_root=self.root / "archive", names=NAMES,
                           recipes_for=lambda item_id: ())
        watch.look(self.before(), now=FIRST)
        question = watch.look(self.after(), now=LATER)
        self.assertIsInstance(question, Question)
        self.assertFalse(question.from_recipe)
        self.assertEqual("", question.difference)
        self.assertEqual({DUST, RUNESTONE, ECTO}, {l.item_id for l in question.left})

    def test_an_ingredient_made_and_used_inside_the_window_is_still_the_same_forge(self) -> None:
        # The ectos never left the account: he crafted them in the same ten
        # minutes and spent them (his Mystic Motes went 0 to 0 while seventy-five
        # of them were made and used).  The dust and the runestones left in full,
        # so the recipe on record explains it and nobody is asked.
        self.watch.look(self.before(), now=FIRST)
        seen = self.watch.look({DARKNESS: 1, ECTO: 250, ORE: 1_000}, now=LATER)
        self.assertIsInstance(seen, Matched)
        self.assertEqual({DUST, RUNESTONE}, {l.item_id for l in seen.left})

    def test_a_recipe_none_of_whose_ingredients_left_is_not_a_forge(self) -> None:
        # Nothing of the recipe left at all: the data knows how the thing is made
        # and this was not it.  Nobody is asked and nothing is written.
        from compass.forgewatch import Quiet

        self.watch.look({**self.before(), 555: 3}, now=FIRST)
        seen = self.watch.look({DARKNESS: 1, DUST: 250, RUNESTONE: 250, ECTO: 250, ORE: 1_000},
                               now=LATER)
        self.assertIsInstance(seen, Quiet)
        self.assertIn("a recipe the data already knows makes it", seen.because)
        self.assertEqual([], Questions.load(self.state).questions)
        self.assertFalse(RecipeBook.file(self.state).read_text(encoding="utf-8").count("matched"),
                         "nothing was written down")


class TheQuietLineSaysItOnce(unittest.TestCase):
    def test_a_matched_forge_is_a_sentence_on_the_quiet_line(self) -> None:
        from compass.screens.command import quiet_line

        line = quiet_line(last_looked="2026-09-17T18:00:00+00:00", met=0, store=0,
                          forged=["Gift of Darkness forged at 18:26, matched the known recipe"])
        parts = {part["key"]: part for part in line["parts"]}
        self.assertIn("forged", parts)
        self.assertEqual("Gift of Darkness forged at 18:26, matched the known recipe",
                         parts["forged"]["words"])
        self.assertTrue(line["anything"])

    def test_with_no_forge_the_line_is_the_two_it_always_had(self) -> None:
        from compass.screens.command import quiet_line

        line = quiet_line(last_looked="2026-09-17T18:00:00+00:00")
        self.assertEqual(["watch", "gems"], [part["key"] for part in line["parts"]])
        self.assertFalse(line["anything"])

    def test_more_than_three_are_folded(self) -> None:
        from compass.screens.command import quiet_line

        line = quiet_line(forged=[f"Gift {n} forged at 18:26, matched the known recipe"
                                  for n in range(5)])
        said = [part for part in line["parts"] if part["key"] == "forged"][0]
        self.assertEqual(5, said["count"])
        self.assertIn("2 more", said["words"])


def _clock(at: _dt.datetime) -> str:
    return at.astimezone().strftime("%H:%M")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
