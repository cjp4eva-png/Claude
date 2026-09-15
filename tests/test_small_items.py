"""The small items from the night of 14 September.

Each one is small on its own and each one was seen on the real window; they are
kept together because they were decided together.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


def markup() -> str:
    return (WEB / "index.html").read_text(encoding="utf-8")


class TheItemScreensFirstTabTests(unittest.TestCase):
    """(a) It was called "Market", which is now a screen of its own.

    Two things called Market, one a tab inside an item and one a screen in the
    nav, is the kind of name that costs him a second every time he reads it.
    """

    def test_the_tab_reads_item_prices(self) -> None:
        found = re.search(r'<button[^>]*data-tab="item-prices"[^>]*>([^<]*)</button>', markup())
        self.assertIsNotNone(found, "the first tab of the Item screen")
        self.assertEqual("Item Prices", found.group(1))

    def test_nothing_on_the_item_screen_is_still_called_market(self) -> None:
        """Its tab, its section and the address the window keeps for it."""
        said = markup()
        self.assertNotIn('data-tab="market"', said)
        self.assertIn('<section class="tab" data-tab="item-prices">', said)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('tab: "item-prices"', app)
        self.assertNotIn('tab: "market"', app)
        self.assertNotIn('state.tab === "market"', app)

    def test_the_other_three_tabs_are_untouched(self) -> None:
        said = markup()
        for tab, words in (("trades", "My trades"), ("position", "My position"),
                           ("getmore", "Get more")):
            self.assertIn(f'<button type="button" data-tab="{tab}">{words}</button>', said, tab)

    def test_the_market_screen_still_has_its_own_button(self) -> None:
        """The nav's Market is the screen, and it keeps the name."""
        self.assertIn('id="nav-market"', markup())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
