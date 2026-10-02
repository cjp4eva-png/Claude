"""The phone's Wizard's Vault answer in the checklist's own words (block 41, section 1f; the block-40 check's
Finding 18 = question 219: the phone said "Wizard's Vault: daily 2 of 4 and weekly 5 of 6." where the checklist says
"2 of 5 done · not yet: ... · the daily meta is 2 of 4").

Each track is the row ``compass.screens.command.vault_row`` makes for the checklist, said in sentences: its name and
count with its meta, then what is not done yet the phone's way - three at most in one breath."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from compass.mcp.live import Reading
from compass.mcp import words
from compass.screens import command

from tests.test_the_phone_counts_after_the_reset import a_look, at

TITLES = ["Complete 3 Events", "Defeat 10 Enemies in the Heart of Maguuma", "Complete a Fractal in the Fractals of the Mists",
          "Gather 25 Crafting Resources", "Dodge 3 Enemy Attacks Using a Dodge Roll"]


def a_panel(done: int, meta: int, complete: int, titles=TITLES) -> dict:
    return {"meta_progress_current": meta, "meta_progress_complete": complete,
            "objectives": [{"title": title, "progress_current": 1 if n < done else 0, "progress_complete": 1}
                           for n, title in enumerate(titles)]}


class ThePhoneSaysTheChecklistsWords(unittest.TestCase):
    def ask(self, daily: dict, weekly: dict) -> str:
        look = a_look({"account/wizardsvault/daily": daily, "account/wizardsvault/weekly": weekly,
                       "account": {"last_modified": "2026-10-02T03:10:00Z"}}, read_at="2026-10-02T03:23:30+00:00")
        with mock.patch("compass.mcp.unlocks._now", return_value=at("2026-10-02T03:55:00")):
            return look._plain("wizard's vault", "")["spoken"]

    def test_each_track_as_its_checklist_row(self) -> None:
        daily, weekly = a_panel(2, 2, 4), a_panel(5, 5, 6, [f"Weekly {n}" for n in range(8)])
        spoken = self.ask(daily, weekly)
        account = SimpleNamespace(wizardsvault_daily=daily, wizardsvault_weekly=weekly, area_observed=lambda a: True)
        for track, panel in (("daily", daily), ("weekly", weekly)):
            row = command.vault_row(account, track)
            self.assertIn(f"{row['name']}: {row['state']}; {row['meta']}", spoken, track)
            self.assertIn("Not yet: " + words.listed(row["left"]), spoken, track)
        self.assertIn("Wizard's Vault, daily: 2 of 5 done; the daily meta is 2 of 4.", spoken)
        self.assertIn("Not yet: Complete a Fractal in the Fractals of the Mists, Gather 25 Crafting Resources and "
                      "Dodge 3 Enemy Attacks Using a Dodge Roll.", spoken)
        self.assertIn("Wizard's Vault, weekly: 5 of 8 done; the weekly meta is 5 of 6.", spoken)
        self.assertIn("Not yet: Weekly 5, Weekly 6 and Weekly 7.", spoken)

    def test_a_done_track_says_so_and_has_no_not_yet(self) -> None:
        spoken = self.ask(a_panel(5, 4, 4), a_panel(0, 0, 6, []))
        self.assertIn("Wizard's Vault, daily: 5 of 5 done; the daily meta is done, 4 of 4.", spoken)
        self.assertNotIn("Not yet: Complete 3 Events", spoken)

    def test_every_answer_is_fit_to_be_spoken(self) -> None:
        spoken = self.ask(a_panel(0, 0, 4), a_panel(0, 0, 6, [f"Weekly {n}" for n in range(8)]))
        self.assertEqual([], words.problems(spoken), spoken)


if __name__ == "__main__":
    unittest.main()
