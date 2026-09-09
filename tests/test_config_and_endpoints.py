"""§2 schema pinning as a config decision, and the endpoint wrappers on top."""

from __future__ import annotations

import unittest

from gw2api import Config, Endpoints, Priority, SchemaVersionTooOldError
from gw2api.config import MINIMUM_SCHEMA_VERSION, parse_schema_version
from gw2api.errors import ConfigError
from gw2api.testing import Stub
from tests.support import item_body, make_client, price_body


class SchemaPinningTests(unittest.TestCase):
    def test_the_default_pin_is_at_or_after_the_currency_ingredient_fix(self) -> None:
        self.assertGreaterEqual(
            parse_schema_version(Config().schema_version),
            parse_schema_version(MINIMUM_SCHEMA_VERSION),
        )

    def test_an_older_pin_is_refused_with_the_reason(self) -> None:
        with self.assertRaises(SchemaVersionTooOldError) as caught:
            Config(schema_version="2019-12-19T00:00:00.000Z")
        self.assertIn("currency ingredients", str(caught.exception))

    def test_an_older_pin_is_available_deliberately_for_reproducing_old_data(self) -> None:
        config = Config(schema_version="2019-12-19T00:00:00.000Z", allow_old_schema=True)
        self.assertEqual("2019-12-19T00:00:00.000Z", config.schema_version)

    def test_a_nonsense_schema_version_is_a_config_error(self) -> None:
        with self.assertRaises(ConfigError):
            Config(schema_version="latest")

    def test_id_limits_cannot_be_configured_above_the_api_maximum(self) -> None:
        with self.assertRaises(ConfigError):
            Config(max_ids_per_request=500)

    def test_bumping_the_schema_is_recorded_on_every_row(self) -> None:
        # A schema bump is a data-provenance event: rows from before and after
        # must be distinguishable without guesswork.
        client, transport, _ = make_client()
        transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])
        old_row = client.get_ids("commerce/prices", [1]).rows()[0]

        bumped = client.config.with_schema("2024-07-20T01:00:00.000Z")
        client.config = bumped
        transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])
        new_row = client.get_ids("commerce/prices", [1]).rows()[0]

        self.assertNotEqual(old_row["schema_version"], new_row["schema_version"])


class EndpointWrapperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client(api_key="K")
        self.gw2 = Endpoints(self.client)

    def test_families_default_to_sensible_priorities(self) -> None:
        self.assertEqual(Priority.BACKFILL, self.gw2.items.default_priority)
        self.assertEqual(Priority.MARKET_SWEEP, self.gw2.commerce.prices.default_priority)
        self.assertEqual(Priority.ACCOUNT_SYNC, self.gw2.characters.default_priority)

    def test_one_returns_none_rather_than_inventing_a_row(self) -> None:
        self.transport.queue("/v2/items", [Stub(status=206, body=[])])
        self.assertIsNone(self.gw2.items.one(999_999))
        self.assertTrue(self.client.gaps.is_gap("items", 999_999))

    def test_character_summary_is_one_request(self) -> None:
        self.transport.queue(
            "/v2/characters/",
            [Stub(status=200, body={"name": "Sir Bearington", "profession": "Guardian",
                                    "last_modified": "2025-01-02T00:00:00Z"})],
        )
        record = self.gw2.characters.summary("Sir Bearington")
        self.assertEqual("Guardian", record["profession"])
        self.assertEqual(1, len(self.transport.calls_to("/v2/characters/")))
        self.assertIn("Sir%20Bearington", self.transport.calls_to("/v2/characters/")[0].url)

    def test_last_modified_gates_which_characters_are_worth_refetching(self) -> None:
        self.transport.queue(
            "/v2/characters",
            [Stub(status=200, body=[
                {"name": "Alpha", "last_modified": "2025-01-02T00:00:00Z"},
                {"name": "Beta", "last_modified": "2025-01-01T00:00:00Z"},
                {"name": "Gamma"},
            ])],
        )
        summaries = self.gw2.characters.get(["Alpha", "Beta", "Gamma"])

        changed = self.gw2.characters.changed_since(
            summaries,
            {"Alpha": "2025-01-01T00:00:00Z", "Beta": "2025-01-01T00:00:00Z"},
        )

        self.assertEqual(["Alpha", "Gamma"], changed)
        self.assertNotIn("Beta", changed, "unchanged characters are not refetched")

    def test_a_character_without_last_modified_is_treated_as_changed(self) -> None:
        # Rather than silently skipping real edits when the pin is too old.
        self.transport.queue(
            "/v2/characters", [Stub(status=200, body=[{"name": "Delta"}])]
        )
        summaries = self.gw2.characters.get(["Delta"])
        self.assertEqual(["Delta"], self.gw2.characters.changed_since(summaries, {"Delta": None}))

    def test_recipes_with_currency_ingredients_can_be_spotted(self) -> None:
        self.transport.queue(
            "/v2/recipes",
            [Stub(status=200, body=[
                {"id": 1, "type": "Weaponsmith", "output_item_id": 10,
                 "ingredients": [{"type": "Item", "id": 5, "count": 1}]},
                {"id": 2, "type": "Weaponsmith", "output_item_id": 11,
                 "ingredients": [{"type": "Currency", "id": 3, "count": 250}]},
            ])],
        )
        result = self.gw2.recipes.get([1, 2])
        found = self.gw2.recipes.with_currency_ingredients(result)
        self.assertEqual([2], [r["id"] for r in found],
                         "the canary for an under-pinned schema")

    def test_prices_sweep_reports_its_own_holes(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1, 2]))])
        result = self.gw2.commerce.prices.sweep([1, 2, 3])
        self.assertEqual(("3",), result.missing_ids)

    def test_client_status_is_one_dict_for_a_health_endpoint(self) -> None:
        self.transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))])
        self.client.get_ids("items", [1])
        status = self.client.status()
        for key in ("schema_version", "requests_made", "rate_limit", "cache", "key",
                    "open_gaps", "unavailable_endpoints", "unknown_enum_values"):
            self.assertIn(key, status)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
