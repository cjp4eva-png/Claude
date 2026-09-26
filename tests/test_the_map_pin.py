"""(10.6) The pin: one at a time, from any waypoint chip on the Command Center.

A click on a waypoint chip - Do next, appointments, checklist, parking, Your
list - copies the code the way it always has **and** marks the map, in the panel
on the right and in the map's own window at the same moment.  One pin: a second
click on another chip moves it, a click on the pin's own line clears it.

When the pin is on a map that is not the map showing, the panel says "pin on
<map name> - show"; asking for it holds that map until his position changes map,
and then his position wins the panel back.

The pin is kept in ``state/window/map-pin.json`` so the two places agree, and so
it is still there when he comes back.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.maps import maps_on_disk
from compass.maps import pin as pinning
from compass.screens import map as screen
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_map_places import BAVA, OASIS, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 15, 20, 0, tzinfo=_dt.timezone.utc)

#: Mantle's Arrival Waypoint, the chip the parking row for Traversing the Titan
#: carries, and a second waypoint on the same map to move the pin to.
MANTLE = "[&BGEPAAA=]"
NODULE = "[&BG0PAAA=]"


class WhereThePinIsKeptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"

    def test_beside_the_windows_own_things(self) -> None:
        self.assertEqual(("window", "map-pin.json"), (pinning.DIRNAME, pinning.FILENAME))
        self.assertEqual(self.state / "window" / "map-pin.json", pinning.path_of(self.state))

    def test_with_nothing_written_there_is_no_pin_and_no_crash(self) -> None:
        self.assertIsNone(pinning.read(self.state))

    def test_one_written_is_read_back_whole(self) -> None:
        pinning.write(self.state, {"name": "Mantle's Arrival Waypoint", "map_id": 1574,
                                   "chat_link": MANTLE, "x": 36051.3, "y": 11654.2})
        found = pinning.read(self.state)
        self.assertEqual("Mantle's Arrival Waypoint", found["name"])
        self.assertEqual(1574, found["map_id"])

    def test_and_taking_it_away_leaves_no_pin(self) -> None:
        pinning.write(self.state, {"name": "x", "map_id": 1})
        pinning.write(self.state, None)
        self.assertIsNone(pinning.read(self.state))

    def test_the_file_says_what_it_is_in_his_words(self) -> None:
        path = pinning.write(self.state, {"name": "x", "map_id": 1})
        said = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("one pin", said["what"].lower())
        self.assertIn("written_at", said)

    def test_a_ruined_file_is_no_pin_rather_than_a_crash(self) -> None:
        path = pinning.path_of(self.state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertIsNone(pinning.read(self.state))


class WhatAChipsCodeFindsTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.maps = maps_on_disk(str(self.folder))

    def test_the_chat_code_is_enough(self) -> None:
        """Every waypoint carries its own code, so nothing is matched by name."""
        found = pinning.find(self.maps, MANTLE)
        self.assertEqual("Mantle's Arrival Waypoint", found["name"])
        self.assertEqual(1574, found["map_id"])
        self.assertEqual("Bava Nisos", found["map_name"])
        self.assertEqual((36051.3, 11654.2), (found["x"], found["y"]))

    def test_a_code_on_no_map_this_pc_knows_finds_nothing(self) -> None:
        self.assertIsNone(pinning.find(self.maps, "[&BZZZZZZZ=]"))
        self.assertIsNone(pinning.find(self.maps, ""))

    def test_a_landmarks_code_is_not_a_waypoint(self) -> None:
        """The chips are waypoints; a point of interest is not one."""
        self.assertIsNone(pinning.find(self.maps, "[&BF8PAAA=]"))

    def test_a_pin_carries_where_it_came_from_and_when(self) -> None:
        made = pinning.make(self.maps, MANTLE, came_from="Traversing the Titan", now=NOW)
        self.assertEqual("Traversing the Titan", made["from"])
        self.assertEqual(NOW.isoformat(), made["at"])

    def test_and_an_unknown_code_makes_no_pin(self) -> None:
        self.assertIsNone(pinning.make(self.maps, "[&BZZZZZZZ=]"))


class ThePinsLineTests(unittest.TestCase):
    def test_with_no_pin_it_says_how_to_place_one(self) -> None:
        card = screen.pin_card(None)
        self.assertEqual("No pin. Click a waypoint chip on the Command Center and it is marked "
                         "here.", card["line"])
        self.assertEqual("", card["name"])

    def test_one_placed_names_the_chip_it_came_from(self) -> None:
        card = screen.pin_card({"name": "Mantle's Arrival Waypoint", "map_id": 1574,
                                "map_name": "Bava Nisos", "from": "Traversing the Titan"})
        self.assertEqual("Mantle's Arrival Waypoint", card["name"])
        self.assertEqual("placed when you clicked its chip on the Command Center "
                         "(Traversing the Titan) · one pin at a time", card["line"])

    def test_and_the_line_that_clears_it(self) -> None:
        card = screen.pin_card({"name": "x", "map_id": 1574})
        self.assertEqual("clear the pin", card["clear"])

    def test_on_the_map_showing_there_is_nothing_to_ask_for(self) -> None:
        class Showing:
            id = 1574

        card = screen.pin_card({"name": "x", "map_id": 1574, "map_name": "Bava Nisos"}, Showing())
        self.assertEqual("", card["elsewhere"])

    def test_on_another_map_it_reads_pin_on_that_map_show(self) -> None:
        class Showing:
            id = 1210

        card = screen.pin_card({"name": "x", "map_id": 1574, "map_name": "Bava Nisos"}, Showing())
        self.assertEqual("pin on Bava Nisos · show", card["elsewhere"])


def Where(map_id: int):
    """Standing on a map, the way the position feed says it."""
    from compass.maps.position import Position

    return Position.from_payload(
        {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": map_id,
         "x": 0.0, "y": 0.0, "z": 0.0, "at": NOW.isoformat()},
        arrived_at=NOW.isoformat())


class ThroughTheServerTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.settings = make_settings(self.folder.parent)
        self.state = AppState(self.settings)

    def place(self, code: str, came_from: str = "") -> dict:
        return self.state.set_map_pin({"chat_link": code, "from": came_from})

    def test_a_chip_places_it(self) -> None:
        said = self.place(MANTLE, "Traversing the Titan")
        self.assertTrue(said["ok"])
        self.assertEqual("Mantle's Arrival Waypoint", said["pin"]["name"])
        self.assertEqual("Mantle's Arrival Waypoint", self.state.map_pin()["name"])

    def test_a_second_chip_moves_it_rather_than_adding_one(self) -> None:
        self.place(MANTLE)
        self.place(NODULE)
        self.assertEqual("Hidden Nodule Waypoint", self.state.map_pin()["name"])
        said = json.loads(pinning.path_of(self.settings.storage.state_directory)
                          .read_text(encoding="utf-8"))
        self.assertIsInstance(said["pin"], dict, "one pin, not a list of them")

    def test_clearing_it_leaves_none(self) -> None:
        self.place(MANTLE)
        said = self.state.set_map_pin({"clear": True})
        self.assertTrue(said["ok"])
        self.assertIsNone(said["pin"])
        self.assertIsNone(self.state.map_pin())

    def test_a_code_on_no_map_says_so_and_leaves_the_pin_alone(self) -> None:
        self.place(MANTLE)
        said = self.state.set_map_pin({"chat_link": "[&BZZZZZZZ=]"})
        self.assertFalse(said["ok"])
        self.assertEqual("no waypoint on record carries [&BZZZZZZZ=]", said["problem"])
        self.assertEqual("Mantle's Arrival Waypoint", self.state.map_pin()["name"],
                         "the pin that was there is still there")

    def test_the_pin_is_a_mark_on_the_map_it_is_on(self) -> None:
        self.place(MANTLE, "Traversing the Titan")
        payload = self.state.map_payload({"map": ["1574"]}, now=NOW)
        self.assertEqual({"x": 36051.3, "y": 11654.2, "name": "Mantle's Arrival Waypoint"},
                         payload["map"]["pin"])

    def test_and_is_not_drawn_on_a_map_it_is_not_on(self) -> None:
        self.place(MANTLE)
        payload = self.state.map_payload({"map": ["1210"]}, now=NOW)
        self.assertNotIn("pin", payload["map"])
        self.assertEqual("pin on Bava Nisos · show", payload["pin"]["elsewhere"])

    def test_the_panel_and_the_window_read_the_same_pin(self) -> None:
        """One payload feeds both, so they cannot show two different pins."""
        self.place(MANTLE, "Traversing the Titan")
        window = self.state.map_payload({"map": ["1574"]}, now=NOW)
        panel = self.state.map_payload({}, now=NOW)
        self.assertEqual(panel["pin"], window["pin"])
        self.assertEqual(panel["map"]["pin"], window["map"]["pin"])

    def test_asking_for_a_map_holds_it_while_he_stands_still(self) -> None:
        self.state.position = lambda: Where(1574)         # type: ignore[assignment]
        self.state.map_payload({"map": ["1210"]}, now=NOW)
        # The panel reads again without naming a map: the asking stands, because
        # asking for nothing is having no opinion rather than taking it away.
        self.assertEqual("Crystal Oasis", self.state.map_payload({}, now=NOW)["this_map"]["name"])

    def test_until_his_position_changes_map_and_then_it_wins_back(self) -> None:
        self.state.position = lambda: Where(1574)         # type: ignore[assignment]
        self.state.map_payload({"map": ["1210"]}, now=NOW)
        self.state.position = lambda: Where(1574)         # type: ignore[assignment]
        self.assertEqual("Crystal Oasis", self.state.map_payload({}, now=NOW)["this_map"]["name"])
        self.state.position = lambda: Where(1210)         # type: ignore[assignment]
        said = self.state.map_payload({}, now=NOW)
        self.assertEqual("Crystal Oasis", said["this_map"]["name"])
        self.assertEqual(screen.BECAUSE_POSITION, said["this_map"]["why"])


class ThroughTheRouteItselfTests(unittest.TestCase):
    """Not the method: the route.

    Calling ``AppState.set_map_pin`` directly proved the pin worked and left a
    route that named a thing that did not exist, which only a served window
    found.  So this goes in by the door the page uses.
    """

    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.settings = make_settings(self.folder.parent)
        self.served = self.serve()

    def serve(self):
        import json as _json
        import threading
        import urllib.request
        from compass.server import AppState, make_server

        state = AppState(self.settings)
        server = make_server(self.settings, state, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]

        from tests.compass_support import page_headers

        def post(path: str, body: dict) -> dict:
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}", data=_json.dumps(body).encode("utf-8"),
                headers=page_headers(state, port), method="POST")
            with urllib.request.urlopen(request, timeout=30) as answer:
                return _json.loads(answer.read().decode("utf-8"))

        def get(path: str) -> dict:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as answer:
                return _json.loads(answer.read().decode("utf-8"))

        return post, get

    def test_posting_a_chip_places_the_pin(self) -> None:
        post, get = self.served
        said = post("/api/map/pin", {"chat_link": MANTLE, "from": "Traversing the Titan"})
        self.assertTrue(said["ok"], said)
        self.assertEqual("Mantle's Arrival Waypoint", said["pin"]["name"])
        self.assertEqual("Mantle's Arrival Waypoint", get("/api/map")["pin"]["name"])

    def test_and_posting_a_clear_takes_it_away(self) -> None:
        post, get = self.served
        post("/api/map/pin", {"chat_link": MANTLE})
        self.assertTrue(post("/api/map/pin", {"clear": True})["ok"])
        self.assertEqual("", get("/api/map")["pin"]["name"])

    def test_an_unknown_code_answers_rather_than_dying(self) -> None:
        post, _ = self.served
        said = post("/api/map/pin", {"chat_link": "[&BZZZZZZZ=]"})
        self.assertFalse(said["ok"])
        self.assertIn("no waypoint on record carries", said["problem"])


class TheOnePlaceAChipGoesThroughTests(unittest.TestCase):
    """Every waypoint chip on the Command Center copies through ``copyCode``,
    so that is the one place the pin is placed from: no chip can be forgotten."""

    def setUp(self) -> None:
        self.command = (WEB / "command.js").read_text(encoding="utf-8")
        self.map = (WEB / "map.js").read_text(encoding="utf-8")

    def test_every_chip_copies_through_the_one_function(self) -> None:
        """The waypoint chips are the ones whose tooltip offers the copy.

        Do next, appointments, the checklist and parking - which is the list
        folded under Your list - and every one of them through ``copyCode``.
        """
        lines = self.command.splitlines()
        chips = [at for at, line in enumerate(lines)
                 if "copy this waypoint, then paste it into chat" in line]
        self.assertEqual(4, len(chips))
        for at in chips:
            self.assertIn("copyCode(", "".join(lines[at - 1:at + 1]))

    def test_and_those_four_are_the_four_places_the_board_names(self) -> None:
        where = set()
        for at, line in enumerate(self.command.splitlines()):
            if "copy this waypoint, then paste it into chat" in line:
                before = "\n".join(self.command.splitlines()[:at])
                where.add(before[before.rindex("\n  function ") + 12:].split("(")[0])
        self.assertEqual({"actionRow", "renderAppointments", "renderParking",
                          "renderChecklist"}, where)

    def test_and_every_chip_says_what_it_belongs_to(self) -> None:
        """The pin says where it came from, so the chip has to name the thing,
        not the line it is sitting in: a served window pinned "Bava Nisos,
        Hidden Nodule [&BGEPAAA=]" when the row was called Traversing the
        Titan."""
        lines = self.command.splitlines()
        for at, line in enumerate(lines):
            if "copy this waypoint, then paste it into chat" in line:
                call = "".join(lines[at - 1:at + 1])
                self.assertRegex(call, r"copyCode\([^)]+, e\.target, (a\.what|row\.what|row\.name)\)")

    def test_and_that_function_places_the_pin(self) -> None:
        at = self.command.index("function copyCode")
        body = self.command[at:self.command.index("\n  function ", at + 10)]
        self.assertIn("window.compassMap.place(", body)

    def test_the_panel_writes_it_through_the_one_route(self) -> None:
        self.assertIn('fetch("/api/map/pin"', self.map)
        self.assertIn("JSON.stringify({ clear: true })", self.map)

    def test_the_pins_own_line_clears_it(self) -> None:
        at = self.map.index('var pin = node("p", "mapline pin")')
        body = self.map[at:at + 900]
        self.assertIn('pin.addEventListener("click", clear)', body)

    def test_and_the_engine_draws_it(self) -> None:
        self.assertIn("if (this.data.map.pin) {", self.map)
        self.assertIn('node("div", "mappin"', self.map)

    def test_no_colour_of_its_own(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        at = css.index(".mappin {")
        self.assertIn("var(--map-pin)", css[at:css.index("}", at)])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
