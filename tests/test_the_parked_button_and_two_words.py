"""The parked button's look, and two words in the code (block 56, section 6; his 418 and 420; the block-55 report's
Finding 2, the check's Findings 7 and 11).

"parked · take it off" had no look of its own (no ".btn.on" rule: it drew as the blue "park here") and wrapped to two
lines, 56 px high, in its 130 px column.  Now ".btn.on" wears the quiet button's look and the column is as wide as the
words on one line - measured by the page, never a fixed guess.  AccountState.for_this_pc's description no longer names
the health window among its readers, and the plan truths' skip says the real reason when his projects list is empty.
"""

from __future__ import annotations

import argparse
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.account import AccountState

import tests.test_plan_truths as truths

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


class TheParkedButtonTests(unittest.TestCase):
    def test_the_parked_look_is_the_quiet_look(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".btn.quiet,.btn.on{background:none;color:var(--accent)}", css)
        rules = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        self.assertEqual(1, len(re.findall(r"\.btn\.on\b", rules)), "one rule, the quiet one's")

    def test_the_park_column_is_measured_not_guessed(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".srow .s-park{flex:0 0 var(--s-park,max-content);text-align:right}", css)
        self.assertIn(".srow .s-park .btn{white-space:nowrap}", css)
        self.assertNotIn(".srow .s-park{flex:0 0 130px", css)
        js = (WEB / "command.js").read_text(encoding="utf-8")
        fit = js[js.index("function fitTheParkColumn("):]
        fit = fit[:fit.index("\n  }\n") + 4]
        self.assertIn('el("button", "btn small on", (p.actions || {}).parked || "")', fit)
        self.assertIn('table.style.setProperty("--s-park", wide + "px")', fit)
        share = js[js.index("function shareTheColumns("):js.index("function fitTheParkColumn(")]
        self.assertIn("fitTheParkColumn();", share, "measured whenever the columns are")


class TwoWordsTests(unittest.TestCase):
    def test_for_this_pc_names_its_real_readers(self) -> None:
        said = AccountState.for_this_pc.__doc__ or ""
        self.assertIn("The health window is not one of them", said)
        self.assertNotIn("the door, the health window and the check", said)

    def test_the_skip_says_his_projects_list_is_empty(self) -> None:
        world = SimpleNamespace(graph=SimpleNamespace(account=object(), reference=SimpleNamespace(items={1: "x"})),
                                store=SimpleNamespace(projects=[]))
        with mock.patch("compass.cli._project_world", lambda args: world), \
                mock.patch.dict("os.environ", {"GW2_CONFIG": "set by this test"}):
            self.assertEqual((None, None, None), truths._build_the_real_plans())
        self.assertEqual("his projects list is empty, so no plan to check", truths.WHY_NONE)

    def test_no_data_still_says_so(self) -> None:
        world = SimpleNamespace(graph=SimpleNamespace(account=None, reference=SimpleNamespace(items={})),
                                store=SimpleNamespace(projects=[]))
        with mock.patch("compass.cli._project_world", lambda args: world), \
                mock.patch.dict("os.environ", {"GW2_CONFIG": "set by this test"}):
            self.assertEqual((None, None, None), truths._build_the_real_plans())
        self.assertEqual("the real reference data and account snapshot are not on this machine", truths.WHY_NONE)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
