"""Spec test 5: a build id change invalidates the static cache.

Reference data changes only when the game does, so `/v2/build` - one cheap
request - is what tells the cache when to stop trusting itself.  An *unknown*
build is treated as "suspect", not as "unchanged": fail closed.
"""

from __future__ import annotations

import unittest

from gw2api import is_static
from gw2api.testing import Stub
from tests.support import item_body, make_client, price_body, set_build


class StaticCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client(build_id=None)
        set_build(self.transport, 170_000)
        self.transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))] * 5)

    def test_static_data_is_served_from_cache_until_the_build_changes(self) -> None:
        self.client.get_ids("items", [1])
        self.client.get_ids("items", [1])
        self.assertEqual(1, len(self.transport.calls_to("/v2/items")), "second read was cached")

        # A new build lands.  The cached entry is now suspect, not gospel.
        self.clock.advance(self.client.config.cache.build_poll_seconds + 1)
        set_build(self.transport, 170_001)

        self.client.get_ids("items", [1])
        self.assertEqual(2, len(self.transport.calls_to("/v2/items")), "cache was revalidated")
        self.assertEqual(170_001, self.client.cache.game_build)
        self.assertEqual(1, self.client.cache.snapshot()["invalidations"])

    def test_build_is_not_polled_more_often_than_the_configured_interval(self) -> None:
        for _ in range(4):
            self.client.get_ids("items", [1])
        self.assertEqual(1, len(self.transport.calls_to("/v2/build")))

    def test_an_unknown_build_fails_closed(self) -> None:
        client, transport, clock = make_client(build_id=None)
        transport.replace("/v2/build", [Stub(status=500, body={"text": "boom"})] * 20)
        transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))] * 5)

        result = client.get_ids("items", [1])

        self.assertIsNone(client.cache.game_build)
        self.assertEqual(
            "estimated", result.records[0].provenance.confidence.value,
            "a record minted while the build is unknown cannot claim to be confirmed",
        )
        # ...and nothing is served from a cache we cannot date.
        client.get_ids("items", [1])
        self.assertEqual(2, len(transport.calls_to("/v2/items")))

    def test_304_revalidates_without_reparsing(self) -> None:
        client, transport, clock = make_client()
        transport.queue(
            "/v2/items",
            [
                Stub(status=200, body=item_body([1]), headers={"Last-Modified": "Wed, 01 Jan 2025 00:00:00 GMT"}),
                Stub(status=304, body=None),
            ],
        )
        client.get_ids("items", [1])

        clock.advance(client.config.cache.build_poll_seconds + 1)
        set_build(transport, 170_099)
        result = client.get_ids("items", [1])

        self.assertEqual(1, len(result.records), "the 304 served the cached payload")
        self.assertEqual(1, client.cache.snapshot()["revalidations"])
        conditional = [c for c in transport.calls_to("/v2/items")
                       if "If-Modified-Since" in c.headers]
        self.assertEqual(1, len(conditional), "the second request carried If-Modified-Since")

    def test_market_data_is_never_cached(self) -> None:
        self.assertFalse(is_static("commerce/prices"))
        self.assertFalse(is_static("account/bank"))
        self.assertFalse(is_static("characters"))
        self.assertTrue(is_static("items"))
        self.assertTrue(is_static("recipes/search"))

        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))] * 2)
        self.client.get_ids("commerce/prices", [1])
        self.client.get_ids("commerce/prices", [1])
        self.assertEqual(2, len(self.transport.calls_to("commerce/prices")),
                         "the snapshot is the point; caching it defeats it")


class TransactionsWindowTests(unittest.TestCase):
    def test_transactions_respect_the_five_minute_server_cache(self) -> None:
        from gw2api import Endpoints

        client, transport, clock = make_client(api_key="K")
        transport.queue(
            "commerce/transactions/current/buys",
            [Stub(status=200, body=[{"id": 1, "item_id": 5, "price": 10}],
                  headers={"X-Page-Total": "1"})] * 4,
        )
        gw2 = Endpoints(client)

        first = gw2.commerce.transactions.get("current/buys")
        again = gw2.commerce.transactions.get("current/buys")
        self.assertIs(first, again, "polling inside the server cache window buys nothing")
        self.assertEqual(1, len(transport.calls_to("current/buys")))

        clock.advance(301)
        gw2.commerce.transactions.get("current/buys")
        self.assertEqual(2, len(transport.calls_to("current/buys")))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
