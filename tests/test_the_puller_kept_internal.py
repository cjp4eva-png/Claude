"""The puller kept internal (block 40, section 5; THE list item 178, his "we need to keep things internal as much
as possible WHERE possible"): gw2.app's daily and weekly feeds go, and every reader moves to the game's own data on
disk - the timers to the schedule with Compass's own additions, the vault's listings to the game's, today's fractals
and the rift maps to the achievement categories (read again after each daily reset), the agents to the wiki's table
with the game's map data, the story times to a copy kept once; his WvW match is recorded by the account job, key-less.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import gw2app, tasks
from compass.account import AccountState, fetch_account_rows
from compass.manifest import SourceEntry
from compass.sources.arenanet import ENDPOINTS, ArenaNetSource
from tests.compass_support import temp_root
from tests.support import make_client


class NoFeedIsPulled(unittest.TestCase):
    def test_the_tables_are_empty(self) -> None:
        self.assertEqual({}, gw2app.FEEDS)
        self.assertEqual((), gw2app.DAILY_ITEMS, "the Black Lion Chest's page is read like every other page now")

    def test_neither_the_viewer_copy_nor_the_publisher_carries_the_old_feeds(self) -> None:
        from compass.local_copy import LOAD_PARTS, PARTS
        from compass.published_parts import puller_parts

        self.assertNotIn("reference/gw2app/feeds", [f for p in PARTS for f in p.folders])
        self.assertNotIn("gw2app", LOAD_PARTS)
        root = temp_root()
        for rel in ("reference/gw2app/items/1.json", "reference/gw2app/feeds/timers.json"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("{}", encoding="utf-8")

        class Settings:
            class reference:
                directory = str(root / "reference")

            class storage:
                state_directory = str(root / "state")

        class Written:
            @staticmethod
            def drain():
                return None

        part = next(p for p in puller_parts(Settings, Written) if p.name == "gw2app")
        published = [rel for _, rel in part.files()]
        self.assertEqual(["reference/gw2app/items/1.json"], published, "the pages, never the feeds folder")


class TheCategoriesAreReadAfterEachReset(unittest.TestCase):
    def a_source(self) -> ArenaNetSource:
        spec = next(e for e in ENDPOINTS if e.name == "api-achievement-categories")
        return ArenaNetSource(spec, lambda: None)

    def entry(self, asked: str) -> SourceEntry:
        return SourceEntry(name="api-achievement-categories", fetched_at=asked, last_checked=asked, game_build=207970,
                           status="current", file="api-achievement-categories/achievements-categories.jsonl")

    def test_a_copy_asked_before_the_reset_is_due_after_it(self) -> None:
        store = type("Store", (), {"game_build": 207970, "cadence_days": staticmethod(lambda name: 0)})()
        now = _dt.datetime(2026, 10, 2, 0, 30, tzinfo=_dt.timezone.utc)
        due = self.a_source().is_due(self.entry("2026-10-01T23:20:02+00:00"), now, store)
        self.assertEqual((True, "the game's daily lists turned over at the daily reset (00:00 UTC)"), due)
        self.assertEqual((False, "game build 207970 unchanged"),
                         self.a_source().is_due(self.entry("2026-10-02T00:05:00+00:00"), now, store),
                         "asked after the reset: the build alone decides")

    def test_only_the_categories_carry_that_clock(self) -> None:
        self.assertEqual(["api-achievement-categories"], [e.name for e in ENDPOINTS if e.after_the_daily_reset])
        self.assertIn("api-worlds", [e.name for e in ENDPOINTS], "his world's name, kept in the reference")


class TodaysFractals(unittest.TestCase):
    def test_from_the_daily_fractals_category_by_the_day_of_its_read(self) -> None:
        from compass.server import _daily_fractals

        root = temp_root() / "reference"
        for folder, name, rows in (
                ("api-achievement-categories", "achievements-categories.jsonl",
                 [{"id": 88, "name": "Daily Fractals", "observed_at": "2026-09-30T23:20:02Z",
                   "achievements": [{"id": 1}], "tomorrow": [{"id": 2}, {"id": 3}]}]),
                ("api-achievements", "achievements.jsonl",
                 [{"id": 1, "name": "Daily Tier 4 Chaos"}, {"id": 2, "name": "Daily Tier 4 Nightmare"},
                  {"id": 3, "name": "Daily Recommended Fractal—Scale 70"}])):
            (root / folder).mkdir(parents=True, exist_ok=True)
            (root / folder / name).write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        self.assertEqual(["Daily Tier 4 Chaos"], _daily_fractals(root, _dt.datetime(2026, 9, 30, 23, 59, tzinfo=_dt.timezone.utc)))
        self.assertEqual(["Daily Recommended Fractal—Scale 70", "Daily Tier 4 Nightmare"],
                         _daily_fractals(root, _dt.datetime(2026, 10, 1, 0, 1, tzinfo=_dt.timezone.utc)),
                         "after the reset, the read's tomorrow - never yesterday's for 23 hours")
        self.assertEqual([], _daily_fractals(root, _dt.datetime(2026, 10, 2, 0, 1, tzinfo=_dt.timezone.utc)))


class HisWvwMatch(unittest.TestCase):
    MATCH = {"id": "1-2", "worlds": {"red": 1008, "blue": 1022, "green": 1001},
             "start_time": "2026-09-26T02:00:00Z", "end_time": "2026-10-03T01:58:00Z"}

    def test_the_account_job_reads_it_for_the_world_the_account_names(self) -> None:
        client, transport, _ = make_client(api_key="key")
        transport.respond("/v2/account", body={"name": "Him.1234", "world": 1022}, times=2)
        transport.respond("/v2/wvw/matches/overview", body=self.MATCH, times=2)
        rows, problems = fetch_account_rows(client, areas=["account", "wvw_match"])
        self.assertEqual([], problems)
        match = next(r for r in rows if r.get("kind") == "wvw_match")["value"]
        self.assertEqual(("1-2", 1022, "2026-09-26T02:00:00Z"), (match["id"], match["world"], match["start_time"]))
        self.assertIn("world=1022", next(c.url for c in transport.calls if "wvw/matches" in c.url))
        area = next(r for r in rows if r.get("kind") == "area" and r.get("area") == "wvw_match")
        self.assertTrue(area["observed"])

    def test_without_a_world_it_says_so(self) -> None:
        client, transport, _ = make_client(api_key="key")
        transport.respond("/v2/account", body={"name": "Him.1234"}, times=2)
        rows, _ = fetch_account_rows(client, areas=["account", "wvw_match"])
        area = next(r for r in rows if r.get("kind") == "area" and r.get("area") == "wvw_match")
        self.assertEqual((False, "the account names no world"), (area["observed"], area["error"]))

    def test_the_box_reads_it_from_his_record(self) -> None:
        account = AccountState()
        account._account_values([{"kind": "wvw_match", "value": {**self.MATCH, "world": 1022}}])
        self.assertEqual("1-2", tasks.wvw_match(account)["id"])
        now = _dt.datetime(2026, 9, 29, 5, 31, tzinfo=_dt.timezone.utc)
        self.assertEqual(_dt.datetime(2026, 9, 29, 6, 0, tzinfo=_dt.timezone.utc), tasks.next_skirmish(account.wvw_match, now))
        self.assertEqual(_dt.datetime(2026, 10, 3, 2, 0, tzinfo=_dt.timezone.utc), tasks.next_matchup(account.wvw_match, now))


class OneReaderForAMetasTime(unittest.TestCase):
    def test_the_schedule_times_a_meta_even_where_an_old_timers_feed_lies_on_disk(self) -> None:
        from compass.everywhere import Everywhere

        root = temp_root() / "reference"
        (root / "estreya").mkdir(parents=True)
        (root / "estreya" / "events.json").write_text(json.dumps({"eventCategories": [{"name": "Amnytas", "events": [
            {"key": "a", "name": "Defense of Amnytas", "offset": "00:00", "repeat": "02:00", "duration": 25,
             "location": "Amnytas", "waypoint": "[&BDQOAAA=]"}]}]}), encoding="utf-8")
        (root / "gw2app" / "feeds").mkdir(parents=True)
        (root / "gw2app" / "feeds" / "timers.json").write_text(json.dumps({"data": {"sections": [{"timers": [
            {"name": "Amnytas", "events": [{"occurrence": [{"every": {"hour": 2}, "startAt": {"minute": 7}}],
                                            "phases": [{"name": "Defense of Amnytas", "offset": {},
                                                        "duration": {"minute": 25}}]}]}]}]}}), encoding="utf-8")
        window = Everywhere(reference_dir=root).meta_window("Defense of Amnytas",
                                                            _dt.datetime(2026, 10, 1, 1, 0, tzinfo=_dt.timezone.utc))
        self.assertEqual(_dt.datetime(2026, 10, 1, 2, 0, tzinfo=_dt.timezone.utc), window.starts,
                         "the schedule's 02:00, never the old feed's 02:07")


class TheStoryTimesAreKeptOnce(unittest.TestCase):
    def test_the_copy_is_the_programs_own(self) -> None:
        from compass.mcp.stories import TIMES

        kept = json.loads(TIMES.read_text(encoding="utf-8"))
        self.assertTrue(str(TIMES).endswith(str(Path("compass") / "curated" / "story-times.json")))
        self.assertEqual(608, sum(len(s["quests"]) for season in kept["data"] for s in season["stories"]))


if __name__ == "__main__":
    unittest.main()
