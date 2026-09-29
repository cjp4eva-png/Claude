"""(block 9, section 2) The tile probe asks the map's OWN corners first.

``tiles_of`` builds its list from the map's rectangle plus a tile of margin all
round - the tiles the window really draws - and its four "corner" probes were the
corners of THAT grid: one tile outside the map on every side.

Mother of Stars: Cosmic Observatory (map 1513, continent 1, floor 76, rectangle
[[23590, 22650], [27302, 24826]]) is drawn at the top-left corner of its
rectangle and nowhere else.  The design session fetched all 187 tiles of its
cover on 18 September: twelve answer at zoom 7 - x 92 to 94, y 87 to 90 - and six
of seventy at zoom 6.  The probe reached 92/88 as its 165th request and stopped
at 24, so the map went on the no-tiles list and the window drew plain ground and
the sentence where the service has a picture of the observatory.

The rectangle's own corners are asked about before the margin's now.  This is the
known case, proved here before the dataset was rebuilt once.
"""

from __future__ import annotations

import unittest

from compass.sources.maps_without_tiles import (CORNER_PROBES, MOST_PROBES, MapsWithoutTilesSource,
                                                tiles_of)

#: Map 1513's rectangle, and the tiles the service really answers for at zoom 7.
OBSERVATORY = [[23590.0, 22650.0], [27302.0, 24826.0]]
ANSWERS_AT_7 = [(x, y) for x in (92, 93, 94) for y in (87, 88, 89, 90)]
#: Mistlock Sanctuary, the map block 7's own fix was about: it must stay found.
MISTLOCK = [[46368.0, 33520.0], [48416.0, 35568.0]]


class TheKnownCaseTests(unittest.TestCase):
    """Proved first on the case whose answer is known, as the block asks."""

    def setUp(self) -> None:
        self.order = tiles_of(OBSERVATORY, 7)

    def test_the_tile_the_service_has_is_asked_about_within_the_first_six(self) -> None:
        self.assertIn((92, 88), self.order[:6])
        self.assertEqual(2, self.order.index((92, 88)) + 1,
                         "the middle, then the rectangle's own top-left corner")

    def test_the_order_is_the_middle_then_its_own_corners_then_the_margins(self) -> None:
        self.assertEqual([(99, 92),                                  # the middle
                          (92, 88), (106, 88), (92, 96), (106, 96),  # the rectangle's own
                          (91, 87), (107, 87), (91, 97), (107, 97)], # the margin's
                         self.order[:9])

    def test_and_every_probe_before_this_block_still_comes_after_them(self) -> None:
        """Nothing was taken away: the margin's corners are still asked about, and
        the outward walk still follows."""
        self.assertEqual((98, 92), self.order[9], "then outward from the middle")
        self.assertEqual(187, len(self.order), "17 x 11: the rectangle and a tile of margin")

    def test_the_margins_corners_alone_would_never_have_found_it(self) -> None:
        """What the old order asked about, and why it missed: the middle and the
        margin's four corners are all 404 for this map, and the outward walk from
        the middle does not reach 92/88 inside the probe's 24 requests - it was
        the 165th, measured on 18 September."""
        from compass.maps.tiles import tiles_for

        (x0, y0, x1, y1), tiles = tiles_for(OBSERVATORY, 7, 7, margin=1)
        middle_x, middle_y = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        outward = sorted(tiles, key=lambda at: ((at[0] - middle_x) ** 2
                                                + (at[1] - middle_y) ** 2, at))
        was = [outward[0]] + [at for at in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))
                              if at != outward[0]]
        was += [at for at in outward if at not in set(was)]
        self.assertEqual([(99, 92), (91, 87), (107, 87), (91, 97), (107, 97)], was[:5],
                         "the middle and the MARGIN's corners, which are all 404 here")
        self.assertEqual(24, MOST_PROBES)
        self.assertNotIn((92, 88), was[:MOST_PROBES],
                         "so the tile the service has was never asked about: it sat past "
                         "the 160th request, and the probe stops at 24")
        self.assertGreater(was.index((92, 88)) + 1, 160)


class TheProbeStillFindsWhatItFoundTests(unittest.TestCase):

    def test_mistlock_sanctuary_s_middle_is_still_the_first_request(self) -> None:
        """Block 7's own case: the middle answers on the first request, and the
        rectangle's own corners now come before the margin's."""
        order = tiles_of(MISTLOCK, 7)
        self.assertEqual((185, 134), order[0], "the middle, which answers 200")
        self.assertEqual([(181, 130), (189, 130), (181, 138), (189, 138)], order[1:5],
                         "its own corners")
        self.assertEqual([(180, 129), (190, 129), (180, 139), (190, 139)], order[5:9],
                         "then the margin's")

    def test_a_map_inside_one_tile_asks_about_nothing_twice(self) -> None:
        """A rectangle inside a single tile: the middle IS every corner, and the
        list must not name it nine times."""
        order = tiles_of([[100.0, 100.0], [200.0, 200.0]], 7)
        self.assertEqual(len(order), len(set(order)), "no tile is asked about twice")
        self.assertEqual(4, len(order), "one tile and its margin, clamped at zero")

    def test_every_tile_is_asked_about_once_at_any_size(self) -> None:
        for rect in (OBSERVATORY, MISTLOCK, [[0.0, 0.0], [40000.0, 3000.0]]):
            for zoom in (7, 6, 3):
                order = tiles_of(rect, zoom)
                with self.subTest(rect=rect, zoom=zoom):
                    self.assertEqual(len(order), len(set(order)))


class WhatIsAskedAtTheOtherZoomsTests(unittest.TestCase):

    def test_the_middle_and_both_sets_of_corners(self) -> None:
        self.assertEqual(9, CORNER_PROBES,
                         "the middle, the rectangle's four corners and the margin's four")

    def test_and_the_builder_version_says_a_new_builder_built_the_list(self) -> None:
        """Without it the collapse guard refuses a list that shrank (block 7)."""
        # 6 since block 34 (section 6): the second list, the world art.  The no-tile rules are still 5.
        from compass.sources.maps_without_tiles import NO_TILE_RULES

        self.assertEqual(6, MapsWithoutTilesSource.builder_version)
        self.assertEqual(5, NO_TILE_RULES)
        self.assertTrue(MapsWithoutTilesSource.builds_from_local_data)


class WhatTheProbeAsksInOrderTests(unittest.TestCase):
    """Driven through the source itself, with a service that answers for exactly
    the twelve tiles the real one answers for."""

    class OnlyTheObservatorysCorner:
        def __init__(self) -> None:
            self.asked: list[tuple[int, int, int]] = []

        def get(self, url: str, **kwargs):    # noqa: ANN001, ARG002
            parts = url.rsplit("/", 5)[-5:]
            zoom, x, y = int(parts[2]), int(parts[3]), int(parts[4].split(".")[0])
            self.asked.append((zoom, x, y))
            if zoom == 7 and (x, y) in ANSWERS_AT_7:
                class Answer:
                    status = 200
                    body = b"a tile"
                return Answer()
            from compass.http import HttpError

            raise HttpError("not found", url=url, status=404)

    class TheObservatory:
        id = 1513
        name = "Mother of Stars: Cosmic Observatory"
        continent = 1
        floor = 76
        continent_rect = ((23590.0, 22650.0), (27302.0, 24826.0))

    def test_the_map_is_found_at_the_corner_of_its_own_rectangle(self) -> None:
        http = self.OnlyTheObservatorysCorner()
        source = MapsWithoutTilesSource(http=http)      # type: ignore[arg-type]
        found = source.a_tile_the_service_has(http, self.TheObservatory(), {})  # type: ignore[arg-type]
        self.assertEqual((7, (92, 88)), found)
        # The floor's closest zoom is asked first, from the middle, and this map's
        # middle answers at no zoom - so every zoom's middle is asked (8 down to
        # 0), and then each zoom's middle and corners in turn.  At zoom 7 its own
        # top-left corner is the second request of that zoom, and the answer.
        at_seven = [at for at in http.asked if at[0] == 7]
        self.assertEqual([(7, 99, 92), (7, 99, 92), (7, 92, 88)], at_seven)
        self.assertEqual((7, 92, 88), http.asked[-1], "found, and nothing asked after it")

    def test_and_it_is_not_on_the_list(self) -> None:
        http = self.OnlyTheObservatorysCorner()
        source = MapsWithoutTilesSource(http=http)      # type: ignore[arg-type]
        self.assertIsNotNone(
            source.a_tile_the_service_has(http, self.TheObservatory(), {}))  # type: ignore[arg-type]

    def test_a_map_the_service_has_nothing_for_is_still_on_it(self) -> None:
        class Nothing:
            asked = 0

            def get(self, url: str, **kwargs):    # noqa: ANN001, ARG002
                Nothing.asked += 1
                from compass.http import HttpError

                raise HttpError("not found", url=url, status=404)

        http = Nothing()
        source = MapsWithoutTilesSource(http=http)      # type: ignore[arg-type]
        self.assertIsNone(
            source.a_tile_the_service_has(http, self.TheObservatory(), {}))  # type: ignore[arg-type]


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
