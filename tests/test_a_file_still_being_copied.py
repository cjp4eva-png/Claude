"""(Block 11, section 13) The window never fails on a file the copy is writing.

20 September, 03:50, CHINO-DESKTOP, the first open after three and a half hours
shut.  The screen said:

    Loading your data - could not load the data: [Errno 2] No such file or
    directory: '...\\copy\\archive\\market\\account\\2026-09-20\\050558-77ea0413.jsonl.gz.a22f094b.copying'

and its log said "window data failed to load" at 03:50:04, "local copy
refreshed ... copied=165" at 03:50:05 and "window data loaded" at 03:50:37 -
the load that failed was a race with the copy, and the next pass simply worked.

The cause: every listing left out the recorder's own temporary endings
(".part", ".tmp") and none of them left out the copy's (".copying"), and the
copy renamed the file between the listing and the open.

What these hold:

* no loader lists a name still carrying an unfinished ending, and the ending is
  one constant that everybody imports;
* a file that goes between the listing and the open is an empty snapshot, never
  a fault;
* while the copy is fetching files the window says so, in files;
* and a load that failed only because of that race is not shown as a failure.
"""

from __future__ import annotations

import gzip
import json
import unittest
from pathlib import Path

from compass import shared
from compass.archive import iter_snapshot, newest_whole
from compass.local_copy import COPYING, catching_up_words

from tests.compass_support import temp_root


def a_snapshot(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = gzip.open if path.name.endswith(".gz") else open
    with opener(path, "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"kind": "account", "endpoint": "account",
                                           "started_at": "2026-09-20T05:05:58+00:00"}}) + "\n")
        for row in rows:
            out.write(json.dumps(row) + "\n")
        out.write(json.dumps({"_compass_end": {"records": len(rows)}}) + "\n")
    return path


class OneConstantTests(unittest.TestCase):
    def test_the_copy_and_the_loaders_use_the_same_name(self) -> None:
        self.assertEqual(".copying", shared.COPYING)
        self.assertIs(COPYING, shared.COPYING,
                      "two copies of this string is how 03:50 on 20 September happened")
        self.assertEqual((".part", ".tmp", ".copying"), shared.UNFINISHED)

    def test_no_loader_writes_the_endings_out_by_hand(self) -> None:
        # Every listing goes through the one helper.  A new one that spells the
        # endings out again is the fault this section is about.
        root = Path(__file__).resolve().parents[1] / "compass"
        said = []
        for path in sorted(root.rglob("*.py")):
            if path.name in ("shared.py", "local_copy.py"):
                continue
            text = path.read_text(encoding="utf-8")
            for line in text.splitlines():
                if ".jsonl*" in line and "rglob" in line or ".jsonl*" in line and "glob" in line:
                    if "whole_files" in line:
                        continue
                    said.append(f"{path.name}: {line.strip()[:90]}")
        self.assertEqual([], said, "these list data files without the one helper")


class WhatAListingLeavesOutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.day = temp_root() / "archive" / "market" / "account" / "2026-09-20"

    def test_a_folder_holding_a_copying_file_loads_without_it(self) -> None:
        good = a_snapshot(self.day / "050000-aaaaaaaa.jsonl.gz", [{"kind": "wallet", "value": []}])
        # The copy's landing name: the real one from 20 September.
        a_snapshot(self.day / f"050558-77ea0413.jsonl.gz.a22f094b{COPYING}",
                   [{"kind": "wallet", "value": []}])
        self.assertEqual([good], shared.whole_files(self.day))
        found, _ = newest_whole(self.day.parent)
        self.assertEqual(good, found, "the newest whole snapshot is the finished one")

    def test_the_recorders_own_temporary_names_are_still_left_out(self) -> None:
        good = a_snapshot(self.day / "050000-aaaaaaaa.jsonl.gz", [{"kind": "wallet", "value": []}])
        a_snapshot(self.day / "050600-bbbbbbbb.jsonl.gz.part", [{"kind": "wallet", "value": []}])
        a_snapshot(self.day / "050700-cccccccc.jsonl.gz.tmp", [{"kind": "wallet", "value": []}])
        self.assertEqual([good], shared.whole_files(self.day))

    def test_a_folder_that_is_not_there_is_no_files(self) -> None:
        self.assertEqual([], shared.whole_files(self.day / "nothing here"))


class AFileThatVanishesTests(unittest.TestCase):
    def test_a_snapshot_that_went_is_empty_rather_than_a_fault(self) -> None:
        day = temp_root() / "archive" / "market" / "account" / "2026-09-20"
        path = a_snapshot(day / "050000-aaaaaaaa.jsonl.gz", [{"kind": "wallet", "value": []}])
        listed = shared.whole_files(day)
        self.assertEqual([path], listed)
        path.unlink()                                   # the copy renamed it away
        header, rows, trailer = iter_snapshot(path)
        self.assertEqual({}, header)
        self.assertEqual([], list(rows))
        self.assertTrue(trailer["gone"])
        self.assertFalse(trailer["complete"])

    def test_the_account_loader_reads_a_folder_a_file_left(self) -> None:
        from compass.account import AccountState

        root = temp_root() / "archive"
        day = root / "market" / "account" / "2026-09-20"
        a_snapshot(day / "050000-aaaaaaaa.jsonl.gz",
                   [{"kind": "area", "area": "wallet", "observed": True},
                    {"kind": "wallet", "value": [{"id": 1, "value": 999}]}])
        gone = a_snapshot(day / "050558-bbbbbbbb.jsonl.gz",
                          [{"kind": "area", "area": "wallet", "observed": True},
                           {"kind": "wallet", "value": [{"id": 1, "value": 1000}]}])
        listed = shared.whole_files(day)
        self.assertEqual(2, len(listed))
        gone.unlink()
        state = AccountState.load(root)                 # no fault
        self.assertTrue(state.loaded)
        self.assertEqual(999, state.wallet.get(1), "it fell back to the one still there")


class WhatTheWindowSaysTests(unittest.TestCase):
    def test_it_says_how_many_files_it_is_fetching(self) -> None:
        self.assertEqual("fetching 165 file(s) from the NAS",
                         catching_up_words({"catching_up": {"total": 165, "done": 0}}))

    def test_it_counts_down_as_they_land(self) -> None:
        said = catching_up_words({"catching_up": {"total": 165, "done": 40}})
        self.assertEqual("fetching 125 more file(s) from the NAS (40 of 165 done)", said)

    def test_a_copy_that_is_not_fetching_says_nothing(self) -> None:
        self.assertEqual("", catching_up_words({}))
        self.assertEqual("", catching_up_words({"catching_up": {"total": 0}}))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
