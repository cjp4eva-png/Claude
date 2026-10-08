"""(Step 6, block 1, section 2) The window on another PC reads the mirror and writes nothing there.

Audit B's two-PC test (point 7, findings 6 and 29): a second window wrote into
the first PC's reference folder, caught up on its own, showed neither price history
nor a position, and read another machine's pid as its own.  A viewer reads
DEDICATED-PC's mirror, writes only under its own state, and says so.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from gw2api.settings import _validate, settings_from_values

from compass import nas
from compass.publish import Publisher
from compass.published_parts import WrittenPages, puller_parts, recorder_parts, refresh_parts

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world


def viewer_settings(mirror: Path, root: Path, *, local_copy: str = "", **storage: str):  # noqa: ANN201
    """A viewer's settings.  Block 1's viewer reads the mirror directly (no local copy);
    block 2's tests name a copy folder under the test's own root."""
    raw = {
        "viewer": {"local_copy_directory": local_copy},
        # Inside this test's own folder, like every other path (block 4, section 0).
        "market": {"watchlist_file": str(root / "config" / "watchlist.json")},
        "features": [],
        "api_key": None,
        "api_key_env": "COMPASS_TEST_VIEWER_HAS_NO_KEY",
        "storage": {"directory": str(mirror / "archive"), "gap_database": str(root / "gaps.sqlite"),
                    "state_directory": str(root / "state"), "published_directory": str(mirror),
                    "nas_directory": str(root / "nas-archive"),
                    # A viewer keeps nothing on the NAS archive (block 34, section 12): the recorder does.
                    "keeper_directory": "", **storage},
        "logging": {"directory": str(root / "logs"), "console": False},
        # The reference folder is the mirror; the tiles are this PC's own and go
        # nowhere near it (block 8, section 8).
        "reference": {"directory": str(mirror / "reference"), "local_files_directory": str(root / "nas"),
                      "tiles_directory": str(root / "tiles"),
                      "check_contracts": False, "urls": {"estreya": "", "wardrobe": ""}},
        # Never his own NAS copy of Black Box's archive, and never the live one
        # on the PC he plays on (block 10, section 9): this test's own folder.
        "drops": {"archive_path": str(root / "blackbox" / "archive.db"),
                  "live_archive_path": str(root / "blackbox" / "live.db"),
                  "backups_directory": str(root / "blackbox" / "archives")},
    }
    return settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")


def listing(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args, **kw) -> None:  # noqa: ANN001
        self.lines.append(message % args if args else message)

    warning = error = debug = info


class AMirror(unittest.TestCase):
    """DEDICATED-PC's store in one folder, published to a second, read by a third."""

    def setUp(self) -> None:
        nas.forget()
        self.base = temp_root()
        self.dedicated = self.base / "dedicated"
        build_world(self.dedicated)
        self.producer = make_settings(self.dedicated)
        state = Path(self.producer.storage.state_directory)
        (state / "projects").mkdir(parents=True)
        (state / "projects" / "projects.json").write_text(json.dumps({"projects": []}), encoding="utf-8")
        (state / "positions").mkdir(parents=True)
        (state / "positions" / "latest.json").write_text(json.dumps({
            "position": {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1206, "x": 1.0, "y": 2.0,
                         "z": 3.0, "at": NOW.isoformat()}, "arrived_at": NOW.isoformat()}), encoding="utf-8")
        (state / "market").mkdir(parents=True)
        (state / "market" / "market-health.json").write_text(json.dumps({"checked_at": NOW.isoformat(), "jobs": {}}),
                                                            encoding="utf-8")
        self.mirror = Path(self.producer.storage.published_directory)
        publisher = Publisher(self.mirror, state / "market", program="recorder", log=Heard(), machine="DEDICATED-PC")
        for part in (recorder_parts(self.producer, today=lambda: NOW.date()) + refresh_parts(self.producer)
                     + puller_parts(self.producer, WrittenPages(Path(self.producer.reference.directory)))):
            publisher.publish(part)
        self.viewer_root = self.base / "chino"
        self.settings = viewer_settings(self.mirror, self.viewer_root)

    def tearDown(self) -> None:
        nas.forget()


class TheTestsNeverTouchHisOwnFiles(AMirror):
    def test_black_box_s_archive_in_a_test_is_always_under_the_test_s_own_folder(self) -> None:
        for settings in (self.settings, self.producer):
            for path in (settings.drops.archive_path, settings.drops.backups_directory):
                self.assertNotIn("192.168.1.88", str(path), "never the real NAS")
                self.assertTrue(str(path).startswith(str(self.base)), path)


class WhoIsAViewerTests(AMirror):
    def test_the_settings_decide_and_a_viewer_never_publishes(self) -> None:
        from compass.published_parts import recorder_parts as parts, start_publishing
        from compass.viewer import is_viewer

        self.assertTrue(is_viewer(self.settings))
        self.assertFalse(is_viewer(self.producer))
        self.assertIsNone(start_publishing(self.settings, "recorder", parts(self.settings), log=Heard()))

    def test_the_programs_that_produce_data_refuse_on_a_viewer(self) -> None:
        from compass.cli import main

        config = self.viewer_root / "config.local.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({
            "features": [], "api_key": None, "api_key_env": "COMPASS_TEST_VIEWER_HAS_NO_KEY",
            "storage": {"directory": str(self.mirror / "archive"), "state_directory": str(self.viewer_root / "state"),
                        "gap_database": str(self.viewer_root / "gaps.sqlite"), "published_directory": str(self.mirror),
                        "nas_directory": str(self.viewer_root / "nas-archive"), "keeper_directory": ""},
            "logging": {"directory": str(self.viewer_root / "logs"), "console": False},
            "reference": {"directory": str(self.mirror / "reference"),
                          "tiles_directory": str(self.viewer_root / "tiles"),
                          "local_files_directory": str(self.viewer_root / "nas")},
            "drops": {"archive_path": str(self.viewer_root / "blackbox" / "archive.db"),
                      "live_archive_path": str(self.viewer_root / "blackbox" / "live.db"),
                      "backups_directory": str(self.viewer_root / "blackbox" / "archives")},
            "market": {"watchlist_file": str(self.viewer_root / "config" / "watchlist.json")},
            "viewer": {"local_copy_directory": ""}}), encoding="utf-8")
        before = listing(self.mirror)
        for command in (["market", "run", "--once"], ["gw2app", "run"], ["refresh-job", "run"], ["refresh"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--config", str(config), *command])
            self.assertEqual(1, code, command)
            self.assertIn("this PC only views what DEDICATED-PC publishes", out.getvalue())
        self.assertEqual(before, listing(self.mirror))


class TheOwnersFilesTests(AMirror):
    """His own files are records now (block 3), and from block 4, section 1.2 the
    first start on this version keeps this PC's own records and merges his into
    them, rather than taking the master whole and losing what was made here."""

    def test_the_first_start_keeps_what_was_made_here_and_merges_his_in(self) -> None:
        from compass import records
        from compass.viewer import BEFORE_MERGE, keep_our_own_records

        state = Path(self.settings.storage.state_directory)
        mine = records.KINDS["projects"].path(state)
        mine.parent.mkdir(parents=True, exist_ok=True)
        mine.write_text(json.dumps({"projects": [{"name": "made on CHINO-DESKTOP"}]}), encoding="utf-8")
        said = keep_our_own_records(self.settings)
        names = {row["name"] for row in records.records_in(records.read_payload(mine, "projects"),
                                                           "projects").values()}
        self.assertIn("made on CHINO-DESKTOP", names, "nothing of a viewer's is thrown away")
        self.assertEqual(1, said["given_ids"].get("projects"), "its own record was given an id")
        kept = Path(str(mine) + BEFORE_MERGE)
        self.assertIn("made on CHINO-DESKTOP", kept.read_text(encoding="utf-8"), "its own copy is kept beside")
        # The copy beside and the master's merge happen once; the ids are asked
        # for at every start, file by file (block 5, section 2).
        again = keep_our_own_records(self.settings)
        self.assertFalse(again["first_start"], "the copy beside is kept once")
        self.assertNotIn("merged", again)
        self.assertEqual({}, again["given_ids"], "and by now nothing is without one")

    def test_after_that_a_record_changed_here_stays_and_the_others_follow(self) -> None:
        from compass import records
        from compass.viewer import keep_our_own_records, merge_from_the_master

        state = Path(self.settings.storage.state_directory)
        keep_our_own_records(self.settings)
        theirs = self.mirror / "owner" / "projects" / "projects.json"
        records.save_merged(theirs, {"projects": [{"name": "Aurora", "priority": "High"},
                                                  {"name": "Bolt", "priority": "Normal"}]},
                            kind="projects", machine="DEDICATED-PC", journal=False)
        merge_from_the_master(self.settings)
        mine = records.KINDS["projects"].path(state)
        records.save_merged(mine, {"projects": [{"name": "Aurora", "priority": "Low"},
                                                {"name": "Bolt", "priority": "Normal"}]},
                            kind="projects", machine="CHINO-DESKTOP", journal=False)
        merge_from_the_master(self.settings)
        found = {row["name"]: row for row in records.records_in(records.read_payload(mine, "projects"),
                                                                "projects").values()}
        self.assertEqual("Low", found["Aurora"]["priority"], "what he changed here stays until it comes back")
        self.assertEqual("Normal", found["Bolt"]["priority"], "and the rest of the master lands beside it")


class TheWindowOnAViewerTests(AMirror):
    def setUp(self) -> None:
        super().setUp()
        from compass.server import AppState

        self.state = AppState(self.settings)

    def test_it_loads_from_the_mirror_and_writes_nothing_there(self) -> None:
        before = listing(self.mirror)
        self.state.load()
        graph, _ = self.state.snapshot()
        self.assertEqual((NOW - _dt.timedelta(minutes=3)).isoformat(), graph.market.prices_at,
                         "the prices are the snapshot DEDICATED-PC published")
        self.assertIn("Quartz Crystal", {item.name for item in graph.reference.items.values()})
        self.assertEqual(Path(self.mirror / "state" / "market" / "series"), self.state.series.root)
        self.assertFalse(self.state.check_the_game_build(), "a build change is DEDICATED-PC's to handle")
        self.assertEqual(before, listing(self.mirror))
        written = [p for p in self.viewer_root.rglob("*") if p.is_file()]
        self.assertTrue(all(str(p).startswith(str(self.viewer_root)) for p in written))

    def test_no_key_means_this_pc_cannot_read_the_account(self) -> None:
        # Block 53, section 2: the words of a PC with no key, never "read on DEDICATED-PC".
        said = self.state.read_account_now()
        self.assertFalse(said["ok"])
        self.assertEqual("no API key is set on this PC, so it cannot read the account", said["problem"])

    def test_the_position_comes_from_the_mirror_when_the_port_is_held_here_and_says_so(self) -> None:
        position = self.state.position()
        self.assertEqual("Babyrasta", position.character)
        self.assertTrue(self.state.position_source_words().startswith("as DEDICATED-PC published it"))
        self.state.load()
        card = self.state.map_payload({}, NOW)["position"]
        self.assertTrue(card["source"].startswith("as DEDICATED-PC published it"), card["source"])

    def test_a_published_index_for_the_newest_book_is_read_and_none_is_built(self) -> None:
        from compass.archive import newest_whole
        from compass.graph.loaders import SnapshotIndex

        latest = newest_whole(self.mirror / "archive" / "market" / "listings")[0]
        theirs = self.mirror / "state" / "market" / "index" / "listings"
        SnapshotIndex.ensure(latest, theirs)                   # as DEDICATED-PC's window left it
        mine = Path(self.settings.storage.state_directory) / "market" / "index" / "listings"
        index = SnapshotIndex.ensure(latest, mine, published=theirs)
        self.assertEqual(theirs, index.rows_path.parent)
        self.assertFalse(mine.exists())

    def test_the_band_says_the_update_is_dedicated_pc_s(self) -> None:
        from compass.manifest import MANIFEST_FILENAME
        from compass.refresh import update_words

        manifest = self.mirror / "reference" / MANIFEST_FILENAME
        manifest.write_text(json.dumps({"game_build": 2, "game_update": {"build": 2, "previous": 1,
                                                                         "seen_at": NOW.isoformat()},
                                        "sources": {"api-items": {"status": "current", "game_build": 1},
                                                    "api-minis": {"status": "current", "game_build": 2}}}),
                            encoding="utf-8")
        said = update_words(self.settings)
        self.assertIn("Loading what's new on DEDICATED-PC: minis done", said)


class TheNasStopsAnsweringTests(AMirror):
    def test_every_screen_answers_from_what_was_loaded_within_five_seconds(self) -> None:
        import threading
        import urllib.request

        from compass.server import AppState, make_server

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
            real = nas.look

            def a_share_that_hangs(path, what=None, *, seconds=None):  # noqa: ANN001
                return real(path, lambda p: time.sleep(3), seconds=0.3)

            with mock.patch.object(nas, "is_remote", return_value=True), \
                 mock.patch.object(nas, "look", side_effect=a_share_that_hangs):
                answer, seconds = get("/api/market")
                self.assertLess(seconds, 5.0)
                self.assertTrue(answer["mirror"].startswith("the NAS is not answering since "), answer["mirror"])
                self.assertIn("; showing what was published at ", answer["mirror"])
                self.assertEqual({k: v for k, v in first.items() if k != "mirror"},
                                 {k: v for k, v in answer.items() if k != "mirror"})
                status, seconds = get("/api/status")
                self.assertLess(seconds, 5.0)
                self.assertEqual(answer["mirror"], status["mirror"])
                never, seconds = get("/api/drops")
                self.assertLess(seconds, 5.0)
                self.assertEqual(answer["mirror"], never["error"])
        finally:
            server.shutdown()
            server.server_close()


class APinOnAViewerTests(AMirror):
    def test_a_change_he_makes_here_is_written_down_for_the_other_pc(self) -> None:
        import threading
        import urllib.request

        from compass.server import AppState, make_server

        state = AppState(self.settings)
        server = make_server(self.settings, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]

        from tests.compass_support import page_headers

        def post(path: str, body: dict) -> dict:
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode("utf-8"),
                                             headers=page_headers(state, port), method="POST")
            with urllib.request.urlopen(request, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))

        try:
            from compass import records

            state.load()
            said = post("/api/watch", {"item_id": 1, "kind": "buy_orders_at_least", "price": 1})
            self.assertNotIn("error", said, said)
            lines = records.read_journal(records.journal_path(self.settings))
            self.assertEqual(["watch"], [line["kind"] for line in lines], lines)
            self.assertEqual(records.machine_now(), lines[0]["changed_on"])
            self.assertEqual(1, lines[0]["seq"])
        finally:
            server.shutdown()
            server.server_close()


class TheMirrorOnAShareTests(unittest.TestCase):
    """The mirror is on the NAS: a mapped drive resolves to its share, and SQLite
    refuses a share written as a URI authority (found on the real mirror)."""

    def test_the_mystic_crafting_database_is_opened_with_four_slashes(self) -> None:
        from compass.sources.mysticcrafting import read_only_uri

        share = Path(r"\\192.168.1.88\NAZ\GW2 Compass\published\reference\mysticcrafting\data.db")
        with mock.patch.object(Path, "resolve", lambda self: share):
            said = read_only_uri(Path("N:/GW2 Compass/published/reference/mysticcrafting/data.db"))
        self.assertEqual("file:////192.168.1.88/NAZ/GW2%20Compass/published/reference/mysticcrafting/data.db?mode=ro", said)


class GwAppSourcesInOneFileTests(unittest.TestCase):
    """A plan build reads what gw2.app says about each item: 74,000 pages, 608 s over
    the NAS on 16 September.  The puller keeps the same answer in one file."""

    def page(self, reference: Path, item_id: int, methods: list) -> Path:
        path = reference / "gw2app" / "items" / f"{item_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"item_id": item_id, "data": {"acquisitionMethods": methods}}), encoding="utf-8")
        return path

    def test_the_summary_says_what_the_pages_say_and_a_viewer_reads_it(self) -> None:
        from compass.gw2app import SourcesSummary
        from compass.projects.walk import load_gw2app_sources

        reference = temp_root() / "reference"
        self.page(reference, 1, [{"vendoritem": {"vendor_name": "Miyani"}}])
        self.page(reference, 2, [{"mysticforgerecipe": {}}])
        summary = SourcesSummary(reference / "gw2app")
        summary.build()
        summary.note(3, {"data": {"acquisitionMethods": [{"containeritem": {"container_name": "a Chest"}}]}})
        self.page(reference, 3, [{"containeritem": {"container_name": "a Chest"}}])
        self.assertEqual(reference / "gw2app" / "sources.json", summary.save_if_due(now=10_000.0))
        self.assertIsNone(summary.save_if_due(now=10_001.0), "nothing changed since")
        from_pages = load_gw2app_sources(reference, from_pages=True)
        self.assertEqual({1: "a vendor Miyani", 2: "a Mystic Forge recipe", 3: "a container a Chest"}, from_pages)
        (reference / "gw2app" / "items" / "1.json").unlink()        # a page it would no longer see
        # The summary wherever there is one, on every PC since block 27, section 2.
        self.assertEqual(from_pages, load_gw2app_sources(reference))

    def test_with_no_summary_a_viewer_reads_the_pages(self) -> None:
        from compass.projects.walk import load_gw2app_sources

        reference = temp_root() / "reference"
        self.page(reference, 1, [{"wvlisting": {}}])
        self.assertEqual({1: "the Wizard's Vault"}, load_gw2app_sources(reference))


class ThePagesInBundlesTests(unittest.TestCase):
    """A plan walk asks for thousands of gw2.app pages; over the NAS one read each did
    not finish in fifteen minutes on 16 September.  A viewer reads them out of bundles."""

    def pages(self, reference: Path, ids: list[int]) -> Path:
        root = reference / "gw2app"
        for item_id in ids:
            path = root / "items" / f"{item_id}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"item_id": item_id, "fetched_at": NOW.isoformat(),
                                        "data": {"usedIn": [], "acquisitionMethods": [{"vendoritem": {"vendor_name": f"v{item_id}"}}]}}),
                            encoding="utf-8")
        return root

    def test_a_page_reads_the_same_out_of_its_bundle_and_only_changed_bundles_are_rebuilt(self) -> None:
        from compass.graph.gw2app_data import Gw2AppData
        from compass.gw2app_packs import SAVE_SECONDS, PagePacks, pack_path, shard_of

        reference = temp_root() / "reference"
        root = self.pages(reference, [1, 2, 257, 19721])
        packs = PagePacks(root)
        packs.build()
        self.assertEqual(shard_of(1), shard_of(257))
        from_files = {item_id: Gw2AppData(reference).page(item_id) for item_id in (1, 2, 257, 19721)}
        for page in (root / "items").iterdir():
            page.unlink()                                   # only the bundles can answer now
        bundled = Gw2AppData(reference, bundled=True)
        for item_id in (1, 2, 257, 19721):
            self.assertEqual(from_files[item_id], bundled.page(item_id), item_id)
        self.assertIsNone(bundled.page(3))
        before = {s: pack_path(root, s).stat().st_mtime_ns for s in (shard_of(1), shard_of(2))}
        time.sleep(0.02)
        self.pages(reference, [513])                      # shard of 1 again
        packs.note(513)
        self.assertEqual([pack_path(root, shard_of(513))], packs.save_if_due(now=time.monotonic() + SAVE_SECONDS + 1))
        self.assertEqual(before[shard_of(2)], pack_path(root, shard_of(2)).stat().st_mtime_ns, "an unchanged bundle stays")
        self.assertEqual(513, Gw2AppData(reference, bundled=True).page(513)["item_id"])

    def test_check_counts_the_pages_out_of_the_bundles_on_a_share(self) -> None:
        from compass import nas
        from compass.contracts.measure import _gw2app
        from compass.gw2app_packs import PagePacks

        reference = temp_root() / "reference"
        root = self.pages(reference, [1, 2, 3])
        PagePacks(root).build()
        from_pages = _gw2app(reference)
        for page in (root / "items").iterdir():
            page.unlink()
        with mock.patch.object(nas, "is_remote", return_value=True):
            self.assertEqual(from_pages, _gw2app(reference))
        self.assertEqual({"item_files": 3, "items_with_acquisition": 3}, from_pages)

    def test_the_bundles_have_a_lane_of_their_own_and_the_pages_part_leaves_them_out(self) -> None:
        settings = make_settings(temp_root())
        reference = Path(settings.reference.directory)
        root = self.pages(reference, [1])
        from compass.gw2app_packs import PagePacks

        PagePacks(root).build()
        parts = {p.name: p for p in puller_parts(settings, WrittenPages(reference))}
        self.assertEqual(["reference/gw2app/items/1.json"], [rel for _, rel in parts["gw2app"].files()])
        self.assertEqual(256, len(parts["gw2app-packs"].files()))
        self.assertEqual(("packs", "big", "small"), (parts["gw2app-packs"].lane_name, parts["gw2app"].lane_name,
                                                     parts["puller-health"].lane_name))


class TheCachesOfAViewerTests(AMirror):
    def test_tiles_and_the_web_engine_loader_live_under_its_own_state(self) -> None:
        from compass.viewer import cache_root

        state = Path(self.settings.storage.state_directory)
        self.assertEqual(state / "cache" / "tiles", cache_root(self.settings, "tiles"))
        self.assertEqual(Path(self.producer.reference.directory) / "tiles", cache_root(self.producer, "tiles"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
