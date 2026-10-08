"""The Refresh control reads the account on the PC that pressed it (block 53, section 2; THE list item 199, his words of
7 October 22:42: "COMPASS NEEDS TO BE SELF SUFFICIENT FOR ALL PCS ... I HAVE THE API ENTERED INTO COMPASS ALREADY ON
EVERY PC").

read_account_now answered a window on a PC that only views with "this PC has no API key; the account is read on
DEDICATED-PC and published at HH:MM" BEFORE it looked at the key, so on CHINO-DESKTOP the Projects screen's Refresh
showed "could not read the account" with the key set there.  Now the press reads on any PC whose settings hold a key:
on a viewer into that PC's own store (state/own-reads/<PC>) in the recorder's shape, through the one reader the PC has,
and the plans are built again from it at once; the screen then names this PC.  A PC with no key says "no API key is set
on this PC, so it cannot read the account".  The recording PC's press is as it was.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import threading
import time
import unittest
from pathlib import Path

from compass import own_reads

from tests.compass_support import make_settings, temp_root
from tests.every_pc_support import a_snapshot, a_viewer_window, holdings, named, viewer_settings
from tests.test_the_key_in_the_window import GOOD, Base, ScratchApi

UTC = _dt.timezone.utc
NO_KEY = "no API key is set on this PC, so it cannot read the account"


class ThePressOnAViewerTests(Base):
    def setUp(self) -> None:
        super().setUp()
        named(self)
        self.app = a_viewer_window(self, self.root, key=GOOD,
                                   base_url=f"http://127.0.0.1:{self.api.server_address[1]}")
        self.archive = Path(self.app.settings.storage.directory)
        a_snapshot(self.archive / "market" / "holdings", _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=14),
                   holdings(2), name="published")

    def test_the_press_reads_here_into_this_pcs_own_store_and_the_plans_take_it(self) -> None:
        before = sorted(str(p) for p in self.archive.rglob("*") if p.is_file())
        said = self.app.read_account_now()
        self.assertTrue(said["ok"], said)
        own = Path(self.app.settings.storage.state_directory) / "own-reads" / "CHINO-DESKTOP"
        self.assertEqual(1, len(list((own / "holdings").rglob("*.jsonl.gz"))), "in the recorder's shape")
        self.assertEqual(1, len(list((own / "account").rglob("*.jsonl.gz"))))
        self.assertEqual(5, self.app.graph.account.owned(100), "the made account's 5 in a bag, not the 2 published")
        self.assertEqual(250, self.app.graph.account.owned(19721))
        self.assertTrue(said["line"].startswith("your account as read on CHINO-DESKTOP at "), said["line"])
        self.assertEqual(before, sorted(str(p) for p in self.archive.rglob("*") if p.is_file()),
                         "nothing written into the archive this PC reads")
        self.assertEqual(own_reads.PRESSED, json.loads((own / "last-read.json").read_text())["why"])
        with gzip.open(next((own / "holdings").rglob("*.jsonl.gz")), "rt", encoding="utf-8") as read:
            header = json.loads(read.readline())
        self.assertEqual("CHINO-DESKTOP", header["_compass"]["machine"])

    def test_the_plans_are_built_again_at_once(self) -> None:
        asked: list[int] = []
        self.app.plans_are_stale = lambda: asked.append(1)          # type: ignore[method-assign]
        self.app.read_account_now()
        self.assertEqual([1], asked)

    def test_a_viewer_with_no_key_says_so_in_these_words(self) -> None:
        app = a_viewer_window(self, temp_root(), key=None)
        self.assertEqual({"ok": False, "problem": NO_KEY}, app.read_account_now())
        self.assertEqual([], [p for p in ScratchApi.asked if p != "/v2/build"])

    def test_one_reader_the_press_waits_for_a_read_in_progress(self) -> None:
        reads = self.app.own_reader()
        order: list[str] = []
        reads.reading.acquire()
        pressed = threading.Thread(target=lambda: order.append("pressed: " + str(self.app.read_account_now()["ok"])))
        pressed.start()
        time.sleep(0.3)
        self.assertEqual([], order, "the press waits while this PC's other read runs")
        order.append("the other read")
        reads.reading.release()
        pressed.join(10)
        self.assertEqual(["the other read", "pressed: True"], order)
        self.assertIs(reads, self.app.own_reader(), "one reader on one PC")


class TheRecordingPcTests(unittest.TestCase):
    def test_its_press_writes_the_archive_as_before_and_names_the_pc(self) -> None:
        from compass.server import AppState

        named(self, "DEDICATED-PC")
        root = temp_root()
        app = AppState(make_settings(root))
        self.addCleanup(app._stop.set)
        self.assertIsNone(own_reads.own_account_root(app.settings), "no own store: it writes the archive")
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        at = said.index("def read_account_now")
        body = said[at:said.index("\n    def ", at + 10)]
        self.assertIn('"machine": machine_name()', body)
        self.assertIn("SnapshotWriter.start(archive, kind, run_id, now", body)

    def test_no_key_on_the_recording_pc_the_same_words(self) -> None:
        from compass.server import AppState

        app = AppState(make_settings(temp_root()))
        self.addCleanup(app._stop.set)
        self.assertEqual({"ok": False, "problem": NO_KEY}, app.read_account_now())


class WhereTheOwnReadsAreTests(unittest.TestCase):
    def test_on_a_viewer_its_own_folder_and_on_the_recording_pc_none(self) -> None:
        named(self)
        viewer = viewer_settings(temp_root(), key=None)
        self.assertEqual(Path(viewer.storage.state_directory) / "own-reads" / "CHINO-DESKTOP",
                         own_reads.own_account_root(viewer))
        self.assertIsNone(own_reads.own_account_root(make_settings(temp_root())))


if __name__ == "__main__":
    unittest.main()
