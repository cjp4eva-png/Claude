"""Each drop is judged once, remembered on disk (block 20, section 3; list item 116).

Until block 20 the window kept what it had judged in memory only, so every start
judged the whole day again and wrote it into state/alerts/log.jsonl: the scratch log
of block 19 grew from 3,882 to 5,058 lines over its window starts.  Now a start reads
the keys of today's lines already in the log, a judgement is written once, and again
only when its reading changes.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.alerts import NOT_YET, Alerts, Fired, read_log
from compass.screens import settings as screen
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_alerts_sound_at_once import DAGGER, a_line, a_window, now_stamp
from tests.test_the_drop_record import message

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off


def lines(app: AppState) -> int:
    path = Alerts.log_file(app.settings.storage.state_directory)
    return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0


def a_judgement(at: str, *, rule: int | None = None, why: str = "") -> Fired:
    return Fired(at=at, item_id=DAGGER, name="Viper's Abomination Dagger", quantity=1, worth=83452000,
                 character="Babyrasta", map_name="", rule=rule, sound="gong.wav" if rule else "", silent_because=why)


class JudgedOnceTests(unittest.TestCase):
    def test_a_fresh_drop_heard_and_judged_has_one_line(self) -> None:
        app = a_window()
        fired = app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        app._write_the_alerts_log(fired)              # as the hearing writes it
        app._write_the_alerts_log(fired)              # ...and the day's judge, the same reading
        self.assertEqual(1, lines(app))

    def test_a_wait_that_settles_is_written_again_with_its_new_reason_once(self) -> None:
        app = a_window()
        at = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        app._write_the_alerts_log([a_judgement(at, why=NOT_YET)])
        app._write_the_alerts_log([a_judgement(at, rule=2)])
        app._write_the_alerts_log([a_judgement(at, rule=2)])
        self.assertEqual(2, lines(app))
        said = read_log(app.settings.storage.state_directory)
        self.assertEqual([2, None], [row["rule"] for row in said], "the newest reading first")

    def test_a_second_start_writes_nothing_the_log_holds(self) -> None:
        root = temp_root()
        first = AppState(make_settings(root))
        at = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        judged = [a_judgement(at, rule=2), a_judgement(at.replace("+00:00", "1+00:00") if "." in at else at, why=NOT_YET)]
        first._write_the_alerts_log(judged)
        written = lines(first)
        box = screen.what_the_alerts_did(read_log(first.settings.storage.state_directory, limit=20000))
        second = AppState(make_settings(root))
        second._write_the_alerts_log(judged)
        self.assertEqual(written, lines(second), "the second start adds 0 lines")
        self.assertEqual(box, screen.what_the_alerts_did(read_log(second.settings.storage.state_directory,
                                                                  limit=20000)))
        second._write_the_alerts_log([a_judgement(at, why="a louder one was already sounding for this burst")])
        self.assertEqual(written + 1, lines(second), "a reading that changed is written")

    def test_a_line_of_another_day_is_not_remembered(self) -> None:
        root = temp_root()
        app = AppState(make_settings(root))
        yesterday = (_dt.datetime.now(tz=_dt.timezone.utc) - _dt.timedelta(days=2)).isoformat()
        app._write_the_alerts_log([a_judgement(yesterday, rule=2)])
        again = AppState(make_settings(root))
        self.assertEqual({}, again._judged_in_the_log("2000-01-01", lambda at: str(at)[:10]))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
