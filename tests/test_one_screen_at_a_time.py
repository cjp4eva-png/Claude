"""One function shows a screen and hides every other one.

Every module used to keep its own list of what to hide, and every list was
missing something.  The Item screen showed on top of the Command Center
(prompt 9, 8b).  Then, with that fixed, the Projects screen came back on top of
the Market screen when its plans arrived a hundred seconds after he had left
it - projects.js hid six screens and had never heard of the Market - and the
next search pick opened the watch form on the Market screen underneath
Projects.  Two screens at once, twice, in two different places.

So there is one list, in one place, and every screen's open, working and render
path goes through it.  And an answer that arrives for a screen he has left
renders into that hidden screen without showing it.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"

#: Every screen the window has, and the nav button that marks it.
SCREENS = ("command", "item", "market", "gemstore", "projects", "drops", "settings")
MODULES = ("market.js", "gemstore.js", "drops.js", "alerts.js", "command.js", "projects.js")


def read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


class OneFunctionOwnsItTests(unittest.TestCase):
    def test_app_js_has_it_and_it_knows_every_screen(self) -> None:
        said = read("app.js")
        self.assertIn("function showScreen(name)", said)
        listed = said[said.index("var SCREENS"):said.index("var NAV_OF")]
        for screen in SCREENS + ("welcome", "loading"):
            self.assertIn(f'"{screen}"', listed, screen)

    def test_it_marks_the_nav_and_clears_every_other(self) -> None:
        said = read("app.js")
        body = said[said.index("function showScreen"):said.index("function whichScreen")]
        self.assertIn('button.classList.remove("on")', body)
        self.assertIn('mark.classList.add("on")', body)

    def test_it_tells_the_modules_that_keep_their_own_state(self) -> None:
        said = read("app.js")
        body = said[said.index("function showScreen"):said.index("function whichScreen")]
        for module in ("compassCommand", "compassMarket", "compassGemStore", "compassDrops", "compassAlerts"):
            self.assertIn(module, body, module)
        self.assertIn("module.shown(name)", body)

    def test_every_module_is_told_rather_than_guessing(self) -> None:
        for name in ("market.js", "gemstore.js", "drops.js", "alerts.js", "command.js"):
            self.assertIn("function shown(name)", read(name), name)

    def test_it_is_handed_out_for_the_other_modules_to_use(self) -> None:
        # Block 13, section 1d: and the address that names each screen.
        self.assertIn("window.compassScreens = { show: showScreen, showing: whichScreen, "
                      "screenOfAddress: screenOfAddress };", read("app.js"))


class NoModuleKeepsItsOwnListTests(unittest.TestCase):
    """A module with its own list of what to hide is a list that will be
    missing something; both faults were exactly that."""

    def test_no_module_hides_another_screen_by_name(self) -> None:
        for name in MODULES:
            said = read(name)
            for screen in SCREENS:
                self.assertNotIn(f'$("{screen}").hidden', said, f"{name} hides #{screen}")

    def test_no_module_clears_another_screens_nav_mark(self) -> None:
        for name in MODULES:
            said = read(name)
            for screen in SCREENS:
                self.assertNotIn(f'$("nav-{screen}").classList.remove', said,
                                 f"{name} unmarks nav-{screen}")

    def test_no_module_calls_another_ones_show(self) -> None:
        for name in MODULES + ("app.js",):
            said = read(name)
            for module in ("compassCommand", "compassMarket", "compassGemStore", "compassDrops",
                           "compassAlerts", "compassProjects"):
                self.assertNotIn(f"{module}.show(", said, f"{name} -> {module}.show")

    def test_projects_working_no_longer_shows_its_own_screen(self) -> None:
        """A plan that arrives a minute later must not take the screen he
        moved to.  This is the one that did."""
        said = read("projects.js")
        body = said[said.index("function working(on)"):said.index("function reload()")]
        self.assertNotIn('$("projects").hidden', body)
        self.assertNotIn('classList.add("on")', body)
        self.assertIn('$("proj-working").hidden = !on', body)


class ALateAnswerNeverTakesTheScreenTests(unittest.TestCase):
    def test_the_item_screen_renders_hidden_rather_than_showing_itself(self) -> None:
        said = read("app.js")
        body = said[said.index("function render(d)"):said.index("function renderWhereYouGotIt")]
        self.assertIn('whichScreen() === "item"', body)
        self.assertIn("showScreen(\"item\")", body)

    def test_the_command_centers_reload_only_renders(self) -> None:
        said = read("command.js")
        body = said[said.index("function reload()"):said.index("function open()")]
        self.assertNotIn("showScreen", body)
        self.assertNotIn("compassScreens.show", body)

    def test_the_projects_reload_only_renders(self) -> None:
        said = read("projects.js")
        body = said[said.index("function reload()"):said.index("function refreshAccount")]
        self.assertNotIn("compassScreens.show", body)


class AndItDoesNotRenameTheWindowEitherTests(unittest.TestCase):
    """The plan arrived, rendered into its hidden screen - and renamed the
    window to "Conflux - Projects".  Seen while testing this very section."""

    def test_the_projects_screen_only_titles_itself_while_it_is_shown(self) -> None:
        said = read("projects.js")
        at = said.index("document.title = (d.header.name")
        self.assertIn('compassScreens.showing() === "projects"', said[at - 200:at])

    def test_and_so_does_the_item_screen(self) -> None:
        said = read("app.js")
        at = said.index('document.title = it.name')
        self.assertIn('whichScreen() === "item"', said[at - 200:at])


class TheSearchBoxDoesOneThingTests(unittest.TestCase):
    """His decision, 15 September: on every screen a pick opens the item.  The
    only door onto the watch list is the Item screen's own button."""

    def test_the_second_door_is_gone(self) -> None:
        self.assertNotIn("wantsSearch", read("market.js"))
        self.assertNotIn("wantsSearch", read("app.js"))

    def test_a_pick_shows_the_item_screen_and_nothing_else(self) -> None:
        said = read("app.js")
        start = said.index("function open(id, push)")
        body = said[start:said.index("window.addEventListener(\"popstate\"", start)]
        self.assertIn('showScreen("item")', body)

    def test_the_one_door_is_still_the_item_screens_button(self) -> None:
        self.assertIn('id="watch-this"', (WEB / "index.html").read_text(encoding="utf-8"))
        self.assertIn("openFormForItem", read("market.js"))
        self.assertIn("compassMarket.openFormForItem", read("app.js"))

    def test_the_list_says_how_to_get_there(self) -> None:
        """The Market's watch box said how to get onto the list; the list lives on the Item tab since
        block 34 (section 5), and with nothing on it it says the same two doors."""
        from compass.screens.watches import LIST_EMPTY, LIST_SUBLINE

        self.assertIn("open an item and press Watch this item", LIST_EMPTY)
        self.assertIn("edit them on the Settings tab", LIST_SUBLINE)
        self.assertNotIn("or search one above", LIST_EMPTY)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
