"""Block 33, section 4: a late drop line for a past day never lands in today (the check of
28 September, Finding 9).

The window put every drop line it heard or followed into today's kept day with no look at
the line's own time - so CHINO-DESKTOP's journal merged after a day off, or a drop heard a
moment before midnight and judged after it, counted in today: one 2-item line of 25 Sep
appended to a copy of his store put 25 Sep from 6,408 to 6,410 recorded (right) and today
from 1,484 to 1,486 (wrong).  Now the one funnel every heard line goes through
(``AppState._judge_one``) refuses a line of another day and the log says so, the kept day
refuses one itself as the belt (``KeptDay.land``), and the line reaches its own day by
itself: the record is read as it grows, the day's rows are part of its kept key, so the key
changes and the day is judged whole again at its next look.
"""

from __future__ import annotations

import datetime as _dt
import json
import time
import unittest
from unittest import mock

from compass import droprecord
from compass.judged import folder_of
from compass.keptday import KeptDay
from compass.server import AppState
from compass.yours import short_day
from tests.test_alerts_sound_at_once import DAGGER, DUST, a_line, a_window, now_stamp
from tests.test_each_drop_is_judged_once import lines
from tests.test_the_drop_record import message

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc


def yesterday_noon() -> _dt.datetime:
    """Noon of yesterday on his clock: a past day's time whatever hour the test runs at."""
    return (_dt.datetime.now().astimezone() - _dt.timedelta(days=1)).replace(hour=12, minute=0, second=0,
                                                                              microsecond=0)


def stamp(at: _dt.datetime) -> str:
    """DRF's stamp of that moment, as ``now_stamp`` writes it: UTC, seven digits."""
    at = at.astimezone(UTC)
    return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond:06d}0Z"


def the_words(count: int = 1) -> str:
    """The log's sentence for the late lines of one pass, its day in the words the window uses: one line a
    day, with the count (block 34, section 11d)."""
    from compass.words import counted

    return f"{counted(count, 'drop line')} for {short_day(yesterday_noon())} arrived late: put with that day"


def yesterday_line(items: dict, ordinal: int = 1, seconds: float = 0.0) -> dict:
    return a_line(message(stamp(yesterday_noon() + _dt.timedelta(seconds=seconds)), items), ordinal=ordinal)


def head_of(app: AppState, day: str) -> dict:
    """The kept file's head: its key and how many rows it was written for."""
    path = folder_of(app.settings.storage.state_directory) / f"{day}.judged"
    return json.loads(path.read_bytes().partition(b"\n")[0])


class TheFunnelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)

    def test_a_line_of_yesterday_heard_now_never_lands_in_today_and_the_log_says_so(self) -> None:
        line = yesterday_line({DAGGER: 1})
        said: list[str] = []
        with mock.patch.object(self.app.log, "info", lambda words, *a: said.append(words % a)):
            fired = self.app.heard_at_once(line)
            self.assertEqual([], [w for w in said if "arrived late" in w], "said when its pass ends, not per line")
            self.app.say_the_late_days()
        self.assertEqual([], fired, "nothing of it sounds")
        self.assertEqual([], self.app.today_kept()["rows"])
        self.assertFalse(self.app._today.heard(line["key"]), "the kept day never took it")
        self.assertTrue(self.app._judged_already(line), "registered as heard: a second copy is skipped")
        self.assertEqual([], self.app._heard_sounded)
        self.assertFalse(self.app.heard_since(0, wait=0.05)["landed"], "the page's held question is not woken")
        self.assertEqual(0, lines(self.app), "no alert line for it")
        self.assertEqual(1, said.count(the_words()), said)

    def test_a_line_of_today_lands_as_before(self) -> None:
        line = a_line(message(now_stamp(), {DAGGER: 1}))
        fired = self.app.heard_at_once(line)
        self.assertEqual(["Viper's Abomination Dagger"], [one.name for one in fired])
        self.assertEqual(1, len(self.app.today_kept()["rows"]))
        self.assertTrue(self.app._today.heard(line["key"]))

    def test_the_follower_hands_a_late_line_to_the_funnel_and_today_stays_empty(self) -> None:
        line = yesterday_line({DAGGER: 1})
        said: list[str] = []
        with mock.patch.object(self.app.log, "info", lambda words, *a: said.append(words % a)):
            self.app.follow_the_record()
            time.sleep(0.4)
            writer = droprecord.Writer(self.app.settings, machine="DEDICATED-PC")
            writer.put(line)
            writer.stop()
            ends = time.monotonic() + 5
            while not (self.app._judged_already(line) and self.app.judging_done()) and time.monotonic() < ends:
                time.sleep(0.05)
        self.assertTrue(self.app._judged_already(line), "the follower handed it to the judging")
        self.assertEqual([], self.app.today_kept()["rows"])
        self.assertFalse(self.app.heard_since(0, wait=0.2)["landed"])
        self.assertEqual(1, said.count(the_words()), said)


class TheBeltTests(unittest.TestCase):
    def test_the_kept_day_itself_refuses_another_days_line(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        day = app.today_kept()["day"]
        kept = KeptDay.built_from(day, [], app._day_inputs(day, app.trades_asked_at()), row_of=app.drops_row_of,
                                  counted=0)
        events = lambda drop: app._events_of(drop, app.graph)  # noqa: E731
        late = yesterday_line({DAGGER: 1})
        self.assertEqual([], kept.land(late, events))
        self.assertEqual((0, 0, 0, False), (kept.rows, kept.landed, kept.counted, kept.heard(late["key"])),
                         "nothing of the day moved for it")
        todays = a_line(message(now_stamp(), {DAGGER: 1}), ordinal=2)
        self.assertTrue(kept.land(todays, events))
        self.assertEqual((1, 1, 1, True), (kept.rows, kept.landed, kept.counted, kept.heard(todays["key"])))


class TheLineReachesItsOwnDayTests(unittest.TestCase):
    def test_the_late_line_reaches_its_own_day_and_its_kept_key_changes_by_itself(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        # What a past day's kept verdicts are named by (server._keeper): the game build and
        # the reference's versions, which the test graph has none of - without them nothing
        # is kept and this test would prove nothing.
        app.graph.market.game_build = 1
        app.graph.reference.versions = {}
        app.graph.curated = None
        yday = yesterday_noon().strftime("%Y-%m-%d")
        self.assertIsNotNone(app._keeper(yday, app.trades_asked_at(), app._market_prices()), "the keeper is made")
        app.DAY_AGAIN_SECONDS = 0.0              # the minute's hold between two reads of a day, off
        writer = droprecord.Writer(app.settings, machine="DEDICATED-PC")
        writer.put(yesterday_line({DUST: 2}))
        writer.stop()
        first = app._day_verdicts(yday)
        self.assertEqual((1, False), (len(first["verdicts"]), first["kept"]), "judged whole; nothing kept before")
        before = head_of(app, yday)
        self.assertEqual(1, before["rows"])
        writer = droprecord.Writer(app.settings, machine="DEDICATED-PC")
        writer.put(yesterday_line({DAGGER: 1, DUST: 1}, ordinal=2, seconds=9))
        writer.stop()
        self.assertEqual(3, len(app._record_events(yday)), "the record read as it grows holds the late line's rows")
        said: list[str] = []
        with mock.patch.object(app.log, "info", lambda words, *a: said.append(words % a)):
            second = app._day_verdicts(yday)
            third = app._day_verdicts(yday)
        self.assertEqual((3, False), (len(second["verdicts"]), second["kept"]), "its rows changed: judged whole again")
        after = head_of(app, yday)
        self.assertNotEqual(before["key"], after["key"], "the kept key changed by itself: the rows are part of it")
        self.assertEqual(3, after["rows"])
        self.assertTrue(third["kept"], "taken as kept at the look after")
        reads = [one for one in said if one.startswith(f"read {yday} for the Drops tab")]
        self.assertEqual(2, len(reads), said)
        self.assertNotIn(", its verdicts as kept", reads[0])
        self.assertIn(", its verdicts as kept", reads[1])
        self.assertEqual([], app.today_kept()["rows"], "today never took the line")


class OneLineADayPerPassTests(unittest.TestCase):
    """A whole late day merged in one pass is said once, with its count (block 34, section 11d; the check of
    3ac3cd2, Finding 4: 1,940, 1,801 and 6,948 identical lines for CHINO-DESKTOP's 25, 26 and 27 Sep)."""

    def test_a_late_day_of_1801_lines_is_one_line(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        said: list[str] = []
        with mock.patch.object(app.log, "info", lambda words, *a: said.append(words % a)):
            for n in range(1801):
                app.judge_later(yesterday_line({DAGGER: 1}, ordinal=n + 1, seconds=n))
            app.end_of_the_pass()
            ends = time.monotonic() + 60
            while not app.judging_done() and time.monotonic() < ends:
                time.sleep(0.05)
        late = [w for w in said if "arrived late" in w]
        self.assertEqual([the_words(1801)], late)
        self.assertEqual("1,801 drop lines for", late[0][:20])
        self.assertEqual([], app.today_kept()["rows"])

    def test_two_days_in_one_pass_are_two_lines_and_the_next_pass_starts_again(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        said: list[str] = []
        before = yesterday_noon() - _dt.timedelta(days=1)
        with mock.patch.object(app.log, "info", lambda words, *a: said.append(words % a)):
            app.heard_at_once(yesterday_line({DAGGER: 1}, ordinal=1))
            app.heard_at_once(a_line(message(stamp(before), {DAGGER: 1}), ordinal=2))
            app.heard_at_once(yesterday_line({DAGGER: 1}, ordinal=3, seconds=5))
            app.say_the_late_days()
            app.say_the_late_days()
        late = [w for w in said if "arrived late" in w]
        self.assertEqual([the_words(2), f"1 drop line for {short_day(before)} arrived late: put with that day"], late)


if __name__ == "__main__":
    unittest.main()
