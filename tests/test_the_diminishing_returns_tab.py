"""The Diminishing returns tab: its top panel and its characters table (block DR1, section 4).

THE WORDS ARE THE PAGES' EXACTLY (the approved picture's p1.html, p1b.html, p2.html and dr.js).
These tests hold the screen's sentences to the pages' shapes on a small world of records
(tests/test_the_study_rules.AWorld); the pages read back word for word on his real data are the
block's own truths (prompts/block-dr1-runs).  And the tab's place: after Drops, before Settings,
on the one function that decides which screen is shown.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass.screens import returns as screen
from compass.server import PAGE_ADDRESSES, AppState

from tests.test_the_study_rules import (BITTERFROST, MISTLOCK, SANDSWEPT, T0, AWorld, a_farming_evening)

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


class TheTopPanel(unittest.TestCase):
    def test_while_he_farms_p1(self) -> None:
        world = a_farming_evening()
        study = world.study()
        last_kill = T0 + 60 + 20 * 29 + 11 * 60 + 40
        top = screen.top(study, last_kill)
        self.assertEqual("farming", top["state"])
        self.assertTrue(top["live"] and top["head"])
        self.assertEqual("You are Ana on Sandswept Isles. This map drops {KR}.", top["line"])
        self.assertEqual("Your 5 kills so far dropped 0 {KR}. That is 0% of full.", top["headline"],
                         "the fourth pass's words for a run under 25 kills")
        self.assertEqual(screen.FRESH, top["fresh"])
        self.assertEqual("This run, 25 kills at a time", top["caption"])
        self.assertEqual([{"pct": 0, "drawn": 0, "filling": True, "zero": False, "label": "5 of 25 so far",
                           "title": "kills 1 to 5: 0 Karmic Retribution, 0% of full"}], top["bars"])
        self.assertTrue(top["totals"].startswith("This run started at "))
        self.assertIn(": 5 kills, 0 {KR}. None double-clicked yet; each one gives 200 {karma}.", top["totals"])

    def test_the_first_run_with_its_last_25_and_its_bars_on_one_scale(self) -> None:
        study = a_farming_evening().study()
        first_end = T0 + 60 + 20 * 29
        top = screen.top(study, first_end)
        self.assertEqual("Your last 25 kills dropped 20 {KR}. That is 80% of full.", top["headline"])
        self.assertEqual(["80%", "5 of 25 so far"], [b["label"] for b in top["bars"]])
        self.assertEqual((80, 0.5), (top["area_pct"], top["px_per_pct"]))

    def test_double_clicked_karma_is_said(self) -> None:
        world = a_farming_evening()
        world.drop("Ana", T0 + 300, kr=-1, karma=400)      # two double-clicked during the run
        study = world.study()
        top = screen.top(study, T0 + 60 + 20 * 29)
        self.assertIn("2 double-clicked so far, for 400 {karma}.", top["totals"])

    def test_between_runs_p1b(self) -> None:
        world = a_farming_evening()
        world.be("Ana", BITTERFROST, T0 + 3600, T0 + 3600 + 26 * 60)
        study = world.study()
        top = screen.top(study, T0 + 3600 + 26 * 60)
        self.assertEqual("between", top["state"])
        self.assertEqual("You are Ana on Bitterfrost Frontier. This map drops no {KR}.", top["line"])
        self.assertEqual("Logged in here for 26 min so far, without fighting.", top["here"])
        self.assertRegex(top["last_run"], r"^Last run: \d+ Sep \d\d:\d\d on Sandswept Isles\. "
                                          r"Its 5 kills dropped 0 \{KR\}, 0% of full\.$")

    def test_fighting_between_runs(self) -> None:
        world = a_farming_evening()
        world.be("Ana", BITTERFROST, T0 + 3600, T0 + 3600 + 600)
        world.kill("Ana", T0 + 3600 + 300)
        study = world.study()
        self.assertTrue(screen.top(study, T0 + 3600 + 600)["here"].endswith(", fighting."))

    def test_not_in_the_game_p2_one_muted_line_and_no_heading(self) -> None:
        world = a_farming_evening()
        world.be("Remamis", MISTLOCK, T0 + 7200, T0 + 7260)
        study = world.study()
        top = screen.top(study, T0 + 7260 + 121)
        self.assertEqual("out", top["state"])
        self.assertFalse(top["head"] or top["live"])
        self.assertRegex(top["line"], r"^You are not in the game\. Last seen \d+ Sep \d\d:\d\d as Remamis in "
                                      r"Mistlock Sanctuary\.$")

    def test_no_reading_ever(self) -> None:
        self.assertEqual({"state": "none", "head": True, "live": False}, screen.top(AWorld().study(), T0))


class TheCharactersTable(unittest.TestCase):
    def test_the_rows_in_the_pages_words(self) -> None:
        world = a_farming_evening()
        world.be("Remamis", BITTERFROST, T0, T0 + 600, machine="LAPTOP")
        world.kill("Remamis", T0 + 100)
        world.drop("Babyrasta", T0 - 9 * 86400)
        study = world.study()
        said = screen.table(study, T0 + 3600)
        self.assertEqual(["Character", "Last run", "How it ended", "The whole run", "Since then"], said["headers"])
        self.assertRegex(said["subline"], r"^Every character that has had \{KR\}drop, or has killed anything since "
                                          r"\d+ Sep \d\d:\d\d: how its last run ended and what it has done since\.$")
        ana, remamis, baby = said["rows"]
        self.assertTrue(ana["run"])
        self.assertRegex(ana["last"], r"^\d+ Sep \d\d:\d\d \u00b7 Sandswept Isles$")
        self.assertEqual(["Only 5 kills: 0 {KR}, ", {"t": "0% of full", "c": "nowrap"}], ana["ended"])
        self.assertEqual(["5 kills \u00b7 ", {"t": "0 {KR}", "c": "keep"}], ana["whole"])
        self.assertTrue(ana["since"][0].startswith("Since the run: "))
        self.assertEqual(["1 kills since " + re.search(r"since (\d+ \w+)", said["subline"]).group(1) +
                          ", all on maps that drop no {KR}. No run to show."], remamis["cell"])
        self.assertEqual({"t": "Kills were not counted before " + re.search(r"since (\d+ \w+)", said["subline"]).group(1)
                               + ", so there is no run to show.", "c": "notknown"}, baby["cell"][1])
        self.assertEqual("", said["fold"])

    def test_more_than_eight_rows_fold_in_place(self) -> None:
        world = a_farming_evening()
        for n in range(9):
            world.drop(f"Alt {n}", T0 - 86400 - n)
        said = screen.table(world.study(), T0 + 3600)
        self.assertEqual(10, len(said["rows"]))
        self.assertEqual(8, said["shown"])
        self.assertEqual("2 more characters", said["fold"])
        self.assertEqual("1 more character", screen.more(1, "character"))


class TheTabsPlace(unittest.TestCase):
    def test_after_drops_and_before_settings(self) -> None:
        page = (WEB / "index.html").read_text(encoding="utf-8")
        buttons = re.findall(r'<button type="button" id="nav-([a-z]+)"[^>]*>([^<]+)</button>', page)
        names = [name for name, _ in buttons]
        self.assertEqual(names.index("drops") + 1, names.index("returns"))
        self.assertEqual(names.index("returns") + 1, names.index("settings"))
        self.assertIn(("returns", "Diminishing returns"), buttons)
        self.assertIn('<script type="compass/page" src="/static/returns.js"></script>', page)

    def test_one_function_decides_and_its_address_reloads_onto_it(self) -> None:
        app = (WEB / "app.js").read_text(encoding="utf-8")
        for said in ('"returns"', 'returns: "nav-returns"', 'returns: "/diminishing-returns"',
                     'returns: "compassReturns"', '"compassReturns"'):
            self.assertIn(said, app)
        self.assertIn("/diminishing-returns", PAGE_ADDRESSES)
        self.assertIn("returns", AppState.TABS)

    def test_the_page_writes_no_word_of_its_own(self) -> None:
        script = (WEB / "returns.js").read_text(encoding="utf-8")
        for words in ("You are", "Last run", "Since the run", "kills dropped", "of full", "Kills were not counted",
                      "No run to show", "more characters", "Logged in here"):
            self.assertNotIn(words, script, words)

    def test_every_colour_a_token(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        ours = css[css.index("/* The Diminishing returns tab (block DR1"):]
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(", ours))


if __name__ == "__main__":
    unittest.main()
