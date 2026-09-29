"""His characters record, by THE CHARACTERS RULE (block 34, section 1; his word of 29 Sep 11:01).

A character's runs page finds the game's own spelling of a name asked in its address in his characters
record.  Block DR2 made that read fast by a rule of its own ("stop once names stop being new") inside a
window of four day folders; the check of DR2 measured that the rule kept a deleted character, and he
ruled: the names come from the account's latest characters record, every name in it, never a number of
names or a count of days.  Every read of his characters carries its own row with the whole list -
``{"kind": "area", "area": "characters", "observed": true, "names": [...], "count": N}`` - even when one
of its character rows is missing, so one read is the record.  The reads between them carry none.
"""

from __future__ import annotations

import gzip
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from compass.karma import sources
from compass.karma.study import Study

from tests.compass_support import temp_root

NAMES = ["Roba Vieja", "Don Rámón", "Supply Side Jesùs", "Spirit Shard Hoe"]


def a_read(folder: Path, name: str, names: list[str] | None, *, rows: list[str] | None = None,
           observed: bool = True) -> Path:
    """One account read: its character rows and, when ``names`` is given, its own characters row."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{"kind": "wallet", "character": None}]
    lines += [{"kind": "character", "name": n, "level": 80} for n in (rows if rows is not None else names or [])]
    if names is not None:
        lines.append({"kind": "area", "area": "characters", "observed": observed, "names": names, "count": len(names)})
    path = folder / f"{name}-x.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as out:
        out.write("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines))
    return path


def an_account(root: Path) -> Path:
    """Four days of reads: a read of his characters every other file, a read between with none."""
    account = root / "account"
    for d in range(26, 30):
        for f in range(10):
            a_read(account / f"2026-09-{d}", f"{f:06d}", NAMES if f % 2 else None)
    return account


class TheLatestReadIsTheRecord(unittest.TestCase):
    def test_every_name_of_the_latest_read_that_carries_the_row_and_nothing_else(self) -> None:
        account = an_account(temp_root())
        self.assertEqual(NAMES, sources.character_names(account))
        # A character made: the latest read lists it - exactly that list.
        a_read(account / "2026-09-29", "000011", NAMES + ["Made New Character"])
        self.assertEqual(NAMES + ["Made New Character"], sources.character_names(account))
        # A character deleted: the latest read no longer lists it - it is gone, whatever older reads say.
        a_read(account / "2026-09-29", "000012", [n for n in NAMES if n != "Spirit Shard Hoe"])
        self.assertEqual(["Roba Vieja", "Don Rámón", "Supply Side Jesùs"], sources.character_names(account))

    def test_the_row_is_the_list_even_when_a_character_row_is_missing(self) -> None:
        account = temp_root() / "account"
        a_read(account / "2026-09-28", "120128", NAMES, rows=NAMES[1:])     # 28 Sep 12:01:28: a row short
        self.assertEqual(NAMES, sources.character_names(account))

    def test_reads_that_carry_no_row_are_walked_past_and_only_until_the_first_that_does(self) -> None:
        account = an_account(temp_root())
        a_read(account / "2026-09-29", "000020", None)                  # a read between: no row
        a_read(account / "2026-09-29", "000021", NAMES, observed=False)  # characters not read this time
        opened: list[str] = []
        real = gzip.open

        def counting(path, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            opened.append(Path(path).name)
            return real(path, *a, **kw)

        with mock.patch.object(sources.gzip, "open", side_effect=counting):
            self.assertEqual(NAMES, sources.character_names(account))
        self.assertEqual(["000021-x.jsonl.gz", "000020-x.jsonl.gz", "000009-x.jsonl.gz"], opened)

    def test_no_count_of_days_a_latest_read_weeks_old_still_gives_every_name(self) -> None:
        account = temp_root() / "account"
        a_read(account / "2026-09-01", "000001", NAMES)
        for d in range(20, 30):                                       # ten newer days, none of them his characters
            a_read(account / f"2026-09-{d}", "000001", None)
        self.assertEqual(NAMES, sources.character_names(account))
        self.assertEqual([], sources.character_names(temp_root() / "no-account-here"))


class TheStudyAsksAgainWhenALaterReadLands(unittest.TestCase):
    def test_a_character_deleted_is_gone_at_the_next_ask_without_a_restart(self) -> None:
        root = temp_root()
        account = an_account(root)
        study = Study(sources.Positions(root / "state"), sources.Karma(None), sources.Drops([], None),
                      sources.Reference(None), account_dir=account)
        self.assertEqual("Spirit Shard Hoe", study.record_name("spirit shard hoe"))
        self.assertEqual("Don Rámón", study.record_name("Don Ramon"))
        a_read(account / "2026-09-29", "000030", [n for n in NAMES if n != "Spirit Shard Hoe"])
        self.assertIsNone(study.record_name("spirit shard hoe"), "deleted: gone at the next ask")
        self.assertEqual("Roba Vieja", study.record_name("roba vieja"))

    def test_the_names_are_read_once_while_no_later_read_lands(self) -> None:
        root = temp_root()
        account = an_account(root)
        study = Study(sources.Positions(root / "state"), sources.Karma(None), sources.Drops([], None),
                      sources.Reference(None), account_dir=account)
        with mock.patch.object(sources, "_characters_row", wraps=sources._characters_row) as read:
            study.record_name("Roba Vieja")
            study.record_name("Don Ramon")
            self.assertEqual(1, read.call_count, "the latest read carries the row: one file read, once")


class TheCodeHasNoCountOverTheCharacters(unittest.TestCase):
    def test_no_day_count_no_name_count_and_no_stop_rule_in_the_characters_code(self) -> None:
        import inspect

        code = inspect.getsource(sources.character_names) + inspect.getsource(sources._account_reads) \
            + inspect.getsource(sources._characters_row) + inspect.getsource(Study.characters) \
            + inspect.getsource(Study.record_name)
        for word in ("days_back", "30", "stopped being new", "[:"):
            self.assertNotIn(word, code)
        self.assertTrue(os.path.basename(inspect.getsourcefile(sources)).endswith("sources.py"))


if __name__ == "__main__":
    unittest.main()
