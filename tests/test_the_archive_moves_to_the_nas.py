"""(C12.9) The archive's room on DEDICATED-PC.

The owner's decision of 16 September: the archive was 7.6 GB after seven days and
grows about 1.2 GB a day, and it must not take DEDICATED-PC's room.  Raw books and
prices stay on this PC for seven days and then move to the NAS - copied, every
file's size and hash checked, and only then removed here.  A NAS that does not
answer removes nothing and says so.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health, nas
from compass.archive_move import ArchiveMover, NotVerified, size_and_hash
from compass.series import SeriesStore

from tests.compass_support import FakeClock, make_settings, temp_root
from tests.test_series import T0, write_prices

TODAY = _dt.datetime(2026, 9, 18, 10, 0, tzinfo=_dt.timezone.utc)


def keep_every_day(settings):  # noqa: ANN001, ANN201
    """storage.raw_days empty: the mover moves days older than seven to the NAS, as
    before block 18 - what these tests are about."""
    import dataclasses

    return dataclasses.replace(settings, storage=dataclasses.replace(settings.storage, raw_days=None))


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args, **kw) -> None:  # noqa: ANN001
        self.lines.append(message % args if args else message)

    warning = error = debug = info


def a_day(archive: Path, kind: str, day: str, files: int = 3, size: int = 5000) -> Path:
    folder = archive / kind / day
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(files):
        (folder / f"{n:06d}-{kind[:4]}{n}.jsonl.gz").write_bytes(bytes([n % 251]) * (size + n))
    return folder


class Base(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        self.root = temp_root()
        self.archive = self.root / "archive" / "market"
        self.nas = self.root / "nas-archive"
        self.state = self.root / "state" / "market"
        self.state.mkdir(parents=True)
        self.heard = Heard()
        self.now = TODAY

    def tearDown(self) -> None:
        nas.forget()

    def mover(self, **kw) -> ArchiveMover:  # noqa: ANN003
        return ArchiveMover(self.archive, kw.pop("nas_root", self.nas), self.state, log=self.heard,
                            now=lambda: self.now, **kw)


class DaysOlderThanSevenMoveTests(Base):
    def test_older_days_are_copied_checked_and_only_then_removed_here(self) -> None:
        originals = {}
        for kind in ("listings", "listings-watch", "prices"):
            for day in ("2026-09-09", "2026-09-10", "2026-09-11", "2026-09-18"):
                folder = a_day(self.archive, kind, day)
                originals[(kind, day)] = {p.name: size_and_hash(p) for p in folder.iterdir()}
        a_day(self.archive, "account", "2026-09-01")
        did = self.mover().look()
        # 9 and 10 September are more than seven days before the 18th; the 11th is seven.
        self.assertEqual(["listings/2026-09-09", "listings-watch/2026-09-09", "prices/2026-09-09",
                          "listings/2026-09-10", "listings-watch/2026-09-10", "prices/2026-09-10"], did["moved"])
        for (kind, day), files in originals.items():
            here, there = self.archive / kind / day, self.nas / kind / day
            if day in ("2026-09-09", "2026-09-10"):
                self.assertFalse(here.exists(), f"{kind}/{day} left this PC")
                self.assertEqual(files, {p.name: size_and_hash(p) for p in there.iterdir()})
            else:
                self.assertEqual(files, {p.name: size_and_hash(p) for p in here.iterdir()})
                self.assertFalse(there.exists())
        self.assertTrue((self.archive / "account" / "2026-09-01").is_dir(), "the account files stay")
        self.assertTrue(any(line.startswith("archive moved") and "sha256 checked" in line for line in self.heard.lines))

    def test_the_words_say_both_places(self) -> None:
        a_day(self.archive, "prices", "2026-09-10")
        mover = self.mover()
        self.assertEqual("on this PC 1 day, 14.7 KB · nothing moved yet", mover.to_health()["words"])
        a_day(self.archive, "prices", "2026-09-17", size=1024 * 1024)
        mover.look()
        said = mover.to_health()
        self.assertEqual("on this PC 1 day, 3.0 MB · on the NAS since 10 September", said["words"])
        self.assertEqual((1, 1, False), (said["nas_days"], said["local_days"], said["problem"]))

    def test_nothing_is_touched_on_the_nas_while_no_day_is_old_enough(self) -> None:
        a_day(self.archive, "prices", "2026-09-11")
        looks = []
        with mock.patch.object(nas, "look", side_effect=lambda *a, **k: looks.append(a)):
            self.mover().look()
        self.assertEqual([], looks)
        self.assertFalse(self.nas.exists())

    def test_it_looks_once_an_hour(self) -> None:
        a_day(self.archive, "prices", "2026-09-01")
        ticks = [0.0]
        mover = self.mover(monotonic=lambda: ticks[0])
        self.assertTrue(mover.look()["looked"])
        a_day(self.archive, "prices", "2026-09-02")
        ticks[0] = 3599.0
        self.assertFalse(mover.look()["looked"])
        ticks[0] = 3600.0
        self.assertEqual(["prices/2026-09-02"], mover.look()["moved"])


class NothingIsRemovedWithoutACheckedCopyTests(Base):
    def test_a_copy_that_does_not_match_is_thrown_away_and_the_day_stays(self) -> None:
        folder = a_day(self.archive, "listings", "2026-09-01")
        before = {p.name: size_and_hash(p) for p in folder.iterdir()}
        real = shutil.copyfile

        def spoils(source, target):  # noqa: ANN001
            real(source, target)
            with open(target, "ab") as handle:
                handle.write(b"x")

        with mock.patch("compass.archive_move.shutil.copyfile", side_effect=spoils):
            did = self.mover().look()
        self.assertEqual([], did["moved"])
        self.assertEqual(before, {p.name: size_and_hash(p) for p in folder.iterdir()})
        self.assertEqual([], [p for p in self.nas.rglob("*") if p.is_file()], "no unchecked copy is kept")
        self.assertTrue(any(line.startswith("archive move refused") for line in self.heard.lines), self.heard.lines)

    def test_a_move_a_sweep_interrupts_carries_on_at_the_next_gap(self) -> None:
        folder = a_day(self.archive, "listings-watch", "2026-09-01", files=4)
        answers = iter([True, True, True, False])
        mover = self.mover(may_go_on=lambda: next(answers, True))
        did = mover.look()
        self.assertEqual([], did["moved"])
        self.assertEqual(4, len(list(folder.iterdir())), "nothing removed part-way")
        self.assertEqual(2, len([p for p in (self.nas / "listings-watch" / "2026-09-01").iterdir()]))
        self.assertIsNone(mover.last_look, "the next gap between sweeps looks again, not an hour later")
        self.assertEqual(["listings-watch/2026-09-01"], mover.look()["moved"])
        self.assertFalse(folder.exists())

    def test_a_prices_day_the_series_has_not_folded_waits(self) -> None:
        a_day(self.archive, "prices", "2026-09-01")
        owed = {"n": ["000000-pric0.jsonl.gz"]}
        mover = self.mover(unfolded=lambda folder: owed["n"])
        self.assertEqual([], mover.look(force=True)["moved"])
        self.assertTrue((self.archive / "prices" / "2026-09-01").is_dir())
        self.assertTrue(any(line.startswith("archive move waits") for line in self.heard.lines))
        owed["n"] = []
        self.assertEqual(["prices/2026-09-01"], mover.look(force=True)["moved"])


class TheNasNotAnsweringTests(Base):
    def test_nothing_is_removed_and_the_health_file_says_how_many_days_wait(self) -> None:
        for day in ("2026-09-01", "2026-09-02"):
            a_day(self.archive, "prices", day)
            a_day(self.archive, "listings", day)
        share = r"\\192.0.2.1\NAZ\GW2 Compass\archive\market"
        real = nas.look

        def a_share_that_hangs(path, what=None, *, seconds=None):  # noqa: ANN001
            return real(path, lambda p: time.sleep(2), seconds=0.2)

        mover = self.mover(nas_root=share)
        with mock.patch.object(nas, "is_remote", return_value=True), \
             mock.patch.object(nas, "look", side_effect=a_share_that_hangs):
            started = time.monotonic()
            did = mover.look()
        self.assertLess(time.monotonic() - started, 1.5, "one look of a fifth of a second, and no more")
        self.assertTrue(did["waiting"])
        self.assertEqual(4, sum(1 for _ in self.archive.rglob("*.gz")) // 3)
        clock = _dt.datetime.fromisoformat(mover.record["waiting"]["since"]).astimezone().strftime("%H:%M")
        said = mover.to_health()
        self.assertEqual(f"archive: 2 days waiting for the NAS since {clock}", said["words"])
        self.assertTrue(said["problem"])
        self.assertTrue(any(line.startswith("archive move waiting") and "nothing on this PC was removed" in line
                            for line in self.heard.lines))
        # And the time it began to wait survives the next look and a restart.
        again = self.mover(nas_root=share)
        self.assertEqual(mover.record["waiting"]["since"], again.record["waiting"]["since"])

    def test_the_wait_ends_when_the_nas_answers(self) -> None:
        a_day(self.archive, "prices", "2026-09-01")
        mover = self.mover()
        with mock.patch("compass.archive_move.nas.look", side_effect=nas.NasNotAnswering("the NAS is not answering")):
            mover.look(force=True)
        self.assertTrue(mover.to_health()["problem"])
        mover.look(force=True)
        self.assertFalse(mover.to_health()["problem"])
        self.assertEqual("on this PC 0 days, 0 B · on the NAS since 1 September", mover.words())


class TheHealthWindowLineTests(unittest.TestCase):
    def setUp(self) -> None:
        health._LAST_GOOD.clear()
        self.settings = make_settings(temp_root())
        self.market = Path(self.settings.storage.state_directory) / "market"
        self.market.mkdir(parents=True)

    def cell(self, said: dict) -> dict:
        (self.market / "market-health.json").write_text(json.dumps({
            "checked_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(), "jobs": {}, "archive_move": said}),
            encoding="utf-8")
        cells = health._data_cells(self.settings, _dt.datetime.now(tz=_dt.timezone.utc))
        return {c.key: c.to_dict() for c in cells}["archive"]

    def test_the_archive_line_reads_both_places(self) -> None:
        cell = self.cell({"words": "on this PC 7 days, 8.4 GB · on the NAS since 10 September", "problem": False,
                          "nas_directory": "N:/GW2 Compass/archive/market"})
        self.assertEqual(("Archive", "on this PC 7 days, 8.4 GB · on the NAS since 10 September", False, True),
                         (cell["label"], cell["value"], cell["problem"], cell["wide"]))

    def test_waiting_for_the_nas_is_red(self) -> None:
        cell = self.cell({"words": "archive: 2 days waiting for the NAS since 10:12", "problem": True,
                          "local_days": 9, "local_bytes": 10 * 1024 ** 3})
        self.assertEqual(("archive: 2 days waiting for the NAS since 10:12", True), (cell["value"], cell["problem"]))
        self.assertIn("on this PC 9 days, 10.0 GB", cell["detail"])


class TheRecorderMovesBetweenSweepsTests(unittest.TestCase):
    def test_the_recorder_moves_after_its_sweeps_and_never_inside_one(self) -> None:
        from tests.test_market import MarketBase

        base = MarketBase()
        base.setUp()
        # The mover of before the diet: storage.raw_days empty (block 18, section 4).
        base.settings = keep_every_day(base.settings)
        recorder = base.recorder()
        seen = []
        recorder.mover.look = lambda **kw: seen.append((recorder.doing, recorder.seconds_until_next()))  # type: ignore[method-assign]
        recorder.positions.start = lambda: True           # type: ignore[method-assign]
        recorder.positions.stop = lambda: None            # type: ignore[method-assign]
        recorder.run_forever(max_cycles=2)
        self.assertTrue(seen)
        self.assertTrue(all(doing == "" and until > recorder.MOVE_MARGIN_SECONDS for doing, until in seen), seen)
        health_file = json.loads((recorder.state_dir / "market-health.json").read_text(encoding="utf-8"))
        self.assertIn("nothing moved yet", health_file["archive_move"]["words"])
        self.assertEqual(str(base.root / "nas-archive"), health_file["archive_move"]["nas_directory"],
                         "a test never moves anything onto the real NAS")

    def test_the_settings_default_is_the_nas_drive_and_nothing_is_ever_deleted(self) -> None:
        from gw2api.settings import StorageSettings

        self.assertEqual("N:/GW2 Compass/archive/market", StorageSettings().nas_directory)
        self.assertIsNone(StorageSettings().retention_days)
        self.assertFalse(StorageSettings().allow_delete)


class AMovedDayIsReadOnTheNasTests(Base):
    def test_a_cut_line_is_folded_again_from_the_nas_copy(self) -> None:
        series = self.root / "state" / "market" / "series"
        first, second, third = T0, T0 + _dt.timedelta(minutes=5), T0 + _dt.timedelta(minutes=10)
        write_prices(self.archive, first, {64: (100, 5, 120, 5)}, run="a")
        write_prices(self.archive, second, {64: (101, 5, 121, 5)}, run="b")
        store = SeriesStore(series, log=Heard(), nas_prices_dir=self.nas / "prices")
        store.fold(self.archive / "prices")
        self.now = T0 + _dt.timedelta(days=9)
        self.assertEqual(["prices/2026-09-10"], self.mover(unfolded=store.owed_in).look()["moved"])
        bucket = series / "2026-09-10" / "0.jsonl"
        data = bucket.read_bytes()
        bucket.write_bytes(data[: len(data) - 12])
        write_prices(self.archive, third, {64: (102, 5, 122, 5)}, run="c")
        heard = Heard()
        again = SeriesStore(series, log=heard, nas_prices_dir=self.nas / "prices")
        again.fold(self.archive / "prices")
        self.assertEqual([100, 101, 102], [p.buy for p in again.read(64)])
        self.assertTrue(any("folded again into" in line and line.endswith("in the NAS") for line in heard.lines),
                        heard.lines)

    def test_a_nas_that_does_not_answer_is_said(self) -> None:
        series = self.root / "state" / "market" / "series"
        write_prices(self.archive, T0, {64: (100, 5, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(minutes=5), {64: (101, 5, 121, 5)}, run="b")
        SeriesStore(series).fold(self.archive / "prices")
        shutil.rmtree(self.archive / "prices" / "2026-09-10")
        bucket = series / "2026-09-10" / "0.jsonl"
        data = bucket.read_bytes()
        bucket.write_bytes(data[: len(data) - 12])
        write_prices(self.archive, T0 + _dt.timedelta(minutes=10), {64: (102, 5, 122, 5)}, run="c")
        heard = Heard()
        with mock.patch("compass.nas.look", side_effect=nas.NasNotAnswering(
                "the NAS is not answering since 10:12; last read at 10:02")):
            SeriesStore(series, log=heard, nas_prices_dir=self.nas / "prices").fold(self.archive / "prices")
        self.assertTrue(any("is not on this PC and the NAS is not answering since 10:12" in line
                            for line in heard.lines), heard.lines)


class MarketStatusTests(unittest.TestCase):
    def test_status_prints_both_places(self) -> None:
        import contextlib
        import io

        from tests.test_market import MarketBase

        base = MarketBase()
        base.setUp()
        base.settings = keep_every_day(base.settings)
        recorder = base.recorder()
        a_day(recorder.archive_root, "prices", "2026-09-01")
        from compass import cli

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_archive_places(recorder)
        text = out.getvalue()
        self.assertIn("on this PC", text)
        self.assertIn("1 day, 14.7 KB", text)
        self.assertIn("on the NAS", text)
        self.assertIn("nothing moved yet", text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
