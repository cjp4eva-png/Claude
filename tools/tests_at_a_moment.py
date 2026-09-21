"""Run test modules with the clock set to another moment - in this process only.

    python tools/tests_at_a_moment.py "2026-09-21 00:02" tests.test_the_drops_feed_keeps_up [more modules]

Nothing on the PC changes.  Inside this one process, ``datetime.datetime.now``,
``utcnow`` and ``today``, ``datetime.date.today`` and ``time.time`` answer from
the moment given (local time, as the PC reads it), and advance with the real
seconds that pass, so waits and timeouts still work.  For another time zone,
start it with the zone set for this process alone, e.g. ``TZ=IST-05:30`` (the
C runtime's own form: UTC+05:30).

Block 14, section 1b (list item 78): the Drops feed's tests took the real clock,
wrote events "two minutes ago" and asked for today, and failed every night in
the minutes after local midnight.  They now stand on a fixed moment they name;
this is how that is shown to hold at 00:02, 00:04, 23:58 and in a half-hour
zone, without waiting for midnight.  It is installed before the tests or
Compass are imported, so a module that does ``from datetime import datetime``
gets the forced clock too; what the C runtime reads for itself
(``time.localtime()`` with no argument, a file's modification time) is not
moved.
"""

from __future__ import annotations

import datetime as _dt
import sys
import time as _time
import unittest
from pathlib import Path

REAL_DATETIME, REAL_DATE, REAL_TIME = _dt.datetime, _dt.date, _time.time


def install(moment: _dt.datetime) -> float:
    """Force the clock of this process to ``moment`` (naive = local); returns the offset in seconds."""
    target = moment.astimezone().timestamp() if moment.tzinfo is None else moment.timestamp()
    offset = target - REAL_TIME()

    def forced_time() -> float:
        return REAL_TIME() + offset

    class ForcedDateTime(REAL_DATETIME):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001, ANN206
            return cls.fromtimestamp(forced_time(), tz)

        @classmethod
        def utcnow(cls):  # noqa: ANN206
            return cls.fromtimestamp(forced_time(), _dt.timezone.utc).replace(tzinfo=None)

        @classmethod
        def today(cls):  # noqa: ANN206
            return cls.fromtimestamp(forced_time())

    class ForcedDate(REAL_DATE):
        @classmethod
        def today(cls):  # noqa: ANN206
            return cls.fromtimestamp(forced_time())

    _dt.datetime = ForcedDateTime            # type: ignore[misc]
    _dt.date = ForcedDate                    # type: ignore[misc]
    _time.time = forced_time                 # type: ignore[assignment]
    return offset


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    moment = REAL_DATETIME.fromisoformat(argv[0])
    install(moment)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    now = _dt.datetime.now().astimezone()
    print(f"the clock in this run: {now.isoformat(timespec='seconds')} "
          f"(UTC{now.strftime('%z')[:3]}:{now.strftime('%z')[3:]}); the PC's own clock is not touched")
    suite = unittest.defaultTestLoader.loadTestsFromNames(argv[1:])
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
