"""The checklist's reset sentence on one line (block 41, section 1g; the block-40 check's Finding 19 = question 220:
"Not logged in since the daily reset (20:00): the game's list is yesterday's, so nothing is counted yet." wrapped over
four lines in the checklist's narrow state column).

The row carries the short form - "Not counted yet: the game's list is yesterday's." (or "last week's") - the whole
sentence rides along for the row's hover, and the phone still says the whole sentence (the checklist's "reset")."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.everywhere import NOT_COUNTED_YET, SENTENCES
from compass.screens import command

WHOLE_DAILY = "Not logged in since the daily reset (20:00): the game's list is yesterday's, so nothing is counted yet."
WHOLE_WEEKLY = ("Not logged in since the weekly reset (Monday 03:30): the game's list is last week's, so nothing is "
                "counted yet.")


def judged(whole: str, older: str) -> SimpleNamespace:
    return SimpleNamespace(stale=True, older=older, sentence=lambda: whole)


class TheShortForm(unittest.TestCase):
    def test_the_daily_row(self) -> None:
        row = command.before_the_reset({"name": "Daily crafts", "state": "3 of 5 done", "ok": False, "detail": "x"},
                                       judged(WHOLE_DAILY, "yesterday's"))
        self.assertEqual(("Not counted yet: the game's list is yesterday's.", WHOLE_DAILY),
                         (row["state"], row["state_whole"]))
        self.assertEqual("yesterday's list: 3 of 5 done · x", row["detail"])

    def test_the_weekly_row(self) -> None:
        row = command.before_the_reset({"name": "Wizard's Vault, weekly", "state": "7 of 8 done", "ok": True},
                                       judged(WHOLE_WEEKLY, "last week's"))
        self.assertEqual(("Not counted yet: the game's list is last week's.", WHOLE_WEEKLY, False),
                         (row["state"], row["state_whole"], row["ok"]))

    def test_a_counted_row_is_left_as_it_is(self) -> None:
        row = {"name": "Daily crafts", "state": "2 of 5 done", "ok": False}
        self.assertIs(row, command.before_the_reset(row, SimpleNamespace(stale=False)))

    def test_the_short_form_lives_in_the_one_lookup_and_is_short(self) -> None:
        self.assertIn(NOT_COUNTED_YET, SENTENCES)
        self.assertLessEqual(len(NOT_COUNTED_YET.format(older="last week's")), 50)

    def test_the_page_shows_the_whole_sentence_on_hover(self) -> None:
        from pathlib import Path

        import compass

        js = (Path(compass.__file__).resolve().parent / "web" / "command.js").read_text(encoding="utf-8")
        self.assertIn("if (row.state_whole) state_.title = row.state_whole;", js)

    def test_and_the_short_form_has_the_room_for_one_line(self) -> None:
        """Its still of 2 October: the short form still took two lines of the 150px column.  The checklist's lists
        are one grid since (its second part): the state column as wide as the widest state, never narrower than
        150px, a state never wrapped, every row of the three lists on the same columns."""
        from pathlib import Path

        import compass

        web = Path(compass.__file__).resolve().parent / "web"
        css = (web / "app.css").read_text(encoding="utf-8")
        # Since block 42, section 1(d), the one rule the Appointments box shares (tests/test_the_two_boxes_share_their
        # _columns.py): the state column ONE variable, as wide as the widest state of either box.
        self.assertIn("#cc-appts,#cc-check-lists{display:grid;grid-template-columns:var(--cc-name) var(--cc-state) "
                      "minmax(0,1fr);", css)
        self.assertIn("#cc-appts>.check>.state,#cc-game-rows .state,#cc-your-rows .state,#cc-parking>.check .state"
                      "{white-space:nowrap}", css)
        html = (web / "index.html").read_text(encoding="utf-8")
        lists = html.split('<div id="cc-check-lists">', 1)[1].split("</div>\n      </div>", 1)[0]
        for part in ('id="cc-game-rows"', 'id="cc-your-rows"', 'id="cc-parking"'):
            self.assertIn(part, lists)


if __name__ == "__main__":
    unittest.main()
