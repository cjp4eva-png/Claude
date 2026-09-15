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


class ASearchPickShowsOnlyTheItemScreenTests(unittest.TestCase):
    """(b) It used to show the item on top of whatever was already there.

    ``open(id)`` showed ``#item`` and hid nothing, so a pick from the Command
    Center left both sections on the page with the nav still marking Command
    Center.  Seen on 89bf084.  The screens are put away in one place now, and
    both doors into the Item screen go through it.
    """

    #: Every screen the window can be on when he picks something from the
    #: search box, and the nav button that marks it.
    SCREENS = ("command", "projects", "market", "drops", "settings")

    def app(self) -> str:
        return (WEB / "app.js").read_text(encoding="utf-8")

    def body_of(self, start: str, end: str) -> str:
        said = self.app()
        at = said.index(start)
        return said[at:said.index(chr(10) + end, at)]

    def only(self) -> str:
        return self.body_of("function onlyTheItemScreen()", "  }")

    def test_the_search_pick_puts_the_other_screens_away(self) -> None:
        body = self.body_of("function open(id, push)", "  }")
        self.assertIn("onlyTheItemScreen();", body,
                      "a pick from the search box still leaves the old screen showing")

    def test_the_item_nav_button_goes_through_the_same_door(self) -> None:
        body = self.body_of('$("nav-item").addEventListener', "  });")
        self.assertIn("onlyTheItemScreen();", body)

    def test_every_screen_is_hidden_and_every_other_nav_mark_cleared(self) -> None:
        said = self.app()
        for screen in self.SCREENS:
            self.assertIn(f'"{screen}"', said[said.index("var OTHER_SCREENS"):
                                              said.index("function onlyTheItemScreen")], screen)
            self.assertIn(f'"nav-{screen}"', said[said.index("var OTHER_NAV"):
                                                  said.index("function onlyTheItemScreen")], screen)
        self.assertIn("welcome", said[said.index("var OTHER_SCREENS"):
                                      said.index("var OTHER_NAV")])

    def test_and_the_item_is_the_one_marked(self) -> None:
        self.assertIn('$("nav-item").classList.add("on")', self.only())

    def test_the_screens_that_keep_state_are_told_not_only_hidden(self) -> None:
        """A screen hidden behind its own back goes on thinking it is open."""
        body = self.only()
        for module in ("compassCommand", "compassDrops", "compassMarket"):
            self.assertIn(f"window.{module}.show(false)", body, module)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
