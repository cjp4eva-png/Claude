"""The Command Center's one quiet line.

"Since you last looked, 23:00: 2 watch conditions met · 1 store change", from
his board of 2026-09-14.  It counts what happened while he was not looking and
does nothing else: nothing sounds, nothing pops up, and each part opens its own
screen.  Since block 13 (section 5e, his "Agreed." of 21 September) the store
part speaks only of what he watches: "nothing new on what you watch in the gem
store", "2 things you watch changed in the gem store", and it opens the Gem store
tab with its "watched" filter on.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import unittest
from pathlib import Path

from compass.screens import command as screen

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
BOARD = Path(r"C:\Users\Alvar\Claude\prompts\mockups\market\CommandCenterLine.html")
AT = "2026-09-14T23:00:00+00:00"


def clock(stamp: str) -> str:
    return f"{_dt.datetime.fromisoformat(stamp).astimezone():%H:%M}"


class TheLineTests(unittest.TestCase):
    def said(self, **kw) -> str:
        line = screen.quiet_line(**kw)
        return f"{line['lead']} " + " · ".join(p["words"] for p in line["parts"])

    def test_with_nothing_to_report_it_says_so_in_his_words(self) -> None:
        self.assertEqual(f"Since you last looked, {clock(AT)}: nothing on your watch list · "
                         "nothing new on what you watch in the gem store", self.said(last_looked=AT))

    def test_with_two_and_one_it_reads_as_the_board_writes_it(self) -> None:
        self.assertEqual(f"Since you last looked, {clock(AT)}: 2 watch conditions met · "
                         "1 thing you watch changed in the gem store", self.said(last_looked=AT, met=2, store=1))

    def test_one_of_each_is_singular(self) -> None:
        self.assertEqual("1 watch condition met", screen.met_words(1))
        self.assertEqual("1 thing you watch changed in the gem store", screen.store_words(1))

    def test_many_of_each_is_plural_and_grouped(self) -> None:
        self.assertEqual("1,204 watch conditions met", screen.met_words(1204))
        self.assertEqual("12 things you watch changed in the gem store", screen.store_words(12))

    def test_a_window_that_has_never_had_it_open_says_that_instead_of_a_time(self) -> None:
        self.assertEqual("Since Compass started: nothing on your watch list · "
                         "nothing new on what you watch in the gem store", self.said())

    def test_each_part_opens_its_own_box(self) -> None:
        parts = screen.quiet_line(last_looked=AT, met=1, store=1)["parts"]
        self.assertEqual(["item:watch-list", "gemstore:watched"], [p["opens"] for p in parts],
                         "the store part opens the Gem store tab with 'watched' on")

    def test_the_note_says_nothing_pops_up(self) -> None:
        # Since block 35 a met watch sounds on the PC he plays on: the note no longer says nothing sounds
        # (block 36, section 3; his approval of these words, 30 September).
        said = screen.quiet_line()["note"]
        self.assertEqual("each part opens its own screen · nothing pops up", said)

    def test_the_screen_carries_it_under_the_intro(self) -> None:
        from compass.projects import ProjectStore

        built = screen.build(ProjectStore([]), {},
                             quiet=screen.quiet_line(last_looked=AT, met=1))
        self.assertEqual("1 watch condition met", built["quiet"]["parts"][0]["words"])

    def test_a_screen_built_without_one_still_has_a_line(self) -> None:
        from compass.projects import ProjectStore

        built = screen.build(ProjectStore([]), {})
        self.assertTrue(built["quiet"]["lead"])
        self.assertFalse(built["quiet"]["anything"])


class TheBoardIsWhereTheWordsCameFromTests(unittest.TestCase):
    def setUp(self) -> None:
        if not BOARD.is_file():
            self.skipTest(f"the board is not on this machine: {BOARD}")
        self.board = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ",
                                                BOARD.read_text(encoding="utf-8")))

    def test_the_empty_words_are_on_the_board(self) -> None:
        # The store part's words are block 13's (5e), not the board's: the board's
        # "no store changes" counted the old box's changes, which went.
        self.assertIn(screen.NOTHING_WATCHED, self.board)
        self.assertIn("no store changes", self.board)
        self.assertEqual("nothing new on what you watch in the gem store", screen.NO_STORE_CHANGES)

    def test_and_so_is_the_note(self) -> None:
        # "each part opens its box on the Market screen" became "each part opens
        # its own screen" (block 13, 5e); the board's "nothing sounds, nothing pops
        # up" lost "nothing sounds" when a met watch began to sound (block 36, 3).
        self.assertIn("each part opens its box on the Market screen", self.board)
        self.assertIn("nothing sounds, nothing pops up", self.board)
        self.assertTrue(screen.QUIET_NOTE.endswith("nothing pops up"))
        self.assertNotIn("nothing sounds", screen.QUIET_NOTE)

    def test_and_the_shape_of_the_lead(self) -> None:
        self.assertIn("Since you last looked,", self.board)


class WhereTheMomentIsKeptTests(unittest.TestCase):
    """"Last looked" is a fact about this window, kept in the window's own folder."""

    def test_the_file_is_the_one_the_block_names(self) -> None:
        from compass.server import AppState

        self.assertEqual("last-looked.json", AppState.LAST_LOOKED)

    def test_the_path_is_under_the_windows_own_folder(self) -> None:
        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        state = AppState.__new__(AppState)
        state.settings = make_settings(temp_root())
        path = state.last_looked_path()
        self.assertEqual("window", path.parent.name)
        self.assertEqual("last-looked.json", path.name)

    def test_a_moment_written_is_read_back(self) -> None:
        import threading

        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        state = AppState.__new__(AppState)
        state.settings = make_settings(temp_root())
        state.log = type("L", (), {"debug": lambda *a, **k: None})()
        self.assertEqual("", state.last_looked(), "a window that has never had it open")
        state._looked_now()
        self.assertTrue(state.last_looked())
        said = json.loads(state.last_looked_path().read_text(encoding="utf-8"))
        self.assertIn("Command Center", said["what"])


class TheWindowDrawsItTests(unittest.TestCase):
    def test_the_command_screen_has_a_place_for_it(self) -> None:
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="cc-quiet"', markup)

    def test_it_is_drawn_from_the_payload_and_not_typed_into_the_page(self) -> None:
        said = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertIn("function renderQuiet", said)
        self.assertIn("renderQuiet(d.quiet)", said)
        at = said.index("function renderQuiet")
        body = said[at:said.index(chr(10) + "  function ", at + 10)]
        # Every word of it comes down in the payload; the file arranges them and
        # writes none of its own.  (The comment above it quotes the board, which
        # is why this looks at the body and not the whole file.)
        self.assertIn("quiet.lead", body)
        self.assertIn("part.words", body)
        self.assertIn("quiet.note", body)
        for typed in ("Since you last looked", "watch condition", "store change"):
            self.assertNotIn(typed, body, typed)

    def test_a_part_opens_its_own_screen(self) -> None:
        said = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertIn("window.compassMarket.open(opens)", said)
        self.assertIn("window.compassGemStore.open({ filter:", said)
        market = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertIn("function open(lights)", market)
        self.assertIn('classList.add("lit")', market)

    def test_nothing_about_it_sounds_or_pops_up(self) -> None:
        said = (WEB / "command.js").read_text(encoding="utf-8")
        at = said.index("function renderQuiet")
        body = said[at:said.index(chr(10) + "  function ", at + 10)]
        for noisy in ("Audio", "alert(", "showModal", "play("):
            self.assertNotIn(noisy, body, noisy)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
