"""Golden questions: the facts the data must still answer.

These test the purpose rather than the plumbing.  A count can hold while the
answer it was supposed to support changes: the acquisition pull kept its row
count exactly while being filed under the wrong page, and could not say who sells
a Mystic Clover at all.
"""

from __future__ import annotations

import unittest
from unittest import mock

from compass.account import Holding
from compass.contracts import ask_all, load_questions
from compass.contracts.golden import ASKERS, Question


class TheQuestionsAreWrittenDownTests(unittest.TestCase):
    def test_every_question_has_an_answer_and_a_source(self) -> None:
        questions = load_questions()
        self.assertGreaterEqual(len(questions), 7, "the seven the owner seeded, at least")
        for question in questions:
            self.assertTrue(question.asks.endswith("?"), f"{question.id} asks a question")
            self.assertTrue(question.answer, f"{question.id} records the answer")
            self.assertTrue(question.source, f"{question.id} says where the answer comes from")

    def test_every_question_has_code_that_asks_it(self) -> None:
        for question in load_questions():
            self.assertIn(question.id, ASKERS, f"nothing asks {question.id}")

    def test_nothing_asks_a_question_that_is_not_written_down(self) -> None:
        written = {q.id for q in load_questions()}
        for asked in ASKERS:
            self.assertIn(asked, written, f"{asked} is asked but not written down")

    def test_the_ones_needing_the_pending_load_say_so(self) -> None:
        pending = {q.id for q in load_questions() if q.after_adoption}
        self.assertEqual({"gift-of-battle-reward-track", "mystic-clover-magnetite-vendor",
                          "battle-master-offer-is-historical",
                          "conflux-is-made-in-the-forge",
                          "meditation-logbook-forge-recipe",
                          "held-inputs-stay-on-the-plan",
                          "elegy-mosaics-coalescence-needs", "which-mist-band-conflux-uses",
                          "nothing-in-coalescence-is-blocked", "coalescence-collections",
                          "no-developer-text-on-any-line",
                          "the-newest-legendary-weapons",
                          "storm-wizard-acquisition-sentence",
                          "waypoint-icon-is-the-games-own",
                          "mistlock-sanctuary-is-drawn-by-the-service",
                          "eternitys-garden-is-drawn-on-its-picture"}, pending)


class AskingThemTests(unittest.TestCase):
    """Each asker against data that should pass, and data that should not."""

    def test_the_gift_of_exploration_answer_is_two_per_completion(self) -> None:
        from compass.projects import Earned, EarnedTable
        ok = ask_all({"earned": EarnedTable.seeded()},
                     questions=[q for q in load_questions() if q.id == "gift-of-exploration-gives-two"])
        self.assertTrue(ok[0].ok, ok[0].got)
        wrong = EarnedTable([Earned(item="Gift of Exploration", activity="world completion", gives=1)])
        bad = ask_all({"earned": wrong},
                      questions=[q for q in load_questions() if q.id == "gift-of-exploration-gives-two"])
        self.assertFalse(bad[0].ok, "one per completion would double the time and must fail")

    def test_advanced_logistics_is_the_fifth_tier_and_level_four_means_owned(self) -> None:
        from compass.account import AccountState, AreaStatus
        masteries = {4: {"id": 4, "name": "Pact Commander", "region": "Tyria", "levels": [
            {"name": "Pact Mentor"}, {"name": "Productive Downtime"}, {"name": "Supply Line Management"},
            {"name": "Noblesse Oblige"}, {"name": "Advanced Logistics"}]}}
        account = AccountState()
        account.areas["masteries"] = AreaStatus("masteries", True)
        account.masteries[4] = 4
        question = [q for q in load_questions() if q.id == "advanced-logistics-tier"]
        answer = ask_all({"masteries": masteries, "account": account}, questions=question)[0]
        self.assertTrue(answer.ok, answer.got)
        self.assertIn("tier 5", answer.got)
        account.masteries[4] = 3                       # the fourth tier trained, not the fifth
        self.assertFalse(ask_all({"masteries": masteries, "account": account}, questions=question)[0].ok)

    def test_hero_points_answering_for_real_would_fail_the_question(self) -> None:
        from compass.account import AccountState, AreaStatus
        question = [q for q in load_questions() if q.id == "hero-points-unknown"]
        account = AccountState()
        account.areas["hero_points"] = AreaStatus("hero_points", True)
        account.hero_points = {"Ana": set(), "Bo": set()}
        self.assertTrue(ask_all({"account": account}, questions=question)[0].ok)
        account.hero_points = {"Ana": {"0-1"}}
        answer = ask_all({"account": account}, questions=question)[0]
        self.assertFalse(answer.ok)
        self.assertIn("needs rewriting", answer.got, "the API starting to answer is news, not a pass")

    def test_the_reward_track_answer_needs_the_number_forty(self) -> None:
        from compass.projects import Fact, RequirementData
        question = [q for q in load_questions() if q.id == "gift-of-battle-reward-track"]
        good = RequirementData([Fact(page="Gift of Battle", property="Contains item in reward track",
                                     value="Gift of Battle", group="acquisition", pulled_at="t",
                                     extra={"Has reward track item number": ["40"],
                                            "Has reward track item game mode": ["WvW"]})])
        answer = ask_all({"requirements": good}, questions=question, include_pending=True)[0]
        self.assertTrue(answer.ok, answer.got)
        self.assertIn("40", answer.got)
        empty = RequirementData([Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                                      group="acquisition", pulled_at="t")])
        self.assertFalse(ask_all({"requirements": empty}, questions=question, include_pending=True)[0].ok)

    def test_the_mystic_clover_answer_needs_a_magnetite_vendor(self) -> None:
        from compass.projects import Fact, RequirementData
        question = [q for q in load_questions() if q.id == "mystic-clover-magnetite-vendor"]
        good = RequirementData([Fact(page="Mystic Clover", property="Sells item", value="Mystic Clover",
                                     group="acquisition", pulled_at="t",
                                     extra={"Has vendor": ["Scholar Glenna"],
                                            "Has item cost": ["150 Magnetite Shards"]})])
        answer = ask_all({"requirements": good}, questions=question, include_pending=True)[0]
        self.assertTrue(answer.ok, answer.got)
        # The old pull filed this under the vendor, so the item could not be asked.
        mis_keyed = RequirementData([Fact(page="Scholar Glenna#vendor1", property="Has vendor",
                                          value="Scholar Glenna", group="acquisition", pulled_at="t")])
        self.assertFalse(ask_all({"requirements": mis_keyed}, questions=question, include_pending=True)[0].ok)

    def test_a_historical_offer_is_answered_as_closed_and_a_live_one_fails(self) -> None:
        from compass.projects import Fact, RequirementData
        question = [q for q in load_questions() if q.id == "battle-master-offer-is-historical"]
        closed = RequirementData([Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                                       group="acquisition", pulled_at="t",
                                       extra={"Has vendor": ["Battle Master"],
                                              "Has availability": ["Historical"], "Is historical": ["t"]})])
        answer = ask_all({"requirements": closed}, questions=question, include_pending=True)[0]
        self.assertTrue(answer.ok, answer.got)
        self.assertIn("historical", answer.got)

        # The same offer without the marking is the bug this question exists for.
        live = RequirementData([Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                                     group="acquisition", pulled_at="t",
                                     extra={"Has vendor": ["Battle Master"]})])
        bad = ask_all({"requirements": live}, questions=question, include_pending=True)[0]
        self.assertFalse(bad.ok)
        self.assertIn("removed in 2016", bad.got)

    def test_a_question_waiting_on_a_load_is_reported_not_hidden(self) -> None:
        answers = ask_all({}, questions=[q for q in load_questions() if q.after_adoption])
        for answer in answers:
            self.assertEqual("waiting", answer.state)
            self.assertIn("not adopted", answer.skipped)


class TheAuroraDisagreementTests(unittest.TestCase):
    def test_the_recorded_answer_says_it_differs_from_the_brief(self) -> None:
        # The brief said Aurora's recipe needs a Gift of Aurora. No item of that
        # name exists, and Aurora has no crafting recipe at all. Recorded as
        # measured, with the disagreement written down rather than smoothed over.
        question = next(q for q in load_questions() if q.id == "aurora-recipe-ingredients")
        self.assertTrue(question.disagrees_with_the_brief)
        self.assertIn("Gift of Aurora", question.disagrees_with_the_brief)
        for part in ("Spark of Sentience", "Mystic Tribute", "Gift of Sentience", "Gift of Draconic Mastery"):
            self.assertIn(part, question.answer)


class TheMistBandQuestionsDoNotMoveWithPricesTests(unittest.TestCase):
    """(12) Two questions about Conflux's Mist Band answered differently on
    15 September against identical code.

    Conflux has three forge recipes; two of them differ only in which Mist Band
    they take, and which one the plan picks is decided by what the two cost that
    hour.  Both questions asked for the attuned route **by name**, so twice in one day they
    said "the plan uses the plain Mist Band" and then said the right thing
    again, failing a commit for no reason anybody could act on.

    What the defect really was does not move with prices: both bands are ways,
    and a band he owns is counted wherever it sits - his was on a character's
    finger, and holdings leave out equipped gear because it cannot be sold,
    which is a different question from whether a route can use it.
    """

    PLAIN, ATTUNED = "Mist Band (Infused)", "Attuned Mist Band (Infused)"
    WHO = "Supply Side Jes\u00f9s"

    def a_world(self, *, band, get="uses what you hold", have=1, counted="gear"):
        from compass.contracts import golden
        from compass.projects.plan import Line

        class Item:
            def __init__(self, item_id, name):
                self.id, self.name = item_id, name

        items = {1: Item(1, "Conflux"), 2: Item(2, "Gift of the World"), 3: Item(3, self.PLAIN),
                 4: Item(4, self.ATTUNED), 5: Item(5, "Mystic Tribute"),
                 6: Item(6, "Gift of Conquering"), 7: Item(7, "Slumbering Conflux")}
        who = self.WHO

        class Ingredient:
            def __init__(self, item_id):
                self.item_id, self.quantity, self.name = item_id, 1, items[item_id].name

        class Recipe:
            def __init__(self, ids, random=False):
                self.ingredients = tuple(Ingredient(i) for i in ids)
                self.random = random

        class Curated:
            def forge_recipes(self, item_id):
                return (Recipe([2, 3, 5, 6]), Recipe([2, 4, 5, 6]), Recipe([7, 2]))

        class Reference:
            pass

        reference = Reference()
        reference.items = items

        class Graph:
            pass

        graph = Graph()
        graph.reference, graph.curated = reference, Curated()

        class Account:
            # The real AccountState holds a Holding per item, not a number, and
            # answers `owned`; this said {4: 1} and the question read it with
            # int(), which worked here and raised on his own account the day the
            # band reached his bags (block 7).  A fixture that lies about the
            # shape is worse than no fixture.
            holdings = {4: Holding(total=1)} if counted == "bags" else {}

            def owned(self, item_id):
                held = self.holdings.get(item_id)
                return held.total if held else 0

            def in_gear(self, item_id):
                return 1 if counted == "gear" and item_id == 4 else 0

            def in_armory(self, item_id):
                return 1 if counted == "armory" and item_id == 4 else 0

            def equipped_by(self, item_id):
                return [(who, "Ring1")] if self.in_gear(item_id) else []

        class Requirements:
            loaded = True

            def gone(self, step):
                return ""

        lines = [Line(state="READY", kind="forge", step="Conflux", need=1, have=0),
                 Line(state="READY", kind="craft", step="Gift of the World", need=1, have=0),
                 Line(state="READY", kind="craft", step="Mystic Tribute", need=1, have=0),
                 Line(state="READY", kind="craft", step="Gift of Conquering", need=1, have=0),
                 Line(state="DONE" if have else "READY", kind="have" if have else "buy", step=band,
                      need=1, have=have, get=get)]

        class Plan:
            pass

        plan = Plan()
        plan.lines = lines
        self.plan = plan
        patch = mock.patch.object(golden, "_a_plan", lambda ctx, name: plan)
        patch.start()
        self.addCleanup(patch.stop)
        return {"graph": graph, "account": Account(), "requirements": Requirements()}

    def ask(self, question_id, world):
        question = [q for q in load_questions() if q.id == question_id]
        return ask_all(world, questions=question, include_pending=True)[0]

    def test_both_answer_with_the_plan_on_the_attuned_band(self) -> None:
        world = self.a_world(band=self.ATTUNED)
        for question_id in ("conflux-is-made-in-the-forge", "which-mist-band-conflux-uses"):
            answer = self.ask(question_id, world)
            self.assertTrue(answer.ok, f"{question_id}: {answer.got}")

    def test_and_both_answer_with_the_plan_on_the_plain_one(self) -> None:
        """The same code, the same data, the other route: this is the pair of
        runs that disagreed."""
        world = self.a_world(band=self.PLAIN, have=0, get="17g 83s 44c")
        for question_id in ("conflux-is-made-in-the-forge", "which-mist-band-conflux-uses"):
            answer = self.ask(question_id, world)
            self.assertTrue(answer.ok, f"{question_id}: {answer.got}")

    def test_it_says_which_band_the_plan_is_on_without_resting_on_it(self) -> None:
        for band in (self.ATTUNED, self.PLAIN):
            answer = self.ask("conflux-is-made-in-the-forge",
                              self.a_world(band=band, have=0, get="17g 83s 44c"))
            self.assertTrue(answer.ok, answer.got)
            self.assertIn(band, answer.got)

    def test_a_band_he_owns_is_counted_wherever_it_sits(self) -> None:
        for where, said in (("gear", "equipped by " + self.WHO),
                            ("armory", "in the Legendary Armory"), ("bags", "in your bags")):
            answer = self.ask("which-mist-band-conflux-uses",
                              self.a_world(band=self.ATTUNED, counted=where))
            self.assertTrue(answer.ok, f"{where}: {answer.got}")
            self.assertIn(said, answer.got)

    def test_a_band_counted_nowhere_is_the_fault_it_was_written_for(self) -> None:
        answer = self.ask("which-mist-band-conflux-uses",
                          self.a_world(band=self.PLAIN, have=0, get="17g 83s 44c", counted="none"))
        self.assertFalse(answer.ok)
        self.assertIn("not in his bags", answer.got)

    def test_an_unpriced_band_step_still_fails(self) -> None:
        """Whichever band it is on, a step that cannot be priced is a hole."""
        answer = self.ask("which-mist-band-conflux-uses",
                          self.a_world(band=self.PLAIN, have=0,
                                       get="not priced: nothing on record prices it"))
        self.assertFalse(answer.ok)
        self.assertIn("not priced", answer.got)

    def test_a_band_that_is_in_no_recipe_at_all_fails(self) -> None:
        from compass.contracts import golden

        world = self.a_world(band=self.ATTUNED)
        world["graph"].curated.forge_recipes = lambda item_id: ()
        answer = self.ask("which-mist-band-conflux-uses", world)
        self.assertFalse(answer.ok)
        self.assertIn("forge recipe on record", answer.got)
        self.assertEqual((self.PLAIN, self.ATTUNED), golden.BANDS, "both, named in one place")

    def test_a_plan_that_reaches_neither_band_fails(self) -> None:
        world = self.a_world(band=self.ATTUNED)
        self.plan.lines = [l for l in self.plan.lines if "Mist Band" not in l.step]
        answer = self.ask("conflux-is-made-in-the-forge", world)
        self.assertFalse(answer.ok)
        self.assertIn("neither Mist Band", answer.got)

    def test_the_written_down_answers_no_longer_name_one_route(self) -> None:
        """The block's own truth: their wants do not name a route chosen by cost."""
        made = next(q for q in load_questions() if q.id == "conflux-is-made-in-the-forge")
        self.assertIn("a Mist Band", made.answer)
        self.assertNotIn("Attuned", made.answer)

        which = next(q for q in load_questions() if q.id == "which-mist-band-conflux-uses")
        self.assertIn(self.PLAIN, which.answer)
        self.assertIn(self.ATTUNED, which.answer)
        self.assertNotIn("Pristine Fractal Relic", which.answer,
                         "the relic line was the cheaper route's, not a fact")
        for question in (made, which):
            self.assertIn("15 September", question.note, "and why it was rewritten is written down")


if __name__ == "__main__":
    unittest.main()
