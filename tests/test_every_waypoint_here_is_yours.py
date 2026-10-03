"""Block 44, section 3: "every waypoint here is yours" - a new row in the Command Center's map box, one click.

A map he marks counts every one of its waypoints as his: the way to anything on it may begin with a teleport to any
of them.  The mark is kept in his own list (his pins, kind "waypoints", one a map) and is never a time: the
Appointments box passes over it.  The window posts it (/api/command/waypoints); the map payload says the row's words
and whether the map shown is marked.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass import tasks
from compass.command import WAYPOINTS_KIND, Mine
from compass.maps import maps_on_disk
from compass.maps import position as feed
from compass.screens import map as screen
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_map_places import BAVA, OASIS, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 10, 2, 21, 0, tzinfo=_dt.timezone.utc)


class TheMarkInHisListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))

    def test_marked_once_a_map_and_taken_away(self) -> None:
        self.assertEqual(set(), self.mine.unlocked_maps())
        self.assertTrue(self.mine.mark_unlocked(1550, "Lowland Shore", True))
        self.assertFalse(self.mine.mark_unlocked(1550, "Lowland Shore", True), "marked already: nothing changes")
        self.assertEqual({1550}, self.mine.unlocked_maps())
        pin = self.mine.pins[0]
        self.assertEqual(("every waypoint here is yours: Lowland Shore", WAYPOINTS_KIND, "map:1550"),
                         (pin.what, pin.kind, pin.key))
        again = Mine.load(Path(self.mine.path).parent.parent)
        self.assertEqual({1550}, again.unlocked_maps(), "kept in his own file")
        self.assertTrue(self.mine.mark_unlocked(1550, "Lowland Shore", False))
        self.assertEqual((set(), []), (self.mine.unlocked_maps(), self.mine.pins))

    def test_the_appointments_box_passes_over_it(self) -> None:
        from compass.projects import ProjectStore
        from compass.screens import command

        from tests.test_the_appointments_hold_everything import MATCH, NOW as BOX_NOW, a_reference, an_account, \
            counted, the_items

        reference = a_reference()
        self.mine.pin("Convergence", kind="event", key="Convergence")
        self.mine.pin(tasks.WEEKLY_RESET.name, kind=tasks.KIND, key=tasks.WEEKLY_RESET.key)

        def box() -> list[str]:
            made = command.appointments(ProjectStore([]), {}, self.mine, {}, BOX_NOW, account=an_account(match=MATCH),
                                        judged=counted(), reference_dir=reference, names=the_items())
            return [r["what"] for r in command.rows_in_order(made)]

        before = box()
        self.mine.mark_unlocked(1550, "Lowland Shore", True)
        self.assertEqual(before, box())
        self.assertNotIn("every waypoint here is yours: Lowland Shore", box())


class TheRowOnTheMapBoxTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.settings = make_settings(self.folder.parent)
        self.state = AppState(self.settings)
        feed.keep(self.settings.storage.state_directory,
                  {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574, "x": 0.0, "y": 0.0,
                   "z": 0.0, "at": NOW.isoformat()}, NOW)

    def payload(self) -> dict:
        return self.state.map_payload({}, now=NOW)

    def post(self, body: dict) -> dict:
        return self.state.command_post("/api/command/waypoints", body)

    def test_the_row_for_the_map_shown_and_one_click(self) -> None:
        row = self.payload()["unlocked"]
        self.assertEqual({"map_id": 1574, "words": "every waypoint here is yours", "why": screen.EVERY_WAYPOINT_WHY,
                          "on": False}, row)
        self.assertEqual({"ok": True, "map_id": 1574, "on": True}, self.post({"map_id": 1574, "on": True}))
        self.assertTrue(self.payload()["unlocked"]["on"])
        self.assertEqual({1574}, self.state.mine().unlocked_maps())
        self.assertEqual({"ok": True, "map_id": 1574, "on": False}, self.post({"map_id": "1574", "on": False}))
        self.assertFalse(self.payload()["unlocked"]["on"])

    def test_a_map_the_game_does_not_have_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "there is no map 99999 in the game's map data"):
            self.post({"map_id": 99999})
        with self.assertRaisesRegex(ValueError, "which map"):
            self.post({"map_id": "Lowland Shore"})

    def test_the_panel_draws_the_row_and_posts_the_click(self) -> None:
        js = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertIn("d.unlocked.words", js)
        self.assertIn('"/api/command/waypoints"', js)
        self.assertIn("map_id: d.unlocked.map_id, on: box.checked", js)


if __name__ == "__main__":
    unittest.main()
