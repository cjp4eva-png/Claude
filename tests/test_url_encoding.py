"""Names go in the path, and this account's characters have accents in them."""

from __future__ import annotations

import unittest

from gw2api.client import _encode_path
from tests.support import make_client


class PathEncodingTests(unittest.TestCase):
    def test_a_name_with_an_accent_becomes_a_legal_url(self) -> None:
        self.assertEqual("characters/Supply%20Side%20Jes%C3%BAs/quests",
                         _encode_path("characters/Supply Side Jesús/quests"))

    def test_plain_endpoints_are_untouched(self) -> None:
        for endpoint in ("items", "account/mastery/points", "commerce/prices"):
            self.assertEqual(endpoint, _encode_path(endpoint))

    def test_encoding_twice_is_the_same_as_encoding_once(self) -> None:
        once = _encode_path("characters/El Chavo Del Ocho/heropoints")
        self.assertEqual(once, _encode_path(once), "an endpoint written either way works")

    def test_the_built_url_carries_the_encoded_name(self) -> None:
        client, _, _ = make_client()
        url = client.build_url("characters/Ñengo/quests")
        self.assertIn("characters/%C3%91engo/quests", url)
        self.assertNotIn("Ñengo", url, "an unencoded name is not a legal URL at all")


if __name__ == "__main__":
    unittest.main()
