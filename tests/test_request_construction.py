"""Spec test 6: 201 ids are split into two requests automatically.

Plus the rest of §4: the schema version pinned as `?v=` on every request (never
the header), bearer auth, paging by X-Page-Total, and `?ids=all` with a
fall-back for endpoints that do not support it.
"""

from __future__ import annotations

import unittest

from gw2api import DEFAULT_SCHEMA_VERSION, Priority
from gw2api.client import chunked
from gw2api.testing import Stub
from tests.support import item_body, make_client, price_body


class ChunkingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_201_ids_become_two_requests(self) -> None:
        ids = list(range(1, 202))
        self.transport.handle(
            "commerce/prices",
            lambda call: Stub(status=200, body=price_body(call.ids)),
        )

        result = self.client.get_ids("commerce/prices", ids)

        calls = self.transport.calls_to("commerce/prices")
        self.assertEqual(2, len(calls), "201 ids is two requests, not 201")
        self.assertEqual(200, len(calls[0].ids))
        self.assertEqual(1, len(calls[1].ids))
        self.assertEqual(201, len(result.records))
        self.assertTrue(result.complete)

    def test_exactly_200_ids_is_one_request(self) -> None:
        self.transport.handle(
            "commerce/prices", lambda call: Stub(status=200, body=price_body(call.ids))
        )
        self.client.get_ids("commerce/prices", list(range(1, 201)))
        self.assertEqual(1, len(self.transport.calls_to("commerce/prices")))

    def test_duplicate_ids_are_collapsed_before_chunking(self) -> None:
        self.transport.handle(
            "commerce/prices", lambda call: Stub(status=200, body=price_body(call.ids))
        )
        result = self.client.get_ids("commerce/prices", [1, 1, 2, 2, 3])
        self.assertEqual(["1", "2", "3"], list(result.requested_ids))
        self.assertEqual(3, len(self.transport.calls_to("commerce/prices")[0].ids))

    def test_chunked_helper_covers_every_id_exactly_once(self) -> None:
        values = list(range(1, 451))
        chunks = list(chunked(values, 200))
        self.assertEqual([200, 200, 50], [len(c) for c in chunks])
        self.assertEqual(values, [v for chunk in chunks for v in chunk])

    def test_full_market_sweep_arithmetic(self) -> None:
        # ~27,000 tradable items / 200 per request = ~135 requests = ~27s at 5/s.
        self.assertEqual(135, self.client.estimate_requests(27_000))


class RequestShapeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client(api_key="ABCD-1234")

    def test_every_request_pins_the_schema_as_a_query_parameter(self) -> None:
        self.transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))])
        self.client.get_ids("items", [1])

        self.assertTrue(self.transport.calls)
        for call in self.transport.calls:
            self.assertEqual(DEFAULT_SCHEMA_VERSION, call.schema_version,
                             f"{call.endpoint} was sent without ?v=")
            self.assertNotIn(
                "x-schema-version", {k.lower() for k in call.headers},
                "the header form triggers CORS and returns the wrong version",
            )

    def test_a_caller_cannot_override_the_pinned_schema_by_accident(self) -> None:
        self.transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))])
        self.client.fetch("items", params={"v": "2019-12-19T00:00:00.000Z"}, ids=[1])
        self.assertEqual(
            [DEFAULT_SCHEMA_VERSION], self.transport.calls_to("/v2/items")[0].params["v"]
        )

    def test_authenticated_endpoints_use_a_bearer_header(self) -> None:
        self.transport.queue("/v2/account", [Stub(status=200, body={"name": "P.1"})])
        self.client.get_one("account")
        call = self.transport.calls_to("/v2/account")[0]
        self.assertEqual("Bearer ABCD-1234", call.authorization)
        self.assertNotIn("access_token", call.params, "the key never goes in the query string")

    def test_public_endpoints_do_not_leak_the_key(self) -> None:
        self.transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))])
        self.client.get_ids("items", [1])
        self.assertIsNone(self.transport.calls_to("/v2/items")[0].authorization)

    def test_endpoint_names_are_accepted_in_any_form(self) -> None:
        for form in ("items", "/items", "/v2/items", "v2/items"):
            self.transport.queue("/v2/items", [Stub(status=200, body=item_body([1]))])
            self.client.fetch(form, ids=[1], use_cache=False)
        self.assertEqual(4, len(self.transport.calls_to("/v2/items")))


class PagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client(api_key="K")

    def test_paging_stops_when_x_page_total_says_so(self) -> None:
        headers = {"X-Page-Total": "3", "X-Result-Total": "5"}
        self.transport.queue(
            "commerce/transactions/history/sells",
            [
                Stub(status=200, body=[{"id": 1}, {"id": 2}], headers=headers),
                Stub(status=200, body=[{"id": 3}, {"id": 4}], headers=headers),
                Stub(status=200, body=[{"id": 5}], headers=headers),
                Stub(status=500, body={"text": "must not be reached"}),
            ],
        )

        result = self.client.get_paged("commerce/transactions/history/sells", page_size=2)

        self.assertEqual(5, len(result.records))
        self.assertEqual(3, result.requests_made)
        self.assertEqual(5, result.result_total)
        pages = [c.params["page"][0] for c in self.transport.calls_to("history/sells")]
        self.assertEqual(["0", "1", "2"], pages)

    def test_a_failed_page_is_recorded_as_a_query_gap(self) -> None:
        self.transport.queue(
            "commerce/transactions/history/buys",
            [Stub(status=200, body=[{"id": 1}], headers={"X-Page-Total": "2"})]
            + [Stub(status=500, body={"text": "boom"})] * 6,
        )

        result = self.client.get_paged("commerce/transactions/history/buys", page_size=1)

        self.assertEqual(1, len(result.records))
        self.assertTrue(result.errors)
        gap = self.client.gaps.open_gaps("commerce/transactions/history/buys")[0]
        self.assertEqual(1, gap.query["page"], "the gap names the page we could not get")


class IdsAllTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_ids_all_is_used_when_supported(self) -> None:
        self.transport.queue("/v2/currencies", [Stub(status=200, body=[{"id": 1}, {"id": 2}])])
        result = self.client.get_all("currencies")
        self.assertEqual(2, len(result.records))
        self.assertEqual(["all"], self.transport.calls_to("/v2/currencies")[0].ids)

    def test_falls_back_to_index_and_chunks_when_ids_all_is_refused(self) -> None:
        self.transport.queue(
            "/v2/items",
            [
                Stub(status=400, body={"text": "id list too long"}),   # ids=all
                Stub(status=200, body=[1, 2, 3]),                       # index
                Stub(status=200, body=item_body([1, 2, 3])),            # chunk
            ],
        )

        result = self.client.get_all("items", priority=Priority.BACKFILL)

        self.assertEqual(3, len(result.records))
        self.assertTrue(result.complete)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
