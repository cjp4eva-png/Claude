"""The Command Center's Appointments box and its checklist share their columns (block 42, section 1(d); the block-41
check's Finding 9 = question 231).

The facts of 2 October at 2000 x 1090: the Appointments box's 150px state column wrapped "next at 11:00, every 3
hours" over two lines, and since block 41's one grid for the checklist's three lists (1g, its second part) the
checklist's third column started at x 554 where the box's started at x 439.  Now ONE rule lays out both boxes, the
name column and the gap are tokens, and the state column is ONE variable that command.js sets to the widest state
either box draws (never narrower than its least, a token too): every state on one line, both boxes' columns at the
same x.  The served window's still is the truth on the page; these hold the one rule and the one variable."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


class TheOneRule(unittest.TestCase):
    def setUp(self) -> None:
        self.css = (WEB / "app.css").read_text(encoding="utf-8")
        self.tokens = (WEB / "tokens.css").read_text(encoding="utf-8")
        self.js = (WEB / "command.js").read_text(encoding="utf-8")

    def test_one_rule_lays_out_both_boxes(self) -> None:
        rule = re.search(r"#cc-appts,#cc-check-lists\{([^}]*)\}", self.css)
        self.assertIsNotNone(rule, "one rule for both grids")
        body = re.sub(r"\s+", "", rule.group(1))
        self.assertEqual("display:grid;grid-template-columns:var(--cc-name)var(--cc-state)minmax(0,1fr);"
                         "column-gap:var(--cc-gap)", body)
        # Neither box carries a grid of its own any more.
        self.assertEqual(1, len(re.findall(r"#cc-check-lists\{", self.css)) + len(re.findall(r"[,{]#cc-appts\{", self.css)),
                         "the one shared rule only")

    def test_every_row_of_both_is_a_subgrid_and_every_state_stands_on_one_line(self) -> None:
        self.assertIn("#cc-appts>.check,#cc-game-rows>.check,#cc-your-rows>.check,#cc-parking>.check"
                      "{display:grid;grid-template-columns:subgrid;", self.css)
        self.assertIn("#cc-appts>.check>.state,#cc-game-rows .state,#cc-your-rows .state,#cc-parking>.check .state"
                      "{white-space:nowrap}", self.css)
        self.assertIn("#cc-appts>*,", self.css, "the box's notes and headings span the whole row")

    def test_the_widths_are_tokens_not_literals(self) -> None:
        for token in ("--cc-name: 228px;", "--cc-gap: 12px;", "--cc-state-least: 150px;",
                      "--cc-state: var(--cc-state-least);"):
            self.assertIn(token, self.tokens, token)
        rule = re.search(r"#cc-appts,#cc-check-lists\{([^}]*)\}", self.css).group(1)
        self.assertNotRegex(rule, r"\d+px", "no width literal in the shared rule")

    def test_the_state_column_is_measured_whenever_a_box_is_drawn_or_shown(self) -> None:
        self.assertIn("function shareTheColumns()", self.js)
        self.assertIn('screen.style.setProperty("--cc-state", widest + "px");', self.js)
        self.assertIn('"#cc-appts > .check > .state, #cc-check-lists .check > .state"', self.js)
        self.assertIn('getPropertyValue("--cc-state-least")', self.js)
        drawn = self.js.split("renderChecklist(d);\n", 1)[1].split("\n", 3)
        self.assertIn("shareTheColumns();", "\n".join(drawn[:3]), "after both boxes are drawn")
        self.assertIn("if (state.showing) shareTheColumns();", self.js, "and when the Command Center is shown")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
