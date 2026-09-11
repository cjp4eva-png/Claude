"""Names go in the path, and the game allows accents in them.

The wiki lists the letters a character name may contain.  Every one of them has
to survive the trip into a URL and back, because a name that does not is a
character Compass simply cannot read: before this was fixed, 20 of the owner's
27 characters failed outright.
"""

from __future__ import annotations

import itertools
import unittest
from urllib.parse import unquote

from gw2api.client import _encode_path
from tests.support import make_client

#: The accented letters the game permits in a character name, as the wiki lists
#: them.  Kept here in full rather than sampled: each is a real name someone has.
ALLOWED_ACCENTS = "ÁáÂâÄäÀàÆæÇçÊêÉéËëÈèÏïÍíÎîÑñŒœÔôÖöÓóÚúÜüÛûÙù"

#: What else a name may contain: letters, spaces, and title case.  Three to
#: nineteen characters long.
NAME_MIN, NAME_MAX = 3, 19


def sample_names() -> list[str]:
    """Names built from the allowed letters, at both length limits and with spaces."""
    names = []
    for letter in ALLOWED_ACCENTS:
        names.append(f"{letter.upper()}{'x' * (NAME_MIN - 1)}")
        names.append(f"{letter.upper()}{'x' * (NAME_MAX - 1)}")
        names.append(f"X{letter} Y{letter}")
    names += ["Supply Side Jesús", "El Chavo Del Ochó", "Ñengo", "Œuvre Dæmon", "Àñ Ëxãmple Nàme"]
    return names


class AllowedLettersTests(unittest.TestCase):
    def test_every_allowed_letter_makes_a_legal_url(self) -> None:
        for name in sample_names():
            with self.subTest(name=name):
                encoded = _encode_path(f"characters/{name}/quests")
                self.assertTrue(encoded.isascii(), "a URL path must be ASCII")
                for character in " ":
                    self.assertNotIn(character, encoded)

    def test_every_allowed_letter_comes_back_exactly(self) -> None:
        for name in sample_names():
            with self.subTest(name=name):
                encoded = _encode_path(f"characters/{name}/quests")
                middle = encoded.split("/")[1]
                self.assertEqual(name, unquote(middle), "the name must survive the round trip unchanged")

    def test_encoding_twice_changes_nothing(self) -> None:
        for name in sample_names():
            with self.subTest(name=name):
                once = _encode_path(f"characters/{name}/quests")
                self.assertEqual(once, _encode_path(once))

    def test_every_allowed_letter_is_covered_by_the_fixture(self) -> None:
        used = set("".join(sample_names()))
        for letter in ALLOWED_ACCENTS:
            self.assertTrue(letter in used or letter.upper() in used or letter.lower() in used,
                            f"{letter} is in the allowed list but never exercised")

    def test_the_length_limits_are_exercised(self) -> None:
        lengths = {len(n) for n in sample_names()}
        self.assertIn(NAME_MIN, lengths)
        self.assertIn(NAME_MAX, lengths)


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
