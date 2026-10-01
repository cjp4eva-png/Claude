"""Block 37, section 2 (THE list item 186, his 94; the overlay-1 check's Finding 2): a drop that lands in a window's
first seconds never freezes its Drops tab.

The check served a window, appended one drop line to the record the moment it said it was loaded - while its warm-up
was on "the first reads", judging today's drops whole for the first time - and /api/drops never answered again, four
times out of four, one of them on the code both PCs ran.  The window's stacks said why: the judging thread held the
judging lock while it waited for today's first build to finish (``kept_today``), and that build, about to land the
lines heard since it began, was waiting for the judging lock.  Every ask of the Drops tab then waited behind them both,
until the window was closed.

Now a line heard while today's first build runs in another thread waits for it holding no lock, in its place on the
queue, and is judged the moment it is over - once - and the window's log says it waits and that it was judged; and the
judging never waits for another thread's build while it holds the judging lock.
"""

from __future__ import annotations

import threading
import time
import unittest

from tests.compass_support import midday_clock_off, midday_clock_on
from tests.test_alerts_sound_at_once import DAGGER, a_line, a_window, now_stamp
from tests.test_the_drop_record import message

#: Its lines land "a moment ago" on the clock of today's noon, whatever the hour it runs at (block 34, section 11e).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off


def a_slow_first_build(app, seconds: float = 1.0) -> threading.Event:  # noqa: ANN001
    """Today's first build made slow where a whole day's judging is slow - reading the day - so a line can be heard
    while it runs: the build has set its flag and not yet landed the lines heard since it began."""
    real = app._read_the_day
    reading = threading.Event()

    def slow(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        reading.set()
        time.sleep(seconds)
        return real(*args, **kwargs)

    app._read_the_day = slow
    return reading


class ADropHeardWhileTodayIsFirstJudgedTests(unittest.TestCase):
    def test_it_waits_for_the_first_build_and_is_judged_once_when_it_is_over(self) -> None:
        app = a_window()
        reading = a_slow_first_build(app)
        # The warm-up's first reads: "today's alerts" judges today's drops whole, the first time.
        first_reads = threading.Thread(target=app.judge_today, name="the first reads", daemon=True)
        first_reads.start()
        self.assertTrue(reading.wait(10), "today's first build began")
        line = a_line(message(now_stamp(), {DAGGER: 1}))
        judged: list = []
        with self.assertLogs(app.log, level="INFO") as said:
            judging = threading.Thread(target=lambda: judged.append(app.heard_at_once(line)), name="the judging",
                                       daemon=True)
            judging.start()
            judging.join(15)
            first_reads.join(15)
            self.assertFalse(judging.is_alive(), "the judging of a drop heard meanwhile never freezes")
            self.assertFalse(first_reads.is_alive(), "today's first build ends")
        started = time.monotonic()
        kept = app.kept_today()
        self.assertLess(time.monotonic() - started, 1.0, "the Drops tab's day answers at once")
        mine = [entry for entry in kept.asc if entry.base.dedup_key.startswith(str(line["key"]) + ":")]
        self.assertEqual(1, len(mine), "the drop is judged once: one row for its one thing")
        self.assertEqual([(2, "gong.wav")], [(one.rule, one.sound) for one in judged[0] if one.sounded],
                         "and its alert decided as it is when it lands")
        words = [record.getMessage() for record in said.records]
        name = "Viper's Abomination Dagger"
        self.assertIn(f"a drop heard while today's drops are first judged waits: {name}", words)
        self.assertTrue(any(w.startswith(f"a drop heard while today's drops are first judged was judged: {name} "
                                         "(it waited ") for w in words), words)

    def test_during_the_first_reads_the_log_says_so(self) -> None:
        app = a_window()
        reading = a_slow_first_build(app)
        app._warming = "the first reads"
        first_reads = threading.Thread(target=app.judge_today, daemon=True)
        first_reads.start()
        self.assertTrue(reading.wait(10))
        with self.assertLogs(app.log, level="INFO") as said:
            app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        first_reads.join(15)
        self.assertIn("a drop heard during the first reads waits: Viper's Abomination Dagger",
                      [record.getMessage() for record in said.records])

    def test_the_judging_never_waits_for_another_thread_s_build_under_its_lock(self) -> None:
        # The belt: whatever reaches the judging while another thread builds today - a line heard before the load,
        # judged the moment it lands - is registered and handed to that build, never waited for under the lock.
        app = a_window()
        line = a_line(message(now_stamp(), {DAGGER: 1}))
        with app._today_done:
            app._today_building = True               # another thread is building today
        started = time.monotonic()
        with app.judging_lock(), self.assertLogs(app.log, level="INFO") as said:
            self.assertEqual([], app._judge_one(line))
        self.assertLess(time.monotonic() - started, 1.0, "no wait under the judging lock")
        self.assertIn("a drop heard while today's drops are judged whole is judged with them: "
                      "Viper's Abomination Dagger", [record.getMessage() for record in said.records])
        with app._today_done:
            app._today_building = False
        kept = app.kept_today()                      # that build, run now: the line is in it, once
        self.assertEqual(1, sum(1 for entry in kept.asc if entry.base.dedup_key.startswith(str(line["key"]) + ":")))

    def test_with_today_kept_nothing_waits_and_nothing_is_said(self) -> None:
        app = a_window()
        app.kept_today()
        with self.assertNoLogs(app.log, level="INFO"):
            fired = app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        self.assertEqual([(2, "gong.wav")], [(one.rule, one.sound) for one in fired if one.sounded])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
