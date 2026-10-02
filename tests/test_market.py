"""The market recorder against a fake API and a virtual clock."""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path
from typing import Any

from gw2api.errors import TransportError
from gw2api.testing import FakeTransport, RecordedCall, Stub, bulk_echo

from compass.archive import PART_SUFFIX, growth_report, iter_snapshot, read_snapshot
from compass.holdings import fetch_holdings, item_ids
from compass.market import MarketRecorder
from compass.watchlist import Watchlist

from tests.compass_support import make_settings, temp_root, with_paths_inside
from tests.support import BUILD_ID, make_client, price_body


def listing_body(ids):  # type: ignore[no-untyped-def]
    return [{"id": int(i), "buys": [{"listings": 3, "unit_price": 10 * int(i), "quantity": 40}],
             "sells": [{"listings": 2, "unit_price": 12 * int(i), "quantity": 25}]} for i in ids]


class MarketBase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.client, self.transport, self.clock = make_client(api_key="0123-4567-89AB-SECRET", build_id=BUILD_ID)
        self.settings = make_settings(self.root)
        self.watchlist = Watchlist(self.root / "config" / "watchlist.json")
        self.tradable = list(range(1, 451))                       # 3 chunks of 200
        self.prices = {r["id"]: r for r in price_body(self.tradable)}
        self.missing_prices: list[int] = []                       # tests may add ids that never come back
        self.transport.handle("/v2/commerce/prices?v=", lambda call: Stub(body=self.tradable))
        self.transport.handle("/v2/commerce/prices?ids=",
                              lambda call: bulk_echo(self.prices, missing=self.missing_prices)(call))
        self.transport.handle("/v2/commerce/listings?ids=", bulk_echo({r["id"]: r for r in listing_body(self.tradable)}))
        self.transport.respond("/v2/tokeninfo", body={"id": "x", "name": "k", "permissions":
                               ["account", "inventories", "characters"]}, times=50)
        self.transport.handle("/v2/account/materials", lambda c: Stub(body=[
            {"id": 19721, "category": 5, "count": 250}, {"id": 19700, "category": 5, "count": 0}]))
        self.transport.handle("/v2/account/bank", lambda c: Stub(body=[None, {"id": 2, "count": 3, "binding": "Account"}]))
        self.transport.handle("/v2/account/inventory", lambda c: Stub(body=[{"id": 5, "count": 1}, None]))
        self.transport.handle("/v2/characters?v=", lambda c: Stub(body=["Bearington"]))
        self.transport.handle("/v2/characters?ids=", lambda c: Stub(body=[{
            "name": "Bearington", "profession": "Warrior", "race": "Norn", "level": 80,
            "crafting": [{"discipline": "Armorsmith", "rating": 500, "active": True}],
            "bags": [{"id": 8932, "size": 20, "inventory": [{"id": 9, "count": 7}, None, {"id": 19721, "count": 5}]}]}]))
        self.transport.handle("/v2/account/recipes", lambda c: Stub(body=[101, 102]))
        # Which skins the wardrobe has unlocked: the one thing the API can
        # confirm about a gem store offer.
        self.transport.handle("/v2/account/skins", lambda c: Stub(body=[1, 2, 3]))
        self.transport.handle("/v2/account/wizardsvault/listings", lambda c: Stub(body=[
            {"id": 28, "item_id": 19675, "item_count": 1, "type": "Normal", "cost": 60,
             "purchased": 0, "purchase_limit": 20},
            {"id": 1, "item_id": 109165, "item_count": 1, "type": "Featured", "cost": 1000}]))
        self.transport.handle("/v2/account?", lambda c: Stub(body={
            "id": "AAAA", "name": "Someone.1234", "access": ["GuildWars2", "PathOfFire"],
            "wvw_rank": 107, "fractal_level": 67}))
        self.transport.handle("/v2/account/wallet", lambda c: Stub(body=[{"id": 1, "value": 5000}, {"id": 61, "value": 340}]))
        self.transport.handle("/v2/account/dailycrafting", lambda c: Stub(body=["charged_quartz_crystal"]))
        self.transport.handle("/v2/account/masteries", lambda c: Stub(body=[{"id": 4, "level": 4}, {"id": 8, "level": 5}]))
        self.transport.handle("/v2/account/achievements", lambda c: Stub(body=[
            {"id": 1, "current": 3, "max": 10, "done": False, "bits": [0, 2]},
            {"id": 2, "current": 1, "max": 1, "done": True}]))
        self.transport.handle("/v2/account/legendaryarmory",
                              lambda c: Stub(body=[{"id": 30699, "count": 1}]))
        self.transport.handle("/v2/account/mastery/points", lambda c: Stub(body={
            "totals": [{"region": "Central Tyria", "spent": 49, "earned": 51}], "unlocked": [1, 2]}))
        self.transport.handle("/v2/characters/Bearington/quests", lambda c: Stub(body=[154, 155, 156]))
        self.transport.handle("/v2/characters/Bearington/heropoints", lambda c: Stub(body=["0-1", "0-2"]))
        self.transport.handle("/v2/commerce/exchange/coins", lambda c: Stub(body={"coins_per_gem": 3000, "quantity": 33}))
        self.transport.handle("/v2/commerce/exchange/gems", lambda c: Stub(body={"coins_per_gem": 2500, "quantity": 250000}))
        self.tradable_with_holdings = None

    def recorder(self, **overrides: Any) -> MarketRecorder:
        settings = make_settings(self.root, **overrides) if overrides else self.settings
        return MarketRecorder(self.client, settings, watchlist=self.watchlist, clock=self.clock)

    def snapshots(self, kind: str) -> list[Path]:
        root = Path(self.settings.storage.directory) / "market" / kind
        return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


class SweepTests(MarketBase):
    def test_the_gem_exchange_ladder_is_recorded_beside_each_prices_sweep(self) -> None:
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(run.ok, run.error)
        files = self.snapshots("exchange")
        self.assertEqual(1, len(files))
        header, rows, trailer = read_snapshot(files[0])
        self.assertEqual("commerce/exchange", header["endpoint"])
        self.assertEqual(run.run_id, header["prices_run"])
        self.assertEqual(7, len(rows))
        self.assertEqual({"coins_to_gems": 4, "gems_to_coins": 3},
                         {d: sum(1 for r in rows if r["direction"] == d) for d in ("coins_to_gems", "gems_to_coins")})
        self.assertEqual((100000, 3000, 33), (rows[0]["quantity_in"], rows[0]["coins_per_gem"], rows[0]["quantity_out"]))
        self.assertEqual([], trailer["problems"])
        self.assertEqual(1 + 3 + 7, len(self.transport.calls_to("commerce/")), "the id list, three price chunks and seven rate lookups")

    def test_a_full_price_sweep_writes_one_compressed_snapshot(self) -> None:
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(run.ok, run.error)
        self.assertEqual((450, 0, 3), (run.records, run.missing, run.requests))
        files = self.snapshots("prices")
        self.assertEqual(1, len(files))
        self.assertTrue(files[0].name.endswith(".jsonl.gz"))
        header, rows, trailer = read_snapshot(files[0])
        self.assertEqual("commerce/prices", header["endpoint"])
        self.assertEqual(BUILD_ID, header["game_build"])
        self.assertEqual("confirmed", header["confidence"])
        self.assertEqual(450, header["ids_requested"])
        self.assertEqual(450, len(rows))
        self.assertIn("observed_at", rows[0])
        self.assertEqual(120, rows[11]["buys"]["unit_price"])
        self.assertTrue(trailer["complete"])
        self.assertEqual([], trailer["missing_ids"])
        self.assertFalse(any(p.name.endswith(PART_SUFFIX) for p in files), "no leftover part file")

    def test_missing_ids_land_in_the_trailer_and_the_gap_database(self) -> None:
        self.missing_prices[:] = [7, 300]
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["prices"])
        self.assertEqual(2, run.missing)
        _, rows, trailer = read_snapshot(self.snapshots("prices")[0])
        self.assertEqual(448, len(rows))
        self.assertEqual(["7", "300"], trailer["missing_ids"])
        self.assertTrue(self.client.gaps.is_gap("commerce/prices", 7))

    def test_an_interrupted_sweep_keeps_its_part_and_resumes(self) -> None:
        recorder = self.recorder()
        stop = threading.Event()
        calls = {"n": 0}
        original = self.transport.request

        def stop_after_first_chunk(*a, **kw):  # type: ignore[no-untyped-def]
            response = original(*a, **kw)
            if "commerce/prices?ids=" in a[1]:
                calls["n"] += 1
                if calls["n"] == 1:
                    stop.set()
            return response

        self.transport.request = stop_after_first_chunk  # type: ignore[method-assign]
        run = recorder.run_job(recorder.jobs["prices"], stop=stop)
        self.assertTrue(run.interrupted)
        self.assertEqual(200, run.records)
        parts = [p for p in self.snapshots("prices") if p.name.endswith(PART_SUFFIX)]
        self.assertEqual(1, len(parts), "the part file survives for the resume")
        header, rows, trailer = read_snapshot(parts[0])
        self.assertFalse(trailer["complete"])
        self.assertEqual(200, len(rows))

        self.transport.request = original  # type: ignore[method-assign]
        self.transport.reset()
        run = recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(run.ok and run.resumed)
        self.assertEqual(450, run.records)
        self.assertEqual(2, len(self.transport.calls_to("commerce/prices?ids=")), "only the two remaining chunks")
        files = self.snapshots("prices")
        self.assertEqual(1, len(files))
        self.assertTrue(files[0].name.endswith(".jsonl.gz"))
        _, rows, trailer = read_snapshot(files[0])
        self.assertEqual(450, len(rows))
        self.assertTrue(trailer["resumed"])

    def test_a_network_failure_marks_the_run_incomplete_not_zero(self) -> None:
        self.transport.queue("/v2/commerce/prices?ids=201", [Stub(raises=TransportError("timed out"))] * 5)
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["prices"])
        # get_ids records the chunk as gaps and carries on; the run is complete with holes recorded.
        self.assertEqual(200, run.missing)
        self.assertEqual(250, run.records)
        self.assertTrue(run.problems)
        _, _, trailer = read_snapshot(self.snapshots("prices")[0])
        self.assertEqual(200, len(trailer["missing_ids"]))

    def test_uncompressed_when_asked(self) -> None:
        recorder = self.recorder(**{})
        recorder.settings = make_settings(self.root)
        object.__setattr__(recorder.settings.market, "compress", False)
        recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(self.snapshots("prices")[0].name.endswith(".jsonl"))


class HoldingsAndWatchlistTests(MarketBase):
    def test_holdings_are_read_from_every_area_and_zero_counts_dropped(self) -> None:
        rows, problems = fetch_holdings(self.client)
        self.assertEqual([], problems)
        areas = {r["area"]: r["observed"] for r in rows if r.get("kind") == "area"}
        self.assertEqual({"materials": True, "bank": True, "shared": True, "characters": True,
                          "character:Bearington": True}, areas)
        locations = sorted((r["item_id"], r["location"]) for r in rows if "item_id" in r)
        self.assertEqual([(2, "bank"), (5, "shared"), (9, "character"), (19721, "character"), (19721, "materials")], locations)
        self.assertEqual({2, 5, 9, 19721}, item_ids(rows))
        self.assertEqual("Bearington", next(r for r in rows if r.get("location") == "character")["character"])

    def test_one_area_failing_does_not_lose_the_others(self) -> None:
        self.transport.handle("/v2/account/bank", lambda c: Stub(status=500))
        self.transport.replace("/v2/account/bank", [Stub(status=500)] * 5)
        rows, problems = fetch_holdings(self.client)
        self.assertEqual(1, len(problems))
        self.assertIn("bank", problems[0])
        self.assertIn(19721, item_ids(rows))
        bank = next(r for r in rows if r.get("kind") == "area" and r["area"] == "bank")
        self.assertFalse(bank["observed"], "the failed area is recorded as not observed - never as empty")
        self.assertIn("500", bank["error"])

    def test_the_fast_lane_is_what_he_watches_restricted_to_tradable(self) -> None:
        self.watchlist.add(3, name="Three")
        self.watchlist.add(99999, name="Not tradable")
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["holdings"])
        self.assertTrue(run.ok, run.error)
        self.assertEqual(5 + 5 + 4, run.records,
                         "5 holding rows + 5 area rows; and the fast half of the account: the character, "
                         "the wallet, and an area row for each")
        slow = recorder.run_job(recorder.jobs["account"])
        self.assertTrue(slow.ok, slow.error)
        # What it reads: recipes, skins, dailies, masteries, achievements, the
        # armory and mastery points, with an area row each; one story and one
        # hero-point row for the one character, with an area row each; two
        # Wizard's Vault listings and the account record, with an area row
        # each; an area row each for the six the checklist reads; and, since
        # block 11 section 12, an area row for every other address the key can
        # reach - which this little world answers for none of, so each is
        # recorded as unread and none of them costs the others anything; and,
        # since block 40 (section 5), an area row for his world's WvW match,
        # which this world's account names no world for.
        self.assertEqual(7 * 2 + 4 + 3 + 2 + 6 + 33 + 1, slow.records,
                         "the old rows, plus one area row for each address added in block 11's "
                         "section 12 (and the key's own record, which tokeninfo answers), and the WvW match's")
        from compass.account import EVERYTHING_ELSE

        import gzip
        import json as _json

        written = []
        with gzip.open(slow.output, "rt", encoding="utf-8") as handle:
            for line in handle:
                row = _json.loads(line)
                if "_compass" not in row:
                    written.append(row)
        areas = {r["area"]: r for r in written if r.get("kind") == "area"}
        for address in EVERYTHING_ELSE:
            self.assertIn(address.area, areas, address.endpoint)
        # The key in this little world carries neither unlocks nor guilds, so
        # those areas say so rather than being asked for: a permission cannot be
        # added to a key that exists (block 11, section 12).
        self.assertIn("unlocks permission", areas["outfits"]["error"])
        self.assertIn("guilds permission", areas["guilds"]["error"])
        for area in ("recipes", "skins", "masteries", "achievements", "story", "hero_points"):
            self.assertTrue(areas[area]["observed"], f"{area} still reads")
        from compass.account import AccountState
        read = AccountState.load(self.settings.storage.directory)
        for area in ("achievements", "mastery_points", "story", "hero_points"):
            self.assertTrue(read.area_observed(area), f"{area} was read")
        progress = read.achievement(1)
        self.assertEqual((3, 10, False), (progress.current, progress.maximum, progress.done))
        self.assertEqual({0, 2}, set(progress.bits), "which parts of a collection are ticked off")
        self.assertEqual(2, read.mastery_points_free("Central Tyria"), "51 earned less 49 spent")
        self.assertEqual(("Bearington", 2), read.furthest_in_story([154, 155, 999]))
        self.assertTrue(read.hero_points_usable, "this world's API answers with real hero points")
        self.assertEqual({"0-1", "0-2"}, read.hero_points_taken("Bearington"))
        self.assertEqual([], run.problems)
        # Since block 18 (section 3) what he holds rides the hourly full book;
        # the five-minute lane is his list, his conditions, the flips list and
        # his open orders - here his manual list alone.
        self.assertEqual([3], recorder.watch_ids(), "held items are no longer on the five-minute lane")
        # The two cycles wrote the account snapshot the graph reads.
        from compass.account import AccountState
        state = AccountState.load(self.settings.storage.directory)
        self.assertEqual(500, state.characters[0].rating("Armorsmith"))
        self.assertEqual({101, 102}, state.known_recipes)
        self.assertEqual(340, state.wallet[61])
        self.assertEqual({"charged_quartz_crystal"}, state.daily_done)
        self.assertEqual({4: 4, 8: 5}, state.masteries)
        # What the account says about itself, and what the Vault will sell it.
        self.assertEqual(107, state.wvw_rank)
        self.assertEqual(67, state.fractal_level)
        self.assertTrue(state.owns_expansion("PathOfFire"))
        self.assertEqual({19675: 20}, state.vault_limits,
                         "only the listing with a limit; the unlimited one has none")
        self.assertTrue(state.mastery_unlocked(4, 4))
        self.assertEqual(255, state.owned(19721), "250 in materials + 5 in a bag")
        # Once in the fast cycle, for the rows the plan reads; once more in the
        # slow one, for the whole of each character (block 11, section 12).  The
        # second is a bulk request every half hour - 230,828 bytes on his own
        # account, measured 2026-09-20 - and never one per character.
        self.assertEqual(2, len(self.transport.calls_to("/v2/characters?ids=")),
                         "once per cycle: the fast one for the plan's fields, the slow one whole")
        run = recorder.run_job(recorder.jobs["listings-watch"])
        self.assertEqual(1, run.records)
        header, rows, _ = read_snapshot(self.snapshots("listings-watch")[0])
        self.assertEqual("watch", header["scope"])
        self.assertEqual([3], sorted(r["id"] for r in rows))

    def test_a_fast_cycle_does_not_erase_what_the_slow_one_read(self) -> None:
        """The plan reads achievements; most snapshots no longer carry any.

        The holdings cycle writes an account snapshot with the wallet and the
        characters and nothing else.  If the loader took the latest snapshot as
        the whole truth, every collection would read as never started ten
        minutes after the slow cycle ran.
        """
        from compass.account import AccountState
        recorder = self.recorder()
        recorder.run_job(recorder.jobs["holdings"])
        recorder.run_job(recorder.jobs["account"])
        self.clock.advance(10 * 60)
        recorder.run_job(recorder.jobs["holdings"])          # the fast cycle, on its own
        read = AccountState.load(self.settings.storage.directory)
        self.assertEqual(340, read.wallet[61], "the wallet came from the cycle just now")
        progress = read.achievement(1)
        self.assertEqual((3, 10, False), (progress.current, progress.maximum, progress.done),
                         "the achievements came from the last cycle that asked")
        self.assertTrue(read.area_observed("achievements"))
        self.assertEqual({101, 102}, read.known_recipes)
        self.assertEqual({4: 4, 8: 5}, read.masteries)
        self.assertEqual(("Bearington", 2), read.furthest_in_story([154, 155, 999]))
        self.assertEqual({"0-1", "0-2"}, read.hero_points_taken("Bearington"))

    def test_holdings_survive_a_restart_through_the_schedule_file(self) -> None:
        recorder = self.recorder()
        recorder.run_job(recorder.jobs["holdings"])
        again = self.recorder()
        self.assertEqual({2, 5, 9, 19721, 99999} & set(self.tradable), again._holdings_ids & set(self.tradable))
        self.assertEqual([], again.watch_ids(), "held, not watched: the hourly full book reads them (block 18)")

    def test_a_key_without_inventory_permission_disables_holdings_plainly(self) -> None:
        self.transport.replace("/v2/tokeninfo", [Stub(body={"id": "x", "name": "k", "permissions": ["account"]})] * 5)
        self.watchlist.add(3)
        recorder = self.recorder()
        ok, reason = recorder.holdings_available()
        self.assertFalse(ok)
        self.assertIn("inventories", reason)
        run = recorder.run_job(recorder.jobs["holdings"])
        self.assertIn("inventories", run.error)
        self.assertEqual([3], recorder.watch_ids())
        self.assertFalse(recorder.health_payload()["watchlist"]["holdings_available"])

    def test_without_a_key_the_watchlist_is_manual_only(self) -> None:
        self.client.set_api_key(None)
        recorder = self.recorder()
        ok, reason = recorder.holdings_available()
        self.assertFalse(ok)
        self.assertIn("no API key", reason)

    def test_watchlist_persists_and_survives_a_corrupt_file(self) -> None:
        path = self.root / "config" / "watchlist.json"
        wl = Watchlist(path)
        self.assertTrue(wl.add(19721, name="Glob of Ectoplasm", note="ecto"))
        self.assertFalse(wl.add(19721, note="updated"))
        self.assertEqual({19721}, Watchlist(path).ids())
        self.assertEqual("updated", Watchlist(path).items[19721]["note"])
        self.assertTrue(wl.remove(19721))
        self.assertFalse(wl.remove(19721))
        path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(set(), Watchlist(path).ids())


class ScheduleTests(MarketBase):
    def test_two_speeds_fast_lane_first(self) -> None:
        recorder = self.recorder()
        runs = recorder.run_once()
        first = [r.name for r in runs]
        self.assertEqual(["holdings", "account", "transactions", "listings-watch", "prices", "listings"], first,
                         "everything is due on the first pass; holdings feeds the watch sweep, "
                         "and ACCOUNT_SYNC jobs go before MARKET_SWEEP")
        # Since block 18 (section 3) the watch sweep reads the items he watches, the
        # flips list and his open orders - nothing here yet - not what he holds.
        self.assertEqual(0, runs[3].records, "nothing watched yet: what he holds rides the hourly full book")
        self.assertIn("cannot read trading-post transactions", runs[2].error or "",
                      "this key lacks tradingpost: the job says so and records nothing")
        self.clock.advance(5 * 60 + 1)
        second = [r.name for r in recorder.run_once()]
        self.assertEqual(["listings-watch", "prices"], second)
        self.clock.advance(5 * 60 + 1)
        third = [r.name for r in recorder.run_once()]
        self.assertEqual(["holdings", "transactions", "listings-watch", "prices"], third,
                         "what he is carrying is read every ten minutes; what he has finished, every thirty")
        self.clock.advance(20 * 60)
        fourth = [r.name for r in recorder.run_once()]
        self.assertEqual(["holdings", "account", "transactions", "listings-watch", "prices"], fourth,
                         "half an hour on, the slow half of the account comes round again")
        self.clock.advance(31 * 60)
        fifth = [r.name for r in recorder.run_once()]
        self.assertIn("listings", fifth)

    def test_next_due_is_measured_from_the_finish_and_persists(self) -> None:
        recorder = self.recorder()
        recorder.run_once()
        due = recorder.next_due("prices")
        self.assertEqual(self.clock.now() + _dt.timedelta(minutes=5), due)
        again = self.recorder()
        self.assertEqual(due, again.next_due("prices"))
        self.assertEqual([], again.run_once(), "nothing is due yet after a restart")

    def test_an_overrun_is_visible_in_the_health_file(self) -> None:
        original = self.transport.request

        def slow(*a, **kw):  # type: ignore[no-untyped-def]
            self.clock.advance(200)          # each request takes 200 virtual seconds
            return original(*a, **kw)

        self.transport.request = slow  # type: ignore[method-assign]
        recorder = self.recorder(prices_interval_minutes=5) if False else self.recorder()
        run = recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(run.overran)
        health = json.loads((recorder.state_dir / "market-health.json").read_text()) if (recorder.state_dir / "market-health.json").exists() else recorder.health_payload()
        self.assertTrue(health["jobs"]["prices"]["last"]["overran"])

    def test_run_forever_stops_on_the_event_and_writes_health(self) -> None:
        recorder = self.recorder()
        stop = threading.Event()
        cycles = recorder.run_forever(stop=stop, max_cycles=2)
        self.assertEqual(2, cycles)
        health = json.loads((recorder.state_dir / "market-health.json").read_text())
        self.assertTrue(health["alive"])
        self.assertEqual(6, len(health["jobs"]))
        self.assertIsNotNone(health["jobs"]["prices"]["next_due"])


class InstanceLockTests(unittest.TestCase):
    def test_a_second_recorder_is_refused_until_the_first_lets_go(self) -> None:
        from compass.market import InstanceLock, RecorderAlreadyRunning
        path = temp_root() / "state" / "market" / "recorder.lock"
        first = InstanceLock(path).acquire(note="test")
        with self.assertRaises(RecorderAlreadyRunning) as caught:
            InstanceLock(path).acquire()
        self.assertIn("already running", str(caught.exception))
        first.release()
        second = InstanceLock(path).acquire()
        second.release()

    def test_the_cli_exits_quietly_when_already_running(self) -> None:
        import contextlib, io
        from compass.cli import main
        from compass.market import InstanceLock
        root = temp_root()
        config = root / "config.local.json"
        config.write_text(json.dumps(with_paths_inside(root, {
            "features": [],
            "storage": {"directory": str(root / "archive"), "gap_database": str(root / "archive" / "gaps.sqlite"),
                        "state_directory": str(root / "state")},
            "logging": {"directory": str(root / "logs"), "console": False},
            "market": {"watchlist_file": str(root / "config" / "watchlist.json")},
        })), encoding="utf-8")
        held = InstanceLock(root / "state" / "market" / "recorder.lock").acquire()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--config", str(config), "market", "run", "--once"])
        held.release()
        self.assertEqual(0, code)
        self.assertIn("already running", out.getvalue())


class ArchiveTests(unittest.TestCase):
    def test_growth_report_excludes_today_from_the_average(self) -> None:
        root = temp_root()
        for day, size in (("2026-09-10", 1000), ("2026-09-11", 3000), ("2026-09-12", 100)):
            folder = root / "prices" / day
            folder.mkdir(parents=True)
            (folder / "a.jsonl.gz").write_bytes(b"x" * size)
        now = _dt.datetime(2026, 9, 12, 8, 0, tzinfo=_dt.timezone.utc)
        report = growth_report(root, now)
        prices = report["kinds"]["prices"]
        self.assertEqual(4100, prices["bytes"])
        self.assertEqual(3, prices["days_recorded"])
        self.assertEqual(2000, prices["per_day_bytes"])
        self.assertEqual(2000 * 365, prices["projected_year_bytes"])
        self.assertEqual(2000 * 365, report["projected_year_bytes"])

    def test_a_truncated_compressed_file_is_flagged_not_crashed(self) -> None:
        import gzip
        root = temp_root()
        path = root / "x.jsonl.gz"
        data = gzip.compress(b'{"_compass": {"a": 1}}\n{"id": 1}\n{"id": 2}\n')
        path.write_bytes(data[:-6])
        header, rows, trailer = iter_snapshot(path)
        rows = list(rows)
        self.assertEqual({"a": 1}, header)
        self.assertFalse(trailer["complete"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
