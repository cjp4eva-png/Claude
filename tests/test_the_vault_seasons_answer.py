"""(9.4) The Vault season's written answer names no season and no date.

It wanted "The Only Way Season, ending 2026-09-15".  That season ended with the
patch of the 15th and Code of Creation Season began, and the question went on
passing - because the asker only looked for a loaded season, so its wants and
its got named different seasons and nothing said so.

The owner's rule: the data says the date, the date is never typed in.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.compass_support import temp_root


class TheVaultSeasonAnswerTests(unittest.TestCase):
    """(9.4) The data says the date; the date is never typed in."""

    def setUp(self) -> None:
        self.root = temp_root()

    def a_season(self, **over) -> str:
        row = {"title": "Code of Creation Season", "start": "2024-12-31T17:00:00Z",
               "end": "2026-12-08T17:00:00Z", "listings": list(range(97)),
               "objectives": list(range(128)), "observed_at": "2026-09-15T16:53:31+00:00",
               "game_build": 207032}
        row.update(over)
        path = Path(self.root) / "reference" / "api-wizardsvault" / "wizardsvault.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"_compass": {"endpoint": "wizardsvault"}}) + "\n"
                        + json.dumps(row) + "\n", encoding="utf-8")
        return str(Path(self.root) / "reference")

    def ask(self, **over):                       # type: ignore[no-untyped-def]
        from compass.contracts import ask_all, load_questions

        question = [q for q in load_questions() if q.id == "wizards-vault-season-dates"]
        return ask_all({"reference_dir": self.a_season(**over)}, questions=question,
                       include_pending=True)[0]

    def test_the_written_answer_names_no_season_and_no_date(self) -> None:
        from compass.contracts import load_questions

        question = next(q for q in load_questions() if q.id == "wizards-vault-season-dates")
        self.assertNotIn("The Only Way", question.answer)
        self.assertNotIn("2026", question.answer)
        self.assertEqual("a season is loaded, with a name, an end date later than the game build "
                         "it came with, its listings and its objectives", question.answer)

    def test_and_the_got_prints_what_the_data_says(self) -> None:
        answer = self.ask()
        self.assertTrue(answer.ok, answer.got)
        self.assertIn("Code of Creation Season", answer.got)
        self.assertIn("2026-12-08", answer.got)
        self.assertIn("97 listings and 128 objectives", answer.got)
        self.assertIn("game build 207032", answer.got)

    def test_a_season_that_ended_before_the_copy_was_taken_fails(self) -> None:
        """Which is the thing a typed date could never catch: the old answer
        went on passing through a season change."""
        answer = self.ask(title="The Only Way Season", end="2026-09-15T17:00:00Z",
                          observed_at="2026-09-15T18:00:00+00:00")
        self.assertFalse(answer.ok)
        self.assertIn("ended 2026-09-15, before this copy was taken", answer.got)

    def test_a_season_with_no_end_date_fails(self) -> None:
        answer = self.ask(end="")
        self.assertFalse(answer.ok)
        self.assertIn("no end date", answer.got)

    def test_a_season_with_no_listings_fails(self) -> None:
        answer = self.ask(listings=[])
        self.assertFalse(answer.ok)
        self.assertIn("0 listings", answer.got)

    def test_no_other_written_answer_carries_a_date_that_can_move(self) -> None:
        """The Battle Master's "removed in 2016" stays: a thing that happened
        ten years ago does not stop having happened, and what the asker checks
        is the wiki's availability fields, not the year."""
        import re

        from compass.contracts import load_questions

        moving = re.compile(r"\b20[2-9]\d-\d\d-\d\d\b")
        for question in load_questions():
            self.assertIsNone(moving.search(question.answer),
                              f"{question.id} types a date into its answer")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
