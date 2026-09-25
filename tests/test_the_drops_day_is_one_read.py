"""Step 6, block 7, section 3: a day's rows and a day's count come from one read.

The rows were kept for the reader's ten minutes while the count beside them was
read from the archive on every request, so the heading held two numbers from two
moments: "163 of the newest 163 read, out of 5,563 recorded that day" on 18
September, where the 163 were read when the day held 163.  Now a day whose count
has moved is read again before the tab answers - at most once a minute - and the
count shown is the one taken with the rows.
"""

from __future__ import annotations

import datetime as _dt
import sqlite3
import unittest
from pathlib import Path

from compass.server import AppState

from tests.compass_support import make_settings, rows_of, temp_root
from tests.test_graph import NOW, build_world

#: The day these tests read, and the moment its events stand on - never the real
#: clock (block 14, section 1b; list item 78).  The events used to be pinned to
#: the top of the current UTC hour and read back as the local day, which is
#: another day in a half-hour time zone and in the hour after local midnight.
#: Local noon of a day that has passed is that day in any zone.
TODAY = "2026-09-20"
MOMENT = _dt.datetime(2026, 9, 20, 12, 0).astimezone().astimezone(_dt.timezone.utc)


def an_archive(path: Path) -> None:
    """Black Box's archive, in the shape the real one declares (schema 1)."""
    from tests.test_blackbox_reader import SCHEMA

    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
    conn.execute("INSERT INTO maps VALUES (1330,'Hearth''s Glow','Tyria','Public','')")
    conn.execute("INSERT INTO currencies VALUES (1,'Coin','c.png','')")
    conn.execute("INSERT INTO sources VALUES (1,'drf','x','CHINO-DESKTOP','','',0,0,0,0,'','')")
    conn.commit()
    conn.close()


def add_events(path: Path, how_many: int, *, first: int = 1) -> None:
    """``how_many`` things that dropped on TODAY, one a second from its noon."""
    conn = sqlite3.connect(path)
    when = MOMENT
    for n in range(first, first + how_many):
        conn.execute("INSERT OR IGNORE INTO items VALUES (?,?,'Exotic','CraftingMaterial',"
                     "'x.png',0,1,'',NULL,NULL,0,NULL,NULL,80,NULL,0)", (100 + n, f"Thing {n}"))
        conn.execute("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")",
                     (n, f"k{n}", 1, "CHINO-DESKTOP", (when + _dt.timedelta(seconds=n)).isoformat(),
                      "", "Babyrasta", 0, "item", 100 + n, 1, 1330, "drf-live", 100, "live",
                      None, None, 0.0, 0.0, 0.0))
    conn.commit()
    conn.close()


class OneRead(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.archive = self.root / "blackbox" / "archive.db"
        an_archive(self.archive)
        add_events(self.archive, 12)
        self.settings = make_settings(self.root, archive_path=str(self.archive))
        self.state = AppState(self.settings)
        self.state.load()

    def heading(self) -> str:
        said = self.state.drops_screen(since=TODAY, until=TODAY)
        return (said.get("days") or [{}])[0].get("heading", "")

    def numbers(self) -> tuple[int, int]:
        said = self.state.drops_screen(since=TODAY, until=TODAY)
        day = (said.get("days") or [{}])[0]
        return int(day.get("read") or 0), int(day.get("recorded") or 0)

    def test_the_two_numbers_are_of_one_moment(self) -> None:
        read, recorded = self.numbers()
        self.assertEqual(12, read)
        self.assertEqual(12, recorded)

    def test_a_day_that_moved_is_read_again_before_the_tab_answers(self) -> None:
        self.assertEqual((12, 12), self.numbers())
        add_events(self.archive, 8, first=100)                 # he played on
        # The rows were read less than a minute ago, so the tab keeps what it has -
        # and keeps the count that came with it: never 12 rows beside 20 recorded.
        read, recorded = self.numbers()
        self.assertEqual(read, recorded, f"{read} read beside {recorded} recorded")
        self.state._drops_days[TODAY]["read_at"] -= _dt.timedelta(seconds=90)
        self.assertEqual((20, 20), self.numbers(), "a minute on, the day is read again")

    def test_it_is_read_again_at_most_once_a_minute(self) -> None:
        self.numbers()
        reads: list[str] = []
        real = self.state.reader().archive.feed

        def watched(**kw):                                     # noqa: ANN003, ANN202
            reads.append(str(kw.get("day")))
            return real(**kw)

        self.state.reader().archive.feed = watched             # type: ignore[method-assign]
        add_events(self.archive, 5, first=200)
        for _ in range(4):
            self.numbers()
        self.assertEqual([], reads, "four asks in the same minute read the day none")
        self.state._drops_days[TODAY]["read_at"] -= _dt.timedelta(seconds=90)
        self.numbers()
        self.assertEqual(1, len(reads), "and one after the minute")

    def test_the_heading_says_when_the_rows_were_read(self) -> None:
        from compass.screens import drops as screen

        said = self.heading()
        self.assertIn(" · read at ", said, said)
        clock = said.split(" · read at ")[-1]
        self.assertRegex(clock, r"^\d\d:\d\d$")
        self.assertEqual(screen.READ_AT.format(clock=clock), f"read at {clock}")

    def test_nothing_else_on_the_tab_changed(self) -> None:
        said = self.state.drops_screen(since=TODAY, until=TODAY)
        self.assertEqual("Drops", said["title"])
        self.assertIn("everything you picked up", said["subline"])
        self.assertIn("12 shown", said["count"])
        self.assertIn("drops among them", said["count"])
        self.assertEqual(12, len(rows_of(said)))


class WhenTheArchiveCannotBeRead(unittest.TestCase):
    def test_the_rows_already_read_stay_on_the_screen(self) -> None:
        root = temp_root()
        build_world(root)
        archive = root / "blackbox" / "archive.db"
        an_archive(archive)
        add_events(archive, 4)
        state = AppState(make_settings(root, archive_path=str(archive)))
        state.load()
        self.assertEqual(4, len(rows_of(state.drops_screen(since=TODAY, until=TODAY))))
        held = state._drops_days[TODAY]["verdicts"]
        archive.unlink()                                       # the NAS stopped answering
        state._drops_days[TODAY]["read_at"] -= _dt.timedelta(seconds=90)
        state._drops_days[TODAY]["counted"] = -1               # anything, so it wants a read
        from unittest import mock

        with mock.patch.object(type(state.reader().archive), "present",
                               property(lambda self: False)),              mock.patch.object(type(state.reader().archive), "unreachable",
                               property(lambda self: "the NAS is not answering since 10:12")):
            self.assertIs(held, state._day_verdicts(TODAY, 99)["verdicts"],
                          "what was read before the NAS stopped stays")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
