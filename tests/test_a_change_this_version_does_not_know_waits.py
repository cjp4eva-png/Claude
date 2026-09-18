"""(block 9, section 1) A change the recorder does not understand waits.

On 18 September at 18:22 two journal lines of the new kind "trails" reached
DEDICATED-PC's recorder, which was still on the morning's code.  It said "a
change from CHINO-DESKTOP names a file this version does not know
(trails/trails.json); skipped" - and moved the machine's cursor past them.  When
the recorder was restarted on the new code the lines were behind the cursor and
were never read again; the owner had to change both trails by hand to send them
a second time.

A version gap between the two PCs must not lose changes.  So a line whose KIND
this version has never heard of leaves the cursor where it is - this turn and
every turn - and the lines behind it wait with it, in order.  A line that is
broken beyond reading is a different thing: broken for ever, skipped, and the
cursor moves on, as it always has.

The same A/B pair block 3 built, with "trails" taken out of A's table of record
files to make A the older Compass.
"""

from __future__ import annotations

import unittest
from unittest import mock

from compass import peers, records
from compass.trails import Stop, Trail, Trails

from tests.test_the_two_pcs_merge import TwoPCs, clock
from tests.test_the_viewer import Heard

SANDSWEPT = 1271
POINTS = [[38000.0, 29000.0], [38200.0, 29100.0], [38500.0, 29050.0]]


class AChangeThisVersionDoesNotKnow(TwoPCs):
    """A is the older Compass: its records.KINDS has no "trails" in it."""

    def an_older_a(self):  # noqa: ANN201
        """A's own table, with the kind it has never heard of taken out."""
        older = {name: described for name, described in records.KINDS.items() if name != "trails"}
        return mock.patch.dict(records.KINDS, older, clear=True)

    def draw_on_b(self, *, minutes: float = 1, name: str = "Ore run") -> Trail:
        with self.as_b(), mock.patch.object(records, "_now", clock(minutes)):
            return Trails(self.b_state).add(
                Trail(map_id=SANDSWEPT, name=name, points=list(POINTS),
                      stops=[Stop(at=1, name="The rich vein", note="up the ramp")]))

    def a_merged(self) -> dict:
        return (peers.read_merged(self.producer).get("machines") or {}).get(self.b_machine) or {}

    # -- the truth -----------------------------------------------------------

    def test_the_cursor_stays_before_the_line_it_cannot_take(self) -> None:
        self.draw_on_b(minutes=1)
        self.refresh_b(minutes=1)
        before = int(self.a_merged().get("seq") or 0)

        heard = Heard()
        with self.an_older_a():
            first = self.merge_on_a(minutes=2, log=heard)
            second = self.merge_on_a(minutes=3, log=Heard())

        self.assertEqual(0, first["applied"])
        self.assertEqual(1, first["waiting"])
        self.assertEqual(1, second["waiting"], "and it waits on the next turn too")
        row = self.a_merged()
        self.assertEqual(before, int(row.get("seq") or 0),
                         "the cursor is still before the line it could not take")
        self.assertFalse(records.KINDS["trails"].path(self.a_state).exists(),
                         "and nothing of the unknown kind was written")

    def test_the_log_says_it_once_and_then_once_an_hour(self) -> None:
        self.draw_on_b(minutes=1)
        self.refresh_b(minutes=1)
        heard = Heard()
        with self.an_older_a():
            self.merge_on_a(minutes=2, log=heard)
            said = [line for line in heard.lines if "waits for a version of Compass" in line]
            self.assertEqual(1, len(said), heard.lines)
            self.assertEqual("1 change from CHINO-DESKTOP waits for a version of Compass that "
                             "knows trails/trails.json (since 10:32)", said[0])

            # Every minute for the next hour: not a word more.
            quiet = Heard()
            for minute in range(3, 30):
                self.merge_on_a(minutes=minute, log=quiet)
            self.assertEqual([], [line for line in quiet.lines
                                  if "waits for a version of Compass" in line])

            # An hour later it says it again, with the time it was FIRST met.
            again = Heard()
            self.merge_on_a(minutes=63, log=again)
            said = [line for line in again.lines if "waits for a version of Compass" in line]
            self.assertEqual(1, len(said), again.lines)
            self.assertIn("(since 10:32)", said[0], "the time it was first met, not the time now")

    def test_what_merged_json_says_is_waiting(self) -> None:
        self.draw_on_b(minutes=1)
        self.refresh_b(minutes=1)
        with self.an_older_a():
            self.merge_on_a(minutes=2)
        waiting = self.a_merged().get("waiting") or {}
        self.assertEqual(1, waiting["count"])
        self.assertEqual("trails", waiting["kind"])
        self.assertEqual("trails/trails.json", waiting["file"])
        self.assertTrue(waiting["first_seq"] > 0)
        self.assertEqual(clock(2)().isoformat(), waiting["since"])

    def test_the_lines_behind_it_wait_with_it_in_order(self) -> None:
        """A change made after one that waits may depend on it, so nothing jumps
        the queue: the count is this line and every line behind it."""
        self.draw_on_b(minutes=1)
        self.change_on_b("Aurora", "Low", minutes=2)
        self.draw_on_b(minutes=3, name="The long way")
        self.refresh_b(minutes=3)
        with self.an_older_a():
            said = self.merge_on_a(minutes=4)
        self.assertEqual(0, said["applied"], "not even the project change it understands")
        self.assertEqual(3, said["waiting"])
        self.assertEqual(3, (self.a_merged().get("waiting") or {})["count"])
        self.assertEqual("High", self.a_projects()["Aurora"]["priority"],
                         "the change behind the one that waits has not been applied")

    def test_then_a_version_that_knows_the_kind_applies_them_all(self) -> None:
        self.draw_on_b(minutes=1)
        self.change_on_b("Aurora", "Low", minutes=2)
        self.refresh_b(minutes=2)
        with self.an_older_a():
            self.merge_on_a(minutes=3)
        self.assertEqual(2, (self.a_merged().get("waiting") or {})["count"])

        # The owner updates DEDICATED-PC.  Nothing else changes.
        heard = Heard()
        said = self.merge_on_a(minutes=4, log=heard)
        self.assertEqual(2, said["applied"])
        self.assertEqual(0, said["waiting"])
        self.assertEqual({}, self.a_merged().get("waiting") or {},
                         "nothing waits any more")
        self.assertTrue(any("nothing from CHINO-DESKTOP is waiting" in line for line in heard.lines),
                        heard.lines)
        with self.as_a():
            trails = Trails(self.a_state).on_map(SANDSWEPT)
        self.assertEqual(["Ore run"], [t.name for t in trails])
        self.assertEqual(POINTS, trails[0].points)
        self.assertEqual([{"at": 1, "name": "The rich vein", "note": "up the ramp"}],
                         [s.to_dict() for s in trails[0].stops])
        self.assertEqual("Low", self.a_projects()["Aurora"]["priority"])

    def test_a_malformed_line_still_skips_and_the_cursor_advances(self) -> None:
        import json

        from compass.publish import PEERS_DIRNAME

        self.change_on_b("Aurora", "Low", minutes=1)
        self.refresh_b(minutes=1)
        path = self.mirror / PEERS_DIRNAME / self.b_machine / "changes.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        path.write_text("\n".join([json.dumps({"seq": 9, "kind": "projects", "record": None}),
                                   *lines]) + "\n", encoding="utf-8")
        heard = Heard()
        said = self.merge_on_a(minutes=2, log=heard)
        self.assertEqual(1, said["applied"], "the line behind it was applied")
        self.assertEqual(0, said["waiting"], "nothing waits for a broken line")
        self.assertEqual("Low", self.a_projects()["Aurora"]["priority"])
        self.assertTrue(any("carried no record" in line for line in heard.lines), heard.lines)


class WhatEachScreenSaysTests(TwoPCs):
    """One source, two screens: the viewer's band and the health window's row."""

    an_older_a = AChangeThisVersionDoesNotKnow.an_older_a
    draw_on_b = AChangeThisVersionDoesNotKnow.draw_on_b

    def test_the_viewers_band_says_why(self) -> None:
        from compass.local_copy import waiting_words

        self.draw_on_b(minutes=1)
        self.refresh_b(minutes=1)
        with self.an_older_a():
            self.merge_on_a(minutes=2)
        self.publish_owner()
        self.refresh_b(minutes=3)
        with self.as_b():
            said = waiting_words(self.settings, now=clock(4)())
        self.assertEqual("1 change waiting for DEDICATED-PC since 10:32 - it needs a newer "
                         "Compass there", said)

    def test_and_the_health_windows_recorder_row_says_the_same(self) -> None:
        self.draw_on_b(minutes=1)
        self.draw_on_b(minutes=2, name="The long way")
        self.refresh_b(minutes=2)
        with self.an_older_a():
            merge = self.a_merge_object(minutes=3)
        said = merge.to_health()
        self.assertEqual("2 changes waiting for CHINO-DESKTOP since 10:33 - it needs a newer "
                         "Compass there", said["waiting_words"])
        # ...and that is what the recorder writes into its health file, which is
        # what the health window's recorder row prints.
        self.assertEqual(2, (said["waiting"].get(self.b_machine) or {})["count"])

    def a_merge_object(self, *, minutes: float):  # noqa: ANN201
        from compass import peers as peers_module

        with self.as_a(), mock.patch.object(records, "_now", clock(minutes)):
            merge = peers_module.PeerMerge(self.producer, log=Heard(), now=clock(minutes))
            merge.look()
            return merge


class TheRecorderWritesItDownTests(unittest.TestCase):

    def test_the_recorder_s_health_file_carries_the_merge(self) -> None:
        from pathlib import Path

        said = (Path(__file__).resolve().parent.parent / "compass" / "market.py").read_text(
            encoding="utf-8")
        self.assertIn('"merging": self._merging_health(),', said)
        self.assertIn("def _merging_health(self)", said)

    def test_and_the_health_window_prints_it_on_the_recorder_row(self) -> None:
        from pathlib import Path

        said = (Path(__file__).resolve().parent.parent / "compass" / "health.py").read_text(
            encoding="utf-8")
        at = said.index("def _recorder_row(")
        body = said[at:said.index("\ndef ", at + 10)]
        self.assertIn('(health.get("merging") or {}).get("waiting_words")', body)


class TheWordsAreOneSourceTests(unittest.TestCase):

    def test_the_sentence_is_written_once(self) -> None:
        self.assertEqual("{count} change{s} waiting for {machine} since {clock} - it needs a "
                         "newer Compass there", peers.WAITING)
        self.assertEqual("1 change waiting for CHINO-DESKTOP since ? - it needs a newer Compass there",
                         peers.waiting_words({"count": 1}, "CHINO-DESKTOP"))
        self.assertEqual("", peers.waiting_words({"count": 0}, "CHINO-DESKTOP"))
        self.assertEqual("", peers.waiting_words(None, "CHINO-DESKTOP"))

    def test_and_said_once_an_hour(self) -> None:
        self.assertEqual(3600.0, peers.SAY_IT_AGAIN_SECONDS)

    def test_an_unknown_kind_is_its_own_kind_of_failure(self) -> None:
        with self.assertRaises(records.UnknownKind) as caught:
            records.apply_line("nowhere", {"kind": "somethingelse", "file": "elsewhere/x.json",
                                           "changed_on": "CHINO-DESKTOP", "record": {}})
        self.assertEqual("somethingelse", caught.exception.kind)
        self.assertEqual("elsewhere/x.json", caught.exception.file)
        self.assertEqual("CHINO-DESKTOP", caught.exception.machine)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
