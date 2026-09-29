"""The tests that land lines "minutes ago" run on today's noon, never the wall clock (block 34, section 11e;
the check of 3ac3cd2, Finding 6: at a clock of 00:10, 15 tests of these files failed - "100 minutes ago" was
yesterday).  The truth runs them at made clocks of 00:10 and 00:45; this guards that every such file keeps
to the midday clock, and that the clock is what it says."""

from __future__ import annotations

import datetime as _dt
import re
import unittest
from pathlib import Path

from tests import compass_support
from tests.compass_support import MiddayDatetime, midday_clock_off, midday_clock_on

ROOT = Path(__file__).resolve().parents[1]
ON = "setUpModule, tearDownModule = midday_clock_on, midday_clock_off"


class EveryFileThatLandsLinesKeepsToMidday(unittest.TestCase):
    def test_every_file_calling_the_hearing_is_on_the_midday_clock(self) -> None:
        calling = [path for path in sorted((ROOT / "tests").glob("test_*.py"))
                   if re.search(r"\.heard_at_once\(", path.read_text(encoding="utf-8"))]
        self.assertGreaterEqual(len(calling), 14)
        off = [path.name for path in calling if ON not in path.read_text(encoding="utf-8")]
        self.assertEqual([], off)


class TheClockItself(unittest.TestCase):
    def test_noon_today_running_on_and_plain_datetimes(self) -> None:
        midday_clock_on()
        try:
            now = _dt.datetime.now()
            self.assertIs(MiddayDatetime, _dt.datetime)
            self.assertEqual(12, now.hour)
            self.assertEqual(_dt.date.today(), now.date())
            utc = _dt.datetime.now(tz=_dt.timezone.utc)
            self.assertIs(type(utc), compass_support._BUILTIN_DATETIME, "a plain datetime, whatever makes it")
            self.assertTrue(isinstance(utc, _dt.datetime))
            midday_clock_on()                          # asked twice: nothing moves
            self.assertEqual(12, _dt.datetime.now().hour)
            midday_clock_off()
            self.assertIs(MiddayDatetime, _dt.datetime)
        finally:
            midday_clock_off()
        self.assertIsNot(MiddayDatetime, _dt.datetime)


if __name__ == "__main__":
    unittest.main()
