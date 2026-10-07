"""`check` never marks a blank golden answer ok (block 51, section 4; the block-49 install report's Finding 13).

On his PC on 7 October `check` printed "[ ok ] burn-razor-heart-of-thorns: What does Burn Razor's Certificate of
Heroics say about Heart of Thorns?" with "wants: you own Heart of Thorns" and a "got:" with nothing after it: the
question's function answered True with the gate's words, and a met expansion gate has none (an expansion he owns is not
news on a plan line).  Now a golden answer is ok ONLY when its function says True AND it says something; True with
nothing is "not checked: the question answered nothing" and needs attention, as a contract not checked does.  The
Burn Razor question says what it checked - the account's flags and the offer's words - and passes on its own words; the
Coalescence I question, the one other whose words could be empty, says its how when its unblock is empty.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from compass.cli import check_summary
from compass.contracts import golden
from compass.contracts.golden import NOTHING_ANSWERED, Question, ask_all
from compass.graph.gates import owned_because

MADE = Question(id="a-made-question", asks="Does a made question answer?", answer="something", source="made")


def asked(*answered: object) -> golden.Answer:
    with mock.patch.dict(golden.ASKERS, {MADE.id: lambda ctx: answered}):
        [answer] = ask_all({}, questions=[MADE])
    return answer


class TheJudgeTests(unittest.TestCase):
    def test_true_with_nothing_is_not_checked(self) -> None:
        self.assertEqual("not checked: the question answered nothing", NOTHING_ANSWERED)
        for nothing in ("", "   ", None):
            answer = asked(True, nothing)
            self.assertFalse(answer.ok, repr(nothing))
            self.assertEqual(("waiting", "", NOTHING_ANSWERED), (answer.state, answer.got, answer.skipped))

    def test_true_with_words_is_ok(self) -> None:
        answer = asked(True, "you own Heart of Thorns")
        self.assertTrue(answer.ok)
        self.assertEqual(("ok", "you own Heart of Thorns"), (answer.state, answer.got))

    def test_true_with_its_reason_for_waiting_is_as_before(self) -> None:
        # Ten questions answer True with nothing in "got" and their reason in the waiting words ("the keeper has not
        # written its manifest on this PC's NAS archive yet"): they said something, and are left as they were.
        answer = asked(True, "", "the walked network is not built on this PC yet (the refresh job builds it)")
        self.assertTrue(answer.ok)
        self.assertEqual("the walked network is not built on this PC yet (the refresh job builds it)", answer.skipped)

    def test_false_with_nothing_stays_failed(self) -> None:
        answer = asked(False, "")
        self.assertEqual(("FAILED", ""), (answer.state, answer.skipped))

    def test_it_needs_attention_on_checks_last_line(self) -> None:
        answers = [asked(True, "words"), asked(True, "")]
        bad = sum(0 if a.ok else 1 for a in answers)
        passed = sum(1 if a.ok else 0 for a in answers)
        self.assertEqual("[fail] 38 contracts, 1 of 2 questions answered as written down.  1 needs attention.",
                         check_summary(38, passed, len(answers), bad))


def an_account(*flags: str) -> SimpleNamespace:
    return SimpleNamespace(owns_expansion=lambda flag: flag in flags, area_observed=lambda area: True)


def a_graph(requirement: str, account: SimpleNamespace) -> SimpleNamespace:
    certificate = SimpleNamespace(id=78522, name="Certificate of Heroics")
    offer = SimpleNamespace(vendor_name="Burn Razor", requirement=requirement)
    return SimpleNamespace(reference=SimpleNamespace(items={78522: certificate}),
                           curated=SimpleNamespace(vendor_offers=lambda item_id: [offer]), account=account)


class TheBurnRazorQuestionTests(unittest.TestCase):
    REQUIREMENT = "Guild Wars 2: Heart of Thorns"

    def ask(self, graph: SimpleNamespace) -> tuple:
        return golden.ASKERS["burn-razor-heart-of-thorns"]({"graph": graph})

    def test_his_account_path_of_fire_and_no_heart_of_thorns(self) -> None:
        ok, got = self.ask(a_graph(self.REQUIREMENT, an_account("GuildWars2", "PathOfFire", "EndOfDragons")))
        self.assertTrue(ok)
        self.assertEqual("you own Heart of Thorns: the account reports PathOfFire and no HeartOfThorns, and PathOfFire "
                         "grants Heart of Thorns; Burn Razor's Certificate of Heroics asks for 'Guild Wars 2: Heart of "
                         "Thorns'", got)
        self.assertTrue(got.startswith("you own Heart of Thorns"), "it passes on its own words: what it wants")

    def test_an_account_with_the_flag_itself(self) -> None:
        ok, got = self.ask(a_graph(self.REQUIREMENT, an_account("HeartOfThorns")))
        self.assertTrue(ok)
        self.assertTrue(got.startswith("you own Heart of Thorns: the account reports HeartOfThorns;"), got)

    def test_an_account_without_it_fails_with_the_gates_words(self) -> None:
        ok, got = self.ask(a_graph(self.REQUIREMENT, an_account("GuildWars2")))
        self.assertFalse(ok)
        self.assertIn("needs Heart of Thorns, which this account does not own", got)

    def test_an_offer_asking_for_another_expansion_is_not_this_answer(self) -> None:
        ok, got = self.ask(a_graph("Guild Wars 2: Path of Fire", an_account("PathOfFire")))
        self.assertFalse(ok)
        self.assertIn("not as Heart of Thorns", got)

    def test_through_the_judge_it_is_ok_with_words(self) -> None:
        graph = a_graph(self.REQUIREMENT, an_account("PathOfFire"))
        question = next(q for q in golden.load_questions() if q.id == "burn-razor-heart-of-thorns")
        [answer] = ask_all({"graph": graph}, questions=[question])
        self.assertTrue(answer.ok)
        self.assertTrue(answer.got.startswith(question.answer), answer.got)


class OwnedBecauseTests(unittest.TestCase):
    def test_the_words(self) -> None:
        self.assertEqual("you own Heart of Thorns: the account reports HeartOfThorns",
                         owned_because("Heart of Thorns", an_account("HeartOfThorns")))
        self.assertEqual("you own Heart of Thorns: the account reports PathOfFire and no HeartOfThorns, and PathOfFire "
                         "grants Heart of Thorns", owned_because("[[Heart of Thorns|HoT]]", an_account("PathOfFire")))
        self.assertEqual("", owned_because("Heart of Thorns", an_account("GuildWars2")), "not his")
        self.assertEqual("", owned_because("Visions of Eternity", an_account("PathOfFire")), "a flag the API does not report")
        self.assertEqual("", owned_because("WvW rank 300 to purchase", an_account("PathOfFire")), "not an expansion")


class TheCoalescenceOneQuestionTests(unittest.TestCase):
    def ask(self, unblock: str, how: str) -> tuple:
        line = SimpleNamespace(step="Coalescence I: Unbridled", state="BLOCKED", unblock=unblock, how=how, group="")
        plan = SimpleNamespace(lines=[line])
        with mock.patch.object(golden, "_a_plan", return_value=plan):
            return golden.ASKERS["coalescence-i-needs-unlocking"]({"graph": object(), "achievements": {1: {}}})

    def test_its_unblock_when_it_has_one(self) -> None:
        said = "not unlocked yet: open a raid Victory Chest"
        self.assertEqual((True, said), self.ask(said, "unlocked by the game"))

    def test_its_how_when_the_unblock_is_empty(self) -> None:
        how = "not unlocked yet: the first raid Victory Chest of the week gives it"
        self.assertEqual((True, how), self.ask("", how))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
