"""(block 42, section 6; THE list item 190 - the write-up's point 5 and its practices) The descriptions tell Claude how
to ask, and the README says it.

The trades tool's description sends anything that adds up to trades_totals, keeps the raw rows for the individual
trades read page by page with start, and says every answer says what it left out; the door's instructions name
trades_totals; the README's door part describes the two tools, the filters, the paging rule for every tool, the
setting door.rows_per_answer and the question log.  Every tool documents start and rows: tests.
test_the_door_pages_every_answer.EveryToolTakesStartAndRows counts them.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.mcp.protocol import INSTRUCTIONS
from compass.mcp.tools import EVERY_ROW, Questions

README = Path(__file__).resolve().parents[1] / "README.md"


class TheDescriptions(unittest.TestCase):
    def setUp(self) -> None:
        self.tools = {t.name: t for t in Questions(SimpleNamespace(), servers=None).tools()}

    def test_the_trades_tool_sends_what_adds_up_to_the_totals(self) -> None:
        said = self.tools["trades"].description
        for words in ("For 'how much did I spend on X' and for anything that adds up, use trades_totals",
                      "page through these raw rows with start only when the individual trades are wanted",
                      "Every answer says what it left out"):
            self.assertIn(words, said)

    def test_the_totals_say_they_are_whole(self) -> None:
        said = self.tools["trades_totals"].description
        self.assertIn("over EVERY trade of the range", said)
        self.assertIn("never paged", said)
        self.assertIn("Use it for 'how much did I spend on X' and for anything that adds up", said)

    def test_every_tool_says_how_to_read_every_row(self) -> None:
        for tool in self.tools.values():
            self.assertTrue(tool.description.endswith(EVERY_ROW), tool.name)

    def test_the_instructions_name_the_totals(self) -> None:
        self.assertIn("'trades_totals' for anything about his trades that adds up", INSTRUCTIONS)


class TheReadme(unittest.TestCase):
    def setUp(self) -> None:
        text = README.read_text(encoding="utf-8").replace("\r\n", "\n")
        start = text.index("python -m compass mcp\n")
        self.part = " ".join(text[start:text.index("**Words on the screens are the game's words.**", start)].split())

    def test_the_door_part_says_the_paging_rule_for_every_tool(self) -> None:
        for words in ("**Every answer is whole, or says what it left out.**", "every tool takes `start`", "and `rows`",
                      "`rows_shown` (from, to, of)", '"Rows 1 to 500 of 1,234; ask again with start=501 for the next."',
                      "the setting `door.rows_per_answer`", "never over a page"):
            self.assertIn(words, self.part)

    def test_no_example_uses_a_number_of_his_record(self) -> None:
        """Block 43, section 1(g) (his 247): the examples said 28,645 - the write-up's count of his trades, where his
        record held 28,647 - so they carry a made number now, none of his record."""
        from gw2api.settings import OPTIONS

        text = README.read_text(encoding="utf-8")
        helps = " ".join(str(option.description) for option in OPTIONS)
        for his in ("28,645", "28,647", "94,952"):
            self.assertNotIn(his, text)
            self.assertNotIn(his, helps)
        self.assertIn("'Rows 1 to 500 of 1,234; ask again with start=501 for the next.'", helps)

    def test_the_door_part_describes_the_two_trades_tools_and_their_filters(self) -> None:
        for words in ("**Your trades have two tools.**", "`trades` gives the trades themselves",
                      "`trades_totals` adds them up, one line per item", "never paged",
                      '"how much did I spend on X"', "`item` (a name or an id)", "`items` (a list of ids)",
                      "`type` (the game's item type", "`rarity` (Junk to Legendary)",
                      "type Weapon with rarity Exotic is every exotic weapon",
                      "An unknown type or rarity is refused with the known ones",
                      "a name that matches several items asks which"):
            self.assertIn(words, self.part)

    def test_the_door_part_describes_the_question_log(self) -> None:
        for words in ("`questions.jsonl` is the question log", "which tool", "(`start` and `rows` included)",
                      "how many rows it carried", "never an answer, never the key"):
            self.assertIn(words, self.part)

    def test_the_settings_explained_names_the_page(self) -> None:
        text = README.read_text(encoding="utf-8")
        self.assertIn("#### `door` — the phone's door: how many rows one answer carries", text)
        self.assertIn("| `rows_per_answer` | `500` |", text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
