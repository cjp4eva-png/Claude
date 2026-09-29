"""A drop that no position places goes on no map (block DR2, section 2).

The study placed a Karmic Retribution drop on the map of the last reading before it, however old:
Monitored's two drops of 28 September at 19:53, with no reading of any PC that evening, counted on
Mistlock Sanctuary - her map six days before - in a row the page hides, so the "By map" line said 723
over rows adding to 721, the untied note said 14 for 12, and her NOT KNOWN box said kills were not
counted before 23 September.  Now a drop with no reading in the two minutes before it is on no map:
in neither the line nor the rows, said in a line of its own under them, out of the untied count; and
a character whose drops since kills were counted had no kill and no position around them gets its
own sentence.  The small world of records is the study tests' own.
"""

from __future__ import annotations

import unittest

from compass.everywhere import (NO_KILL_COUNTS, NO_KILL_OF_YOURS, NO_KILLS_OR_POSITIONS, NO_POSITION_FOR_THE_MAP,
                                SENTENCES)
from compass.screens import returns

from tests.test_the_study_rules import MISTLOCK, SANDSWEPT, T0, a_farming_evening

DAY = 86400.0


def an_evening_with_monitored():  # noqa: ANN201
    """Ana's farming evening (20 drops tied to her first 30 kills on Sandswept Isles), one more drop of
    hers 30 s after that run's last kill (untied, on the map), Monitored last seen on Mistlock Sanctuary
    five days before with a drop from before any kill was counted, and her two drops at T0 + 50 min
    that no reading places; Babyrasta's drop from before kills were counted; and Pia, on Sandswept
    Isles on another PC, with a drop and no kill."""
    world = a_farming_evening()
    world.drop("Ana", T0 + 60 + 20 * 29 + 30)
    world.be("Monitored", MISTLOCK, T0 - 5 * DAY, T0 - 5 * DAY + 60)
    world.drop("Monitored", T0 - 6 * DAY)
    world.drop("Monitored", T0 + 50 * 60)
    world.drop("Monitored", T0 + 50 * 60 + 17)
    world.drop("Babyrasta", T0 - 9 * DAY)
    world.be("Pia", SANDSWEPT, T0 + 1000, T0 + 1100, machine="LAPTOP")
    world.drop("Pia", T0 + 1050)
    return world


class NoMapForADropNoPositionPlaces(unittest.TestCase):
    def setUp(self) -> None:
        self.study = an_evening_with_monitored().study()
        self.now = T0 + 3600

    def test_by_map_counts_it_in_neither_the_line_nor_the_rows_and_a_line_under_them_says_so(self) -> None:
        d = self.study.by_map_and_creature(self.now)
        rows = [m for m in d["by_map"] if m["map_gives_kr"]]
        # Ana's 20 since the add-on's first minute (her first drop, 2 s before it, is before the
        # window) and Pia's 1 keep their map.
        self.assertEqual([("Sandswept Isles", 21)], [(m["map"], m["kr"]) for m in rows])
        self.assertEqual(21, d["totals"]["kr_all"], "the line equals the sum of its rows")
        self.assertEqual(2, d["totals"]["kr_placeless"])
        self.assertNotIn(MISTLOCK, [m["map_id"] for m in d["by_map"]], "never the map seen five days before")
        self.assertEqual(2, d["totals"]["kr_unmatched"], "Ana's one and Pia's one: the two placeless leave it")
        said = returns.by_map_and_creature(self.study, self.now)["by_map"]
        self.assertIn("21 {KR}.", said["subline"])
        self.assertEqual("2 {KR}dropped where no position says which map.", said["notes"][0])
        self.assertTrue(said["notes"][1].startswith("2 {KR}dropped too long before the next kill"), said["notes"])

    def test_the_line_is_there_only_when_one_drop_or_more_has_no_position(self) -> None:
        before = returns.by_map_and_creature(self.study, T0 + 40 * 60)["by_map"]
        self.assertFalse([n for n in before["notes"] if "no position says" in n], before["notes"])
        one = an_evening_with_monitored()
        one.drops = [row for row in one.drops if not row["at"].startswith("2026-09-27T20:50:17")]
        said = returns.by_map_and_creature(one.study(), self.now)["by_map"]
        self.assertEqual("1 {KR}dropped where no position says which map.", said["notes"][0])

    def test_her_box_says_no_kills_or_positions_and_never_the_day_for_a_drop_after_it(self) -> None:
        rows = {r["character"]: r for r in self.study.table_rows(self.now)}
        self.assertEqual("kr_no_kills_or_positions", rows["Monitored"]["kind"])
        self.assertFalse(rows["Monitored"]["all_kr_before_first_kill_count"])
        self.assertEqual((2, 2), (rows["Monitored"]["kr_since_kill_counts"], rows["Monitored"]["kr_placeless"]))
        cells = {r["character"]: r["cell"] for r in (returns.table_row(row) for row in rows.values()) if not r["run"]}
        self.assertEqual({"t": NO_KILLS_OR_POSITIONS, "c": "notknown"}, cells["Monitored"][1])
        self.assertEqual({"t": NO_KILL_COUNTS.format(day="27 Sep"), "c": "notknown"}, cells["Babyrasta"][1],
                         "every drop before kills were counted: the day's sentence, as before")
        # Pia's drop had a position and no kill of hers (block 34, section 2): its own sentence.
        self.assertEqual("kr_no_kills", rows["Pia"]["kind"])
        self.assertEqual({"t": NO_KILL_OF_YOURS, "c": "notknown"}, cells["Pia"][1])
        # Before her two late drops, Monitored's only drop came before kills were counted.
        earlier = {r["character"]: r for r in self.study.table_rows(T0 + 40 * 60)}
        self.assertEqual("kr_before_kill_counts", earlier["Monitored"]["kind"])

    def test_both_sentences_live_in_the_one_lookup(self) -> None:
        self.assertIn(NO_KILLS_OR_POSITIONS, SENTENCES)
        self.assertIn(NO_POSITION_FOR_THE_MAP, SENTENCES)
        self.assertIn(NO_KILL_OF_YOURS, SENTENCES)
        self.assertEqual("No kill of yours was on record when it dropped, so there is no run to show.", NO_KILL_OF_YOURS)
        self.assertEqual("No kills or positions were on record when they dropped, so there is no run to show.",
                         NO_KILLS_OR_POSITIONS)


if __name__ == "__main__":
    unittest.main()
