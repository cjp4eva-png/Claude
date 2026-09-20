"""(11) The forge band names the recipe's inputs when a recipe is on record.

On 15 September at 04:07 the band said "Gift of Janthir Wanderlust appeared, and
12 Piece of Unidentified Gear, 8 Janthiri Gear Box, 7 Piece of Common
Unidentified Gear, 4 Mistburned Barrens Adventure: Bronze, ... and 8 more left."
Eighteen kinds of thing, because he had crafted other gifts and opened bags in
the same ten minutes.  He made it from four: Gift of Lowland Shore, Gift of
Janthir Syntri, Gift of Mistburned Barrens and Gift of Bava Nisos - and the
Mystic Crafting addon has carried that recipe all along (Recipe 10469901).

"Recipes on record" was his own recorded recipes alone, so the addon's were
never asked.  Now both are - and from block 10, ArenaNet's own recipes and
anybody who sells the thing as well.

Two of the rules here changed with block 10, section 1, and this file follows
them: a recipe explains an arrival when **one** of its ingredients is seen
leaving in the number it asks for (two snapshots ten minutes apart cannot see an
ingredient made and used up between them), and a question already waiting that
the rule would not ask today is closed rather than re-named.

And from block 4, section 1.3, a recipe that explains the arrival answers the
question instead of narrowing it: this forge is written down as "seen on your
account, matched the known recipe" and he is never asked about it.
"""

from __future__ import annotations

import datetime as _dt
import sqlite3
import unittest
from pathlib import Path

from compass.forgewatch import (ForgeWatch, Matched, Question, Questions, Left, _inputs_of,
                                write_down)

from tests.compass_support import make_settings, temp_root

#: His own case, with the real item ids.
WANDERLUST = 104699
SHORE, SYNTRI, BARRENS, BAVA = 102929, 102958, 104313, 104896
#: Four of the fourteen other things that left in the same ten minutes.
GEAR, BOX, COMMON, BRONZE = 84731, 103016, 84479, 103739

NAMES = {WANDERLUST: ("Gift of Janthir Wanderlust", "Legendary"),
         SHORE: ("Gift of Lowland Shore", "Ascended"),
         SYNTRI: ("Gift of Janthir Syntri", "Ascended"),
         BARRENS: ("Gift of Mistburned Barrens", "Ascended"),
         BAVA: ("Gift of Bava Nisos", "Ascended"),
         GEAR: ("Piece of Unidentified Gear", "Basic"),
         BOX: ("Janthiri Gear Box", "Basic"),
         COMMON: ("Piece of Common Unidentified Gear", "Basic"),
         BRONZE: ("Mistburned Barrens Adventure: Bronze", "Basic")}

BEFORE = _dt.datetime(2026, 9, 15, 4, 0, tzinfo=_dt.timezone.utc)
AFTER = _dt.datetime(2026, 9, 15, 4, 7, tzinfo=_dt.timezone.utc)

#: What he held before the forge, and after it: the four gifts and the odds and
#: ends all went, one legendary came back.
HELD_BEFORE = {SHORE: 1, SYNTRI: 1, BARRENS: 1, BAVA: 1, GEAR: 12, BOX: 8, COMMON: 7, BRONZE: 4}
HELD_AFTER = {WANDERLUST: 1}


def addon_db(path: Path) -> Path:
    """The Mystic Crafting addon's shape, with his recipe in it.

    Two rows, so the test proves the right one is picked and not the only one:
    10469901 is the Wanderlust, 10469902 a forge recipe for the same output
    whose inputs did not all leave.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript("""
    CREATE TABLE Recipe (Id INTEGER PRIMARY KEY, Name TEXT, OutputItemId INTEGER,
                         OutputQuantity INTEGER, IsMysticForgeRecipe INTEGER);
    CREATE TABLE Ingredient (Id INTEGER PRIMARY KEY, RecipeId INTEGER, ItemId INTEGER,
                             Name TEXT, Quantity INTEGER, "Index" INTEGER);
    """)
    conn.executemany("INSERT INTO Recipe VALUES (?,?,?,?,?)", [
        (10469900, "Gift of Janthir Wanderlust (the other way)", WANDERLUST, 1, 1),
        (10469901, "Gift of Janthir Wanderlust", WANDERLUST, 1, 1),
    ])
    conn.executemany("INSERT INTO Ingredient VALUES (?,?,?,?,?,?)", [
        # The other way wants something that never left: it cannot explain this.
        (1, 10469900, 19721, "Glob of Ectoplasm", 250, 1),
        (2, 10469901, SHORE, "Gift of Lowland Shore", 1, 1),
        (3, 10469901, SYNTRI, "Gift of Janthir Syntri", 1, 2),
        (4, 10469901, BARRENS, "Gift of Mistburned Barrens", 1, 3),
        (5, 10469901, BAVA, "Gift of Bava Nisos", 1, 4),
    ])
    conn.commit()
    conn.close()
    return path


class TheAddonsRecipeIsOnRecordTests(unittest.TestCase):
    """His own recipes and the reference's, and a recipe only explains an
    arrival when every one of its inputs left."""

    def setUp(self) -> None:
        self.root = temp_root()
        from compass.graph.curated import MysticCraftingData

        addon_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        self.addon = MysticCraftingData.load(self.root / "reference")
        self.addCleanup(self.addon._conn.close)

    def a_watch(self, recipes_for=None):        # type: ignore[no-untyped-def]
        return ForgeWatch(self.root / "state", names=NAMES, goals=(),
                          archive_root=self.root / "archive", recipes_for=recipes_for)

    def test_the_four_gifts_explain_it_and_he_is_not_asked_at_all(self) -> None:
        """His own case, under the rule as it is now: the addon's recipe explains
        the arrival, so there is nothing to ask and nothing waiting on him."""
        watch = self.a_watch(self.addon.forge_recipes)
        watch.look(HELD_BEFORE, now=BEFORE)
        seen = watch.look(HELD_AFTER, now=AFTER)
        self.assertIsInstance(seen, Matched)
        self.assertEqual("Gift of Janthir Wanderlust", seen.item)
        self.assertIn("matched the known recipe", seen.words)
        self.assertEqual([], Questions.load(self.root / "state").questions)

    def test_they_are_named_in_the_recipes_own_order(self) -> None:
        watch = self.a_watch(self.addon.forge_recipes)
        watch.look(HELD_BEFORE, now=BEFORE)
        seen = watch.look(HELD_AFTER, now=AFTER)
        self.assertEqual([SHORE, SYNTRI, BARRENS, BAVA], [l.item_id for l in seen.left])

    def test_the_line_it_writes_down_carries_exactly_those_four_rows(self) -> None:
        watch = self.a_watch(self.addon.forge_recipes)
        watch.look(HELD_BEFORE, now=BEFORE)
        seen = watch.look(HELD_AFTER, now=AFTER)
        recipe = write_down(self.root / "state", seen, now=AFTER)
        self.assertEqual(
            [{"item_id": SHORE, "name": "Gift of Lowland Shore", "quantity": 1},
             {"item_id": SYNTRI, "name": "Gift of Janthir Syntri", "quantity": 1},
             {"item_id": BARRENS, "name": "Gift of Mistburned Barrens", "quantity": 1},
             {"item_id": BAVA, "name": "Gift of Bava Nisos", "quantity": 1}],
            [i.to_dict() for i in recipe.inputs])

    def test_a_made_up_arrival_with_no_recipe_on_record_lists_everything_that_left(self) -> None:
        """The block's second truth, and the behaviour that must not change: with
        nothing on record, the band still names all of it, biggest first."""
        watch = self.a_watch(self.addon.forge_recipes)
        made_up = 104698                          # no recipe anywhere for this one
        watch.names[made_up] = ("Gift of Nowhere At All", "Legendary")
        watch.look(HELD_BEFORE, now=BEFORE)
        question = watch.look({made_up: 1}, now=AFTER)
        self.assertIsNotNone(question)
        self.assertFalse(question.from_recipe)
        self.assertEqual({SHORE, SYNTRI, BARRENS, BAVA, GEAR, BOX, COMMON, BRONZE},
                         {l.item_id for l in question.left})
        self.assertEqual([GEAR, BOX, COMMON, BRONZE],
                         [l.item_id for l in question.left][:4], "biggest first")

    def test_a_recipe_is_explained_by_the_ingredients_that_did_leave(self) -> None:
        """Block 10, section 1: he never held the fourth gift in this read, but
        three of the four left in full and that is what a forge looks like from
        outside.  Until then this was a question about eighteen kinds of thing."""
        watch = self.a_watch(self.addon.forge_recipes)
        short = dict(HELD_BEFORE)
        short.pop(BAVA)                           # the fourth gift is not in this read
        watch.look(short, now=BEFORE)
        seen = watch.look(HELD_AFTER, now=AFTER)
        self.assertIsInstance(seen, Matched)
        self.assertEqual([SHORE, SYNTRI, BARRENS], [l.item_id for l in seen.left])

    def test_a_recipe_none_of_whose_ingredients_left_explains_nothing(self) -> None:
        """And then nobody is asked either: the data knows how the thing is made
        and this was not it."""
        from compass.forgewatch import Quiet

        watch = self.a_watch(self.addon.forge_recipes)
        watch.look({GEAR: 12, BOX: 8}, now=BEFORE)
        seen = watch.look({WANDERLUST: 1}, now=AFTER)
        self.assertIsInstance(seen, Quiet)
        self.assertIn("a recipe the data already knows makes it", seen.because)
        self.assertEqual([], Questions.load(self.root / "state").questions)

    def test_his_own_recipes_still_come_first(self) -> None:
        from compass.recipes import Input, RecipeBook

        book = RecipeBook.load(self.root / "state")
        book.add(output_item_id=WANDERLUST, output="Gift of Janthir Wanderlust",
                 where="Mystic Forge",
                 inputs=[Input(BAVA, "Gift of Bava Nisos", 1), Input(SHORE, "Gift of Lowland Shore", 1),
                         Input(BARRENS, "Gift of Mistburned Barrens", 1),
                         Input(SYNTRI, "Gift of Janthir Syntri", 1)])

        def on_record(item_id):                   # type: ignore[no-untyped-def]
            return tuple(book.for_output(item_id)) + tuple(self.addon.forge_recipes(item_id))

        watch = self.a_watch(on_record)
        watch.look(HELD_BEFORE, now=BEFORE)
        seen = watch.look(HELD_AFTER, now=AFTER)
        self.assertEqual([BAVA, SHORE, BARRENS, SYNTRI], [l.item_id for l in seen.left],
                         "the order he wrote down, not the addon's")
        self.assertEqual("your own recipe", seen.whose)

    def test_both_kinds_of_recipe_have_their_inputs_read(self) -> None:
        """His are ``inputs``; the addon's are ``ingredients``.  One reader."""
        from compass.recipes import Input, RecipeBook

        book = RecipeBook.load(self.root / "state")
        book.add(output_item_id=WANDERLUST, output="Gift of Janthir Wanderlust",
                 where="Mystic Forge", inputs=[Input(SHORE, "Gift of Lowland Shore", 1)])
        mine = book.for_output(WANDERLUST)[0]
        theirs = [r for r in self.addon.forge_recipes(WANDERLUST) if r.id == 10469901][0]
        self.assertEqual([SHORE], [int(i.item_id) for i in _inputs_of(mine)])
        self.assertEqual([SHORE, SYNTRI, BARRENS, BAVA], [int(i.item_id) for i in _inputs_of(theirs)])
        self.assertEqual((), _inputs_of(object()), "something with neither is no recipe at all")


class TheQuestionAlreadyWaitingIsClosedTests(unittest.TestCase):
    """His question was asked at 04:07 under the old rule.  The rule changed
    under it, and a question the rule would not ask today is not one he should
    have to answer: it is closed with the reason and never shown again (block
    10, section 1)."""

    def setUp(self) -> None:
        self.root = temp_root()
        from compass.graph.curated import MysticCraftingData

        addon_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        self.addon = MysticCraftingData.load(self.root / "reference")
        self.addCleanup(self.addon._conn.close)
        self.watch = ForgeWatch(self.root / "state", names=NAMES, goals=(),
                                archive_root=self.root / "archive",
                                recipes_for=self.addon.forge_recipes)

    def his_question(self, **over):               # type: ignore[no-untyped-def]
        """The shape his seen-questions.json holds: eighteen kinds of thing named,
        from_recipe false."""
        left = [Left(GEAR, "Piece of Unidentified Gear", 12), Left(BOX, "Janthiri Gear Box", 8),
                Left(COMMON, "Piece of Common Unidentified Gear", 7),
                Left(BRONZE, "Mistburned Barrens Adventure: Bronze", 4),
                Left(SHORE, "Gift of Lowland Shore", 1), Left(SYNTRI, "Gift of Janthir Syntri", 1),
                Left(BARRENS, "Gift of Mistburned Barrens", 1), Left(BAVA, "Gift of Bava Nisos", 1)]
        row = {"id": "f1", "item_id": WANDERLUST, "item": "Gift of Janthir Wanderlust",
               "seen_at": AFTER.isoformat(), "left": left, "from_recipe": False}
        row.update(over)
        return Question(**row)                    # type: ignore[arg-type]

    def test_a_recipe_on_record_closes_it(self) -> None:
        question = self.his_question()
        self.assertEqual("a recipe on record makes it",
                         self.watch.not_asked_any_more(question))

    def test_a_seller_closes_it_too(self) -> None:
        watch = ForgeWatch(self.root / "state", names=NAMES, archive_root=self.root / "archive",
                           sold_for=lambda item_id: ("Historian Meliza",))
        self.assertEqual("Historian Meliza sells it",
                         watch.not_asked_any_more(self.his_question()))

    def test_one_he_has_answered_is_left_alone(self) -> None:
        self.assertEqual("", self.watch.not_asked_any_more(self.his_question(answered="no")))

    def test_one_the_rule_would_still_ask_is_left_as_it_was(self) -> None:
        question = self.his_question(item_id=104698, item="Gift of Nowhere At All")
        self.assertEqual("", self.watch.not_asked_any_more(question))
        self.assertEqual(8, len(question.left), "nothing was taken away from it")

    def test_the_holdings_cycle_does_it_and_writes_the_file(self) -> None:
        """It happens where the block says: at the next holdings cycle, on the
        queue as it stands, and the file it wrote is the file he will read."""
        from compass.market import MarketRecorder

        questions = Questions(path=Questions.file(self.root / "state"))
        questions.add(self.his_question())

        job = MarketRecorder.__new__(MarketRecorder)
        job.log = _Quiet()
        job._close_the_ones_nobody_asks(self.watch, self.root / "state")

        again = Questions.load(self.root / "state")
        self.assertEqual([], again.waiting, "nothing is waiting on him any more")
        self.assertIsNone(again.first(), "and the band has nothing to show")
        self.assertEqual("a recipe on record makes it", again.questions[0].not_asked_any_more)


class RecipesOnRecordTests(unittest.TestCase):
    """What the holdings cycle hands the forge watch: his book and the addon's
    database, on one thread, opened for the look and closed after it."""

    def setUp(self) -> None:
        self.root = temp_root()
        addon_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        from compass.market import MarketRecorder

        self.job = MarketRecorder.__new__(MarketRecorder)
        self.job.settings = make_settings(self.root)
        self.job.log = _Quiet()

    def test_it_hands_over_who_sells_it_as_well(self) -> None:
        """Block 10, section 1: the second callable, from the same look."""
        with self.job._ways_on_record(self.root / "state") as (_on_record, sold_by):
            self.assertEqual((), sold_by(WANDERLUST), "nobody sells a gift he forged")

    def test_it_hands_over_his_recipes_and_the_addons(self) -> None:
        from compass.recipes import Input, RecipeBook

        book = RecipeBook.load(self.root / "state")
        book.add(output_item_id=WANDERLUST, output="Gift of Janthir Wanderlust",
                 where="Mystic Forge", inputs=[Input(SHORE, "Gift of Lowland Shore", 1)])
        with self.job._ways_on_record(self.root / "state") as (on_record, _sold_by):
            found = on_record(WANDERLUST)
        self.assertEqual([SHORE], [int(i.item_id) for i in _inputs_of(found[0])],
                         "his own recipe first")
        self.assertIn([SHORE, SYNTRI, BARRENS, BAVA],
                      [[int(i.item_id) for i in _inputs_of(r)] for r in found[1:]])

    def test_the_addons_connection_is_closed_when_the_look_is_over(self) -> None:
        """One connection, opened for the look and closed after it: that library
        is only safe on the thread that opened it, and the holdings cycle is not
        the only thread in this process."""
        from compass.graph import curated

        opened = []
        real = curated.MysticCraftingData.load

        def watched(reference_dir):               # type: ignore[no-untyped-def]
            addon = real(reference_dir)
            opened.append(addon)
            return addon

        curated.MysticCraftingData.load = staticmethod(watched)
        try:
            with self.job._ways_on_record(self.root / "state") as (on_record, _sold_by):
                on_record(WANDERLUST)
                self.assertEqual(1, len(opened), "one connection, not one per lookup")
                self.assertTrue(opened[0]._conn.execute("SELECT 1").fetchone())
        finally:
            curated.MysticCraftingData.load = real
        with self.assertRaises(sqlite3.ProgrammingError):
            opened[0]._conn.execute("SELECT 1")

    def test_with_no_addon_database_his_own_recipes_still_count(self) -> None:
        """A reference folder without the addon is not a failure: his own book is
        still on record, and the band falls back to naming everything that left."""
        (self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db").unlink()
        from compass.recipes import Input, RecipeBook

        book = RecipeBook.load(self.root / "state")
        book.add(output_item_id=WANDERLUST, output="Gift of Janthir Wanderlust",
                 where="Mystic Forge", inputs=[Input(SHORE, "Gift of Lowland Shore", 1)])
        with self.job._ways_on_record(self.root / "state") as (on_record, _sold_by):
            self.assertEqual(1, len(on_record(WANDERLUST)))
            self.assertEqual((), on_record(19721), "and nothing is invented for the rest")

    def test_an_addon_that_will_not_open_leaves_his_own_recipes_standing(self) -> None:
        """It says so in the log rather than taking the whole cycle down."""
        from compass.graph import curated

        def broken(reference_dir):                # type: ignore[no-untyped-def]
            raise sqlite3.DatabaseError("file is not a database")

        real = curated.MysticCraftingData.load
        curated.MysticCraftingData.load = staticmethod(broken)
        try:
            with self.job._ways_on_record(self.root / "state") as (on_record, _sold_by):
                self.assertEqual((), on_record(WANDERLUST))
        finally:
            curated.MysticCraftingData.load = real
        self.assertTrue(self.job.log.warnings, "and it says why the addon's are missing")


class _Quiet:
    """A log that remembers its warnings and says nothing."""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def info(self, *args, **kwargs) -> None:      # type: ignore[no-untyped-def]
        pass

    def warning(self, *args, **kwargs) -> None:   # type: ignore[no-untyped-def]
        self.warnings.append(str(args))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
