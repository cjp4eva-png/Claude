"""Block 48, (b) (the block-47 check's T9 and Finding 4): THE HEALTH PAGE'S REFRESH ROW NAMES THE PACKS TAKEN OUT.

After a deletion is followed the row showed the new counts ("marker packs: 16 packs, 7,985 trails, ...") and named no
pack; the refresh log and packs.json's "taken out this time" knew the names.  Now the row's line for the packs says,
after its counts, "taken out at the last read: <pack>, <pack>" - the archives' names without .taco, as the window's list
names them - when the last read took any out, and nothing when none; block 46's words for a held list unchanged.  On
made files and made packs (never his).
"""

from __future__ import annotations

import json
import shutil
import time
import unittest
from pathlib import Path

from compass import health
from compass.routes import PACKS_FILENAME, PACKS_FOLLOWING_FILENAME, packs_folder

from tests.compass_support import make_settings, temp_root
from tests.test_the_packs_and_the_walked_network import a_pack
from tests.test_the_refresh_row_names_its_sources import a_manifest, the_row
from tests.test_the_way_in_words_and_on_the_health_page import local

READ_AT = "2026-10-03T21:53:00+00:00"


def the_packs(settings, *, taken_out=None, packs: int = 16) -> None:  # noqa: ANN001
    folder = packs_folder(settings.reference.directory)
    folder.mkdir(parents=True, exist_ok=True)
    said = {"read_at": READ_AT, "packs": [{"name": f"p{i}.taco"} for i in range(packs)],
            "trails": [{"map_id": 1550}] * 7985, "markers": [[0, 0, 0, "raptor"]] * 2006}
    if taken_out is not None:
        said["taken out this time"] = taken_out
    (folder / PACKS_FILENAME).write_text(json.dumps(said), encoding="utf-8")


class TheWordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.counts = f"marker packs: 16 packs, 7,985 trails, 2,006 mount markers, read {local(READ_AT)}"

    def test_the_packs_the_last_read_took_out_after_the_counts(self) -> None:
        the_packs(self.settings, taken_out=["LadyElyssa.taco", "LadyElyssaAP.taco"])
        self.assertEqual(f"{self.counts}; taken out at the last read: LadyElyssa, LadyElyssaAP",
                         health._packs_words(self.settings))
        the_packs(self.settings, taken_out=["shinystrails.taco"], packs=17)
        self.assertEqual(health._packs_words(self.settings).split("; ")[1], "taken out at the last read: shinystrails")

    def test_nothing_when_the_last_read_took_none_out(self) -> None:
        for taken_out in ([], None):
            the_packs(self.settings, taken_out=taken_out)
            self.assertEqual(self.counts, health._packs_words(self.settings), "a read that took nothing out")

    def test_only_the_taco_comes_off(self) -> None:
        the_packs(self.settings, taken_out=["hero.blish.pack.zip", "Nekres.Markers.taco", "Upper.TACO"])
        self.assertEqual("taken out at the last read: hero.blish.pack.zip, Nekres.Markers, Upper",
                         health._packs_words(self.settings).split("; ")[1])

    def test_on_the_row_and_the_held_words_unchanged(self) -> None:
        a_manifest(self.settings)
        the_packs(self.settings, taken_out=["LadyElyssa.taco"])
        (packs_folder(self.settings.reference.directory) / PACKS_FOLLOWING_FILENAME).write_text(json.dumps({
            "words": "9 packs left his Blish folders at once: nothing taken out until the list has stood a day",
            "follows": False}), encoding="utf-8")
        notes = the_row(self.settings)["notes"]
        at = next(i for i, n in enumerate(notes) if n.startswith("marker packs: "))
        self.assertEqual(f"{self.counts}; taken out at the last read: LadyElyssa", notes[at])
        self.assertEqual("9 packs left his Blish folders at once: nothing taken out until the list has stood a day",
                         notes[at + 1], "block 46's words for a held list, unchanged, on their own line")
        self.assertTrue(notes[at + 2].startswith("routes: "))


class TheRefreshTakesOneOutTests(unittest.TestCase):
    """End to end on made packs: the packs source's own read, the list from a PC he plays on, one pack deleted."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.packs = Path(self.settings.reference.directory) / "blish-packs"
        for name, map_id in (("Made.taco", 1550), ("Other.taco", 1551), ("shinystrails.taco", 1552)):
            a_pack(self.packs / name, map_id=map_id, mtime=time.time() - 3600)
        self.lists = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        self.lists.mkdir(parents=True)

    def listed(self, names: list[str], written_at: str) -> None:
        (self.lists / "packs-in-blish.json").write_text(json.dumps({
            "machine": "CHINO-DESKTOP", "written_at": written_at, "packs": {n: [1, 1] for n in names}}),
            encoding="utf-8")

    def read(self) -> str:
        from compass.pipeline import ReferenceStore
        from compass.routes.source import BlishPacksSource

        outcome = ReferenceStore(self.settings, [BlishPacksSource()]).refresh("blish-packs", force=True)
        self.assertEqual("adopted", outcome.action, outcome.message)
        return health._packs_words(self.settings)

    def test_shinystrails_taken_out_then_a_read_that_took_none(self) -> None:
        self.listed(["Made.taco", "Other.taco", "shinystrails.taco"], "2026-10-03T12:00:00+00:00")
        self.assertNotIn("taken out", self.read(), "the first read took nothing out")
        self.listed(["Made.taco", "Other.taco"], "2026-10-03T13:00:00+00:00")
        words = self.read()
        self.assertTrue(words.startswith("marker packs: 2 packs, "), words)
        self.assertTrue(words.endswith("; taken out at the last read: shinystrails"), words)
        self.assertFalse((self.packs / "shinystrails.taco").exists(), "taken out once the read was accepted")
        a_pack(self.packs.parent / "back" / "shinystrails.taco", map_id=1552, mtime=time.time() - 60)
        shutil.move(str(self.packs.parent / "back" / "shinystrails.taco"), str(self.packs / "shinystrails.taco"))
        self.listed(["Made.taco", "Other.taco", "shinystrails.taco"], "2026-10-03T14:00:00+00:00")
        words = self.read()
        self.assertTrue(words.startswith("marker packs: 3 packs, "), words)
        self.assertNotIn("taken out", words, "a read that took nothing out: the row without the words")


if __name__ == "__main__":
    unittest.main()
