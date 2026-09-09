"""Spec test 2: a 403 saying "invalid key" is retried, not treated as death.

The wiki documents that valid keys intermittently report invalid.  A client that
disables the key on the first 403 turns a five-second blip into a manual
"generate a new key" chore.
"""

from __future__ import annotations

import unittest

from gw2api import KeyState, RetriesExhaustedError
from gw2api.errors import KeyFailedError
from gw2api.testing import Stub
from tests.support import make_client


class InvalidKeyRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client(api_key="ABCD-1234")

    def test_invalid_key_403_is_retried_and_recovers(self) -> None:
        self.transport.queue(
            "/v2/account",
            [
                Stub(status=403, body={"text": "invalid key"}),
                Stub(status=403, body={"text": "invalid key"}),
                Stub(status=200, body={"name": "Player.1234", "age": 100}),
            ],
        )

        record = self.client.get_one("account")

        self.assertEqual("Player.1234", record["name"])
        self.assertEqual(3, len(self.transport.calls_to("/v2/account")))
        self.assertEqual(KeyState.HEALTHY, self.client.key_health.state,
                         "a key that answered must not stay suspect")

    def test_key_is_suspect_not_failed_after_a_run_of_403s(self) -> None:
        self.transport.queue(
            "/v2/account", [Stub(status=403, body={"text": "invalid key"})] * 5
        )

        with self.assertRaises(RetriesExhaustedError):
            self.client.get_one("account")

        self.assertEqual(KeyState.SUSPECT, self.client.key_health.state)
        self.assertTrue(self.client.key_health.usable, "a suspect key is still used")
        self.assertFalse(
            self.client.key_health.failure_criteria_met(),
            "five retries inside 15 seconds is one bad minute, not a dead key",
        )

    def test_failure_criteria_need_both_a_count_and_a_window(self) -> None:
        health = self.client.key_health
        for _ in range(3):
            health.record_failure(403, "invalid key")
        self.assertFalse(health.failure_criteria_met(), "3 failures, but no elapsed window")

        health.record_success()
        for _ in range(3):
            health.record_failure(403, "invalid key")
            self.clock.advance(8 * 60)
        self.assertTrue(health.failure_criteria_met(), "3 failures spread over 24 minutes")

    def test_a_key_cannot_be_declared_dead_without_verification(self) -> None:
        health = self.client.key_health
        for _ in range(3):
            health.record_failure(403, "invalid key")
            self.clock.advance(8 * 60)

        with self.assertRaises(ValueError):
            health.mark_failed(verified=False)
        self.assertEqual(KeyState.SUSPECT, health.state)

    def test_verify_key_restores_health_and_reports_scopes(self) -> None:
        self.client.key_health.record_failure(403, "invalid key")
        self.transport.queue(
            "/v2/tokeninfo",
            [Stub(status=200, body={"id": "K1", "name": "hub", "permissions": ["account", "wallet"]})],
        )

        info = self.client.verify_key()

        self.assertEqual(("account", "wallet"), info.permissions)
        self.assertEqual(KeyState.HEALTHY, self.client.key_health.state)

    def test_verify_key_marks_failed_only_once_criteria_are_met(self) -> None:
        health = self.client.key_health
        for _ in range(2):
            health.record_failure(403, "invalid key")
            self.clock.advance(8 * 60)
        # Third failure arrives via the verification call itself.
        self.transport.queue(
            "/v2/tokeninfo", [Stub(status=403, body={"text": "invalid key"})] * 5
        )

        with self.assertRaises(KeyFailedError) as caught:
            self.client.verify_key()

        self.assertEqual(KeyState.FAILED, self.client.key_health.state)
        self.assertIn("tokeninfo", str(caught.exception))
        # A failed key stops being used, loudly.
        with self.assertRaises(KeyFailedError):
            self.client.get_one("account")

    def test_a_401_is_treated_as_a_key_problem_like_a_403(self) -> None:
        # The live API answers a bad or expired key with 401 "Invalid access
        # token", which the published status table does not mention.
        self.transport.queue(
            "/v2/account",
            [Stub(status=401, body={"text": "Invalid access token"})] * 2
            + [Stub(status=200, body={"name": "Player.1234"})],
        )

        record = self.client.get_one("account")

        self.assertEqual("Player.1234", record["name"])
        self.assertEqual(3, len(self.transport.calls_to("/v2/account")))
        self.assertEqual(KeyState.HEALTHY, self.client.key_health.state)

    def test_a_401_that_never_clears_says_it_is_about_the_key(self) -> None:
        from gw2api.cli import humanise

        self.transport.queue(
            "/v2/account", [Stub(status=401, body={"text": "Invalid access token"})] * 6
        )
        with self.assertRaises(Exception) as caught:
            self.client.get_one("account")

        problem, remedy = humanise(caught.exception)
        self.assertIn("refused the API key", problem)
        self.assertIn("account.arena.net", remedy)
        self.assertEqual(KeyState.SUSPECT, self.client.key_health.state)

    def test_a_key_check_fails_fast_instead_of_working_through_the_ladder(self) -> None:
        # Startup validation is a diagnostic: it should report in a second, not
        # in half a minute. Key *death* still needs the long window.
        self.transport.queue(
            "/v2/tokeninfo", [Stub(status=401, body={"text": "Invalid access token"})] * 6
        )
        with self.assertRaises(Exception):
            self.client.token_info(force=True)
        self.assertEqual(2, len(self.transport.calls_to("/v2/tokeninfo")))

    def test_a_403_naming_a_scope_is_not_retried(self) -> None:
        # Missing permission is a permanent refusal: retrying it just burns
        # budget on a certainty.
        self.transport.queue(
            "/v2/account/wallet",
            [Stub(status=403, body={"text": "requires scope wallet"})] * 3,
        )

        with self.assertRaises(Exception) as caught:
            self.client.get_one("account/wallet")

        self.assertIn("wallet", str(caught.exception))
        self.assertEqual(1, len(self.transport.calls_to("/v2/account/wallet")))

    def test_a_scope_403_does_not_count_against_key_health(self) -> None:
        # The key is fine; the permissions are not. Blaming key health here
        # would eventually quarantine a perfectly good key.
        self.transport.queue(
            "/v2/account/wallet", [Stub(status=403, body={"text": "requires scope wallet"})]
        )

        with self.assertRaises(Exception):
            self.client.get_one("account/wallet")

        self.assertEqual(KeyState.HEALTHY, self.client.key_health.state)
        self.assertEqual(0, len(self.client.key_health.failures))

    def test_authenticated_call_without_a_key_fails_before_spending_a_request(self) -> None:
        client, transport, _ = make_client(api_key=None)
        with self.assertRaises(Exception):
            client.get_one("account")
        self.assertEqual([], transport.calls_to("/v2/account"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
