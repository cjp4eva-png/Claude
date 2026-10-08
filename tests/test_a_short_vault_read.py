"""(6) A short Wizard's Vault read says so.

The season rolled over with the 12:32 game update on 15 September.  The account
listings read at 17:04:38Z carried 65 of the 97 rows - listings 1 to 65, every
one of them Legacy - said nothing at all about it, and a golden question failed
on it: "the account's listings were read and say no cap for it".  The Mystic
Clover is a Normal listing, so its cap of 20 a season was simply not in the
answer.  The 17:34:34Z read was whole again.

ArenaNet's answer is stale until a character logs in during the season
(gw2-api issue 126).  Nothing here can fix that.  What it can do is stop three
places reading a missing cap as no cap.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.account import AccountState, AreaStatus, VAULT_SHORT, vault_short, vault_short_words

from tests.compass_support import make_settings, temp_root

#: What his account really answered at 17:04Z and at 17:34Z.
SHORT_ROWS, WHOLE_ROWS, SEASON = 65, 97, 97
AT = "2026-09-15T17:04:38.107808+00:00"
CLOVER = 19675


def an_account(rows: int, *, observed: bool = True, at: str = AT) -> AccountState:
    account = AccountState()
    account.areas["wizardsvault"] = AreaStatus("wizardsvault", observed, at=at)
    account.vault_rows = rows
    if rows >= WHOLE_ROWS:
        account.vault_limits[CLOVER] = 20
    return account


class WhenTheListComesBackShortTests(unittest.TestCase):
    def test_a_short_read_is_seen_for_what_it_is(self) -> None:
        self.assertEqual((65, 97), vault_short(an_account(SHORT_ROWS), SEASON))

    def test_a_whole_one_is_not(self) -> None:
        self.assertIsNone(vault_short(an_account(WHOLE_ROWS), SEASON))

    def test_nor_is_a_longer_one(self) -> None:
        """A season can grow between a read and the file that says how long it is."""
        self.assertIsNone(vault_short(an_account(WHOLE_ROWS + 4), SEASON))

    def test_an_area_that_was_never_read_is_a_different_thing(self) -> None:
        self.assertIsNone(vault_short(an_account(0, observed=False), SEASON))
        self.assertIsNone(vault_short(an_account(SHORT_ROWS, observed=False), SEASON))

    def test_with_no_season_on_record_nothing_can_be_said(self) -> None:
        self.assertIsNone(vault_short(an_account(SHORT_ROWS), 0))
        self.assertIsNone(vault_short(an_account(SHORT_ROWS), None))

    def test_the_words_name_the_clock_the_count_and_the_reason(self) -> None:
        said = vault_short_words(an_account(SHORT_ROWS), SEASON)
        clock = _dt.datetime.fromisoformat(AT).astimezone().strftime("%H:%M")
        self.assertEqual(f"the account's Vault list was short at {clock} (65 of 97 rows); "
                         "ArenaNet's answer is stale until a character logs in this season", said)

    def test_and_a_whole_read_has_nothing_to_say(self) -> None:
        self.assertEqual("", vault_short_words(an_account(WHOLE_ROWS), SEASON))


class TheSnapshotSaysHowLongTheAnswerWasTests(unittest.TestCase):
    """Counted where the rows are read, so it is the read's own count."""

    def test_the_rows_are_counted_as_they_are_folded_in(self) -> None:
        account = AccountState()
        rows = [{"kind": "area", "area": "wizardsvault", "observed": True}] + [
            {"kind": "wizardsvault_listing", "id": n, "item_id": 100 + n, "type": "Legacy",
             "cost": 10, "purchase_limit": 1} for n in range(1, SHORT_ROWS + 1)]
        account._account_statuses(rows, AT)
        account._account_values(rows)
        self.assertEqual(SHORT_ROWS, account.vault_rows)
        self.assertEqual(SHORT_ROWS, len(account.vault_limits))
        self.assertEqual((65, 97), vault_short(account, SEASON))

    def test_a_snapshot_that_asked_nothing_about_the_vault_leaves_the_count_alone(self) -> None:
        """Most account snapshots carry no Vault rows: the area is read every
        half hour and the file is written every ten minutes."""
        account = an_account(WHOLE_ROWS)
        account._account_values([{"kind": "wallet", "value": [{"id": 1, "value": 5}]}])
        self.assertEqual(WHOLE_ROWS, account.vault_rows)


class ThePlanLineSaysSoTests(unittest.TestCase):
    """The first of the three places: a line whose cap came from that read."""

    def test_a_vault_line_carries_the_sentence_when_the_read_was_short(self) -> None:
        from compass.projects.ways import vault_short_words as imported

        self.assertIs(imported, vault_short_words, "one sentence, written in one place")

    def test_the_fold_asks_for_it_with_the_seasons_own_length(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "projects" /
                "ways.py").read_text(encoding="utf-8")
        at = said.index("def vendor_ways")
        body = said[at:said.index(chr(10) + "def ", at + 10)]
        self.assertIn('vault_short_words(account, getattr(vault, "listings", 0)', body)
        self.assertIn("short_read if (short_read and offer is not None", body)
        self.assertIn("_is_the_vault(offer)", body,
                      "only on the lines whose cap came from that read")


class TheHealthWindowSaysSoTests(unittest.TestCase):
    """The second place: one clause on the account row."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.now = _dt.datetime(2026, 9, 15, 17, 10, tzinfo=_dt.timezone.utc)
        season = Path(self.settings.reference.directory) / "api-wizardsvault" / "wizardsvault.jsonl"
        season.parent.mkdir(parents=True, exist_ok=True)
        season.write_text(json.dumps({"title": "Code of Creation Season", "end": "2026-12-08T17:00:00Z",
                                      "listings": list(range(SEASON)), "objectives": [1]}) + "\n",
                          encoding="utf-8")

    def cells(self, rows: int):                  # type: ignore[no-untyped-def]
        from unittest import mock

        from compass import health

        with mock.patch("compass.account.AccountState.load", staticmethod(lambda _, own=None: an_account(rows))):
            return {cell.key: cell for cell in health._data_cells(self.settings, self.now)}

    def test_the_account_row_carries_the_clause(self) -> None:
        cell = self.cells(SHORT_ROWS)["account"]
        self.assertIn("the account's Vault list was short at", cell.detail)
        self.assertIn("(65 of 97 rows)", cell.detail)
        self.assertTrue(cell.problem, "and the row is not left looking healthy")

    def test_a_whole_read_clears_it(self) -> None:
        cell = self.cells(WHOLE_ROWS)["account"]
        self.assertNotIn("Vault list was short", cell.detail)
        self.assertFalse(cell.problem)

    def test_a_folder_it_cannot_read_is_no_clause(self) -> None:
        from compass import health

        self.assertEqual("", health._vault_short_words(make_settings(temp_root() / "nothing")))


class CheckSaysNotCheckedTests(unittest.TestCase):
    """The third place: attention, not a failure of the code."""

    def setUp(self) -> None:
        self.root = temp_root()
        season = Path(self.root) / "reference" / "api-wizardsvault" / "wizardsvault.jsonl"
        season.parent.mkdir(parents=True, exist_ok=True)
        season.write_text(json.dumps({"title": "Code of Creation Season", "end": "2026-12-08T17:00:00Z",
                                      "listings": list(range(SEASON)), "objectives": [1]}) + "\n",
                          encoding="utf-8")
        listings = Path(self.root) / "reference" / "api-wizardsvault-listings" / "wizardsvault-listings.jsonl"
        listings.parent.mkdir(parents=True, exist_ok=True)
        listings.write_text("\n".join(json.dumps(
            {"id": n, "item_id": CLOVER if n == 81 else 1000 + n, "item_count": 1,
             "type": "Normal", "cost": 60}) for n in range(1, SEASON + 1)) + "\n", encoding="utf-8")

    def ask(self, rows: int):                    # type: ignore[no-untyped-def]
        from compass.contracts import ask_all, load_questions

        question = [q for q in load_questions() if q.id == "wizards-vault-mystic-clover-cost"]
        return ask_all({"reference_dir": str(Path(self.root) / "reference"),
                        "account": an_account(rows)},
                       questions=question, include_pending=True)[0]

    def test_a_short_read_is_reported_as_not_checked(self) -> None:
        answer = self.ask(SHORT_ROWS)
        self.assertEqual("waiting", answer.state)
        self.assertIn("not checked: the account's Vault list is short (65 of 97 rows)",
                      answer.skipped)
        self.assertEqual("", answer.got, "a half answer would read as though it had been checked")

    def test_and_says_why_in_the_same_words_as_the_plan(self) -> None:
        self.assertIn("stale until a character logs in this season", self.ask(SHORT_ROWS).skipped)

    def test_a_whole_read_answers_it_properly(self) -> None:
        answer = self.ask(WHOLE_ROWS)
        self.assertTrue(answer.ok, answer.got or answer.skipped)
        self.assertIn("up to 20 a season", answer.got)

    def test_a_missing_cap_on_a_whole_read_is_still_a_failure(self) -> None:
        """The read was whole and the cap is not there: that is a real answer,
        and a wrong one."""
        account = an_account(WHOLE_ROWS)
        account.vault_limits.pop(CLOVER)
        from compass.contracts import ask_all, load_questions

        question = [q for q in load_questions() if q.id == "wizards-vault-mystic-clover-cost"]
        answer = ask_all({"reference_dir": str(Path(self.root) / "reference"), "account": account},
                         questions=question, include_pending=True)[0]
        self.assertEqual("FAILED", answer.state)
        self.assertIn("say no cap for it", answer.got)


class AnAskerMaySaySoTests(unittest.TestCase):
    """How "not checked" reaches the printed line at all."""

    def test_an_asker_returning_two_things_still_works(self) -> None:
        from compass.contracts import ask_all
        from compass.contracts.golden import ASKERS, Question

        question = Question(id="two", asks="Two?", answer="two", source="here")
        ASKERS["two"] = lambda ctx: (True, "two")  # noqa: ARG005
        try:
            answer = ask_all({}, questions=[question])[0]
        finally:
            ASKERS.pop("two")
        self.assertTrue(answer.ok)
        self.assertEqual("", answer.skipped)

    def test_and_one_returning_three_is_a_waiting_answer(self) -> None:
        from compass.contracts import ask_all
        from compass.contracts.golden import ASKERS, Question

        question = Question(id="three", asks="Three?", answer="three", source="here")
        ASKERS["three"] = lambda ctx: (False, "", "not checked: the data is short")  # noqa: ARG005
        try:
            answer = ask_all({}, questions=[question])[0]
        finally:
            ASKERS.pop("three")
        self.assertEqual("waiting", answer.state)
        self.assertEqual("not checked: the data is short", answer.skipped)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
