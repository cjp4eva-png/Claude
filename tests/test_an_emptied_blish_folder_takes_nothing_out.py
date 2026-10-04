"""Block 46, (b) (the block-45 check's Finding 12 and T35): AN EMPTIED BLISH FOLDER TAKES NOTHING OUT.

In the check's run every pack was deleted from the scratch Blish folder: the window listed 0 packs, the next read
deleted every archive from Compass's copy and then failed ("no marker pack in ...").  An empty folder is far more
likely a reinstall of Blish HUD than his wish.  Now a list of no pack takes nothing out, ever - the health page's refresh
row says "Blish's folders list no packs: nothing taken out; the packs read before stay" - and a list that loses MORE
THAN HALF of the copy's packs at once takes nothing out until the same list has stood a day by its own stamp ("<n>
packs left his Blish folders at once: nothing taken out until the list has stood a day"); after the day they leave by
(a)'s way, once the read without them is accepted.  Block 47, (c) (the block-46 check's Finding 12): HALF OR MORE - exactly
half was followed at once, so a Blish reinstall caught half way took the other half out for about two hours; fewer
than half are followed at once.  On made packs (never his).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import time
import unittest
from pathlib import Path

from compass import health
from compass.routes.source import (LIST_STANDS_S, MANY_LEFT_AT_ONCE, NO_PACKS_LISTED, BlishPacksSource, following,
                                   the_lists)

from tests.compass_support import make_settings, temp_root
from tests.test_the_packs_and_the_walked_network import a_pack
from tests.test_the_refresh_row_names_its_sources import the_row


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


class TheWordsTests(unittest.TestCase):
    def test_the_designs_words(self) -> None:
        self.assertEqual("Blish's folders list no packs: nothing taken out; the packs read before stay",
                         NO_PACKS_LISTED)
        self.assertEqual("10 packs left his Blish folders at once: nothing taken out until the list has stood a day",
                         MANY_LEFT_AT_ONCE.format(n=10))
        self.assertEqual(86400.0, LIST_STANDS_S)


class AHeldBackListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.packs = Path(self.settings.reference.directory) / "blish-packs"
        self.packs.mkdir(parents=True)
        self.lists = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        self.lists.mkdir(parents=True)

    def made(self, *names: str) -> None:
        for k, name in enumerate(names):
            a_pack(self.packs / name, map_id=1550 + k, mtime=time.time() - 3600)

    def listed(self, *names: str, hours_old: float = 0.0) -> None:
        (self.lists / "packs-in-blish.json").write_text(json.dumps({
            "machine": "CHINO-DESKTOP", "written_at": (_utc_now() - _dt.timedelta(hours=hours_old)).isoformat(),
            "packs": {name: [1, 1] for name in names}}), encoding="utf-8")

    def store(self):  # noqa: ANN201
        from compass.pipeline import ReferenceStore

        return ReferenceStore(self.settings, [BlishPacksSource()])

    def archives(self) -> list[str]:
        return sorted(p.name for p in self.packs.iterdir() if p.suffix == ".taco")

    def in_use(self) -> dict:
        return json.loads((self.packs / "packs.json").read_text(encoding="utf-8"))

    def test_a_list_of_no_pack_takes_nothing_out_ever(self) -> None:
        self.made("A.taco", "B.taco")
        store = self.store()
        store.note_game_build(208039)
        self.assertEqual("adopted", store.refresh("blish-packs").action)
        self.listed(hours_old=24 * 7)
        self.assertEqual((False, NO_PACKS_LISTED), self.store().is_due("blish-packs"), "a week old: still nothing")
        store = self.store()
        store.note_game_build(208040)                       # due at a game update: read again, every pack
        self.assertEqual("game build changed 208039 -> 208040", store.is_due("blish-packs")[1])
        outcome = store.refresh("blish-packs")
        self.assertIn(outcome.action, ("adopted", "unchanged"), outcome.message)
        self.assertEqual(["A.taco", "B.taco"], self.archives(), "the copy whole")
        self.assertEqual(["A.taco", "B.taco"], sorted(p["name"] for p in self.in_use()["packs"]))
        self.assertEqual([], self.in_use()["taken out this time"])
        self.assertIsNone(self.in_use()["his Blish folders list"], "a list held back is not followed")
        self.assertEqual("current", store.manifest.get("blish-packs").status)
        notes = the_row(self.settings)["notes"]
        packs = next(i for i, n in enumerate(notes) if n.startswith("marker packs: "))
        self.assertEqual(NO_PACKS_LISTED, notes[packs + 1], "under the packs' line on the refresh row")

    def test_more_than_half_gone_at_once_waits_a_day_by_the_lists_own_stamp(self) -> None:
        self.made("A.taco", "B.taco", "C.taco")
        self.store().refresh("blish-packs")
        self.listed("A.taco")                                   # 2 of 3 gone at once
        words = "2 packs left his Blish folders at once: nothing taken out until the list has stood a day"
        self.assertEqual((False, words), self.store().is_due("blish-packs"))
        self.assertEqual("unchanged", self.store().refresh("blish-packs", force=True).action)
        self.assertEqual(["A.taco", "B.taco", "C.taco"], self.archives(), "nothing taken out")
        self.assertIn(words, the_row(self.settings)["notes"])
        self.listed("A.taco", hours_old=23.5)
        self.assertEqual((False, words), self.store().is_due("blish-packs"), "not a day yet")
        self.listed("A.taco", hours_old=24.02)                  # the same list, its stamp a day older
        due, why = self.store().is_due("blish-packs")
        self.assertTrue(due)
        self.assertTrue(why.startswith("a pack left his Blish folders: 3 packs"), why)
        self.assertEqual("adopted", self.store().refresh("blish-packs").action)
        self.assertEqual(["A.taco"], self.archives(), "after the day they leave by (a)'s way")
        self.assertEqual(["B.taco", "C.taco"], self.in_use()["taken out this time"])
        self.assertNotIn(words, the_row(self.settings)["notes"], "followed again: no word")

    def test_fewer_than_half_leave_at_the_next_accepted_read(self) -> None:
        self.made("A.taco", "B.taco", "C.taco", "D.taco")
        self.store().refresh("blish-packs")
        self.listed("A.taco", "B.taco", "C.taco")               # 1 of 4: fewer than half
        self.assertTrue(self.store().is_due("blish-packs")[0])
        self.assertEqual("adopted", self.store().refresh("blish-packs").action)
        self.assertEqual(["A.taco", "B.taco", "C.taco"], self.archives())

    def test_exactly_half_waits_a_day_too(self) -> None:
        self.made("A.taco", "B.taco", "C.taco", "D.taco")
        self.store().refresh("blish-packs")
        self.listed("A.taco", "B.taco")                         # 2 of 4: half
        words = "2 packs left his Blish folders at once: nothing taken out until the list has stood a day"
        self.assertEqual((False, words), self.store().is_due("blish-packs"))
        self.assertEqual("unchanged", self.store().refresh("blish-packs", force=True).action)
        self.assertEqual(["A.taco", "B.taco", "C.taco", "D.taco"], self.archives(), "nothing taken out")
        self.listed("A.taco", "B.taco", hours_old=24.02)        # the same list, a day older
        self.assertTrue(self.store().is_due("blish-packs")[0])
        self.assertEqual("adopted", self.store().refresh("blish-packs").action)
        self.assertEqual(["A.taco", "B.taco"], self.archives())

    def test_a_list_naming_packs_the_copy_does_not_hold_yet_loses_none(self) -> None:
        self.listed("A.taco")                                   # nothing here yet: no pack left at all
        held = following(self.settings)
        self.assertEqual(([], "", True), (held.gone, held.words, held.follows))

    def test_the_lists_newest_own_stamp(self) -> None:
        self.made("A.taco")
        self.listed("A.taco", hours_old=30)
        other = self.lists.parent.parent / "LAPTOP" / "markers"
        other.mkdir(parents=True)
        (other / "packs-in-blish.json").write_text(json.dumps({"packs": {"B.taco": [1, 1]}}), encoding="utf-8")
        os.utime(other / "packs-in-blish.json", (time.time() - 3 * 3600, time.time() - 3 * 3600))
        names, stamp = the_lists(self.settings)
        self.assertEqual({"A.taco", "B.taco"}, names, "every PC's list joined")
        self.assertAlmostEqual(time.time() - 3 * 3600, stamp, delta=5, msg="a list with no written_at: its own date")
        held = following(self.settings)
        self.assertTrue(held.follows)
        self.assertEqual([], held.gone)


if __name__ == "__main__":
    unittest.main()
