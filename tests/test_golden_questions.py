"""Golden questions: the facts the data must still answer.

These test the purpose rather than the plumbing.  A count can hold while the
answer it was supposed to support changes: the acquisition pull kept its row
count exactly while being filed under the wrong page, and could not say who sells
a Mystic Clover at all.
"""

from __future__ import annotations

import unittest
from unittest import mock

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
                          "storm-wizard-acquisition-sentence"}, pending)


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


if __name__ == "__main__":
    unittest.main()
