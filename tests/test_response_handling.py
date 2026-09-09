"""§5 status table and §6 retry policy, one case per row.

The distinctions that matter: 400 is a bug, 404 is nothing there, 503 is a
years-long outage rather than a blip, and 500/502/504 are worth waiting out.
"""

from __future__ import annotations

import unittest

from gw2api import (
    BadRequestError,
    EndpointDisabledError,
    GapReason,
    NotFoundError,
    Priority,
    RetriesExhaustedError,
)
from gw2api.errors import TransportError
from gw2api.retry import Outcome, classify
from gw2api.testing import Stub
from tests.support import make_client, price_body


class StatusTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_400_is_not_retried_and_surfaces_as_a_bug(self) -> None:
        self.transport.queue("/v2/items", [Stub(status=400, body={"text": "invalid id list"})] * 3)

        with self.assertRaises(BadRequestError):
            self.client.fetch("items", ids=[1])

        self.assertEqual(1, len(self.transport.calls_to("/v2/items")), "400 is never retried")
        self.assertEqual(GapReason.BAD_REQUEST, self.client.gaps.open_gaps("items")[0].reason)

    def test_404_is_not_retried(self) -> None:
        self.transport.queue("/v2/nosuch", [Stub(status=404, body={"text": "no such endpoint"})] * 3)
        with self.assertRaises(NotFoundError):
            self.client.fetch("nosuch")
        self.assertEqual(1, len(self.transport.calls_to("/v2/nosuch")))

    def test_500_502_504_are_retried_then_recorded(self) -> None:
        for status in (500, 502, 504):
            with self.subTest(status=status):
                client, transport, clock = make_client()
                transport.queue("commerce/prices", [Stub(status=status, body={"text": "x"})] * 4
                                + [Stub(status=200, body=price_body([1]))])

                result = client.get_ids("commerce/prices", [1])

                self.assertEqual(1, len(result.records), "it recovered on the fifth attempt")
                self.assertEqual(5, len(transport.calls_to("commerce/prices")))
                self.assertEqual([], client.gaps.open_gaps("commerce/prices"))

    def test_network_timeouts_are_retried(self) -> None:
        self.transport.queue("commerce/prices", [Stub(raises=TransportError("read timed out"))] * 2)
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])

        result = self.client.get_ids("commerce/prices", [1])

        self.assertEqual(1, len(result.records))
        self.assertEqual(3, len(self.transport.calls_to("commerce/prices")))

    def test_a_timeout_that_never_clears_becomes_a_timeout_gap(self) -> None:
        self.transport.queue("commerce/prices", [Stub(raises=TransportError("read timed out"))] * 8)

        result = self.client.get_ids("commerce/prices", [1])

        self.assertEqual(("1",), result.missing_ids)
        gap = self.client.gaps.open_gaps("commerce/prices")[0]
        self.assertEqual(GapReason.TIMEOUT, gap.reason)
        self.assertIsInstance(result.errors[0], RetriesExhaustedError)

    def test_503_is_marked_unavailable_rather_than_retried(self) -> None:
        self.transport.queue("/v2/skins", [Stub(status=503, body={"text": "endpoint disabled"})] * 5)

        with self.assertRaises(EndpointDisabledError):
            self.client.fetch("skins", ids=[1])

        self.assertEqual(1, len(self.transport.calls_to("/v2/skins")), "503 is not a retry case")
        self.assertIn("skins", self.client.availability.unavailable())
        self.assertEqual(GapReason.DISABLED, self.client.gaps.open_gaps("skins")[0].reason)

        # The next call short-circuits without spending a token at all.
        with self.assertRaises(EndpointDisabledError):
            self.client.fetch("skins", ids=[1])
        self.assertEqual(1, len(self.transport.calls_to("/v2/skins")))

    def test_a_disabled_endpoint_is_re_probed_weekly_not_retried(self) -> None:
        self.transport.queue("/v2/skins", [Stub(status=503, body={"text": "disabled"})])
        with self.assertRaises(EndpointDisabledError):
            self.client.fetch("skins", ids=[1])

        self.clock.advance(7 * 24 * 3600 + 1)
        self.transport.queue("/v2/skins", [Stub(status=200, body=[{"id": 1}])])
        result = self.client.fetch("skins", ids=[1], use_cache=False)

        self.assertTrue(result.ok, "the weekly re-probe found it working again")
        self.assertEqual({}, self.client.availability.unavailable())

    def test_known_disabled_endpoints_are_never_called(self) -> None:
        for endpoint in ("vendors", "gemstore/catalog", "account/mail",
                         "characters/Sir Bearington/dungeons", "achievements/daily"):
            with self.subTest(endpoint=endpoint):
                client, transport, _ = make_client(api_key="K")
                with self.assertRaises(EndpointDisabledError):
                    client.fetch(endpoint)
                self.assertEqual([], transport.calls_to(f"/v2/{endpoint.split('/')[0]}/x"))
                self.assertEqual(
                    0, len([c for c in transport.calls if endpoint.split("/")[0] in c.path
                            and "build" not in c.path]),
                )

    def test_a_sweep_records_holes_and_keeps_going(self) -> None:
        # A full market sweep runs to completion; one bad chunk is a gap, not
        # an abort.
        self.transport.queue(
            "commerce/prices",
            [Stub(status=200, body=price_body([1, 2]))]
            + [Stub(status=500, body={"text": "boom"})] * 5
            + [Stub(status=200, body=price_body([5, 6]))],
        )

        result = self.client.get_ids(
            "commerce/prices", [1, 2, 3, 4, 5, 6], chunk_size=2, priority=Priority.MARKET_SWEEP
        )

        self.assertEqual(4, len(result.records))
        self.assertEqual(("3", "4"), result.missing_ids)
        self.assertFalse(result.complete)
        self.assertEqual(1, len(result.errors))

    def test_raise_on_error_aborts_when_the_caller_asks_for_it(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=400, body={"text": "bad"})])
        with self.assertRaises(BadRequestError):
            self.client.get_ids("commerce/prices", [1], raise_on_error=True)


class ClassificationTests(unittest.TestCase):
    def test_the_status_table_maps_as_documented(self) -> None:
        cases = {
            200: Outcome.SUCCESS,
            206: Outcome.PARTIAL,
            304: Outcome.NOT_MODIFIED,
            400: Outcome.FATAL,
            401: Outcome.RETRY,   # "Invalid access token" - documented as intermittent
            404: Outcome.FATAL,
            429: Outcome.RETRY,
            500: Outcome.RETRY,
            502: Outcome.RETRY,
            503: Outcome.DISABLED,
            504: Outcome.RETRY,
        }
        for status, expected in cases.items():
            with self.subTest(status=status):
                self.assertEqual(expected, classify(status=status).outcome)

    def test_retry_after_is_read_from_the_header(self) -> None:
        decision = classify(status=429, headers={"Retry-After": "12"})
        self.assertEqual(12.0, decision.retry_after)

    def test_an_unparseable_body_does_not_break_classification(self) -> None:
        self.assertEqual(Outcome.RETRY, classify(status=500, body=b"\xff\xfe not json").outcome)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
