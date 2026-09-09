"""Spec test 4: an unknown enum value parses to `unknown`, raw preserved, no crash.

ArenaNet adds enum values without a schema bump.  A strict parser crashes on
patch day; a lax one drops the field and the loss is invisible.
"""

from __future__ import annotations

import unittest

from gw2api import EnumRegistry
from gw2api.enums import FIELD_ENUMS, normalize_enums
from gw2api.testing import Stub
from tests.support import item_body, make_client


class EnumRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = EnumRegistry()

    def test_known_value_passes_through(self) -> None:
        parsed = self.registry.parse("Rarity", "Ascended")
        self.assertTrue(parsed.known)
        self.assertEqual("Ascended", parsed.value)
        self.assertEqual("Ascended", parsed.raw)

    def test_unknown_value_buckets_without_losing_the_original(self) -> None:
        parsed = self.registry.parse("Rarity", "Transcendent")
        self.assertFalse(parsed.known)
        self.assertEqual("unknown", parsed.value)
        self.assertEqual("Transcendent", parsed.raw, "the raw string is the durable fact")

    def test_unknown_values_are_counted_so_they_surface(self) -> None:
        for _ in range(3):
            self.registry.parse("ItemType", "JadeBot")
        self.assertEqual({("ItemType", "JadeBot"): 3}, self.registry.unknown_sightings())

    def test_none_and_non_strings_do_not_crash(self) -> None:
        self.assertEqual("unknown", self.registry.parse("Rarity", None).value)
        self.assertEqual("unknown", self.registry.parse("Rarity", 17).value)
        self.assertEqual(17, self.registry.parse("Rarity", 17).raw)

    def test_currency_ingredients_are_a_known_ingredient_type(self) -> None:
        # The reason the schema floor exists at all.
        self.assertTrue(self.registry.parse("IngredientType", "Currency").known)

    def test_normalize_handles_lists_element_wise(self) -> None:
        payload = {"id": 1, "rarity": "Exotic", "flags": ["NoSell", "Shiny", "NoSalvage"]}
        normalize_enums(payload, FIELD_ENUMS["items"], self.registry)
        self.assertEqual(["NoSell", "unknown", "NoSalvage"], payload["flags"])
        self.assertEqual(
            [{"field": "flags", "enum": "ItemFlag", "raw": "Shiny"}],
            payload["unknown_enums"],
        )


class ClientEnumTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_an_unknown_item_type_does_not_break_a_sweep(self) -> None:
        self.transport.queue(
            "/v2/items",
            [Stub(status=200, body=item_body([1]) + item_body([2], type="JadeBotUpgrade", rarity="Mythic"))],
        )

        result = self.client.get_ids("items", [1, 2])

        self.assertEqual(2, len(result.records), "the sweep completed")
        odd = result.by_id()["2"]
        self.assertEqual("unknown", odd["type"])
        self.assertEqual("unknown", odd["rarity"])
        self.assertEqual(
            {("ItemType", "JadeBotUpgrade"), ("Rarity", "Mythic")},
            set(self.client.enums.unknown_sightings()),
        )

    def test_raw_values_survive_into_the_stored_row(self) -> None:
        self.transport.queue(
            "/v2/items", [Stub(status=200, body=item_body([1], rarity="Mythic"))]
        )

        row = self.client.get_ids("items", [1]).rows()[0]

        self.assertEqual("unknown", row["rarity"])
        self.assertIn({"field": "rarity", "enum": "Rarity", "raw": "Mythic"}, row["unknown_enums"])

    def test_unknown_values_are_reported_in_client_status(self) -> None:
        self.transport.queue(
            "/v2/items", [Stub(status=200, body=item_body([1], type="Sprocket"))]
        )
        self.client.get_ids("items", [1])
        self.assertEqual({"ItemType:Sprocket": 1}, self.client.status()["unknown_enum_values"])

    def test_the_cached_payload_is_not_mutated_by_normalisation(self) -> None:
        self.transport.queue(
            "/v2/items", [Stub(status=200, body=item_body([1], rarity="Mythic"))]
        )
        first = self.client.get_ids("items", [1])
        second = self.client.get_ids("items", [1])  # served from cache

        self.assertEqual(1, second.from_cache)
        self.assertEqual("unknown", second.records[0]["rarity"])
        self.assertEqual(
            1, len(second.records[0]["unknown_enums"]),
            "normalising a cached payload twice must not double up its unknowns",
        )
        self.assertEqual(first.records[0]["rarity"], second.records[0]["rarity"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
