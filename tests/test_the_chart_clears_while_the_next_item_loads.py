"""Block 43, section 1(i) (his 251; the block-42 check's Finding 12): the chart clears while the next item's history loads.

A still of block 42 showed Glob of Ectoplasm's buy orders and sell listings under Mystic Clover's empty chart - "no price
history recorded for this range yet", "Compass has no prices of it yet" - for a few seconds after the move: nothing
cleared the chart or its sentence on an item change, and drawChart cleared only when the new history landed.  Now
opening an item (and going back to one) empties the chart, its legend, its "no prices" sentence and the unread words at
once, and a history answer for an item no longer open is dropped.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

APP = (Path(__file__).resolve().parents[1] / "compass" / "web" / "app.js").read_text(encoding="utf-8")


def body_of(name: str) -> str:
    start = APP.index(f"function {name}(")
    depth, i = 0, APP.index("{", start)
    for j in range(i, len(APP)):
        depth += {"{": 1, "}": -1}.get(APP[j], 0)
        if depth == 0:
            return APP[start:j + 1]
    raise AssertionError(f"{name} has no end")


class TheChartClearsTests(unittest.TestCase):
    def test_opening_an_item_clears_the_chart_before_it_loads(self) -> None:
        opened = body_of("open")
        self.assertIn("clearChart();", opened)
        self.assertLess(opened.index("clearChart();"), opened.index("loadItem();"))

    def test_going_back_to_an_item_clears_it_too(self) -> None:
        back = next(line for line in APP.splitlines()
                    if 'addEventListener("popstate"' in line and "state.id = e.state.id" in line)
        self.assertLess(back.index("clearChart();"), back.index("loadItem();"))

    def test_the_clearing_empties_the_chart_its_legend_and_its_sentence(self) -> None:
        clearing = body_of("clearChart")
        for words in ("clearRect(0, 0, canvas.width, canvas.height)", 'canvas.dataset.drawnFor = ""',
                      '$("legend").innerHTML = ""', "box.hidden = true", "source.dataset.sources", "hideReading();"):
            self.assertIn(words, clearing)

    def test_an_answer_for_an_item_no_longer_open_is_dropped(self) -> None:
        loading = body_of("loadHistory")
        self.assertIn("var asked = state.id;", loading)
        self.assertRegex(loading, re.escape('if (h.error || asked !== state.id) return;'))
        self.assertLess(loading.index("asked !== state.id"), loading.index("drawChart("))
        self.assertIn("$(\"chart\").dataset.drawnFor = String(asked);", loading)


if __name__ == "__main__":
    unittest.main()
