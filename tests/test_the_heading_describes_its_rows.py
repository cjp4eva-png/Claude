"""Block 31, section 6a: the Drops tab's day heading always describes the rows under it (the
block-29 check's finding 11).

While a search of every recorded day ran, the page's append question for the view it still
showed went up with the NEW search's words (state.search, set the moment he pressed Enter),
and the heading the server wrote for the search sat over today's unfiltered rows - "today · 49
of 106,140 recorded · 49 drops among them" for the 111 s it ran.  The question now describes
the view on the page: its own search, filter and worth floor, as the answer that drew it said
them.  Served truth: 103 of 104 reads wrong before, 0 of 105 after (the festival hour at minute
30, "Glob of Ectoplasm" across every day).
"""

from __future__ import annotations

import unittest

from tests.page_files import WEB


class TheAppendQuestionDescribesTheViewTests(unittest.TestCase):
    def body(self) -> str:
        source = (WEB / "drops.js").read_text(encoding="utf-8")
        return source[source.index("  function since(d) {"):source.index("  function askForWhatLanded()")]

    def test_it_names_the_views_own_search_filter_and_floor(self) -> None:
        body = self.body()
        self.assertIn('var which = d.which || "", search = d.search || "", worth = d.at_least || 0;', body)
        self.assertIn('if (search) q.push("search=" + encodeURIComponent(search));', body)
        self.assertIn('if (which) q.push("which=" + encodeURIComponent(which));', body)
        self.assertIn('if (worth) q.push("at_least=" + worth);', body)

    def test_never_the_question_he_has_just_asked(self) -> None:
        body = self.body()
        for asked in ("state.search", "state.filter", "state.worth"):
            self.assertNotIn(asked, body)


if __name__ == "__main__":
    unittest.main()
