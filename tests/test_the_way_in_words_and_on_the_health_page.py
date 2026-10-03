"""Block 44, section 4: THE WORDS AND THE HEALTH PAGE.

The refresh job's row names his marker packs and the walked network with their counts ("routes: 390 maps, 15 MB,
rebuilt 2 Oct 21:00" - the design's words); the Command Center's map box shows the in-game overlay's way in the
add-on's own words ("the way: 323 m, about 50 s - ..."), carried by the light read so it moves with him; and
compass/everywhere.py's two sentences: a map with no network ("no routes known for this map yet") and a target off
every known path.  On made files (never his).
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import health
from compass.everywhere import NO_ROUTES_HERE, SENTENCES, TARGET_OFF_THE_KNOWN_GROUND, no_routes_for
from compass.routes import PACKS_FILENAME, ROUTES_FILENAME, map_file, packs_folder, routes_folder
from compass.routes.network import build_map, write
from compass.screens import map as screen

from tests.compass_support import make_settings, temp_root
from tests.test_the_refresh_row_names_its_sources import ROTATIONS, a_manifest, the_row

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
WAY = {"to": "Harvest Den Waypoint", "seconds": 50, "metres": 323,
       "legs": [{"kind": "air", "metres": 17, "seconds": 3, "points": []},
                {"kind": "foot", "metres": 306, "seconds": 47, "points": []}], "near": [0, 0]}


def the_packs(settings, read_at: str = "2026-10-02T21:00:00+00:00") -> None:  # noqa: ANN001
    folder = packs_folder(settings.reference.directory)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PACKS_FILENAME).write_text(json.dumps({
        "read_at": read_at, "packs": [{"name": f"p{i}.taco"} for i in range(18)],
        "trails": [{"map_id": 1550}] * 14559, "markers": [[0, 0, 0, "raptor"]] * 6741}), encoding="utf-8")


def the_routes(settings, built_at: str = "2026-10-02T21:00:00+00:00", maps: int = 390,  # noqa: ANN001
               size: int = 15_100_000) -> None:
    folder = routes_folder(settings.reference.directory)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ROUTES_FILENAME).write_text(json.dumps({
        "built_at": built_at, "maps": {str(m): {} for m in range(maps)}, "bytes": size}), encoding="utf-8")


def local(stamp: str) -> str:
    moment = _dt.datetime.fromisoformat(stamp).astimezone()
    return f"{moment.day} {moment:%b %H:%M}"


class TheRefreshRowNamesThemTests(unittest.TestCase):
    def test_the_designs_words_with_the_counts(self) -> None:
        settings = make_settings(temp_root())
        the_packs(settings)
        the_routes(settings)
        at = local("2026-10-02T21:00:00+00:00")
        self.assertEqual(f"marker packs: 18 packs, 14,559 trails, 6,741 mount markers, read {at}",
                         health._packs_words(settings))
        self.assertEqual(f"routes: 390 maps, 15 MB, rebuilt {at}", health._routes_words(settings))
        the_routes(settings, maps=406, size=9_473_966)
        self.assertEqual(f"routes: 406 maps, 9.5 MB, rebuilt {at}", health._routes_words(settings),
                         "under 10 MB: one decimal")

    def test_none_read_yet_says_so(self) -> None:
        settings = make_settings(temp_root())
        self.assertEqual(("marker packs: not read yet", "routes: not built yet"),
                         (health._packs_words(settings), health._routes_words(settings)))

    def test_on_the_row_after_the_rotations(self) -> None:
        settings = make_settings(temp_root())
        a_manifest(settings, **{"snowcrows-rotations": ROTATIONS})
        the_packs(settings)
        the_routes(settings)
        notes = the_row(settings)["notes"]
        rotations = next(i for i, n in enumerate(notes) if n.startswith("rotations: "))
        self.assertEqual(["marker packs: ", "routes: "], [n[:len(w)] for n, w in zip(notes[rotations + 1:],
                                                                                    ("marker packs: ", "routes: "))])


class TheWayLineTests(unittest.TestCase):
    def test_the_add_ons_words_and_where_they_come_from(self) -> None:
        line = screen.way_line({"way": WAY, "note": ""})
        self.assertEqual("the way: 323 m, about 50 s - 17 m in the air, then 306 m on foot", line["words"])
        self.assertEqual(("Harvest Den Waypoint", screen.WAY_TITLE.format(to="Harvest Den Waypoint")),
                         (line["to"], line["title"]))

    def test_the_two_sentences_of_everywhere(self) -> None:
        # Block 45, 1(d) (his 286): the TARGET's map named - under "Lowland Shore · where you are now" the sentence of
        # block 44 read as if Lowland Shore had none (the check's T48).
        self.assertEqual("no routes known for {map} yet", NO_ROUTES_HERE)
        self.assertEqual("no routes known for Victory or Death yet", no_routes_for("Victory or Death"))
        self.assertEqual("no routes known for this map yet", no_routes_for(""), "a map with no name of its own")
        self.assertIn(NO_ROUTES_HERE, SENTENCES)
        self.assertIn(TARGET_OFF_THE_KNOWN_GROUND, SENTENCES)
        off = screen.way_line({"way": WAY, "note": TARGET_OFF_THE_KNOWN_GROUND})
        self.assertEqual("the way: 323 m, about 50 s - 17 m in the air, then 306 m on foot · "
                         + TARGET_OFF_THE_KNOWN_GROUND, off["words"])
        named = no_routes_for("Victory or Death")
        self.assertEqual({"words": named, "to": "", "title": screen.WAY_TITLE_NO_TARGET, "map_id": 1550},
                         screen.way_line({"way": None, "note": named, "map_id": 1550}))

    def test_nothing_where_the_game_does_not_run_or_the_needle_points_nowhere(self) -> None:
        self.assertIsNone(screen.way_line(None))
        self.assertIsNone(screen.way_line({"way": None, "note": ""}))

    def test_standing_on_the_target_the_line_says_you_are_there(self) -> None:
        # Block 45, 1(c) (his 284): the feed's way of no leg - the check of block 44 saw "the way: 0 m, about 0 s - ".
        there = {"to": "Harvest Den Waypoint", "seconds": 0, "metres": 0, "legs": [], "near": None}
        line = screen.way_line({"way": there, "note": ""})
        self.assertEqual(("you are there", "Harvest Den Waypoint"), (line["words"], line["to"]))

    def test_the_panel_draws_it_under_the_maps_name_and_the_light_read_moves_it(self) -> None:
        js = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertIn('if (you && "way" in you) wayLine(you.way);', js)
        self.assertIn("wayLine(d.way);", js)
        self.assertIn('node("p", "mapline way")', js)
        # ...and only under the name of the map he stands on (block 45, 1(d)): the page knows the map it shows.
        self.assertIn("where.dataset.shown = d.map", js)
        self.assertIn("String(way.map_id) !== where.dataset.shown", js)


class TheWindowCarriesItTests(unittest.TestCase):
    """The map payload and the light read carry the feed's way line; none until the feed runs."""

    def setUp(self) -> None:
        from compass.maps import maps_on_disk
        from compass.maps import position as feed
        from compass.server import AppState

        from tests.test_map_places import BAVA, OASIS, a_folder

        maps_on_disk.cache_clear()
        folder = a_folder(BAVA, OASIS)
        self.state = AppState(make_settings(folder.parent))
        self.now = _dt.datetime(2026, 10, 2, 21, 0, tzinfo=_dt.timezone.utc)
        feed.keep(self.state.settings.storage.state_directory,
                  {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574, "x": 0.0, "y": 0.0,
                   "z": 0.0, "at": self.now.isoformat()}, self.now)

    def test_none_until_the_feed_runs_then_its_way(self) -> None:
        self.assertIsNone(self.state.map_payload({}, now=self.now)["way"])
        self.assertIsNone(self.state.where_you_are(self.now)["way"])
        self.state._overlay_feed = SimpleNamespace(way_now=lambda: {"way": WAY, "note": ""})
        line = screen.way_line({"way": WAY, "note": ""})
        self.assertEqual(line, self.state.map_payload({}, now=self.now)["way"])
        self.assertEqual(line, self.state.where_you_are(self.now)["way"])


class TheFeedSaysWhyTests(unittest.TestCase):
    """Feed.way_now: the kept way with its word - no network on the target's map, or a target off every piece."""

    def setUp(self) -> None:
        from unittest import mock

        from tests.test_the_overlay_feed import a_schedule, the_maps, the_unlock_lists

        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)

    def test_no_network_then_a_target_off_every_piece(self) -> None:
        from compass import overlay

        from tests.test_the_overlay_feed import HERE, MOMENT, AWindow

        window = AWindow(self.root)
        later = MOMENT + _dt.timedelta(minutes=10)
        feed = overlay.Feed(window, clock=lambda: later, fetch=None)
        self.assertIsNone(feed.way_now(), "nothing kept yet")
        window.playing(dict(HERE, y=12.3, mount=0), later)
        feed.keep()
        self.assertEqual({"way": None, "note": "no routes known for Hearth's Glow yet", "map_id": 1558}, feed.way_now(),
                         "Hearth's Glow has no network: the target's map named, and the map he stands on")
        # A short trail through where he stands, going away from the appointment's waypoint (Homestead, 135 m off):
        # 40 points, a small piece, none of it within 60 m of the waypoint - the target lies off every piece.
        hx, hz = HERE["x"], HERE["z"]
        wx, wz = 117.531, -49.499
        across = math.hypot(wx - hx, wz - hz)
        ux, uz = (hx - wx) / across, (hz - wz) / across
        line = [(hx + ux * 2.0 * k, 12.3, hz + uz * 2.0 * k) for k in range(40)]
        write(map_file(Path(window.settings.reference.directory), 1558), build_map(1558, ground=[line]))
        feed.keep()
        said = feed.way_now()
        self.assertEqual(TARGET_OFF_THE_KNOWN_GROUND, said["note"])
        self.assertEqual(["air"], [leg["kind"] for leg in said["way"]["legs"]])
        self.assertAlmostEqual(across, said["way"]["metres"], delta=1.0)


if __name__ == "__main__":
    unittest.main()
