"""The Market screen: three boxes, in the owner's order, in his own words.

Every heading and every subline on it comes off his board of 2026-09-14
(prompts/mockups/market/Market.png and the HTML beside it).  The board is
binding, so these tests hold the screen to it word for word: a screen that
drifts from the board is a screen he has to read twice.
"""

from __future__ import annotations

import datetime as _dt
import re
import unittest
from pathlib import Path

from compass.screens import market as screen

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
BOARD = Path(r"C:\Users\Alvar\Claude\prompts\mockups\market\Market.html")

PRICES_AT = "2026-09-14T22:55:00+00:00"
BOOK_AT = "2026-09-14T22:50:00+00:00"
NOW = _dt.datetime(2026, 9, 14, 22, 58, tzinfo=_dt.timezone.utc)


class TheThreeBoxesAreTheBoardsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.built = screen.build(prices_at=PRICES_AT, book_at=BOOK_AT, now=NOW)

    def test_three_boxes_in_his_order(self) -> None:
        self.assertEqual(["watch", "flips", "gems"], [b["key"] for b in self.built["boxes"]])

    def test_the_headings_are_his(self) -> None:
        self.assertEqual(["Your watch list", "Worth flipping now",
                          "What changed in the gem store"],
                         [b["title"] for b in self.built["boxes"]])

    def test_there_is_no_rare_items_box(self) -> None:
        """He took it out."""
        said = " ".join(str(b) for b in self.built["boxes"]).lower()
        self.assertNotIn("rare item", said)

    def test_the_watch_list_subline_is_his(self) -> None:
        """The board said "or search one above"; the owner took that door out on
        15 September, so the subline says the one way on and how to walk it."""
        self.assertEqual(
            "items you named with a condition · met rows first · watch an item from its own "
            "screen: search it above, open it, press Watch this item · a plain price, what you "
            "paid plus a margin, or enough buy orders to sell N units above your break-even",
            self.built["boxes"][0]["subline"])

    def test_the_flips_subline_is_his(self) -> None:
        self.assertEqual(
            "buy low, sell high, only where the market can take it: real buy orders and real "
            "listings on both sides, and real movement · fees taken out · buy at = one copper "
            "over the highest buy order, sell at = one copper under the lowest listing",
            self.built["boxes"][1]["subline"])

    def test_the_gem_store_note_is_his(self) -> None:
        # Block 13, section 4: "yours?" answers for every kind of unlock now, and
        # "cannot tell" left the store.
        self.assertEqual(
            '"Yours?" comes from your account as the recorder last read it. For things that are '
            'used up nothing can tell, and the cell stays empty.',
            self.built["boxes"][2]["note"])

    def test_the_title_is_the_one_word(self) -> None:
        self.assertEqual("Market", self.built["title"])


class TheIntroLineTests(unittest.TestCase):
    def test_it_names_both_reads_on_his_own_clock(self) -> None:
        said = screen.intro(PRICES_AT, BOOK_AT)
        prices = f"{_dt.datetime.fromisoformat(PRICES_AT).astimezone():%H:%M}"
        book = f"{_dt.datetime.fromisoformat(BOOK_AT).astimezone():%H:%M}"
        self.assertEqual(
            f"where the opportunities are · prices from {prices}, the full book from {book} · "
            "nothing here sounds or pops up: a list to read when you sit down", said)

    def test_the_book_is_said_separately_because_it_is_a_different_read(self) -> None:
        """The API serves the book on a schedule of its own: 5-minute reads of
        commerce/listings came back identical four times while commerce/prices
        moved the lowest listing five times."""
        said = screen.intro(PRICES_AT, BOOK_AT)
        self.assertEqual(2, len(set(re.findall(r"\d\d:\d\d", said))),
                         "one time for two different reads")

    def test_with_nothing_recorded_it_says_so_rather_than_inventing_a_time(self) -> None:
        said = screen.intro("", "")
        self.assertIn("nothing recorded yet", said)
        self.assertEqual([], re.findall(r"\d\d:\d\d", said))

    def test_one_read_missing_says_which(self) -> None:
        self.assertIn("the full book from no read yet", screen.intro(PRICES_AT, ""))

    def test_nothing_on_this_screen_sounds_or_pops_up_and_it_says_so(self) -> None:
        self.assertIn("nothing here sounds or pops up", screen.intro(PRICES_AT, BOOK_AT))


class EveryFigureCarriesItsAgeTests(unittest.TestCase):
    def test_the_two_reads_carry_their_own_ages(self) -> None:
        built = screen.build(prices_at=PRICES_AT, book_at=BOOK_AT, now=NOW)
        self.assertEqual("3 min ago", built["prices_read"])
        self.assertEqual("8 min ago", built["book_read"])

    def test_a_read_that_never_happened_says_that(self) -> None:
        built = screen.build(prices_at="", book_at="", now=NOW)
        self.assertEqual("not recorded", built["prices_read"])
        self.assertEqual("not recorded", built["book_read"])


class TheGemStoreSublineTests(unittest.TestCase):
    def test_it_carries_the_exchange_rate_and_when_it_was_read(self) -> None:
        said = screen.gem_subline("100 gems = 40g 00s 00c", "2026-09-14T22:56:00+00:00")
        clock = f"{_dt.datetime.fromisoformat('2026-09-14T22:56:00+00:00').astimezone():%H:%M}"
        self.assertEqual("new · back after a while · price down · sale ends · last 30 days, "
                         f"newest first · 100 gems = 40g 00s 00c at today's rate ({clock})", said)

    def test_with_no_rate_it_leaves_the_clause_out_rather_than_guessing(self) -> None:
        self.assertEqual("new · back after a while · price down · sale ends · last 30 days, "
                         "newest first", screen.gem_subline())


class TheScreenIsWiredIntoTheWindowTests(unittest.TestCase):
    def test_the_nav_button_opens_it(self) -> None:
        said = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertIn('$("nav-market").addEventListener("click"', said)
        self.assertIn('window.compassScreens.show("market")', said)

    def test_it_keeps_no_list_of_its_own_about_what_to_hide(self) -> None:
        """One function shows a screen and hides every other; a module with its
        own list is a list that will be missing something."""
        said = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertNotIn('$("nav-command").classList', said)
        self.assertNotIn("compassCommand.show", said)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        for screen in ("command", "item", "market", "projects", "drops", "settings", "welcome",
                       "loading"):
            self.assertIn(f'"{screen}"', app[app.index("var SCREENS"):app.index("var NAV_OF")],
                          screen)

    def test_the_server_answers_for_it(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        self.assertIn('path == "/api/market"', said)
        self.assertIn("state.market_screen()", said)

    def test_no_colour_literal_came_in_with_it(self) -> None:
        colour = re.compile(r"rgba?\(|#[0-9a-fA-F]{3,8}")
        for name in ("market.js", "app.css"):
            for number, line in enumerate((WEB / name).read_text(encoding="utf-8").splitlines(), 1):
                self.assertIsNone(colour.search(line), f"{name}:{number}: {line.strip()}")


class TheBoardIsWhereTheWordsCameFromTests(unittest.TestCase):
    """Read off the board itself, so a change to either shows up here."""

    def setUp(self) -> None:
        if not BOARD.is_file():
            self.skipTest(f"the board is not on this machine: {BOARD}")
        self.board = BOARD.read_text(encoding="utf-8")

    def text(self, said: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", said)).strip()

    def test_every_heading_is_on_the_board(self) -> None:
        for title in (screen.WATCH_TITLE, screen.FLIPS_TITLE, screen.GEMS_TITLE):
            self.assertIn(title, self.board, title)

    def test_the_flips_subline_is_the_boards_word_for_word(self) -> None:
        self.assertIn(self.text(screen.FLIPS_SUB), self.text(self.board))

    def test_the_watch_sublines_one_changed_clause_is_the_only_change(self) -> None:
        """The owner changed one clause of it on 15 September and nothing else."""
        was = ("watch an item from its own screen, or search one above")
        now = ("watch an item from its own screen: search it above, open it, press "
               "Watch this item")
        self.assertIn(self.text(was), self.text(self.board), "the board's clause")
        self.assertNotIn(was, screen.WATCH_SUB)
        self.assertIn(now, screen.WATCH_SUB)
        self.assertEqual(self.text(screen.WATCH_SUB.replace(now, was)),
                         self.text([line for line in self.board.splitlines()
                                    if "items you named with a condition" in line][0]
                                   .replace("<div class=\"subline\">", "")
                                   .replace("</div>", "")))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
