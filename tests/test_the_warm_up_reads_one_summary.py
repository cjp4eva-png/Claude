"""The window's slow start: the gw2.app pages are read from their one-file summary
(block 27, section 2; list item 150; the check of block 26, Finding 3).

His window of 26 September spent 746.7 s on the warm-up step "the plans' reference data";
the check's DEDICATED-PC-shape windows 580 to 750 s, windows started 88 s apart finishing
in the same second; the viewer-shape windows beside them 10.5 to 15.7 s.  The difference:
on DEDICATED-PC the window opened all 74,180 gw2.app item pages one by one at every start
while the viewer read the pages' one-file summary, which the puller keeps beside them.
Freshly written pages (a game build's re-read rewrites them all, and every copy of the
store is fresh) opened at some 300 a second.  Now the summary is read wherever there is
one; with none, the pages are read and the window writes it, once, for the next start;
the warm-up line names what took the time.
"""

from __future__ import annotations

import gzip
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.gw2app import SourcesSummary
from compass.projects.walk import GW2APP_SOURCES_FILENAME, gw2app_summary_there, load_gw2app_sources, write_gw2app_summary
from tests.compass_support import make_settings, temp_root

ROOT = Path(__file__).resolve().parent.parent


def a_page(folder: Path, item_id: int, vendor: str) -> None:
    body = {"item_id": item_id, "data": {"acquisitionMethods": [{"vendoritem": {"vendor_name": vendor}}]}}
    with gzip.open(folder / f"{item_id}.json.gz", "wt", encoding="utf-8") as out:
        json.dump(body, out)


def a_reference(pages: dict[int, str]) -> Path:
    reference = temp_root() / "reference"
    items = reference / "gw2app" / "items"
    items.mkdir(parents=True)
    for item_id, vendor in pages.items():
        a_page(items, item_id, vendor)
    return reference


class TheSummaryIsReadWhereverThereIsOneTests(unittest.TestCase):
    def test_the_summary_is_read_and_no_page_is_opened(self) -> None:
        reference = a_reference({1: "Miyani", 2: "Hobbs"})
        write_gw2app_summary(reference, {1: "a vendor Miyani", 2: "a vendor Hobbs"})
        with mock.patch("gzip.open", side_effect=AssertionError("a page was opened")):
            self.assertEqual({1: "a vendor Miyani", 2: "a vendor Hobbs"}, load_gw2app_sources(reference))

    def test_pages_written_again_after_it_leave_it_standing(self) -> None:
        # The puller saves the summary when a page's words change, never for a page
        # written again with the same words: his summary of 22 September stood beside
        # pages rewritten on the 26th for a game build's re-read, and said what they say.
        reference = a_reference({1: "Miyani"})
        write_gw2app_summary(reference, {1: "a vendor Miyani"})
        time.sleep(0.02)
        a_page(reference / "gw2app" / "items", 1, "Miyani")
        with mock.patch("gzip.open", side_effect=AssertionError("a page was opened")):
            self.assertEqual({1: "a vendor Miyani"}, load_gw2app_sources(reference))

    def test_with_no_summary_the_pages_are_read_and_nothing_is_written(self) -> None:
        reference = a_reference({1: "Miyani"})
        self.assertFalse(gw2app_summary_there(reference))
        self.assertEqual({1: "a vendor Miyani"}, load_gw2app_sources(reference))
        self.assertFalse(gw2app_summary_there(reference), "nobody asked for it to be kept: nothing written")

    def test_kept_after_the_pages_are_read_so_the_next_start_reads_one_file(self) -> None:
        reference = a_reference({1: "Miyani", 2: "Hobbs"})
        self.assertEqual({1: "a vendor Miyani", 2: "a vendor Hobbs"}, load_gw2app_sources(reference, keep=True))
        self.assertTrue(gw2app_summary_there(reference))
        with mock.patch("gzip.open", side_effect=AssertionError("a page was opened")):
            self.assertEqual({1: "a vendor Miyani", 2: "a vendor Hobbs"}, load_gw2app_sources(reference))

    def test_not_kept_when_a_page_moved_while_they_were_read(self) -> None:
        reference = a_reference({1: "Miyani"})
        items = reference / "gw2app" / "items"
        real = Path.iterdir

        def iterdir(self):  # noqa: ANN001, ANN202 - a page lands while the folder is read
            found = list(real(self))
            if self == items:
                time.sleep(0.02)
                a_page(items, 2, "Hobbs")
            return iter(found)

        with mock.patch.object(Path, "iterdir", iterdir):
            load_gw2app_sources(reference, keep=True)
        self.assertFalse(gw2app_summary_there(reference))

    def test_the_puller_builds_from_the_pages_whatever_the_summary_says(self) -> None:
        reference = a_reference({1: "Miyani"})
        write_gw2app_summary(reference, {1: "an old word"})
        self.assertEqual({1: "a vendor Miyani"}, load_gw2app_sources(reference, from_pages=True))
        kept = SourcesSummary(reference / "gw2app")
        kept.build()
        self.assertEqual(reference / "gw2app" / GW2APP_SOURCES_FILENAME, kept.save_if_due(now=10_000.0))
        said = json.loads((reference / "gw2app" / GW2APP_SOURCES_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual({"1": "a vendor Miyani"}, said["sources"], "the puller writes the same file by the same function")


class TheWindowTests(unittest.TestCase):
    def test_the_window_keeps_it_and_a_viewer_never_writes(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn("load_gw2app_sources(reference, keep=not self.viewer)", source)

    def test_no_caller_asks_for_the_pages_but_the_puller(self) -> None:
        for name in ("server.py", "cli.py", "verify.py"):
            self.assertNotIn("from_pages=True", (ROOT / "compass" / name).read_text(encoding="utf-8"), name)
        self.assertIn("from_pages=True", (ROOT / "compass" / "gw2app.py").read_text(encoding="utf-8"))

    def test_the_warm_up_line_names_the_parts_that_took_the_time(self) -> None:
        from compass.server import AppState

        app = AppState(make_settings(temp_root()))
        self.addCleanup(app._stop.set)
        (Path(app.settings.reference.directory) / "gw2app" / "items").mkdir(parents=True, exist_ok=True)
        quick = mock.Mock(return_value={})

        def warm(**slow) -> str:  # noqa: ANN003
            parts = {name: quick for name in ("requirements", "achievements", "masteries", "acquisition_text",
                                              "events", "event_facts", "project_index", "everywhere", "seen_today")}
            parts.update(slow)
            with mock.patch.object(app, "snapshot", return_value=(SimpleNamespace(), None)), \
                    mock.patch.object(AppState, "WARM_PART_SECONDS", 0.04), \
                    mock.patch.multiple(app, **parts):
                return app._warm_the_plan_loaders()

        said = warm(requirements=lambda: time.sleep(0.05))
        self.assertIn("the wiki's facts 0.", said)
        self.assertNotIn("the masteries", said, "a part under the threshold is not named")
        said = warm(project_index=lambda earned: time.sleep(0.05))
        self.assertIn("the projects' index (the gw2.app item pages read one by one: no summary of them on disk, "
                      "written now for the next start) 0.", said)
        write_gw2app_summary(app.settings.reference.directory, {})
        self.assertIn("the projects' index 0.", warm(project_index=lambda earned: time.sleep(0.05)))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
