"""Block 23, section 1: the Drops tab answers at once on a big day (list item 125).

His window on DEDICATED-PC took 18.33, 7.89 and 6.32 s to answer /api/drops for 700
rows on 25 September, and a drop showed about 20 s after it happened.  Today was
judged whole on every call: DEDICATED-PC still has Black Box's old live file, so the
reader counted as live and never held the day, and the band judged it whole again
for every drop heard.  Now today's rows are kept: judged once, added to as each drop
is heard - with the verdict it was given the moment it landed - and judged again
only behind the screen, when a read lands.  A visit never judges.
"""

from __future__ import annotations

import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import compass.drops as drops_module
from compass import droprecord, keptday
from compass.blackbox import today
from tests.compass_support import rows_of
from tests.test_alerts_sound_at_once import DAGGER, DUST, a_line, a_read, a_window, message, now_stamp

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

ROOT = Path(__file__).resolve().parent.parent


class Counted:
    """read_day, and the rows judged one at a time as they land (the kept day's one
    judging of a row, block 29, section 2), counted where the window calls them."""

    def __init__(self) -> None:
        self.reads = 0
        self.judged = 0
        self.hold = None                         # an Event a read waits on, when set
        self._read_day = drops_module.read_day
        self._land = keptday.KeptDay.land

    def read_day(self, *a, **kw):                # noqa: ANN002, ANN003, ANN201
        self.reads += 1
        if self.hold is not None:
            self.hold.wait(10)
        return self._read_day(*a, **kw)

    def land(self, kept, *a, **kw):              # noqa: ANN001, ANN002, ANN003, ANN201
        self.judged += 1
        return self._land(kept, *a, **kw)


def names(said: dict) -> list[str]:
    """The names on a Drops tab answer (its days' rows) or on a since answer (its rows)."""
    return [row["name"] for row in (rows_of(said) if "days" in said else said.get("rows") or [])]


def settled(app, seconds: float = 10.0) -> None:  # noqa: ANN001
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        with app._today_done:
            if not app._today_building:
                return
        time.sleep(0.02)
    raise AssertionError("the build behind the screen did not finish")


class TodayIsKeptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = a_window()
        self.count = Counted()
        patches = (mock.patch.object(drops_module, "read_day", self.count.read_day),
                   mock.patch.object(keptday.KeptDay, "land",
                                     lambda kept, *a, **kw: self.count.land(kept, *a, **kw)))
        for one in patches:
            one.start()
            self.addCleanup(one.stop)
        self.addCleanup(self.app._stop.set)

    def test_a_visit_never_judges_the_day(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        first = self.app.drops_screen()
        self.assertEqual(1, self.count.reads, "the first ask with nothing kept judges the day")
        for _ in range(5):
            said = self.app.drops_screen()
            self.app.band()
            self.app.judge_today()
        self.assertEqual(1, self.count.reads, "five visits, five bands, five judges: no read at all")
        self.assertEqual(names(first), names(said))

    def test_a_drop_heard_is_added_with_the_verdict_it_was_given(self) -> None:
        self.app.drops_screen()
        judged, reads = self.count.judged, self.count.reads
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        self.assertEqual(judged + 1, self.count.judged, "judged once, the moment it landed")
        said = self.app.drops_screen()
        self.assertEqual(["Viper's Abomination Dagger"], names(said))
        self.assertEqual(reads, self.count.reads, "and never again for the tab")
        self.assertEqual(judged + 1, self.count.judged)
        self.assertEqual("", rows_of(said)[0]["waiting"], "he held none: a drop at once")

    def test_the_line_above_the_days_moves_with_what_lands(self) -> None:
        """Block 24, section 7: the answer that appends carries the count line in the
        whole tab's words, for the rows the tab now shows."""
        self.app.heard_at_once(a_line(message(now_stamp(-2), {DAGGER: 1})))
        held = self.app.drops_screen()
        newest = max(row["at"] for row in rows_of(held))
        self.app.heard_at_once(a_line(message(now_stamp(), {DUST: 3}), ordinal=2))
        fresh = self.app.drops_since(day=today(), after=newest)
        self.assertNotEqual(held["count"], fresh["count"])
        self.assertEqual(self.app.drops_screen()["count"], fresh["count"])
        self.assertTrue(fresh["count"].startswith("2 shown today"), fresh["count"])

    def test_since_returns_only_what_landed_after_the_stamp(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(-2), {DAGGER: 1})))
        held = self.app.drops_screen()
        newest = max(row["at"] for row in rows_of(held))
        self.assertEqual([], self.app.drops_since(day=today(), after=newest)["rows"])
        self.app.heard_at_once(a_line(message(now_stamp(), {DUST: 3}), ordinal=2))
        fresh = self.app.drops_since(day=today(), after=newest)
        self.assertEqual(["Pile of Crystalline Dust"], names(fresh))
        self.assertIn("2 recorded", fresh["heading"])
        self.assertEqual(held["today_judged"], fresh["today_judged"], "appended, not judged again")

    def test_the_stamp_moves_when_a_drop_is_heard(self) -> None:
        self.app.drops_screen()
        before = self.app.stamps()["stamps"]["drops"]
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        self.assertNotEqual(before, self.app.stamps()["stamps"]["drops"])

    def test_a_read_landing_confirms_a_waiting_row_behind_the_screen(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(-60), {DUST: 3})))
        said = self.app.drops_screen()
        self.assertTrue(rows_of(said)[0]["waiting"], "he held dust already: it waits for the next read")
        judged = said["today_judged"]
        a_read(self.app, {DUST: 8}, minutes_ago=0.1)           # the next read holds three more
        self.app.judge_the_waiting("a new read of what he holds")
        ends = time.monotonic() + 5
        while time.monotonic() < ends and not self.app.judging_done():
            time.sleep(0.02)
        after = self.app.drops_screen()
        self.assertEqual("", rows_of(after)[0]["waiting"], "confirmed without a visit asking for it")
        self.assertEqual(judged, after["today_judged"], "the waiting one judged again, never the day (block 29, 3)")
        self.assertEqual(1, self.count.reads, "no build behind the screen")

    def test_a_visit_during_the_rebuild_is_answered_at_once_with_the_kept_rows(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        kept = names(self.app.drops_screen())
        self.count.hold = threading.Event()
        self.app.drops_today_stale("test")
        time.sleep(0.1)
        started = time.monotonic()
        said = self.app.drops_screen()
        took = time.monotonic() - started
        self.count.hold.set()
        settled(self.app)
        self.assertLess(took, 1.0)
        self.assertEqual(kept, names(said))

    def test_landings_during_a_build_queue_exactly_one_more(self) -> None:
        self.app.drops_screen()
        self.count.hold = threading.Event()
        self.app.drops_today_stale("one")
        time.sleep(0.1)
        for why in ("two", "three", "four"):
            self.app.drops_today_stale(why)
        self.count.hold.set()
        settled(self.app)
        self.assertEqual(3, self.count.reads, "the first ask, the build, and one more - never four")

    def test_a_drop_heard_during_a_build_is_not_lost(self) -> None:
        self.app.drops_screen()
        self.count.hold = threading.Event()
        self.app.drops_today_stale("a read")
        time.sleep(0.1)
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        self.count.hold.set()
        settled(self.app)
        self.assertIn("Viper's Abomination Dagger", names(self.app.drops_screen()))

    def test_a_drop_heard_elsewhere_lands_as_a_drop_heard_here_does(self) -> None:
        """Block 29, section 3: the other PC's line in the record the window follows lands as
        a drop heard here lands - judged at once, never a build for it."""
        self.app.drops_screen()
        reads = self.count.reads
        self.app.follow_the_record()
        time.sleep(0.4)
        writer = droprecord.Writer(self.app.settings, machine="DEDICATED-PC")
        writer.put(a_line(message(now_stamp(), {DAGGER: 1})))    # the other PC's hearing, not this window's
        writer.stop()
        ends = time.monotonic() + 5
        while time.monotonic() < ends and not names(self.app.drops_screen()):
            time.sleep(0.05)
        self.app.check_today()
        settled(self.app)
        self.assertEqual(["Viper's Abomination Dagger"], names(self.app.drops_screen()))
        self.assertEqual(reads, self.count.reads, "no day judged whole for it")

    def test_a_new_read_of_the_ledger_is_noticed_at_the_next_refresh(self) -> None:
        from tests.test_alerts_sound_at_once import a_ledger_read

        self.app.drops_screen()
        reads = self.count.reads
        self.app.check_today()
        settled(self.app)
        self.assertEqual(reads, self.count.reads, "nothing landed: nothing judged")
        a_ledger_read(self.app, seconds_from_now=120)
        asked = self.app.trades_asked_at()
        self.app.check_today()
        settled(self.app)
        ends = time.monotonic() + 5
        while time.monotonic() < ends and self.app._today.marks.get("trades_asked") != asked:
            time.sleep(0.05)
        self.assertEqual(asked, self.app._today.marks.get("trades_asked"), "the new read taken")
        self.assertEqual(reads, self.count.reads, "only the rows it can settle judged again: never the day")

    def test_the_account_and_own_reads_judge_the_waiting_again(self) -> None:
        seen = []
        with mock.patch.object(type(self.app), "judge_the_waiting",
                               lambda app, why="", ledger=False: seen.append((why, ledger))):
            self.app._own_read_landed()
        self.assertEqual([("this PC's own read of the account", True)], seen)
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        reload_account = source[source.index("    def _reload_account"):source.index("    def refresh_if_changed")]
        self.assertIn('self.judge_the_waiting("a new read of what he holds")', reload_account)

    def test_the_alerts_read_the_kept_verdicts(self) -> None:
        self.app.drops_screen()
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        fired = self.app.judge_today()
        self.assertEqual(1, self.count.reads)
        self.assertEqual(["Viper's Abomination Dagger"], [one.name for one in fired])


class APastDayIsNeverLiveTests(unittest.TestCase):
    """DEDICATED-PC keeps Black Box's old live file at the default path, so every past
    day counted as live and was judged whole on every visit: 17 September took 8.6 s
    on every call of a copy of his store.  A past day is held like any other now."""

    def test_a_past_day_is_read_once_where_a_live_file_exists(self) -> None:
        import sqlite3

        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root
        from tests.test_graph import build_world
        from tests.test_the_drops_feed_keeps_up import DAY, MOMENT, an_empty_archive, an_event

        root = temp_root()
        build_world(root)
        live = an_empty_archive(root / "blackbox" / "live.db", wal=True)
        an_empty_archive(root / "blackbox" / "archive.db")
        with sqlite3.connect(live) as conn:
            an_event(conn, 1, at=MOMENT.isoformat(), key="live-1", machine="CHINO-DESKTOP")
        app = AppState(make_settings(root))
        app.load()
        self.assertTrue(app.reader().live_here)
        count = Counted()
        with mock.patch.object(drops_module, "read_day", count.read_day):
            for _ in range(4):
                said = app.drops_screen(since=DAY, until=DAY, dates_set=True)
        self.assertEqual(1, count.reads, "four visits of a past day, one read")
        self.assertEqual(["Vial of Powerful Blood"], [row["name"] for row in rows_of(said)])


class ThePageTests(unittest.TestCase):
    def test_the_page_takes_the_kept_day_whole_when_it_was_judged_again(self) -> None:
        # Asked at once, or once after the question that runs - never calling it off
        # (block 27, section 1; the behaviour is driven in a browser by
        # test_a_landing_never_calls_a_question_off).
        page = (ROOT / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        landed = page[page.index("function landed(fresh, later)"):page.index("function onTheView(")]
        self.assertIn("judged > d.today_judged", landed)
        self.assertIn("if (rejudged) askAgain();", landed)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
