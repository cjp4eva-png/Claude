"""The health window, built from files a test writes and nothing else.

Every state the owner's board names gets a test, with the board's own words:
alive, idle, waiting, working, standing off, not answering, behind a game
update, a stale data cell, an old backup that is information rather than a
fault, a backup that ran and failed, and a file that cannot be read.

The last test is the one that matters most on a machine holding a 755 MB drop
archive and a NAS share: the window writes nothing, anywhere.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass import health
from compass.processes import Running

from tests.compass_support import make_settings, temp_root

NOW = _dt.datetime(2026, 9, 12, 23, 51, tzinfo=_dt.timezone.utc)


def stamp(hour: int, minute: int, day: int = 12) -> str:
    return _dt.datetime(2026, 9, day, hour, minute, tzinfo=_dt.timezone.utc).isoformat()


def at(hour: int, minute: int, day: int = 12) -> str:
    """A clock reading, worked out the way the window works it out.

    The words are what these tests pin; whether this computer is an hour ahead
    of UTC is not, and a test that hard-codes both fails on the next machine.
    """
    return health.when(stamp(hour, minute, day))


def day(hour: int, minute: int, day: int = 12) -> str:
    return health.day_and_month(stamp(hour, minute, day))


def days_before(now: _dt.datetime, back: int, hour: int, minute: int) -> str:
    """A stamp exactly ``back`` days before ``now`` on this computer's own clock.

    "Yesterday" is a local day, so a test that wants yesterday has to build it
    in local time: 14:27 UTC is yesterday in New York and today in Brisbane.
    """
    local = now.astimezone() - _dt.timedelta(days=back)
    return local.replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()


class HealthBase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive.db"
        # One archive for the whole of Compass: the window reads the same
        # setting the Drops tab reads, so the fixture names it once.
        self.nas = self.root / "nas"
        # The backup folder is a setting now (correction 12), not a constant.
        self.settings = make_settings(self.root, archive_path=str(self.archive),
                                      backups_directory=str(self.nas))
        self.state = Path(self.settings.storage.state_directory)
        self.running = {"recorder": Running(1, _dt.datetime(2026, 9, 12, 21, 2, tzinfo=_dt.timezone.utc), 84.0),
                        "puller": Running(2, None, 93.0),
                        "refresh": Running(3, None, 32.0)}
        self.tasks = {
            health.BACKUP_TASK: {"last_run": stamp(0, 10, day=13), "next_run": stamp(2, 10, day=13),
                                 "result": "0", "failed": False, "trouble": ""},
            health.COMBINE_TASK: {"last_run": stamp(22, 40), "next_run": stamp(1, 40, day=13),
                                  "result": "0", "failed": False, "trouble": ""},
        }
        self.write_recorder()
        self.write_puller()
        self.write_refresh()
        self.write_manifest()
        self.write_nas({"DEDICATED-PC": _dt.datetime(2026, 9, 13, 0, 10, tzinfo=_dt.timezone.utc),
                        "CHINO-DESKTOP": _dt.datetime(2026, 9, 13, 0, 10, tzinfo=_dt.timezone.utc)})
        self.write_archive({"CHINO-DESKTOP": stamp(23, 12), "DEDICATED-PC": stamp(9, 1, day=10)})

    # -- what the programs write -------------------------------------------

    def write_recorder(self, **over: Any) -> None:
        body = {
            "alive": True, "checked_at": stamp(23, 50), "api_key": "healthy",
            "requests_made": 5853, "machine": "Dedicated-PC",
            "jobs": {
                "prices": {"interval_minutes": 5.0, "next_due": stamp(23, 52),
                           "last": {"records": 27987, "finished_at": stamp(23, 47)}},
                "holdings": {"interval_minutes": 10.0, "next_due": stamp(23, 58)},
                "account": {"interval_minutes": 30.0, "next_due": stamp(0, 18, day=13),
                            "last": {"records": 188, "finished_at": stamp(23, 48)}},
                "transactions": {"interval_minutes": 6.0, "next_due": stamp(23, 55)},
                "listings": {"interval_minutes": 60.0, "next_due": stamp(0, 45, day=13)},
            },
            # Since block 17 the recorder listens to DRF and says so here.
            "drf": {"state": "listening", "reason": "", "since": stamp(21, 2), "messages_today": 12,
                    "last_message_at": stamp(23, 49), "raw_path": "", "machine": "DEDICATED-PC"},
        }
        body.update(over)
        self._write(self.state / "market" / "market-health.json", body)
        (self.state / "market" / "recorder.pid").write_text("Dedicated-PC pid=1 run\n", encoding="utf-8")

    def write_puller(self, **over: Any) -> None:
        body = {"written_at": stamp(23, 50), "requests": 103210, "queued": 0,
                "missing": {"item": 607}, "cached": {"items": 74101},
                "requests_per_second_last_5_min": 1.4, "eta_hours": 0.0,
                "next_check_at": stamp(0, 50, day=13)}
        body.update(over)
        self._write(self.state / "gw2app" / "health.json", body)
        (self.state / "gw2app" / "puller.pid").write_text("Dedicated-PC pid=2 run\n", encoding="utf-8")

    def write_refresh(self, **over: Any) -> None:
        body = {"written_at": stamp(23, 50), "alive": True, "doing": "waiting for the next hour",
                "source": None, "progress": None, "passes": 3, "adoptions": 1,
                "game_build": 205780, "game_update": None, "next_due": stamp(0, 22, day=13),
                "backoff_until": None,
                "last_adoption": {"source": "wardrobe", "at": stamp(22, 2)},
                "behind_the_update": []}
        body.update(over)
        self._write(self.state / "refresh" / "health.json", body)
        (self.state / "refresh" / "refresh.pid").write_text("Dedicated-PC pid=3 run\n", encoding="utf-8")

    def write_manifest(self, sources: dict[str, Any] | None = None, **over: Any) -> None:
        body: dict[str, Any] = {"generated_at": stamp(23, 50), "game_build": 205780,
                                "game_update": None, "sources": sources or {
                                    "wardrobe": {"name": "wardrobe", "status": "current", "file": "w",
                                                 "game_build": 205780, "fetched_at": stamp(22, 2),
                                                 "last_checked": stamp(22, 2)},
                                    "estreya": {"name": "estreya", "status": "current", "file": "e",
                                                "game_build": 205780, "fetched_at": stamp(1, 0, day=9),
                                                "last_checked": stamp(1, 0, day=9)}}}
        body.update(over)
        self._write(Path(self.settings.reference.directory) / "manifest.json", body)

    def write_nas(self, computers: dict[str, _dt.datetime]) -> None:
        for pc, at in computers.items():
            archive = self.nas / pc / "archive.db"
            archive.parent.mkdir(parents=True, exist_ok=True)
            archive.write_text("x", encoding="utf-8")
            import os
            os.utime(archive, (at.timestamp(), at.timestamp()))

    def write_archive(self, newest: dict[str, str], *, fresh: bool = False,
                      drops: dict[str, int] | None = None) -> None:
        if fresh:
            self.archive.unlink(missing_ok=True)
        conn = sqlite3.connect(self.archive)
        conn.execute("CREATE TABLE IF NOT EXISTS events (machine TEXT, occurred_at TEXT)")
        conn.executemany("INSERT INTO events VALUES (?, ?)", sorted(newest.items()))
        # Older rows, so a count is something a test can add up.
        for pc, many in (drops or {}).items():
            conn.executemany("INSERT INTO events VALUES (?, ?)",
                             [(pc, stamp(1, 0, day=9))] * max(0, many - 1))
        conn.commit()
        conn.close()

    @staticmethod
    def _write(path: Path, body: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body), encoding="utf-8")

    # -- the picture, with the outside world faked -------------------------

    def picture(self, now: _dt.datetime = NOW) -> dict[str, Any]:
        def look(pid: int | None) -> Running | None:
            return {1: self.running.get("recorder"), 2: self.running.get("puller"),
                    3: self.running.get("refresh")}.get(pid)

        with mock.patch.object(health, "look_at", side_effect=look), \
             mock.patch.object(health, "archive_path", return_value=self.archive), \
             mock.patch.object(health, "task_info", side_effect=lambda name: self.tasks.get(name, {})):
            return health.picture(self.settings, now=now, fresh=True)

    def old_picture(self, now: _dt.datetime = NOW) -> dict[str, Any]:
        """Black Box's three old drop cards - Recording, Backed up to the NAS,
        Combined from every PC - built by their own functions: since block 17
        (section 9) the window draws the three new cards instead, and these
        stay tested for as long as their code is kept."""
        from compass import nas

        with mock.patch.object(health, "archive_path", return_value=self.archive), \
             mock.patch.object(health, "task_info", side_effect=lambda name: self.tasks.get(name, {})):
            root = health.backups_folder(self.settings)
            backups, trouble = health.nas_backups(root)
            backup_task, combine_task = health._black_box_tasks(self.settings, now, backups)
            rows = [health._recording_row(now, backups, combine_task, backup_task, self.settings),
                    health._backup_row(now, backups, trouble, backup_task),
                    health._combine_row(now, combine_task, nas_down=nas.words(root))]
        return {"programs": [], "drops": [r.to_dict() for r in rows]}

    def row(self, picture: dict[str, Any], key: str) -> dict[str, Any]:
        for group in ("programs", "drops"):
            for r in picture[group]:
                if r["key"] == key:
                    return r
        raise AssertionError(f"no row called {key}")

    def cell(self, picture: dict[str, Any], key: str) -> dict[str, Any]:
        for c in picture["data"]:
            if c["key"] == key:
                return c
        raise AssertionError(f"no cell called {key}")


class EverythingRunningTests(HealthBase):
    def test_the_header_says_everything_running(self) -> None:
        p = self.picture()
        self.assertEqual("everything running", p["header"])
        self.assertEqual([], p["problems"])
        self.assertEqual("DEDICATED-PC", p["machine"])
        self.assertEqual(NOW.astimezone().strftime("%H:%M"), p["clock"])
        self.assertEqual(health.FOOTER, p["footer"])

    def test_the_recorder_row_is_the_boards_words(self) -> None:
        row = self.row(self.picture(), "recorder")
        self.assertEqual("Market recorder", row["name"])
        self.assertEqual("alive", row["chip"])
        self.assertEqual(f"Prices every 5 min: swept 27,987 items at {at(23, 47)}, next {at(23, 52)}", row["saying"])
        self.assertEqual("Holdings and wallet every 10 min · account areas every 30 min · "
                         "trades every 6 min · full depth hourly", row["notes"][0])
        self.assertEqual(f"API key healthy · 5,853 requests since {at(21, 2)} · 84 MB", row["notes"][1])

    def test_the_puller_row_when_everything_is_cached(self) -> None:
        row = self.row(self.picture(), "puller")
        self.assertEqual("gw2.app puller", row["name"])
        self.assertEqual("idle", row["chip"])
        self.assertEqual(f"Everything cached; checks again at {at(0, 50, day=13)}", row["saying"])
        # What it does now (block 41, section 7): its item pages, each read again after a game update.
        self.assertEqual("74,101 item pages, each read again after a game update · 103,210 pages read since it "
                         "started · 607 items gw2.app does not have · 93 MB", row["notes"][0])

    def test_the_refresh_row_when_it_is_waiting(self) -> None:
        row = self.row(self.picture(), "refresh")
        self.assertEqual("Refresh job", row["name"])
        self.assertEqual("waiting", row["chip"])
        self.assertEqual(f"Waiting for the next hourly check at {at(0, 22, day=13)}", row["saying"])
        self.assertEqual(f"Game build 205780, unchanged since {day(1, 0, day=9)} · "
                         f"last adoption: wardrobe at {at(22, 2)} · 32 MB", row["notes"][0])

    def test_the_four_data_cells(self) -> None:
        p = self.picture()
        account = self.cell(p, "account")
        self.assertEqual(("Account read", "3 min ago", f"{at(23, 48)} · next {at(0, 18, day=13)}"),
                         (account["label"], account["value"], account["detail"]))
        prices = self.cell(p, "prices")
        self.assertEqual(("Prices", "4 min ago", f"{at(23, 47)} · 27,987 items"),
                         (prices["label"], prices["value"], prices["detail"]))
        build = self.cell(p, "build")
        self.assertEqual(("Game build", "205780", f"unchanged since {day(1, 0, day=9)}"),
                         (build["label"], build["value"], build["detail"]))
        reference = self.cell(p, "reference")
        self.assertEqual("2 of 2 current", reference["value"])
        self.assertIn("newest: wardrobe", reference["detail"])
        self.assertIn("oldest: estreya", reference["detail"])


class TheProgramsStopTests(HealthBase):
    def test_a_program_that_is_gone_says_its_task_will_put_it_back(self) -> None:
        # The whole reason this window exists: silence is a fault, not quiet.
        self.write_recorder(checked_at=stamp(23, 50))
        self.running["recorder"] = None
        row = self.row(self.picture(), "recorder")
        self.assertEqual("not answering", row["chip"])
        self.assertTrue(row["problem"])
        self.assertEqual(f"Nothing heard since {at(23, 50)}, 1 minutes ago", row["saying"])
        self.assertEqual(f"Its task restarts it within 5 minutes. If this line is still red at "
                         f"{at(23, 56)}, something else is wrong.", row["notes"][0])
        self.assertEqual(f"Last price sweep {at(23, 47)} · log stopped {at(23, 50)}", row["notes"][1])
        self.assertEqual("1 problem", self.picture()["header"])

    def test_a_program_that_is_alive_and_silent_is_frozen_not_gone(self) -> None:
        """The 10 September fault: a hung recorder holds its lock, so the task's
        new copy is refused and no restart can ever come.  Telling him to wait
        for one was advice that could not work."""
        self.write_recorder(checked_at=stamp(23, 37))
        row = self.row(self.picture(), "recorder")
        self.assertEqual("frozen", row["chip"])
        self.assertEqual("bad", row["tone"], "red and flashing, like the other")
        self.assertTrue(row["problem"])
        self.assertIn(f"but nothing heard since {at(23, 37)}, 14 minutes ago", row["saying"])
        self.assertEqual("Its task cannot replace it while it is frozen: end pythonw.exe PID 1 "
                         "in Task Manager, and the task starts a fresh copy within 5 minutes.",
                         row["notes"][0])

    def test_a_deadline_that_has_already_passed_says_so_instead(self) -> None:
        """The window said "still red at 12:17" at 12:39.  Now, once a restart
        should have happened and has not, the note says that."""
        self.write_recorder(checked_at=stamp(23, 30))
        self.running["recorder"] = None
        row = self.row(self.picture(), "recorder")
        self.assertEqual("It should have been restarted by now; something else is wrong.",
                         row["notes"][0])

    def test_a_program_whose_process_has_gone(self) -> None:
        # The health file is fresh and the process is not there: a file says
        # what a program believed, never that it still exists.
        self.running["puller"] = None
        row = self.row(self.picture(), "puller")
        self.assertEqual("not answering", row["chip"])
        self.assertTrue(row["problem"])

    def test_the_refresh_job_is_restarted_by_the_puller_not_a_task(self) -> None:
        self.write_refresh(written_at=stamp(23, 51))
        self.running["refresh"] = None
        row = self.row(self.picture(), "refresh")
        self.assertEqual(f"The puller restarts it within a minute. If this line is still red at "
                         f"{at(23, 52)}, something else is wrong.", row["notes"][0])

    def test_every_deadline_is_in_the_future_not_the_past(self) -> None:
        """Counted forward from the window's own clock at every refresh."""
        import re

        self.write_recorder(checked_at=stamp(23, 50))
        self.write_puller(written_at=stamp(23, 50))
        self.write_refresh(written_at=stamp(23, 50))
        for key in ("recorder", "puller", "refresh"):
            self.running[key] = None
        picture = self.picture()
        for key in ("recorder", "puller", "refresh"):
            note = self.row(picture, key)["notes"][0]
            found = re.search(r"still red at (\d\d:\d\d)", note)
            self.assertIsNotNone(found, note)
            self.assertGreaterEqual(found.group(1), NOW.astimezone().strftime("%H:%M"), note)

    def test_two_problems_are_counted(self) -> None:
        self.write_recorder(checked_at=stamp(23, 30))
        self.running["puller"] = None
        self.assertEqual("2 problems", self.picture()["header"])


class TheOtherStatesTests(HealthBase):
    def test_the_refresh_job_standing_off(self) -> None:
        self.write_refresh(backoff_until=3600.0, last_error_at=stamp(22, 41))
        row = self.row(self.picture(), "refresh")
        self.assertEqual("standing off", row["chip"])
        self.assertEqual("warn", row["tone"])
        self.assertEqual(f"The API asked for less at {at(22, 41)}; trying again at {at(0, 51, day=13)}", row["saying"])

    def test_the_refresh_job_working(self) -> None:
        self.write_refresh(doing="refreshing api-achievements", source="api-achievements",
                           progress="3 of 5 chunks")
        row = self.row(self.picture(), "refresh")
        self.assertEqual("working", row["chip"])
        self.assertEqual("Working on achievements, 3 of 5 parts", row["saying"])

    def test_the_puller_working(self) -> None:
        self.write_puller(queued=1200, eta_hours=2.0, requests_per_second_last_5_min=1.5)
        row = self.row(self.picture(), "puller")
        self.assertEqual("working", row["chip"])
        self.assertIn("1,200 left", row["saying"])

    def test_behind_a_game_update(self) -> None:
        self.write_manifest(
            game_build=205900,
            game_update={"build": 205900, "previous": 205780, "seen_at": stamp(17, 4)},
            sources={"api-items": {"name": "api-items", "status": "current", "file": "i",
                                   "game_build": 205900, "fetched_at": stamp(17, 30)},
                     "api-maps": {"name": "api-maps", "status": "current", "file": "m",
                                  "game_build": 205900, "fetched_at": stamp(17, 40)},
                     "api-achievements": {"name": "api-achievements", "status": "current", "file": "a",
                                          "game_build": 205780, "fetched_at": stamp(1, 0, day=10)}})
        self.write_refresh(game_build=205900,
                           game_update={"build": 205900, "previous": 205780, "seen_at": stamp(17, 4)},
                           behind_the_update=["api-achievements"])
        p = self.picture()
        self.assertIsNotNone(p["band"])
        self.assertIn("The game updated on", p["band"])
        self.assertIn("Loading what's new:", p["band"])
        reference = self.cell(p, "reference")
        self.assertEqual("2 of 3 current · 1 still from before the update", reference["value"])
        build = self.cell(p, "build")
        self.assertEqual(f"changed today at {at(17, 4)}", build["detail"])

    def test_a_stale_data_cell(self) -> None:
        # The account read is past its own next-due by more than a sweep's
        # slack: the cell goes red and says when it was due.
        self.write_recorder()
        body = json.loads((self.state / "market" / "market-health.json").read_text(encoding="utf-8"))
        body["jobs"]["account"]["next_due"] = stamp(23, 33)
        body["jobs"]["account"]["last"] = {"records": 188, "finished_at": stamp(23, 3)}
        self._write(self.state / "market" / "market-health.json", body)
        cell = self.cell(self.picture(), "account")
        self.assertTrue(cell["problem"])
        self.assertEqual("48 min ago", cell["value"])
        self.assertEqual(f"{at(23, 3)} · next {at(23, 33)}", cell["detail"])

    def test_a_health_file_that_cannot_be_read(self) -> None:
        (self.state / "refresh" / "health.json").write_text("{not json", encoding="utf-8")
        row = self.row(self.picture(), "refresh")
        self.assertTrue(row["problem"])
        # (C12.8) With the time it went bad and the last good read, never without a time.
        self.assertRegex(row["saying"], r"^health file unreadable since \d\d:\d\d \(")


class TheDropFeedTests(HealthBase):
    def test_the_newest_drop_on_each_computer(self) -> None:
        # Always a time, never "none today" on its own: a drop eleven hours old
        # is information, and the hour it happened is the information.
        row = self.row(self.old_picture(), "recording")
        self.assertEqual("Recording", row["name"])
        self.assertEqual("working", row["chip"])
        # The backup named is the one the last combine actually read: the 00:10
        # one landed after the 22:40 combine, so these drops came through the
        # one before it.
        self.assertEqual(f"Last drop {at(23, 12)} on CHINO-DESKTOP · "
                         f"on {day(9, 1, day=10)} {at(9, 1, day=10)} on DEDICATED-PC · "
                         f"from the {at(22, 10)} backup, combined {at(22, 40)}",
                         row["saying"])
        self.assertFalse(row["problem"])

    def test_yesterdays_drop_says_yesterday_and_which_copy_it_read(self) -> None:
        # The board's line, word for word, from the night it was written: the
        # newest drop was the previous morning and the line said "none today".
        self.write_archive({"CHINO-DESKTOP": days_before(NOW, 1, 10, 27)}, fresh=True)
        row = self.row(self.old_picture(), "recording")
        self.assertEqual(f"Last drop yesterday 10:27 on CHINO-DESKTOP · "
                         f"from the {at(22, 10)} backup, combined {at(22, 40)}",
                         row["saying"])

    def test_a_drop_older_than_yesterday_names_the_day(self) -> None:
        self.write_archive({"CHINO-DESKTOP": days_before(NOW, 4, 22, 14)}, fresh=True)
        said = self.row(self.old_picture(), "recording")["saying"]
        older = _dt.datetime.fromisoformat(days_before(NOW, 4, 22, 14))
        self.assertTrue(said.startswith(f"Last drop on {older.day} {older:%B} 22:14 on CHINO-DESKTOP"),
                        said)

    def test_the_old_machine_name_is_folded_into_the_new_one(self) -> None:
        # GAMING-PC is CHINO-DESKTOP under the name Windows gave it before it
        # was renamed in mid-August 2026.  One computer, one line, the newest
        # drop of the two names.
        self.write_archive({"GAMING-PC": days_before(NOW, 30, 2, 38),
                            "CHINO-DESKTOP": days_before(NOW, 1, 10, 27)}, fresh=True)
        said = self.row(self.old_picture(), "recording")["saying"]
        self.assertEqual(f"Last drop yesterday 10:27 on CHINO-DESKTOP · "
                         f"from the {at(22, 10)} backup, combined {at(22, 40)}", said)
        self.assertEqual(1, said.count("CHINO-DESKTOP"))

    def test_the_old_name_never_reaches_the_screen(self) -> None:
        # Not on any line, in any group, under any heading - including the NAS
        # folder list, which is a screen too.
        self.write_archive({"GAMING-PC": days_before(NOW, 1, 10, 27)}, fresh=True)
        self.write_nas({"GAMING-PC": _dt.datetime(2026, 9, 13, 0, 10, tzinfo=_dt.timezone.utc)})
        self.assertNotIn("GAMING-PC", json.dumps(self.picture()))

    def test_the_counts_of_a_renamed_computer_add_up(self) -> None:
        # What the archive really holds: 1,498,362 drops under the old name and
        # 4,993 under the new, which is one computer with 1,503,355.
        folded = health.fold_renames([("GAMING-PC", 1498362, stamp(6, 38, day=9)),
                                      ("CHINO-DESKTOP", 4993, stamp(14, 27))])
        self.assertEqual({"CHINO-DESKTOP"}, set(folded))
        self.assertEqual(1503355, folded["CHINO-DESKTOP"]["drops"])
        self.assertEqual(stamp(14, 27), folded["CHINO-DESKTOP"]["newest"])

    def test_the_counts_come_back_from_the_archive_itself(self) -> None:
        self.write_archive({"CHINO-DESKTOP": stamp(23, 12)}, fresh=True, drops={"CHINO-DESKTOP": 7})
        found, trouble = health.newest_drop_per_machine(self.archive)
        self.assertEqual("", trouble)
        self.assertEqual(7, found["CHINO-DESKTOP"]["drops"])
        self.assertEqual(stamp(23, 12), found["CHINO-DESKTOP"]["newest"])

    def test_a_computer_with_nothing_on_record(self) -> None:
        self.write_archive({}, fresh=True)
        conn = sqlite3.connect(self.archive)
        conn.execute("CREATE TABLE IF NOT EXISTS events (machine TEXT, occurred_at TEXT)")
        conn.execute("INSERT INTO events VALUES ('CHINO-DESKTOP', NULL)")
        conn.commit()
        conn.close()
        said = self.row(self.old_picture(), "recording")["saying"]
        self.assertTrue(said.startswith("no drops recorded yet on CHINO-DESKTOP"), said)

    def test_an_empty_archive_says_no_drops_recorded_yet(self) -> None:
        self.write_archive({}, fresh=True)
        conn = sqlite3.connect(self.archive)
        conn.execute("CREATE TABLE IF NOT EXISTS events (machine TEXT, occurred_at TEXT)")
        conn.commit()
        conn.close()
        row = self.row(self.old_picture(), "recording")
        self.assertEqual("no drops recorded yet", row["saying"])
        self.assertFalse(row["problem"])

    def test_the_backup_named_is_the_one_the_combine_read(self) -> None:
        # Measured on the owner's own window, 2026-09-13: CHINO-DESKTOP had
        # backed up at 02:10 and the last combine ran at 01:40, so the drops on
        # the screen came through the 00:10 backup - and the line said 02:10.
        self.write_nas({"CHINO-DESKTOP": _dt.datetime(2026, 9, 13, 6, 10, tzinfo=_dt.timezone.utc)})
        self.tasks[health.BACKUP_TASK] = {"last_run": stamp(6, 10, day=13), "next_run": stamp(8, 10, day=13),
                                          "result": "0", "failed": False, "trouble": ""}
        self.tasks[health.COMBINE_TASK] = {"last_run": stamp(5, 40, day=13), "next_run": stamp(8, 40, day=13),
                                           "result": "0", "failed": False, "trouble": ""}
        said = self.row(self.old_picture(), "recording")["saying"]
        self.assertIn(f"from the {at(4, 10, day=13)} backup, combined {at(5, 40, day=13)}", said)
        self.assertNotIn(f"from the {at(6, 10, day=13)} backup", said,
                         "a backup made after the combine has not reached this computer yet")

    def test_a_backup_older_than_the_combine_is_the_one_it_read(self) -> None:
        # A computer that was off has one old copy on the NAS, and that is the
        # copy the combine read, whenever it ran.
        self.write_nas({"CHINO-DESKTOP": _dt.datetime(2026, 9, 10, 6, 10, tzinfo=_dt.timezone.utc)})
        said = self.row(self.old_picture(), "recording")["saying"]
        self.assertIn(f"from the {at(6, 10, day=10)} backup", said)

    def test_it_says_what_it_knows_when_the_combine_cannot_be_asked(self) -> None:
        self.tasks[health.COMBINE_TASK] = {"trouble": "Task Scheduler could not be asked (OSError)"}
        said = self.row(self.old_picture(), "recording")["saying"]
        # With no combine to place it against, the newest backup is all there is.
        self.assertIn(f"from the {at(0, 10, day=13)} backup", said)
        self.assertNotIn("combined", said)

    def test_the_backups_and_the_combine(self) -> None:
        p = self.old_picture()
        backup = self.row(p, "backup")
        self.assertEqual("Backed up to the NAS", backup["name"])
        self.assertEqual("ok", backup["chip"])
        self.assertEqual(f"CHINO-DESKTOP {at(0, 10, day=13)} · DEDICATED-PC {at(0, 10, day=13)} · next {at(2, 10, day=13)}", backup["saying"])
        combine = self.row(p, "combine")
        self.assertEqual("Combined from every PC", combine["name"])
        self.assertEqual(f"{at(22, 40)} · next {at(1, 40, day=13)}", combine["saying"])

    def test_an_old_backup_is_information_not_a_fault(self) -> None:
        # A computer that was off has nothing to back up.  That is not a fault
        # and must never turn a line red.
        self.write_nas({"DEDICATED-PC": _dt.datetime(2026, 9, 13, 0, 10, tzinfo=_dt.timezone.utc),
                        "CHINO-DESKTOP": _dt.datetime(2026, 9, 9, 20, 10, tzinfo=_dt.timezone.utc)})
        row = self.row(self.old_picture(), "backup")
        self.assertEqual("ok", row["chip"])
        self.assertFalse(row["problem"])
        self.assertIn("CHINO-DESKTOP 3 days ago", row["saying"])

    def test_a_backup_that_ran_and_failed_is_red(self) -> None:
        self.tasks[health.BACKUP_TASK] = {"last_run": stamp(22, 10), "next_run": stamp(0, 10, day=13),
                                          "result": "1", "failed": True, "trouble": ""}
        row = self.row(self.old_picture(), "backup")
        self.assertEqual("failed", row["chip"])
        self.assertTrue(row["problem"])
        self.assertEqual(f"Could not reach the NAS at {at(22, 10)} · next try {at(0, 10, day=13)}", row["saying"])
        self.assertIn(f"Last good copies: CHINO-DESKTOP {at(0, 10, day=13)} · DEDICATED-PC {at(0, 10, day=13)}", row["notes"][0])

    def test_a_nas_folder_that_cannot_be_listed_is_red(self) -> None:
        import shutil
        shutil.rmtree(self.nas)
        row = self.row(self.old_picture(), "backup")
        self.assertTrue(row["problem"])
        self.assertIn("could not be listed", row["saying"])

    def test_an_archive_that_cannot_be_read_says_so(self) -> None:
        self.archive.write_text("not a database", encoding="utf-8")
        row = self.row(self.old_picture(), "recording")
        self.assertTrue(row["problem"])
        self.assertIn("could not be read", row["saying"])


class OneArchiveForTheWholeOfCompassTests(HealthBase):
    """The window read %LOCALAPPDATA% while the Drops tab read the setting, so
    the two disagreed about the newest drop and neither said which file it
    meant."""

    def test_the_setting_is_what_the_window_reads(self) -> None:
        self.assertEqual(Path(self.settings.drops.archive_path),
                         health.archive_path(self.settings))

    def test_with_no_setting_it_falls_back_to_the_local_copy(self) -> None:
        class NoDrops:
            drops = None

        said = str(health.archive_path(NoDrops()))
        self.assertTrue(said.endswith(str(Path(*health.ARCHIVE_PARTS))), said)

    def test_the_recording_row_names_the_file_it_read(self) -> None:
        row = self.row(self.old_picture(), "recording")
        self.assertEqual([f"read from {self.archive}"], row["notes"])

    def test_the_window_and_the_drops_tab_name_the_same_newest_drop(self) -> None:
        """Read at the same moment, off the same file, for the same machine."""
        from compass.blackbox import Archive

        mine, trouble = health.newest_drop_per_machine(health.archive_path(self.settings))
        self.assertEqual("", trouble)
        archive = Archive(self.settings.drops.archive_path)
        with archive.open() as conn:
            theirs = {str(m): str(at) for m, at in conn.execute(
                "SELECT machine, MAX(occurred_at) FROM events GROUP BY machine")}
        for machine, held in mine.items():
            self.assertEqual(theirs[machine], held["newest"], machine)

    def test_a_missing_archive_names_the_path_it_tried(self) -> None:
        missing = self.root / "nowhere" / "archive.db"
        found, trouble = health.newest_drop_per_machine(missing)
        self.assertEqual({}, found)
        self.assertIn(str(missing), trouble)


class ItWritesNothingTests(HealthBase):
    def test_building_the_picture_changes_nothing_on_disk(self) -> None:
        # It reads a 755 MB drop archive that a scheduled task is writing, a
        # NAS share, and three programs' health files.  It must be impossible
        # for this window to be the reason any of them breaks.
        before = self._fingerprint()
        self.picture()
        self.picture()
        self.assertEqual(before, self._fingerprint(), "the window wrote something")

    def test_the_archive_is_opened_read_only(self) -> None:
        found, trouble = health.newest_drop_per_machine(self.archive)
        self.assertEqual("", trouble)
        self.assertEqual({"CHINO-DESKTOP", "DEDICATED-PC"}, set(found))
        # And a write through that connection is refused by SQLite itself.
        import sqlite3 as db
        conn = db.connect(self.archive.resolve().as_uri() + "?mode=ro", uri=True)
        with self.assertRaises(db.OperationalError):
            conn.execute("INSERT INTO events VALUES ('x', 'y')")
        conn.close()

    def _fingerprint(self) -> dict[str, tuple[int, int]]:
        found = {}
        for folder in (self.root,):
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    info = path.stat()
                    found[str(path)] = (info.st_size, info.st_mtime_ns)
        return found


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
