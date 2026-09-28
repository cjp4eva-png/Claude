"""(phone 1, section 1) The game's servers first, Compass second.

His words, 27 September: "it should actually fetch the api first and then
compass for anything it cant get from the api".  Every look-up asks the game's
servers with his key; an error, a timeout or a spent budget answers from
Compass's newest record of the same address with the record's age said.  The
key is never returned, never logged, never written.  In recorded mode - every
truth of the build, with api_key null - the answer is what Compass recorded.

The same truth on his real records is run by tools/phone_truths.py and quoted
in the report; these pin the rules.
"""

from __future__ import annotations

import datetime as _dt
import io
import json
import logging
import time
import unittest
from pathlib import Path

from gw2api.errors import TransportError
from gw2api.transport import Headers, HTTPResponse

from compass.archive import SnapshotWriter
from compass.mcp import live
from compass.mcp.live import GameServers, Records, split_address, template_of, without_the_key

from tests.compass_support import temp_root

KEY = "ABCDEF01-2345-6789-ABCD-EF0123456789ABCDEF01-2345-6789-ABCD-EF0123456789"
NOW = _dt.datetime(2026, 9, 27, 22, 30, tzinfo=_dt.timezone.utc)


def write_record(archive: Path, kind: str, rows: list[dict], *, at: _dt.datetime, job: str = "") -> Path:
    writer = SnapshotWriter.start(archive / "market", kind, "0123456789abcdef", at)
    writer.write_header({"kind": kind, "job": job or kind, "started_at": at.isoformat(), "source": "gw2_api"})
    writer.write_rows(rows)
    return writer.finish({"records": len(rows), "problems": [], "complete": True,
                          "finished_at": at.isoformat()})


def area(name: str, observed: bool = True, error: str = "") -> dict:
    row = {"kind": "area", "area": name, "observed": observed}
    if error:
        row["error"] = error
    return row


class FakeTransport:
    """The game's servers as a test wants them: an answer, a status, or silence."""

    def __init__(self, *, body=None, status: int = 200, fail: Exception | None = None, delay: float = 0.0):
        self.body, self.status, self.fail, self.delay = body, status, fail, delay
        self.asked: list[tuple[str, dict]] = []

    def request(self, method, url, *, headers=None, timeout=30.0):  # noqa: ANN001
        self.asked.append((url, dict(headers or {})))
        if self.delay:
            time.sleep(self.delay)
        if self.fail is not None:
            raise self.fail
        return HTTPResponse(status=self.status, url=url, headers=Headers({"Content-Type": "application/json"}),
                            body=json.dumps(self.body).encode("utf-8"))


def a_store(root: Path) -> Path:
    """An archive with one holdings record, its account part and one whole account record."""
    archive = root / "archive"
    write_record(archive, "holdings", [
        {"item_id": 19721, "count": 250, "location": "materials"},
        {"item_id": 19721, "count": 3, "location": "character", "character": "Remamis"},
        {"item_id": 24, "count": 1, "location": "bank", "binding": "Account"},
        area("materials"), area("bank"), area("shared"), area("characters"), area("character:Remamis"),
    ], at=NOW - _dt.timedelta(minutes=9), job="holdings")
    write_record(archive, "account", [
        {"kind": "wallet", "value": [{"id": 1, "value": 78593289}, {"id": 2, "value": 388738}]},
        area("wallet"), {**area("characters"), "names": ["Remamis", "Ñengo"]},
        {"kind": "character", "name": "Remamis", "level": 80},
    ], at=NOW - _dt.timedelta(minutes=9), job="holdings")
    write_record(archive, "account", [
        {"kind": "achievements", "value": [{"id": 8936, "current": 1, "max": 1, "done": True},
                                           {"id": 8955, "current": 1, "max": 1, "done": True}]},
        area("achievements"),
        {"kind": "masteries", "value": [{"id": 16, "level": 0}]}, area("masteries"),
        {"kind": "mount_types", "value": ["raptor", "skyscale"]}, area("mount_types"),
        {"kind": "key", "value": {"name": "GW2 Compass", "permissions": ["account"], "type": "APIKey"}},
        area("key"),
        {"kind": "character_story", "name": "Remamis", "value": [117, 426]}, area("story"),
        {"kind": "character_record", "name": "Remamis",
         "value": {"name": "Remamis", "level": 80, "profession": "Ranger", "backstory": ["7-53"],
                   "bags": [], "build_tabs": [{"tab": 1, "is_active": True, "build": {"name": "Power"}}]}},
        area("character_records"),
        {"kind": "guild", "id": "3E5DA747-9357-F011-8465-0228F2FB5E53", "leader": False, "value": {"level": 46}},
        area("guilds"),
        area("guild_log", False, "not asked: the guild's leader's key is needed"),
    ], at=NOW - _dt.timedelta(minutes=26), job="account")
    return archive


class TheAddress(unittest.TestCase):
    def test_every_way_of_writing_an_address_is_the_same_address(self):
        for said in ("account/wallet", "/v2/account/wallet", "v2/account/wallet",
                     "https://api.guildwars2.com/v2/account/wallet"):
            self.assertEqual(split_address(said), ("account/wallet", {}), said)
        self.assertEqual(split_address("/v2/account/achievements?ids=8936,8955"),
                         ("account/achievements", {"ids": "8936,8955"}))

    def test_nothing_but_the_games_own_api_is_read(self):
        for said in ("https://example.com/v2/account", "", "../../etc", "account/../tokeninfo"):
            with self.assertRaises(ValueError, msg=said):
                split_address(said)

    def test_a_character_or_a_guild_in_the_path_is_the_lists_own_name(self):
        self.assertEqual(template_of("characters/Supply Side Jesùs/quests"), "characters/:id/quests")
        self.assertEqual(template_of("guild/3E5DA747-9357-F011-8465-0228F2FB5E53/log"), "guild/:id/log")
        self.assertEqual(template_of("commerce/transactions/history/buys"), "commerce/transactions/history/buys")
        # One character whole: not a route of its own in the API's list, but an address that answers.
        self.assertEqual(template_of("characters/Ñengo"), "characters/:id")

    def test_the_list_of_keyed_addresses_is_the_apis_own_seventy_seven(self):
        self.assertEqual(len(live.KEYED_ADDRESSES), 77)
        self.assertEqual(len(set(live.KEYED_ADDRESSES)), 77)


class TheKeyNeverLeaves(unittest.TestCase):
    def test_tokeninfo_answers_without_its_id_which_is_the_key(self):
        said = without_the_key("tokeninfo", {"id": KEY, "name": "GW2 Compass", "permissions": ["account"]}, KEY)
        self.assertNotIn("id", said)
        self.assertNotIn(KEY, json.dumps(said))

    def test_the_key_is_taken_out_wherever_it_is(self):
        said = without_the_key("account", {"a": [{"b": f"key={KEY}"}], KEY: 1}, KEY)
        self.assertNotIn(KEY, json.dumps(said))
        self.assertIn(live.KEY_WORDS, json.dumps(said))

    def test_a_new_key_is_never_made(self):
        transport = FakeTransport(body={"subtoken": "x"})
        servers = GameServers(key=KEY, archive_directory=temp_root() / "archive", transport=transport)
        reading = servers.read("createsubtoken?permissions=account")
        self.assertEqual(transport.asked, [])
        self.assertEqual(reading.source, "none")
        self.assertIn("never asked", reading.problem)

    def test_a_question_never_passes_a_key_of_its_own(self):
        servers = GameServers(key=KEY, archive_directory=temp_root() / "archive", transport=FakeTransport())
        with self.assertRaises(ValueError):
            servers.read("account/wallet?access_token=SOMEONE-ELSES")

    def test_the_key_goes_in_the_header_and_nowhere_in_the_log(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            transport = FakeTransport(body={"id": KEY, "name": "GW2 Compass"})
            servers = GameServers(key=KEY, archive_directory=temp_root() / "archive", transport=transport)
            reading = servers.read("tokeninfo")
            broken = GameServers(key=KEY, archive_directory=temp_root() / "archive",
                                 transport=FakeTransport(fail=TransportError(f"reset while sending {KEY}")))
            failed = broken.read("account/wallet")
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        url, headers = transport.asked[0]
        self.assertEqual(headers.get("Authorization"), f"Bearer {KEY}")
        self.assertNotIn(KEY, url)
        self.assertNotIn(KEY, stream.getvalue())
        self.assertNotIn(KEY, json.dumps(reading.value))
        self.assertNotIn(KEY, failed.why_not_live + failed.problem + json.dumps(failed.stamp()))


class TheServersFirst(unittest.TestCase):
    def setUp(self):
        self.archive = a_store(temp_root())

    def test_an_answer_from_the_servers_says_so(self):
        transport = FakeTransport(body=[{"id": 1, "value": 80000000}])
        servers = GameServers(key=KEY, archive_directory=self.archive, transport=transport)
        reading = servers.read("account/wallet")
        self.assertEqual(reading.source, "servers")
        self.assertEqual(reading.value, [{"id": 1, "value": 80000000}])
        self.assertTrue(reading.words.startswith("from the game's servers at "))
        self.assertEqual(len(transport.asked), 1)

    def test_a_server_error_falls_back_to_the_record_with_its_age(self):
        servers = GameServers(key=KEY, archive_directory=self.archive, now=lambda: NOW,
                              transport=FakeTransport(body={"text": "ErrBackendUnavailable"}, status=503))
        reading = servers.read("account/wallet")
        self.assertEqual(reading.source, "record")
        self.assertEqual(reading.value, [{"id": 1, "value": 78593289}, {"id": 2, "value": 388738}])
        self.assertIn("503", reading.why_not_live)
        self.assertAlmostEqual(reading.age_minutes, 9.0, places=3)
        self.assertIn("9 minutes old", reading.words)

    def test_a_timeout_falls_back_to_the_record_at_once(self):
        servers = GameServers(key=KEY, archive_directory=self.archive, now=lambda: NOW, timeout=0.5,
                              transport=FakeTransport(fail=TransportError("timed out"), delay=0.5))
        started = time.perf_counter()
        reading = servers.read("account/masteries")
        took = time.perf_counter() - started
        self.assertEqual(reading.source, "record")
        self.assertEqual(reading.value, [{"id": 16, "level": 0}])
        self.assertIn("did not answer within 0.5 seconds", reading.why_not_live)
        self.assertIn("26 minutes old", reading.words)
        self.assertLess(took, 3.0)

    def test_a_spent_budget_answers_from_the_record(self):
        budget = live.Budget(capacity=1, refill_per_second=0.001, level=0)
        servers = GameServers(key=KEY, archive_directory=self.archive, budget=budget, now=lambda: NOW,
                              transport=FakeTransport(body=[]))
        reading = servers.read("account/wallet")
        self.assertEqual(reading.source, "record")
        self.assertIn("rate limit", reading.why_not_live)

    def test_with_no_key_the_record_answers_and_says_why(self):
        servers = GameServers(key=None, archive_directory=self.archive, now=lambda: NOW)
        reading = servers.read("account/mounts/types")
        self.assertEqual(reading.source, "record")
        self.assertEqual(reading.value, ["raptor", "skyscale"])
        self.assertIn("no key", reading.why_not_live)

    def test_nothing_on_record_is_said_never_a_blank(self):
        servers = GameServers(key=None, archive_directory=self.archive, now=lambda: NOW)
        for address, words in (("account/dyes", "hold no reading of it yet"),
                               ("guild/3E5DA747-9357-F011-8465-0228F2FB5E53/log", "refused"),
                               ("account/mail", "not active"),
                               ("characters/Nobody/quests", "no character called Nobody")):
            reading = servers.read(address)
            self.assertEqual(reading.source, "none", address)
            self.assertIn(words, reading.problem, address)
            self.assertTrue(reading.words.startswith("from nowhere: "), address)


class RecordedMode(unittest.TestCase):
    """Every area the records carry comes back as Compass recorded it."""

    def setUp(self):
        self.archive = a_store(temp_root())
        self.servers = GameServers(key=KEY, archive_directory=self.archive, mode="recorded",
                                   transport=FakeTransport(body="never asked"), now=lambda: NOW)

    def test_recorded_mode_never_asks_the_servers(self):
        self.servers.read("account/wallet")
        self.assertEqual(self.servers.client().transport.asked if self.servers._client else [], [])

    def test_each_recorded_area_answers_what_was_recorded(self):
        expect = {
            "account/wallet": [{"id": 1, "value": 78593289}, {"id": 2, "value": 388738}],
            "account/materials": [{"id": 19721, "count": 250}],
            "account/bank": [{"id": 24, "count": 1, "binding": "Account"}],
            "account/inventory": [],
            "account/achievements": [{"id": 8936, "current": 1, "max": 1, "done": True},
                                     {"id": 8955, "current": 1, "max": 1, "done": True}],
            "account/masteries": [{"id": 16, "level": 0}],
            "account/mounts/types": ["raptor", "skyscale"],
            "characters": ["Remamis", "Ñengo"],
            "characters/Remamis/quests": [117, 426],
            "characters/Remamis/inventory": [{"id": 19721, "count": 3}],
            "characters/Remamis/core": {"name": "Remamis", "level": 80, "profession": "Ranger"},
            "characters/Remamis": {"name": "Remamis", "level": 80, "profession": "Ranger", "backstory": ["7-53"],
                                   "bags": [], "build_tabs": [{"tab": 1, "is_active": True,
                                                               "build": {"name": "Power"}}]},
            "characters/Remamis/backstory": {"backstory": ["7-53"]},
            "characters/Remamis/buildtabs/active": {"tab": 1, "is_active": True, "build": {"name": "Power"}},
            "guild/3E5DA747-9357-F011-8465-0228F2FB5E53": {"level": 46},
            "tokeninfo": {"name": "GW2 Compass", "permissions": ["account"], "type": "APIKey"},
        }
        for address, value in expect.items():
            reading = self.servers.read(address)
            self.assertEqual(reading.source, "record", address)
            self.assertEqual(reading.value, value, address)
            self.assertIn("answer from its records only", reading.why_not_live)

    def test_ids_cut_an_answer_the_way_the_servers_would(self):
        reading = self.servers.read("account/achievements", {"ids": "8955"})
        self.assertEqual(reading.value, [{"id": 8955, "current": 1, "max": 1, "done": True}])

    def test_a_newer_record_that_did_not_read_an_area_does_not_hide_the_older_one(self):
        write_record(self.archive, "account", [{"kind": "wallet", "value": [{"id": 1, "value": 5}]}, area("wallet")],
                     at=NOW - _dt.timedelta(minutes=1), job="holdings")
        self.assertEqual(self.servers.read("account/wallet").value, [{"id": 1, "value": 5}])
        self.assertEqual(self.servers.read("account/masteries").value, [{"id": 16, "level": 0}])


class TheGamesOwnLists(unittest.TestCase):
    """A public address the servers cannot answer comes from Compass's copy of the game's list -
    never "Compass keeps no record" while the list is on his disk."""

    def setUp(self):
        root = temp_root()
        folder = root / "reference" / "api-items"
        folder.mkdir(parents=True)
        rows = [{"_compass": {"endpoint": "items"}},
                {"id": 81462, "name": "Warbringer", "type": "Back", "observed_at": "2026-09-15T22:00:00+00:00",
                 "game_build": 207109}]
        (folder / "items.jsonl").write_text("".join(json.dumps(r) + chr(10) for r in rows), encoding="utf-8")
        self.servers = GameServers(key=None, archive_directory=root / "archive", mode="recorded",
                                   reference_directory=root / "reference", now=lambda: NOW)

    def test_one_thing_by_its_id(self):
        reading = self.servers.read("/v2/items/81462")
        self.assertEqual(reading.source, "list")
        self.assertEqual(reading.value, {"id": 81462, "name": "Warbringer", "type": "Back"})
        self.assertIn("Compass's copy of the game's own list, read 15 September", reading.words)

    def test_ids_and_the_index(self):
        self.assertEqual(self.servers.read("items", {"ids": "81462,1"}).value[0]["name"], "Warbringer")
        self.assertEqual(self.servers.read("items").value, [81462])

    def test_a_thing_the_list_does_not_have_is_said(self):
        reading = self.servers.read("items/5")
        self.assertEqual(reading.source, "none")
        self.assertIn("has no 5", reading.problem)

    def test_an_address_no_list_holds_is_said(self):
        reading = self.servers.read("commerce/prices/19721")
        self.assertIn("keeps no copy", reading.problem)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
