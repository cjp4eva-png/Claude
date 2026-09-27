"""One kept listing for every caller (block 27, section 5; list item 155; the check of
block 26, Finding 7).

Block 26 gave the archive's newest-file question a kept listing: a folder listed once
with os.scandir and again only when its own write time moved, never a stat per file -
7 kinds in 1.6 ms against 969.5 ms.  Left on the old walk (rglob, a stat per file):
shared.whole_files, and so AccountState's two reads (2,813 account files and 2,149
holdings files, 273 ms on every load - in every plan build, after every holdings read
and on every account reload), the recorder's lane's open orders on every sweep, and the
forge watch's armory counts.  Now whole_files is built on the same listing: the same files
in the same order as the walk it replaces, and a second call lists no folder again until
a file in it is added or removed.
"""

from __future__ import annotations

import os
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import archive, shared
from compass.shared import whole, whole_files
from tests.compass_support import temp_root


def the_old_walk(folder, pattern: str = "*.jsonl*", *, recurse: bool = True) -> list:
    """shared.whole_files as it was until block 27: rglob, a stat per file."""
    root = Path(folder)
    if not root.is_dir():
        return []
    found = root.rglob(pattern) if recurse else root.glob(pattern)
    return sorted(p for p in found if p.is_file() and whole(p))


def a_tree() -> Path:
    """A kind folder as the recorder writes it: day folders, finished files, one still being
    written, one being copied from the NAS, a name that is not a data file, a nested folder."""
    root = temp_root() / "market" / "account"
    for day, names in {"2026-09-25": ["235959-aaaa.jsonl.gz", "120000-bbbb.jsonl.gz", "notes.txt"],
                       "2026-09-26": ["000001-cccc.jsonl.gz", "130000-dddd.jsonl.gz.part", "130500-eeee.jsonl",
                                      "131000-ffff.jsonl.gz.copying"],
                       "2026-09-27": ["010203-gggg.jsonl.gz"]}.items():
        (root / day).mkdir(parents=True)
        for name in names:
            (root / day / name).write_text("{}", encoding="utf-8")
    (root / "2026-09-26" / "deeper").mkdir()
    (root / "2026-09-26" / "deeper" / "090000-hhhh.jsonl.gz").write_text("{}", encoding="utf-8")
    (root / "top-level.jsonl.gz").write_text("{}", encoding="utf-8")
    return root


class Counted:
    """os.scandir, counted by the folder it was asked of."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self._real = os.scandir

    def __call__(self, path=".", *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN204
        self.asked.append(str(path))
        return self._real(path, *a, **kw)


class TheSameFilesInTheSameOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        shared._LISTED.clear()
        shared._WHOLE.clear()

    def test_the_same_list_as_the_old_walk(self) -> None:
        root = a_tree()
        self.assertEqual(the_old_walk(root), whole_files(root))
        self.assertEqual(the_old_walk(root, recurse=False), whole_files(root, recurse=False))
        self.assertEqual(the_old_walk(root, "*.gz"), whole_files(root, "*.gz"))
        self.assertEqual(7, len(whole_files(root)), [p.name for p in whole_files(root)])

    def test_a_folder_that_is_not_there_is_no_files(self) -> None:
        self.assertEqual([], whole_files(temp_root() / "nothing-here"))

    def test_the_archive_s_newest_first_is_the_same_listing(self) -> None:
        root = a_tree()
        self.assertEqual(list(reversed(whole_files(root))), list(archive._newest_first(root)))


class ASecondCallListsNothingAgainTests(unittest.TestCase):
    def setUp(self) -> None:
        shared._LISTED.clear()
        shared._WHOLE.clear()

    def test_no_folder_is_listed_again_until_it_changes(self) -> None:
        root = a_tree()
        counted = Counted()
        with mock.patch.object(os, "scandir", counted):
            first = whole_files(root)
            listed = len(counted.asked)
            self.assertEqual(5, listed, counted.asked)      # the kind folder, three days, one nested
            self.assertEqual(first, whole_files(root))
            self.assertEqual(listed, len(counted.asked), "a second call lists no folder again")
            list(archive._newest_first(root))
            self.assertEqual(listed, len(counted.asked), "nor does the archive's question, on the same listing")
            time.sleep(0.02)
            (root / "2026-09-27" / "020000-iiii.jsonl.gz").write_text("{}", encoding="utf-8")
            again = whole_files(root)
            self.assertEqual([str(root / "2026-09-27")], counted.asked[listed:], "only the folder that changed")
            self.assertIn(root / "2026-09-27" / "020000-iiii.jsonl.gz", again)
            time.sleep(0.02)
            (root / "2026-09-25" / "120000-bbbb.jsonl.gz").unlink()
            self.assertNotIn(root / "2026-09-25" / "120000-bbbb.jsonl.gz", whole_files(root))
            self.assertEqual(the_old_walk(root), whole_files(root))

    def test_a_file_finished_by_its_rename_is_seen(self) -> None:
        root = a_tree()
        whole_files(root)
        time.sleep(0.02)
        part = root / "2026-09-26" / "130000-dddd.jsonl.gz.part"
        part.rename(root / "2026-09-26" / "130000-dddd.jsonl.gz")
        self.assertIn(root / "2026-09-26" / "130000-dddd.jsonl.gz", whole_files(root))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
