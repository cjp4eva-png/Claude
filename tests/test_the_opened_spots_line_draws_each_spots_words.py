"""The opened "loot your parked spots" line draws each spot's item words (block 60, section 1; his 440; the block-59
report's Finding 1).

Since block 59 each row behind that line carries in its "how" the very words of Your list's row, but the opened line
drew each row as its step, "1 needed, 0 held" and its worth - never the "how" - so the words reached no screen.  Now
that line alone says so (``behind_words``) and command.js draws one muted line under each spot row, in Your list's
own "detail" class; every other Do next line's opened rows are unchanged.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root
from tests.test_a_bags_spot_names_the_item_the_bags_watch import NOW, OWN, SPOTS

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


class TheLineSaysItDrawsItsWords(unittest.TestCase):
    def test_only_the_spots_line_says_so(self) -> None:
        mine = Mine(path=Mine.file(temp_root() / "state"))
        for spot in SPOTS.values():
            mine.add(spot.what, kind=command.PARKING_KIND, cadence="daily")
        built = command.build(ProjectStore([]), {}, mine=mine, spots=SPOTS, archive=None, now=NOW, own=OWN)
        actions = built["do_next"]["actions"]
        looting = [a for a in actions if a["step"] == command.LOOT_YOUR_SPOTS]
        self.assertEqual(1, len(looting))
        self.assertTrue(looting[0]["behind_words"])
        self.assertTrue(all(row["how"] for row in looting[0]["behind"]), "every spot row has its words")
        for a in actions:
            if a["step"] != command.LOOT_YOUR_SPOTS:
                self.assertFalse(a["behind_words"], a["what"])

    def test_a_plan_line_does_not(self) -> None:
        line = command.Action(number=1, project="p", priority="High", what="w", time="t", marked="m", step="a step",
                              behind=[{"step": "s", "need": 1, "have": 0, "get": "", "how": "some how"}])
        self.assertFalse(line.to_dict()["behind_words"])


class ThePageDrawsThem(unittest.TestCase):
    def setUp(self) -> None:
        text = (WEB / "command.js").read_text(encoding="utf-8")
        start = text.index("function showBehind(")
        self.fold = text[start:text.index("\n  }\n", start)]

    def test_the_fold_draws_how_only_behind_the_flag(self) -> None:
        self.assertIn('if (a.behind_words && b.how) box.appendChild(el("div", "detail", b.how));', self.fold)
        self.assertEqual(1, len(re.findall(r"\bb\.how\b", self.fold.replace("&& b.how)", ""))),
                         "b.how drawn in one place only")

    def test_the_line_is_muted(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".ccbehind .detail{color:var(--muted)", css)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
