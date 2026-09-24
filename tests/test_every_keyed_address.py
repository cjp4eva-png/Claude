"""(Block 11, section 12) Everything the game says about his account is recorded.

His decision of 20 September: "YES! ALL DATA ABOUT MY ACCOUNT SHOULD BE RECORDED
AND KNOWN ABOUT".  It came from the gem store box saying "cannot tell" on all 79
rows under a note claiming the API says nothing about outfits, which is false.

The API's own list of addresses (https://api.guildwars2.com/v2.json, read the
same day) carries 77 that need his key.  These tests hold what this block
promised about them:

* every new address is read whole, as an area of its own, so one refusal never
  costs the others;
* a list and a record both survive the read (the client wraps one and not the
  other, and a reader that forgets records nothing while the log says 200);
* an empty answer is an answer, not a failure;
* an address his key has no permission for is recorded as that, once, with the
  permission it wants - and no request is made for it at all;
* a fault is recorded against that area alone;
* the whole character record is kept, which is what makes thirteen character
  addresses cost nothing extra;
* and no record kind of HIS is added by any of it.
"""

from __future__ import annotations

import unittest

from gw2api.testing import Stub

from compass.account import (AREA_ROWS, EVERYTHING_ELSE, GUILDS, GUILD_LEADER_ONLY, PVP_GAMES,
                             SLOW_AREAS, fetch_account_rows)

from tests.support import make_client

#: What /v2/tokeninfo says about his own key, read 2026-09-20: every permission
#: the API can grant.
ALL_PERMISSIONS = ["account", "builds", "characters", "guilds", "inventories", "progression",
                   "pvp", "tradingpost", "unlocks", "wallet", "wvw"]


def a_client(permissions=ALL_PERMISSIONS):
    client, transport, _ = make_client(api_key="key")
    transport.respond("/v2/tokeninfo", body={"id": "AAAA", "name": "GW2 Compass",
                                             "permissions": list(permissions)}, times=50)
    return client, transport


def rows_for(area: str, body, *, permissions=ALL_PERMISSIONS, status: int = 200):
    address = next(a for a in EVERYTHING_ELSE if a.area == area)
    client, transport = a_client(permissions)
    transport.respond(f"/v2/{address.endpoint}", body=body, status=status, times=6)
    return fetch_account_rows(client, areas=[area]), transport


def area_row_of(rows, area: str):
    return next(r for r in rows if r.get("kind") == "area" and r.get("area") == area)


class TheTableItselfTests(unittest.TestCase):
    def test_every_new_address_is_a_slow_area_of_its_own(self) -> None:
        for address in EVERYTHING_ELSE:
            self.assertIn(address.area, SLOW_AREAS, address.endpoint)
            self.assertIn(address.area, AREA_ROWS, address.endpoint)
            self.assertEqual((address.kind,), AREA_ROWS[address.area])
        for extra in (PVP_GAMES.area, GUILDS.area, "sab"):
            self.assertIn(extra, SLOW_AREAS)
            self.assertIn(extra, AREA_ROWS)

    def test_no_two_addresses_share_an_area_or_a_kind(self) -> None:
        areas = [a.area for a in EVERYTHING_ELSE] + [PVP_GAMES.area, GUILDS.area]
        kinds = [a.kind for a in EVERYTHING_ELSE] + [PVP_GAMES.kind, GUILDS.kind]
        self.assertEqual(len(areas), len(set(areas)))
        self.assertEqual(len(kinds), len(set(kinds)))

    def test_every_address_says_which_permission_it_wants(self) -> None:
        for address in EVERYTHING_ELSE:
            self.assertTrue(address.scopes, address.endpoint)
            self.assertTrue(address.words, address.endpoint)

    def test_no_record_kind_of_his_was_added(self) -> None:
        # His own records (compass/records.py KINDS) are the files the two PCs
        # merge.  This section writes only into the account snapshot, which is not
        # one of them (new-record-kind-needs-restarts.md).  The kinds added
        # since are block 13's "stars" (section 5, his gem store watch list) and
        # block 16's "game-sessions" (section 6, the game opening, closing and
        # changing character on the PC he plays on), whose restart order - the
        # recorder first - their reports give; and block 17's "drops" (section
        # 5, the drops Compass heard from DRF itself), the one new kind of that
        # block, whose report gives the same order.
        from compass import records

        self.assertEqual(
            ("projects", "earned", "mine", "watch", "holdbacks", "alerts", "questions",
             "recipes", "trails", "stars", "game-sessions", "drops"),
            tuple(records.KINDS),
            "a new record kind of his needs both PCs restarting, the recorder first; say so in the report")


class EveryNewAddressIsReadTests(unittest.TestCase):
    def test_a_list_answer_is_kept_whole(self) -> None:
        (rows, problems), _ = rows_for("outfits", [7, 12, 99])
        self.assertEqual([], problems)
        row = next(r for r in rows if r.get("kind") == "outfits")
        self.assertEqual([7, 12, 99], row["value"])
        self.assertTrue(area_row_of(rows, "outfits")["observed"])

    def test_a_record_answer_keeps_its_fields(self) -> None:
        # /v2/account/wvw answers with a record, not a list: a reader that looks
        # for "value" on one of these records nothing at all.
        said = {"team": 12345, "guild": "AAAA-BBBB", "rank": 107}
        (rows, problems), _ = rows_for("account_wvw", said)
        self.assertEqual([], problems)
        self.assertEqual(said, next(r for r in rows if r.get("kind") == "account_wvw")["value"])

    def test_an_empty_answer_is_an_answer(self) -> None:
        (rows, problems), _ = rows_for("skiffs", [])
        self.assertEqual([], problems)
        self.assertEqual([], next(r for r in rows if r.get("kind") == "skiffs")["value"])
        self.assertTrue(area_row_of(rows, "skiffs")["observed"],
                        "nothing unlocked yet is a real answer, not a failed read")

    def test_the_key_record_keeps_the_permissions_and_not_the_key(self) -> None:
        # The key's own address: what the client asks tokeninfo for the
        # permission check is the very thing being recorded here.
        client, _ = a_client(["account", "unlocks"])
        rows, problems = fetch_account_rows(client, areas=["key"])
        self.assertEqual([], problems)
        said = next(r for r in rows if r.get("kind") == "key")["value"]
        self.assertEqual(["account", "unlocks"], said["permissions"])
        self.assertEqual("GW2 Compass", said["name"])
        self.assertNotIn("id", said, "the key's own id is the front of the key; it is not kept")

    def test_a_fault_is_recorded_against_that_area_alone(self) -> None:
        client, transport = a_client()
        transport.respond("/v2/account/outfits", body=[7], times=2)
        transport.queue("/v2/account/gliders", [Stub(status=500, body={"text": "ElasticSearch timeout"})] * 6)
        rows, problems = fetch_account_rows(client, areas=["outfits", "gliders"])
        self.assertTrue(area_row_of(rows, "outfits")["observed"], "one refusal costs the others nothing")
        self.assertFalse(area_row_of(rows, "gliders")["observed"])
        self.assertTrue(area_row_of(rows, "gliders").get("error"))
        self.assertEqual(1, len(problems), problems)

    def test_every_address_in_the_table_reads_and_writes_its_own_row(self) -> None:
        # Not a sample: every one of them, each with its own answer.
        client, transport = a_client()
        for address in EVERYTHING_ELSE:
            body = ({"permissions": ["account"]} if address.kind == "key"
                    else {"said": address.area} if address.endpoint.endswith(("wvw", "special", "delivery", "stats", "standings"))
                    else [1, 2])
            transport.respond(f"/v2/{address.endpoint}", body=body, times=3)
        rows, problems = fetch_account_rows(client, areas=[a.area for a in EVERYTHING_ELSE])
        self.assertEqual([], problems, problems)
        for address in EVERYTHING_ELSE:
            self.assertTrue(any(r.get("kind") == address.kind for r in rows), address.endpoint)
            self.assertTrue(area_row_of(rows, address.area)["observed"], address.endpoint)


class APermissionTheKeyHasNotTests(unittest.TestCase):
    def test_it_is_recorded_as_that_with_the_permission_it_wants(self) -> None:
        (rows, problems), transport = rows_for("dyes", [1, 2], permissions=["account"])
        said = area_row_of(rows, "dyes")
        self.assertFalse(said["observed"])
        self.assertIn("unlocks", said["error"])
        self.assertIn("unlocked dyes", said["error"])
        self.assertIn("make a new key", said["error"].lower())

    def test_it_is_not_asked_for_at_all(self) -> None:
        (rows, _), transport = rows_for("dyes", [1, 2], permissions=["account"])
        asked = [c for c in transport.calls if "account/dyes" in c.url]
        self.assertEqual([], asked, "a permission cannot be added to a key: asking again buys nothing")

    def test_the_ones_it_can_reach_are_still_read(self) -> None:
        client, transport = a_client(["account", "unlocks"])
        transport.respond("/v2/account/outfits", body=[7], times=2)
        transport.respond("/v2/account/buildstorage", body=[1], times=2)
        rows, _ = fetch_account_rows(client, areas=["outfits", "buildstorage"])
        self.assertTrue(area_row_of(rows, "outfits")["observed"])
        self.assertFalse(area_row_of(rows, "buildstorage")["observed"],
                         "build storage wants the builds permission")


class TheGuildBooksTests(unittest.TestCase):
    def test_a_guild_he_is_in_is_read_and_the_leader_books_are_not(self) -> None:
        client, transport = a_client()
        transport.respond("/v2/account", body={"id": "A", "name": "Him.1234",
                                               "guilds": ["G1", "G2"], "guild_leader": []}, times=3)
        transport.respond("/v2/guild/G1", body={"id": "G1", "name": "First"}, times=2)
        transport.respond("/v2/guild/G2", body={"id": "G2", "name": "Second"}, times=2)
        rows, problems = fetch_account_rows(client, areas=["guilds"])
        self.assertEqual([], problems)
        guilds = [r for r in rows if r.get("kind") == "guild"]
        self.assertEqual(["G1", "G2"], [g["id"] for g in guilds])
        self.assertTrue(area_row_of(rows, "guilds")["observed"])
        for book in GUILD_LEADER_ONLY:
            said = area_row_of(rows, f"guild_{book}")
            self.assertFalse(said["observed"])
            self.assertIn("leader", said["error"])
        asked = [c for c in transport.calls if "/log" in c.url or "/treasury" in c.url]
        self.assertEqual([], asked, "the leader's books are never asked for by a member's key")


class ThePvpGamesAndTheSabTests(unittest.TestCase):
    def test_the_games_are_read_by_id_and_kept_whole(self) -> None:
        client, transport = a_client()
        transport.respond("/v2/pvp/games", body=["G1", "G2"], times=1)
        transport.handle("/v2/pvp/games", lambda call: Stub(
            status=200, body=[{"id": "G1", "result": "Victory"}, {"id": "G2", "result": "Defeat"}]))
        rows, problems = fetch_account_rows(client, areas=[PVP_GAMES.area])
        self.assertEqual([], problems, problems)
        games = [r for r in rows if r.get("kind") == PVP_GAMES.kind]
        self.assertEqual(["G1", "G2"], [g["id"] for g in games])
        self.assertEqual("Victory", games[0]["value"]["result"])
        self.assertTrue(area_row_of(rows, PVP_GAMES.area)["observed"])

    def test_no_games_on_record_is_an_answer(self) -> None:
        client, transport = a_client()
        transport.respond("/v2/pvp/games", body=[], times=2)
        rows, problems = fetch_account_rows(client, areas=[PVP_GAMES.area])
        self.assertEqual([], problems)
        self.assertTrue(area_row_of(rows, PVP_GAMES.area)["observed"])
        self.assertEqual([], [r for r in rows if r.get("kind") == PVP_GAMES.kind])

    def test_the_games_are_not_asked_for_without_the_pvp_permission(self) -> None:
        client, transport = a_client(["account"])
        rows, _ = fetch_account_rows(client, areas=[PVP_GAMES.area])
        self.assertIn("pvp", area_row_of(rows, PVP_GAMES.area)["error"])
        self.assertEqual([], [c for c in transport.calls if "pvp/games" in c.url])

    def test_super_adventure_box_is_read_per_character(self) -> None:
        # The one character address the whole character record does not carry.
        client, transport = a_client()
        transport.respond("/v2/characters?", body=["Babyrasta", "Chino"], times=1)
        transport.respond("/v2/characters/Babyrasta/sab",
                          body={"zones": [{"id": 1, "mode": "infantile"}], "unlocks": [], "songs": []},
                          times=2)
        transport.respond("/v2/characters/Chino/sab", body={"zones": [], "unlocks": [], "songs": []},
                          times=2)
        rows, problems = fetch_account_rows(client, areas=["sab"])
        self.assertEqual([], problems, problems)
        said = [r for r in rows if r.get("kind") == "character_sab"]
        self.assertEqual(["Babyrasta", "Chino"], [r["name"] for r in said])
        self.assertEqual([{"id": 1, "mode": "infantile"}], said[0]["value"]["zones"])
        self.assertTrue(area_row_of(rows, "sab")["observed"])

    def test_one_character_failing_does_not_lose_the_others(self) -> None:
        client, transport = a_client()
        transport.respond("/v2/characters?", body=["Babyrasta", "Chino"], times=1)
        transport.respond("/v2/characters/Babyrasta/sab", body={"zones": []}, times=2)
        transport.queue("/v2/characters/Chino/sab", [Stub(status=500, body={"text": "boom"})] * 6)
        rows, problems = fetch_account_rows(client, areas=["sab"])
        self.assertEqual(["Babyrasta"], [r["name"] for r in rows if r.get("kind") == "character_sab"])
        self.assertFalse(area_row_of(rows, "sab")["observed"])
        self.assertEqual(1, len(problems), problems)


class TheWholeCharacterTests(unittest.TestCase):
    def test_the_whole_record_is_kept_beside_the_fields_the_plan_reads(self) -> None:
        whole = {"name": "Babyrasta", "race": "Norn", "level": 80, "profession": "Warrior",
                 "age": 100, "crafting": [{"discipline": "Weaponsmith", "rating": 500, "active": True}],
                 "backstory": ["7dc2bd3b"], "recipes": [1, 2, 3], "training": [{"id": 1, "spent": 49}],
                 "skills": {"pve": {"heal": 9153}}, "specializations": {"pve": [{"id": 4}]},
                 "build_tabs": [{"tab": 1, "is_active": True}], "equipment": []}
        client, transport = a_client()
        transport.respond("/v2/characters?", body=["Babyrasta"], times=1)
        transport.handle("/v2/characters", lambda call: Stub(status=200, body=[whole]))
        rows, problems = fetch_account_rows(client, areas=["characters", "character_records"])
        self.assertEqual([], problems, problems)
        kept = next(r for r in rows if r.get("kind") == "character_record")
        self.assertEqual("Babyrasta", kept["name"])
        for field in ("backstory", "recipes", "training", "skills", "specializations", "build_tabs"):
            self.assertIn(field, kept["value"],
                          f"{field} is an address of its own in the API and arrives here for free")
        # And the fields the plan reads are still their own row.
        self.assertTrue(any(r.get("kind") == "character" for r in rows))
        # The whole record is its own area, on the slow cycle: it weighs
        # 28,131 bytes a character and the fast cycle runs every ten minutes.
        self.assertEqual(("character_record",), AREA_ROWS["character_records"])
        self.assertNotIn("character_record", AREA_ROWS["characters"])


class WhatTheHealthWindowSaysTests(unittest.TestCase):
    """A read that quietly left areas unread must not look perfect."""

    def test_a_read_with_no_problems_says_nothing_extra(self) -> None:
        from compass.health import _areas_not_read

        self.assertEqual("", _areas_not_read({"problems": []}))

    def test_one_area_unread_is_named(self) -> None:
        from compass.health import _areas_not_read

        said = _areas_not_read({"problems": ["unlocked dyes: 403 requires scope unlocks"]})
        self.assertEqual("1 area not read: unlocked dyes: 403 requires scope unlocks", said)

    def test_several_say_how_many_and_the_first(self) -> None:
        from compass.health import _areas_not_read

        said = _areas_not_read({"problems": ["guild G1 log: 403", "guild G1 stash: 403", "x: y"]})
        self.assertTrue(said.startswith("3 areas not read, the first: guild G1 log: 403"), said)


class AnOlderReaderReadsItTests(unittest.TestCase):
    """A snapshot carrying kinds a reader does not know is read without a fault.

    The other PC may still be running the export at N:/GW2 Compass/compass/36d5d7b
    for a while, and it has never heard of "outfits" or "character_record".  That
    proof is run by hand against the export itself (it needs the NAS); this is
    the same snapshot through the reader in this tree, which must ignore what it
    does not know just as completely.
    """

    def a_snapshot(self, root) -> None:
        import gzip
        import json

        day = root / "market" / "account" / "2026-09-20"
        day.mkdir(parents=True, exist_ok=True)
        rows = [
            {"kind": "area", "area": "wallet", "observed": True},
            {"kind": "wallet", "value": [{"id": 1, "value": 12345}]},
            {"kind": "area", "area": "outfits", "observed": True},
            {"kind": "outfits", "value": [7, 12, 99]},
            {"kind": "guild", "id": "G1", "leader": False, "value": {"name": "First"}},
            {"kind": "character_sab", "name": "Babyrasta", "value": {"zones": []}},
            {"kind": "character_record", "name": "Babyrasta", "value": {"level": 80}},
            {"kind": "area", "area": "characters", "observed": True},
            {"kind": "character", "name": "Babyrasta", "level": 80, "profession": "Warrior",
             "race": "Norn", "age_seconds": 100, "crafting": []},
        ]
        with gzip.open(day / "120000-abcdef12.jsonl.gz", "wt", encoding="utf-8") as out:
            out.write(json.dumps({"_compass": {"kind": "account", "endpoint": "account",
                                               "started_at": "2026-09-20T12:00:00+00:00"}})
                      + "\n")
            for row in rows:
                out.write(json.dumps(row) + "\n")

    def test_the_kinds_it_knows_still_load(self) -> None:
        from compass.account import AccountState

        from tests.compass_support import temp_root

        root = temp_root() / "archive"
        self.a_snapshot(root)
        state = AccountState.load(root)
        self.assertTrue(state.loaded)
        self.assertEqual(["Babyrasta"], [c.name for c in state.characters])
        self.assertEqual(12345, state.wallet.get(1))
        self.assertTrue(state.area_observed("outfits"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
