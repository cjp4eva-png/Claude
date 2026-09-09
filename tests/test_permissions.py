"""Spec test 7: a missing permission at startup is a specific, actionable error.

"trading post history needs the `tradingpost` scope, this key doesn't have it"
is a better Tuesday than a feature that 403s mysteriously three hours into a
sync.  Scopes cannot be added to an existing key, so the remedy is always a new
key - the message says so.
"""

from __future__ import annotations

import unittest

from gw2api import MissingPermissionError
from gw2api.permissions import FEATURE_SCOPES, missing_scopes
from gw2api.testing import Stub
from tests.support import make_client


def tokeninfo(permissions: list[str]) -> Stub:
    return Stub(status=200, body={
        "id": "ABCD", "name": "hub key", "permissions": permissions, "type": "APIKey",
    })


class StartupValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client(api_key="ABCD-1234")

    def test_missing_scope_names_the_feature_and_the_scope(self) -> None:
        self.transport.queue("/v2/tokeninfo", [tokeninfo(["account", "characters", "builds"])])

        with self.assertRaises(MissingPermissionError) as caught:
            self.client.validate_permissions(["account_sync", "trading_post_history"])

        message = str(caught.exception)
        self.assertIn("trading post history needs the `tradingpost` scope, this key doesn't have it", message)
        self.assertIn("Permissions cannot be added to an existing key", message)
        self.assertEqual(("tradingpost",), caught.exception.missing)
        self.assertEqual(("trading_post_history",), caught.exception.features)

    def test_several_missing_scopes_are_reported_together(self) -> None:
        self.transport.queue("/v2/tokeninfo", [tokeninfo(["account"])])

        with self.assertRaises(MissingPermissionError) as caught:
            self.client.validate_permissions(
                ["account_sync", "trading_post_history", "character_builds", "wallet"]
            )

        message = str(caught.exception)
        for scope in ("tradingpost", "builds", "characters", "wallet"):
            self.assertIn(scope, message)
        self.assertEqual(3, len(caught.exception.features), "one line per broken feature")

    def test_a_sufficient_key_validates_quietly(self) -> None:
        self.transport.queue(
            "/v2/tokeninfo", [tokeninfo(["account", "tradingpost", "characters", "builds", "wallet"])]
        )

        info = self.client.validate_permissions(
            ["account_sync", "trading_post_history", "character_builds", "wallet"]
        )

        self.assertEqual("hub key", info.name)
        self.assertTrue(info.has("tradingpost"))
        self.assertEqual(
            ("account", "tradingpost", "characters", "builds", "wallet"),
            self.client.key_health.verified_scopes,
        )

    def test_an_unknown_feature_name_is_a_programming_error(self) -> None:
        self.transport.queue("/v2/tokeninfo", [tokeninfo(["account"])])
        with self.assertRaises(KeyError):
            self.client.validate_permissions(["definitely_not_a_feature"])

    def test_scope_check_is_pure_and_needs_no_network(self) -> None:
        self.assertEqual({}, missing_scopes(["account", "wallet"], ["wallet"]))
        self.assertEqual(
            {"trading_post_history": ("tradingpost",)},
            missing_scopes(["account"], ["trading_post_history"]),
        )

    def test_every_declared_feature_maps_to_real_scopes(self) -> None:
        from gw2api.permissions import ALL_SCOPES
        for feature, scopes in FEATURE_SCOPES.items():
            self.assertTrue(scopes, f"{feature} declares no scopes")
            self.assertTrue(scopes <= ALL_SCOPES, f"{feature} names a scope the API does not grant")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
