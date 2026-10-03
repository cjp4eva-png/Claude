"""Block 45, section 1(b) (his 283 and 285; the check of block 44, T47): the Command Center's map box has room for
every line it holds - the map's name, the way, "every waypoint here is yours", his position, the timed row, the pin
and the trails.  Its room of 76 px showed two of them, cut the third's checkbox in half and scrolled the rest; the
check measured 246 px of lines, 278 with a trails line.  The page's own measure of the room is the truth on a served
window (prompts\\block-45-runs); this holds the rule in the stylesheet: no fixed height, nothing scrolled or cut."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parent.parent / "compass" / "web" / "app.css").read_text(encoding="utf-8")


def rule(selector: str) -> str:
    found = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert found is not None, selector
    return found.group(1)


class TheMapBoxHoldsEveryLineTests(unittest.TestCase):
    def test_the_room_for_lines_holds_the_full_set_and_never_scrolls_or_cuts(self) -> None:
        room = rule(".rightcol > .panel.map .maplines")
        self.assertIn("min-height:296px", room.replace(" ", ""))
        self.assertIn("overflow:visible", room.replace(" ", ""))
        self.assertNotRegex(room, r"(^|;)\s*height\s*:", "no fixed height: a map with more lines grows the box")
        self.assertNotIn("auto", room, "nothing scrolls")

    def test_the_box_keeps_its_width_and_the_gauges_give_up_the_space(self) -> None:
        self.assertIn("grid-template-columns:minmax(0,1fr) 380px", rule(".cols").replace(", ", ","))
        self.assertIn("flex:1 1 auto", rule(".rightcol > .panel.gauges"))
        self.assertIn("flex:0 0 auto", rule(".rightcol > .panel.map"))


if __name__ == "__main__":
    unittest.main()
