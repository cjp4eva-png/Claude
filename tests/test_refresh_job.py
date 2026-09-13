"""The refresh job, and a game update faked end to end.

The real thing happens once, on the day ArenaNet ships a patch, and cannot be
rehearsed: by the time it is obvious that nothing refreshed itself, the plans
have been wrong for a day.  So the build number is changed here instead, and
everything that should follow from it is checked - every ArenaNet dataset
refreshed through its contract, the wiki topped up so a changed page's facts
are replaced, a failing source keeping its old data with the reason recorded,
and a running server picking all of it up without being restarted.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path
from typing import Any

from gw2api.errors import RateLimitedError
from gw2api.settings import Settings

from compass.pipeline import Fetched, ReferenceSource, ReferenceStore, Validation
from compass.refresh import RefreshJob, looks_alive, read_health

from tests.compass_support import FakeClock, make_settings, temp_root


class FakeArenaNetSource(ReferenceSource):
    """A dataset that moves only when the game does, like the real ones."""

    kind = "arenanet"
    group = "api"
    confidence = "confirmed"
    live_filename = "rows.jsonl"
    default_auto_adopt = True

    def __init__(self, name: str, rows: int = 10) -> None:
        self.name = name
        self.description = f"fake {name}"
        self.rows = rows
        self.build = 100
        self.fetches = 0
        self.fail_with: Exception | None = None

    def is_due(self, entry: Any, now: Any, store: Any) -> tuple[bool, str] | None:
        if entry is None or not entry.has_copy or entry.status in ("stale", "failed"):
            return None
        build = getattr(store, "game_build", None)
        if build is None:
            return True, "cannot tell whether the game has updated - will try"
        if entry.game_build != build:
            return True, f"game build changed {entry.game_build} -> {build}"
        return False, f"game build {build} unchanged"

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        self.fetches += 1
        if self.fail_with is not None:
            raise self.fail_with
        target = staging / self.live_filename
        target.write_text("".join(json.dumps({"id": i, "build": self.build}) + "\n"
                                  for i in range(self.rows)), encoding="utf-8")
        return Fetched(path=target, origin="fake://api", upstream_version=f"build {self.build}",
                       game_build=self.build)

    def validate(self, path: Path) -> Validation:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        return Validation(counts={"records": len(rows)}, version=f"build {self.build}")


class FakeWikiSource(ReferenceSource):
    """A wiki dataset keyed by page, which is what makes a top-up meaningful."""

    name = "wiki-requirements"
    kind = "wiki"
    group = "web"
    confidence = "estimated"
    live_filename = "facts.jsonl"
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True
    daily_for_days_after_a_build_change = 14

    def __init__(self) -> None:
        #: page -> the facts it carries right now, as the wiki has them.
        self.upstream: dict[str, list[str]] = {"Sword": ["sharp"], "Shield": ["round"]}
        #: Pages the wiki says it has edited since the last pull.
        self.edited: set[str] = set()
        self.fetches = 0

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        self.fetches += 1
        live = Path(settings.reference.directory) / self.name / self.live_filename
        kept: list[dict[str, Any]] = []
        if not live.is_file():
            # Nothing to top up from: a full pull, as the real one does.
            edited = set(self.upstream)
        else:
            edited = set(self.edited)
            for line in live.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if row["page"] not in edited:
                    kept.append(row)               # a page nobody edited keeps its facts
        fresh = [{"page": page, "fact": fact}
                 for page in sorted(edited)
                 for fact in self.upstream.get(page, ())]
        target = staging / self.live_filename
        target.write_text("".join(json.dumps(r) + "\n" for r in kept + fresh), encoding="utf-8")
        return Fetched(path=target, origin="fake://wiki", upstream_version=f"{len(kept) + len(fresh)} facts")

    def validate(self, path: Path) -> Validation:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        return Validation(counts={"facts": len(rows)}, version=f"{len(rows)} facts")


class RefreshJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock()
        self.settings = make_settings(self.root)
        self.items = FakeArenaNetSource("api-items", rows=40)
        self.recipes = FakeArenaNetSource("api-recipes", rows=20)
        self.wiki = FakeWikiSource()
        self.sources = [self.items, self.recipes, self.wiki]
        self.build = 100

    def job(self) -> RefreshJob:
        def store() -> ReferenceStore:
            return ReferenceStore(self.settings, self.sources, clock=self.clock)

        return RefreshJob(self.settings, clock=self.clock, store_provider=store,
                          build_provider=lambda: self.build)

    # -- the first pass ------------------------------------------------------

    def test_the_first_pass_loads_everything_and_writes_its_health(self) -> None:
        job = self.job()
        result = job.check()
        self.assertEqual({"api-items", "api-recipes", "wiki-requirements"}, set(result.due))
        self.assertEqual({"api-items", "api-recipes", "wiki-requirements"}, set(result.adopted))
        health = read_health(self.settings)
        self.assertTrue(health["alive"])
        self.assertEqual(100, health["game_build"])
        self.assertEqual(3, health["adoptions"])
        self.assertEqual([], health["behind_the_update"])
        self.assertIsNone(health["last_error"])
        self.assertTrue(looks_alive(self.settings, self.clock.now()))

    # -- the game update, end to end ----------------------------------------

    def test_a_game_update_refreshes_every_dataset_it_touches(self) -> None:
        job = self.job()
        job.check()
        fetched_before = (self.items.fetches, self.recipes.fetches, self.wiki.fetches)

        # Nothing has changed: an hour later, nothing is refreshed at all.
        self.clock.advance(seconds=3600)
        quiet = job.check()
        self.assertEqual([], quiet.due, "a build that has not moved is not a reason to refetch")
        self.assertEqual(fetched_before, (self.items.fetches, self.recipes.fetches, self.wiki.fetches))

        # ArenaNet ships a patch.
        self.build = 200
        self.items.build = self.recipes.build = 200
        self.items.rows, self.recipes.rows = 44, 21       # the new map's items and recipes
        self.wiki.upstream["Sword"] = ["sharper"]         # an editor rewrites a page
        self.wiki.upstream["New Legendary"] = ["from the new map"]
        self.wiki.edited = {"Sword", "New Legendary"}
        self.clock.advance(seconds=3600)

        result = job.check()
        self.assertTrue(result.build_changed)
        self.assertEqual({"api-items", "api-recipes", "wiki-requirements"}, set(result.due))
        self.assertEqual({"api-items", "api-recipes", "wiki-requirements"}, set(result.adopted))

        store = ReferenceStore(self.settings, self.sources, clock=self.clock)
        store.note_game_build(200)
        self.assertEqual([], store.behind_the_update(), "every dataset caught up in the one pass")
        self.assertEqual(44, store.manifest.get("api-items").record_counts["records"])

        # The wiki: the edited page's facts were replaced, the untouched page's kept.
        facts = self.read_facts()
        self.assertEqual({("Sword", "sharper"), ("Shield", "round"),
                          ("New Legendary", "from the new map")}, facts,
                         "a page that changed replaces every fact it contributed; "
                         "one that did not keeps its own")

        health = read_health(self.settings)
        self.assertEqual(200, health["game_build"])
        self.assertEqual({"build": 200, "previous": 100}, {k: health["game_update"][k]
                                                           for k in ("build", "previous")})
        self.assertEqual([], health["behind_the_update"])

    def read_facts(self) -> set[tuple[str, str]]:
        path = Path(self.settings.reference.directory) / "wiki-requirements" / "facts.jsonl"
        return {(r["page"], r["fact"]) for r in
                (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line)}

    # -- when one of them fails ---------------------------------------------

    def test_a_failing_source_keeps_its_data_and_the_others_carry_on(self) -> None:
        job = self.job()
        job.check()
        before = (Path(self.settings.reference.directory) / "api-items" / "rows.jsonl").read_text()

        self.build = 200
        self.items.build = self.recipes.build = 200
        self.items.fail_with = ConnectionError("the API did not answer")
        self.recipes.rows = 21
        self.wiki.upstream["Sword"] = ["blunt"]
        self.wiki.edited = {"Sword"}
        self.clock.advance(seconds=3600)

        result = job.check()
        self.assertEqual(["api-items"], result.failed)
        self.assertIn("api-recipes", result.adopted)
        self.assertIn("wiki-requirements", result.adopted)
        live = Path(self.settings.reference.directory) / "api-items" / "rows.jsonl"
        self.assertEqual(before, live.read_text(), "the copy in use is untouched")
        entry = ReferenceStore(self.settings, self.sources, clock=self.clock).manifest.get("api-items")
        self.assertEqual("stale", entry.status)
        self.assertIn("the API did not answer", entry.failure_reason)
        self.assertIn("api-items", read_health(self.settings)["last_error"])

        # And it is tried again at the next check, rather than waiting a week.
        self.items.fail_with = None
        self.clock.advance(seconds=3600)
        again = job.check()
        self.assertIn("api-items", again.adopted)

    def test_the_job_stands_off_when_the_api_asks_for_less(self) -> None:
        job = self.job()
        job.check()
        self.build = 200
        self.items.build = self.recipes.build = 200
        self.items.fail_with = RateLimitedError("429 Too Many Requests", status=429)
        self.clock.advance(seconds=3600)

        result = job.check()
        self.assertEqual(["api-items"], result.failed)
        self.assertIn("stood off", result.error or "")
        self.assertEqual([], result.adopted, "it stops for the whole pass rather than pressing on")
        self.assertIsNotNone(read_health(self.settings)["backoff_until"])

    # -- the loop ------------------------------------------------------------

    def test_the_loop_checks_on_its_interval_and_stops_when_asked(self) -> None:
        job = self.job()
        stop = threading.Event()
        self.assertEqual(2, job.run(stop, max_passes=2))
        self.assertEqual(2, job.passes)
        health = read_health(self.settings)
        self.assertEqual("stopped", health["doing"])
        self.assertFalse(health["alive"])
        self.assertFalse(looks_alive(self.settings, self.clock.now()))

    def test_whether_one_is_running_is_asked_of_the_lock(self) -> None:
        # Waiting for a heartbeat to go quiet took six and three quarter minutes
        # to notice a job that had been killed.  The lock answers at once, and
        # cannot mistake a long fetch - which writes no heartbeat for minutes -
        # for a dead process.
        from compass.market import InstanceLock
        from compass.refresh import LOCK_FILENAME, STATE_DIRNAME, is_running

        self.assertFalse(is_running(self.settings), "nothing holds it")
        path = (Path(self.settings.storage.state_directory) / STATE_DIRNAME / LOCK_FILENAME)
        held = InstanceLock(path).acquire(note="a job")
        try:
            self.assertTrue(is_running(self.settings))
        finally:
            held.release()
        self.assertFalse(is_running(self.settings), "and it is free again the moment it ends")

    def test_a_long_fetch_is_not_mistaken_for_a_dead_job(self) -> None:
        # The heartbeat is written between sources, not during one: a ten-minute
        # item load writes nothing at all while it runs.
        from compass.market import InstanceLock
        from compass.refresh import LOCK_FILENAME, STATE_DIRNAME, is_running, looks_alive

        job = self.job()
        job.check()
        path = (Path(self.settings.storage.state_directory) / STATE_DIRNAME / LOCK_FILENAME)
        held = InstanceLock(path).acquire(note="part-way through a long fetch")
        try:
            later = self.clock.now() + _dt.timedelta(minutes=20)
            self.assertFalse(looks_alive(self.settings, later), "the heartbeat has gone quiet")
            self.assertTrue(is_running(self.settings), "and it is still very much running")
        finally:
            held.release()

    def test_a_dead_job_is_not_mistaken_for_a_quiet_one(self) -> None:
        job = self.job()
        job.check()
        self.assertTrue(looks_alive(self.settings, self.clock.now()))
        later = self.clock.now() + _dt.timedelta(minutes=6)
        self.assertFalse(looks_alive(self.settings, later),
                         "it writes a heartbeat every minute; six minutes of silence is dead")


class TheWordsOnTheScreenTests(unittest.TestCase):
    """The owner's sentence, on the page, when the game has updated."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.manifest = Path(self.settings.reference.directory) / "manifest.json"
        self.manifest.parent.mkdir(parents=True, exist_ok=True)

    def write(self, build: int, update: dict | None, sources: dict) -> None:
        self.manifest.write_text(json.dumps({
            "generated_at": "2026-09-15T18:00:00+00:00", "game_build": build,
            "game_update": update,
            "sources": {name: {"name": name, "status": "current", "game_build": at}
                        for name, at in sources.items()}}), encoding="utf-8")

    def test_it_says_what_is_loading_and_what_is_done(self) -> None:
        from compass.refresh import update_words

        self.write(200, {"build": 200, "previous": 100, "seen_at": "2026-09-15T18:00:00+00:00"},
                   {"api-items": 200, "api-maps": 200, "api-achievements": 100})
        said = update_words(self.settings)
        self.assertIsNotNone(said)
        self.assertIn("The game updated on Tuesday.", said)
        self.assertIn("Loading what's new:", said)
        self.assertIn("items done", said)
        self.assertIn("maps done", said)
        self.assertNotIn("achievements done", said, "it has not caught up yet")

    def test_it_says_how_far_through_the_one_being_loaded(self) -> None:
        from compass.refresh import STATE_DIRNAME, update_words

        self.write(200, {"build": 200, "previous": 100, "seen_at": "2026-09-15T18:00:00+00:00"},
                   {"api-items": 200, "api-achievements": 100})
        health = Path(self.settings.storage.state_directory) / STATE_DIRNAME / "health.json"
        health.parent.mkdir(parents=True, exist_ok=True)
        health.write_text(json.dumps({"written_at": "2026-09-15T18:01:00+00:00", "alive": True,
                                      "source": "api-achievements", "progress": "3 of 5 chunks"}),
                          encoding="utf-8")
        said = update_words(self.settings)
        self.assertIn("items done, achievements 3 of 5 chunks", said)

    def test_it_says_nothing_once_everything_has_caught_up(self) -> None:
        from compass.refresh import update_words

        self.write(200, {"build": 200, "previous": 100, "seen_at": "2026-09-15T18:00:00+00:00"},
                   {"api-items": 200, "api-maps": 200})
        self.assertIsNone(update_words(self.settings), "a band that never goes away is furniture")

    def test_it_says_nothing_when_the_game_has_not_updated(self) -> None:
        from compass.refresh import update_words

        self.write(200, None, {"api-items": 200})
        self.assertIsNone(update_words(self.settings))


class TheWizardsVaultTests(unittest.TestCase):
    """8b: the cap is the account's, the season is public, and one field lies."""

    def test_the_field_the_api_always_reports_as_zero_is_never_kept(self) -> None:
        # The wiki's API page documents "purchased" as always 0 however many
        # have been bought (gw2-api issue 84).  Keeping it would put "0 bought"
        # on a screen for ever, which is worse than saying nothing.
        from gw2api.testing import Stub
        from compass.account import _wizardsvault
        from tests.support import BUILD_ID, make_client

        client, transport, _ = make_client(api_key="0123-4567-89AB-SECRET", build_id=BUILD_ID)
        transport.handle("/v2/account/wizardsvault/listings", lambda c: Stub(body=[
            {"id": 28, "item_id": 19675, "item_count": 1, "type": "Normal", "cost": 60,
             "purchased": 0, "purchase_limit": 20},
            {"id": 1, "item_id": 109165, "item_count": 1, "type": "Featured", "cost": 1000}]))
        rows: list = []
        problems: list = []
        from gw2api.ratelimit import Priority
        _wizardsvault(client, rows, problems, Priority.ACCOUNT_SYNC)
        self.assertEqual([], problems)
        listings = [r for r in rows if r.get("kind") == "wizardsvault_listing"]
        self.assertEqual(2, len(listings))
        self.assertTrue(all("purchased" not in r for r in listings),
                        "the field that is always zero is not recorded at all")
        self.assertEqual(20, listings[0]["purchase_limit"])
        self.assertNotIn("purchase_limit", listings[1], "an unlimited reward has no limit")

    def test_the_line_says_the_cap_and_when_the_season_ends(self) -> None:
        from unittest import mock

        from compass.account import AccountState
        from compass.graph.vault import VaultSeason
        from compass.graph.valuation import Graph

        graph = Graph.__new__(Graph)
        graph.account = AccountState(vault_limits={19675: 20},
                                     areas={"wizardsvault": mock.Mock(observed=True)})
        graph.vault = VaultSeason(title="The Only Way Season", start="2024-12-31T17:00:00Z",
                                  end="2026-09-15T16:00:00Z")
        item = mock.Mock(id=19675, name="Mystic Clover")
        offer = mock.Mock(vendor_name="Wizard's Vault")
        self.assertEqual("up to 20 a season; this season ends 15 September",
                         graph._vault_note(item, offer, 5))
        self.assertEqual("up to 20 a season, and 77 are needed - more than one season; "
                         "this season ends 15 September",
                         graph._vault_note(item, offer, 77))
        self.assertEqual("", graph._vault_note(item, mock.Mock(vendor_name="Miyani"), 5),
                         "only the Vault is capped by a season")

    def test_it_says_so_when_the_account_has_not_been_read_for_it(self) -> None:
        from unittest import mock

        from compass.account import AccountState
        from compass.graph.vault import VaultSeason
        from compass.graph.valuation import Graph

        graph = Graph.__new__(Graph)
        graph.account = AccountState(areas={"materials": mock.Mock(observed=True)})
        graph.vault = VaultSeason(title="x", end="2026-09-15T16:00:00Z")
        said = graph._vault_note(mock.Mock(id=19675, name="Mystic Clover"),
                                 mock.Mock(vendor_name="Wizard's Vault"), 5)
        self.assertIn("has not been read from the account yet", said)
        self.assertIn("this season ends 15 September", said)


class TheServerPicksItUpTests(unittest.TestCase):
    """Section 5: nothing has to be restarted after an adoption."""

    def test_the_window_reloads_what_the_refresh_adopted(self) -> None:
        from compass.server import AppState
        from tests.test_graph import NOW, build_world

        root = temp_root()
        build_world(root)
        settings = make_settings(root)
        state = AppState(settings)
        state.load()
        self.assertTrue(state.loaded)
        before = state.loaded_at

        # An adoption elsewhere: the manifest's adopted stamp moves.
        marks = state.marks()
        self.assertIn("reference", marks, "the window watches the reference data too")

        manifest = Path(settings.reference.directory) / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"generated_at": NOW.isoformat(), "sources": {}}),
                            encoding="utf-8")
        self.assertNotEqual(marks["reference"], state.marks()["reference"],
                            "a changed manifest is what says the data moved")
        self.assertTrue(state.refresh_if_changed(), "and the window reloads on its own")
        self.assertGreater(state.loaded_at, before)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
