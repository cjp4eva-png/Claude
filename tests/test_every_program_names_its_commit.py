"""Every program names the commit it runs (block 51, section 3; question 373 of 7 October).

No program used to say which code it ran: the block-49 install and the block-50 check both reckoned it from the
processes' start times against the commits' times.  Now ONE reader (compass.version) says it - EXPORT.json's "commit"
beside the package's folder, else git's own short sha of HEAD in that folder, else "unknown" - read ONCE when a program
starts (cli.main asks before its command runs) and written as "commit" into every health file: the market recorder's,
the puller's, the refresh job's, the Compass Recorder's, the door's and the window's.  The health page says it on every
program's row, last, after the time - "Alive since 16:16 · 95a1e3f" - and on another PC's window row; `status` prints
it per program; a health file older code wrote says "commit not written", never a blank.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import io
import json
import shutil
import subprocess
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass import cli, health, version
from compass.processes import Running
from tests.compass_support import make_settings, temp_root, with_paths_inside

#: A made commit: these tests never depend on what the code under test is.
MADE = "c0ffee1"
STARTED = _dt.datetime(2026, 10, 7, 20, 16, 47, tzinfo=_dt.timezone.utc)


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "user.name=Compass test", "-c", "user.email=test@example.invalid",
                           "-c", "commit.gpgsign=false", "-c", "core.hooksPath=.no-hooks", *args],
                          cwd=str(folder), capture_output=True, text=True, check=True)
    return done.stdout.strip()


def a_repository(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "made.txt").write_text("a made file\n", encoding="utf-8")
    git(repo, "add", "made.txt")
    git(repo, "commit", "-q", "-m", "made")
    return repo


def the_commit_read(commit: str = MADE) -> Any:
    """This process's commit, as if it had read ``commit`` at its start."""
    return mock.patch.dict(version._RUNNING, {"commit": commit, "read_at": STARTED.isoformat()}, clear=True)


class TheReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_on_a_git_tree_it_is_gits_own_short_sha(self) -> None:
        repo = a_repository(self.root)
        gits_own = git(repo, "rev-parse", "--short", "HEAD")
        self.assertEqual(gits_own, version.read_commit(repo))
        self.assertRegex(gits_own, r"^[0-9a-f]{7,}$")

    def test_beside_an_export_file_it_is_the_exports_commit(self) -> None:
        export = self.root / "95a1e3f"
        export.mkdir()
        (export / version.EXPORT_FILENAME).write_text(json.dumps({"commit": "95a1e3f", "files": 931}), encoding="utf-8")
        self.assertEqual("95a1e3f", version.read_commit(export))

    def test_the_export_file_wins_over_git(self) -> None:
        repo = a_repository(self.root)
        (repo / version.EXPORT_FILENAME).write_text(json.dumps({"commit": "8f645a4"}), encoding="utf-8")
        self.assertEqual("8f645a4", version.read_commit(repo))

    def test_neither_is_unknown(self) -> None:
        bare = self.root / "bare"
        bare.mkdir()
        self.assertEqual("unknown", version.UNKNOWN)
        self.assertEqual(version.UNKNOWN, version.read_commit(bare))
        (bare / version.EXPORT_FILENAME).write_text(json.dumps({"files": 3}), encoding="utf-8")
        self.assertEqual(version.UNKNOWN, version.read_commit(bare), "an export file naming no commit")

    def test_a_folder_inside_another_repository_is_not_that_repositorys_head(self) -> None:
        repo = a_repository(self.root)
        inside = repo / "a-copy-of-the-code"
        inside.mkdir()
        self.assertEqual(version.UNKNOWN, version.read_commit(inside))

    def test_no_git_on_the_pc_is_unknown(self) -> None:
        bare = self.root / "bare"
        bare.mkdir()
        with mock.patch.object(version.subprocess, "run", side_effect=FileNotFoundError("git")):
            self.assertEqual(version.UNKNOWN, version.read_commit(bare))
        with mock.patch.object(version.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 5)):
            self.assertEqual(version.UNKNOWN, version.read_commit(bare))

    def test_git_is_given_five_seconds_and_no_window(self) -> None:
        bare = self.root / "bare"
        bare.mkdir()
        with mock.patch.object(version.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 128, "", "")) as run:
            version.read_commit(bare)
        self.assertEqual(5.0, run.call_args.kwargs["timeout"])
        self.assertEqual(["git", "rev-parse", "--show-toplevel", "--short", "HEAD"], run.call_args.args[0])
        self.assertEqual(str(bare), run.call_args.kwargs["cwd"])
        self.assertEqual(getattr(subprocess, "CREATE_NO_WINDOW", 0), run.call_args.kwargs["creationflags"])


class ReadOnceTests(unittest.TestCase):
    def test_read_at_the_first_ask_and_never_again(self) -> None:
        with mock.patch.dict(version._RUNNING, {}, clear=True), \
                mock.patch.object(version, "read_commit", side_effect=["95a1e3f", "c504fba"]) as reader:
            first = version.running_commit()
            # The tree moves under the running program: what it says does not.
            second = version.running_commit()
            self.assertEqual(("95a1e3f", "95a1e3f"), (first, second))
            self.assertEqual(1, reader.call_count)
            self.assertTrue(version.read_at())

    def test_cli_main_reads_it_before_its_command_runs(self) -> None:
        seen: list[Any] = []
        parsed = argparse.Namespace(func=lambda args: seen.append(dict(version._RUNNING).get("commit")) or 0,
                                    debug=False)
        with mock.patch.dict(version._RUNNING, {}, clear=True), \
                mock.patch.object(version, "read_commit", return_value="95a1e3f"), \
                mock.patch.object(cli, "build_parser") as parser, \
                mock.patch.object(cli, "_refused_on_a_viewer", return_value=""):
            parser.return_value.parse_args.return_value = parsed
            self.assertEqual(0, cli.main(["market", "run"]))
        self.assertEqual(["95a1e3f"], seen)


class TheWordsTests(unittest.TestCase):
    def test_a_health_file_without_the_key_says_so(self) -> None:
        self.assertEqual("commit not written", version.NOT_WRITTEN)
        self.assertEqual(version.NOT_WRITTEN, version.said_by({"written_at": STARTED.isoformat()}))
        self.assertEqual(version.NOT_WRITTEN, version.said_by(None))
        self.assertEqual("95a1e3f", version.said_by({"commit": "95a1e3f"}))

    def test_alive_since_the_time_then_the_commit(self) -> None:
        local = STARTED.astimezone()
        self.assertEqual(f"Alive since {local:%H:%M} · 95a1e3f", version.alive_since(STARTED, {"commit": "95a1e3f"}))
        self.assertEqual(f"Alive since {local:%H:%M} · commit not written", version.alive_since(STARTED, {}))
        self.assertEqual("Alive · 95a1e3f", version.alive_since(None, {"commit": "95a1e3f"}))


class EveryHealthFileCarriesItTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)

    def test_the_doors(self) -> None:
        from compass.mcp import door

        with the_commit_read():
            door.write_health(self.state, port=8800, doing="answering questions")
        self.assertEqual(MADE, door.read_health(self.state)["commit"])

    def test_the_compass_recorders(self) -> None:
        from compass import recorder_program

        program = recorder_program.RecorderProgram(self.settings, start=lambda job: None)
        with the_commit_read():
            program.write_health()
        said = json.loads((recorder_program.program_dir(self.settings) / "health.json").read_text(encoding="utf-8"))
        self.assertEqual(MADE, said["commit"])

    def test_the_pullers(self) -> None:
        from compass.gw2app import Gw2AppPuller

        class Http:
            def get_json(self, url: str, **kw: Any) -> Any:
                return {"id": 1}

        puller = Gw2AppPuller(self.settings, http=Http(), item_ids=lambda: [5])
        with the_commit_read():
            self.assertEqual(MADE, puller.health_payload()["commit"])

    def test_the_refresh_jobs(self) -> None:
        from compass.refresh import RefreshJob
        from tests.test_a_long_pull_is_not_silence import SlowStore, _Quiet

        store = SlowStore(0.0)
        job = RefreshJob(self.settings, store_provider=lambda: store, build_provider=lambda: 208039, logger=_Quiet())
        with the_commit_read():
            self.assertEqual(MADE, job.health_payload()["commit"])

    def test_the_windows_beat_and_its_start(self) -> None:
        from tests.test_alerts_sound_at_once import a_window

        app = a_window()
        self.addCleanup(app._stop.set)
        with the_commit_read():
            app.beat()
        beat = json.loads((Path(app.settings.storage.state_directory) / "window" / health.WINDOW_BEAT)
                          .read_text(encoding="utf-8"))
        self.assertEqual((MADE, STARTED.isoformat()), (beat["commit"], beat["started_at"]))


class TheMarketRecordersTests(unittest.TestCase):
    def test_the_market_recorders(self) -> None:
        from tests.test_market import MarketBase

        class Made(MarketBase):
            def runTest(self) -> None:  # noqa: N802 - unittest's own name
                pass

        made = Made()
        made.setUp()
        self.addCleanup(shutil.rmtree, made.root, True)
        with the_commit_read():
            self.assertEqual(MADE, made.recorder().health_payload()["commit"])


class TheHealthPageTests(unittest.TestCase):
    """The rows, read from made health files: each program's last line its start and its commit."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        self.now = _dt.datetime.now(tz=_dt.timezone.utc)
        self.began = self.now - _dt.timedelta(hours=2)
        self.alive = Running(pid=31208, started_at=self.began, memory_mb=40.0)

    def write(self, *parts: str, said: dict[str, Any]) -> None:
        path = self.state.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(said), encoding="utf-8")

    def rows(self) -> dict[str, health.Row]:
        with mock.patch.object(health, "look_at", return_value=self.alive), \
                mock.patch.object(health, "pid_in", return_value=31208):
            return {row.key: row for row in (health._recorder_row(self.settings, self.now),
                                              health._puller_row(self.settings, self.now),
                                              health._refresh_row(self.settings, self.now),
                                              health._door_row(self.settings, self.now))}

    def made_health_files(self, *, refresh_commit: str | None = "8f645a4") -> None:
        stamp = self.now.isoformat()
        self.write("market", "market-health.json", said={"checked_at": stamp, "commit": "46595cc", "jobs": {}})
        self.write("gw2app", "health.json", said={"written_at": stamp, "commit": "2e2f807", "queued": 0})
        refresh = {"written_at": stamp, "game_build": 208039, "next_due": stamp}
        if refresh_commit:
            refresh["commit"] = refresh_commit
        self.write("refresh", "health.json", said=refresh)
        self.write("door", "door.json", said={"on": True, "port": 8800})
        self.write("door", "health.json", said={"alive": True, "pid": 25168, "port": 8800, "written_at": stamp,
                                                "doing": "answering questions", "commit": "95a1e3f"})

    def test_every_programs_row_ends_with_its_start_and_its_commit(self) -> None:
        self.made_health_files()
        since = f"Alive since {self.began.astimezone():%H:%M}"
        rows = self.rows()
        self.assertEqual({"recorder": f"{since} · 46595cc", "puller": f"{since} · 2e2f807",
                          "refresh": f"{since} · 8f645a4", "door": f"{since} · 95a1e3f"},
                         {key: row.notes[-1] for key, row in rows.items()})
        self.assertEqual(["answering questions", f"{since} · 95a1e3f"], rows["door"].notes)

    def test_a_health_file_older_code_wrote_says_commit_not_written(self) -> None:
        self.made_health_files(refresh_commit=None)
        row = self.rows()["refresh"]
        self.assertEqual(f"Alive since {self.began.astimezone():%H:%M} · commit not written", row.notes[-1])

    def test_a_frozen_program_says_its_commit_after_its_start(self) -> None:
        self.made_health_files()
        old = (self.now - _dt.timedelta(minutes=20)).isoformat()
        self.write("gw2app", "health.json", said={"written_at": old, "commit": "2e2f807", "queued": 0})
        row = self.rows()["puller"]
        self.assertTrue(row.saying.startswith(f"Alive since {self.began.astimezone():%H:%M} · 2e2f807, "
                                              "but nothing heard since "), row.saying)

    def test_another_pcs_window_row_says_its_windows(self) -> None:
        peers = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP"
        peers.mkdir(parents=True)
        said = {"machine": "CHINO-DESKTOP", "written_at": self.now.isoformat(), "read_mirror_at": self.now.isoformat(),
                "window_open": True, "window_words": "its window: open", "commit": "95a1e3f",
                "started_at": self.began.isoformat()}
        (peers / "health.json").write_text(json.dumps(said), encoding="utf-8")
        with mock.patch.object(health, "machine_name", lambda: "DEDICATED-PC"):
            [row] = health._peer_rows(self.settings, self.now)
        self.assertEqual(f"Alive since {self.began.astimezone():%H:%M} · 95a1e3f", row.notes[-1])
        # A window there that older code runs writes neither: said so, never a blank.
        del said["commit"], said["started_at"]
        (peers / "health.json").write_text(json.dumps(said), encoding="utf-8")
        with mock.patch.object(health, "machine_name", lambda: "DEDICATED-PC"):
            [row] = health._peer_rows(self.settings, self.now)
        self.assertEqual("Alive · commit not written", row.notes[-1])
        # Its window closed: no commit line, nothing runs there.
        said["window_open"], said["window_words"] = False, "its window: not open"
        (peers / "health.json").write_text(json.dumps(said), encoding="utf-8")
        with mock.patch.object(health, "machine_name", lambda: "DEDICATED-PC"):
            [row] = health._peer_rows(self.settings, self.now)
        self.assertFalse(any(note.startswith("Alive") for note in row.notes), row.notes)

    def test_the_viewers_file_carries_its_windows_commit(self) -> None:
        beat = {"written_at": self.now.isoformat(), "commit": "95a1e3f", "started_at": self.began.isoformat()}
        self.write("window", health.WINDOW_BEAT, said=beat)
        written: dict[str, Any] = {}
        root = self.root / "mirror"
        root.mkdir()

        def put(folder: Path, do: Any, seconds: float = 0.0) -> Any:
            return do(str(folder))

        with mock.patch("compass.publish.published_root", return_value=root), \
                mock.patch("compass.viewer.is_viewer", return_value=True), \
                mock.patch("compass.viewer.mirror_answers", return_value=True), \
                mock.patch("compass.nas.look", side_effect=put), \
                mock.patch("compass.nas.folder_under", return_value=root), \
                mock.patch("gw2api.storage.write_json_atomically",
                           side_effect=lambda path, said: written.update(said)):
            health._write_peer_file(self.settings, self.now, window_open=True, read_mirror_at=self.now.isoformat(),
                                    words="its window: open", force=True)
        self.assertEqual(("95a1e3f", self.began.isoformat()), (written.get("commit"), written.get("started_at")))


class StatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)

    def write(self, *parts: str, said: dict[str, Any]) -> None:
        path = self.state.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(said), encoding="utf-8")

    def test_each_program_with_the_commit_its_file_names(self) -> None:
        self.write("market", "market-health.json", said={"commit": "46595cc"})
        self.write("gw2app", "health.json", said={"written_at": "2026-10-02T20:29:02+00:00"})
        self.write("recorder-program", "health.json", said={"commit": "95a1e3f"})
        self.write("door", "health.json", said={"commit": "95a1e3f"})
        # A beating window: its beat as a real one writes it, its time with it (block 52, section 6).
        self.write("window", health.WINDOW_BEAT,
                   said={"commit": "c504fba", "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()})
        self.assertEqual([("Market recorder", "46595cc"), ("gw2.app puller", "commit not written"),
                          ("Refresh job", "no health file"), ("Compass Recorder", "95a1e3f"),
                          ("Door", "95a1e3f"), ("Compass window", "c504fba")],
                         health.program_commits(self.settings))

    def test_status_prints_them(self) -> None:
        config = self.root / "config.local.json"
        config.write_text(json.dumps(with_paths_inside(self.root, {
            "features": [],
            "storage": {"directory": str(self.root / "archive"),
                        "gap_database": str(self.root / "archive" / "gaps.sqlite"),
                        "state_directory": str(self.state)},
            "logging": {"directory": str(self.root / "logs"), "console": False},
            "reference": {"directory": str(self.root / "reference"), "check_contracts": False,
                          "arenanet_sources": [], "web_sources": []}})), encoding="utf-8")
        self.write("door", "health.json", said={"commit": "95a1e3f"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--config", str(config), "status"])
        self.assertEqual(0, code)
        said = out.getvalue()
        self.assertIn("Programs, and the commit each runs", said)
        self.assertIn("  Door                   95a1e3f", said)
        self.assertIn("  Market recorder        no health file", said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
