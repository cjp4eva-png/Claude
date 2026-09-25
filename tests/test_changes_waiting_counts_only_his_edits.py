"""Block 23, section 5: the health window's "changes waiting" counts only his own edits
(list item 107; his decision of 24 September 14:4x - the Drops band's half was done in
block 19).

The health window's peer row counted every line the other PC wrote down and this one had
not merged, the routine ones too - drops heard, game sessions - written every minute since
block 17.  It now counts by the band's own rule, from the same list of kinds in the same
place: his own edits only, and only once one has waited two minutes.
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

from compass import health, local_copy, records
from compass.publish import PEERS_DIRNAME
from tests.test_the_two_pcs_merge import TwoPCs, at


class ChangesWaiting(TwoPCs):
    def peer_row(self, minutes: float) -> health.Row:
        folder = self.mirror / PEERS_DIRNAME / self.b_machine
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "health.json").write_text(json.dumps({
            "machine": self.b_machine, "written_at": at(minutes).isoformat(), "read_mirror_at": at(minutes).isoformat(),
            "window_open": True}), encoding="utf-8")
        with self.as_a(), mock.patch.object(health, "machine_name", return_value="DEDICATED-PC"):
            rows = {row.key: row for row in health._peer_rows(self.producer, at(minutes))}
        return rows[f"peer-{self.b_machine}"]

    def lines(self, kind: str, count: int, *, minutes: float) -> None:
        with self.as_b():
            records.append_journal(self.settings, [
                {"kind": kind, "file": "/".join(records.KINDS[kind].parts), "id": f"{kind}-{n}", "record": {"id": f"{kind}-{n}"},
                 "changed_at": at(minutes).isoformat(), "changed_on": self.b_machine} for n in range(count)])

    def test_thirty_routine_lines_and_no_edit_say_no_changes_waiting(self) -> None:
        self.lines("drops", 20, minutes=1)
        self.lines("game-sessions", 10, minutes=1)
        self.refresh_b(minutes=1)
        self.assertNotIn("waiting", self.peer_row(10).saying)
        self.assertEqual("", local_copy.waiting_words(self.settings, now=at(10)))

    def test_one_trail_edit_older_than_two_minutes_is_one_change_waiting(self) -> None:
        self.lines("drops", 30, minutes=1)
        self.lines("trails", 1, minutes=1)
        self.refresh_b(minutes=1)
        self.assertNotIn("waiting", self.peer_row(2).saying, "a minute old: nothing said yet")
        row = self.peer_row(4)
        self.assertTrue(row.saying.endswith(" · 1 change waiting"), row.saying)
        band = local_copy.waiting_words(self.settings, now=at(4))
        self.assertEqual(f"1 change waiting for DEDICATED-PC since {at(1).astimezone():%H:%M}", band,
                         "the band and the row count the same one change")

    def test_one_rule_in_one_place(self) -> None:
        import inspect

        self.assertIn("his_edits_waiting(", inspect.getsource(health._changes_waiting))
        self.assertIn("his_edits_waiting(", inspect.getsource(local_copy.waiting_words))
        self.assertNotIn("HIS_OWN_KINDS", inspect.getsource(health))

    def test_a_change_waiting_for_a_newer_compass_here_is_said_as_the_band_says_it(self) -> None:
        with mock.patch("compass.peers.waiting_here",
                        return_value={self.b_machine: {"count": 2, "since": at(1).isoformat()}}):
            row = self.peer_row(4)
        self.assertTrue(row.saying.endswith(
            f" · 2 changes waiting for DEDICATED-PC since {at(1).astimezone():%H:%M} - it needs a newer Compass there"),
            row.saying)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
