"""(block 8, section 8) The map's tiles go where the settings say, and nowhere else.

The tile cache used to be a folder inside ``reference.directory``.  That is
right while the reference folder is this PC's own and wrong the moment it is
not - and a window pointed at another PC's reference data is exactly what a
check or a screenshot on real data needs.  Twice it happened: the design
session's scratch settings wrote 1,243 tiles into the owner's store from 15
September, and the coding session's screenshot window wrote 56 more on 18
September (block 7, finding 1).

So the cache has a setting of its own.  Its default is the same folder as
before - a PC that produces its own reference data changes nothing - and a PC
whose reference folder belongs to somebody else points it at a folder of its
own.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from gw2api.settings import DEFAULT_REFERENCE_DIR, DEFAULT_TILES_DIR, OPTIONS_BY_PATH, PATHS_IN_SETTINGS
from compass.maps.tiles import TILE, ZOOM_FILENAME, Tile, TileCache, Tiles
from compass.viewer import tiles_root, viewer_template

from tests.compass_support import make_settings, temp_root


class Answer:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.status = 200


class FakeHttp:
    """A tile service that answers for everything, and counts what it was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def get(self, url: str, **kwargs):           # noqa: ANN001, ARG002
        self.asked.append(url)
        return Answer(b"a tile")


class TheSettingItselfTests(unittest.TestCase):

    def test_the_default_is_where_the_tiles_already_are(self) -> None:
        """His own window must not move a single file for this."""
        self.assertEqual(f"{DEFAULT_REFERENCE_DIR}/tiles", DEFAULT_TILES_DIR)
        self.assertEqual(DEFAULT_TILES_DIR, OPTIONS_BY_PATH["reference.tiles_directory"].default)

    def test_the_note_says_why_it_is_not_a_folder_inside_the_reference_one(self) -> None:
        said = OPTIONS_BY_PATH["reference.tiles_directory"].description
        self.assertIn("not a folder inside reference.directory", said)
        self.assertIn("must not write its tiles into that PC's store", said)

    def test_the_path_guard_watches_it_like_every_other_folder(self) -> None:
        """The guard is what would have refused both accidents while the tests ran."""
        self.assertIn(("reference.tiles_directory", "the map's tile cache"), PATHS_IN_SETTINGS)


class WhereTheTilesGoTests(unittest.TestCase):

    def test_a_scratch_tiles_directory_takes_every_byte_the_cache_writes(self) -> None:
        root = temp_root()
        elsewhere = root / "somewhere-of-its-own"
        settings = make_settings(root, tiles_directory=str(elsewhere))
        cache = TileCache(settings, http=FakeHttp())
        self.assertEqual(elsewhere, cache.root)

        tile = Tile(1, 1, 7, 144, 45)
        self.assertIsNotNone(cache.bytes_for(tile))
        self.assertTrue((elsewhere / "1" / "1" / "7" / "144" / "45.jpg").is_file())

        # ...and the note of which zoom a floor is really drawn at, which used to
        # land beside the tiles in the reference folder.
        cache.closest_zoom(1, 1)
        self.assertTrue((elsewhere / ZOOM_FILENAME).is_file())

        # Nothing at all under the reference folder: not the tiles, not the note.
        reference = Path(settings.reference.directory)
        self.assertFalse((reference / "tiles").exists(),
                         "the reference folder must be untouched by the tile cache")

    def test_the_reference_folder_is_not_where_they_go_when_it_is_somebody_elses(self) -> None:
        """The shape of the accident: real reference data, a scratch tile cache."""
        root = temp_root()
        theirs = root / "their-reference"
        (theirs / "maps-without-tiles").mkdir(parents=True)
        settings = make_settings(root, directory=str(theirs),
                                 tiles_directory=str(root / "mine" / "tiles"))
        cache = TileCache(settings, http=FakeHttp())
        self.assertIsNotNone(cache.bytes_for(Tile(1, -31, 7, 181, 131)))
        self.assertEqual(["maps-without-tiles"], sorted(p.name for p in theirs.iterdir()))
        self.assertTrue((root / "mine" / "tiles" / "1" / "-31" / "7" / "181" / "131.jpg").is_file())

    def test_a_viewer_keeps_its_tiles_on_its_own_disk(self) -> None:
        """Its reference folder is the mirror, so the tiles cannot follow it."""
        said = viewer_template()
        where = said["reference"]["tiles_directory"]
        self.assertNotIn(said["storage"]["published_directory"], where)
        self.assertTrue(where.startswith("%UserProfile%/GW2Compass/"), where)

    def test_settings_with_no_tiles_directory_at_all_still_answer(self) -> None:
        """Nothing built by hand in a test crashes for want of the new field."""

        class OldReference:
            directory = "C:/somewhere/reference"

        class OldSettings:
            reference = OldReference()

            class storage:                       # noqa: N801 - a stand-in, not a class of ours
                state_directory = "C:/somewhere/state"
                published_directory = ""

        self.assertEqual(Path("C:/somewhere/reference/tiles"), tiles_root(OldSettings()))


class TheCheckDoesNotWriteTilesTests(unittest.TestCase):
    """The maps-without-tiles check asks the service and keeps nothing."""

    def test_the_probe_reads_the_service_and_writes_no_tile(self) -> None:
        from compass.sources import maps_without_tiles as source

        said = Path(source.__file__).read_text(encoding="utf-8")
        self.assertNotIn("TileCache", said,
                         "the check asks the service directly; it must not fill a cache")


class TheDrawnPayloadStillNamesItsTilesTests(unittest.TestCase):
    """The setting moves the bytes, never what the page asks for."""

    def test_the_urls_the_page_asks_for_are_the_window_s_own_route(self) -> None:
        payload = Tiles(1, -31, [[46368, 33520], [48416, 35568]], 7, 7).payload()
        self.assertEqual(TILE, payload["tile"])
        for tile in payload["tiles"]:
            self.assertTrue(tile["url"].startswith("/tiles/1/-31/7/"), tile["url"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
