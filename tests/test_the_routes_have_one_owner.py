"""The currency routes are searched once per change of the reference, by ONE owner
(block 13, section 1c; list item 72).

Searching them was about 135 of the commit check's 165 to 181 seconds in block
12, and the same wait at every window start: his saved routes were of 15
September, and only a window or a typed plan on his real settings on
DEDICATED-PC ever saved them - which nobody had opened since.  Now:

* the refresh job on the recording PC owns the file: at its start and after a
  pass that changed the reference, it searches once, in a process of its own,
  and says so in its log and on its health row;
* a window, a typed command and `check` read the saved routes, and where they
  are missing or stale work them out in memory - never on disk;
* a viewer takes each new copy the recording PC publishes;
* the commit check keeps what it worked out in a cache of its own under the
  temporary folder, by fingerprint - never in his store.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest
from pathlib import Path

from compass.graph import Graph, factory
from compass.graph.currencies import CurrencyRoutes, fingerprint_key, reference_fingerprint
from compass.graph.factory import (build_graph, ensure_rates, fingerprint_on_disk, rates_path, routes_due, routes_for,
                                   routes_path, work_out_and_save_routes)

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world

ROOT = Path(__file__).resolve().parent.parent


class _World(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.settings = make_settings(self.root)
        factory._WORKED_OUT_HERE.clear()                 # noqa: SLF001 - a fresh process, as it were
        factory._SAID.clear()                            # noqa: SLF001

    def tearDown(self) -> None:
        factory._WORKED_OUT_HERE.clear()                 # noqa: SLF001
        factory._SAID.clear()                            # noqa: SLF001


class OneArithmeticTests(_World):
    def test_the_files_on_disk_give_the_fingerprint_a_built_graph_gives(self) -> None:
        self.assertEqual(reference_fingerprint(build_graph(self.settings)), fingerprint_on_disk(self.settings))

    def test_a_new_game_build_in_the_prices_moves_it(self) -> None:
        before = fingerprint_on_disk(self.settings)
        self.assertEqual(205780, before["game_build"])
        key = fingerprint_key(before)
        self.assertEqual(key, fingerprint_key(json.loads(json.dumps(before))), "the same after a round trip")


class NobodyButTheOwnerWritesThemTests(_World):
    def test_a_window_works_them_out_in_memory_and_writes_nothing(self) -> None:
        graph = Graph(self.ref, self.market)
        ensure_rates(self.settings, graph)
        self.assertFalse(routes_path(self.settings).is_file(), "a window wrote the routes file")
        _, how = routes_for(self.settings, Graph(self.ref, self.market))
        self.assertEqual(factory.IN_MEMORY, how, "the second ask in the same process searched again")

    def test_saved_routes_that_match_are_reused_and_said_so(self) -> None:
        said = work_out_and_save_routes(self.settings)
        self.assertEqual("worked out", said["state"])
        heard: list[str] = []

        class Log:
            def info(self, message: str, *args) -> None:  # noqa: ANN002
                heard.append(message % args)

        _, how = routes_for(self.settings, Graph(self.ref, self.market), log=Log())
        self.assertEqual(factory.SAVED, how)
        self.assertTrue(any("currency routes reused from" in line for line in heard), heard)

    def test_the_owners_step_saves_once_and_then_says_they_are_current(self) -> None:
        first = work_out_and_save_routes(self.settings)
        saved = CurrencyRoutes.load(routes_path(self.settings))
        self.assertEqual(fingerprint_on_disk(self.settings), saved.fingerprint)
        self.assertEqual(first["worked_out_at"], saved.found_at)
        self.assertFalse(routes_due(self.settings)[0])
        again = work_out_and_save_routes(self.settings)
        self.assertEqual("current", again["state"])
        self.assertEqual(saved.found_at, CurrencyRoutes.load(routes_path(self.settings)).found_at)

    def test_every_writer_of_the_routes_file_is_the_owners_step(self) -> None:
        """A search of the code: the only save of the routes file is the owner's."""
        writers = []
        for path in (ROOT / "compass").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"\.save\(\s*routes_path\(", text):
                function = re.findall(r"^def (\w+)", text[:match.start()], re.M)
                writers.append(f"{path.relative_to(ROOT).as_posix()}:{function[-1] if function else '?'}")
        self.assertEqual(["compass/graph/factory.py:work_out_and_save_routes"], writers)


class TheRefreshJobOwnsThemTests(_World):
    def _job(self, runner):  # noqa: ANN001
        from compass.refresh import RefreshJob

        return RefreshJob(self.settings, store_provider=lambda: None, build_provider=lambda: 207318,
                          routes_runner=runner)

    def test_at_start_it_works_them_out_when_they_do_not_match(self) -> None:
        asked = []

        def runner():  # noqa: ANN202
            asked.append(1)
            return work_out_and_save_routes(self.settings)

        job = self._job(runner)
        said = job.work_out_routes("at start")
        self.assertEqual([1], asked)
        self.assertEqual("worked out", said["state"])
        payload = job.health_payload()
        self.assertEqual("worked out", payload["currency_routes"]["state"])
        from compass.refresh import routes_words

        self.assertRegex(routes_words(payload["currency_routes"]), r"^currency routes worked out \d\d:\d\d, \d+ s$")
        # And again: current now, so nothing is started.
        job.work_out_routes("after a pass")
        self.assertEqual([1], asked)
        self.assertEqual("current", job.currency_routes["state"])

    def test_a_failed_search_is_said_on_the_row_and_the_job_goes_on(self) -> None:
        job = self._job(lambda: {"state": "failed", "error": "the reference is half-written"})
        said = job.work_out_routes("at start")
        self.assertEqual("failed", said["state"])
        from compass.refresh import routes_words

        self.assertEqual("currency routes behind the reference: the reference is half-written",
                         routes_words(job.currency_routes))

    def test_a_job_on_a_store_of_its_own_never_starts_a_process(self) -> None:
        from compass.refresh import RefreshJob

        job = RefreshJob(self.settings, store_provider=lambda: None, build_provider=lambda: 1)
        self.assertEqual({}, job.work_out_routes("at start"))

    def test_the_health_row_says_it(self) -> None:
        from compass.refresh import routes_words

        self.assertEqual("currency routes worked out 10:12, 131 s",
                         routes_words({"state": "worked out", "seconds": 131.2,
                                       "worked_out_at": _today_at(10, 12)}))


def _today_at(hour: int, minute: int) -> str:
    import datetime as _dt

    local = _dt.datetime.now().astimezone().replace(hour=hour, minute=minute, second=0, microsecond=0)
    return local.astimezone(_dt.timezone.utc).isoformat()


class TheCommitCheckKeepsItsOwnTests(_World):
    def test_worked_out_routes_are_kept_by_fingerprint_and_handed_to_the_next_check(self) -> None:
        sys.path.insert(0, str(ROOT / "tools"))
        try:
            import plan_check
        finally:
            sys.path.remove(str(ROOT / "tools"))
        cache = self.root / "cache"
        graph = Graph(self.ref, self.market)
        routes_for(self.settings, graph)                  # worked out in memory, as the plans do
        said = plan_check.routes_into_the_cache(cache)
        self.assertIn("kept for the next commit", said)
        kept = list(cache.glob("currency-routes-*.json"))
        self.assertEqual(1, len(kept))

        class World:
            pass

        world = World()
        world.graph, world.settings = Graph(self.ref, self.market), self.settings
        self.assertFalse(routes_path(self.settings).is_file())
        self.assertEqual("currency routes from the check's own cache", plan_check.routes_from_the_cache(world, cache))
        factory._WORKED_OUT_HERE.clear()                 # noqa: SLF001 - the next commit is a new process
        _, how = routes_for(self.settings, world.graph)
        self.assertEqual(factory.SAVED, how, "the next check searched again")


def _plan_check():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import plan_check
    finally:
        sys.path.remove(str(ROOT / "tools"))
    return plan_check


class TheCommitCheckKeepsItsRatesTests(_World):
    """Block 14, section 1a: the rates the check priced are kept beside the routes,
    and a later check within six hours, on routes of the same fingerprint, takes
    them as they stand - the pricing was about 45 s of a warm check, and his
    recorder lands a new prices snapshot every five minutes."""

    def _priced(self):
        from compass.graph.currencies import CurrencyRate, Rung

        graph = Graph(self.ref, self.market)
        ensure_rates(self.settings, graph, save=False)
        # The test world has no route for karma, so its rate is put in by hand,
        # priced from these prices, the way price_routes stamps one.
        graph.currency_rates.rates[2] = CurrencyRate(2, "Karma", "derived", [Rung(1_000, 1_000, 500, ("a route",))],
                                                     priced_from=self.market.prices_at)

        class Line:
            step, source, kind, ways = "Karma", "currency", "currency", ()

        class Plan:
            lines = [Line()]

        class World:
            pass

        world = World()
        world.graph, world.settings = graph, self.settings
        return world, {"P": Plan()}, 2

    def _next_commit(self, prices_at: str = "2026-09-11T09:00:00+00:00"):
        class World:
            pass

        self.market.prices_at = prices_at                # a newer snapshot has landed since
        world = World()
        world.graph, world.settings = Graph(self.ref, self.market), self.settings
        return world

    def test_priced_rates_are_kept_and_the_next_check_takes_them_as_they_stand(self) -> None:
        plan_check = _plan_check()
        cache = self.root / "cache"
        world, plans, cid = self._priced()
        said = plan_check.rates_into_the_cache(world, plans, set(), cache)
        self.assertIn("kept for the next commits", said)
        self.assertEqual(1, len(list(cache.glob("currency-rates-*.json"))))

        later = self._next_commit()
        kept, line = plan_check.rates_from_the_cache(later, cache)
        self.assertEqual({cid}, kept)
        self.assertRegex(line, r"^currency rates reused from \d\d:\d\d, priced from the \d\d:\d\d prices$")
        self.assertIsNotNone(later.graph.currency_rates.get(cid))
        worked, did = factory.price_what_the_plans_spend(self.settings, later.graph, plans.values(),
                                                         save=False, kept=kept)
        self.assertEqual((set(), False), (worked, did), "the kept rate was priced again")
        worked, did = factory.price_what_the_plans_spend(self.settings, later.graph, plans.values(), save=False)
        self.assertTrue(did, "without the check's word the same rate is stale and priced again")
        self.assertFalse(rates_path(self.settings).is_file(), "nothing written in the store")

    def test_six_hours_later_or_on_other_routes_nothing_is_reused(self) -> None:
        import datetime as _dt

        plan_check = _plan_check()
        cache = self.root / "cache"
        world, plans, _ = self._priced()
        plan_check.rates_into_the_cache(world, plans, set(), cache)
        written = json.loads(next(cache.glob("currency-rates-*.json")).read_text(encoding="utf-8"))
        priced_at = _dt.datetime.fromisoformat(written["priced_at"])
        later = self._next_commit()
        self.assertTrue(plan_check.rates_from_the_cache(later, cache, now=priced_at + _dt.timedelta(hours=5, minutes=59))[0])
        later = self._next_commit()
        self.assertEqual((set(), ""), plan_check.rates_from_the_cache(later, cache, now=priced_at + _dt.timedelta(hours=6)))
        self.assertIsNone(later.graph.currency_rates, "an old file was put into the graph anyway")
        other = self._next_commit()
        other.graph.market.game_build = 999999            # a game update: the routes move, the rates with them
        self.assertEqual((set(), ""), plan_check.rates_from_the_cache(other, cache))

    def test_a_check_that_reused_them_leaves_the_file_as_it_was(self) -> None:
        plan_check = _plan_check()
        cache = self.root / "cache"
        world, plans, cid = self._priced()
        plan_check.rates_into_the_cache(world, plans, set(), cache)
        kept = next(cache.glob("currency-rates-*.json"))
        before = (os.stat(kept).st_mtime_ns, kept.read_bytes())
        self.assertEqual("", plan_check.rates_into_the_cache(world, plans, {cid}, cache))
        self.assertEqual(before, (os.stat(kept).st_mtime_ns, kept.read_bytes()))

    def test_the_check_writes_its_cache_in_the_temporary_folder_only(self) -> None:
        import tempfile

        plan_check = _plan_check()
        self.assertEqual(Path(tempfile.gettempdir()), plan_check.cache_folder().parent)
        said = (ROOT / "tools" / "plan_check.py").read_text(encoding="utf-8")
        writes = re.findall(r"^.*(?:write_text|\.save\(|copyfile|tmp\.replace\(|open\().*$", said, re.M)
        self.assertTrue(writes)
        # The cache (under cache_folder()), the hook's own scratch state and its
        # folder for the printed plans - both made by the hook with mktemp - and
        # nothing else.
        for line in writes:
            self.assertRegex(line, r"routes\.save\(where / |copyfile\(cached, target\)|tmp\.write_text\(json\.dumps\(payload\)"
                                   r"|tmp\.replace\(path\)|\(out / |open\(out / ", line)


class AViewerTakesEachNewCopyTests(unittest.TestCase):
    """The recording PC's routes reach a viewer, even one whose window wrote its own."""

    def test_the_routes_are_taken_even_where_this_pc_wrote_its_own(self) -> None:
        from compass.viewer import seed_from_the_mirror

        from tests.test_the_viewer import AMirror

        world = AMirror("run")
        world.setUp()
        try:
            owner = world.mirror / "owner" / "graph"
            owner.mkdir(parents=True, exist_ok=True)
            (owner / "currency-routes.json").write_text(json.dumps({"found_at": "one"}), encoding="utf-8")
            (owner / "currency-rates.json").write_text(json.dumps({"computed_at": "one"}), encoding="utf-8")
            self.assertIn("graph/currency-routes.json", seed_from_the_mirror(world.settings))
            mine = Path(world.settings.storage.state_directory) / "graph"
            # The viewer's own window wrote both, the way it did before this block.
            (mine / "currency-routes.json").write_text(json.dumps({"found_at": "mine"}), encoding="utf-8")
            (mine / "currency-rates.json").write_text(json.dumps({"computed_at": "mine"}), encoding="utf-8")
            later = os.stat(owner / "currency-routes.json").st_mtime_ns + 10_000_000_000
            (owner / "currency-routes.json").write_text(json.dumps({"found_at": "two"}), encoding="utf-8")
            (owner / "currency-rates.json").write_text(json.dumps({"computed_at": "two"}), encoding="utf-8")
            os.utime(owner / "currency-routes.json", ns=(later, later))
            os.utime(owner / "currency-rates.json", ns=(later, later))
            taken = seed_from_the_mirror(world.settings)
            self.assertEqual(["graph/currency-routes.json"], taken)
            self.assertEqual("two", json.loads((mine / "currency-routes.json").read_text(encoding="utf-8"))["found_at"])
            self.assertEqual("mine", json.loads((mine / "currency-rates.json").read_text(encoding="utf-8"))["computed_at"],
                             "a file changed here is still left alone")
            self.assertEqual([], seed_from_the_mirror(world.settings), "and a copy already taken is not taken again")
        finally:
            world.tearDown()


if __name__ == "__main__":
    unittest.main()
