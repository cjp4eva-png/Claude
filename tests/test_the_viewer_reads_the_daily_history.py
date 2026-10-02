"""(block 41, section 5) A PC that only views gets the history store's daily part through the mirror.

The facts of 1 October: the history store was on DEDICATED-PC only - not in the mirror, not in a viewing PC's local
copy - so after section 4 CHINO-DESKTOP's Item chart would draw the recorder's series alone, nothing before 10
September.  Measured by a listing on 2 October: the daily part is 27,997 files and 4,844,304,516 bytes, 77% of the
store's 6.28 GB - not the small part the block took it for.  So the recorder publishes the daily part (and the
store's item list) to the mirror as a part of its own, once an hour on a lane of its own, and a viewing PC's chart
reads the ONE item's file from the mirror when it is asked for - through nas.look, never copied into its local copy
(4.84 GB).  The hourly, minute and raw kinds stay on DEDICATED-PC, and a window they would have answered says that
this PC holds the daily history only.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import nas
from compass.everywhere import DAILY_ONLY_HERE, NAS_HISTORY_UNREAD, NO_PRICES_YET
from compass.history.over_time import covers_words, empty_words, price_over_time, unread_words
from compass.local_copy import PARTS
from compass.published_parts import HISTORY_PUBLISHED, recorder_parts
from compass.viewer import history_for_reading

from tests.compass_support import make_settings, temp_root
from tests.test_the_price_over_time import ITEM, NOW, the_recorder, the_store
from tests.test_the_viewer import viewer_settings


class TheRecorderPublishesTheDailyPartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.store = the_store(self.root)
        (self.store / "items.json").write_text(json.dumps({"items": [ITEM]}), encoding="utf-8")
        (self.store / "manifest.json").write_text("{}", encoding="utf-8")
        for kind in ("raw",):
            (self.store / kind).mkdir(parents=True, exist_ok=True)
            (self.store / kind / f"{ITEM}.jsonl.gz").write_bytes(gzip.compress(b""))

    def part(self):  # noqa: ANN201
        return next(part for part in recorder_parts(self.settings) if part.name == "history-daily")

    def test_its_own_part_once_an_hour_on_a_lane_of_its_own_never_pruned(self) -> None:
        part = self.part()
        self.assertEqual((3600.0, "history", ()), (part.every, part.lane, part.prune))

    def test_it_carries_the_daily_files_and_the_item_list_alone(self) -> None:
        names = [rel for _, rel in self.part().files()]
        self.assertEqual([f"{HISTORY_PUBLISHED}/daily/{ITEM}.jsonl.gz", f"{HISTORY_PUBLISHED}/items.json"], names)
        self.assertEqual("state/market/history", HISTORY_PUBLISHED)

    def test_the_local_copy_never_takes_it(self) -> None:
        held = [folder for part in PARTS for folder in part.folders] + [file for part in PARTS for file in part.files]
        self.assertFalse([one for one in held if one.startswith("state/market/history")], held)


class TheViewersReadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.mirror = self.root / "mirror"
        self.series = the_recorder(self.root)
        self.store = the_store(self.mirror / "x")              # made, then moved where the mirror keeps it
        target = self.mirror / "state" / "market" / "history"
        target.parent.mkdir(parents=True, exist_ok=True)
        self.store.rename(target)
        self.store = target
        (self.mirror / "reference").mkdir(parents=True, exist_ok=True)

    def test_dedicated_pc_reads_its_own_store_every_kind(self) -> None:
        settings = make_settings(self.root)
        root, kinds, opener = history_for_reading(settings)
        self.assertEqual(Path(settings.storage.state_directory) / "market" / "history", root)
        self.assertEqual(("daily", "hourly", "minute"), kinds)
        self.assertIsNone(opener)

    def test_a_viewer_reads_the_mirror_s_daily_part_one_file_when_asked(self) -> None:
        settings = viewer_settings(self.mirror, self.root / "viewer")
        root, kinds, opener = history_for_reading(settings)
        self.assertEqual((self.mirror / "state" / "market" / "history", ("daily",)), (root, kinds))
        looked: list[str] = []
        real = nas.look

        def counted(path, what=None, **kw):  # noqa: ANN001, ANN003, ANN202
            looked.append(Path(path).name)
            return real(path, what, **kw)

        with mock.patch.object(nas, "look", side_effect=counted):
            reading = price_over_time(ITEM, series=self.series, history_root=root, since=None, now=NOW, kinds=kinds,
                                      opener=opener)
        self.assertEqual([f"{ITEM}.jsonl.gz"], looked, "the one item's daily file, read through nas.look")
        self.assertEqual(_dt.datetime(2012, 10, 12, tzinfo=_dt.timezone.utc), reading.points[0]["t"])
        self.assertEqual({"daily"}, {p["kind"] for p in reading.store})

    def test_a_window_the_hours_would_answer_says_this_pc_holds_the_daily_history_only(self) -> None:
        settings = viewer_settings(self.mirror, self.root / "viewer")
        root, kinds, opener = history_for_reading(settings)
        reading = price_over_time(ITEM, series=self.series, history_root=root, since=NOW - _dt.timedelta(days=30),
                                  now=NOW, kinds=kinds, opener=opener)
        self.assertEqual({"daily"}, {p["kind"] for p in reading.store})
        self.assertTrue(reading.daily_only)
        said = covers_words(reading)
        self.assertTrue(said.endswith(DAILY_ONLY_HERE.format(first="2 Sep 2026", last="10 Sep 2026")), said)
        self.assertTrue(said.endswith("this PC holds the daily history only: 2 Sep 2026 to 10 Sep 2026 by the day "
                                      "(DEDICATED-PC holds it by the hour)"), said)
        year = price_over_time(ITEM, series=self.series, history_root=root, since=NOW - _dt.timedelta(days=365),
                               now=NOW, kinds=kinds, opener=opener)
        self.assertFalse(year.daily_only, "a year is drawn by the day on DEDICATED-PC too")

    def test_a_nas_that_does_not_answer_holds_no_screen(self) -> None:
        settings = viewer_settings(self.mirror, self.root / "viewer")
        root, kinds, opener = history_for_reading(settings)
        with mock.patch.object(nas, "look", side_effect=nas.NasNotAnswering("the NAS is not answering")):
            reading = price_over_time(ITEM, series=self.series, history_root=root, since=None, now=NOW, kinds=kinds,
                                      opener=opener)
        self.assertEqual([], reading.store)
        self.assertTrue(reading.recorder, "the recorder's series alone")
        # ...and the chart says so in place (block 42, section 1(a); question 224).
        self.assertTrue(reading.unread)
        self.assertTrue(covers_words(reading).endswith(
            " · the history before 10 Sep 2026 lies on the NAS and could not be read now"), covers_words(reading))

    def test_a_mirror_folder_that_is_not_there_says_the_older_history_could_not_be_read(self) -> None:
        """Block 42, section 1(a) (question 224; the block-41 check's T38): the viewer's mirror setting naming a folder
        that does not exist - a drive letter not mapped - read at "all" and at a year: the recorder's series alone, and
        the covers words, in the chart's period words, say the history before the recorder's first day lies on the NAS
        and could not be read now.  An item the mirror holds no file of says nothing of the kind."""
        gone = viewer_settings(self.root / "no-mirror-here", self.root / "viewer-gone")
        root, kinds, opener = history_for_reading(gone)
        said = NAS_HISTORY_UNREAD.format(day="10 Sep 2026")
        for since in (None, NOW - _dt.timedelta(days=365)):
            reading = price_over_time(ITEM, series=self.series, history_root=root, since=since, now=NOW, kinds=kinds,
                                      opener=opener)
            self.assertEqual([], reading.store)
            self.assertTrue(reading.recorder)
            self.assertEqual(said, unread_words(reading))
            self.assertTrue(covers_words(reading).endswith(" · " + said), covers_words(reading))
        # A window the recorder answers whole never asks the NAS: nothing to say.
        day = price_over_time(ITEM, series=self.series, history_root=root, since=NOW - _dt.timedelta(days=1), now=NOW,
                              kinds=kinds, opener=opener)
        self.assertEqual(("", False), (unread_words(day), day.unread))
        # The mirror there, the item's file not: an item the store holds no file of - no sentence.
        there = viewer_settings(self.mirror, self.root / "viewer")
        root, kinds, opener = history_for_reading(there)
        other = price_over_time(ITEM + 1, series=self.series, history_root=root, since=None, now=NOW, kinds=kinds,
                                opener=opener)
        self.assertEqual(("", False), (unread_words(other), other.unread))
        self.assertEqual(NO_PRICES_YET, empty_words(other))
        # And with the mirror there the covers words are block 41's, the sentence nowhere.
        whole = price_over_time(ITEM, series=self.series, history_root=root, since=None, now=NOW, kinds=kinds,
                                opener=opener)
        self.assertNotIn("could not be read", covers_words(whole))
        self.assertTrue(covers_words(whole).startswith("the history store: "), covers_words(whole))

    def test_the_chart_s_answer_carries_it_for_the_panel_s_source_line(self) -> None:
        from compass.server import history_payload

        gone = viewer_settings(self.root / "no-mirror-here", self.root / "viewer-gone")
        root, kinds, opener = history_for_reading(gone)
        payload = history_payload(self.series, root, ITEM, since=None, until=None, now=NOW, kinds=kinds, opener=opener)
        said = NAS_HISTORY_UNREAD.format(day="10 Sep 2026")
        self.assertEqual(said, payload["unread"])
        self.assertTrue(payload["covers"].endswith(" · " + said), payload["covers"])
        self.assertEqual("", payload["nothing"])
        page = Path(__file__).resolve().parents[1] / "compass" / "web"
        self.assertIn('id="history-source"', (page / "index.html").read_text(encoding="utf-8"))
        self.assertIn("h.unread", (page / "app.js").read_text(encoding="utf-8"))

    def test_an_empty_window_whose_file_could_not_be_read_claims_no_absence(self) -> None:
        gone = viewer_settings(self.root / "no-mirror-here", self.root / "viewer-gone")
        root, kinds, opener = history_for_reading(gone)
        reading = price_over_time(ITEM + 1, series=self.series, history_root=root, since=None, now=NOW, kinds=kinds,
                                  opener=opener)
        self.assertTrue(reading.empty and reading.unread)
        self.assertEqual("", empty_words(reading), "never \"no prices\" for a file that was never read")
        self.assertEqual(NAS_HISTORY_UNREAD.format(day="2 Oct 2026"), covers_words(reading))

    def test_the_window_on_a_viewer_asks_the_same(self) -> None:
        from compass.server import AppState

        settings = viewer_settings(self.mirror, self.root / "viewer")
        state = AppState.__new__(AppState)
        state.settings = settings
        root, kinds, _ = state.history_reading()
        self.assertEqual((self.mirror / "state" / "market" / "history", ("daily",)), (root, kinds))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
