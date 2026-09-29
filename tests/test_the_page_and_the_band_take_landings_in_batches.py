"""Block 29, section 4: the page and the band take landings in batches (the flood test's
Findings 4 and 6; the block-28 check's Finding 1).

Under his festival hour each landing brought the band's question - every verdict of today
evaluated again - and an append answer built over every verdict of today; the page asked
one append per landing and asked the band again at once after every answer.  Now the band
reads the alerts as they were decided; the append answer brings what changed on today since
the page's view of it - rows that landed, rows a read judged again, rows gone - with the
day's heading and the line above the days from its running counts, in the whole tab's words;
the page keeps one append question on its way and asks the band about once a second while
drops keep landing; an answer that carries a new judging never starts the quick-answer pause.
"""

from __future__ import annotations

import datetime as _dt
import time
import unittest

from compass.blackbox import today
from compass.screens import settings as settings_screen
from tests.compass_support import rows_of
from tests.test_a_read_judges_only_the_waiting import settled
from tests.test_alerts_sound_at_once import a_read
from tests.test_the_day_is_judged_the_same_both_ways import DUST, a_day, a_line, a_window

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc


def page_merge(held: dict, fresh: dict) -> list[dict]:
    """What the page does with an append answer (web/drops.js changedOnTheView): the rows
    gone and changed taken out, the rows that came put in at their time, newest first."""
    day = [one for one in held["days"] if one["day"] == fresh["day"]][0]
    had = {row["key"] for row in day["rows"]}
    gone = set(fresh.get("gone") or ())
    changed = {row["key"]: row for row in fresh["rows"] if row["key"] in had}
    kept = [changed.get(row["key"], row) for row in day["rows"] if row["key"] not in gone]
    new = sorted((row for row in fresh["rows"] if row["key"] not in changed), key=lambda row: row["at"], reverse=True)
    out, i, j = [], 0, 0
    while i < len(new) or j < len(kept):
        if j >= len(kept) or (i < len(new) and new[i]["at"] >= kept[j]["at"]):
            out.append(new[i])
            i += 1
        else:
            out.append(kept[j])
            j += 1
    return out


def shown_words(rows: list[dict]) -> list[tuple]:
    return [(r["key"], r["name"], r["kind"], r["from"], r["waiting"], r["worth"]) for r in rows]


class TheAppendAnswerTests(unittest.TestCase):
    def a_burst(self, view: dict) -> tuple:
        app = a_window(reads_ago=(200.0,))
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 120, every=12.0))]
        for line in lines[:40]:
            app._write_the_alerts_log(app.heard_at_once(line))
        held = app.drops_screen(**view)
        newest = max(row["at"] for row in rows_of(held))
        for line in lines[40:]:                           # a burst ...
            app._write_the_alerts_log(app.heard_at_once(line))
        a_read(app, {DUST: 400}, minutes_ago=0.2)          # ... and a read that confirms the dust in it
        app.judge_the_waiting("a new read of what he holds")
        settled(app)
        fresh = app.drops_since(day=today(), after=newest, changed=held["today_seq"], built=held["today_judged"],
                                which=view.get("which", ""), search=view.get("search", ""),
                                view={"from": held["since"], "to": held["until"], "shown": str(held["shown"]),
                                      "drops": str(held["drops"]), "every": ""})
        return app, held, fresh

    def test_after_a_burst_the_appended_page_reads_as_the_whole_tab(self) -> None:
        for view in ({}, {"which": "drops"}, {"search": "Pile"}):
            app, held, fresh = self.a_burst(view)
            whole = app.drops_screen(**view)
            day = [one for one in whole["days"] if one["day"] == today()][0]
            self.assertEqual(day["heading"], fresh["heading"], f"the day's heading, word for word ({view})")
            self.assertEqual(whole["count"], fresh["count"], f"the line above the days, word for word ({view})")
            self.assertEqual(shown_words(day["rows"]), shown_words(page_merge(held, fresh)),
                             f"the rows the page holds after it ({view})")
            for name in ("shown", "read", "recorded", "drops"):
                self.assertEqual(day[name], fresh["day_counts"][name], name)
            self.assertTrue(fresh["rows"], "rows came")

    def test_a_page_holding_an_older_judging_is_told_to_ask_the_whole_tab(self) -> None:
        app, held, _ = self.a_burst({})
        app._build_today()
        fresh = app.drops_since(day=today(), after="", changed=held["today_seq"], built=held["today_judged"])
        self.assertGreater(fresh["today_judged"], held["today_judged"])
        self.assertNotIn("seq", fresh, "no changes by number against a different judging")

    def test_the_heading_says_when_its_rows_were_last_read(self) -> None:
        # "read at" is when the rows on the screen were read: the day is built once and its
        # rows are added to as drops land and reads judge them again, so it moves with each
        # change of a row - not the window's start (it said "read at 17:31" at 18:31 in the
        # festival run before this).
        from unittest import mock

        import compass.keptday as keptday

        app = a_window(reads_ago=(200.0,))
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 6, every=12.0))]
        app._write_the_alerts_log(app.heard_at_once(lines[0]))
        built = app.kept_today().read_at
        later = _dt.datetime.now(tz=UTC) + _dt.timedelta(minutes=7)
        with mock.patch.object(keptday, "utc_now", lambda: later):
            for line in lines[1:]:
                app._write_the_alerts_log(app.heard_at_once(line))
        self.assertEqual(later, app.kept_today().read_at)
        self.assertGreater(later, built)
        whole = [one for one in app.drops_screen()["days"] if one["day"] == today()][0]
        self.assertTrue(whole["heading"].endswith(f"read at {later.astimezone():%H:%M}"), whole["heading"])


class TheBandTests(unittest.TestCase):
    def test_the_band_is_what_the_day_built_whole_says(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        for n, (at, items, curr) in enumerate(a_day(start, 90)):
            app._write_the_alerts_log(app.heard_at_once(a_line(at, items, curr, n + 1)))
        band = app.band()
        with app._heard_cond:
            played = {f"{one.at}|{one.item_id}" for one in app._heard_sounded}
        app._build_today()
        decided = [one for one in app.judge_today() if one.sounded]
        whole = settings_screen.band(decided)
        self.assertIsNotNone(band)
        self.assertEqual((whole["key"], whole["label"], whole["name"]), (band["key"], band["label"], band["name"]),
                         "the band's alert is the one the day built whole sounds")
        # ...and its fold counts every alert of the day that sounded - decided so, or played
        # the moment it landed and out-louded after (block 17's rule, kept).
        others = played | {f"{one.at}|{one.item_id}" for one in decided}
        self.assertEqual(settings_screen.MORE_TODAY.format(count=len(others) - 1), band["more"])

    def test_the_band_never_judges_the_day_for_a_question(self) -> None:
        from unittest import mock

        import compass.alerts as alerts_module

        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        for n, (at, items, curr) in enumerate(a_day(start, 60)):
            app._write_the_alerts_log(app.heard_at_once(a_line(at, items, curr, n + 1)))
        with mock.patch.object(alerts_module, "evaluate", side_effect=AssertionError("judged the day")):
            for _ in range(20):
                app.band()
                app.heard_since(0, wait=0)

    def test_a_read_that_moves_a_row_wakes_the_held_question_with_the_band(self) -> None:
        app = a_window(reads_ago=(200.0,))
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=10)
        for n in range(10):
            app._write_the_alerts_log(app.heard_at_once(a_line(start + _dt.timedelta(seconds=30 * n),
                                                                {DUST: 1}, {}, n + 1)))
        seq = app.heard_since(0, wait=0)["seq"]
        a_read(app, {DUST: 400}, minutes_ago=0.1)
        started = time.monotonic()
        app.judge_the_waiting("a new read of what he holds")
        said = app.heard_since(seq, wait=5)
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertTrue(said["landed"], "a row a read changed reaches the page as a landing does")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
