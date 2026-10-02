"""Block 40, section 2 (the facts' PART 5, Finding 3; his 29 Sep "the reset check"): the reset check on the ticks, in
one place.

compass.resets gives the last daily and weekly resets and answers whether a read counts: (1) the account's
last_modified after the reset, (2) the list's own read after the reset, (3) not every list of the track the same as in
the last read before the reset.  The three reads of his record prove (1) and (3); (2) is the list carried from an older
read when its newest read failed.  Every tick of the Command Center reads it - rifts too, which nothing judged - and
the day and the week his own ticks are kept by come from it alone (command.py had a second copy of the rule).
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass import command as mine
from compass import resets
from compass.account import AccountState, AreaStatus
from compass.everywhere import READ_BEFORE_DAILY_RESET, READ_BEFORE_WEEKLY_RESET
from compass.projects.model import ProjectStore
from compass.screens import command

from tests.test_the_reset_rule_everywhere import CRAFTS_27, VAULT_27, VAULT_28, WEEKLY, HisThreeReads, a_read, at

from tests.compass_support import temp_root


def local(moment: _dt.datetime) -> str:
    return moment.astimezone().strftime("%H:%M")


class TheThreeRecordedReadsTests(unittest.TestCase):
    """His three reads (F5.4), replayed through the check from a made archive of their rows."""

    def a_store(self, *reads) -> object:  # noqa: ANN002
        root = temp_root()
        for when, last_modified, lists in reads:
            a_read(root, when, last_modified, **lists)
        return root / "archive"

    def test_a_27_sep_00_02_not_counted_by_last_modified(self) -> None:
        archive = self.a_store(("2026-09-26T23:58:00", "2026-09-26T23:56:00Z", dict(crafts=["charged_quartz_crystal"],
                                                                                     bosses=["claw_of_jormag"])),
                               ("2026-09-27T00:02:09", "2026-09-26T23:56:00Z", dict(crafts=["charged_quartz_crystal"],
                                                                                     bosses=["claw_of_jormag"])))
        judged = resets.judged(archive, at("2026-09-27T00:02:09"))["daily"]
        self.assertEqual((True, "last_modified"), (judged.stale, judged.because))

    def test_c_28_sep_00_07_not_counted_by_the_unchanged_lists(self) -> None:
        archive = self.a_store(("2026-09-27T23:36:16", "2026-09-27T23:30:00Z", dict(crafts=CRAFTS_27,
                                                                                     bosses=["great_jungle_wurm"])),
                               ("2026-09-28T00:07:02", "2026-09-28T00:02:00Z", dict(crafts=CRAFTS_27,
                                                                                     bosses=["great_jungle_wurm"])))
        judged = resets.judged(archive, at("2026-09-28T00:07:02"))["daily"]
        self.assertEqual((True, "unchanged"), (judged.stale, judged.because))
        # ...which last_modified alone, and the list's own read (00:07:02, after the reset), both let through.
        alone = resets.judge("daily", at("2026-09-28T00:07:02"), last_modified="2026-09-28T00:02:00Z",
                             lists_now={"dailycrafting_done": CRAFTS_27}, lists_before=None)
        self.assertFalse(alone.stale)
        self.assertFalse(resets.area_judged(alone, "2026-09-28T00:07:02+00:00").stale)

    def test_b_28_sep_05_38_this_weeks_still(self) -> None:
        archive = self.a_store(("2026-09-27T22:00:00", "2026-09-27T21:00:00Z", dict(crafts=[], bosses=[],
                                                                                     weekly=WEEKLY)),
                               ("2026-09-28T05:38:09", "2026-09-28T05:06:00Z", dict(crafts=[], bosses=[],
                                                                                     weekly=WEEKLY)))
        judged = resets.judged(archive, at("2026-09-28T05:38:09"))["weekly"]
        self.assertFalse(judged.stale, "05:38 is before that Monday's 07:30: the week of 21 Sep, counted")
        self.assertEqual(at("2026-09-21T07:30:00"), judged.reset)
        after = resets.judged(archive, at("2026-09-28T07:37:41"))["weekly"]
        self.assertEqual((True, "last_modified"), (after.stale, after.because), "after 07:30, not logged in since")


class TheListsOwnReadTests(unittest.TestCase):
    def test_a_list_read_before_the_reset_is_the_previous_periods_and_says_so(self) -> None:
        track = resets.judge("daily", at("2026-09-28T01:00:00"), last_modified="2026-09-28T00:32:00Z",
                             lists_now={"wizardsvault_daily": VAULT_28}, lists_before={"wizardsvault_daily": VAULT_27})
        self.assertFalse(track.stale)
        carried = resets.area_judged(track, "2026-09-27T23:36:16+00:00")
        self.assertEqual((True, resets.READ_BEFORE), (carried.stale, carried.because))
        self.assertEqual(READ_BEFORE_DAILY_RESET.format(clock=local(at("2026-09-28T00:00:00"))), carried.sentence())
        self.assertFalse(resets.area_judged(track, "2026-09-28T00:38:49+00:00").stale)
        self.assertIs(track, resets.area_judged(track, None), "a read time not known changes nothing")

    def test_the_weekly_words(self) -> None:
        track = resets.Judged("weekly", False, at("2026-09-28T07:30:00"))
        said = resets.area_judged(track, "2026-09-28T07:00:00+00:00").sentence()
        reset = at("2026-09-28T07:30:00").astimezone()
        self.assertEqual(READ_BEFORE_WEEKLY_RESET.format(day=reset.strftime("%A"), clock=reset.strftime("%H:%M")), said)

    def test_a_stale_track_stays_its_own_sentence(self) -> None:
        stale = resets.Judged("daily", True, at("2026-09-28T00:00:00"), "last_modified")
        self.assertIs(stale, resets.area_judged(stale, "2026-09-27T23:00:00+00:00"))


class TheCommandCentersTicksTests(HisThreeReads, unittest.TestCase):
    def test_the_daily_crafts_row_of_a_list_carried_from_before_the_reset(self) -> None:
        archive = self.as_of("2026-09-28T00:40:00")
        account = AccountState.load(archive)
        moment = at("2026-09-28T00:40:00")
        account.areas["dailycrafting"] = AreaStatus("dailycrafting", True, at="2026-09-27T23:36:16+00:00",
                                                    last_observed="2026-09-27T23:36:16+00:00")
        rows = {r["name"]: r for r in command.checklist(account, mine.Mine(), ProjectStore(), {}, {}, moment,
                                                         archive=archive)["rows"]}
        # The row's short form, the whole sentence on hover (block 41, section 1g).
        self.assertEqual("Not counted yet: the game's list is yesterday's.", rows["Daily crafts"]["state"])
        self.assertEqual(READ_BEFORE_DAILY_RESET.format(clock=local(at("2026-09-28T00:00:00"))),
                         rows["Daily crafts"]["state_whole"])
        self.assertEqual("5 of 5 done", rows["Wizard's Vault, daily"]["state"], "its own list was read after it")

    def test_a_rift_is_judged_by_the_weekly_track(self) -> None:
        account = SimpleNamespace(area_observed=lambda area: True, areas={"achievements": AreaStatus(
            "achievements", True, at="2026-09-28T07:40:00+00:00")}, achievement=lambda i: None)
        judged = {"weekly": resets.Judged("weekly", True, at("2026-09-28T07:30:00"), "last_modified")}
        state, done = command.api_progress(account, SimpleNamespace(key="rift:7061"), {"rifts": []}, judged)
        self.assertEqual((judged["weekly"].sentence(), False), (state, done))


class OneCopyOfTheRuleTests(unittest.TestCase):
    def test_his_own_ticks_are_kept_by_the_resets_day_and_week(self) -> None:
        for moment in ("2026-09-27T23:59:59", "2026-09-28T00:00:00", "2026-09-28T07:29:59", "2026-09-28T07:30:00",
                       "2026-10-04T23:00:00", "2026-10-05T07:30:00"):
            now = at(moment)
            self.assertEqual(resets.day_key(now), mine.today(now), moment)
            self.assertEqual(resets.week_key(now), mine._week(now), moment)
        self.assertEqual("2026-W39", mine._week(at("2026-09-28T07:29:59")), "the week of Monday 21 September")
        self.assertEqual("2026-W40", mine._week(at("2026-09-28T07:30:00")))
        self.assertEqual("2026-W40", mine._week(at("2026-10-05T07:29:59")))
        self.assertEqual("2026-W41", mine._week(at("2026-10-05T07:30:00")))

    def test_no_second_copy_of_the_rule(self) -> None:
        import inspect

        self.assertFalse(hasattr(mine, "DAILY_RESET"))
        self.assertFalse(hasattr(mine, "WEEKLY_RESET"))
        self.assertNotIn("timedelta(hours=7", inspect.getsource(mine))
        from compass.mcp import unlocks

        self.assertIs(resets.next_daily_reset, unlocks.next_daily_reset)


if __name__ == "__main__":
    unittest.main()
