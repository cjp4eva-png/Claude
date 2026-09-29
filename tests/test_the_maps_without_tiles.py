"""(Step 6, block 4, section 3.7) The maps ArenaNet's tile service has no picture of.

Mistlock Sanctuary and Armistice Bastion answer 404 at every zoom, and the window
asked for their tiles again on every reload.  Every map is checked once against
the service; the ones that answer nothing are written down with the wiki's own
picture of them where their page has one, and after that they are never asked
again: the picture is laid over the map's rectangle, or the map says nobody has
a picture of it and draws its places on a plain ground.

Nothing here touches the network.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.maps.tiles import tiles_for
from compass.sources.maps_without_tiles import (MOST_BYTES, NO_PICTURE, MapsWithoutTilesSource,
                                                WithoutTiles, a_tile_of, list_path, picture_kind,
                                                picture_of_row, read_head, read_pictures, read_rows,
                                                tile_url, tiles_of)

from tests.compass_support import make_settings, temp_root

A_JPEG = b"\xff\xd8\xff\xe0" + b"a map picture" * 8
A_PNG = b"\x89PNG\r\n\x1a\n" + b"a map picture" * 8
NOT_A_PICTURE = b"<!DOCTYPE html><p>Wiki does not have a file with this name.</p>"

#: Two maps: one the service draws, one it does not.
DRAWN, MISSING = 15, 1206


class Service:
    """The tile service and the wiki, as this test says they answer."""

    def __init__(self, *, tiles_for_continent: dict[int, bool] | None = None,
                 pictures: dict[str, bytes] | None = None) -> None:
        self.tiles = {1: True} if tiles_for_continent is None else tiles_for_continent
        self.pictures = pictures or {}
        self.asked: list[str] = []

    def get(self, url: str, **kwargs):             # noqa: ANN001, ANN201
        self.asked.append(url)

        class Answer:
            pass

        answer = Answer()
        if "tiles" in url:
            parts = url.split("/")
            continent = int(parts[3])
            # The missing map's rectangle is outside the continent: its tile x is
            # large, and this service answers nothing there.
            far = int(parts[6]) > 100
            ok = self.tiles.get(continent, False) and not far
            answer.status = 200 if ok else 404
            answer.body = b"\xff\xd8\xff a tile" if ok else b""
            return answer
        answer.status = 200
        answer.body = self.pictures.get(url, NOT_A_PICTURE)
        return answer


class AMapWorld:
    """Two maps on disk, in the shape maps_on_disk answers with."""

    def __init__(self) -> None:
        from compass.maps.places import MapPlaces

        self.maps = {
            DRAWN: MapPlaces(id=DRAWN, name="Queensdale", region="Kryta", continent=1, floor=1,
                             continent_rect=((100, 100), (356, 356)),
                             map_rect=((0, 0), (100, 100))),
            MISSING: MapPlaces(id=MISSING, name="Mistlock Sanctuary", region="The Mists",
                               continent=2, floor=-31,
                               continent_rect=((40_000, 40_000), (40_256, 40_256)),
                               map_rect=((0, 0), (100, 100))),
        }


class TheCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.world = AMapWorld()

    def fetch(self, service: Service):            # noqa: ANN201
        from unittest import mock

        source = MapsWithoutTilesSource(service)
        with mock.patch("compass.maps.maps_on_disk", return_value=self.world.maps):
            return source, source.fetch(self.root / "staging", self.settings)

    def test_it_writes_down_the_map_the_service_answers_nothing_for(self) -> None:
        service = Service(pictures={
            "https://wiki.guildwars2.com/wiki/Special:FilePath/Mistlock_Sanctuary_map.jpg": A_JPEG})
        _, fetched = self.fetch(service)
        rows = read_rows(fetched.path)
        self.assertEqual([MISSING], [row["map_id"] for row in rows])
        self.assertEqual("Mistlock Sanctuary", rows[0]["name"])
        self.assertEqual("Mistlock Sanctuary map.jpg", rows[0]["picture_file"])
        self.assertEqual("image/jpeg", rows[0]["picture_type"])
        # The picture itself is on its own line, once, whatever names it.
        self.assertNotIn("picture", rows[0])
        pictures = read_pictures(fetched.path)
        self.assertEqual(A_JPEG, picture_of_row(pictures["Mistlock Sanctuary map.jpg"]))

    def test_the_heading_says_how_many_maps_were_checked(self) -> None:
        _, fetched = self.fetch(Service())
        head = read_head(fetched.path)
        self.assertEqual(2, head["checked"])
        self.assertIn("never asked of the tile service again", head["what"])

    def test_a_map_with_no_picture_anywhere_is_still_on_the_list(self) -> None:
        _, fetched = self.fetch(Service())          # the wiki has no file of that name
        rows = read_rows(fetched.path)
        self.assertEqual([MISSING], [row["map_id"] for row in rows])
        self.assertNotIn("picture_file", rows[0])
        self.assertEqual({}, read_pictures(fetched.path))

    def test_a_png_is_taken_too(self) -> None:
        service = Service(pictures={
            "https://wiki.guildwars2.com/wiki/Special:FilePath/Mistlock_Sanctuary_map.png": A_PNG})
        _, fetched = self.fetch(service)
        row = read_rows(fetched.path)[0]
        self.assertEqual("image/png", row["picture_type"])
        self.assertEqual(A_PNG, picture_of_row(read_pictures(fetched.path)[row["picture_file"]]))

    def test_the_continents_zoom_is_asked_once_and_not_once_per_map(self) -> None:
        service = Service(tiles_for_continent={1: True, 2: False})
        self.world.maps[99] = self.world.maps[DRAWN]
        self.fetch(service)
        zooms = [url for url in service.asked if url.count("/") == 7 and "tiles" in url]
        self.assertTrue(zooms)
        # Continent 1 answers at the first zoom it is asked, and its two maps cost
        # one request each after that: the ladder is walked once for the floor, not
        # once per map.
        continent_one = [url for url in zooms if "/1/1/" in url]
        self.assertLessEqual(len(continent_one), 3, f"the ladder once, then a tile a map: {continent_one}")
        # Continent 2 answers nothing at all.  Its one map is asked about at the
        # floor's ladder and then, because nothing answered, at every zoom again
        # with its middle and its four corners - block 7, section 5: a floor's zoom
        # is decided by whichever map the pass met first, and that map may answer
        # nowhere while another on the same floor is drawn.
        from compass.sources.maps_without_tiles import CORNER_PROBES, MOST_PROBES

        continent_two = [url for url in zooms if "/2/" in url]
        ladder = len(("8", "7", "6", "5", "4", "3", "2", "1", "0"))
        self.assertLessEqual(len(continent_two), ladder * (1 + CORNER_PROBES) + MOST_PROBES,
                             "bounded, and only for a map that answers nothing")

    def test_one_picture_for_the_many_maps_that_share_a_name(self) -> None:
        from compass.maps.places import MapPlaces

        for map_id in (1267, 1636):
            self.world.maps[map_id] = MapPlaces(
                id=map_id, name="Mistlock Sanctuary", region="The Mists", continent=2, floor=-31,
                continent_rect=((40_000, 40_000), (40_256, 40_256)), map_rect=((0, 0), (100, 100)))
        service = Service(pictures={
            "https://wiki.guildwars2.com/wiki/Special:FilePath/Mistlock_Sanctuary_map.jpg": A_JPEG})
        _, fetched = self.fetch(service)
        self.assertEqual(3, len(read_rows(fetched.path)), "three maps of that name")
        self.assertEqual(1, len(read_pictures(fetched.path)), "and one picture between them")
        asks = [u for u in service.asked if "Mistlock_Sanctuary_map" in u]
        self.assertEqual(1, len(asks), "the wiki was asked for it once")

    def test_what_it_validates(self) -> None:
        source, fetched = self.fetch(Service(pictures={
            "https://wiki.guildwars2.com/wiki/Special:FilePath/Mistlock_Sanctuary_map.jpg": A_JPEG}))
        found = source.validate(fetched.path)
        self.assertEqual([], found.problems)
        self.assertEqual(1, found.counts["maps"])
        self.assertEqual(1, found.counts["with_a_picture"])
        self.assertEqual(1, found.counts["pictures"])
        self.assertEqual(2, found.counts["checked"])

    def test_a_picture_that_is_not_a_picture_does_not_validate(self) -> None:
        import base64

        source, fetched = self.fetch(Service())
        rows = read_rows(fetched.path)
        rows[0]["picture_file"] = "Mistlock Sanctuary map.jpg"
        picture = {"picture_file": "Mistlock Sanctuary map.jpg", "picture_type": "image/jpeg",
                   "picture_sha256": "0" * 64,
                   "picture": base64.b64encode(b"not a picture").decode("ascii")}
        fetched.path.write_text(json.dumps({"what": "x", "checked": 2}) + "\n"
                                + json.dumps(picture) + "\n"
                                + json.dumps(rows[0]) + "\n", encoding="utf-8")
        self.assertIn("is not a picture", " ".join(source.validate(fetched.path).problems))

    def test_it_is_checked_once_and_never_on_a_clock(self) -> None:
        """No clock.  A game update brings it round since block 34 (section 6) - for its second list, the
        world art; the no-tile list is carried over as it stands (tests.test_eternitys_garden_on_its_picture)."""
        source = MapsWithoutTilesSource(Service())
        self.assertEqual(0, source.default_cadence_days)
        self.assertTrue(source.refresh_on_game_build)
        self.assertGreaterEqual(source.builder_version, 1, "it is built here, so it says by what")

    def test_with_no_map_data_it_says_so_rather_than_writing_an_empty_list(self) -> None:
        from unittest import mock

        from compass.pipeline import RefreshError

        source = MapsWithoutTilesSource(Service())
        with mock.patch("compass.maps.maps_on_disk", return_value={}):
            with self.assertRaises(RefreshError) as caught:
                source.fetch(self.root / "staging", self.settings)
        self.assertIn("map data is not on this machine", str(caught.exception))


class WhatTheWindowDoesWithItTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        path = list_path(self.settings.reference.directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        import base64

        path.write_text(
            json.dumps({"what": "checked once", "checked": 900}) + "\n"
            + json.dumps({"map_id": MISSING, "name": "Mistlock Sanctuary", "continent": 2,
                          "floor": -31, "rect": [[40_000, 40_000], [40_256, 40_256]],
                          "picture_file": "Mistlock Sanctuary map.jpg", "picture_type": "image/jpeg",
                          "picture": base64.b64encode(A_JPEG).decode("ascii")}) + "\n"
            + json.dumps({"map_id": 1315, "name": "Armistice Bastion", "continent": 2, "floor": 3,
                          "rect": [[1, 1], [2, 2]]}) + "\n", encoding="utf-8")

    def test_the_list_answers_which_maps_and_their_pictures(self) -> None:
        found = WithoutTiles.load(self.settings.reference.directory)
        self.assertEqual(2, len(found))
        self.assertIn(MISSING, found)
        self.assertIn(1315, found)
        self.assertNotIn(15, found)
        self.assertEqual(A_JPEG, found.picture(MISSING))
        self.assertEqual("image/jpeg", found.picture_type(MISSING))
        self.assertEqual(b"", found.picture(1315), "nobody has a picture of that one")

    def test_the_server_serves_the_picture_and_says_which_maps_have_none(self) -> None:
        from compass.server import AppState

        state = AppState(self.settings)
        body, kind = state.map_picture(MISSING)
        self.assertEqual(A_JPEG, body)
        self.assertEqual("image/jpeg", kind)
        self.assertEqual((b"", ""), state.map_picture(15))

    def test_the_payload_lays_the_picture_over_the_maps_rectangle(self) -> None:
        from compass.maps.places import MapPlaces
        from compass.server import AppState

        state = AppState(self.settings)
        found = MapPlaces(id=MISSING, name="Mistlock Sanctuary", region="The Mists", continent=2,
                          floor=-31, continent_rect=((40_000, 40_000), (40_256, 40_256)),
                          map_rect=((0, 0), (100, 100)))
        said = state.map_picture_payload(found, state.maps_without_tiles())
        self.assertEqual(f"/map-picture/{MISSING}", said["url"])
        self.assertEqual({"left": 40_000, "top": 40_000, "right": 40_256, "bottom": 40_256},
                         said["rect"])
        # ...and says what it is, because nothing is drawn on top of it: a wiki
        # picture is a picture of the map, not a tile of the continent, so a place
        # drawn on it would be in the wrong place (measured on 17 September).
        self.assertIn("cannot be lined up with it", said["words"])
        self.assertFalse(said["places"], "nothing is drawn on top of a picture")

    def test_a_map_nobody_has_a_picture_of_says_the_owners_sentence(self) -> None:
        from compass.maps.places import MapPlaces
        from compass.server import AppState

        state = AppState(self.settings)
        found = MapPlaces(id=1315, name="Armistice Bastion", region="The Mists", continent=2,
                          floor=3, continent_rect=((1, 1), (2, 2)), map_rect=((0, 0), (1, 1)))
        said = state.map_picture_payload(found, state.maps_without_tiles())
        self.assertEqual("", said["url"])
        self.assertEqual(NO_PICTURE, said["words"])
        self.assertTrue(said["places"], "with no picture the places are drawn on the ground")
        self.assertEqual("ArenaNet's tile service has no picture of this map", NO_PICTURE)


class TheCornerIsNotTheMapTests(unittest.TestCase):
    """Block 7, section 5.  The check asked for the first tile of each rectangle -
    its top-left corner - and Mistlock Sanctuary's corner answers 404 while 49 of
    the 81 tiles around its rectangle answer 200.  The map the service draws
    perfectly well went on the list, and the window drew a stretched wiki picture
    with nothing on it: the owner's "looks like shit"."""

    class ACornerless:
        """The service as it really answered on 18 September: this one tile 404s,
        everything else at that zoom answers."""

        def __init__(self, dead: tuple[int, int] = (181, 130)) -> None:
            self.dead, self.asked = dead, []

        def get(self, url: str, **kwargs):        # noqa: ANN001, ANN201
            self.asked.append(url)

            class Answer:
                pass

            answer = Answer()
            if "tiles" in url:
                parts = url.split("/")
                x, y = int(parts[6]), int(parts[7].split(".")[0])
                ok = (x, y) != self.dead
                answer.status, answer.body = (200, b"\xff\xd8\xff a tile") if ok else (404, b"")
                return answer
            answer.status, answer.body = 200, NOT_A_PICTURE
            return answer

    def setUp(self) -> None:
        from compass.maps.places import MapPlaces

        self.root = temp_root()
        self.settings = make_settings(self.root)
        # Mistlock Sanctuary's real rectangle, off the API on 18 September.
        self.maps = {MISSING: MapPlaces(id=MISSING, name="Mistlock Sanctuary", region="Fractals of the Mists",
                                        continent=1, floor=-31,
                                        continent_rect=((46368, 33520), (48416, 35568)),
                                        map_rect=((0, 0), (100, 100)))}

    def test_the_middle_of_the_rectangle_is_asked_about_first(self) -> None:
        at = tiles_of(((46368, 33520), (48416, 35568)), 7)
        self.assertNotEqual((181, 130), at[0], "the corner was what it used to ask about")
        (x0, y0, x1, y1), every = tiles_for(((46368, 33520), (48416, 35568)), 7, 7, margin=1)
        self.assertEqual(sorted(every), sorted(at), "every tile is still asked about, in a new order")
        # The design session probed a 9 x 9 around the rectangle and found 49 of
        # the 81 answering; the window itself draws 11 x 11 for this map - the
        # rectangle's nine tiles each way plus its one-tile margin - and this is
        # that set, whole, in a new order.
        self.assertEqual(121, len(at), "the 11 x 11 the window draws, margin and all")
        middle = (int((x0 + x1) / 2), int((y0 + y1) / 2))
        self.assertIn(at[0], [(middle[0], middle[1]), (middle[0] + 1, middle[1]),
                              (middle[0], middle[1] + 1), (middle[0] + 1, middle[1] + 1)])

    def test_a_map_whose_corner_alone_is_missing_is_not_on_the_list(self) -> None:
        from unittest import mock

        service = self.ACornerless()
        source = MapsWithoutTilesSource(service)
        with mock.patch("compass.maps.maps_on_disk", return_value=self.maps):
            fetched = source.fetch(self.root / "staging", self.settings)
        self.assertEqual([], [row["map_id"] for row in read_rows(fetched.path)],
                         "the service draws this map, so it is drawn")
        self.assertEqual(0, read_head(fetched.path)["maps"])
        tiles = [url for url in service.asked if "tiles" in url]
        self.assertLessEqual(len(tiles), 2, f"one tile answered, so one was asked for: {tiles}")

    def test_a_map_with_no_tile_at_all_is_still_on_the_list_and_says_how_it_was_asked(self) -> None:
        from unittest import mock

        class Nothing(self.ACornerless):
            def get(self, url: str, **kwargs):    # noqa: ANN001, ANN201
                answer = super().get(url, **kwargs)
                if "tiles" in url:
                    answer.status, answer.body = 404, b""
                return answer

        service = Nothing()
        source = MapsWithoutTilesSource(service)
        with mock.patch("compass.maps.maps_on_disk", return_value=self.maps):
            fetched = source.fetch(self.root / "staging", self.settings)
        rows = read_rows(fetched.path)
        self.assertEqual([MISSING], [row["map_id"] for row in rows])
        self.assertIn("answers nothing for this map at any zoom", rows[0]["why"])
        self.assertIn("the middle and the four corners", rows[0]["why"])

    def test_the_probes_are_capped_so_the_pass_ends(self) -> None:
        from compass.sources.maps_without_tiles import MOST_PROBES

        self.assertEqual(24, MOST_PROBES)
        self.assertLess(MOST_PROBES, 81, "a rectangle can be forty tiles across")


class TheContractTests(unittest.TestCase):
    def test_the_contract_is_shipped_with_the_floors_that_were_measured(self) -> None:
        from compass.contracts.contract import load_contracts

        contract = load_contracts()["maps-without-tiles"]
        self.assertGreaterEqual(900, contract.requirement("checked").minimum)
        self.assertTrue(contract.requirement("maps"))
        self.assertTrue(contract.requirement("pictures"))
        self.assertIn("1,086 maps checked", contract.what)


class TheTileAddressTests(unittest.TestCase):
    def test_the_first_tile_of_a_rectangle(self) -> None:
        self.assertEqual((0, 0), a_tile_of(((0, 0), (256, 256)), 7))
        self.assertEqual((156, 156), a_tile_of(((40_000, 40_000), (40_256, 40_256)), 7))

    def test_the_address_the_service_answers(self) -> None:
        self.assertEqual("https://tiles.guildwars2.com/2/-31/7/156/156.jpg",
                         tile_url(2, -31, 7, 156, 156))

    def test_what_counts_as_a_picture(self) -> None:
        self.assertEqual("image/jpeg", picture_kind(A_JPEG))
        self.assertEqual("image/png", picture_kind(A_PNG))
        self.assertEqual("", picture_kind(NOT_A_PICTURE))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
