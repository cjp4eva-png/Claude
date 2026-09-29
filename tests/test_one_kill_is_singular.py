"""Every count of one reads singular on the Diminishing returns tab (block DR2, section 3).

The check of DR1 found "1 kills" in ten places - the top panel's "Your 1 kills so far" and its totals
line at the first kill of every run, "Its 1 kills dropped" between runs, the table's "Only 1 kills" and
its whole-run cell, the no-run cells, P3's "Only 1 kills, no drops.", P4's two lines, the untied note's
"They" for one, and a bar's hover "kills 1 to 1".  Here every counting sentence of the tab is rendered
from a small world of records with N = 1 and with N = 2: nothing reads "1 kills", "1 runs", "1 drops",
"1 characters", "1 creatures", "1 more characters" or "1 more creatures", and every plural is there
at 2.  The world is the study tests' own.

Rendering N = 1 found one more thing: a map whose only run is one kill has a run with no length, and
"By map"'s Karma for each hour of runs divided by it - the whole tab failed.  It reads 0 now.
"""

from __future__ import annotations

import re
import unittest
from typing import Any

from compass.karma.study import day_hhmm, hhmm
from compass.screens import returns

from tests.test_the_study_rules import BITTERFROST, SANDSWEPT, T0, AWorld

#: What must never be read anywhere on the tab.
NEVER = ("1 kills", "1 runs", "1 drops", "1 characters", "1 creatures", "1 more characters", "1 more creatures")


def strings(said: Any) -> list[str]:
    """Every string anywhere in a payload."""
    if isinstance(said, str):
        return [said]
    if isinstance(said, dict):
        return [s for value in said.values() for s in strings(value)]
    if isinstance(said, (list, tuple)):
        return [s for value in said for s in strings(value)]
    return []


def a_world(n: int) -> AWorld:
    """Ana's run of n kills on Sandswept Isles from 20:01 UTC, a drop 2 s before each (tied), and n
    drops of hers that no kill follows within 6 s (untied, on the map); then she stands on Bitterfrost
    Frontier.  On two other PCs: Bo with n kills on Bitterfrost and never a drop, and Cy with a drop
    from before any kill was counted and n kills on Bitterfrost since."""
    world = AWorld()
    world.be("Ana", SANDSWEPT, T0, T0 + 600)
    for k in range(n):
        world.kill("Ana", T0 + 62 + 10 * k, species=1, name="Crab")
        world.drop("Ana", T0 + 60 + 10 * k)
        world.drop("Ana", T0 + 300 + 10 * k)
    world.be("Ana", BITTERFROST, T0 + 610, T0 + 1800)
    world.be("Bo", BITTERFROST, T0 + 100, T0 + 600, machine="LAPTOP")
    world.be("Cy", BITTERFROST, T0 + 100, T0 + 600, machine="LAPTOP-2")
    world.drop("Cy", T0 - 9 * 86400)
    for k in range(n):
        world.kill("Bo", T0 + 100 + 10 * k, species=2, name="Moa")
        world.kill("Cy", T0 + 200 + 10 * k, species=2, name="Moa")
    return world


class EveryCountOfOne(unittest.TestCase):
    def render(self, n: int) -> dict[str, Any]:
        """Every counting sentence of the tab for this world: the top panel at the run's last kill and
        between runs, the characters table, By map and By creature, the character's runs and its bars,
        and the folds."""
        study = a_world(n).study()
        at_the_kill = T0 + 62 + 10 * (n - 1) + 1
        run = study.runs_for("Ana", 0, at_the_kill)[-1]
        self.assertEqual(n, len(run["kills"]))
        return {"farming": returns.farming(study.panel_data("Ana", run, at_the_kill)),
                "top at the kill": returns.top(study, at_the_kill),
                "between": returns.between(study.between_runs("Ana", T0 + 1700)),
                "table": returns.table(study, T0 + 1700),
                "by map and creature": returns.by_map_and_creature(study, T0 + 1700),
                "the whole tab": returns.page(study, T0 + 1700),
                "runs": returns.character_page(study, "Ana", T0 + 1700),
                "bars": returns.bars(run["blocks"]),
                "folds": [returns.more(n, "character"), returns.more(n, "creature")]}

    def test_nothing_reads_one_in_the_plural(self) -> None:
        for n in (1, 2):
            with self.subTest(n=n):
                said = self.render(n)
                found = [(s, never) for s in strings(said) for never in NEVER
                         if re.search(r"(?<![0-9,])" + re.escape(never) + r"\b", s)]
                self.assertEqual([], found)

    def test_one_reads_singular_in_every_place_the_check_named(self) -> None:
        said = self.render(1)
        self.assertEqual("Your 1 kill so far dropped 1 {KR}. That is 100% of full.", said["farming"]["headline"])
        self.assertTrue(said["farming"]["totals"].startswith(f"This run started at {hhmm(T0 + 62)}: 1 kill, 1 {{KR}}. "),
                        said["farming"]["totals"])
        self.assertEqual(said["farming"]["headline"], said["top at the kill"]["headline"])
        self.assertEqual(f"Last run: {day_hhmm(T0 + 62)} on Sandswept Isles. Its 1 kill dropped 1 {{KR}}, 100% of full.",
                         said["between"]["last_run"])
        rows = {r["character"]: r for r in said["table"]["rows"]}
        self.assertEqual(["Only 1 kill: 1 {KR}, ", {"t": "100% of full", "c": "nowrap"}], rows["Ana"]["ended"])
        self.assertEqual(["1 kill · ", {"t": "1 {KR}", "c": "keep"}], rows["Ana"]["whole"])
        self.assertEqual(["1 kill since 27 Sep, all on maps that drop no {KR}. No run to show."], rows["Bo"]["cell"])
        self.assertTrue(rows["Cy"]["cell"][0].endswith(" · 1 kill since 27 Sep, none on a map that drops {KR}."),
                        rows["Cy"]["cell"])
        by_map = said["by map and creature"]["by_map"]
        self.assertTrue(by_map["subline"].endswith(": 3 kills, 2 {KR}."), by_map["subline"])
        self.assertIn("1 {KR}dropped too long before the next kill to be tied to it. It counts for the map but for "
                      "no creature.", by_map["notes"])
        # A map whose only run is one kill: its runs have no length, and no Karma came in within them.
        self.assertEqual([("Sandswept Isles", "0")], [(r["map"], r["karma"]) for r in by_map["rows"]])
        runs = said["runs"]
        self.assertTrue(runs["subline"].startswith("1 run, newest first."), runs["subline"])
        self.assertEqual("Only 1 kill, 1 drop.", runs["runs"][0]["small"])
        self.assertEqual("kill 1: 1 Karmic Retribution, 100% of full", said["bars"][0]["title"])
        self.assertEqual(["1 more character", "1 more creature"], said["folds"])

    def test_two_reads_plural_in_the_same_places(self) -> None:
        said = self.render(2)
        self.assertEqual("Your 2 kills so far dropped 2 {KR}. That is 100% of full.", said["farming"]["headline"])
        self.assertTrue(said["farming"]["totals"].startswith(f"This run started at {hhmm(T0 + 62)}: 2 kills, 2 {{KR}}. "))
        self.assertIn("Its 2 kills dropped 2 {KR}, 100% of full.", said["between"]["last_run"])
        rows = {r["character"]: r for r in said["table"]["rows"]}
        self.assertEqual("Only 2 kills: 2 {KR}, ", rows["Ana"]["ended"][0])
        self.assertEqual("2 kills · ", rows["Ana"]["whole"][0])
        self.assertTrue(rows["Bo"]["cell"][0].startswith("2 kills since 27 Sep"))
        self.assertIn(" · 2 kills since 27 Sep, none on a map", rows["Cy"]["cell"][0])
        by_map = said["by map and creature"]["by_map"]
        self.assertTrue(by_map["subline"].endswith(": 6 kills, 4 {KR}."), by_map["subline"])
        self.assertIn("2 {KR}dropped too long before the next kill to be tied to it. They count for the map but for "
                      "no creature.", by_map["notes"])
        by_creature = said["by map and creature"]["by_creature"]
        self.assertTrue(by_creature["subline"].endswith(": 6 kills, 2 {KR}tied to a kill."), by_creature["subline"])
        self.assertEqual("Only 2 kills, 2 drops.", said["runs"]["runs"][0]["small"])
        self.assertEqual("kills 1 to 2: 2 Karmic Retribution, 100% of full", said["bars"][0]["title"])
        self.assertEqual(["2 more characters", "2 more creatures"], said["folds"])

    def test_the_by_creature_line_for_one_kill(self) -> None:
        world = AWorld()
        world.be("Ana", SANDSWEPT, T0, T0 + 600)
        world.kill("Ana", T0 + 62, species=1, name="Crab")
        world.drop("Ana", T0 + 60)
        study = world.study()
        said = returns.by_map_and_creature(study, T0 + 700)
        self.assertTrue(said["by_map"]["subline"].endswith(": 1 kill, 1 {KR}."), said["by_map"]["subline"])
        self.assertTrue(said["by_creature"]["subline"].endswith(": 1 kill, 1 {KR}tied to a kill."),
                        said["by_creature"]["subline"])


if __name__ == "__main__":
    unittest.main()
