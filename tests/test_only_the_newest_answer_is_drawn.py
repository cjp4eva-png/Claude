"""Only the newest answer is drawn (block 56, section 2; the block-55 check's Finding 9; his 414).

The Command Center's reload drew whatever answer arrived last: after a park and a deliberate second press 1.5 s later,
the first reload's answer came back at 45.6 s, after the second's, and was drawn last - the button read "parked · take
it off" for a spot no longer on his list.  Now every reload carries a number and an answer is drawn only when it answers
the newest ask; an older one is dropped.  The same on every screen that asks again after a press: the Projects screen,
the Item screen and its Get more, Settings, the Market and his watch list.  The Drops tab, Returns and the gem store
already did so; the map panel and the map window keep one ask at a time, so no older answer can follow a newer one.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


def page(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def body_of(source: str, name: str) -> str:
    """The text of ``function name(...) { ... }`` up to its closing brace at the same indent."""
    match = re.search(r"^( *)function " + re.escape(name) + r"\(.*?\n\1\}", source, flags=re.S | re.M)
    assert match, name
    return match.group(0)


#: page, function, its counter: every reload that a press asks for.
GUARDED = [("command.js", "reload", "asked"), ("projects.js", "reload", "asked"), ("app.js", "loadItem", "itemAsked"),
           ("app.js", "loadGetMore", "getMoreAsked"), ("alerts.js", "load", "settingsAsked"),
           ("market.js", "load", "asked"), ("market.js", "loadList", "listAsked"),
           # Guarded before this block, kept so.
           ("drops.js", "load", "state.asked"), ("returns.js", "load", "state.asked"), ("gemstore.js", "load", "state.asked")]


class OnlyTheNewestTests(unittest.TestCase):
    def test_every_reload_after_a_press_numbers_its_ask_and_drops_an_older_answer(self) -> None:
        for name, function, counter in GUARDED:
            with self.subTest(page=name, function=function):
                said = body_of(page(name), function)
                take = re.search(r"var (mine|asked) = \+\+" + re.escape(counter) + ";", said)
                self.assertIsNotNone(take, f"{name} {function}: no numbered ask")
                mine = take.group(1)
                # The first thing the answer does is compare its number with the newest.
                answer = said[take.end():]
                self.assertRegex(answer, r"\.then\(function \(\w+\) \{\s*(if \(state\.calling === calling\) state\.calling = null;\s*)?"
                                         r"if \(" + mine + r" !== " + re.escape(counter) + r"( \|\| d\.error)?\) return",
                                 f"{name} {function}: the answer is not checked first")

    def test_a_failed_older_ask_says_nothing_over_the_newest(self) -> None:
        for name in ("command.js", "projects.js"):
            said = body_of(page(name), "reload")
            catch = said[said.index(".catch("):]
            self.assertRegex(catch, r"mine (!==|===) asked", name)

    def test_the_map_reads_keep_one_ask_at_a_time(self) -> None:
        self.assertIn("if (state.reading) return;", body_of(page("map.js"), "read"))
        self.assertIn("if (drawn.reading) return;", body_of(page("mapwindow.js"), "draw"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
