"""(Block 10, section 7) What moved in the gem store reaches the other PC.

DEDICATED-PC's ``state/market/gemstore-changes.jsonl`` held seventy-nine changes
- the newest of 18 September - and CHINO-DESKTOP's Market box said "Nothing has
changed since Wednesday 9 September" while its Command Center said "no store
changes".  The refresh job writes the file on the PC that adopts the list, and
nothing published it: a gap left by the two-PC work.

It travels the way the refresh job's other products travel now - published with
its parts, copied by the viewer's local copy, read from that copy on a viewer -
and the viewer never writes it.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import gemstore, local_copy
from compass.local_copy import LocalCopy
from compass.publish import Publisher
from compass.published_parts import refresh_parts
from compass.screens import command as command_screen

from tests.test_the_two_pcs_merge import NOW, TwoPCs, clock
from tests.test_the_viewer import Heard


def a_change(kind: str = gemstore.NEW, item: str = "Aetherblade Backpack", *,
             at: str = "", key: str = "") -> gemstore.Change:
    return gemstore.Change(kind=kind, item=item, section="Style", gems=700,
                           at=at or NOW.isoformat(), key=key)


class TheRecordTravelsTests(TwoPCs):
    def publish_refresh(self) -> None:
        """What the refresh job publishes, published: its datasets, its health, this."""
        publisher = Publisher(self.mirror, self.a_state / "refresh", program="refresh",
                              log=Heard(), machine="DEDICATED-PC")
        for part in refresh_parts(self.producer):
            publisher.publish(part)

    def adopt_on_a(self, *changes: gemstore.Change) -> Path:
        with self.as_a():
            return gemstore.write_changes(self.a_state, changes or (a_change(),))

    def test_the_refresh_job_publishes_it(self) -> None:
        self.adopt_on_a()
        self.assertIn("gemstore", [part.name for part in refresh_parts(self.producer)])
        self.publish_refresh()
        self.assertTrue((self.mirror / "state" / "market" / "gemstore-changes.jsonl").is_file())

    def test_the_copy_keeps_it_and_the_viewer_reads_it(self) -> None:
        self.adopt_on_a(a_change(), a_change(gemstore.GONE, "Chaos Gloves"))
        self.publish_refresh()
        self.refresh_b(minutes=1)
        self.assertTrue((self.copy / "state" / "market" / "gemstore-changes.jsonl").is_file(),
                        "the copy on the other PC keeps it")
        with self.as_b():
            found = gemstore.changes_for(self.settings)
        self.assertEqual(["Chaos Gloves", "Aetherblade Backpack"], [c.item for c in found],
                         "newest first, as the box lists them")

    def test_the_quiet_line_counts_what_he_watches_on_the_other_pc(self) -> None:
        """Rewritten (block 13, sections 5e and 6h): the box it also counted went, and
        the strip counts only the things he watches."""
        self.adopt_on_a(a_change(key="GUID-BACKPACK"), a_change(gemstore.GONE, "Chaos Gloves", key="GUID-GLOVES"),
                        a_change(gemstore.NEW, "A Cape", key="GUID-CAPE"))
        self.publish_refresh()
        self.refresh_b(minutes=1)
        with self.as_b():
            found = gemstore.changes_for(self.settings)
            mine = gemstore.watched_changes(found, {"GUID-BACKPACK", "GUID-GLOVES"})
            quiet = command_screen.quiet_line(last_looked="", met=0, store=len(mine))
        said = [part for part in quiet["parts"] if part["key"] == "gems"][0]
        self.assertEqual(3, len(found), "every change reached the other PC")
        self.assertEqual("2 things you watch changed in the gem store", said["words"])
        self.assertEqual(2, said["count"])

    def test_a_viewer_writes_nothing_of_it(self) -> None:
        self.adopt_on_a()
        self.publish_refresh()
        self.refresh_b(minutes=1)
        with self.as_b():
            gemstore.changes_for(self.settings)
        self.assertFalse((self.b_state / "market" / "gemstore-changes.jsonl").exists(),
                         "a viewer reads the copy and keeps nothing of its own")

    def test_two_copy_refreshes_carry_what_the_second_adoption_added(self) -> None:
        self.adopt_on_a()
        self.publish_refresh()
        self.refresh_b(minutes=1)
        self.adopt_on_a(a_change(gemstore.PRICE_DOWN, "Bank Tab Expansion"))
        self.publish_refresh()
        self.refresh_b(minutes=2)
        with self.as_b():
            self.assertEqual(["Bank Tab Expansion", "Aetherblade Backpack"],
                             [c.item for c in gemstore.changes_for(self.settings)])

    def test_append_only_stays_append_only(self) -> None:
        self.adopt_on_a()
        self.adopt_on_a(a_change(gemstore.GONE, "Chaos Gloves"))
        lines = gemstore.changes_path(self.a_state).read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(lines))
        self.assertEqual("Aetherblade Backpack", json.loads(lines[0])["item"])

    def test_on_the_recording_pc_it_is_still_read_from_its_own_state(self) -> None:
        self.adopt_on_a()
        with self.as_a():
            self.assertEqual(["Aetherblade Backpack"],
                             [c.item for c in gemstore.changes_for(self.producer)])

    def test_the_copy_knows_the_part_by_name(self) -> None:
        self.assertIn("gemstore", local_copy.PARTS_BY_NAME)
        self.assertEqual(("state/market/gemstore-changes.jsonl",),
                         local_copy.PARTS_BY_NAME["gemstore"].files)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
