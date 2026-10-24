"""The karma record travels home (block DR1, section 1).

The karma add-on writes ``<Documents>\\Guild Wars 2\\addons\\karma\\<local date>.jsonl`` on the PC he
plays on.  The window there appends its whole new lines to ``peers/<MACHINE>/karma/<day>.jsonl`` on
the NAS - the track's road: the same pass, the same prefix rule, today and yesterday; the recorder's
merge takes them into the master record "karma", ``state/karma/<day>.jsonl``, every line as the
add-on wrote it with the PC and the time it was taken; the mirror carries the master to every PC.
No game runs here: the add-on's lines are written by hand into a scratch folder, and the two PCs
are block 3's scratch pair.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from gw2api.settings import KarmaSettings

from compass import health, peers
from compass.karma import record
from compass.local_copy import PARTS_BY_NAME
from compass.published_parts import KARMA_PUBLISHED, recorder_parts

from tests.test_the_two_pcs_merge import TwoPCs, clock
from tests.test_the_viewer import Heard

MACHINE = "CHINO-DESKTOP"

#: Lines as the add-on writes them (its README's kinds): an accented name, a kill, and one line
#: that is not JSON at all - kept and counted, never guessed at.
LINES = [
    b'{"t":"2026-09-17T14:31:00.100Z","ev_time":null,"kind":"start","version":"0.1.0","pc":"CHINO-DESKTOP"}',
    b'{"t":"2026-09-17T14:31:01.200Z","ev_time":null,"kind":"self","character":"Supply Side Jes\xc3\xb9s"}',
    b'{"t":"2026-09-17T14:31:05.300Z","ev_time":1921596316,"kind":"creature","species":5175,"name":"Mark II Golem"}',
    b'{"t":"2026-09-17T14:31:09.400Z","ev_time":1921596399,"kind":"tagged","character":"Supply Side Jes\xc3\xb9s",'
    b'"species":5175,"name":"Mark II Golem","killing_blow":true,"ended":"died"}',
    b"this line is not JSON",
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TheKarmaRoad(TwoPCs):
    def setUp(self) -> None:
        super().setUp()
        self.addon = self.viewer_root / "Documents" / "Guild Wars 2" / "addons" / "karma"
        self.addon.mkdir(parents=True)
        self.settings = dataclasses.replace(self.settings, karma=KarmaSettings(addon_directory=str(self.addon)))

    def write(self, day: str, lines: list[bytes], *, end: bytes = b"\n") -> Path:
        path = self.addon / f"{day}.jsonl"
        with path.open("ab") as out:
            out.write(b"\n".join(lines) + end)
        return path

    def nas_copy(self, day: str) -> Path:
        return self.mirror / "peers" / MACHINE / "karma" / f"{day}.jsonl"

    def master(self, day: str) -> Path:
        return record.master_path(self.a_state, day)

    def master_rows(self, day: str) -> list[dict]:
        return list(record.read_master(self.master(day)))

    def test_the_nas_copy_is_the_add_on_file_byte_for_byte_and_the_master_holds_every_line_marked(self) -> None:
        source = self.write("2026-09-17", LINES)
        said = self.refresh_b(minutes=2)
        self.assertEqual(len(LINES), said["karma"], "every whole line sent")
        self.assertEqual(sha(source.read_bytes()), sha(self.nas_copy("2026-09-17").read_bytes()))
        took = self.merge_on_a(minutes=2)
        self.assertEqual({MACHINE: len(LINES)}, took["karma"])
        rows = self.master_rows("2026-09-17")
        self.assertEqual(len(LINES), len(rows))
        for row in rows:
            self.assertEqual(set(record.ADDON_FIELDS), set(row))
            self.assertEqual("addon", row["kind"])
            self.assertEqual(MACHINE, row["machine"])
            self.assertEqual(clock(2)().isoformat(), row["taken_at"])
        # Every line verbatim: the add-on's own bytes come back exactly, the accent and the
        # line that is not JSON included.
        self.assertEqual(source.read_bytes(), b"".join(record.raw_of(row) + b"\n" for row in rows))
        self.assertEqual("Supply Side Jesùs", json.loads(record.raw_of(rows[1]))["character"])
        merged = peers.read_merged(self.producer)["machines"][MACHINE]
        self.assertEqual({"2026-09-17.jsonl": source.stat().st_size}, merged["karma"])

    def test_a_line_appended_is_taken_once_and_nothing_twice(self) -> None:
        self.write("2026-09-17", LINES[:3])
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=2)
        self.write("2026-09-17", LINES[3:4])
        self.refresh_b(minutes=3)
        took = self.merge_on_a(minutes=3)
        self.assertEqual({MACHINE: 1}, took["karma"])
        self.assertEqual(4, len(self.master_rows("2026-09-17")))
        # Nothing new: nothing taken, however often the merge looks - a fresh merge job too,
        # which reads where taking stands off the master itself.
        self.refresh_b(minutes=4)
        self.assertNotIn("karma", self.merge_on_a(minutes=4))
        with self.as_a():
            fresh = peers.PeerMerge(self.producer, log=Heard(), now=clock(5))
            fresh.merged = {}                      # merged.json lost: the master still says where
            self.assertNotIn("karma", fresh.look())
        self.assertEqual(4, len(self.master_rows("2026-09-17")))
        self.assertEqual(1, record.measure(self.a_state)["no line taken twice"])

    def test_a_line_cut_on_the_nas_is_finished_by_the_next_pass(self) -> None:
        self.write("2026-09-17", LINES)
        self.refresh_b(minutes=2)
        nas_copy = self.nas_copy("2026-09-17")
        whole = nas_copy.read_bytes()
        nas_copy.write_bytes(whole[:-10])          # a pass cut part-way through the last line
        self.merge_on_a(minutes=2)
        self.assertEqual(len(LINES) - 1, len(self.master_rows("2026-09-17")), "the cut line is not taken")
        self.refresh_b(minutes=3)
        self.assertEqual(whole, nas_copy.read_bytes(), "the next pass finishes it")
        self.merge_on_a(minutes=3)
        self.assertEqual(len(LINES), len(self.master_rows("2026-09-17")))

    def test_a_line_still_being_written_waits_until_it_is_whole(self) -> None:
        self.write("2026-09-17", LINES[:2])
        with (self.addon / "2026-09-17.jsonl").open("ab") as out:
            out.write(LINES[2][:20])               # the add-on is part-way through a line
        self.assertEqual(2, self.refresh_b(minutes=2)["karma"])
        with (self.addon / "2026-09-17.jsonl").open("ab") as out:
            out.write(LINES[2][20:] + b"\n")
        self.assertEqual(1, self.refresh_b(minutes=3)["karma"])
        self.merge_on_a(minutes=3)
        self.assertEqual([LINES[0], LINES[1], LINES[2]],
                         [record.raw_of(row) for row in self.master_rows("2026-09-17")])

    def test_an_older_day_is_sent_once_and_the_newest_two_every_pass(self) -> None:
        # The add-on wrote days before this Compass ran (the install): each is sent once.
        self.write("2026-09-15", LINES[:1])
        self.write("2026-09-16", LINES[:2])
        self.write("2026-09-17", LINES[:3])
        self.assertEqual(6, self.refresh_b(minutes=2)["karma"])
        for day in ("2026-09-15", "2026-09-16", "2026-09-17"):
            self.assertEqual((self.addon / f"{day}.jsonl").read_bytes(), self.nas_copy(day).read_bytes(), day)
        took = self.merge_on_a(minutes=2)
        self.assertEqual({MACHINE: 6}, took["karma"])
        # The oldest day is written down as sent whole and not sent again; the two newest
        # are followed on every pass.
        from compass.local_copy import read_record

        self.assertEqual({"2026-09-15.jsonl": (self.addon / "2026-09-15.jsonl").stat().st_size},
                         read_record(self.settings)["karma_sent_whole"])
        self.nas_copy("2026-09-15").write_bytes(b"")   # were it followed, it would be sent again
        self.assertEqual(0, self.refresh_b(minutes=3)["karma"])
        self.assertEqual(b"", self.nas_copy("2026-09-15").read_bytes())
        self.write("2026-09-17", LINES[3:4])
        self.assertEqual(1, self.refresh_b(minutes=4)["karma"], "the newest day is followed")
        self.write("2026-09-15", LINES[1:2])       # never happens to a past day; if it did...
        self.assertEqual(2, self.refresh_b(minutes=5)["karma"], "...a day that grew is sent again, whole")

    def test_a_day_taken_whole_leaves_the_nas_a_week_after_its_day_and_stays_in_the_master(self) -> None:
        self.write("2026-09-09", LINES[:2])
        self.write("2026-09-17", LINES[:1])
        self.refresh_b(minutes=2)
        self.assertTrue(self.nas_copy("2026-09-09").exists(), "sent once at the install")
        self.merge_on_a(minutes=2)
        self.publish_owner()                       # merged.json, published: the 9th taken whole
        self.refresh_b(minutes=3)
        self.assertFalse(self.nas_copy("2026-09-09").exists(), "older than a week, taken whole: gone")
        self.assertTrue(self.nas_copy("2026-09-17").exists())
        self.assertEqual(2, len(self.master_rows("2026-09-09")))
        self.refresh_b(minutes=4)
        self.assertFalse(self.nas_copy("2026-09-09").exists(), "and never sent again")

    def test_a_nas_file_written_again_takes_nothing_twice(self) -> None:
        self.write("2026-09-17", LINES[:3])
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=2)
        # The NAS copy written anew: its first line gone, the lines taken after it still
        # there, and one line more.  Only that one is taken.
        nas_copy = self.nas_copy("2026-09-17")
        nas_copy.write_bytes(b"\n".join(LINES[1:4]) + b"\n")
        heard = Heard()
        took = self.merge_on_a(minutes=3, log=heard)
        self.assertEqual({MACHINE: 1}, took.get("karma"))
        self.assertEqual([record.raw_of(row) for row in self.master_rows("2026-09-17")], LINES[:4])
        self.assertTrue(any("was written again" in line for line in heard.lines), heard.lines)

    def test_a_folder_that_is_not_there_is_said_once_and_nothing_breaks(self) -> None:
        self.settings = dataclasses.replace(
            self.settings, karma=KarmaSettings(addon_directory=str(self.viewer_root / "no-such-folder")))
        heard = Heard()
        from compass.local_copy import LocalCopy

        with self.as_b():
            copy = LocalCopy(self.settings, log=heard, now=clock(2))
            self.assertEqual(0, copy.refresh()["karma"])
            copy.refresh()
            copy.refresh()
        said = [line for line in heard.lines if "karma add-on's folder" in line]
        self.assertEqual([record.NOT_FOUND.format(where=str(self.viewer_root / "no-such-folder"))], said)
        self.assertFalse((self.mirror / "peers" / MACHINE / "karma").exists())

    def test_the_master_is_published_and_copied_as_day_files_only(self) -> None:
        self.write("2026-09-17", LINES)
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=2)
        self.assertTrue(record.lock_of(self.a_state).with_name("karma.lock").exists(),
                        "the master's lock sits beside its folder")
        (record.master_folder(self.a_state) / "notes.txt").write_text("not a day", encoding="utf-8")
        part = {p.name: p for p in recorder_parts(self.producer)}["karma"]
        self.assertEqual([f"{KARMA_PUBLISHED}/2026-09-17.jsonl"], [rel for _, rel in part.files()])
        self.assertFalse(part.yields)
        self.assertIn(f"{KARMA_PUBLISHED}/", part.prune)
        self.assertEqual(("state/karma",), PARTS_BY_NAME["karma"].folders)

    def test_check_counts_the_record_and_its_two_truths(self) -> None:
        self.assertEqual({"lines": 0, "add-on lines": 0, "days": 0, "every line whole": 1,
                          "no line taken twice": 1, "day files judged against their copy on the NAS": 0,
                          "day files judged by the master alone": 0}, record.measure(self.a_state))
        self.write("2026-09-17", LINES)
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=2)
        said = record.measure(self.a_state)
        self.assertEqual((5, 5, 1, 1, 1), (said["lines"], said["add-on lines"], said["days"],
                                           said["every line whole"], said["no line taken twice"]))
        master = self.master("2026-09-17")
        first = next(record.read_master(master))
        with master.open("ab") as out:              # a line taken twice: a second pass, its own taken_at (block 59)
            out.write(record.marked(record.raw_of(first), first["machine"], "2026-09-17T23:59:59.000001+00:00"))
        self.assertEqual(0, record.measure(self.a_state)["no line taken twice"])
        with master.open("ab") as out:
            out.write(b'{"kind": "addon", "machine": "CHINO-DESKTOP"}\n')
        self.assertEqual(0, record.measure(self.a_state)["every line whole"])

    def test_the_peers_row_counts_the_karma_days_with_the_others(self) -> None:
        self.write("2026-09-16", LINES[:1])
        self.write("2026-09-17", LINES)
        self.refresh_b(minutes=2)
        health._PEER_FILES_SAID.clear()
        said = health.peer_files_words(self.producer, MACHINE)
        self.assertIn("2 days of the karma add-on's lines", said)
        self.assertTrue(said.startswith("its files on the NAS: "), said)


class TheAddOnsFolder(unittest.TestCase):
    def test_the_settings_key_first(self) -> None:
        settings = mock.Mock()
        settings.karma = KarmaSettings(addon_directory=r"D:\elsewhere\karma")
        self.assertEqual((Path(r"D:\elsewhere\karma"), r"D:\elsewhere\karma"), record.addon_folder(settings))

    def test_while_the_tests_run_his_documents_are_never_looked_in(self) -> None:
        settings = mock.Mock()
        settings.karma = KarmaSettings()
        self.assertTrue(os.environ.get("COMPASS_PATHS_ONLY_UNDER"))
        with mock.patch.object(record, "documents_folder", side_effect=AssertionError("looked")):
            self.assertEqual((None, ""), record.addon_folder(settings))

    def test_found_under_documents_the_way_the_add_on_finds_it(self) -> None:
        settings = mock.Mock()
        settings.karma = KarmaSettings()
        with mock.patch.dict(os.environ, {"COMPASS_PATHS_ONLY_UNDER": ""}), \
                mock.patch.object(record, "documents_folder", return_value=Path(r"C:\Users\Someone\Documents")):
            found, where = record.addon_folder(settings)
        self.assertEqual(Path(r"C:\Users\Someone\Documents\Guild Wars 2\addons\karma"), found)
        self.assertEqual(str(found), where)


class AMasterLine(unittest.TestCase):
    def test_every_byte_comes_back(self) -> None:
        for raw in LINES + [b"\xff\xfe not UTF-8 at all", b'{"name":"\xc3\x91engo"}\r']:
            with self.subTest(raw=raw):
                line = record.marked(raw, "chino-desktop", "2026-09-17T14:32:00+00:00")
                self.assertTrue(line.endswith(b"\n"))
                row = json.loads(line)
                self.assertEqual("CHINO-DESKTOP", row["machine"])
                self.assertEqual(raw, record.raw_of(row))


if __name__ == "__main__":
    unittest.main()
