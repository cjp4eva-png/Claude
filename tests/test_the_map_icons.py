"""(Step 6, block 4, section 3.1) The game's own icons on both maps.

The wiki keeps the game's map icons as files under exact names.  They are loaded
once - icons do not change - into one dataset, and every place on both maps is
drawn with its own, instead of the dots, triangles and diamonds the map drew
before.

Nothing here touches the network: the fetch is driven with a fake transport that
hands back real PNG bytes.
"""

from __future__ import annotations

import base64
import json
import struct
import unittest
import zlib
from pathlib import Path

from compass.sources.map_icons import (ICONS, MOST_BYTES, PNG_MAGIC, Icons, MapIconsSource,
                                       bytes_of, icons_path, key_for_place, key_of, read_icons,
                                       url_for, wanted_keys)
from compass.pipeline import RefreshError

from tests.compass_support import make_settings, temp_root


def a_png(width: int = 20, height: int = 20) -> bytes:
    """The smallest real PNG: eight bytes of magic, a header, one row, an end."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"".join(b"\x00" + b"\xff\xff\xff\xff" * width for _ in range(height)))
    return PNG_MAGIC + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


class Handed:
    """An HTTP client that hands back what the test says, and remembers the asks."""

    def __init__(self, body: bytes | None = None, bodies: dict[str, bytes] | None = None) -> None:
        self.body = a_png() if body is None else body
        self.bodies = bodies or {}
        self.asked: list[str] = []

    def get(self, url: str, **kwargs):            # noqa: ANN001, ANN201
        self.asked.append(url)

        class Answer:
            pass

        answer = Answer()
        answer.body = self.bodies.get(url, self.body)
        answer.status = 200
        return answer


class TheFileItWritesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.http = Handed()
        self.source = MapIconsSource(self.http)

    def fetch(self):                              # noqa: ANN201
        staging = self.root / "staging"
        return self.source.fetch(staging, self.settings)

    def test_one_line_per_icon_with_the_picture_inside_it(self) -> None:
        fetched = self.fetch()
        rows = read_icons(fetched.path)
        self.assertEqual(len(ICONS), len(rows))
        self.assertEqual(list(wanted_keys()), [row["key"] for row in rows])
        for row in rows:
            with self.subTest(key=row["key"]):
                self.assertTrue(bytes_of(row).startswith(PNG_MAGIC))
                self.assertEqual(len(bytes_of(row)), row["bytes"])
                self.assertTrue(row["file"].endswith(".png"))

    def test_it_asks_the_wiki_for_each_file_by_its_own_name(self) -> None:
        self.fetch()
        self.assertEqual(len(ICONS), len(self.http.asked))
        self.assertIn("https://wiki.guildwars2.com/wiki/Special:FilePath/Waypoint_(map_icon).png",
                      self.http.asked)
        self.assertIn("https://wiki.guildwars2.com/wiki/Special:FilePath/"
                      "Mastery_insight_(Central_Tyria)_(map_icon).png", self.http.asked)

    def test_something_that_is_not_a_png_is_refused_rather_than_stored(self) -> None:
        self.source = MapIconsSource(Handed(b"<!DOCTYPE html><html>not found</html>"))
        with self.assertRaises(RefreshError) as caught:
            self.fetch()
        self.assertIn("did not come back as a PNG", str(caught.exception))

    def test_something_far_too_big_to_be_an_icon_is_refused(self) -> None:
        self.source = MapIconsSource(Handed(PNG_MAGIC + b"\x00" * (MOST_BYTES + 1)))
        with self.assertRaises(RefreshError) as caught:
            self.fetch()
        self.assertIn("not a map icon", str(caught.exception))

    def test_what_it_validates(self) -> None:
        found = self.source.validate(self.fetch().path)
        self.assertEqual([], found.problems)
        self.assertEqual(len(ICONS), found.counts["icons"])
        self.assertGreater(found.counts["bytes"], 0)

    def test_a_file_missing_a_kind_does_not_validate(self) -> None:
        path = self.fetch().path
        rows = [row for row in read_icons(path) if row["key"] != "vista"]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        found = self.source.validate(path)
        self.assertIn("no picture for vista", " ".join(found.problems))

    def test_a_line_whose_picture_is_not_a_png_does_not_validate(self) -> None:
        path = self.fetch().path
        rows = read_icons(path)
        rows[0]["png"] = base64.b64encode(b"not a picture").decode("ascii")
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertIn("is not a PNG", " ".join(self.source.validate(path).problems))

    def test_it_is_loaded_once_and_never_on_a_clock(self) -> None:
        self.assertEqual(0, self.source.default_cadence_days, "icons do not change")
        self.assertFalse(self.source.refresh_on_game_build, "and a patch is not a reason either")


class WhichIconAPlaceDrawsWithTests(unittest.TestCase):
    def test_the_plain_kinds(self) -> None:
        self.assertEqual("waypoint", key_for_place("waypoint"))
        self.assertEqual("vista", key_for_place("vista"))
        self.assertEqual("landmark", key_for_place("landmark"))
        self.assertEqual("heart", key_for_place("heart"))
        self.assertEqual("adventure", key_for_place("adventure"))

    def test_a_sector_has_none_because_it_is_a_name(self) -> None:
        self.assertEqual("", key_for_place("sector"))
        self.assertEqual("", key_for_place(""))

    def test_a_hero_challenge_takes_its_regions_icon(self) -> None:
        self.assertEqual("hero", key_for_place("hero challenge", map_region="Janthir"))
        self.assertEqual("hero:Heart of Thorns",
                         key_for_place("hero challenge", map_region="Heart of Maguuma"))

    def test_a_mastery_insight_takes_its_own_region(self) -> None:
        self.assertEqual("mastery:Tyria", key_for_place("mastery point", region="Tyria"))
        self.assertEqual("mastery:Desert", key_for_place("mastery point", region="Desert"))

    def test_a_region_the_wiki_has_no_picture_for_falls_back_to_none(self) -> None:
        # Jade and Sky are real regions in the game's data; the icons the owner
        # listed do not include them, and "(none)" is what the game itself draws
        # when it does not know the region either.
        self.assertEqual("mastery:none", key_for_place("mastery point", region="Jade"))
        self.assertEqual("mastery:none", key_for_place("mastery point", region=""))


class WhatTheMapAndTheWindowReadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        source = MapIconsSource(Handed())
        fetched = source.fetch(self.root / "staging", self.settings)
        target = icons_path(self.settings.reference.directory)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(fetched.path.read_bytes())

    def test_the_window_reads_them_and_answers_by_kind(self) -> None:
        icons = Icons.load(self.settings.reference.directory)
        self.assertTrue(icons.loaded)
        self.assertEqual(len(ICONS), len(icons))
        self.assertTrue(icons.png("waypoint").startswith(PNG_MAGIC))
        self.assertTrue(icons.png("hero", "Heart of Thorns").startswith(PNG_MAGIC))
        self.assertTrue(icons.png("mastery", "Jade").startswith(PNG_MAGIC), "falls back to none")
        self.assertEqual(b"", icons.png("nothing of the kind"))

    def test_a_machine_with_no_icons_says_so_rather_than_breaking(self) -> None:
        icons = Icons.load(temp_root() / "reference")
        self.assertFalse(icons.loaded)
        self.assertEqual(b"", icons.png("waypoint"))

    def test_the_server_serves_one_by_its_key(self) -> None:
        from compass.server import AppState

        state = AppState(self.settings)
        self.assertTrue(state.map_icon("waypoint").startswith(PNG_MAGIC))
        self.assertEqual(b"", state.map_icon("no such thing"))

    def test_every_place_on_a_map_carries_the_icon_it_draws_with(self) -> None:
        from compass.maps.places import MapPlaces, Place

        found = MapPlaces(id=1, name="Verdant Brink", region="Heart of Maguuma", continent=1, floor=0,
                          continent_rect=((0, 0), (100, 100)), map_rect=((0, 0), (100, 100)),
                          places=[Place(kind="waypoint", name="Jaka Itzel", x=1, y=1),
                                  Place(kind="hero challenge", name="", x=2, y=2),
                                  Place(kind="mastery point", name="Maguuma", x=3, y=3,
                                        extra={"region": "Maguuma"}),
                                  Place(kind="sector", name="Ley Line Confluence", x=4, y=4)])
        payload = found.payload()
        self.assertEqual(["waypoint", "hero:Heart of Thorns", "mastery:Maguuma", ""],
                         [p["icon"] for p in payload["places"]])
        self.assertTrue(all("icon" in row for row in payload["legend"]))


def _braced(text: str, at: int) -> str:
    """One CSS block, from its opening brace to the brace that closes it."""
    start = text.index("{", at)
    depth, i = 0, start
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    return text[start:]


class TheSizesAndTheMarkerTests(unittest.TestCase):
    """What the owner settled on the mockup on 17 September, kept where a screen
    reads it: the stylesheet.  A decision about how big a thing is drawn belongs
    in one place, and this is the test that says so."""

    STYLE = Path(__file__).resolve().parents[1] / "compass" / "web" / "app.css"
    TOKENS = Path(__file__).resolve().parents[1] / "compass" / "web" / "tokens.css"

    def style(self) -> str:
        return self.STYLE.read_text(encoding="utf-8")

    def test_an_icon_is_22_px_and_a_waypoint_28(self) -> None:
        said = self.style()
        self.assertIn(".mapicon { display: block; pointer-events: none; width: 22px; height: 22px; }", said)
        self.assertIn(".mapmark.waypoint .mapicon, .mapmark.waypoint-contested .mapicon "
                      "{ width: 28px; height: 28px; }", said)

    def test_his_marker_is_one_magenta_shape_with_a_rim_and_an_outline(self) -> None:
        # Block 15, section 5a: the body is the 10 px dot it always was, drawn
        # as one shape with its point; 2 px of white rim outside the path and
        # 1 px of dark edge outside that, as two strokes under the fill.
        said = self.style()
        marker = said.split("\n.mapyou {", 1)[1].split("}", 1)[0]
        self.assertIn("width: 10px; height: 10px", marker)
        body = said.split(".mapyou .tear .body {", 1)[1].split("}", 1)[0]
        self.assertIn("fill: var(--map-you)", body)
        self.assertIn("stroke: var(--map-you-rim)", body)
        self.assertIn("stroke-width: 4", body)
        self.assertIn("paint-order: stroke", body)
        edge = said.split(".mapyou .tear .edge {", 1)[1].split("}", 1)[0]
        self.assertIn("stroke: var(--map-mark-edge)", edge)
        self.assertIn("stroke-width: 6", edge)
        self.assertIn("paint-order: stroke", edge)
        self.assertNotIn(".mapyoutip", said, "the tip that was a second thing is gone")

    def test_the_magenta_and_the_rim_are_tokens_and_nothing_else_is(self) -> None:
        tokens = self.TOKENS.read_text(encoding="utf-8")
        self.assertIn("--map-you: #ff4fd8", tokens)
        self.assertIn("--map-you-rim: #ffffff", tokens)
        # ...and the map's own files carry no colour at all.
        for name in ("map.js", "mapwindow.js", "chip.js", "countdown.js"):
            text = (self.STYLE.parent / name).read_text(encoding="utf-8")
            with self.subTest(file=name):
                self.assertNotRegex(text, r"#[0-9a-fA-F]{3,8}\b")
                self.assertNotIn("rgb(", text)

    def test_the_ring_pulses_while_the_position_is_live_and_stops_when_it_is_stale(self) -> None:
        said = self.style()
        ring = said.split(".mapyou::after {", 1)[1].split("}", 1)[0]
        self.assertIn("animation: mapyoupulse", ring)
        self.assertIn("@keyframes mapyoupulse", said)
        self.assertIn(".mapyou.stale::after { animation: none;", said)

    def test_the_pulse_is_not_taken_away_for_reduced_motion(self) -> None:
        """He asked for the pulse; the one exception block that used to turn it
        off is gone, and no other rule may take it away."""
        said = self.style()
        at = said.find("@media (prefers-reduced-motion")
        while at != -1:
            inside = _braced(said, at)
            with self.subTest(block=inside[:60]):
                self.assertNotIn(".mapyou", inside, "his marker's pulse is not for a media query "
                                                    "to turn off: he asked for it")
            at = said.find("@media (prefers-reduced-motion", at + 1)


class TheContractTests(unittest.TestCase):
    def test_the_contract_is_shipped_and_the_floors_are_what_was_loaded(self) -> None:
        from compass.contracts.contract import load_contracts

        contracts = load_contracts()
        self.assertIn("map-icons", contracts)
        contract = contracts["map-icons"]
        self.assertEqual(len(ICONS), contract.requirement("icons").minimum)
        self.assertGreaterEqual(len({kind for kind, _, _ in ICONS}),
                                contract.requirement("kinds").minimum)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
