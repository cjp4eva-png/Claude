"""A character's runs page opens at once (block DR2, section 6).

The check of DR1 measured 6.28 s to open a character's runs on a fresh window.  The time was not the
runs (0.02 s on his data) but the name: the page finds the game's own spelling of the name in his
characters record, and that reader - meant to stop "once names stop being new" - stopped only at 30
names.  He has 28 characters, so it read every account snapshot of four days, 682 files and 623,853
lines, 3.95 s of the 3.98 s the page took.  It stops now at the first read holding characters that
names no new one: every read of his characters holds all of them.
"""

from __future__ import annotations

import gzip
import json
import unittest
from pathlib import Path
from unittest import mock

from compass.karma import sources

from tests.compass_support import temp_root

NAMES = ["Roba Vieja", "Don Rámón", "Supply Side Jesùs"]


def an_account(root: Path, *, days: int = 4, files: int = 30) -> Path:
    """Four days of account reads, 30 a day: a read of his characters every other file (all of them
    each time), the reads between holding other kinds only."""
    account = root / "account"
    for d in range(days):
        day = account / f"2026-09-{26 + d:02d}"
        day.mkdir(parents=True)
        for f in range(files):
            rows = [{"kind": "wallet", "character": None}, {"kind": "character_story", "character": NAMES[0]}]
            if f % 2:
                rows += [{"kind": "character", "name": name, "level": 80} for name in NAMES]
            with gzip.open(day / f"{f:06d}-x.jsonl.gz", "wt", encoding="utf-8") as out:
                out.write("".join(json.dumps(row) + "\n" for row in rows))
    return account


class TheNamesAreReadOnce(unittest.TestCase):
    def test_it_stops_at_the_first_read_that_names_no_new_character(self) -> None:
        account = an_account(temp_root())
        opened: list[str] = []
        real = gzip.open

        def counting(path, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            opened.append(Path(path).name)
            return real(path, *a, **kw)

        with mock.patch.object(sources.gzip, "open", side_effect=counting):
            found = sources.character_names(account)
        self.assertEqual(sorted(NAMES), sorted(found))
        self.assertEqual(["000029-x.jsonl.gz", "000028-x.jsonl.gz", "000027-x.jsonl.gz"], opened,
                         "the newest read of his characters, one without them, and the next one naming no new name")

    def test_a_name_only_an_older_read_holds_is_found_while_names_are_still_new(self) -> None:
        root = temp_root()
        account = root / "account"
        day = account / "2026-09-29"
        day.mkdir(parents=True)
        for f, names in enumerate((["Babyrasta"], NAMES + ["Babyrasta"], NAMES)):   # the newest last
            with gzip.open(day / f"{f:06d}-x.jsonl.gz", "wt", encoding="utf-8") as out:
                out.write("".join(json.dumps({"kind": "character", "name": n}) + "\n" for n in names))
        self.assertEqual(sorted(NAMES + ["Babyrasta"]), sorted(sources.character_names(account)))


if __name__ == "__main__":
    unittest.main()
