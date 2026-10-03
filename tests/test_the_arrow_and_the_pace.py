"""(Block 12, section 2) The map shows which way he faces, and his mark moves four times a second.

His words, 20 September 20:21: "lets do add to the compass map the way my
character is facing at all times, i found out i need it when im farming and
trying to follow a trail".  And 20:22: "is there a way for the map to update my
position and way im looking faster than it does now?"  And on 21 September,
at 00:02, the pace: "10 times a second is too much and honestly is not
needed", and then "lets make it 4 times a second".

Four things are held here: the direction, on a kept sample of his own packets;
the arrow's angle and the dot that carries it; the light read and its pace; and
the page, driven in headless Edge with a stand-in for the light read that walks
a circle - the stand-in lives in this test, never in the product.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.maps.position import Position, facing_angle, metres_on_the_map
from compass.screens.map import position_card

from tests.compass_support import make_settings, temp_root

DATA = Path(__file__).resolve().parent / "data" / "position-packets-sample.jsonl"
WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 18, 4, 30, tzinfo=_dt.timezone.utc)

#: A map whose rectangles are the same shape both ways, so a metre is as long
#: across the screen as down it.
SQUARE = SimpleNamespace(id=1, name="Square", map_rect=((-1000, -1000), (1000, 1000)),
                         continent_rect=((0, 0), (200, 200)))


def packet(**over) -> Position:
    said = {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1, "x": 0.0, "y": 0.0,
            "z": 0.0, "facing": [1.0, 0.0], "at": NOW.isoformat()}
    said.update(over)
    return Position.from_payload(said, arrived_at=NOW.isoformat())


class TheAngleTests(unittest.TestCase):
    def test_east_is_ninety_and_north_is_nought(self) -> None:
        self.assertEqual(90.0, facing_angle(packet(facing=[1.0, 0.0]), SQUARE), "east is right")
        self.assertEqual(0.0, facing_angle(packet(facing=[0.0, 1.0]), SQUARE),
                         "a larger z is up the screen, as the position's own conversion has it")
        self.assertEqual(270.0, facing_angle(packet(facing=[-1.0, 0.0]), SQUARE))
        self.assertEqual(315.0, facing_angle(packet(facing=[-0.7071, 0.7071]), SQUARE),
                         "north-west points up and left")

    def test_it_follows_the_conversion_not_a_sign_of_its_own(self) -> None:
        from compass.maps import position as feed

        feed.Z_SIGN = -1.0
        try:
            self.assertEqual(180.0, facing_angle(packet(facing=[0.0, 1.0]), SQUARE),
                             "flipping the one sign flips the arrow with the dot")
        finally:
            feed.Z_SIGN = 1.0

    def test_nothing_to_say_is_no_angle(self) -> None:
        self.assertIsNone(facing_angle(packet(facing=None), SQUARE))
        self.assertIsNone(facing_angle(packet(facing=[0.0, 0.0]), SQUARE))
        self.assertIsNone(facing_angle(packet(map_id=2), SQUARE), "another map")
        self.assertIsNone(facing_angle(None, SQUARE))

    def test_the_dot_carries_it_and_a_dot_without_it_is_the_plain_dot(self) -> None:
        card = position_card(packet(facing=[1.0, 0.0]), SQUARE, NOW)
        self.assertEqual(90.0, card["dot"]["angle"])
        plain = position_card(packet(facing=None), SQUARE, NOW)
        self.assertNotIn("angle", plain["dot"])


class OnHisOwnPacketsTests(unittest.TestCase):
    """The truth that settles the direction: 2,000 consecutive packets he really
    sent, from his day file of 18 September, kept in tests/data."""

    @classmethod
    def setUpClass(cls) -> None:
        lines = DATA.read_text(encoding="utf-8").splitlines()
        head = json.loads(lines[0])
        cls.maps = {int(k): SimpleNamespace(id=int(k), name=v["name"],
                                            map_rect=tuple(tuple(c) for c in v["map_rect"]),
                                            continent_rect=tuple(tuple(c) for c in v["continent_rect"]))
                    for k, v in head["maps"].items()}
        cls.packets = [json.loads(line) for line in lines[1:]]

    def agreement(self, turn) -> tuple[int, int]:
        def when(p):
            return _dt.datetime.fromisoformat(str(p["at"]).replace("Z", "+00:00"))

        close = measured = 0
        for a, b in zip(self.packets, self.packets[1:]):
            f = b.get("facing")
            found = self.maps.get(int(b["map_id"]))
            if not f or a["map_id"] != b["map_id"] or found is None:
                continue
            gap = (when(b) - when(a)).total_seconds()
            if not (0 < gap <= 2.0) or math.hypot(b["x"] - a["x"], b["z"] - a["z"]) < 3.0 \
                    or math.hypot(*f) <= 0.5:
                continue
            p0 = metres_on_the_map(a["x"], a["z"], found)
            p1 = metres_on_the_map(b["x"], b["z"], found)
            moved = math.degrees(math.atan2(p1[0] - p0[0], -(p1[1] - p0[1]))) % 360.0
            arrow = facing_angle(Position.from_payload({**b, "facing": list(turn(f))},
                                                       arrived_at=b["at"]), found)
            if arrow is None:
                continue
            measured += 1
            off = abs(moved - arrow) % 360.0
            if min(off, 360.0 - off) <= 20.0:
                close += 1
        return close, measured

    def test_the_sample_is_his_and_big_enough(self) -> None:
        self.assertGreaterEqual(len(self.packets), 2000)
        self.assertEqual({"CHINO-DESKTOP"}, {p["machine"] for p in self.packets})

    def test_the_arrow_points_the_way_the_dot_moved(self) -> None:
        close, measured = self.agreement(lambda f: f)
        print(f"\n[the arrow] {close:,} of {measured:,} moving pairs within 20 degrees "
              f"({100 * close / measured:.1f}%)")
        self.assertGreater(measured, 1000)
        self.assertGreater(close / measured, 0.5)

    def test_and_no_mirrored_reading_comes_close(self) -> None:
        for name, turn in (("(fx, -fz)", lambda f: (f[0], -f[1])), ("(-fx, fz)", lambda f: (-f[0], f[1])),
                           ("(fz, fx)", lambda f: (f[1], f[0]))):
            close, measured = self.agreement(turn)
            print(f"[the arrow, read as {name}] {close:,} of {measured:,} "
                  f"({100 * close / measured:.1f}%)")
            self.assertLess(close / measured, 0.2, name)


class TheLightReadTests(unittest.TestCase):
    def setUp(self) -> None:
        from compass.maps import maps_on_disk
        from compass.maps.places import map_names

        from tests.test_map_places import BAVA, a_folder

        maps_on_disk.cache_clear()
        map_names.cache_clear()
        self.folder = a_folder(BAVA)
        self.settings = make_settings(self.folder.parent)

    def state_with(self, position):
        from compass.server import AppState

        state = AppState(self.settings)
        state.position = lambda: position              # what the page reads, and nothing else
        return state

    def test_its_keys_are_exactly_these(self) -> None:
        from compass.server import AppState

        said = self.state_with(packet(map_id=1574, x=-119.2, z=213.7, facing=[0.31, -0.95])).where_you_are(NOW)
        self.assertEqual(set(AppState.YOU_KEYS), set(said))
        # ...and the map's stamp, which says when to read the whole map (block 26, 3).
        # ...and the fan: the game's field of view, its width, and the note (block 26, 6).
        # ...and the way line of the Command Center's map box, which moves with him (block 44, section 4).
        self.assertEqual(("map_id", "x", "y", "angle", "stale", "name", "from", "pace_ms", "stamp",
                          "fov", "fan", "fan_note", "way"), AppState.YOU_KEYS)

    def test_a_packet_is_asked_for_once_a_second(self) -> None:
        said = self.state_with(packet(map_id=1574, x=-119.2, z=213.7)).where_you_are(NOW)
        self.assertEqual(1000, said["pace_ms"])
        self.assertEqual("CHINO-DESKTOP", said["from"])

    def test_the_game_on_this_pc_is_asked_for_four_times_a_second(self) -> None:
        from compass.maps.mumble import FROM_THIS_PC

        here = Position.from_payload({"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574,
                                      "x": 1.0, "y": 0.0, "z": 2.0, "facing": [0.0, 1.0],
                                      "at": NOW.isoformat(), "source": FROM_THIS_PC},
                                     arrived_at=NOW.isoformat())
        said = self.state_with(here).where_you_are(NOW)
        self.assertEqual(250, said["pace_ms"])
        self.assertEqual(FROM_THIS_PC, said["from"])

    def test_its_dot_is_the_map_payloads_dot(self) -> None:
        from compass.maps import position as feed
        from compass.server import AppState

        state = AppState(self.settings)
        feed.keep(self.settings.storage.state_directory,
                  {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574, "x": -119.2,
                   "y": 12.4, "z": 213.7, "facing": [0.31, -0.95], "at": NOW.isoformat()}, NOW)
        whole = state.map_payload({}, now=NOW)["map"]["you"]
        light = state.where_you_are(NOW)
        self.assertEqual((whole["x"], whole["y"], whole["angle"], whole["stale"], whole["name"]),
                         (light["x"], light["y"], light["angle"], light["stale"], light["name"]))
        self.assertEqual(1574, light["map_id"])

    def test_no_position_is_every_key_and_the_slow_pace(self) -> None:
        from compass.server import AppState

        said = self.state_with(None).where_you_are(NOW)
        self.assertEqual(set(AppState.YOU_KEYS), set(said))
        self.assertIsNone(said["x"])
        self.assertEqual(1000, said["pace_ms"])

    def test_it_writes_nothing(self) -> None:
        state = self.state_with(packet(map_id=1574, x=-119.2, z=213.7))
        root = Path(self.settings.storage.state_directory)
        before = sorted(p for p in root.rglob("*")) if root.exists() else []
        for _ in range(20):
            state.where_you_are(NOW)
        after = sorted(p for p in root.rglob("*")) if root.exists() else []
        self.assertEqual(before, after)

    def test_the_route_is_there(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn('elif path == "/api/map/you":', said)
        self.assertIn("self._json(state.where_you_are(now))", said)


PAGE = """<!doctype html><meta charset="utf-8">
<style>#host { position: relative; width: 480px; height: 320px; }</style>
<link rel="stylesheet" href="tokens.css"><link rel="stylesheet" href="app.css">
<div id="host"></div>
<div id="out">running</div>
<script src="chip.js"></script>
<script src="map.js"></script>
<script>
  var WHOLE = __WHOLE__;
  var engine = new window.compassMap.Engine(document.getElementById("host"), {});
  engine.show(WHOLE);
  var places = Array.prototype.slice.call(document.querySelectorAll("#host .mapmarks .mapmark"));
  places.forEach(function (el, i) { el.__kept = i + 1; });
  // The stand-in for the light read: he walks a circle, four reads a second.
  var step = 0;
  var real = window.fetch;
  window.fetch = function (url) {
    if (String(url).indexOf("/api/map/you") === 0) {
      step += 1;
      var a = step * 12 * Math.PI / 180;
      var you = { map_id: WHOLE.map.id, x: 256 + 120 * Math.sin(a), y: 256 - 120 * Math.cos(a),
                  angle: (step * 12 + 90) % 360, stale: false, name: "Babyrasta",
                  from: "this PC's game", pace_ms: 250 };
      return Promise.resolve({ json: function () { return Promise.resolve(you); } });
    }
    return real.apply(this, arguments);
  };
  var moves = 0, last = "", wholes = 0;
  var watching = new MutationObserver(function () {
    var el = document.querySelector("#host .mapyou");
    if (el && el.style.transform !== last) { moves += 1; last = el.style.transform; }
  });
  watching.observe(document.getElementById("host"), { attributes: true, subtree: true,
                                                        attributeFilter: ["style"] });
  var alive = true;
  window.compassMap.followHim(engine, function () { return alive; }, function () {});
  // The whole payload, once a second, as the panel reads it.
  var whole = setInterval(function () { wholes += 1; engine.show(WHOLE); }, 1000);
  setTimeout(function () {
    alive = false;
    clearInterval(whole);
    var now = Array.prototype.slice.call(document.querySelectorAll("#host .mapmarks .mapmark"));
    var same = now.length === places.length && now.every(function (el, i) { return el.__kept === i + 1; });
    var you = document.querySelector("#host .mapyou");
    var tear = you.querySelector(".tear");
    var result = { moves: moves, wholes: wholes, places: places.length, same_nodes: same,
                   plain: you.classList.contains("plain") };
    // East, then north-west: the turn the shape makes.
    engine.moveYou({ map_id: WHOLE.map.id, x: 256, y: 256, angle: 90, stale: false, name: "Babyrasta" });
    result.east = tear.style.getPropertyValue("--turn");
    engine.moveYou({ map_id: WHOLE.map.id, x: 256, y: 256, angle: 315, stale: false, name: "Babyrasta" });
    result.north_west = tear.style.getPropertyValue("--turn");
    engine.moveYou({ map_id: WHOLE.map.id, x: 256, y: 256, angle: 315, stale: true, name: "Babyrasta" });
    result.stale = you.classList.contains("stale");
    result.stale_turn = tear.style.getPropertyValue("--turn");
    engine.moveYou({ map_id: WHOLE.map.id, x: 256, y: 256, angle: null, stale: false, name: "Babyrasta" });
    result.no_angle_plain = you.classList.contains("plain");
    result.no_angle_path = tear.querySelector("path").getAttribute("d");
    document.getElementById("out").textContent = JSON.stringify(result);
  }, 5000);
</script>
"""

WHOLE = {
    "map": {"id": 1315, "name": "Armistice Bastion",
            "places": [{"kind": "waypoint", "name": "Mist Portals Waypoint", "x": 120, "y": 120,
                        "shape": "dot", "chat_link": "[&BMULAAA=]"},
                       {"kind": "landmark", "name": "Tower", "x": 300, "y": 200, "shape": "dot"},
                       {"kind": "vista", "name": "A Vista", "x": 400, "y": 400, "shape": "triangle"}],
            "you": {"x": 256, "y": 136, "angle": 90, "stale": False, "name": "Babyrasta"}, "pin": None},
    "tiles": None,
    "picture": {"url": "", "words": "ArenaNet's tile service has no picture of this map", "file": "",
                "places": True, "rect": {"left": 0, "top": 0, "right": 512, "bottom": 512}},
    "this_map": {"note": ""},
}


class ThePageMovesOnlyHisMarkTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
    def test_four_times_a_second_and_the_places_are_never_made_again(self) -> None:
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                                      # pragma: no cover - a PC without Edge
            self.skipTest("Microsoft Edge is not installed here, so the page cannot be driven")
        folder = Path(tempfile.mkdtemp(prefix="the-arrow-"))
        for name in ("map.js", "chip.js", "app.css", "tokens.css"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE.replace("__WHOLE__", json.dumps(WHOLE)), encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=8000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
            capture_output=True, text=True, timeout=180)
        page = out.stdout
        self.assertIn('id="out"', page, f"Edge printed no page: {out.stderr[:400]}")
        said = page.split('<div id="out">')[1].split("</div>")[0]
        self.assertNotEqual("running", said, "the page never finished")
        result = json.loads(said.replace("&quot;", '"').replace("&amp;", "&"))
        print(f"\n[the page] {result}")
        self.assertGreaterEqual(result["moves"], 16, "his mark moved four times a second for five seconds")
        self.assertGreaterEqual(result["wholes"], 4, "while the whole payload was read once a second")
        self.assertEqual(3, result["places"])
        self.assertTrue(result["same_nodes"], "the places were not made again, not once")
        self.assertFalse(result["plain"], "a facing on record draws the point")

        def degrees(said: str) -> float:
            # The shape turns the short way round, so the number it carries runs
            # on past 360 as he turns: the direction is the number round the circle.
            return float(said.replace("deg", "")) % 360.0

        self.assertEqual(90.0, degrees(result["east"]), "facing east, the point is to the right")
        self.assertEqual(315.0, degrees(result["north_west"]), "north-west points up and left")
        self.assertTrue(result["stale"], "stale greys the mark")
        self.assertEqual(315.0, degrees(result["stale_turn"]), "and it keeps its last direction")
        self.assertTrue(result["no_angle_plain"], "no facing on record is the plain disc")
        self.assertEqual("M0,-5 A5,5 0 1,1 0,5 A5,5 0 1,1 0,-5 Z", result["no_angle_path"])


class TheOldRuleIsGoneTests(unittest.TestCase):
    def test_nothing_says_he_asked_for_no_arrow(self) -> None:
        root = Path(__file__).resolve().parent.parent / "compass"
        for path in (root / "maps" / "mumble.py", root / "web" / "app.css", root / "web" / "map.js"):
            said = path.read_text(encoding="utf-8").lower()
            for words in ("asked for no arrow", "no facing, ever", "the facing is not read",
                          "owner asked for no facing"):
                self.assertNotIn(words, said, f"{path.name}: {words}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
