"""The presses that could still double, and the chip that did nothing (block 56, section 5; his 416 and 417; the
block-55 check's Findings 3 and 10).

A parked spot's "☑ the loot landed today" chip was a button: a press posted {"done": false}, changed nothing (ticks
0 -> 0) and saved his list again.  Now a chip the bags answered for is not a button.  And four posts that ADD a row had
no one-press guard - record a trade, the recipe form's save, add a project, a trail's save - so a double press could add
two; each now takes no press while its post is out and none within a second of the last of the same thing.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.command import Mine
from compass.screens import command

from tests.compass_support import temp_root
from tests.test_parking_spots import CHEST, SPOTS, a_store_and_plans

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 10, 11, 16, 0, tzinfo=_dt.timezone.utc)


def page(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class TheChipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.mine.add(CHEST.what, kind=command.PARKING_KIND, cadence="daily")
        self.store, self.plans = a_store_and_plans()

    def row(self, landed) -> dict:  # noqa: ANN001
        return command.checklist(None, self.mine, self.store, self.plans, {}, NOW, None, SPOTS,
                                 landed={CHEST.what: landed})["yours"][0]

    def test_a_chip_the_bags_answered_for_is_not_a_button(self) -> None:
        row = self.row(True)
        self.assertEqual(command.LOOT_LANDED, row["state"])
        self.assertTrue(row["by_the_bags"])
        self.assertNotIn("pressed", row, "nothing to press")

    def test_the_others_are_still_his_to_tick(self) -> None:
        for landed in (False, None):
            row = self.row(landed)
            self.assertNotIn("by_the_bags", row)
            self.assertEqual({"state": command.YOUR_TICKED, "ticked": True}, row["pressed"])
        self.mine.tick(self.mine.activities[0].id, done=True, now=NOW)
        row = self.row(True)
        self.assertNotIn("by_the_bags", row, "his own tick: he may take it back")
        self.assertEqual({"state": command.LOOT_LANDED, "ticked": True}, row["pressed"])

    def test_the_page_draws_it_as_a_chip_with_no_press(self) -> None:
        js = page("command.js")
        drawing = js[js.index("function renderChecklist("):js.index("function shareTheColumns(")]
        self.assertIn('} else if (row.by_the_bags) {', drawing)
        self.assertIn('state_.appendChild(el("span", "wp done answered", row.state));', drawing)
        css = page("app.css")
        self.assertIn(".wp.answered,.wp.answered:hover{cursor:default;border-color:var(--up)}", css)


class OnePressTests(unittest.TestCase):
    def test_record_a_trade_and_the_recipe_form_go_through_one_press(self) -> None:
        js = page("app.js")
        guard = js[js.index("function onePress("):js.index("// record a trade the API cannot see")]
        self.assertIn("button.disabled || Date.now() - (button.lastPressed || 0) < ONE_PRESS_MS) return;", guard)
        self.assertIn("var ONE_PRESS_MS = 1000;", js)
        self.assertIn("onePress(form.querySelector('button[type=\"submit\"]'), function () {\n"
                      "      return fetch(\"/api/ledger\"", js)
        self.assertIn('onePress($("rf-save"), function () {\n      return fetch("/api/recipes"', js)
        self.assertEqual(2, js.count("onePress(") - 1)

    def test_add_a_project_takes_one_add_a_second(self) -> None:
        js = page("projects.js")
        self.assertIn("if (adding[thing] === true || Date.now() - (adding[thing] || 0) < ONE_PRESS_MS) return;", js)
        self.assertLess(js.index("adding[thing] = true;"), js.index('post("/api/projects", { name: m.name'))

    def test_a_trails_save_takes_one_save_a_second(self) -> None:
        js = page("trails.js")
        save = js[js.index("function save(reload)"):js.index("function startRecording(")]
        self.assertIn("if (saving === true || Date.now() - saving < ONE_PRESS_MS) return;", save)
        self.assertLess(save.index("saving = true;"), save.index('post("/api/trails", making)'))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
