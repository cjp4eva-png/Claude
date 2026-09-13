"""What the recorder actually writes down when it reads an account area.

These go through a real client over a fake transport rather than a stub that
hands back whatever shape the test wants, because the shape is the thing being
tested: the client wraps a list under ``value`` and leaves an object's fields
where they are, and a reader that forgets the difference silently records
nothing while every log line says 200.
"""

from __future__ import annotations

import unittest

from tests.support import make_client

from compass.account import AccountState, fetch_account_rows

#: What /v2/account/wizardsvault/daily answers with, from the wiki's API:2 page
#: read 2026-09-13: an object, not a list.
VAULT_DAILY = {
    "meta_progress_current": 2,
    "meta_progress_complete": 3,
    "meta_reward_item_id": 68314,
    "meta_reward_astral": 65,
    "meta_reward_claimed": False,
    "objectives": [
        {"id": 1, "title": "Complete 3 Events", "track": "PvE", "acclaim": 10,
         "progress_current": 3, "progress_complete": 3, "claimed": True},
        {"id": 2, "title": "Kill 25 Enemies", "track": "PvE", "acclaim": 10,
         "progress_current": 7, "progress_complete": 25, "claimed": False},
    ],
}

VAULT_WEEKLY = {
    "meta_progress_current": 1,
    "meta_progress_complete": 6,
    "meta_reward_item_id": 68314,
    "meta_reward_astral": 210,
    "meta_reward_claimed": False,
    "objectives": [
        {"id": 30, "title": "Complete 15 Events", "track": "PvE", "acclaim": 50,
         "progress_current": 4, "progress_complete": 15, "claimed": False},
    ],
}


def read(area: str, body: object) -> list[dict]:
    """Read one area through a real client and return its rows."""
    client, transport, _ = make_client(api_key="key")
    endpoint = {"wizardsvault_daily": "account/wizardsvault/daily",
                "wizardsvault_weekly": "account/wizardsvault/weekly",
                "mapchests": "account/mapchests",
                "worldbosses": "account/worldbosses",
                "dungeons": "account/dungeons",
                "raids": "account/raids"}[area]
    transport.respond(f"/v2/{endpoint}", body=body, times=4)
    rows, problems = fetch_account_rows(client, areas=[area])
    assert not problems, problems
    return rows


def load(rows: list[dict]) -> AccountState:
    """The rows back through the loader, the way a snapshot on disk arrives."""
    state = AccountState()
    state._account_statuses(rows, "2026-09-13T18:55:00+00:00")
    state._account_values(rows)
    return state


class AnObjectEndpointIsRecordedWholeTests(unittest.TestCase):
    """The two Wizard's Vault areas answer with a record, not a list."""

    def test_the_daily_objectives_survive_the_read(self) -> None:
        rows = read("wizardsvault_daily", VAULT_DAILY)
        row = next(r for r in rows if r["kind"] == "wizardsvault_daily")
        self.assertEqual(row["value"], VAULT_DAILY,
                         "an object endpoint keeps its fields; reading 'value' finds nothing")

    def test_the_weekly_objectives_survive_the_read(self) -> None:
        rows = read("wizardsvault_weekly", VAULT_WEEKLY)
        row = next(r for r in rows if r["kind"] == "wizardsvault_weekly")
        self.assertEqual(row["value"], VAULT_WEEKLY)

    def test_what_was_written_is_what_loads_back(self) -> None:
        state = load(read("wizardsvault_daily", VAULT_DAILY))
        self.assertIsNotNone(state.wizardsvault_daily, "read and empty is not the same as unread")
        self.assertEqual(len(state.wizardsvault_daily["objectives"]), 2)

    def test_an_area_that_answered_is_observed(self) -> None:
        rows = read("wizardsvault_daily", VAULT_DAILY)
        row = next(r for r in rows if r.get("area") == "wizardsvault_daily")
        self.assertTrue(row["observed"])


class AListEndpointIsRecordedAsAListTests(unittest.TestCase):
    """The four checklist areas answer with a list, which the client wraps."""

    def test_raids_keep_their_encounters(self) -> None:
        rows = read("raids", ["cairn", "twin_largos", "qadim"])
        row = next(r for r in rows if r["kind"] == "raids")
        self.assertEqual(row["value"], ["cairn", "twin_largos", "qadim"])

    def test_nothing_done_today_is_an_empty_list_not_a_missing_one(self) -> None:
        for area in ("mapchests", "worldbosses", "dungeons"):
            with self.subTest(area=area):
                rows = read(area, [])
                row = next(r for r in rows if r["kind"] == area)
                self.assertEqual(row["value"], [])
                self.assertTrue(next(r for r in rows if r.get("area") == area)["observed"],
                                "an area that answered [] was still read")

    def test_read_and_empty_is_not_unread(self) -> None:
        state = load(read("dungeons", []))
        self.assertEqual(state.dungeons, set())
        self.assertTrue(state.areas["dungeons"].observed)


class AnAreaNobodyAskedAboutTests(unittest.TestCase):
    def test_an_unread_area_says_so_rather_than_zero(self) -> None:
        state = load(read("raids", ["cairn"]))
        self.assertIsNone(state.wizardsvault_daily, "never read is never an empty day")
        self.assertNotIn("wizardsvault_daily", state.areas)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
