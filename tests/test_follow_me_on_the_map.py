"""(10.3) "follow me": the way back to his own position.

A map he chose by hand in the window's list, or a pin's map he asked to see,
holds the screen until he walks onto a different map - and until he does there
is no way back. So there is one small control, in the words he chose on
16 September, on the window beside "show this map" and on the Command Center
panel under the position line.

It is there only while the map on the screen is not the map he is on, it puts
both places back at once, and then it is gone.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.maps import maps_on_disk
from compass.maps import position as feed
from compass.screens import map as screen
from compass.server import AppState

from tests.compass_support import make_settings
from tests.test_map_places import BAVA, OASIS, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 16, 12, 0, tzinfo=_dt.timezone.utc)

MANTLE = "[&BGEPAAA=]"
AMNOON = "[&BLsKAAA=]"


def a_packet(map_id: int = 1574, **over) -> dict:
    packet = {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": map_id,
              "x": 0.0, "y": 0.0, "z": 0.0, "at": NOW.isoformat()}
    packet.update(over)
    return packet


class TheWordsTests(unittest.TestCase):
    def test_his_own(self) -> None:
        self.assertEqual("follow me", screen.FOLLOW)

    def test_with_nothing_to_go_back_from_there_is_no_control(self) -> None:
        self.assertFalse(screen.follow_card(False)["show"])

    def test_and_with_something_there_is(self) -> None:
        card = screen.follow_card(True)
        self.assertTrue(card["show"])
        self.assertEqual("follow me", card["words"])
        self.assertTrue(card["why"])


class ThroughTheServerTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.settings = make_settings(self.folder.parent)
        self.state = AppState(self.settings)
        self.store = self.settings.storage.state_directory

    def here(self, map_id: int = 1574) -> None:
        feed.keep(self.store, a_packet(map_id), NOW)

    def payload(self, **query) -> dict:
        return self.state.map_payload({k: [str(v)] for k, v in query.items()}, now=NOW)

    # -- when it is there ---------------------------------------------------

    def test_standing_on_the_map_being_shown_there_is_no_control(self) -> None:
        self.here(1574)
        self.assertFalse(self.payload()["follow"]["show"])

    def test_choosing_another_map_by_hand_brings_it(self) -> None:
        self.here(1574)
        said = self.payload(map=1210)
        self.assertEqual("Crystal Oasis", said["this_map"]["name"])
        self.assertTrue(said["follow"]["show"])
        self.assertEqual("follow me", said["follow"]["words"])

    def test_and_so_does_asking_to_see_a_pins_map(self) -> None:
        self.here(1574)
        self.state.set_map_pin({"chat_link": AMNOON, "from": "a parking spot"})
        said = self.payload()
        self.assertFalse(said["follow"]["show"], "the pin alone does not move the screen")
        said = self.payload(map=1210)
        self.assertEqual("Crystal Oasis", said["this_map"]["name"])
        self.assertTrue(said["follow"]["show"])

    def test_with_no_position_received_yet_it_is_not_shown(self) -> None:
        """There is nowhere to go back to."""
        said = self.payload(map=1210)
        self.assertEqual("no position received yet", said["position"]["line"])
        self.assertFalse(said["follow"]["show"])

    def test_nor_when_he_is_on_a_map_this_pc_does_not_know(self) -> None:
        self.here(999999)
        self.assertFalse(self.payload(map=1210)["follow"]["show"])

    # -- what pressing it does ----------------------------------------------

    def test_pressing_it_puts_the_screen_back_on_his_position(self) -> None:
        self.here(1574)
        self.assertEqual("Crystal Oasis", self.payload(map=1210)["this_map"]["name"])
        self.assertTrue(self.state.follow_him()["ok"])
        said = self.payload()
        self.assertEqual("Bava Nisos", said["this_map"]["name"])
        self.assertEqual(screen.BECAUSE_POSITION, said["this_map"]["why"])

    def test_and_then_the_control_is_gone(self) -> None:
        self.here(1574)
        self.payload(map=1210)
        self.state.follow_him()
        self.assertFalse(self.payload()["follow"]["show"])

    def test_both_places_at_once(self) -> None:
        """The panel reads without naming a map and the window names one; after
        following, both are on the map he is on."""
        self.here(1574)
        self.payload(map=1210)
        self.state.follow_him()
        panel = self.payload()
        window = self.payload()
        self.assertEqual("Bava Nisos", panel["this_map"]["name"])
        self.assertEqual(panel["this_map"], window["this_map"])

    def test_it_does_not_touch_the_pin(self) -> None:
        """Following him is about which map is shown, not about his pin."""
        self.here(1210)                                   # standing in Crystal Oasis
        said = self.state.set_map_pin({"chat_link": MANTLE, "from": "Traversing the Titan"})
        self.assertTrue(said["ok"], said)
        self.payload(map=1574)                            # and looking at the pin's map
        self.state.follow_him()
        back = self.payload()
        self.assertEqual("Crystal Oasis", back["this_map"]["name"])
        self.assertEqual("Mantle's Arrival Waypoint", self.state.map_pin()["name"],
                         "the pin is still where he put it")
        self.assertEqual("pin on Bava Nisos · show", back["pin"]["elsewhere"])

    def test_and_he_can_ask_for_a_map_again_afterwards(self) -> None:
        self.here(1574)
        self.payload(map=1210)
        self.state.follow_him()
        self.assertEqual("Crystal Oasis", self.payload(map=1210)["this_map"]["name"],
                         "following him is not a refusal to be moved again")


class ThroughTheRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.settings = make_settings(self.folder.parent)
        feed.keep(self.settings.storage.state_directory, a_packet(1574), NOW)
        self.post, self.get = self.serve()

    def serve(self):
        import threading
        import urllib.request
        from compass.server import make_server

        state = AppState(self.settings)
        server = make_server(self.settings, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]

        from tests.compass_support import page_headers

        def post(path: str, body: dict) -> dict:
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode("utf-8"),
                headers=page_headers(state, port), method="POST")
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.loads(answer.read().decode("utf-8"))

        def get(path: str) -> dict:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as answer:
                return json.loads(answer.read().decode("utf-8"))

        return post, get

    def test_the_whole_way_round(self) -> None:
        """In by the door the pages use, because a route that names a thing
        which does not exist passes every test that calls the method."""
        self.assertFalse(self.get("/api/map")["follow"]["show"])
        away = self.get("/api/map?map=1210")
        self.assertEqual("Crystal Oasis", away["this_map"]["name"])
        self.assertTrue(away["follow"]["show"])
        self.assertTrue(self.post("/api/map/follow", {})["ok"])
        back = self.get("/api/map")
        self.assertEqual("Bava Nisos", back["this_map"]["name"])
        self.assertFalse(back["follow"]["show"])


class TheTwoControlsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.panel = (WEB / "map.js").read_text(encoding="utf-8")
        self.window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.html = (WEB / "map.html").read_text(encoding="utf-8")

    def test_the_panel_puts_it_under_the_position_line(self) -> None:
        at = self.panel.index("function lines(d)")
        body = self.panel[at:self.panel.index("\n  function ", at + 10)]
        self.assertLess(body.index("d.position.source"), body.index("d.follow"))
        self.assertIn("d.follow.show", body)

    def test_and_shows_it_only_when_the_payload_says_so(self) -> None:
        self.assertIn("if (d.follow && d.follow.show)", self.panel)

    def test_and_uses_the_words_from_the_payload_not_its_own(self) -> None:
        self.assertIn("d.follow.words", self.panel)
        for name, said in (("map.js", self.panel), ("mapwindow.js", self.window)):
            self.assertNotIn('"follow me"', said,
                             f"{name} types the words instead of reading them")

    def test_the_window_puts_it_beside_show_this_map(self) -> None:
        at = self.html.index('class="showmap"')
        body = self.html[at:self.html.index("</span>", at)]
        self.assertIn('id="map-follow"', body)
        self.assertIn("hidden", body, "it starts out absent")

    def test_and_hides_it_again_when_there_is_nothing_to_go_back_from(self) -> None:
        self.assertIn("back.hidden = !(d.follow && d.follow.show)", self.window)

    def test_both_go_through_the_one_route(self) -> None:
        self.assertIn('fetch("/api/map/follow"', self.panel)
        self.assertIn('fetch("/api/map/follow"', self.window)

    def test_and_the_window_forgets_the_map_it_was_asking_for(self) -> None:
        """Otherwise its next read a second later asks for it all over again."""
        at = self.window.index("followButton.addEventListener")
        body = self.window[at:at + 500]
        self.assertIn("chosen = null", body)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
