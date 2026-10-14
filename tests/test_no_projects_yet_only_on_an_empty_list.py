""""No projects yet." only when his list is empty (block 57, section 5; his 426; the block-56 check's Finding 15).

Right after he added a project the Projects screen showed "No projects yet." under "Working out the plans" until the
first plan was built: the old answer's sentence stayed, dimmed, under the working words.  Now, while the plans are worked
out, the empty list's sentence is hidden - the existing working words stand alone - and show() draws it again only when
the new answer says the list is empty (``d.empty`` with no project open; the server's words: screens/projects.py build,
"No projects yet." only when the store has no project).
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


def page(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def body_of(source: str, name: str) -> str:
    match = re.search(r"^( *)function " + re.escape(name) + r"\(.*?\n\1\}", source, flags=re.S | re.M)
    assert match, name
    return match.group(0)


class NoProjectsYetTests(unittest.TestCase):
    def test_the_empty_sentence_carries_its_own_mark(self) -> None:
        show = body_of(page("projects.js"), "show")
        self.assertIn('el("div", "muted proj-empty", d.empty)', show)
        self.assertRegex(show, r"if \(d\.empty && !d\.header\.name\)", "drawn only when the answer says the list is empty")

    def test_working_hides_it_and_keeps_the_working_words(self) -> None:
        working = body_of(page("projects.js"), "working")
        self.assertIn('$("proj-working").hidden = !on;', working, "the existing working words")
        self.assertIn('$("proj-head").querySelector(".proj-empty")', working)
        self.assertIn("if (empty && on) empty.hidden = true;", working)

    def test_every_reload_goes_through_working(self) -> None:
        reload = body_of(page("projects.js"), "reload")
        self.assertIn("working(true);", reload)

    def test_the_working_words_are_the_existing_ones(self) -> None:
        self.assertIn('<div id="proj-working" class="placeholder" hidden>Working out the plans.  Each project walks',
                      page("index.html"))

    def test_hidden_is_display_none(self) -> None:
        self.assertIn("[hidden]{display:none!important}", page("app.css"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
