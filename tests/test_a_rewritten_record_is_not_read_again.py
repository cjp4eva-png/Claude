"""Block 31, section 4: a record rewritten under a window is not read again as new (THE list
item 168).

27 September, 15:04:03: the map fill wrote DEDICATED-PC's drop record anew, 95,948 bytes
larger, while his window followed it.  The follower took a smaller file for a new one but
read a larger one on from where it had stopped, so the rewritten file's last 96 KB were
read as new: 430 rows of the evening before on today's Drops tab and 525 lines in the
alert log again.  The same size-only rule lived in four more places; one rule now
(compass/follow.py) for every follower of a growing file:

- a replaced file is noticed by what it is (its identity, its first line, the last line
  read still where it was read), never by its size alone;
- none of its old lines is taken as new: the last line read is found in it by what names
  it (a record line's id), and only the lines after it are new;
- a line truly appended is read at once.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import follow
from tests.compass_support import make_settings, temp_root


def scratch(test: unittest.TestCase) -> Path:
    root = temp_root()
    test.addCleanup(shutil.rmtree, root, True)
    return root


def record_line(n: int, **more) -> bytes:  # noqa: ANN003
    row = {"id": f"line-{n:05d}", "kind": "drop", "key": f"k{n}", "at": f"2026-09-26T23:{n % 60:02d}:00+00:00",
           "items": [[19721, 1]], **more}
    return json.dumps(row).encode() + b"\n"


def write(path: Path, lines: list[bytes]) -> None:
    path.write_bytes(b"".join(lines))


def rewrite_as_the_fill_does(path: Path, lines: list[bytes]) -> None:
    """Every line written again with its map filled in, into a new file put in the old one's
    place: the same ids, the file larger, another file on the disk."""
    fresh = path.with_name(path.name + ".filling")
    fresh.write_bytes(b"".join(json.dumps({**json.loads(line), "map_id": 1206, "map_name": "Mistlock Sanctuary",
                                           "where_from": "the reading before, 2 s"}).encode() + b"\n"
                               for line in lines))
    os.replace(fresh, path)


class TheRuleTests(unittest.TestCase):
    def test_a_line_appended_is_read_and_a_half_line_waits(self) -> None:
        path = scratch(self) / "record.jsonl"
        write(path, [record_line(n) for n in range(3)])
        follower = follow.Follower(path)
        self.assertEqual([], follower.read().lines)
        with path.open("ab") as out:
            out.write(record_line(3) + record_line(4)[:20])
        taken = follower.read()
        self.assertEqual([record_line(3).rstrip(b"\n")], taken.lines)
        self.assertFalse(taken.replaced)
        with path.open("ab") as out:
            out.write(record_line(4)[20:])
        self.assertEqual([record_line(4).rstrip(b"\n")], follower.read().lines)

    def test_a_record_rewritten_larger_gives_none_of_its_old_lines(self) -> None:
        path = scratch(self) / "record.jsonl"
        lines = [record_line(n) for n in range(500)]
        write(path, lines)
        follower = follow.Follower(path)
        before = path.stat().st_size
        rewrite_as_the_fill_does(path, lines)
        self.assertGreater(path.stat().st_size, before)
        taken = follower.read()
        self.assertTrue(taken.replaced)
        self.assertTrue(taken.matched)
        self.assertEqual(500, taken.held)
        self.assertEqual([], taken.lines, "the old lines are not new")
        with path.open("ab") as out:
            out.write(record_line(500))
        self.assertEqual([record_line(500).rstrip(b"\n")], follower.read().lines, "a new line is read at once")

    def test_lines_appended_with_the_rewrite_are_the_only_new_ones(self) -> None:
        path = scratch(self) / "record.jsonl"
        lines = [record_line(n) for n in range(50)]
        write(path, lines)
        follower = follow.Follower(path)
        rewrite_as_the_fill_does(path, lines)
        with path.open("ab") as out:
            out.write(record_line(50) + record_line(51))
        taken = follower.read()
        self.assertEqual((True, 50), (taken.replaced, taken.held))
        self.assertEqual([record_line(50).rstrip(b"\n"), record_line(51).rstrip(b"\n")], taken.lines)

    def test_a_file_without_the_last_line_read_gives_nothing_and_says_so(self) -> None:
        path = scratch(self) / "record.jsonl"
        write(path, [record_line(n) for n in range(20)])
        follower = follow.Follower(path)
        write(path, [record_line(n) for n in range(100, 105)])      # smaller, and none of it read before
        taken = follower.read()
        self.assertEqual((True, False, []), (taken.replaced, taken.matched, taken.lines))
        self.assertIn("the last line read is not in it", follow.replaced_words("the drop record", taken))
        with path.open("ab") as out:
            out.write(record_line(105))
        self.assertEqual([record_line(105).rstrip(b"\n")], follower.read().lines)

    def test_the_same_bytes_in_another_file_is_noticed_and_matched(self) -> None:
        path = scratch(self) / "record.jsonl"
        lines = [record_line(n) for n in range(10)]
        write(path, lines)
        follower = follow.Follower(path)
        fresh = path.with_name("fresh")
        write(fresh, lines)
        os.replace(fresh, path)
        taken = follower.read()
        self.assertTrue(taken.replaced, "another file, the same size: noticed by what it is")
        self.assertEqual([], taken.lines)

    def test_a_first_line_changed_in_place_is_a_replaced_file(self) -> None:
        path = scratch(self) / "record.jsonl"
        lines = [record_line(n) for n in range(10)]
        write(path, lines)
        follower = follow.Follower(path)
        with path.open("r+b") as handle:                                # rewritten in place, grown
            handle.write(b"".join([record_line(0, map_id=15)] + lines[1:] + [record_line(10)]))
        taken = follower.read()
        self.assertTrue(taken.replaced)
        self.assertEqual([record_line(10).rstrip(b"\n")], taken.lines)

    def test_a_file_that_held_nothing_gives_everything_when_replaced(self) -> None:
        path = scratch(self) / "record.jsonl"
        path.write_bytes(b"")
        follower = follow.Follower(path)
        fresh = path.with_name("fresh")
        write(fresh, [record_line(1), record_line(2)])
        os.replace(fresh, path)
        self.assertEqual(2, len(follower.read().lines))

    def test_a_line_is_named_by_its_record_id(self) -> None:
        self.assertEqual(b"id:line-00007", follow.line_key(record_line(7)))
        self.assertEqual(b"id:line-00007", follow.line_key(record_line(7, map_id=15)))
        self.assertEqual(b"not json", follow.line_key(b"not json\n"))


class TheDropRecordFollowerTests(unittest.TestCase):
    """The window on DEDICATED-PC following the record the recorder writes."""

    def test_the_fill_under_a_following_window_lands_nothing_old_and_one_new_line_at_once(self) -> None:
        from compass.droprecord import record_path
        from compass.server import AppState

        root = scratch(self)
        settings = make_settings(root)
        path = record_path(settings.storage.state_directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [record_line(n) for n in range(300)]
        write(path, lines)
        state = AppState.__new__(AppState)
        state.settings = settings
        state._stop = threading.Event()
        state._heard_cond = threading.Condition()
        state._heard = {}
        state.log = mock.MagicMock()
        judged: list[str] = []
        # A pass's end is no line (block 34, section 11d): the late lines of the pass are said then.
        state.judge_later = lambda line, **kw: None if kw.get("pass_ends") else judged.append(str(line.get("key")))
        self.addCleanup(state._stop.set)
        state.follow_the_record()
        time.sleep(0.6)
        rewrite_as_the_fill_does(path, lines)                       # 27 September, 15:04:03
        time.sleep(1.0)
        self.assertEqual([], judged, "none of the rewritten record's old lines is judged as heard")
        said = [c.args[1] if len(c.args) > 1 else c.args[0] for c in state.log.info.call_args_list]
        self.assertEqual(1, len(said), said)
        self.assertIn("the drop record was written again: 300 lines already read were matched", said[0])
        started = time.monotonic()
        with path.open("ab") as out:
            out.write(record_line(300))
        while not judged and time.monotonic() - started < 5:
            time.sleep(0.05)
        self.assertEqual(["k300"], judged)
        self.assertLess(time.monotonic() - started, 1.5, "a new line is read at once")

    def test_the_follower_uses_the_shared_rule(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        body = source[source.index("    def follow_the_record(self)"):source.index("    def _drop_where(")]
        self.assertIn("Follower(path)", body)
        self.assertNotIn("if size < where", body)


class ThePositionsTests(unittest.TestCase):
    def test_a_day_file_written_anew_is_summed_again_from_the_whole(self) -> None:
        from compass.mcp.positions import Positions

        folder = scratch(self)
        day = folder / "2026-09-28.jsonl"

        def spot(who: str, map_id: int, at: str) -> bytes:
            return json.dumps({"character": who, "map_id": map_id, "at": at}).encode() + b"\n"

        write(day, [spot("Remamis", 15, "2026-09-28T10:00:00Z"), spot("Remamis", 15, "2026-09-28T10:00:01Z")])
        positions = Positions(folder)
        self.assertEqual({"Remamis": {15: ["2026-09-28T10:00:00Z", "2026-09-28T10:00:01Z"]}}, positions.everywhere())
        with day.open("ab") as out:
            out.write(spot("Remamis", 1206, "2026-09-28T10:00:02Z"))
        self.assertIn(1206, positions.everywhere()["Remamis"])
        # Written anew, larger: the same day with its first map corrected.
        fresh = folder / "fresh"
        write(fresh, [spot("Remamis", 50, "2026-09-28T10:00:00Z"), spot("Remamis", 50, "2026-09-28T10:00:01Z"),
                      spot("Remamis", 1206, "2026-09-28T10:00:02Z"), spot("Remamis", 1206, "2026-09-28T10:00:03Z")])
        os.replace(fresh, day)
        found = positions.everywhere()["Remamis"]
        self.assertEqual({50, 1206}, set(found), "worked out again from the whole file, not added to")
        self.assertEqual(["2026-09-28T10:00:02Z", "2026-09-28T10:00:03Z"], found[1206])


class TheCopiesTests(unittest.TestCase):
    """The byte-for-byte copies of growing files: this PC's track and DRF raw file to the
    NAS, and the other PC's track from the NAS."""

    def keeper(self, root: Path):  # noqa: ANN201
        from compass.local_copy import LocalCopy

        keeper = LocalCopy.__new__(LocalCopy)
        keeper.log = mock.MagicMock()
        # The mirror the copies live under, as a real one knows it (block 43, section 1(c): a folder under the
        # mirror is made where missing, never the mirror folder itself).
        keeper.mirror = root
        return keeper

    def test_a_source_written_anew_larger_is_not_copied_twice(self) -> None:
        root = scratch(self)
        source, target = root / "own" / "2026-09-28.jsonl", root / "nas" / "2026-09-28.jsonl"
        source.parent.mkdir(parents=True)
        lines = [record_line(n) for n in range(40)]
        write(source, lines)
        keeper = self.keeper(root)
        self.assertEqual(40, keeper._append_what_is_new(source, target, "this PC's track"))
        self.assertEqual(0, keeper._append_what_is_new(source, target, "this PC's track"))
        rewrite_as_the_fill_does(source, lines)
        self.assertEqual(0, keeper._append_what_is_new(source, target, "this PC's track"))
        with source.open("ab") as out:
            out.write(record_line(40))
        self.assertEqual(1, keeper._append_what_is_new(source, target, "this PC's track"))
        copied = target.read_bytes().splitlines()
        self.assertEqual(41, len(copied))
        self.assertEqual(41, len({follow.line_key(x) for x in copied}), "no line twice on the NAS")

    def test_a_cut_line_on_the_nas_is_finished_even_when_the_source_was_written_anew(self) -> None:
        root = scratch(self)
        source, target = root / "own" / "d.jsonl", root / "nas" / "d.jsonl"
        source.parent.mkdir(parents=True)
        target.parent.mkdir(parents=True)
        lines = [record_line(n) for n in range(10)]
        write(source, lines)
        write(target, lines[:6] + [lines[6][:15]])                  # a pass cut part-way through line 6
        rewrite_as_the_fill_does(source, lines)
        keeper = self.keeper(root)
        self.assertEqual(4, keeper._append_what_is_new(source, target, "this PC's track"))
        copied = target.read_bytes().splitlines()
        self.assertEqual(10, len(copied))
        readable = []
        for raw in copied:
            try:
                readable.append(json.loads(raw)["id"])
            except ValueError:
                readable.append(None)
        self.assertEqual([f"line-{n:05d}" for n in range(6)], readable[:6])
        self.assertEqual([f"line-{n:05d}" for n in range(7, 10)], readable[7:])

    def test_every_publisher_uses_it(self) -> None:
        # The track, the raw DRF file and - since block DR1, section 1 - the karma add-on's lines.
        source = (Path(__file__).resolve().parent.parent / "compass" / "local_copy.py").read_text(encoding="utf-8")
        self.assertEqual(3, source.count("return self._append_what_is_new(day, target, "))
        self.assertNotIn("source.seek(there)", source)

    def test_the_other_pcs_track_written_anew_on_the_nas_is_not_taken_twice(self) -> None:
        from compass.maps.own import TRACK_DIRNAME, own_folder
        from compass.peers import PeerMerge
        from compass.publish import PEERS_DIRNAME

        root = scratch(self)
        merge = PeerMerge.__new__(PeerMerge)
        merge.root, merge.state, merge.merged, merge.log = root / "mirror", root / "state", {}, mock.MagicMock()
        nas_day = merge.root / PEERS_DIRNAME / "CHINO-DESKTOP" / TRACK_DIRNAME / "2026-09-28.jsonl"
        nas_day.parent.mkdir(parents=True)
        lines = [record_line(n) for n in range(30)]
        write(nas_day, lines)
        self.assertEqual(30, merge._take_the_track("CHINO-DESKTOP"))
        self.assertEqual(0, merge._take_the_track("CHINO-DESKTOP"))
        rewrite_as_the_fill_does(nas_day, lines)
        self.assertEqual(0, merge._take_the_track("CHINO-DESKTOP"))
        with nas_day.open("ab") as out:
            out.write(record_line(30))
        self.assertEqual(1, merge._take_the_track("CHINO-DESKTOP"))
        self.assertEqual(0, merge._take_the_track("CHINO-DESKTOP"))
        kept = (own_folder(merge.state, "CHINO-DESKTOP") / "2026-09-28.jsonl").read_bytes().splitlines()
        self.assertEqual(31, len(kept))
        self.assertEqual(nas_day.stat().st_size,
                         merge.merged["machines"]["CHINO-DESKTOP"]["track"]["2026-09-28.jsonl"])


if __name__ == "__main__":
    unittest.main()
