"""(Step 6, block 2) A viewer keeps a local copy of what it reads.

Block 1's window on another PC read DEDICATED-PC's mirror over the NAS file by
file: about 100 s to open, 100 to 200 s for Projects, 43 s for the Market.  A
viewer now keeps, on its own disk, a copy of exactly what it reads - the reference,
the gw2.app bundles, their summary and feeds, the series, the index for the books it
keeps, the newest snapshots, the health files - and reads only the copy.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from compass import local_copy, nas, shared
from compass.local_copy import CopyKeeper, CopyRefused, LocalCopy, band_words, copy_ready, health_words, read_record

from tests.compass_support import outside_the_test_folder, temp_root
from tests.test_no_program_dies_silently import allow_writes, deny_writes
from tests.test_the_viewer import AMirror, Heard, listing, viewer_settings

T0 = "2026-09-17T01:00:00+00:00"


def stamp(minutes: int) -> str:
    return (_dt.datetime.fromisoformat(T0) + _dt.timedelta(minutes=minutes)).isoformat()


def put(root: Path, rel: str, text: str = "x") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def say_published(mirror: Path, **parts: str) -> None:
    """published.json as DEDICATED-PC's programs write it, with each part's published time."""
    (mirror / "published.json").write_text(json.dumps({
        "written_at": T0, "written_by": "DEDICATED-PC recorder",
        "parts": {name.replace("_", "-"): {"part": name.replace("_", "-"), "state": "done", "published_at": at,
                                           "machine": "DEDICATED-PC"} for name, at in parts.items()}}),
        encoding="utf-8")


ALL_PARTS = ("recorder_health", "puller_health", "refresh_health", "position", "reference", "archive", "index",
             "gw2app_packs", "gw2app_summary", "gw2app", "series", "owner")


def a_full_mirror(mirror: Path) -> None:
    """Every kind of file DEDICATED-PC publishes, including the ones a copy never keeps."""
    put(mirror, "reference/manifest.json", json.dumps({"sources": {}}))
    put(mirror, "reference/api-items/items.jsonl", '{"id": 1}\n')
    put(mirror, "reference/gw2app/items/1.json", "{}")                    # a separate page
    put(mirror, "reference/gw2app/prices/1.json.gz", "page")                # a separate page
    put(mirror, "reference/gw2app/hourly/1.json.gz", "page")                # a separate page
    put(mirror, "reference/gw2app/feeds/timers.json", '{"data": []}')         # an old feed: never kept (block 40)
    put(mirror, "reference/gw2app/packs/001.jsonl.gz", "bundle")
    put(mirror, "reference/gw2app/sources.json", "{}")
    for minute in range(5):                                                 # five prices, a snapshot every 5 min
        put(mirror, f"archive/market/prices/2026-09-17/01{minute * 5:02d}00-p{minute}.jsonl.gz", f"prices {minute}")
    put(mirror, "archive/market/prices/2026-09-16/235500-pold.jsonl.gz", "yesterday")
    for hour in range(3):
        put(mirror, f"archive/market/listings/2026-09-17/0{hour}0200-l{hour}.jsonl.gz", f"listings {hour}")
    for minute in range(4):
        put(mirror, f"archive/market/listings-watch/2026-09-17/01{minute * 5:02d}40-w{minute}.jsonl.gz", "watch")
    for minute in range(2):
        put(mirror, f"archive/market/exchange/2026-09-17/01{minute * 5:02d}20-e{minute}.jsonl.gz", "exchange")
    for day in ("2026-09-16", "2026-09-17"):
        for kind in ("holdings", "account", "transactions"):
            put(mirror, f"archive/market/{kind}/{day}/010000-{kind[0]}.jsonl.gz", kind)
    put(mirror, "archive/market/transactions/2026-09-10/010000-t.jsonl.gz", "a week ago")
    put(mirror, "state/market/index/listings/020200-l2.rows.jsonl", "rows")
    put(mirror, "state/market/index/listings/020200-l2.index.json", "{}")
    put(mirror, "state/market/index/listings/000200-l0.rows.jsonl", "an old book's index")
    put(mirror, "state/market/index/listings/000200-l0.index.json", "{}")
    put(mirror, "state/market/series/2026-09-17/1.jsonl", "series")
    put(mirror, "state/market/series/folded.json", "{}")
    put(mirror, "state/market/market-health.json", "{}")
    put(mirror, "state/gw2app/health.json", "{}")
    put(mirror, "state/refresh/health.json", "{}")
    put(mirror, "state/refresh/last-build.json", "{}")
    put(mirror, "state/positions/latest.json", "{}")
    # One record in it, because his files reach this PC by merging record by record
    # now (block 4, section 1.2) rather than being copied whole.
    put(mirror, "owner/projects/projects.json",
        '{"projects": [{"id": "p1", "name": "Aurora", "kind": "item", '
        '"changed_at": "2026-09-17T12:00:00+00:00", "changed_on": "DEDICATED-PC"}]}')
    put(mirror, "peers/SOMEONE/health.json", "{}")
    put(mirror, "parts/archive.json", "{}")
    say_published(mirror, **{name: T0 for name in ALL_PARTS})


EXPECTED = {
    "published.json",
    "reference/manifest.json", "reference/api-items/items.jsonl",
    "reference/gw2app/packs/001.jsonl.gz", "reference/gw2app/sources.json",
    "archive/market/prices/2026-09-17/012000-p4.jsonl.gz", "archive/market/prices/2026-09-17/011500-p3.jsonl.gz",
    "archive/market/prices/2026-09-17/011000-p2.jsonl.gz",
    "archive/market/listings/2026-09-17/020200-l2.jsonl.gz", "archive/market/listings/2026-09-17/010200-l1.jsonl.gz",
    "archive/market/listings-watch/2026-09-17/011540-w3.jsonl.gz",
    "archive/market/listings-watch/2026-09-17/011040-w2.jsonl.gz",
    "archive/market/listings-watch/2026-09-17/010540-w1.jsonl.gz",
    "archive/market/exchange/2026-09-17/010520-e1.jsonl.gz",
    "archive/market/holdings/2026-09-16/010000-h.jsonl.gz", "archive/market/holdings/2026-09-17/010000-h.jsonl.gz",
    "archive/market/account/2026-09-16/010000-a.jsonl.gz", "archive/market/account/2026-09-17/010000-a.jsonl.gz",
    "archive/market/transactions/2026-09-10/010000-t.jsonl.gz",
    "archive/market/transactions/2026-09-16/010000-t.jsonl.gz",
    "archive/market/transactions/2026-09-17/010000-t.jsonl.gz",
    "state/market/index/listings/020200-l2.rows.jsonl", "state/market/index/listings/020200-l2.index.json",
    "state/market/series/2026-09-17/1.jsonl", "state/market/series/folded.json",
    "state/market/market-health.json", "state/gw2app/health.json", "state/refresh/health.json",
    "state/refresh/last-build.json", "state/positions/latest.json",
}


class ACopyFixture(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        local_copy._READ.clear()
        self.base = temp_root()
        self.mirror = self.base / "mirror"
        a_full_mirror(self.mirror)
        self.root = self.base / "chino"
        self.copy = self.root / "copy"
        self.settings = viewer_settings(self.mirror, self.root, local_copy=str(self.copy))

    def tearDown(self) -> None:
        nas.forget()

    def files(self) -> set[str]:
        return {p.relative_to(self.copy).as_posix() for p in self.copy.rglob("*") if p.is_file()}

    def refresh(self) -> dict:
        return LocalCopy(self.settings, log=Heard()).refresh()


class TheSettingsTests(ACopyFixture):
    def test_a_viewer_with_a_copy_reads_the_copy_and_empty_reads_the_mirror(self) -> None:
        from compass.viewer import is_viewer, read_root, state_for_reading

        self.assertTrue(is_viewer(self.settings))
        self.assertEqual(self.copy / "reference", Path(self.settings.reference.directory))
        self.assertEqual(self.copy / "archive", Path(self.settings.storage.directory))
        self.assertEqual(self.copy, read_root(self.settings))
        self.assertEqual(self.copy / "state" / "market" / "series", state_for_reading(self.settings, "market", "series"))
        self.assertEqual(str(self.mirror / "reference"), self.settings.viewer.mirror_reference_directory)
        direct = viewer_settings(self.mirror, self.root)
        self.assertTrue(is_viewer(direct))
        self.assertFalse(direct.viewer.reads_copy)
        self.assertEqual(self.mirror / "reference", Path(direct.reference.directory))

    def test_a_pc_that_records_never_reads_a_copy(self) -> None:
        from tests.compass_support import make_settings

        producer = make_settings(self.base / "dedicated")
        self.assertFalse(producer.viewer.reads_copy)
        self.assertNotIn("copy", Path(producer.reference.directory).parts)

    def test_a_copy_outside_the_test_folder_is_refused_while_the_tests_run(self) -> None:
        from gw2api.settings import SettingsError

        his = str(Path.home() / "GW2Compass" / "copy")
        # The first door: settings naming a copy outside the test folder do not load.
        with self.assertRaises(SettingsError) as caught:
            viewer_settings(self.mirror, self.root, local_copy=his)
        self.assertIn("viewer.local_copy_directory", str(caught.exception))
        # The second: even settings built behind the guard's back are refused here.
        with outside_the_test_folder("building the very settings the guard refuses, to "
                                     "prove the copy itself refuses them too"):
            elsewhere = viewer_settings(self.mirror, self.root, local_copy=his)
        with self.assertRaises(CopyRefused):
            LocalCopy(elsewhere)


class TheFirstFillTests(ACopyFixture):
    def test_exactly_what_the_window_reads_and_nothing_else(self) -> None:
        said = self.refresh()
        self.assertTrue(said["landed"], said)
        self.assertEqual(EXPECTED, self.files())
        record = read_record(self.settings)
        self.assertTrue(copy_ready(record))
        self.assertEqual(len(EXPECTED) - 1, record["fill"]["total"], "every file but published.json, counted up front")
        self.assertEqual(record["fill"]["total"], record["fill"]["done"])
        self.assertTrue(record["filled_at"])
        # The owner's files go into this PC's own state, not into the copy.
        self.assertTrue((self.root / "state" / "projects" / "projects.json").is_file())
        self.assertEqual((self.mirror / "reference" / "manifest.json").read_bytes(),
                         (self.copy / "reference" / "manifest.json").read_bytes())

    def test_the_band_counts_the_files_while_it_fills(self) -> None:
        seen: list[str] = []
        real = LocalCopy._copy_one

        def copy_one(copy, rel, size):  # noqa: ANN001
            local_copy._READ.clear()
            if copy.record.get("fill", {}).get("done") == 10:
                copy.save()
                seen.append(band_words(self.settings))
            return real(copy, rel, size)

        with mock.patch.object(LocalCopy, "_copy_one", copy_one):
            self.refresh()
        self.assertEqual([f"copying from the NAS: 10 of {len(EXPECTED) - 1} files"], seen)

    def test_the_mirror_is_never_written_but_for_this_pc_s_own_row(self) -> None:
        from compass import records

        before = listing(self.mirror)
        self.refresh()
        self.refresh()
        after = listing(self.mirror)
        mine = f"peers/{records.machine_now()}/"
        self.assertEqual(before, {k: v for k, v in after.items() if not k.startswith(mine)})
        self.assertEqual([f"{mine}health.json"], sorted(k for k in after if k.startswith(mine)),
                         "its own row under the mirror, and nothing else")


class KeepingItCurrentTests(ACopyFixture):
    def test_a_quiet_nas_costs_one_small_read(self) -> None:
        self.refresh()
        copy = LocalCopy(self.settings, log=Heard())
        copy.passes = 1                                            # not this program's first look
        with mock.patch.object(local_copy, "_list_tree", side_effect=AssertionError("nothing moved")), \
             mock.patch.object(local_copy, "_list_archive", side_effect=AssertionError("nothing moved")):
            said = copy.refresh()
        self.assertTrue(said["landed"])
        self.assertEqual((0, 0), (said["copied"], said["removed"]))

    def test_a_newer_snapshot_takes_the_oldest_one_s_place(self) -> None:
        self.refresh()
        put(self.mirror, "archive/market/prices/2026-09-17/012500-p5.jsonl.gz", "prices 5")
        say_published(self.mirror, **{name: T0 for name in ALL_PARTS if name != "archive"}, archive=stamp(5))
        said = self.refresh()
        self.assertEqual(1, said["copied"])
        prices = sorted(p for p in self.files() if p.startswith("archive/market/prices/"))
        self.assertEqual(["archive/market/prices/2026-09-17/011500-p3.jsonl.gz",
                          "archive/market/prices/2026-09-17/012000-p4.jsonl.gz",
                          "archive/market/prices/2026-09-17/012500-p5.jsonl.gz"], prices)

    def test_a_fold_and_an_adoption_land_and_an_old_book_s_index_leaves(self) -> None:
        self.refresh()
        time.sleep(0.02)
        put(self.mirror, "state/market/series/2026-09-17/1.jsonl", "series\nfolded again\n")
        put(self.mirror, "reference/manifest.json", json.dumps({"sources": {"api-items": {"status": "current"}}}))
        put(self.mirror, "archive/market/listings/2026-09-17/030200-l3.jsonl.gz", "listings 3")
        put(self.mirror, "archive/market/listings/2026-09-17/040200-l4.jsonl.gz", "listings 4")
        put(self.mirror, "state/market/index/listings/040200-l4.rows.jsonl", "rows")
        put(self.mirror, "state/market/index/listings/040200-l4.index.json", "{}")
        say_published(self.mirror, **{name: stamp(6) for name in ALL_PARTS})
        self.refresh()
        for rel in ("state/market/series/2026-09-17/1.jsonl", "reference/manifest.json"):
            self.assertEqual((self.mirror / rel).read_bytes(), (self.copy / rel).read_bytes(), rel)
        self.assertIn("state/market/index/listings/040200-l4.rows.jsonl", self.files())
        self.assertNotIn("state/market/index/listings/020200-l2.rows.jsonl", self.files(),
                         "the index of a book the copy no longer keeps")
        self.assertNotIn("state/market/index/listings/000200-l0.rows.jsonl", self.files(), "never copied")
        self.assertEqual(["archive/market/listings/2026-09-17/030200-l3.jsonl.gz",
                          "archive/market/listings/2026-09-17/040200-l4.jsonl.gz"],
                         sorted(p for p in self.files() if p.startswith("archive/market/listings/")))

    def test_a_file_removed_from_the_copy_is_taken_again_when_a_program_starts(self) -> None:
        self.refresh()
        (self.copy / "reference" / "api-items" / "items.jsonl").unlink()
        said = self.refresh()                                      # a new LocalCopy: this program's first look
        self.assertEqual(1, said["copied"])
        self.assertIn("reference/api-items/items.jsonl", self.files())

    def test_one_program_copies_at_a_time(self) -> None:
        first, second = CopyKeeper(self.settings, log=Heard()), CopyKeeper(self.settings, log=Heard())
        try:
            self.assertTrue(first.run_once()["landed"])
            self.assertEqual({}, second.run_once(), "the lock is held: it reads what the first wrote down")
            first.stop()
            self.assertTrue(second.run_once()["landed"], "and takes over when the first one closes")
        finally:
            first.stop()
            second.stop()


class TheNasStopsAnsweringTests(ACopyFixture):
    def a_share_that_hangs(self):  # noqa: ANN201
        real = nas.look

        def look(path, what=None, *, seconds=None, again=False):  # noqa: ANN001
            return real(path, lambda p: time.sleep(3), seconds=0.3, again=again)

        return mock.patch.object(nas, "is_remote", return_value=True), mock.patch.object(nas, "look", side_effect=look)

    def test_the_copy_is_used_and_said_and_the_next_refresh_clears_it(self) -> None:
        self.refresh()
        remote, hang = self.a_share_that_hangs()
        with remote, hang:
            said = self.refresh()
        self.assertFalse(said["landed"])
        words = band_words(self.settings)
        self.assertTrue(words.startswith("the NAS is not answering since "), words)
        self.assertIn("; showing the copy from ", words)
        from compass.viewer import mirror_words

        self.assertEqual(words, mirror_words(self.settings))
        nas.forget()
        self.assertTrue(self.refresh()["landed"])
        self.assertEqual("", band_words(self.settings))

    def test_a_mirror_folder_that_is_not_there_is_said_plainly_and_the_next_refresh_clears_it(self) -> None:
        """Block 42, section 1(e) (question 232; the block-41 check's T38): the mirror's folder missing on a local path
        - a drive letter not mapped, not a share - said "showing the copy from HH:MM; refreshing from the NAS" for
        ever, since the share-that-times-out words never come.  Now the band says the folder is not there, by its
        path; the refresh keeps trying, and the folder back brings the band's usual words within one refresh."""
        from compass.server import AppState

        self.refresh()
        opened = local_copy._utc_now()
        away = self.base / "mirror-away"
        self.mirror.rename(away)
        said = self.refresh()
        self.assertFalse(said["landed"])
        words = band_words(self.settings, opened_at=opened)
        self.assertRegex(words, r"^showing the copy from \d\d:\d\d; the mirror folder is not there \(.+\)$", words)
        self.assertTrue(words.endswith(f"; the mirror folder is not there ({self.mirror})"), words)
        self.assertEqual(words, said["problem"])
        self.assertNotIn("not answering", words, "the share's words stay for the share")
        # The window's band says the same (every answer carries it).
        state = AppState.__new__(AppState)
        state.settings, state.reads_copy, state.opened_at = self.settings, True, opened
        self.assertEqual(words, state.copy_words())
        # ...and again at the next refresh: the refresh keeps trying.
        self.assertEqual(words, self.refresh()["problem"])
        away.rename(self.mirror)
        self.assertTrue(self.refresh()["landed"])
        self.assertEqual("", band_words(self.settings, opened_at=opened))
        self.assertNotIn("mirror_missing_since", read_record(self.settings))

    def test_a_mirror_with_nothing_published_yet_is_not_a_missing_folder(self) -> None:
        self.refresh()
        (self.mirror / "published.json").unlink()
        said = self.refresh()
        self.assertTrue(said["problem"].startswith("nothing readable was published yet ("), said["problem"])
        self.assertNotIn("mirror folder", band_words(self.settings))

    def test_no_copy_and_no_nas_is_one_sentence_and_the_window_opens_nothing(self) -> None:
        from compass.server import AppState

        remote, hang = self.a_share_that_hangs()
        with remote, hang:
            self.refresh()
        words = band_words(self.settings)
        self.assertTrue(words.startswith("the NAS is not answering since "), words)
        self.assertTrue(words.endswith(", and this PC has no copy of THE RECORDING PC's data yet; "
                                       "Compass opens when the NAS answers"), words)
        state = AppState(self.settings)
        waiting = threading.Thread(target=state.wait_for_the_copy, daemon=True)
        waiting.start()
        time.sleep(1.5)
        self.assertEqual(words, state.stage)
        self.assertFalse(state.loaded)
        state.stop()
        waiting.join(5)

    @unittest.skipUnless(sys.platform == "win32", "icacls is how a Windows folder is made read-only")
    def test_a_copy_folder_that_cannot_be_written_is_red_with_the_reason_and_heals(self) -> None:
        self.refresh()
        time.sleep(0.02)
        put(self.mirror, "reference/manifest.json", json.dumps({"sources": {"changed": {}}}))
        say_published(self.mirror, **{name: stamp(7) for name in ALL_PARTS})
        deny_writes(self.copy)
        try:
            said = self.refresh()
            self.assertFalse(said["landed"])
            value, _, problem = health_words(self.settings)
            self.assertTrue(problem)
            self.assertRegex(value, r"^Local copy: cannot write reference/manifest\.json: .+, since \d\d:\d\d$")
        finally:
            allow_writes(self.copy)
        self.assertTrue(self.refresh()["landed"])
        value, _, problem = health_words(self.settings)
        self.assertFalse(problem)
        self.assertRegex(value, r"^Local copy: \d.* · refreshed from the NAS at \d\d:\d\d$")


class TheMirrorFolderIsNeverMadeAgainTests(ACopyFixture):
    """Block 43, section 1(c) (his 242; the block-42 check's Finding 3): with the mirror folder gone, opening the health
    page made it again - holding only this PC's heartbeat - and a minute later the band's "the mirror folder is not
    there" went quiet over a mirror nothing was published to.  The heartbeat now writes only into a mirror folder that
    is there, and the health page's Local copy line says the band's words."""

    def heartbeat_now(self) -> None:
        from compass.health import peer_beat

        peer_beat(self.settings, local_copy._utc_now(), force=True)
        ends = time.monotonic() + 15
        while time.monotonic() < ends and any(t.name == "compass-peer-file" and t.is_alive()
                                              for t in threading.enumerate()):
            time.sleep(0.05)

    def test_the_heartbeat_does_not_make_the_mirror_folder_again(self) -> None:
        from compass import records

        self.refresh()
        self.heartbeat_now()
        mine = self.mirror / "peers" / records.machine_now() / "health.json"
        self.assertTrue(mine.is_file(), "with the folder there, the heartbeat is written as before")
        away = self.base / "mirror-away"
        self.mirror.rename(away)
        self.refresh()
        self.heartbeat_now()
        self.assertFalse(self.mirror.exists(), "the mirror folder is not made again by a viewing PC")
        self.assertIn("the mirror folder is not there", band_words(self.settings))
        away.rename(self.mirror)
        self.assertTrue(self.refresh()["landed"])
        self.assertEqual("", band_words(self.settings))

    def test_the_health_pages_local_copy_line_says_the_bands_words(self) -> None:
        self.refresh()
        self.mirror.rename(self.base / "mirror-away")
        self.refresh()
        from compass.archive import human_bytes

        value, detail, problem = health_words(self.settings)
        record = read_record(self.settings)
        self.assertEqual(f"Local copy: {human_bytes(local_copy.copy_bytes(record))} · "
                         f"{local_copy.mirror_missing_words(self.settings, record)}", value)
        self.assertRegex(value, r"^Local copy: .+ · showing the copy from \d\d:\d\d; the mirror folder is not there "
                                r"\(.+\)$")
        self.assertEqual((str(self.copy), True), (detail, problem))
        (self.base / "mirror-away").rename(self.mirror)
        self.assertTrue(self.refresh()["landed"])
        value, _, problem = health_words(self.settings)
        self.assertRegex(value, r"^Local copy: \d.* · refreshed from the NAS at \d\d:\d\d$")
        self.assertFalse(problem)

    def test_a_folder_under_a_mirror_that_is_there_is_made_and_the_mirror_itself_never(self) -> None:
        gone = self.base / "no-mirror"
        with self.assertRaises(FileNotFoundError):
            nas.folder_under(gone, "peers", "CHINO-DESKTOP")
        self.assertFalse(gone.exists())
        made = nas.folder_under(self.mirror, "peers", "CHINO-DESKTOP", "positions")
        self.assertEqual(self.mirror / "peers" / "CHINO-DESKTOP" / "positions", made)
        self.assertTrue(made.is_dir())


class TheWindowOnACopyTests(AMirror):
    """A window that really loads, from a copy of the test world's mirror."""

    def setUp(self) -> None:
        super().setUp()
        local_copy._READ.clear()
        self.copy = self.viewer_root / "copy"
        self.settings = viewer_settings(self.mirror, self.viewer_root, local_copy=str(self.copy))
        put(self.mirror, "reference/gw2app/prices/1.json.gz", "")
        (self.mirror / "reference" / "gw2app" / "prices" / "1.json.gz").write_bytes(gzip.compress(json.dumps(
            {"columns": {"date": [int(time.time()) - 86_400], "buy_price": [100], "sell_price": [120],
                         "buy_count": [5], "sell_count": [6]}}).encode("utf-8")))

    def test_it_loads_from_the_copy_the_band_says_so_until_a_refresh_lands(self) -> None:
        from compass.server import AppState

        LocalCopy(self.settings, log=Heard()).refresh()
        state = AppState(self.settings)
        self.assertTrue(state.reads_copy)
        self.assertTrue(state.copy_words().startswith("showing the copy from "), state.copy_words())
        self.assertTrue(state.copy_words().endswith("; refreshing from the NAS"))
        before = listing(self.mirror)
        state.load()
        graph, _ = state.snapshot()
        self.assertIn("Quartz Crystal", {item.name for item in graph.reference.items.values()})
        self.assertTrue(graph.market.prices, "prices from the copy's newest snapshot")
        self.assertEqual(self.copy / "state" / "market" / "series", state.series.root)
        time.sleep(0.01)
        LocalCopy(self.settings, log=Heard()).refresh()
        self.assertEqual("", state.copy_words(), "a refresh landed after the window opened")
        self.assertEqual(before, listing(self.mirror))

    def test_every_answer_carries_the_band_and_the_nas_stopping_never_holds_a_screen(self) -> None:
        from compass.server import AppState, make_server

        LocalCopy(self.settings, log=Heard()).refresh()
        state = AppState(self.settings)
        state.load()
        server = make_server(self.settings, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]

        def get(path: str) -> tuple[dict, float]:
            started = time.monotonic()
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as r:
                return json.loads(r.read().decode("utf-8")), time.monotonic() - started

        try:
            first, _ = get("/api/market")
            self.assertIn("mirror", first)
            real = nas.look

            def a_share_that_hangs(path, what=None, *, seconds=None, again=False):  # noqa: ANN001
                return real(path, lambda p: time.sleep(3), seconds=0.3, again=again)

            with mock.patch.object(nas, "is_remote", return_value=True), \
                 mock.patch.object(nas, "look", side_effect=a_share_that_hangs):
                LocalCopy(self.settings, log=Heard()).refresh()
                for path in ("/api/market", "/api/status", "/api/item/1/history"):
                    answer, seconds = get(path)
                    self.assertLess(seconds, 5.0, path)
                    self.assertTrue(answer["mirror"].startswith("the NAS is not answering since "), (path, answer))
                    self.assertIn("; showing the copy from ", answer["mirror"])
                history, _ = get("/api/item/1/history")
                self.assertNotIn("daily", history, "gw2.app's price page is read by nothing (block 41, section 4)")
            nas.forget()
            history, _ = get("/api/item/1/history")
            self.assertNotIn("daily", history)
            self.assertEqual([], history["store"], "gw2.app's page on the mirror is not the history store")
            self.assertFalse((self.copy / "reference" / "gw2app" / "prices").exists(), "and it is never copied")
        finally:
            server.shutdown()
            server.server_close()


class BOpensWhileTheCopyIsStillFetchingTests(TheWindowOnACopyTests):
    """B, opened after A wrote while B was shut (block 11, section 13).

    The real morning: CHINO-DESKTOP had been shut three and a half hours, A had
    written 165 files, and B's first open said "could not load the data" over a
    name ending in ".copying" - a file the copy was renaming into place while
    the screen was being built.
    """

    def a_half_landed_file(self) -> Path:
        """What the copy leaves in the folder while a file is landing."""
        day = self.copy / "archive" / "market" / "account" / "2026-09-20"
        day.mkdir(parents=True, exist_ok=True)
        landing = day / f"050558-77ea0413.jsonl.gz.a22f094b{local_copy.COPYING}"
        landing.write_bytes(b"half of a file")
        return landing

    def test_b_loads_with_a_file_still_landing_and_says_what_it_is_fetching(self) -> None:
        from compass.server import AppState

        LocalCopy(self.settings, log=Heard()).refresh()
        landing = self.a_half_landed_file()
        # And the copy says it is in the middle of a pass, as it does while it
        # fetches what A wrote while B was shut.
        record = dict(local_copy.read_record(self.settings))
        record["catching_up"] = {"total": 165, "done": 0, "started_at": "2026-09-20T03:50:04+00:00"}
        local_copy._READ.clear()
        from gw2api.storage import write_json_atomically

        write_json_atomically(local_copy.record_path(self.settings), record)

        state = AppState(self.settings)
        state.load()                                   # the load that failed on 20 September
        self.assertEqual("", state.error or "")
        graph, _ = state.snapshot()
        self.assertTrue(graph.reference.items, "the screen has its data")
        self.assertTrue(landing.is_file(), "the half-landed file is still there; it was skipped")
        self.assertEqual("fetching 165 files from the NAS", state.copy_is_catching_up())

    def test_a_file_that_goes_between_the_listing_and_the_open_is_skipped(self) -> None:
        from compass.server import AppState

        LocalCopy(self.settings, log=Heard()).refresh()
        day = self.copy / "archive" / "market" / "account"
        gone = sorted(day.rglob("*.jsonl*"))
        state = AppState(self.settings)
        real = shared.whole_files

        def list_then_take_one_away(folder, pattern="*.jsonl*", *, recurse=True):
            found = real(folder, pattern, recurse=recurse)
            for path in found:
                if path in gone and path.is_file():
                    path.unlink()                      # the copy renamed it away
            return found

        with mock.patch.object(shared, "whole_files", side_effect=list_then_take_one_away):
            state.load()                               # no fault
        self.assertEqual("", state.error or "")


class TheHealthWindowOnACopyTests(ACopyFixture):
    def test_the_local_copy_line(self) -> None:
        from compass import health

        self.assertEqual(("Local copy: not filled yet", str(self.copy), False), health_words(self.settings))
        self.refresh()
        value, detail, problem = health_words(self.settings)
        self.assertRegex(value, r"^Local copy: [\d.,]+ (B|KB) · refreshed from the NAS at \d\d:\d\d$")
        self.assertFalse(problem)
        cell = health._local_copy_cell(self.settings)
        self.assertEqual(("local-copy", value), (cell.key, cell.value))


class CheckOnACopyTests(ACopyFixture):
    def test_the_pages_are_counted_out_of_the_bundles_in_the_copy(self) -> None:
        import importlib

        measured = importlib.import_module("compass.contracts.measure")

        self.refresh()
        with mock.patch.object(measured, "_gw2app_bundled", return_value={"item_files": 7}) as bundled:
            self.assertEqual({"item_files": 7}, measured._gw2app(self.settings.reference.directory))
        bundled.assert_called_once()


class ThirtyDaysOfWhatHeHoldsTests(ACopyFixture):
    """Block 22, section 6: the copy on the PC he plays on takes every holdings and
    account day the mirror keeps - 30 of them now - with no change of its own."""

    def test_the_copy_holds_the_thirty_days_the_mirror_keeps(self) -> None:
        days = [(_dt.date(2026, 9, 17) - _dt.timedelta(days=n)).isoformat() for n in range(30)]
        for day in days:
            for kind in ("holdings", "account"):
                put(self.mirror, f"archive/market/{kind}/{day}/010000-{kind[0]}.jsonl.gz", kind)
        self.assertIsNone(local_copy.KEEP_SNAPSHOTS["holdings"])
        self.assertIsNone(local_copy.KEEP_SNAPSHOTS["account"])
        said = self.refresh()
        self.assertTrue(said["landed"], said)
        for kind in ("holdings", "account"):
            held = sorted(p.name for p in (self.copy / "archive" / "market" / kind).iterdir())
            self.assertEqual(sorted(days), held, kind)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
