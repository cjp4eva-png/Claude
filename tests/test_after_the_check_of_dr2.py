"""After the check of DR2 (block 34, section 2): a first run with nothing before it, and map names with no
stray space.

A character's FIRST run on record, with no reading of that character before it, read "Straight after the
run before." in its before-it cell - a run that is not there (the checks of DR1 and DR2).  It says "Nothing
on record before this run." now; every later run, and every first run that has readings before it, keeps
its words.  And the game's own map list carries two WvW names with a leading space (" Alpine
Borderlands"), so the tab printed "in  Alpine Borderlands": a name is printed with no leading, trailing
or double space.  The small world of records is the study tests' own.
"""

from __future__ import annotations

import json
import unittest

from compass.everywhere import NOTHING_BEFORE_THE_RUN, SENTENCES
from compass.karma import sources
from compass.karma.study import Study
from compass.screens import returns

from tests.compass_support import temp_root
from tests.test_the_study_rules import SANDSWEPT, T0, AWorld


class NothingOnRecordBeforeTheFirstRun(unittest.TestCase):
    def test_a_first_run_with_no_reading_before_it(self) -> None:
        world = AWorld()
        world.be("Made New", SANDSWEPT, T0 + 60, T0 + 600)           # the first reading: the run's own minute
        for k in range(5):
            world.kill("Made New", T0 + 62 + 10 * k)
        study = world.study()
        page = returns.character_page(study, "Made New", T0 + 700)
        self.assertEqual(1, len(page["runs"]))
        self.assertEqual([NOTHING_BEFORE_THE_RUN, ""], page["runs"][0]["before"])
        self.assertEqual("Nothing on record before this run.", NOTHING_BEFORE_THE_RUN)
        self.assertIn(NOTHING_BEFORE_THE_RUN, SENTENCES)

    def test_a_first_run_with_readings_before_it_and_every_later_run_keep_their_words(self) -> None:
        world = AWorld()
        world.be("Ana", SANDSWEPT, T0 - 3600, T0 + 3600)              # an hour on record before her first run
        for k in range(5):
            world.kill("Ana", T0 + 62 + 10 * k)
        for k in range(5):
            world.kill("Ana", T0 + 62 + 10 * k + 1200)                 # a second run, 20 minutes later
        study = world.study()
        runs = returns.character_page(study, "Ana", T0 + 3000)["runs"]
        self.assertEqual(2, len(runs))
        later, first = runs
        self.assertTrue(first["before"][0].startswith("Played "), first["before"])
        self.assertNotEqual(NOTHING_BEFORE_THE_RUN, later["before"][0])
        self.assertNotIn(NOTHING_BEFORE_THE_RUN, [r["before"][0] for r in runs])


class NoStraySpaceInAMapName(unittest.TestCase):
    def test_every_name_printed_with_no_leading_trailing_or_double_space(self) -> None:
        root = temp_root() / "reference"
        (root / "api-maps").mkdir(parents=True)
        rows = [{"id": 95, "name": " Alpine Borderlands", "type": "GreenHome"},
                {"id": 1099, "name": " Desert Borderlands", "type": "RedHome"},
                {"id": 38, "name": "Eternal Battlegrounds", "type": "Center"},
                {"id": 7, "name": "Two  Spaces Inside ", "type": "Public"},
                {"id": 1271, "name": "Sandswept Isles", "type": "Public"}]
        (root / "api-maps" / "maps.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        reference = sources.Reference(root)
        reference.refresh()
        study = Study(sources.Positions(temp_root()), sources.Karma(None), sources.Drops([], None), reference)
        said = {i: study.at_map(i) for i in (95, 1099, 38, 7, 1271)}
        self.assertEqual({95: "in Alpine Borderlands", 1099: "in Desert Borderlands", 38: "in Eternal Battlegrounds",
                          7: "on Two Spaces Inside", 1271: "on Sandswept Isles"}, said)
        for words in said.values():
            self.assertEqual(words, " ".join(words.split()))
        self.assertEqual("Alpine Borderlands", study.map_name(95))


if __name__ == "__main__":
    unittest.main()
