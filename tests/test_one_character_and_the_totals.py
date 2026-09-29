"""One character's runs (P3) and the totals by map and by creature (P4) - block DR1, section 5.

The approved pages' words (p3.html, p4.html and dr.js, the fifth pass) on a small world of records
(tests/test_the_study_rules.AWorld): P3's heading, description and cells, the one cell across First
25 and Last 25 for a run under 25 kills, the saved logs' note, the bars on the one scale; P4's two
panels with the paying maps only (his decision of 28 Sep 19:45), the two notes, the creatures'
names (ArcDPS's first, then the add-on's, then "species N"), the fold "N more creatures".
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from compass.screens import returns as screen

from tests.test_the_study_rules import BITTERFROST, SANDSWEPT, T0, AWorld, a_farming_evening, z

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


class OneCharactersRuns(unittest.TestCase):
    def test_newest_first_in_the_pages_words(self) -> None:
        study = a_farming_evening().study()
        page = screen.character_page(study, "Ana", T0 + 7200)
        self.assertEqual("Ana", page["title"])
        self.assertEqual("2 runs, newest first. A run is one stretch of kills on a map that drops {KR}, with no break "
                         "longer than 10 minutes.", page["subline"])
        self.assertEqual(["When", "Map", "Before it", "Kills", "{KR}", "First 25", "Last 25", "25 kills at a time"],
                         page["headers"])
        newest, first = page["runs"]
        self.assertEqual("5", newest["kills"])
        self.assertEqual("Only 5 kills, no drops.", newest["small"])
        self.assertNotIn("first", newest)
        self.assertEqual(("80%", "80%"), (first["first"], first["last"]))
        self.assertEqual(["80%", "5 of 25 so far"], [b["label"] for b in first["bars"]])
        self.assertEqual((80, 0.5), (page["area_pct"], page["px_per_pct"]))
        self.assertTrue(newest["before"][0].startswith("Played "))
        self.assertNotIn("note", newest, "a run of the add-on's own kills carries no saved-log note")

    def test_a_name_without_its_accents_opens_the_character(self) -> None:
        world = a_farming_evening()
        world.lines = [line.replace(b'"Ana"', '"Añá"'.encode()) for line in world.lines]
        world.readings = {kind: [(t, m, "Añá", own, machine) for t, m, _c, own, machine in rows]
                          for kind, rows in world.readings.items()}
        world.drops = [dict(row, character="Añá") for row in world.drops]
        study = world.study()
        # The spelling comes from his characters record: the latest account read's own list (block 34, 1).
        from tests.test_a_characters_runs_open_at_once import a_read

        study.account_dir = world.root / "account"
        a_read(study.account_dir / "2026-09-27", "200000", ["Añá", "Remamis"])
        self.assertEqual("Añá", screen.character_page(study, "Ana", T0 + 7200)["title"])

    def test_a_run_from_the_saved_logs_says_so(self) -> None:
        from compass.karma import record
        from compass.karma.record import SAVED_KILL, SAVED_LOG, append_to_master

        world = a_farming_evening()
        world.write()
        before = T0 - 3 * 86400
        lines = [json.dumps({"kind": SAVED_LOG, "machine": "DEDICATED-PC", "taken_at": "x", "log": "a.zevtc",
                             "log_size": 1, "character": "Ana", "kills": 4, "names": {"5175": "Mark II Golem"}})]
        lines += [json.dumps({"kind": SAVED_KILL, "machine": "DEDICATED-PC", "taken_at": "x", "log": "a.zevtc",
                              "character": "Ana", "t": before + n, "at": "", "species": 5175, "name": "Mark II Golem",
                              "agent": n}) for n in range(4)]
        append_to_master(world.state, "2026-09-24", "".join(line + "\n" for line in lines).encode())
        world.be("Ana", SANDSWEPT, before - 60, before + 60)
        study = world.study()
        oldest = screen.character_page(study, "Ana", T0 + 7200)["runs"][-1]
        self.assertEqual("Only 4 kills, no drops.", oldest["small"])
        self.assertRegex(oldest["note"], r"^This run is from before \d+ Sep \d\d:\d\d, so its kills come from the "
                                         r"ArcDPS saved logs, which count only the creatures on your ArcDPS list\.$")
        self.assertTrue(record.measure(world.state)["every line whole"])


class TheTotals(unittest.TestCase):
    def a_world(self) -> AWorld:
        world = a_farming_evening()
        # The add-on's first line of the evening, before the first kill; and the first time it saw
        # each creature, with its name.
        world.lines.insert(0, json.dumps({"t": z(T0), "kind": "start", "pc": "CHINO-DESKTOP"}).encode())
        for species, name in ((5175, "Mark II Golem"), (22442, "Son of Svanir"), (27033, "ch27033-5399")):
            world.lines.append(json.dumps({"t": z(T0 + 1), "kind": "creature", "species": species,
                                           "name": name}).encode())
        world.be("Remamis", BITTERFROST, T0, T0 + 600, machine="LAPTOP")
        for n in range(3):
            world.kill("Remamis", T0 + 100 + n, species=22442, name="Son of Svanir")
        world.kill("Remamis", T0 + 200, species=27033, name="ch27033-5399")
        world.kill("Remamis", T0 + 300, species=0, name="Dark Imp")
        world.drop("Ana", T0 + 60 + 20 * 29 + 30)            # after the run's last kill: untied
        return world

    def test_by_map_the_paying_maps_only_and_the_two_notes(self) -> None:
        said = screen.by_map_and_creature(self.a_world().study(), T0 + 7200)
        by_map = said["by_map"]
        self.assertEqual("By map", by_map["title"])
        self.assertRegex(by_map["subline"], r"^All your characters since \d+ Sep \d\d:\d\d \(Ana, Remamis\): 40 kills, "
                                            r"21 \{KR\}\.$")
        self.assertEqual(["Map", "Kills", "{KR}", "Drops for each kill", "{Karma}for each hour of runs"],
                         by_map["headers"])
        self.assertEqual(["Sandswept Isles"], [r["map"] for r in by_map["rows"]], "Bitterfrost Frontier pays nothing")
        self.assertEqual(("35", "21", "60%", "0"), tuple(by_map["rows"][0][k] for k in ("kills", "kr", "per", "karma")))
        # One, singular (block DR2, section 3).
        self.assertEqual(["1 {KR}dropped too long before the next kill to be tied to it. It counts for the map but "
                          "for no creature.",
                          "No karma yet: none of them has been double-clicked. Each one gives 200 {karma}."],
                         by_map["notes"])

    def test_by_creature_names_and_the_one_with_no_species_number(self) -> None:
        said = screen.by_map_and_creature(self.a_world().study(), T0 + 7200)["by_creature"]
        self.assertRegex(said["subline"], r"^Kills counted by the add-on since \d+ Sep \d\d:\d\d: 39 kills, 20 \{KR\}"
                                          r"tied to a kill\.$")
        names = [row["name"] for row in said["rows"]]
        self.assertEqual(["Mark II Golem"], names[0])
        self.assertIn(["Son of Svanir"], names)
        self.assertIn(["species 27033 ", {"t": "(the game gives it no name)", "c": "muted"}], names)
        self.assertEqual(["1 kill, a Dark Imp, came without a species number, so it is not in this list."], said["notes"])
        self.assertEqual("", said["fold"])

    def test_the_fold_opens_on_what_is_past_the_first_fifteen(self) -> None:
        world = self.a_world()
        for n in range(20):
            world.kill("Remamis", T0 + 400 + n, species=30000 + n, name=f"Creature {n}")
        said = screen.by_map_and_creature(world.study(), T0 + 7200)["by_creature"]
        self.assertEqual(15, said["shown"])
        self.assertEqual(f"{len(said['rows']) - 15} more creatures", said["fold"])

    def test_the_percent_as_the_page_rounds_it(self) -> None:
        self.assertEqual(["65%", "13%", "0%", "100%"], [screen.percent(x) for x in (0.6482, 0.125, 0.0, 1.0)])


class ThePages(unittest.TestCase):
    def test_one_characters_runs_has_its_own_address_under_the_tab(self) -> None:
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('runs: "/diminishing-returns/character", returns: "/diminishing-returns"', app,
                      "looked for first: it sits under the tab's own address")
        self.assertIn('runs: "compassRuns"', app)
        self.assertIn('runs: "nav-returns"', app, "the tab stays marked while a character's runs show")
        page = (WEB / "index.html").read_text(encoding="utf-8")
        for said in ('id="runs"', 'id="dr-by-map"', 'id="dr-by-creature"', 'id="dr-creature-fold"'):
            self.assertIn(said, page)

    def test_the_page_writes_no_word_of_its_own(self) -> None:
        # What the script says, its comments left out.
        script = re.sub(r"/\*.*?\*/|//[^\n]*", "", (WEB / "returns.js").read_text(encoding="utf-8"), flags=re.S)
        for words in ("By map", "By creature", "runs, newest first", "no runs", "more creatures", "for each hour",
                      "species ", "tied to a kill", "saved logs"):
            self.assertNotIn(words, script, words)


if __name__ == "__main__":
    unittest.main()
