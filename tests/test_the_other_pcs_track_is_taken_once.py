"""The other PC's track is taken once, line by line (block 34, section 11a; the check of 687be43, Finding 7).

The recorder took each NAS day file of the playing PC's track by its size alone when its copy here was not the
size merged.json said: a place with no first line, no last line and no identity.  A day file rewritten twice
took 9 duplicate or broken rows on the check's scratch copy, a rewrite of the same size was never looked at,
and with the copy gone only the tail was taken.  Now merged.json keeps, per file, the identity it was taken at
(its size, its time, its first line, its last line), a file whose size, time or identity moved is looked at,
and any change but a plain growth reads the file whole and takes only the lines this PC does not hold.
"""

from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from compass.maps.own import TRACK_DIRNAME, own_folder
from compass.peers import PeerMerge
from compass.publish import PEERS_DIRNAME

from tests.compass_support import temp_root

MACHINE, DAY = "CHINO-DESKTOP", "2026-09-28.jsonl"


def a_position(n: int) -> bytes:
    """One line of the playing PC's track, as it writes them: no id of its own - the line names itself."""
    return json.dumps({"at": f"2026-09-28T20:{n // 60:02d}:{n % 60:02d}+00:00", "map_id": 1206,
                       "x": round(100.0 + n * 1.5, 1), "y": 200.0, "character": "Remamis"}).encode("utf-8")


def put(path: Path, lines: list[bytes]) -> None:
    """Written anew and put in its place, as a fill writes a day file: another file, a newer time."""
    spare = path.with_name(path.name + ".part")
    spare.write_bytes(b"".join(line + b"\n" for line in lines))
    os.replace(spare, path)
    later = time.time() + 2
    os.utime(path, (later, later))


class TheSequenceOfTheCheck(unittest.TestCase):
    def setUp(self) -> None:
        root = temp_root()
        self.merge = PeerMerge.__new__(PeerMerge)
        self.merge.root, self.merge.state, self.merge.merged = root / "mirror", root / "state", {}
        self.merge.log = mock.MagicMock()
        self.nas = self.merge.root / PEERS_DIRNAME / MACHINE / TRACK_DIRNAME / DAY
        self.nas.parent.mkdir(parents=True)
        self.mine = own_folder(self.merge.state, MACHINE) / DAY

    def take(self) -> int:
        return self.merge._take_the_track(MACHINE)

    def held_here(self) -> list[bytes]:
        return [line for line in self.mine.read_bytes().split(b"\n") if line.strip()]

    def test_a_fill_a_second_fill_the_copy_gone_and_a_larger_rewrite(self) -> None:
        lines = [a_position(n) for n in range(0, 300, 10)]                      # 30 positions
        put(self.nas, lines)
        self.assertEqual(30, self.take())
        self.assertEqual(0, self.take(), "nothing moved: nothing looked at")
        lines = sorted(lines + [a_position(n) for n in range(5, 100, 10)])      # the map fill: 10 in the middle
        put(self.nas, lines)
        self.assertEqual(10, self.take())
        lines = sorted(lines + [a_position(n) for n in range(103, 150, 10)])    # a second fill of the same day
        put(self.nas, lines)
        self.assertEqual(5, self.take())
        self.mine.unlink()                                                      # the copy gone
        self.assertEqual(len(lines), self.take(), "the whole file, once")
        lines = sorted(lines + [a_position(n) for n in (201, 211, 221, 231)]) + [a_position(400), a_position(401)]
        put(self.nas, lines)                                                    # rewritten larger
        self.assertEqual(6, self.take())
        here = self.held_here()
        self.assertEqual(len(here), len(set(here)), "0 duplicates")
        self.assertEqual(sorted(lines), sorted(here), "every line of the NAS file, taken once")
        for line in here:
            json.loads(line)                                                    # 0 broken
        self.assertEqual(self.nas.stat().st_size, self.merge.merged["machines"][MACHINE]["track"][DAY])

    def test_a_rewrite_of_the_same_size_is_looked_at(self) -> None:
        lines = [a_position(n) for n in range(20)]
        put(self.nas, lines)
        self.assertEqual(20, self.take())
        changed = list(lines)
        changed[7] = changed[7].replace(b'"map_id": 1206', b'"map_id": 1207')    # the same length
        put(self.nas, changed)
        self.assertEqual(self.nas.stat().st_size, sum(len(line) + 1 for line in lines), "the same size")
        self.assertEqual(1, self.take(), "the changed line is a line not held here")
        self.assertIn(changed[7], self.held_here())

    def test_a_plain_growth_reads_on_from_where_taking_stood(self) -> None:
        lines = [a_position(n) for n in range(20)]
        put(self.nas, lines)
        self.take()
        with mock.patch("compass.peers._keys_held", side_effect=AssertionError("read whole")):
            with self.nas.open("ab") as out:
                out.write(a_position(20) + b"\n" + a_position(21)[:10])          # one line and part of the next
            self.assertEqual(1, self.take())
            with self.nas.open("ab") as out:
                out.write(a_position(21)[10:] + b"\n")
            self.assertEqual(1, self.take())
        self.assertEqual([a_position(n) for n in range(22)], self.held_here())

    def test_the_viewer_still_reads_bytes_and_the_identity_sits_beside_them(self) -> None:
        put(self.nas, [a_position(n) for n in range(5)])
        self.take()
        row = self.merge.merged["machines"][MACHINE]
        self.assertIsInstance(row["track"][DAY], int, "the viewer's tidy reads the bytes taken")
        held = row["track_held"][DAY]
        self.assertEqual({"size", "mtime", "where", "head", "last", "ident", "here"}, set(held))
        self.assertEqual(a_position(0).decode("utf-8") + "\n", held["head"])
        self.assertEqual(a_position(4).decode("utf-8") + "\n", held["last"])


if __name__ == "__main__":
    unittest.main()
