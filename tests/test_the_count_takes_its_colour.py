"""The checklist's count takes the colour of what it says (block 41, section 1e; the block-40 check's Finding 17 =
question 218: "0 of 5 done" was drawn green - the row's colour said the list was read, not that it was done).

A game list's count is drawn in the checklist's ok colour only when the list is done whole, and in its not-yet
colour when none is done or some (command.js draws ``row.ok`` as the classes ok / notyet, whose colours are the
tokens --up and --muted of tokens.css, never a literal)."""

from __future__ import annotations

import unittest

from compass.account import AccountState, AreaStatus
from compass.account import DAILY_CRAFT_ITEMS
from compass.projects import ProjectStore
from compass.screens import command

READ = "2026-10-02T03:23:30+00:00"


def an_account(crafted: int = 0, vault_done: int = 0, vault_of: int = 5) -> AccountState:
    account = AccountState()
    for area in ("dailycrafting", "wizardsvault_daily"):
        account.areas[area] = AreaStatus(area, True, at=READ, last_observed=READ)
    account.daily_done = set(list(DAILY_CRAFT_ITEMS)[:crafted])
    account.wizardsvault_daily = {"meta_progress_current": vault_done, "meta_progress_complete": 4,
                                  "objectives": [{"title": f"Objective {n}", "progress_current": 1 if n < vault_done else 0,
                                                  "progress_complete": 1} for n in range(vault_of)]}
    return account


class TheCountTakesItsColour(unittest.TestCase):
    def test_the_daily_crafts(self) -> None:
        for crafted, ok in ((0, False), (2, False), (5, True)):
            row = command.daily_crafts(an_account(crafted=crafted), {}, ProjectStore([]), {})
            self.assertEqual((f"{crafted} of 5 done", ok), (row["state"], row["ok"]), crafted)

    def test_the_vault(self) -> None:
        for done, ok in ((0, False), (3, False), (5, True)):
            row = command.vault_row(an_account(vault_done=done), "daily")
            self.assertEqual((f"{done} of 5 done", ok), (row["state"], row["ok"]), done)

    def test_a_list_of_nothing_is_never_done(self) -> None:
        self.assertFalse(command.all_done(0, 0))
        self.assertTrue(command.all_done(5, 5))

    def test_the_page_draws_ok_and_notyet_from_the_tokens(self) -> None:
        from pathlib import Path

        import compass

        web = Path(compass.__file__).resolve().parent / "web"
        css = (web / "app.css").read_text(encoding="utf-8")
        self.assertIn(".ok{color:var(--up)} .notyet{color:var(--muted)}", css)
        tokens = (web / "tokens.css").read_text(encoding="utf-8")
        self.assertIn("--up:", tokens)
        self.assertIn("--muted:", tokens)
        self.assertIn('"state " + (row.ok ? "ok" : "notyet")', (web / "command.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
