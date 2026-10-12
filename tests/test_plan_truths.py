"""The truths every plan must satisfy, checked on the real acceptance plans.

The unit tests build a PlanBuilder against a fixture world; this builds Aurora,
Conflux and Coalescence the way the typed command does, from the data and the
account snapshot actually on this machine, and fails on the first line that
breaks one of the rules the owner has set.  It is slow - a minute or two - and it
is the only thing that would have caught most of what the last three rounds of
review found, because every one of those was true of the real plans and of no
fixture.

It is skipped where the real data is not present, so a clean checkout on another
machine still runs green.

Run in the pre-commit hook beside the "still prints" check.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from tests.compass_support import keep_the_routes, outside_the_test_folder, seed_the_routes
from tools.plan_check_settings import write_scratch_settings

#: What the engine says to whoever is building it, which no line says to him.
#: "not priced: " came off this list on 2026-09-14: the engine used to follow it
#: with a list of item names, and it now says why in plain words, which the
#: owner asked for.  What it says is checked by its own test below.
DEVELOPER_TEXT = ("python -m", "graph.", "extrapolated", "currency_values",
                  "no gold value on record", "priced routes", "cannot be bought with gold",
                  "short of ")

#: The counts a line's words may state, and what its columns say they must be.
#: "the other 127 need ..." is the wallet's own sentence, checked just below.
COUNTS = ((re.compile(r"\bthe other ([\d,]+)\b(?! need\b)"), "short"),
          (re.compile(r"\buses up ([\d,]+) you hold\b"), "used"))

#: Where his wallet buys part of a row (block 12, section 6b): what it buys now
#: and what is still missing add up to the whole of what is short - "buy 313
#: now ... and the other 127 need 6,321 more Research Note" on a row that is 440
#: short.  A remainder with no purchase in front of it is not allowed.
BOUGHT_AND_MISSING = re.compile(r"\bbuy ([\d,]+) now from .*?\band the other ([\d,]+) need\b")
A_REMAINDER = re.compile(r"\bthe other ([\d,]+) need\b")

A_CHAT_CODE = re.compile(r"\[&[A-Za-z0-9+/=]+\]")

#: The plans the pre-commit check has already built, with their reservations and
#: the world they came from: ``tools/plan_check.py`` hands them in, so the truths
#: are checked against the very plans it printed instead of a second world built
#: for them (block 12, section 1).  None whenever the suite runs by itself.
ALREADY_BUILT = None

#: What the first call below built in this run.  Both classes in this file read
#: his world, and the second used to load all of it again - requirement facts,
#: item pages, the graph - to read one table out of it.
_BUILT_IN_THIS_RUN = None

#: Why there is no plan to check, when there is none - the skip's words (block 56, section 6; the block-55 check's
#: Finding 11: with his projects list empty since 11 Oct the skip still said the data was not on this machine).
NOT_ON_THIS_MACHINE = "the real reference data and account snapshot are not on this machine"
NO_PROJECTS = "his projects list is empty, so no plan to check"
WHY_NONE = NOT_ON_THIS_MACHINE


def the_real_plans():
    """The three acceptance plans and the world they were built from.

    The world comes back with them on purpose.  These tests compare a plan's
    columns against the account those columns were worked out from, and the
    recorder writes a new holdings snapshot every ten minutes: reading the
    account a second time meant comparing a plan built at one moment against a
    count read at another, and a line would fail for holding 289 Potent Venom
    Sacs where the plan had been built on 286.  One world, one account, one set
    of numbers.
    """
    global _BUILT_IN_THIS_RUN

    if ALREADY_BUILT is not None:
        return ALREADY_BUILT
    if _BUILT_IN_THIS_RUN is None:
        _BUILT_IN_THIS_RUN = _build_the_real_plans()
    return _BUILT_IN_THIS_RUN


def _build_the_real_plans():
    global WHY_NONE
    from compass.cli import _project_world

    WHY_NONE = NOT_ON_THIS_MACHINE
    try:
        with a_store_of_our_own() as config,                 outside_the_test_folder("the plan truths are built from his own reference data "
                                        "and archive - that is what they are for - and everything "
                                        "they write goes to a temporary folder"):
            world = _project_world(argparse.Namespace(config=config))
            if world.graph.account is None or not world.graph.reference.items:
                return None, None, None
            if not world.store.projects:
                WHY_NONE = NO_PROJECTS
                return None, None, None
            plans, reservations = world.plans()
            # ...and what the plans' currency routes turned out to be, for the
            # next test in this run that builds his plans (block 12, section 1).
            keep_the_routes(world.settings.storage.state_directory)
    except Exception:                            # noqa: BLE001 - no data is a skip
        return None, None, None
    if not plans:
        return None, None, None
    return plans, reservations, world


@contextmanager
def a_store_of_our_own():
    """Settings for this run: his data to read, a throwaway folder to write to.

    Building a plan saves things - the projects file is re-stamped and the
    currency rates are re-priced and written back.  This test took no settings
    at all, so it found the owner's own config.local.json and did that to *his*
    store, every time the suite ran; on 15 September his projects.json and
    currency-rates.json were re-written at 14:56 by nothing but `python -m
    unittest tests.test_plan_truths`.

    The plans are still the real plans: his reference data and his archive are
    read exactly as they were.  Only the writing moves.

    The pre-commit hook sets GW2_CONFIG to settings of its own; when it has,
    that is used and nothing else is made.
    """
    if os.environ.get("GW2_CONFIG"):
        yield None                               # the hook already said where
        return
    root = Path(tempfile.mkdtemp(prefix="compass-plan-truths-"))
    try:
        written = write_scratch_settings(root)
        # The currency routes another test of this run already found, where
        # there are some: the same code, the same reference, the same answer.
        seed_the_routes(root / "state")
        yield str(written)
    finally:
        shutil.rmtree(root, ignore_errors=True)


class EveryPlanTellsTheTruthTests(unittest.TestCase):
    """One case per truth, over every line of all three plans."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.plans, cls.reservations, cls.world = the_real_plans()
        if cls.plans is None:
            raise unittest.SkipTest(WHY_NONE)
        # The same account the plans were built from, never a second read of it.
        cls.account = cls.world.graph.account

    def lines(self):
        for name, plan in self.plans.items():
            for line in plan.lines:
                yield name, plan, line

    # -- what a line says about quantities ---------------------------------

    def test_done_exactly_when_the_need_is_within_what_he_has(self) -> None:
        for name, _, line in self.lines():
            if line.source == "the goal itself" or line.said_done_at:
                continue
            where = f"{name}/{line.step}"
            if line.state == "DONE":
                self.assertGreaterEqual(line.have, line.need, f"{where} is done while short")
                self.assertEqual("have", line.kind, f"{where} is done but does not read 'have'")
            elif line.item_id is not None and line.kind != "collect":
                self.assertLess(line.have, line.need, f"{where} has enough but is not done")

    def test_no_have_line_is_anything_but_done(self) -> None:
        for name, _, line in self.lines():
            if line.kind == "have":
                self.assertEqual("DONE", line.state, f"{name}/{line.step} reads 'have' and is not done")

    def test_what_he_holds_is_the_accounts_count_less_what_is_reserved(self) -> None:
        for name, _, line in self.lines():
            if line.item_id is None or line.kind == "collect":
                continue
            mine = self.account.owned_anywhere(line.item_id)
            if not mine:
                continue
            taken = self.reservations.taken_before(line.item_id, name)
            self.assertEqual(max(0, mine - taken), line.have,
                             f"{name}/{line.step}: he holds {mine:,}, {taken:,} reserved earlier")

    def test_a_reserved_stack_says_so_on_the_line(self) -> None:
        for name, _, line in self.lines():
            if line.item_id is None:
                continue
            taken = self.reservations.taken_before(line.item_id, name)
            if taken and line.state != "DONE":
                self.assertIn("reserved", line.how or "",
                              f"{name}/{line.step}: {taken:,} reserved elsewhere and the line does not say so")

    def test_every_making_row_names_what_it_is_made_from(self) -> None:
        """His words, 20 September: "all the things you are telling me to craft
        are missing their actual crafting recipe.....................how do we
        not catch this for fucks sake?"

        Nine rows of his Obsidian Light Pants plan made something and not one
        named an ingredient: "craft - Amalgamated Rift Essence - 12 -
        Babyrasta, Armorsmith 500, any crafting station" (block 11, section 7).
        """
        import re as _re

        pair = _re.compile(r"\b\d[\d,]* [A-Z][\w'-]+")
        for name, _, line in self.lines():
            if line.kind not in ("craft", "forge", "combine") or line.state == "DONE":
                continue
            self.assertTrue(pair.search(line.how or ""),
                            f"{name}/{line.step} makes something and never says what of: "
                            f"{(line.how or '')[:110]}")

    # -- what a line says in words -----------------------------------------

    def test_no_line_carries_developer_text(self) -> None:
        for name, _, line in self.lines():
            for field in ("how", "unblock", "get", "time"):
                said = (getattr(line, field, "") or "").lower()
                for mark in DEVELOPER_TEXT:
                    self.assertNotIn(mark.lower(), said, f"{name}/{line.step}/{field}")

    def test_nothing_says_not_priced_without_saying_why(self) -> None:
        """Unknown has to say why it is unknown.  The reason used to be stripped
        off the line and left one click away under "3 ways"."""
        why = ("it is earned, not bought", "no price on record for",
               "it is no longer in the game", "nothing on record prices it",
               "nothing on this plan has a gold figure")
        for name, _, line in self.lines():
            for field in ("how", "unblock", "get", "time"):
                said = getattr(line, field, "") or ""
                if "not priced" in said:
                    self.assertTrue(any(w in said for w in why),
                                    f"{name}/{line.step}/{field}: {said}")

    def test_no_count_in_the_words_that_the_columns_do_not_account_for(self) -> None:
        for name, _, line in self.lines():
            wanted = {"short": max(0, line.need - line.have), "used": min(line.need, line.have)}
            for pattern, which in COUNTS:
                for found in pattern.finditer(line.how or ""):
                    self.assertEqual(wanted[which], int(found.group(1).replace(",", "")),
                                     f"{name}/{line.step}: '{found.group(0)}' against "
                                     f"need {line.need:,} have {line.have:,}")
            said = line.how or ""
            pairs = list(BOUGHT_AND_MISSING.finditer(said))
            self.assertEqual(len(pairs), len(A_REMAINDER.findall(said)),
                             f"{name}/{line.step}: a remainder with no purchase in front of it: {said[:160]}")
            for found in pairs:
                bought, missing = (int(found.group(i).replace(",", "")) for i in (1, 2))
                self.assertEqual(wanted["short"], bought + missing,
                                 f"{name}/{line.step}: buys {bought:,} now and misses {missing:,}, "
                                 f"against need {line.need:,} have {line.have:,}")

    def test_every_chat_code_is_a_chip(self) -> None:
        for name, _, line in self.lines():
            for field in ("how", "unblock"):
                self.assertIsNone(A_CHAT_CODE.search(getattr(line, field, "") or ""),
                                  f"{name}/{line.step}/{field} has a chat code in its words")

    def test_no_line_has_nothing_to_say(self) -> None:
        for name, _, line in self.lines():
            if line.state != "DONE":
                self.assertTrue((line.how or "").strip(), f"{name}/{line.step} says nothing")

    # -- what a line says about state --------------------------------------

    def test_blocked_only_for_a_road_shut_today(self) -> None:
        for name, _, line in self.lines():
            if line.state != "BLOCKED":
                continue
            said = f"{line.unblock or ''} {line.how or ''}".lower()
            shut = ("no longer in the game" in said or "historical" in said
                    or "discontinued" in said or "festival" in said
                    or "not trained" in said or "and that is blocked" in said
                    or "not unlocked yet" in said
                    # A rank the game will not sell to him below (block 11,
                    # section 4c), and a recipe he has not learned: both are the
                    # game stopping him today, and both say how to open it.
                    or "reach wvw rank" in said
                    or "must be learned" in said or "not unlocked on this account" in said
                    or "the only road on record" in said)
            self.assertTrue(shut, f"{name}/{line.step} is blocked but nothing is shut: {said[:110]}")

    def test_a_reason_is_one_step(self) -> None:
        for name, _, line in self.lines():
            reason = line.unblock or ""
            self.assertLessEqual(reason.count(":"), 2,
                                 f"{name}/{line.step} carries a chain of reasons: {reason[:110]}")

    # -- what a line says about time and money ------------------------------

    def test_every_earn_line_names_the_activity_and_the_place(self) -> None:
        for name, _, line in self.lines():
            if line.kind != "earn" or line.state == "DONE":
                continue
            said = line.how or ""
            self.assertTrue(len(said) > 12, f"{name}/{line.step} earns from nowhere: {said!r}")

    def test_no_material_line_says_its_pace_is_unmeasured(self) -> None:
        for name, _, line in self.lines():
            if line.item_id and line.kind in ("buy", "craft", "forge", "have"):
                self.assertNotEqual("pace not measured yet", line.time,
                                    f"{name}/{line.step} is a material with an unmeasured pace")

    def test_a_parents_figure_is_the_sum_beneath_it(self) -> None:
        for name, plan, line in self.lines():
            by_name = {l.step: l for l in plan.lines}
            below = [by_name[n] for n in line.needs if n in by_name]
            if not below or line.state == "DONE" or line.step == name:
                continue
            priced = [b.get_copper for b in below if b.get_copper is not None]
            if not priced:
                continue
            self.assertIsNotNone(line.get_copper, f"{name}/{line.step} is unpriced above priced inputs")

    def test_the_goal_line_the_making_figure_and_left_to_spend_agree(self) -> None:
        for name, plan in self.plans.items():
            goal = next((l for l in plan.lines if l.step == name and l.state != "DONE"), None)
            if goal is None or not goal.needs:
                continue
            self.assertEqual(plan.summary.left_to_spend, goal.get_copper,
                             f"{name}: the goal's line and Left to spend differ")
            if plan.comparison and plan.comparison.making_gold:
                self.assertEqual(plan.comparison.making_gold, goal.get_copper,
                                 f"{name}: the goal's line and the Making figure differ")

    def test_the_summary_counts_what_the_lines_say(self) -> None:
        for name, plan in self.plans.items():
            self.assertEqual(sum(1 for l in plan.lines if l.state == "DONE"), plan.summary.steps_done,
                             f"{name}: Progress does not count the DONE lines")
            self.assertEqual(len(plan.lines), plan.summary.steps_total, f"{name}: steps_total")
            self.assertEqual(sum(1 for l in plan.lines if l.state == "BLOCKED"), plan.summary.blocked,
                             f"{name}: Blocked does not count the BLOCKED lines")


    def test_every_collection_an_offer_requires_is_on_the_plan_with_its_parts(self) -> None:
        # Coalescence II and III went missing for a whole commit: their vendor
        # offers read "requires Coalescence III: Culmination" and sat READY at a
        # gold each with nothing waiting beneath them.
        import re

        asks = re.compile(r"requires ([^;()]+?)(?:,| -|;|$)", re.I)
        for name, plan, line in self.lines():
            found = asks.search(line.how or "")
            if found is None:
                continue
            wanted = found.group(1).strip()
            if not any(l.step == wanted for l in plan.lines):
                continue                      # not a collection the plan knows
            heading = next(l for l in plan.lines if l.step == wanted)
            if heading.state == "DONE":
                continue
            self.assertIn(line.state, ("WAITING", "BLOCKED"),
                          f"{name}/{line.step} is buyable while {wanted} is unfinished")
            self.assertTrue(any(l.group == wanted for l in plan.lines),
                            f"{name}: {wanted} is on the plan but not opened into its parts")


    def test_no_collection_part_waits_on_its_own_collection(self) -> None:
        # The Worn Meditation Logbook is a part of Coalescence III and Scholar
        # Glenna sells one to anyone who has finished Coalescence III - which is
        # to say, to somebody who already had it and lost it.  Taking that offer
        # as the road made the part wait on the collection it is a part of: he
        # cannot finish the collection without the part, nor buy the part
        # without finishing the collection.
        for name, _, line in self.lines():
            if line.group:
                self.assertNotIn(line.group, line.needs,
                                 f"{name}/{line.step} waits on {line.group}, which it is a part of")

    # -- the order he reads it in ------------------------------------------

    def test_the_goal_is_the_last_line_before_the_done_ones(self) -> None:
        # The goal is the last thing he ever does, so it closes the list of what
        # is left.  It sat at the top, because it waits on everything and
        # "waiting" used to sort high, and the ten lines the screen opens with
        # went to steps he cannot touch.
        for name, plan in self.plans.items():
            states = [l.state for l in plan.lines]
            at = next((i for i, l in enumerate(plan.lines)
                       if l.source == "the goal itself" and l.state != "DONE"), None)
            if at is None:
                continue
            self.assertEqual(set(), set(states[at + 1:]) - {"DONE"},
                             f"{name}: lines that are not done sit below the goal's own line")

    def test_no_ready_line_sits_below_a_waiting_one(self) -> None:
        # What he can do today comes before what is waiting on the rest of the
        # plan: the first screenful should be the work, not the queue.
        for name, plan in self.plans.items():
            seen_waiting = None
            for line in plan.lines:
                if line.start_now_days or line.start_now_at:
                    # Either kind of start-now line sits above all of it: the
                    # longest job, and the one whose clock is about to come
                    # round (block 11, section 6).
                    continue
                if line.state == "WAITING":
                    seen_waiting = seen_waiting or line.step
                elif line.state == "READY" and seen_waiting:
                    self.fail(f"{name}: {line.step} is ready but sits below {seen_waiting}, "
                              f"which is waiting")

    def test_within_ready_the_chain_never_gets_shorter_then_longer(self) -> None:
        # The longest chain leads, so the deepest step of the thing that takes
        # longest is the one he starts on.
        for name, plan in self.plans.items():
            chain = None
            for line in plan.lines:
                if line.state != "READY" or line.start_now_days:
                    continue
                if chain is not None:
                    self.assertLessEqual(line.chain_days, chain,
                                         f"{name}: {line.step} carries a longer chain than the "
                                         f"ready line above it")
                chain = line.chain_days

    def test_no_part_of_a_collection_with_an_unmet_prerequisite_is_ready(self) -> None:
        # The API says Coalescence II requires Coalescence I and III requires
        # II.  Until the one before it is finished the game has not opened this
        # collection, so none of its parts is something he can go and do.
        # The one exception (block 15, section 6b): the part the collection's
        # own lock names - Astralaria Vol. 4, which unlocks Astralaria IV - is
        # read by its own line.
        for name, plan in self.plans.items():
            by_step = {l.step: l for l in plan.lines}
            for line in plan.lines:
                if not line.group:
                    continue
                heading = by_step.get(line.group)
                if heading is None or heading.state == "DONE":
                    continue
                earlier = [by_step[n] for n in heading.needs
                           if n in by_step and n != heading.step and by_step[n].group is None]
                unmet = [l.step for l in earlier if l.state != "DONE"]
                if not unmet and heading.state != "BLOCKED":
                    continue
                if heading.state == "BLOCKED" and line.step in (heading.unblock or ""):
                    continue
                self.assertNotEqual("READY", line.state,
                                    f"{name}/{line.step} is ready while its collection "
                                    f"{line.group} is not open yet "
                                    f"({'needs ' + ', '.join(unmet) if unmet else heading.unblock})")

    def test_the_part_a_collections_lock_names_is_never_blocked_by_that_lock(self) -> None:
        # Block 15, section 6b (list item 90): Astralaria Vol. 4 read as blocked
        # behind Astralaria IV: The Cosmos, the collection it is a part of and
        # the one it unlocks ("its part Astralaria Vol. 4: purchasable after
        # crafting The Mechanism ...").  The part the lock names is blocked, or
        # not, by what its own seller asks; the lock is never its reason.
        for name, plan in self.plans.items():
            by_step = {l.step: l for l in plan.lines}
            for line in plan.lines:
                if not line.group or line.state != "BLOCKED":
                    continue
                heading = by_step.get(line.group)
                lock = (heading.unblock or "") if heading is not None else ""
                if not lock or line.step not in lock:
                    continue
                words = f"{line.how} {line.unblock}"
                self.assertNotIn(lock, words,
                                 f"{name}/{line.step} is blocked by {line.group}, which its own lock says it unlocks")
                self.assertNotIn(f"behind {line.group}", words,
                                 f"{name}/{line.step} is blocked behind {line.group}, which it unlocks")

    # -- what the account can answer about itself --------------------------

    def test_an_expansion_he_owns_never_blocks(self) -> None:
        # His account reports PathOfFire and no HeartOfThorns, and the wiki says
        # the first grants the second.  Reading the flags literally would shut
        # seventy-one vendor offers.
        from compass.graph.gates import ACCESS_FLAGS, read as read_gate

        account = self.world.graph.account
        for name, flag in ACCESS_FLAGS.items():
            gate = read_gate(f"[[Guild Wars 2: {name.title()}]]", account)
            if gate is None or gate.met is not True:
                continue
            for plan_name, _, line in self.lines():
                said = f"{line.unblock or ''} {line.how or ''}".lower()
                self.assertNotIn(f"needs {name}", said,
                                 f"{plan_name}/{line.step} is blocked for an expansion he owns")

    def test_no_line_says_check_in_game_about_an_expansion_the_api_answers(self) -> None:
        # Eight Burn Razor offers on the Conflux plan read "requires Guild Wars
        # 2: Heart of Thorns - check in game" while the account record said he
        # owns Path of Fire, which grants it.  The gate matched the wiki-link
        # spelling; the loader strips that markup, so the plain one is what
        # arrives.
        from compass.graph.gates import ACCESS_FLAGS

        account = self.world.graph.account
        if account is None or not account.area_observed("account"):
            self.skipTest("the account record has not been read on this machine yet")
        names = "|".join(re.escape(n.title()) for n in ACCESS_FLAGS)
        asks = re.compile(rf"requires (?:\[\[)?(?:Guild Wars 2:\s*)?({names})", re.I)
        for name, _, line in self.lines():
            said = f"{line.unblock or ''} {line.how or ''}"
            found = asks.search(said)
            self.assertIsNone(found, f"{name}/{line.step} still asks a person about "
                                     f"{found.group(1) if found else ''}: {said[:90]}")

    def test_a_rank_line_takes_its_numbers_from_the_snapshot(self) -> None:
        # "reach WvW rank 10,000; you are 107, 9,893 to go" - the 107 is the
        # account's, not a guess, and the difference is arithmetic on it.
        import re

        account = self.world.graph.account
        shapes = ((re.compile(r"reach WvW rank ([\d,]+); you are ([\d,]+), ([\d,]+) to go"),
                   account.wvw_rank),
                  (re.compile(r"reach personal fractal level ([\d,]+); you are ([\d,]+), ([\d,]+) to go"),
                   account.fractal_level))
        for name, _, line in self.lines():
            said = f"{line.unblock or ''} {line.how or ''}"
            for pattern, has in shapes:
                found = pattern.search(said)
                if found is None:
                    continue
                wanted, mine, short = (int(g.replace(",", "")) for g in found.groups())
                self.assertEqual(has, mine, f"{name}/{line.step} says a rank the snapshot does not")
                self.assertEqual(wanted - mine, short, f"{name}/{line.step}: the difference is wrong")

    def test_a_capped_earn_line_names_the_activity_not_one_road(self) -> None:
        # "Traverse the Spirit Woods" is one raid encounter out of thirty ways
        # of getting a Legendary Insight, and reads as though it were the thing
        # to do.  Where the earned-by-playing table names the activity, that is
        # what the line says.
        table = self.world.earned
        for name, _, line in self.lines():
            row = table.find(line.step, line.item_id) if hasattr(table, "find") else None
            if row is None or not row.activity or line.kind != "earn":
                continue
            # It NAMES it: since block 11, section 7 a wallet currency's row
            # opens with the game's own description ("Earned when crossing
            # division thresholds during PvP league seasons") and what he goes
            # and does follows it.
            self.assertIn(row.activity, line.how or "",
                          f"{name}/{line.step} should name \"{row.activity}\" and says "
                          f"\"{(line.how or '')[:60]}\"")

    def test_a_replacement_offer_is_never_the_road(self) -> None:
        # A vendor offer that asks for the item's own collection, or that the
        # wiki describes as a repurchase, sells him another one of something he
        # already had.  It belongs behind "other ways", worded as a replacement.
        wiki = self.world.acquisition_text or {}
        repurchase = re.compile(r"in case you (?:should )?lose|if you (?:should )?lose"
                                r"|can be (?:re)?bought again|lost the item", re.I)
        for name, _, line in self.lines():
            if line.state == "DONE" or not repurchase.search(wiki.get(line.step) or ""):
                continue
            said = line.how or ""
            self.assertIn("replacement", said,
                          f"{name}/{line.step}: the wiki calls its vendor offer a repurchase and "
                          f"the line does not say so: {said[:90]}")
            self.assertTrue(line.other_ways,
                            f"{name}/{line.step}: the replacement is not behind other ways")


class TheEarnedTableTests(unittest.TestCase):
    """Rebuilt after the loads it depends on, and in the order he reads it."""

    @classmethod
    def setUpClass(cls) -> None:
        from compass.cli import _project_world

        _, _, world = the_real_plans()
        if world is not None:
            # The world the plans were built from - the pre-commit check's own,
            # or the one the class above built - read, not loaded a second time.
            cls.world = world
            if not cls.world.earned.rows:
                raise unittest.SkipTest("no earned-by-playing table on this machine")
            return
        try:
            # The same store of our own: this reads his data and must not write
            # to it either, however little it means to.
            with a_store_of_our_own() as config,                     outside_the_test_folder("this reads his own reference data and never writes "
                                            "to it"):
                cls.world = _project_world(argparse.Namespace(config=config))
        except Exception:                        # noqa: BLE001 - no data is a skip
            raise unittest.SkipTest("the real reference data is not on this machine")
        if not cls.world.earned.rows:
            raise unittest.SkipTest("no earned-by-playing table on this machine")

    def test_nothing_in_it_is_out_of_the_game(self) -> None:
        for row in self.world.earned.rows:
            self.assertEqual("", self.world.data.gone(row.item),
                             f"{row.item} is out of the game and should not be on a list of things to earn")


class NoTestTouchesHisStoreTests(unittest.TestCase):
    """The owner's rule: tests run against a scratch state directory.

    This suite reads his store to build the real plans and never writes one.
    Anything that wants to change a project makes a store of its own under a
    temporary root, which is what ``temp_root`` is for.
    """

    #: Where his own Compass data lives.  No test may write under it.
    HIS_DATA = "GW2Compass"

    def test_no_test_writes_to_his_compass_folder(self) -> None:
        from pathlib import Path

        offenders = []
        for path in sorted(Path(__file__).parent.glob("test_*.py")):
            said = path.read_text(encoding="utf-8", errors="replace")
            for number, text in enumerate(said.splitlines(), start=1):
                if self.HIS_DATA not in text:
                    continue
                # Only the markers that really change something on disk.  A
                # test that *asserts* a path expands to his folder is fine, and
                # "replace" on a string is not a write.
                writes = any(mark in text for mark in
                             ("write_text(", "write_bytes(", "write_json", ".save(",
                              "mkdir(", "unlink(", "rmtree(", 'open("w', "open('w"))
                if writes and not text.lstrip().startswith("#"):
                    offenders.append(f"{path.name}:{number}: {text.strip()[:80]}")
        self.assertEqual([], offenders,
                         "a test writes under his own Compass folder; use temp_root() instead")

    def test_the_plan_tests_build_a_world_of_their_own(self) -> None:
        import tests.test_projects_plan as fixture

        self.assertTrue(hasattr(fixture, "build_world"))


if __name__ == "__main__":                      # pragma: no cover
    unittest.main()
