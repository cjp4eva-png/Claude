"""The plan's notes are drawn under the table (block 52, section 1; question 380 of 7 Oct, the block-51 report's
Finding 1).

A plan's notes - "4 steps are paid in something other than gold, so 'left to spend' has no gold figure" (block 51,
section 2), the unmeasured play time, a walk that could not finish - reached the printed plan and the window's data,
and the Projects page drew none of them: under the table his Obsidian Light Pants showed only "Blocked steps say what
unblocks them.  Time gates count days across the whole plan: 2 days left, set by Pouch of Stardust."  Now the notes
are drawn under that sentence, one line each, in the plan's order, muted as it is: every note the plan carries and
only those, and a plan with no notes draws nothing more.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass.graph import Graph
from compass.projects import Project, ProjectStore, plan_all
from compass.screens import projects as screen

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"
TWO = ["4 steps are paid in something other than gold, so 'left to spend' has no gold figure",
       "1 step is open-ended earning and your own pace has not been measured yet, so no time is shown for it"]


def _render_plan() -> str:
    """The page's renderPlan, its body alone."""
    page = (WEB / "projects.js").read_text(encoding="utf-8")
    found = re.search(r"function renderPlan\(d\) \{(.*?)\n  \}\n", page, re.S)
    assert found, "renderPlan is in projects.js"
    return found.group(1)


class TheWindowsDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        self.store = ProjectStore([Project(name="Aurora", item_id=5, started_at="2026-02-01T00:00:00+00:00")])
        self.plans, self.reservations = plan_all(self.store, graph=Graph(ref, market))

    def test_a_plan_with_two_notes_serves_both_in_its_order(self) -> None:
        self.plans["Aurora"].notes[:] = list(TWO)
        said = screen.build(self.store, self.plans, self.reservations, []).to_dict()
        self.assertEqual(TWO, said["notes"])

    def test_a_plan_with_none_serves_none(self) -> None:
        self.plans["Aurora"].notes[:] = []
        self.assertEqual([], screen.build(self.store, self.plans, self.reservations, []).to_dict()["notes"])


class ThePageTests(unittest.TestCase):
    def test_the_notes_are_drawn_after_the_gates_sentence_one_line_each(self) -> None:
        body = _render_plan()
        footnote = body.index('foot.textContent = d.footnote || "";')
        notes = body.index('(d.notes || []).forEach(function (note) { foot.appendChild(el("div", "plannote", note)); });')
        self.assertLess(footnote, notes, "the gates sentence first, then the notes under it")
        self.assertIn('var foot = $("plan-foot");', body)

    def test_the_notes_are_words_never_markup(self) -> None:
        page = (WEB / "projects.js").read_text(encoding="utf-8")
        self.assertIn("if (text !== undefined && text !== null) e.textContent = text;", page, "el() sets text")

    def test_they_are_muted_as_the_gates_sentence_is(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".planfoot{color:var(--muted);font-size:12px;padding:10px 10px 0}", css)
        self.assertIn(".planfoot .plannote{padding-top:4px}", css, "inside the footnote: its colour and size")

    def test_the_empty_screen_clears_them_with_the_footnote(self) -> None:
        page = (WEB / "projects.js").read_text(encoding="utf-8")
        self.assertIn('$("plan-foot").textContent = "";', page, "textContent takes the note lines away too")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
