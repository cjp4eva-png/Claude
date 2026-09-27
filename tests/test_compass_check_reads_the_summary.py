"""`compass check` reads the gw2.app summary (block 28, section 2; list item 160; the check of
block 27, Finding 1).

The gw2app contract counted its two numbers by opening every item page one by one
(contracts/measure.py _gw2app: rglob and json.loads of each of 74,180 pages): 641.6 s on
freshly copied pages, the same walk block 27 took out of the window, the plan commands and
the puller's plan world.  Where the pages' one-file summary is on disk, the item pages are
counted off one listing of their folder and the items that say where they come from off the
summary - no page opened; where there is none, the pages as before; the bundled way for a
share or a viewer's copy stays.
"""

from __future__ import annotations

import builtins
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from compass.contracts.measure import _gw2app
from compass.projects.walk import load_gw2app_sources, write_gw2app_summary
from tests.compass_support import temp_root

VENDOR = [{"vendoritem": {"vendor_name": "Miyani"}}]
FORGE = [{"mysticforgerecipe": {"name": "a recipe"}}, {"containeritem": {"container_name": "a chest"}}]


def a_reference(pages: dict[int, list], *, summary: bool) -> Path:
    """Item pages as the puller writes them, and - when asked - the summary beside them, built
    from the pages by the puller's own function."""
    reference = temp_root() / "reference"
    items = reference / "gw2app" / "items"
    items.mkdir(parents=True)
    for item_id, methods in pages.items():
        (items / f"{item_id}.json").write_text(json.dumps(
            {"item_id": item_id, "data": {"acquisitionMethods": methods}}), encoding="utf-8")
    if summary:
        write_gw2app_summary(reference, load_gw2app_sources(reference, from_pages=True))
    return reference


PAGES = {1: VENDOR, 2: FORGE, 3: [], 4: VENDOR, 5: [], 19721: [{"achievement": {"name": "Alpha Crafter"}}]}


class Opened:
    """Every file opened for reading under the item pages' folder, by any of the ways a page
    is read (open, Path.read_text, Path.open - one read can pass through several of them)."""

    def __init__(self, items: Path) -> None:
        self.items = str(items).replace("\\", "/").lower()
        self.pages: list[str] = []

    def mine(self, path: object) -> bool:
        return str(path).replace("\\", "/").lower().startswith(self.items)

    def __enter__(self) -> "Opened":
        real_open, real_read = builtins.open, Path.read_text
        real_path_open = Path.open

        def counting_open(file, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            if self.mine(file):
                self.pages.append(str(file))
            return real_open(file, *a, **kw)

        def counting_read(path, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            if self.mine(path):
                self.pages.append(str(path))
            return real_read(path, *a, **kw)

        def counting_path_open(path, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            if self.mine(path):
                self.pages.append(str(path))
            return real_path_open(path, *a, **kw)

        self.patches = [mock.patch.object(builtins, "open", counting_open),
                        mock.patch.object(io, "open", counting_open),
                        mock.patch.object(Path, "read_text", counting_read),
                        mock.patch.object(Path, "open", counting_path_open)]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for patch in reversed(self.patches):
            patch.stop()


class TheContractReadsTheSummaryTests(unittest.TestCase):
    def test_with_the_summary_no_page_is_opened_and_the_numbers_are_the_pages(self) -> None:
        with_summary = a_reference(PAGES, summary=True)
        without = a_reference(PAGES, summary=False)
        from_pages = _gw2app(without)
        self.assertEqual({"item_files": 6, "items_with_acquisition": 4}, from_pages)
        with Opened(with_summary / "gw2app" / "items") as opened:
            said = _gw2app(with_summary)
        self.assertEqual([], opened.pages, "no page opened")
        self.assertEqual(from_pages, said)

    def test_the_counter_sees_the_pages_way_open_every_page(self) -> None:
        reference = a_reference(PAGES, summary=False)
        with Opened(reference / "gw2app" / "items") as opened:
            said = _gw2app(reference)
        self.assertEqual(6, len(set(opened.pages)), "without a summary: the pages, each opened")
        self.assertEqual({"item_files": 6, "items_with_acquisition": 4}, said)

    def test_a_page_written_after_the_summary_counts_in_the_files_at_once(self) -> None:
        reference = a_reference(PAGES, summary=True)
        (reference / "gw2app" / "items" / "7.json").write_text(json.dumps({"item_id": 7, "data": {}}),
                                                                encoding="utf-8")
        self.assertEqual({"item_files": 7, "items_with_acquisition": 4}, _gw2app(reference))

    def test_only_page_files_are_counted(self) -> None:
        reference = a_reference(PAGES, summary=True)
        items = reference / "gw2app" / "items"
        (items / "8.json.tmp").write_text("{}", encoding="utf-8")
        (items / "notes.txt").write_text("", encoding="utf-8")
        self.assertEqual(6, _gw2app(reference)["item_files"])

    def test_a_summary_that_will_not_read_is_no_summary(self) -> None:
        reference = a_reference(PAGES, summary=True)
        (reference / "gw2app" / "sources.json").write_text("{not json", encoding="utf-8")
        self.assertEqual({"item_files": 6, "items_with_acquisition": 4}, _gw2app(reference))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
