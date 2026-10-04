"""The ArenaNet datasets, against a fake API.

Spec §7 case 8 (an interrupted pull resumes without re-fetching what it
already had) is covered here for the chunked loads, alongside build-triggered
freshness, provenance-blind hashing, and the four walk modes.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from gw2api.errors import TransportError
from gw2api.settings import ARENANET_REFERENCE_SOURCES, KNOWN_REFERENCE_SOURCES
from gw2api.testing import Stub, bulk_echo

from compass.pipeline import ReferenceStore
from compass.sources import all_sources, arenanet_source_names, source_names
from compass.sources.arenanet import (
    ENDPOINTS, ArenaNetSource, EndpointSpec, payload_of, read_header, read_rows,
)

from tests.compass_support import make_settings, temp_root
from tests.support import BUILD_ID, item_body, make_client, set_build


def spec(name: str = "api-items", endpoint: str = "items", mode: str = "chunks", floor: int = 0) -> EndpointSpec:
    return EndpointSpec(name, endpoint, mode, floor, "test")


class ArenaNetBase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.client, self.transport, self.clock = make_client(build_id=BUILD_ID)
        self.settings = make_settings(self.root)

    def store(self, *sources: ArenaNetSource) -> ReferenceStore:
        return ReferenceStore(self.settings, list(sources), clock=self.clock)

    def source(self, **kw: Any) -> ArenaNetSource:
        return ArenaNetSource(spec(**kw), lambda: self.client)

    def serve_items(self, ids: list[int], *, missing: list[int] = ()) -> dict[int, dict[str, Any]]:
        items = {row["id"]: row for row in item_body(ids)}
        self.transport.replace("/v2/items?v=", [Stub(body=ids)] * 50)
        self.transport.handle("/v2/items?ids=", bulk_echo(items, missing=missing))
        return items


class ChunkedLoadTests(ArenaNetBase):
    def test_items_are_fetched_in_chunks_with_a_header_and_provenance(self) -> None:
        self.serve_items(list(range(1, 251)))            # 250 ids -> 2 requests
        store = self.store(self.source())
        outcome = store.refresh("api-items")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual({"records": 250, "missing": 0, "invalid": 0}, outcome.counts)
        self.assertEqual(f"build {BUILD_ID}", outcome.version)
        self.assertEqual(2, len(self.transport.calls_to("/v2/items?ids=")))

        live = store.live_path(self.source())
        header = read_header(live)
        self.assertEqual("items", header["endpoint"])
        self.assertEqual(BUILD_ID, header["game_build"])
        self.assertEqual(250, header["requested"])
        rows = list(read_rows(live))
        self.assertEqual(250, len(rows))
        self.assertEqual("gw2_api", rows[0]["source"])
        self.assertEqual("confirmed", rows[0]["confidence"])
        self.assertEqual(header["request_id"], rows[0]["request_id"])
        self.assertEqual({"id", "name", "type", "rarity", "flags", "level"}, set(payload_of(rows[0])))

        entry = store.manifest.get("api-items")
        self.assertEqual(BUILD_ID, entry.game_build)
        self.assertEqual(self.client.config.schema_version, entry.schema_version)
        self.assertEqual("confirmed", entry.confidence)
        self.assertFalse(store.staging_dir("api-items").exists())

    def test_a_206_records_the_missing_ids_without_rejecting_the_file(self) -> None:
        self.serve_items(list(range(1, 101)), missing=[3, 7])     # 2% missing: holes, not an outage
        store = self.store(self.source())
        outcome = store.refresh("api-items")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual({"records": 98, "missing": 2, "invalid": 0}, outcome.counts)
        header = read_header(store.live_path(self.source()))
        self.assertEqual(["3", "7"], header["missing_ids"])
        self.assertTrue(self.client.gaps.is_gap("items", 3))

    def test_too_many_missing_ids_is_rejected(self) -> None:
        self.serve_items(list(range(1, 101)), missing=list(range(1, 11)))   # 10% missing
        store = self.store(self.source())
        outcome = store.refresh("api-items")
        self.assertEqual("rejected", outcome.action)
        self.assertIn("more than 5%", outcome.message)

    def test_a_failed_chunk_stops_the_fetch_and_the_next_run_resumes(self) -> None:      # case 8
        items = self.serve_items(list(range(1, 451)))    # 3 chunks
        # Second chunk (ids 201-400) fails every retry.
        self.transport.queue("/v2/items?ids=201", [Stub(raises=TransportError("timed out"))] * 5)
        store = self.store(self.source())
        outcome = store.refresh("api-items")
        self.assertEqual("failed", outcome.action)
        self.assertIn("chunk 2 of 3", outcome.message)
        self.assertIn("resumes", outcome.message)
        self.assertEqual("failed", store.manifest.get("api-items").status)
        staging = store.staging_dir("api-items")
        self.assertTrue((staging / "progress.json").is_file(), "progress must survive the failure")
        self.assertEqual([0], json.loads((staging / "progress.json").read_text())["completed"])

        self.transport.reset()
        outcome = store.refresh("api-items")
        self.assertEqual("adopted", outcome.action, outcome.message)
        chunk_calls = self.transport.calls_to("/v2/items?ids=")
        self.assertEqual(2, len(chunk_calls), "only the two unfinished chunks are fetched")
        self.assertNotIn("1", chunk_calls[0].ids)
        self.assertEqual(450, len(list(read_rows(store.live_path(self.source())))))
        self.assertTrue(read_header(store.live_path(self.source()))["resumed"])

    def test_progress_is_discarded_when_the_build_changes(self) -> None:
        self.serve_items(list(range(1, 451)))
        self.transport.queue("/v2/items?ids=201", [Stub(raises=TransportError("timed out"))] * 5)
        store = self.store(self.source())
        store.refresh("api-items")
        set_build(self.transport, BUILD_ID + 1)
        self.clock.advance(120)                          # let the build poll run again
        self.transport.reset()
        outcome = store.refresh("api-items")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual(3, len(self.transport.calls_to("/v2/items?ids=")), "a new build starts over")
        self.assertFalse(read_header(store.live_path(self.source()))["resumed"])


class FreshnessTests(ArenaNetBase):
    def test_not_due_while_the_build_is_unchanged(self) -> None:
        self.serve_items([1, 2, 3])
        store = self.store(self.source())
        store.refresh("api-items")
        outcome = store.refresh("api-items")
        self.assertEqual("not_due", outcome.action)
        self.assertIn("unchanged", outcome.message)

    def test_due_when_the_build_changes_and_unchanged_if_the_data_did_not(self) -> None:
        self.serve_items([1, 2, 3])
        store = self.store(self.source())
        store.refresh("api-items")
        set_build(self.transport, BUILD_ID + 1)
        self.clock.advance(120)
        outcome = store.refresh("api-items")
        self.assertEqual("unchanged", outcome.action, outcome.message)      # hash ignores provenance
        entry = store.manifest.get("api-items")
        self.assertEqual(BUILD_ID + 1, entry.game_build, "the manifest follows the build even when data is identical")

    def test_changed_data_on_a_new_build_is_adopted_with_a_readable_diff(self) -> None:
        items = self.serve_items([1, 2, 3])
        store = self.store(self.source())
        store.refresh("api-items")
        set_build(self.transport, BUILD_ID + 1)
        self.clock.advance(120)
        items[2]["name"] = "Item 2 (renamed)"
        self.transport.replace("/v2/items?v=", [Stub(body=[1, 2, 4])] * 50)
        items[4] = item_body([4])[0]
        del items[3]
        outcome = store.refresh("api-items")
        self.assertEqual("adopted", outcome.action, outcome.message)
        text = "\n".join(outcome.changes)
        self.assertIn("records added: 1", text)
        self.assertIn("Item 4", text)
        self.assertIn("records removed: 1", text)
        self.assertIn("records changed: 1", text)
        self.assertIn("Item 2 (renamed)", text)

    def test_an_unreachable_api_fails_the_refresh_and_keeps_the_copy(self) -> None:
        self.serve_items([1, 2, 3])
        store = self.store(self.source())
        store.refresh("api-items")
        self.transport.replace("/v2/build", [Stub(raises=TransportError("no network"))] * 50)
        self.clock.advance(120)
        outcome = store.refresh("api-items")
        self.assertEqual("failed", outcome.action)
        self.assertIn("game build", outcome.message)
        self.assertEqual("stale", store.manifest.get("api-items").status)
        self.assertTrue(store.live_path(self.source()).is_file())


class OtherModesTests(ArenaNetBase):
    def test_all_mode_uses_ids_all(self) -> None:
        self.transport.respond("/v2/currencies", body=[{"id": 1, "name": "Coin"}, {"id": 2, "name": "Karma"}])
        source = self.source(name="api-currencies", endpoint="currencies", mode="all")
        outcome = self.store(source).refresh("api-currencies")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual(2, outcome.counts["records"])
        self.assertEqual(["all"], self.transport.calls_to("/v2/currencies")[0].ids)

    def test_index_mode_stores_bare_ids_with_provenance(self) -> None:
        self.transport.respond("/v2/dailycrafting", body=["charged_quartz_crystal", "glob_of_elder_spirit_residue"])
        source = self.source(name="api-dailycrafting", endpoint="dailycrafting", mode="index")
        store = self.store(source)
        outcome = store.refresh("api-dailycrafting")
        self.assertEqual("adopted", outcome.action, outcome.message)
        rows = list(read_rows(store.live_path(source)))
        self.assertEqual("charged_quartz_crystal", rows[0]["id"])
        self.assertEqual("confirmed", rows[0]["confidence"])
        self.assertEqual(BUILD_ID, rows[0]["game_build"])

    def test_continents_mode_stores_continents_and_every_floor(self) -> None:
        # Answered twice: the test refreshes twice to prove the hash is stable.
        self.transport.respond("/v2/continents?v=", body=[1, 2], times=2)
        self.transport.respond("/v2/continents/1?", body={"id": 1, "name": "Tyria", "floors": [1, 2]}, times=2)
        self.transport.respond("/v2/continents/1/floors?ids=all", body=[
            {"id": 1, "regions": {"1": {"name": "Kryta"}}}, {"id": 2, "regions": {}},
        ], times=2)
        self.transport.respond("/v2/continents/2?", body={"id": 2, "name": "Mists", "floors": [1]}, times=2)
        self.transport.respond("/v2/continents/2/floors?ids=all", body=[{"id": 1, "regions": {}}], times=2)
        source = self.source(name="api-continents", endpoint="continents", mode="continents")
        store = self.store(source)
        outcome = store.refresh("api-continents")
        self.assertEqual("adopted", outcome.action, outcome.message)
        rows = list(read_rows(store.live_path(source)))
        kinds = [(r["compass_kind"], r.get("continent_id"), r["id"]) for r in rows]
        self.assertEqual([("continent", None, 1), ("floor", 1, 1), ("floor", 1, 2),
                          ("continent", None, 2), ("floor", 2, 1)], kinds)
        self.assertEqual(5, outcome.counts["records"])
        # Hashing must not confuse floor 1 of Tyria with floor 1 of the Mists.
        outcome = store.refresh("api-continents", force=True)
        self.assertEqual("unchanged", outcome.action, outcome.message)

    def test_a_first_load_below_the_floor_is_rejected(self) -> None:
        self.serve_items([1, 2, 3])
        source = self.source(floor=100)
        outcome = self.store(source).refresh("api-items")
        self.assertEqual("rejected", outcome.action)
        self.assertIn("at least 100", outcome.message)


class RegistryTests(unittest.TestCase):
    def test_arenanet_names_match_the_documented_setting(self) -> None:
        self.assertEqual(list(ARENANET_REFERENCE_SOURCES), list(arenanet_source_names()))

    def test_curated_names_still_match_their_setting(self) -> None:
        self.assertEqual(sorted(KNOWN_REFERENCE_SOURCES), sorted(source_names()))

    def test_every_endpoint_spec_is_complete(self) -> None:
        for endpoint in ENDPOINTS:
            with self.subTest(endpoint=endpoint.name):
                self.assertTrue(endpoint.name.startswith("api-"))
                self.assertIn(endpoint.mode, ("chunks", "all", "index", "continents", "one"))
                self.assertGreater(endpoint.floor, 0)
                self.assertTrue(endpoint.description)

    def test_the_settings_choose_which_arenanet_sources_are_registered(self) -> None:
        settings = make_settings(temp_root(), arenanet_sources=["api-items", "api-currencies"])
        names = [s.name for s in all_sources(settings, lambda: None)]
        self.assertEqual(["mysticcrafting", "blish-packs", "routes", "estreya", "wardrobe", "legendaries",
                          "peu-research", "map-icons", "maps-without-tiles",
                          # The three other build sites before Snow Crows' (block 49).
                          "metabattle-rotations", "guildjen-rotations", "aw2-rotations", "snowcrows-rotations",
                          "api-items", "api-currencies"],
                         [n for n in names if not n.startswith(("wiki", "blacklion", "gemstore", "gw2eff", "gw2app"))])

    def test_without_a_client_no_api_sources_are_registered(self) -> None:
        self.assertFalse([s for s in all_sources() if s.group == "api"])


class GroupSelectionTests(ArenaNetBase):
    def test_refresh_groups_select_by_kind(self) -> None:
        settings = make_settings(self.root, arenanet_sources=["api-currencies"])
        store = ReferenceStore(settings, all_sources(settings, lambda: self.client), clock=self.clock)
        self.assertEqual(["api-currencies"], [s.name for s in store.select(["api"])])
        self.assertEqual(["mysticcrafting", "blish-packs", "routes"], [s.name for s in store.select(["curated"])])
        self.assertEqual(["estreya", "wardrobe"], [s.name for s in store.select(["web"])][:2])
        self.assertEqual(len(store.sources), len(store.select(["all"])))
        self.assertEqual(["wardrobe", "api-currencies"], [s.name for s in store.select(["wardrobe", "api", "wardrobe"])])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
