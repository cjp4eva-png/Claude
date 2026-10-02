"""The archive diet: 14 days of raw books and prices on this PC, then gone (block 18,
section 4; his words: "14 days is fine", and of the days already on the NAS, "Keep
them").

The first code in Compass that deletes recorded data.  Every hour, between sweeps,
whole day folders of listings, listings-watch and prices more than raw_days old go
- a listings day only once the fold owes nothing in it - and what went is written
down.  The guard refuses everything else, and each refusal has its test here.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from compass import archive_diet, health, nas
from compass.archive_diet import (ArchiveDiet, NAS_WORDS, NOTHING_ON_THE_NAS, days_between, refusal,
                                  remove_folder)
from compass.archive_move import ArchiveMover

from tests.compass_support import make_settings, temp_root
from tests.test_the_archive_moves_to_the_nas import Heard, a_day

#: 20 days of folders, 19 September to 8 October; with 14 days kept, 19 to 23
#: September are more than 14 days old.
TODAY = _dt.datetime(2026, 10, 8, 10, 0, tzinfo=_dt.timezone.utc)
DAYS = [(TODAY.date() - _dt.timedelta(days=n)).isoformat() for n in range(19, -1, -1)]
KINDS = ("listings", "listings-watch", "prices")


def with_storage(settings, **changes):  # noqa: ANN001, ANN201
    return dataclasses.replace(settings, storage=dataclasses.replace(settings.storage, **changes))


def with_viewer(settings, **changes):  # noqa: ANN001, ANN201
    return dataclasses.replace(settings, viewer=dataclasses.replace(settings.viewer, **changes))


def stamps(root: Path) -> dict[str, int]:
    return {str(p.relative_to(root)): p.stat().st_mtime_ns for p in sorted(root.rglob("*"))}


class Base(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.archive = Path(self.settings.storage.directory) / "market"
        self.state = Path(self.settings.storage.state_directory) / "market"
        self.state.mkdir(parents=True)
        self.heard = Heard()
        self.now = TODAY
        self.owed: dict[str, list[str]] = {}

    def tearDown(self) -> None:
        nas.forget()

    def twenty_days(self) -> None:
        for kind in KINDS:
            for day in DAYS:
                a_day(self.archive, kind, day, files=2, size=1000)

    def diet(self, settings=None, **kw) -> ArchiveDiet:  # noqa: ANN001, ANN003
        settings = settings or self.settings
        mover = ArchiveMover(self.archive, settings.storage.nas_directory, self.state, log=self.heard,
                             now=lambda: self.now)
        return ArchiveDiet(settings, kw.pop("archive_root", self.archive), self.state, mover=mover,
                           log=self.heard, now=lambda: self.now,
                           unfolded_books=lambda folder: self.owed.get(folder.name, []), **kw)

    def left(self) -> list[str]:
        return sorted(f"{kind}/{day.name}" for kind in KINDS for day in (self.archive / kind).iterdir())

    def ask(self, folder: Path, settings=None, **kw) -> str:  # noqa: ANN001, ANN003
        return self.diet(settings).refusal(folder) if not kw else refusal(folder, **kw)


class TheRightFoldersGoTests(Base):
    def test_twenty_days_a_kind_with_one_listings_day_owed_to_the_fold(self) -> None:
        self.twenty_days()
        self.owed["2026-09-21"] = ["213000-aaaa.jsonl.gz"]
        diet = self.diet()
        did = diet.look()
        expected = [f"{kind}/{day}" for day in DAYS[:5] for kind in KINDS if (kind, day) != ("listings", "2026-09-21")]
        self.assertEqual(expected, did["removed"], "19 to 23 September, the three kinds, all but the owed day")
        self.assertEqual(14, len(did["removed"]))
        self.assertIn("listings/2026-09-21", self.left(), "the owed day stays until its pair is folded")
        self.assertEqual(sorted([f"{k}/{d}" for k in KINDS for d in DAYS[5:]] + ["listings/2026-09-21"]), self.left())
        record = json.loads((self.state / "archive-diet.json").read_text(encoding="utf-8"))
        self.assertEqual([{"kind": "listings", "day": "2026-09-21", "owed": 1}], record["waiting_for_the_fold"])
        self.assertEqual(14, len(record["removed"]))
        first = record["removed"][0]
        self.assertEqual(({"day", "kind", "files", "bytes", "when"}, "2026-09-19", "listings", 2, 2001),
                         (set(first), first["day"], first["kind"], first["files"], first["bytes"]))
        self.assertEqual("1 day waiting for the fold · raw books and prices older than 14 days removed once folded",
                         diet.words())
        # The fold catches up; the next pass takes the day.
        self.owed.clear()
        again = diet.look(force=True)
        self.assertEqual(["listings/2026-09-21"], again["removed"])
        record = json.loads((self.state / "archive-diet.json").read_text(encoding="utf-8"))
        self.assertEqual(([], 15), (record["waiting_for_the_fold"], len(record["removed"])))
        self.assertEqual(sorted(f"{k}/{d}" for k in KINDS for d in DAYS[5:]), self.left())
        self.assertEqual("on this PC 15 days, 87.9 KB · raw books and prices older than 14 days removed once folded",
                         diet.words())

    def test_the_fold_itself_keeps_both_days_of_a_pair_it_has_not_folded(self) -> None:
        from compass.moves import MovesFolder, MovesStore
        from tests.test_the_books_are_folded_level_by_level import a_book

        listings = self.archive / "listings"
        for n, day in enumerate(DAYS):
            a_book(listings, _dt.datetime.fromisoformat(day + "T12:00:00+00:00").replace(minute=n),
                   {1: {"sells": [(100 + n, 5)], "buys": [(90, 5)]}})
        folder = MovesFolder(MovesStore(self.state / "series"), listings)
        self.assertEqual(3, folder.fold_now(limit=3), "19->20, 20->21 and 21->22 September")
        diet = ArchiveDiet(self.settings, self.archive, self.state, log=self.heard, now=lambda: self.now,
                           mover=ArchiveMover(self.archive, self.settings.storage.nas_directory, self.state,
                                              log=self.heard, now=lambda: self.now),
                           unfolded_books=folder.owed_in)
        self.assertEqual(["listings/2026-09-19", "listings/2026-09-20", "listings/2026-09-21"],
                         diet.look()["removed"])
        self.assertEqual([{"kind": "listings", "day": "2026-09-22", "owed": 1},
                          {"kind": "listings", "day": "2026-09-23", "owed": 1}], diet.record["waiting_for_the_fold"],
                         "22 September holds the earlier book of the pair 22->23 the fold has not folded")
        self.assertEqual("2 days waiting for the fold · raw books and prices older than 14 days removed once folded",
                         diet.words())
        folder.fold_now()
        self.assertEqual(["listings/2026-09-22", "listings/2026-09-23"], diet.look(force=True)["removed"])
        self.assertEqual(19, len(folder.store.folded()["books"]), "all 19 pairs folded, none lost")

    def test_a_prices_day_the_series_has_not_folded_waits_too(self) -> None:
        self.twenty_days()
        diet = self.diet(unfolded=lambda folder: ["x"] if folder.name == "2026-09-19" else [])
        diet.look()
        self.assertIn("prices/2026-09-19", self.left())
        self.assertNotIn("listings-watch/2026-09-19", self.left())

    def test_everything_else_in_the_archive_stays(self) -> None:
        self.twenty_days()
        for kind in ("holdings", "account", "transactions", "exchange", "index"):
            a_day(self.archive, kind, DAYS[0])
        series = self.state / "series" / DAYS[0]
        series.mkdir(parents=True)
        (series / "0.jsonl").write_text("{}\n", encoding="utf-8")
        before = {k: stamps(self.archive / k) for k in ("holdings", "account", "transactions", "exchange", "index")}
        before_series = stamps(self.state / "series")
        self.diet().look()
        self.assertEqual(before, {k: stamps(self.archive / k) for k in before})
        self.assertEqual(before_series, stamps(self.state / "series"))

    def test_it_looks_once_an_hour_and_never_inside_a_sweep(self) -> None:
        self.twenty_days()
        clock = [0.0]
        diet = self.diet(monotonic=lambda: clock[0], may_go_on=lambda: False)
        self.assertEqual([], diet.look()["removed"], "a sweep is due: it goes first")
        self.assertEqual(sorted(f"{k}/{d}" for k in KINDS for d in DAYS), self.left())
        diet.may_go_on = lambda: True
        self.assertEqual(15, len(diet.look()["removed"]), "carries on at the next gap, not an hour later")
        self.assertEqual({"looked": False}, diet.look())
        clock[0] += 3601
        self.assertTrue(diet.look()["looked"])

    def test_with_raw_days_empty_nothing_is_removed(self) -> None:
        self.twenty_days()
        diet = self.diet(with_storage(self.settings, raw_days=None))
        self.assertEqual({"looked": False}, diet.look(force=True))
        self.assertEqual(60, len(self.left()))

    def test_the_folder_goes_whole_files_then_folders(self) -> None:
        folder = a_day(self.archive, "listings", DAYS[0])
        (folder / "inner").mkdir()
        (folder / "inner" / "a.jsonl.gz").write_bytes(b"x" * 10)
        self.assertEqual((4, 3 * 5000 + 3 + 10), remove_folder(folder))
        self.assertFalse(folder.exists())


class TheGuardRefusesTests(Base):
    """Each refusal of block 18, section 4 (b): one logged line, nothing removed."""

    def assert_refused(self, folder: Path, words: str, settings=None) -> None:  # noqa: ANN001
        self.assertIn(words, self.ask(folder, settings))

    def test_todays_folder(self) -> None:
        self.assert_refused(a_day(self.archive, "listings", DAYS[-1]), "today's folder")

    def test_the_last_raw_days_days(self) -> None:
        for n in (1, 7, 14):
            with self.subTest(days_old=n):
                day = (TODAY.date() - _dt.timedelta(days=n)).isoformat()
                self.assert_refused(a_day(self.archive, "prices", day), "one of the last 14 days")
        self.assertEqual("", self.ask(a_day(self.archive, "prices", (TODAY.date() - _dt.timedelta(days=15)).isoformat())))

    def test_one_day_kept_is_yesterdays_folder_never_the_last_1_days(self) -> None:
        """Block 43, section 1(g) (his 247): never "one of the last 1 days"."""
        day = (TODAY.date() - _dt.timedelta(days=1)).isoformat()
        said = self.ask(a_day(self.archive, "prices", day), root=self.archive, kinds=("prices",), today=TODAY.date(),
                        keep_days=1)
        self.assertEqual("yesterday's folder", said)

    def test_the_series_the_index_and_the_account_files(self) -> None:
        series = self.state / "series" / DAYS[0]
        series.mkdir(parents=True)
        self.assert_refused(series, "not a day folder")
        for kind in ("index", "holdings", "account", "transactions", "exchange"):
            with self.subTest(kind=kind):
                self.assert_refused(a_day(self.archive, kind, DAYS[0]), "not a day folder")

    def test_anything_that_is_not_a_day_folder_of_the_three_kinds(self) -> None:
        for name in ("2026-9-19", "20260919", "old", "2026-09-19.bak"):
            with self.subTest(name=name):
                folder = self.archive / "listings" / name
                folder.mkdir(parents=True, exist_ok=True)
                self.assert_refused(folder, "not a day folder")
        self.assert_refused(self.archive / "listings", "not a day folder")
        self.assert_refused(self.archive, "not a day folder")
        file = self.archive / "prices" / "2026-09-18"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"x")
        self.assert_refused(file, "not a folder")
        deeper = a_day(self.archive / "listings" / DAYS[0], "listings", DAYS[0])
        self.assert_refused(deeper, "not a day folder")

    def test_a_path_on_the_nas(self) -> None:
        nas_day = a_day(Path(self.settings.storage.nas_directory), "listings", DAYS[0])
        self.assert_refused(nas_day, "inside the NAS")
        # Even this PC's own day folder, when the NAS setting names the archive.
        settings = with_storage(self.settings, nas_directory=str(self.archive.parent))
        self.assert_refused(a_day(self.archive, "listings", DAYS[0]), "inside the NAS", settings)

    def test_the_published_mirror(self) -> None:
        mirror_day = a_day(Path(self.settings.storage.published_directory) / "archive" / "market", "prices", DAYS[0])
        self.assert_refused(mirror_day, "inside the published mirror")
        settings = with_storage(self.settings, published_directory=str(self.archive.parent))
        self.assert_refused(a_day(self.archive, "prices", DAYS[0]), "inside the published mirror", settings)

    def test_a_viewers_copy(self) -> None:
        copy = self.root / "copy"
        settings = with_viewer(self.settings, local_copy_directory=str(copy))
        copy_day = a_day(copy / "archive" / "market", "listings", DAYS[0])
        self.assert_refused(copy_day, "inside a viewer's copy", settings)
        settings = with_viewer(self.settings, local_copy_directory=str(self.archive.parent))
        self.assert_refused(a_day(self.archive, "listings", DAYS[0]), "inside a viewer's copy", settings)

    def test_a_pc_that_only_views(self) -> None:
        settings = with_viewer(self.settings, mirror_reference_directory=str(self.root / "published" / "reference"))
        self.assertTrue(settings.viewer.reads_copy)
        self.twenty_days()
        diet = self.diet(settings)
        did = diet.look(force=True)
        self.assertEqual([], did["removed"])
        self.assertEqual(15, len(did["refused"]))
        self.assertEqual(60, len(self.left()))
        self.assertTrue(any("archive diet refused" in line and "only views" in line for line in self.heard.lines))

    def test_outside_the_test_folder(self) -> None:
        folder = a_day(self.archive, "listings", DAYS[0])
        with mock.patch.dict(os.environ, {"COMPASS_PATHS_ONLY_UNDER": str(self.root / "somewhere-else")}):
            self.assert_refused(folder, "outside the test folder")
            self.diet().look(force=True)
        self.assertTrue(folder.is_dir(), "nothing outside the test folder is ever removed")

    def test_a_network_drive(self) -> None:
        self.assertTrue(archive_diet.on_a_network_drive("\\\\nas\\share\\market\\listings\\2026-09-19"))
        self.assertTrue(archive_diet.on_a_network_drive("//nas/share/market/listings/2026-09-19"))
        folder = a_day(self.archive, "listings", DAYS[0])
        with mock.patch.object(archive_diet, "on_a_network_drive", return_value=True):
            self.assert_refused(folder, "on a network drive")
        if os.name == "nt":
            import ctypes

            with mock.patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=4):
                self.assertTrue(archive_diet.on_a_network_drive("N:/GW2 Compass/archive/market/listings/2026-09-19"))

    @unittest.skipUnless(os.name == "nt", "junctions are Windows'")
    def test_a_link_to_somewhere_else(self) -> None:
        import _winapi

        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "precious.db").write_bytes(b"his")
        (self.archive / "listings").mkdir(parents=True)
        link = self.archive / "listings" / DAYS[0]
        _winapi.CreateJunction(str(elsewhere), str(link))
        self.assertIn("link", self.ask(link))
        self.diet().look(force=True)
        self.assertEqual(b"his", (elsewhere / "precious.db").read_bytes())
        # A link inside a day folder refuses the folder.
        day = a_day(self.archive, "prices", DAYS[0])
        _winapi.CreateJunction(str(elsewhere), str(day / "inner"))
        self.assertIn("it holds a link", self.ask(day))
        self.diet().look(force=True)
        self.assertTrue(day.is_dir())
        self.assertEqual(b"his", (elsewhere / "precious.db").read_bytes())

    def test_every_refusal_is_one_logged_line_and_written_down(self) -> None:
        self.twenty_days()
        settings = with_storage(self.settings, nas_directory=str(self.archive.parent))
        self.diet(settings).look(force=True)
        refused = [line for line in self.heard.lines if line.startswith("archive diet refused")]
        self.assertEqual(15, len(refused))
        record = json.loads((self.state / "archive-diet.json").read_text(encoding="utf-8"))
        self.assertEqual(15, len(record["refused"]))
        self.assertEqual([], record["removed"])
        self.assertEqual(60, len(self.left()))


class NothingElseIsTouchedTests(Base):
    def test_the_nas_and_a_viewers_copy_keep_every_file_and_time(self) -> None:
        self.twenty_days()
        nas_root = Path(self.settings.storage.nas_directory)
        copy = self.root / "copy" / "archive" / "market"
        for kind in KINDS:
            for day in DAYS[:7]:
                a_day(nas_root, kind, day)
                a_day(copy, kind, day)
        mirror = Path(self.settings.storage.published_directory) / "archive" / "market"
        a_day(mirror, "prices", DAYS[0])
        before = (stamps(nas_root), stamps(copy), stamps(mirror))
        settings = with_viewer(self.settings, local_copy_directory=str(self.root / "copy"))
        self.assertEqual(15, len(self.diet(settings).look()["removed"]))
        self.assertEqual(before, (stamps(nas_root), stamps(copy), stamps(mirror)))


class TheWordsTests(Base):
    def moved(self, days: list[str], size: int) -> None:
        record = {"moved": {"listings": {d: {"files": 1, "bytes": size // len(days)} for d in days}}, "waiting": None}
        (self.state / "archive-moves.json").write_text(json.dumps(record), encoding="utf-8")

    def test_the_nas_line_from_the_movers_record(self) -> None:
        self.moved([f"2026-09-{d:02d}" for d in range(10, 17)], int(7.9 * 1024 ** 3))
        self.assertEqual("on the NAS 10 to 16 September, 7.9 GB, from before the diet · yours to delete",
                         self.diet().nas_words())

    def test_nothing_on_the_nas(self) -> None:
        self.assertEqual("nothing on the NAS", NOTHING_ON_THE_NAS)
        self.assertEqual(NOTHING_ON_THE_NAS, self.diet().nas_words())

    def test_the_days_written_as_he_reads_them(self) -> None:
        self.assertEqual("10 to 16 September", days_between("2026-09-10", "2026-09-16"))
        self.assertEqual("28 August to 3 September", days_between("2026-08-28", "2026-09-03"))
        self.assertEqual("10 September", days_between("2026-09-10", "2026-09-10"))
        self.assertEqual("on the NAS {days}, {size}, from before the diet · yours to delete", NAS_WORDS)

    def test_the_health_windows_archive_cell(self) -> None:
        self.twenty_days()
        self.moved([f"2026-09-{d:02d}" for d in range(10, 17)], int(7.9 * 1024 ** 3))
        diet = self.diet()
        diet.look()
        said = diet.to_health()
        health._LAST_GOOD.clear()
        (self.state / "market-health.json").write_text(json.dumps({
            "checked_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(), "jobs": {}, "archive_move": said}),
            encoding="utf-8")
        cells = health._data_cells(self.settings, _dt.datetime.now(tz=_dt.timezone.utc))
        cell = {c.key: c.to_dict() for c in cells}["archive"]
        self.assertEqual(("on this PC 15 days, 87.9 KB · raw books and prices older than 14 days removed once folded",
                          "on the NAS 10 to 16 September, 7.9 GB, from before the diet · yours to delete", False),
                         (cell["value"], cell["detail"], cell["problem"]))


class TheRecorderTests(unittest.TestCase):
    def recorder(self, **storage):  # noqa: ANN003, ANN201
        from tests.test_market import MarketBase

        base = MarketBase()
        base.setUp()
        if storage:
            base.settings = with_storage(base.settings, **storage)
        return base.recorder()

    def test_with_raw_days_set_the_mover_moves_nothing(self) -> None:
        recorder = self.recorder()
        self.assertEqual(14, recorder.settings.storage.raw_days, "his decision: the default is 14")
        called = []
        recorder.mover.look = lambda **kw: called.append("mover")      # type: ignore[method-assign]
        recorder.diet.look = lambda **kw: called.append("diet")        # type: ignore[method-assign]
        with mock.patch.object(recorder, "_room_for_a_move", return_value=True):
            recorder._move_old_days()
        self.assertEqual(["diet"], called)
        said = recorder.health_payload()["archive_move"]
        self.assertEqual((14, "nothing on the NAS"), (said["raw_days"], said["nas_words"]))
        self.assertTrue(said["words"].endswith("· raw books and prices older than 14 days removed once folded"))

    def test_with_raw_days_empty_the_mover_moves_as_before(self) -> None:
        recorder = self.recorder(raw_days=None)
        called = []
        recorder.mover.look = lambda **kw: called.append("mover")      # type: ignore[method-assign]
        recorder.diet.look = lambda **kw: called.append("diet")        # type: ignore[method-assign]
        with mock.patch.object(recorder, "_room_for_a_move", return_value=True):
            recorder._move_old_days()
        self.assertEqual(["mover"], called)
        self.assertIn("nothing moved yet", recorder.health_payload()["archive_move"]["words"])

    def test_market_status_prints_the_diet(self) -> None:
        import contextlib
        import io

        from compass import cli

        recorder = self.recorder()
        a_day(recorder.archive_root, "prices", "2026-09-01")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_archive_places(recorder)
        text = out.getvalue()
        self.assertIn("on this PC 1 day, 14.7 KB · raw books and prices older than 14 days removed once folded", text)
        self.assertIn("nothing on the NAS", text)
        self.assertNotIn("nothing moved yet", text)

    def test_the_setting_reads_as_written(self) -> None:
        from gw2api.settings import DEFAULT_RAW_DAYS, StorageSettings, settings_from_values, _validate

        self.assertEqual(14, DEFAULT_RAW_DAYS)
        self.assertEqual(14, StorageSettings().raw_days)
        from tests.compass_support import paths_inside

        root = temp_root()
        raw = paths_inside(root)
        raw["storage"]["raw_days"] = None
        self.assertIsNone(settings_from_values(_validate(raw, "(test)"), env={}, source="(test)").storage.raw_days)
        raw["storage"]["raw_days"] = 30
        self.assertEqual(30, settings_from_values(_validate(raw, "(test)"), env={}, source="(test)").storage.raw_days)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
