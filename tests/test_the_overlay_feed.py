"""The in-game overlay's feed (overlay 1, section 1; THE list item 186).

The Compass overlay (compass_overlay.dll, a Nexus add-on of its own repository) asks the Compass
window once a second on 127.0.0.1 and draws only what it answers.  Here: the port note the window
writes at its start and removes at its exit; ``GET /api/overlay``'s shape on a scratch world - the
run line of the Diminishing returns tab, the appointment with a target on his map and on another
map, the kill line from a made karma file, the drop judged keep and judged sell; its words exactly
the approved picture's (prompts/mockups/overlay-picture/overlay-picture.html); and its time on a
warmed window, under 50 ms.
"""

from __future__ import annotations

import base64
import collections
import contextlib
import datetime as _dt
import json
import logging
import os
import statistics
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from compass import overlay
from compass.account import AccountState
from compass.graph.loaders import Price
from compass.graph.model import Item
from compass.maps import places
from compass.maps.places import maps_on_disk
from compass.sources.estreya import load_events

from tests.compass_support import make_settings, temp_root
from tests.test_the_study_rules import SANDSWEPT, AWorld

UTC = _dt.timezone.utc

#: The two maps of the needle's numbers, as the overlay picture's build report read them from his map data.
METRICA = {"id": 35, "name": "Metrica Province", "default_floor": 1,
           "continent_rect": [[24064, 20064], [27008, 23040]], "map_rect": [[-35328, -35712], [35328, 35712]],
           "points_of_interest": {"71": {"name": "Muridian Waypoint", "type": "waypoint", "floor": 1,
                                         "coord": [25500.0, 21500.0], "id": 71, "chat_link": "[&BEcAAAA=]"}},
           "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}
HEARTHS_GLOW = {"id": 1558, "name": "Hearth's Glow", "default_floor": 1,
                "continent_rect": [[33432.0, 20007.0], [35096.0, 21415.0]],
                "map_rect": [[-18432.0, -15360.0], [21504.0, 18432.0]],
                "points_of_interest": {"3781": {"name": "Homestead Waypoint", "type": "waypoint", "floor": 1,
                                                "coord": [34392.8, 20856.2], "id": 3781, "chat_link": "[&BMUOAAA=]"}},
                "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}
#: Amnytas, where the Defense of Amnytas is (made numbers; the waypoint link is the one his Command Center names).
AMNYTAS = {"id": 1517, "name": "Amnytas", "default_floor": 1,
           "continent_rect": [[40000.0, 30000.0], [41000.0, 31000.0]],
           "map_rect": [[-12288.0, -12288.0], [12288.0, 12288.0]],
           "points_of_interest": {"3860": {"name": "Amnytas Waypoint", "type": "waypoint", "floor": 1,
                                           "coord": [40500.0, 30500.0], "id": 3860, "chat_link": "[&BDQOAAA=]"}},
           "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}

#: Lowland Shore, the map of Harvest Den Waypoint where his pinned Convergence starts (the schedule: "Mount
#: Balrior"); made numbers.
LOWLAND_SHORE = {"id": 1550, "name": "Lowland Shore", "default_floor": 1,
                 "continent_rect": [[36000.0, 20000.0], [37000.0, 21000.0]],
                 "map_rect": [[-12288.0, -12288.0], [12288.0, 12288.0]],
                 "points_of_interest": {"4014": {"name": "Harvest Den Waypoint", "type": "waypoint", "floor": 1,
                                                 "coord": [36500.0, 20500.0], "id": 4014, "chat_link": "[&BK4OAAA=]"}},
                 "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}

#: Mount Maelstrom, as the game's map data spells it (the schedule: "Mount Malestrom"); made numbers.
MAELSTROM = {"id": 39, "name": "Mount Maelstrom", "default_floor": 1,
             "continent_rect": [[17000.0, 25000.0], [20000.0, 28000.0]],
             "map_rect": [[-30720.0, -30720.0], [30720.0, 30720.0]],
             "points_of_interest": {"717": {"name": "Ruined Cathedral of Blood Waypoint", "type": "waypoint",
                                            "floor": 1, "coord": [18500.0, 26500.0], "id": 717,
                                            "chat_link": "[&BM0CAAA=]"}},
             "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}

#: The needle's numbers (the overlay picture's build/numbers.json and report section 4): Octavio Mesa on
#: Hearth's Glow at 11:24:50 on 30 September, facing the pair below; Homestead Waypoint 134.8 m away,
#: 324.6 degrees on the map from 321.1 degrees of facing: 3.5 degrees to his right.
HERE = {"character": "Octavio Mesa", "map_id": 1558, "x": 195.60595703125, "z": -159.38975524902344,
        "facing": [-0.6275081634521484, 0.7786099910736084]}

#: The moment of the picture's numbers: 30 September 14:42:13 his clock (18:42:13 UTC).
MOMENT = _dt.datetime(2026, 9, 30, 18, 42, 13, tzinfo=UTC)


def a_schedule(root: Path) -> Path:
    """Eight entries in the schedule's shape: the Fire Elemental of the picture; a day-night clock that turns
    before it (never an appointment); a festival that would start before it (left out: no dates); a boss
    at Homestead Waypoint an hour later (a target on Hearth's Glow); the Defense of Amnytas at 16:00 his
    clock, the meta a plan of his needs; the Megadestroyer on the schedule's "Mount Malestrom"; a boss
    with no waypoint (overlay 1b); and the Convergence he pinned, at 17:00 his clock every 3 hours, on the
    schedule's "Mount Balrior" from Harvest Den Waypoint on Lowland Shore (block 38)."""
    document = {"version": "3.3.0", "eventCategories": [
        {"key": "dayNightCycle", "name": "Day-Night Cycle", "events": [
            {"key": "dusk", "name": "Dusk", "offset": "00:40", "repeat": "02:00", "duration": 5,
             "waypoint": "[&BEcAAAA=]", "location": "Tyria"}]},
        {"key": "halloween", "name": "Halloween", "events": [
            {"key": "mad", "name": "Mad King Says", "offset": "00:41", "repeat": "02:00", "duration": 10,
             "waypoint": "[&BEcAAAA=]", "location": "Lion's Arch"}]},
        {"key": "worldBosses", "name": "World Bosses", "events": [
            {"key": "fire", "name": "Fire Elemental", "offset": "00:45", "repeat": "02:00", "duration": 15,
             "waypoint": "[&BEcAAAA=]", "location": "Metrica Province"},
            {"key": "home", "name": "Homestead Boss", "offset": "01:45", "repeat": "02:00", "duration": 15,
             "waypoint": "[&BMUOAAA=]", "location": "Hearth's Glow"}]},
        # The meta his Obsidian Light Pants plan needs (overlay 1b): the schedule's name has no "The".
        {"key": "soto", "name": "Secrets of the Obscure", "events": [
            {"key": "amnytas", "name": "Defense of Amnytas", "offset": "00:00", "repeat": "02:00", "duration": 25,
             "waypoint": "[&BDQOAAA=]", "location": "Amnytas"}]},
        # The schedule's own spelling of a map, and a boss with no waypoint (overlay 1b, section 4).
        {"key": "more", "name": "Hard World Bosses", "events": [
            {"key": "mega", "name": "Megadestroyer", "offset": "00:30", "repeat": "03:00", "duration": 15,
             "waypoint": "[&BM0CAAA=]", "location": "Mount Malestrom"},
            {"key": "nowhere", "name": "Nowhere Boss", "offset": "02:50", "repeat": "03:00", "duration": 15,
             "waypoint": "", "location": "Somewhere In The Schedule's Words"}]},
        # His pin (block 38): the schedule names the place "Mount Balrior", the waypoint's map is Lowland Shore.
        {"key": "convergences", "name": "Convergences", "events": [
            {"key": "convergence", "name": "Convergence", "offset": "00:00", "repeat": "03:00", "duration": 20,
             "waypoint": "[&BK4OAAA=]", "location": "Mount Balrior"}]}]}
    path = root / "reference" / "estreya" / "events.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def the_maps(root: Path) -> None:
    path = root / "reference" / "api-continents" / "continents.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"_compass": {"endpoint": "continents"}},
            {"id": 1, "compass_kind": "continent", "name": "Tyria", "continent_dims": [81920, 114688],
             "min_zoom": 0, "max_zoom": 8},
            {"id": 1, "compass_kind": "floor", "continent_id": 1,
             "regions": {"1": {"name": "Kryta", "maps": {"35": METRICA}},
                         "2": {"name": "Janthir", "maps": {"1558": HEARTHS_GLOW}},
                         "3": {"name": "Skywatch Archipelago", "maps": {"1517": AMNYTAS}},
                         "4": {"name": "Maguuma Wastes", "maps": {"39": MAELSTROM}},
                         "5": {"name": "Janthir", "maps": {"1550": LOWLAND_SHORE}}}}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    maps_on_disk.cache_clear()
    places._WAYPOINTS.clear()


#: The two drops of the picture: the Mini Blue Guardian he had not unlocked, and a Glob of Ectoplasm
#: buyers paid 17s 19c for.
MINI = Item(id=77403, name="Mini Blue Guardian", type="MiniPet", rarity="Exotic", level=0, vendor_value=0,
            flags=frozenset({"AccountBound", "NoSell"}), icon="https://render.guildwars2.com/file/mini/1.png")
GLOB = Item(id=19721, name="Glob of Ectoplasm", type="CraftingMaterial", rarity="Exotic", level=0,
            vendor_value=256, flags=frozenset(), icon="https://render.guildwars2.com/file/glob/2.png")
USED = Item(id=28780, name="Made From This", type="Container", rarity="Fine", level=0, vendor_value=0,
            flags=frozenset(), icon="")
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def the_unlock_lists(root: Path) -> None:
    """The reference's items (the mini's own row) and the minis list that names its item."""
    items = root / "reference" / "api-items" / "items.jsonl"
    items.parent.mkdir(parents=True, exist_ok=True)
    with items.open("a", encoding="utf-8") as out:
        out.write(json.dumps({"id": 77403, "name": "Mini Blue Guardian", "type": "MiniPet", "rarity": "Exotic",
                              "flags": ["AccountBound", "NoSell"], "icon": MINI.icon, "details": {"minipet_id": 385}})
                  + "\n")
        out.write(json.dumps({"id": 19721, "name": "Glob of Ectoplasm", "type": "CraftingMaterial",
                              "rarity": "Exotic", "flags": [], "icon": GLOB.icon}) + "\n")
    minis = root / "reference" / "api-minis" / "minis.jsonl"
    minis.parent.mkdir(parents=True, exist_ok=True)
    minis.write_text(json.dumps({"id": 385, "name": "Mini Blue Guardian", "item_id": 77403}) + "\n", encoding="utf-8")


class AGraph:
    """What the feed reads of the window's graph: the items, the recorder's prices, his account and the
    trading post's rule."""

    def __init__(self, account: AccountState) -> None:
        self.reference = SimpleNamespace(items={i.id: i for i in (MINI, GLOB, USED)})
        self.market = SimpleNamespace(prices={19721: Price(19721, 1719, 10, 1816, 5, MOMENT.isoformat())})
        self.account = account

    def tradable(self, item: Item) -> tuple[bool, str]:
        return (not item.bound and item.id in self.market.prices), ""


class AWindow:
    """What the feed reads of the window (compass.server.AppState): its settings and log, the schedule, the
    Diminishing returns study under the tab's own lock, the plans (none built), his pins, the drops heard,
    and its newest reading of the game."""

    def __init__(self, root: Path, *, study=None, account: AccountState | None = None) -> None:
        self.settings = make_settings(root)
        self.log = logging.getLogger("test-overlay")
        self._study = study
        self._returns_lock = threading.Lock()
        self.graph = AGraph(account or AccountState(unlocks={"minis": set()}))
        self._heard_cond = threading.Condition()
        self._heard: dict[str, str | None] = {}
        self._heard_whole: collections.deque[str] = collections.deque()
        self._last_own = None
        self._built = None
        self.warming_now = ""
        self.pins: tuple = ()

    def warming(self) -> str:
        """The part of the warm-up the window is on, or "" (compass.server.AppState.warming)."""
        return self.warming_now

    def events(self):
        return load_events(self.settings.reference.directory)

    def returns_study(self):
        return self._study

    def _returns(self, build, now=None):
        if self._study is None:
            return None, None                      # a world with no records of kills
        with self._returns_lock:
            self._study.refresh()
            return build(self._study, now)

    def plans_ready(self):
        return self._built

    def plans_need(self, *needs: tuple[str, SimpleNamespace]) -> None:
        """His plans, worked out: one project per need, each with its one plan line (overlay 1b)."""
        store = SimpleNamespace(active=[SimpleNamespace(name=project) for project, _ in needs])
        self._built = {"store": store, "plans": {project: SimpleNamespace(lines=[line]) for project, line in needs},
                       "reservations": None, "overlaps": []}

    def mine(self):
        return SimpleNamespace(pins=self.pins)

    def playing(self, reading: dict, at: _dt.datetime) -> None:
        """The game's block, as the position sender reads it each second."""
        self._last_own = (dict(reading), at)

    def hear(self, key: str, line: dict) -> None:
        """A drop judged by the window (heard_at_once registers its words first)."""
        with self._heard_cond:
            self._heard[key] = json.dumps(line)
            self._heard_whole.append(key)


def a_meta_row(step: str, meta: str, waypoint: str) -> SimpleNamespace:
    """A plan line that waits for a meta's daily chest, as the plan writes it (projects/plan.py
    _the_chest_and_its_meta): the wiki's meta name, its next start and waypoint, the chest not taken yet."""
    return SimpleNamespace(state="WAITING", heading=False, kind="earn", step=step, how="", meta=meta,
                           meta_at="2026-09-30T20:00:00+00:00", meta_waypoint=waypoint, meta_no_timer=False,
                           chest_taken=False)


def a_named_row(step: str, how: str) -> SimpleNamespace:
    """A ready plan line whose words name a schedule entry (the Command Center's named_in join)."""
    return SimpleNamespace(state="READY", heading=False, kind="earn", step=step, how=how, meta="", meta_at="",
                           meta_waypoint="", meta_no_timer=False, chest_taken=False)


def a_run_of_175_kills() -> AWorld:
    """El Chavo's run on Sandswept Isles: 175 kills 10 s apart, a Karmic Retribution 2 s before 140 of the
    first 150 and 19 of the last 25 - the picture's run: "Last 25 kills: 19 {KR}, 76% of full" and
    "175 kills · 159 {KR}"."""
    world = AWorld()
    start = MOMENT.timestamp() - 3 * 3600
    world.be("El Chavo Del Ochö", SANDSWEPT, start - 60, start + 175 * 10 + 60)
    for n in range(175):
        t = start + 10 * n
        world.kill("El Chavo Del Ochö", t, species=5175, name="Crab")
        skipped = (n % 15 == 0) if n < 150 else ((n - 150) % 4 == 0 and n - 150 < 24)     # 10, then 6
        if not skipped:
            world.drop("El Chavo Del Ochö", t - 2)
    return world


@contextlib.contextmanager
def the_environment(**said: str | None):
    """Variables set (or, with None, taken away) for the length of a test, then put back as they were."""
    before = {name: os.environ.get(name) for name in said}
    try:
        for name, value in said.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


class ThePortNote(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)

    def test_the_same_note_is_written_in_the_add_ons_own_folder_and_goes_with_the_window(self) -> None:
        """His 95 (overlay 1b, section 3): the add-on reads only its own folder, never Compass's settings."""
        folder = self.root / "Documents" / "Guild Wars 2" / "addons" / "compass-overlay"
        (self.root / "Documents" / "Guild Wars 2").mkdir(parents=True)     # the game's own folder (block 38)
        with the_environment(COMPASS_OVERLAY_DIR=str(folder), COMPASS_PATHS_ONLY_UNDER=str(self.root)):
            self.assertEqual((folder / "compass-window.json", ""), overlay.addon_note_path())
            said = overlay.write_note(self.settings, 53394, pid=4242, machine="chino-desktop")
            self.assertTrue(folder.is_dir(), "the folder made when it is missing")
            self.assertEqual(said, json.loads((folder / "compass-window.json").read_text(encoding="utf-8")))
            self.assertEqual(said, json.loads(overlay.note_path(self.settings).read_text(encoding="utf-8")))
            self.assertEqual(["machine", "pid", "port", "started_at"], sorted(said), "the note's shape unchanged")
            self.assertFalse(overlay.remove_note(self.settings, pid=1111), "another window's notes stay")
            self.assertTrue((folder / "compass-window.json").is_file())
            self.assertTrue(overlay.remove_note(self.settings, pid=4242))
            self.assertFalse((folder / "compass-window.json").exists(), "removed at the exit with the other")
            self.assertFalse(overlay.note_path(self.settings).exists())

    def test_where_the_game_is_not_installed_no_note_is_written_and_the_log_says_so_once(self) -> None:
        """Block 38, section 6 (his 108): DEDICATED-PC has no Documents\\Guild Wars 2 folder, and Compass never
        makes one; where the game made it, the compass-overlay folder inside it is still made."""
        documents = self.root / "Documents"
        folder = documents / "Guild Wars 2" / "addons" / "compass-overlay"
        none = "no Guild Wars 2 folder under Documents here: the overlay's note is not written"
        with the_environment(COMPASS_OVERLAY_DIR=str(folder), COMPASS_PATHS_ONLY_UNDER=str(self.root)):
            self.assertEqual((None, none), overlay.addon_note_path())
            with self.assertLogs("gw2api.window", level="INFO") as said:
                written = overlay.write_note(self.settings, 53394, pid=4242)
            self.assertEqual([none], [r.getMessage() for r in said.records], "one line, the block's own")
            self.assertFalse((documents / "Guild Wars 2").exists(), "no folder of the game's is ever made")
            self.assertEqual(written, json.loads(overlay.note_path(self.settings).read_text(encoding="utf-8")),
                             "the state note is still written")
            self.assertTrue(overlay.remove_note(self.settings, pid=4242))
            (documents / "Guild Wars 2").mkdir(parents=True)                 # the game installed: its folder is there
            self.assertEqual((folder / "compass-window.json", ""), overlay.addon_note_path())
            overlay.write_note(self.settings, 53394, pid=4242)
            self.assertTrue((folder / "compass-window.json").is_file(), "addons\\compass-overlay made inside it")
            self.assertTrue(overlay.remove_note(self.settings, pid=4242))
            self.assertFalse((folder / "compass-window.json").exists())

    def test_while_the_tests_run_his_documents_are_never_written_and_the_log_says_so_once(self) -> None:
        with the_environment(COMPASS_OVERLAY_DIR=None, COMPASS_PATHS_ONLY_UNDER=str(self.root)):
            self.assertEqual((None, "no folder of his is written while the tests run"), overlay.addon_note_path())
            with self.assertLogs("gw2api.window", level="INFO") as said:
                overlay.write_note(self.settings, 53394)
            self.assertEqual(["the overlay's port note is not written in the add-on's folder: no folder of his is "
                              "written while the tests run"], [r.getMessage() for r in said.records])
            self.assertTrue(overlay.note_path(self.settings).is_file(), "the state note is still written")
        with the_environment(COMPASS_OVERLAY_DIR=str(self.root.parent / "elsewhere"),
                             COMPASS_PATHS_ONLY_UNDER=str(self.root)):
            self.assertIsNone(overlay.addon_note_path()[0], "a folder outside the guard's is refused")

    def test_a_folder_that_cannot_be_written_is_one_line_in_the_log_and_the_window_goes_on(self) -> None:
        (self.root / "a-file").write_text("not a folder", encoding="utf-8")
        with the_environment(COMPASS_OVERLAY_DIR=str(self.root / "a-file" / "compass-overlay"),
                             COMPASS_PATHS_ONLY_UNDER=str(self.root)):
            with self.assertLogs("gw2api.window", level="INFO") as said:
                written = overlay.write_note(self.settings, 53394)
            self.assertEqual(1, len(said.records))
            self.assertIn("could not be written in the add-on's folder", said.records[0].getMessage())
            self.assertEqual(written, json.loads(overlay.note_path(self.settings).read_text(encoding="utf-8")))

    def test_it_is_written_beside_the_windows_other_files_and_says_the_port(self) -> None:
        said = overlay.write_note(self.settings, 53394, machine="chino-desktop")
        path = overlay.note_path(self.settings)
        self.assertEqual(self.root / "state" / "window" / "window.json", path)
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(said, on_disk)
        self.assertEqual(["machine", "pid", "port", "started_at"], sorted(on_disk))
        self.assertEqual(53394, on_disk["port"])
        self.assertEqual("CHINO-DESKTOP", on_disk["machine"])
        self.assertTrue(_dt.datetime.fromisoformat(on_disk["started_at"]).tzinfo)

    def test_it_is_removed_at_the_exit_only_when_it_is_this_windows_own(self) -> None:
        overlay.write_note(self.settings, 53394, pid=4242)
        self.assertFalse(overlay.remove_note(self.settings, pid=1111), "another window's note stays")
        self.assertTrue(overlay.note_path(self.settings).is_file())
        self.assertTrue(overlay.remove_note(self.settings, pid=4242))
        self.assertFalse(overlay.note_path(self.settings).exists())
        self.assertFalse(overlay.remove_note(self.settings, pid=4242), "nothing left to remove")

    def test_the_window_writes_it_while_it_serves_and_takes_it_away_when_it_closes(self) -> None:
        from compass.window import run_window

        seen = {}

        def opened(port: int) -> None:
            seen["port"] = port
            seen["note"] = json.loads(overlay.note_path(self.settings).read_text(encoding="utf-8"))

        import dataclasses

        settings = make_settings(self.root)
        settings = dataclasses.replace(settings, window=dataclasses.replace(
            settings.window, browser=str(self.root / "no-browser.exe")))
        error = run_window(settings, on_port=opened)
        self.assertIn("does not exist", error or "")
        self.assertEqual(seen["port"], seen["note"]["port"])
        self.assertFalse(overlay.note_path(settings).exists(), "removed when the window closed")


class TheFeed(unittest.TestCase):
    def setUp(self) -> None:
        # The made schedule alone: Compass's own additions (block 40, section 4) are read beside every schedule, and
        # their Third Preparations on Dragon's End (18:53 UTC) would come before this world's Homestead Boss.
        from unittest import mock

        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)

    def a_feed(self, window: AWindow) -> overlay.Feed:
        return overlay.Feed(window, clock=lambda: MOMENT, fetch=None)

    def test_the_appointment_on_another_map_names_its_map_and_waypoint(self) -> None:
        window = AWindow(self.root)
        window.playing(HERE, MOMENT)
        said = self.a_feed(window).keep()
        self.assertEqual("Octavio Mesa", said["character"])
        self.assertEqual(1558, said["map_id"])
        appointment = said["appointment"]
        self.assertEqual({"name": "Fire Elemental", "map": "Metrica Province", "when": "next at 14:45, every 2 hours",
                          "starts_at": "2026-09-30T18:45:00+00:00", "seconds_to_start": 167.0,
                          "waypoint": "Muridian Waypoint", "link": "[&BEcAAAA=]", "waypoint_map": "Metrica Province",
                          "map_id": 35, "same_map": False, "target": None,
                          "project_words": "Plans being read; what they need at a set time is filled in after that."},
                         appointment, "never the day-night clock, never a festival Compass has no dates for")

    def test_the_appointment_on_his_map_carries_its_place_in_the_games_metres(self) -> None:
        window = AWindow(self.root)
        later = MOMENT + _dt.timedelta(minutes=10)            # Fire Elemental has started: the next is at 15:45
        window.playing(HERE, later)
        feed = overlay.Feed(window, clock=lambda: later, fetch=None)
        appointment = feed.keep()["appointment"]
        self.assertEqual(("Homestead Boss", "Homestead Waypoint", True), (appointment["name"], appointment["waypoint"],
                                                                         appointment["same_map"]))
        target = appointment["target"]
        self.assertEqual({"x_m": 117.531, "z_m": -49.499, "map_id": 1558}, target)
        # The needle's sum from these metres, as the add-on works it out: the report's numbers to the tenth.
        import math

        dx, dz = target["x_m"] - HERE["x"], target["z_m"] - HERE["z"]
        bearing = math.degrees(math.atan2(dx, dz)) % 360
        facing = math.degrees(math.atan2(*HERE["facing"])) % 360
        self.assertEqual((134.8, 324.6, 321.1, 3.5),
                         (round(math.hypot(dx, dz), 1), round(bearing, 1), round(facing, 1),
                          round((bearing - facing + 540) % 360 - 180, 1)))

    def test_next_is_what_a_plan_of_his_needs_named_and_worded_as_the_command_center_does(self) -> None:
        """His 95 (overlay 1b, section 1): ten appointments start at 16:00 and the one his Obsidian Light Pants
        plan needs is the tenth; the schedule says "Defense of Amnytas", his plan "The Defense of Amnytas"."""
        from compass.screens import command as command_screen

        window = AWindow(self.root)
        window.plans_need(("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas",
                                                              "[&BDQOAAA=]")))
        window.playing(HERE, MOMENT)
        appointment = self.a_feed(window).keep()["appointment"]
        self.assertEqual({"name": "The Defense of Amnytas", "map": "Amnytas", "when": "next at 16:00, every 2 hours",
                          "starts_at": "2026-09-30T20:00:00+00:00", "seconds_to_start": 4667.0,
                          "waypoint": "Amnytas Waypoint", "link": "[&BDQOAAA=]", "waypoint_map": "Amnytas",
                          "map_id": 1517, "same_map": False, "target": None,
                          "project_words": "Obsidian Light Pants needs Pouch of Stardust"},
                         appointment, "before the Fire Elemental at 14:45: what his plan needs comes first")
        built = window.plans_ready()
        box = command_screen.appointments(built["store"], built["plans"], window.mine(), events=window.events(),
                                          now=MOMENT)
        first = box["needed"][0]
        self.assertEqual((first["what"], first["waypoint"], first["why"]),
                         (appointment["name"], appointment["link"], appointment["project_words"]),
                         "the Command Center's own row: its name, its link, its sentence")

    def test_the_needle_follows_the_appointment_his_plan_needs(self) -> None:
        window = AWindow(self.root)
        window.plans_need(("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas",
                                                              "[&BDQOAAA=]")))
        window.playing({**HERE, "map_id": 1517}, MOMENT)
        appointment = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("The Defense of Amnytas", True, 1517),
                         (appointment["name"], appointment["same_map"], appointment["target"]["map_id"]))

    def test_a_plan_line_that_names_a_schedule_entry_is_an_appointment_too(self) -> None:
        window = AWindow(self.root)
        window.plans_need(("Homestead", a_named_row("Gift of Homes", "the chest of the Homestead Boss, every day")))
        appointment = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("Homestead Boss", "next at 15:45, every 2 hours", "[&BMUOAAA=]",
                          "Homestead needs Gift of Homes"),
                         (appointment["name"], appointment["when"], appointment["link"], appointment["project_words"]))

    def test_when_no_plan_needs_a_timed_event_next_is_the_schedules_first_to_start(self) -> None:
        window = AWindow(self.root)
        window.plans_need(("Nothing Timed", a_named_row("Gift of Nothing", "buy it from the vendor")))
        appointment = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("Fire Elemental", "next at 14:45, every 2 hours",
                          "None of your plans needs a timed meta today."),
                         (appointment["name"], appointment["when"], appointment["project_words"]))

    #: His one pin, as the Command Center's box reads it: "Convergence · next at 17:00, every 3 hours".
    CONVERGENCE = SimpleNamespace(id="pin-convergence", what="Convergence", kind="event", key="event:convergence")

    def test_while_the_event_his_plan_needs_runs_next_stays_on_it_until_it_ends(self) -> None:
        """Block 38, section 4 (his 104): at 16:10 the box said "The Defense of Amnytas · on now" while the
        overlay already said "in 110 min · next at 18:00".  Now the same event, seconds_to_start 0 - the add-on
        draws "now" - until its 25 minutes are over, then its next run."""
        from compass.screens import command as command_screen

        window = AWindow(self.root)
        window.plans_need(("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas",
                                                              "[&BDQOAAA=]")))
        at = _dt.datetime(2026, 9, 30, 20, 10, tzinfo=UTC)                  # 16:10 his clock
        feed = overlay.Feed(window, clock=lambda: at, fetch=None)
        appointment = feed.keep()["appointment"]
        # While it runs, only how often it comes round (block 39, section 3; his 126): "... · now · every 2 hours".
        self.assertEqual(("The Defense of Amnytas", "2026-09-30T20:00:00+00:00", 0.0, "every 2 hours",
                          "Obsidian Light Pants needs Pouch of Stardust"),
                         (appointment["name"], appointment["starts_at"], appointment["seconds_to_start"],
                          appointment["when"], appointment["project_words"]))
        self.assertEqual(0.0, feed.answer(at + _dt.timedelta(minutes=14))["appointment"]["seconds_to_start"],
                         "never below 0 while it runs")
        built = window.plans_ready()
        box = command_screen.appointments(built["store"], built["plans"], window.mine(), events=window.events(),
                                          now=at)
        self.assertEqual(("The Defense of Amnytas", "on now"), (box["needed"][0]["what"], box["needed"][0]["when"]))
        last = overlay.Feed(window, clock=lambda: at + _dt.timedelta(minutes=14, seconds=59), fetch=None).keep()
        self.assertEqual(("2026-09-30T20:00:00+00:00", 0.0),
                         (last["appointment"]["starts_at"], last["appointment"]["seconds_to_start"]))
        over = at + _dt.timedelta(minutes=15)                               # 16:25: its 25 minutes are over
        after = overlay.Feed(window, clock=lambda: over, fetch=None).keep()["appointment"]
        self.assertEqual(("The Defense of Amnytas", "2026-09-30T22:00:00+00:00", 5700.0, "next at 18:00, every 2 hours"),
                         (after["name"], after["starts_at"], after["seconds_to_start"], after["when"]))

    def test_while_the_run_is_on_the_feed_says_only_how_often_it_comes_round(self) -> None:
        """Block 39, section 3 (his 126; the block-38 check's T30): at 16:10 the add-on's line read "The Defense of
        Amnytas · Amnytas · now · next at 16:00, every 2 hours" - the run's own start said as a next one.  While
        the run is on, "when" is the repeat words alone; after it, "next at 18:00, every 2 hours" as before."""
        window = AWindow(self.root)
        window.plans_need(("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas",
                                                              "[&BDQOAAA=]")))
        for minute, seconds in ((0, 0.0), (10, 0.0), (24, 0.0)):
            at = _dt.datetime(2026, 9, 30, 20, minute, 59 if minute == 24 else 0, tzinfo=UTC)
            said = overlay.Feed(window, clock=lambda at=at: at, fetch=None).keep()["appointment"]
            self.assertEqual(("every 2 hours", seconds), (said["when"], said["seconds_to_start"]), at)
        after = overlay.Feed(window, clock=lambda: _dt.datetime(2026, 9, 30, 20, 30, tzinfo=UTC),
                             fetch=None).keep()["appointment"]
        self.assertEqual(("next at 18:00, every 2 hours", 5400.0), (after["when"], after["seconds_to_start"]))
        event = window.events()["Defense of Amnytas"]
        start = _dt.datetime(2026, 9, 30, 20, 0, tzinfo=UTC)
        self.assertEqual("every 2 hours", overlay.when_words(event, start, start + _dt.timedelta(minutes=10)))
        self.assertEqual("next at 16:00, every 2 hours", overlay.when_words(event, start, start - _dt.timedelta(minutes=2)))
        self.assertEqual("next at 16:00, every 2 hours", overlay.when_words(event, start), "with no clock: as before")

    def test_the_box_s_on_now_ends_with_the_run_whatever_the_age_of_the_plans(self) -> None:
        """Block 39, section 3 (his 125; the block-38 check's T32): a window whose plans were worked out at 15:58
        still said "The Defense of Amnytas · on now" at 16:30, after the 25-minute run, until the plans were worked
        out again.  The box's "on now" now lasts the run - its start plus the schedule's duration - and then says
        the next start, by the function the overlay's "Next" counts from (overlay.run_or_next)."""
        from compass.screens import command as command_screen

        window = AWindow(self.root)
        # The plans of 15:58: the row's own time is the 16:00 start.
        window.plans_need(("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas",
                                                              "[&BDQOAAA=]")))
        built = window.plans_ready()

        def the_row(at: _dt.datetime) -> dict:
            box = command_screen.appointments(built["store"], built["plans"], window.mine(), events=window.events(),
                                              now=at)
            return box["needed"][0]

        moments = [_dt.datetime(2026, 9, 30, 19, 58, tzinfo=UTC), _dt.datetime(2026, 9, 30, 20, 0, tzinfo=UTC),
                   _dt.datetime(2026, 9, 30, 20, 10, tzinfo=UTC), _dt.datetime(2026, 9, 30, 20, 24, 59, tzinfo=UTC),
                   _dt.datetime(2026, 9, 30, 20, 25, tzinfo=UTC), _dt.datetime(2026, 9, 30, 20, 30, tzinfo=UTC)]
        rows = [the_row(at) for at in moments]
        self.assertEqual([("The Defense of Amnytas", said) for said in ("next at 16:00", "on now", "on now", "on now",
                                                                         "next at 18:00", "next at 18:00")],
                         [(row["what"], row["when"]) for row in rows], "15:58, 16:00, 16:10, 16:24:59, 16:25, 16:30")
        self.assertEqual({"Defense of Amnytas"}, {row["schedule"] for row in rows}, "the schedule's entry it is clocked by")
        at = _dt.datetime(2026, 9, 30, 20, 30, tzinfo=UTC)
        feed = overlay.Feed(window, clock=lambda: at, fetch=None).keep()["appointment"]
        self.assertEqual("next at 18:00", the_row(at)["when"])
        self.assertTrue(feed["when"].startswith(the_row(at)["when"] + ","), "the box and the overlay: the same next")
        self.assertEqual(overlay.run_or_next(window.events()["Defense of Amnytas"], at),
                         (_dt.datetime(2026, 9, 30, 22, 0, tzinfo=UTC), False))
        # A meta the schedule has no entry for keeps the time its row carries.
        window.plans_need(("Players Start It", a_meta_row("Gift of Waiting", "A Meta Nobody Times", "")))
        built = window.plans_ready()
        self.assertEqual(("on now", ""), (the_row(at)["when"], the_row(at)["schedule"]))

    def test_when_no_plan_needs_a_timed_event_next_is_his_pin_as_the_box_shows_it(self) -> None:
        """Block 38, section 4 (his 107): the box shows "None of your plans needs a timed meta today." and then
        his pin, "Convergence · next at 17:00, every 3 hours"; the overlay showed the schedule's first event."""
        from compass.screens import command as command_screen

        window = AWindow(self.root)
        window.pins = (self.CONVERGENCE,)
        window.plans_need(("Nothing Timed", a_named_row("Gift of Nothing", "buy it from the vendor")))
        appointment = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("Convergence", "next at 17:00, every 3 hours", "[&BK4OAAA=]", 8267.0,
                          "None of your plans needs a timed meta today."),
                         (appointment["name"], appointment["when"], appointment["link"],
                          appointment["seconds_to_start"], appointment["project_words"]))
        built = window.plans_ready()
        box = command_screen.appointments(built["store"], built["plans"], window.mine(), events=window.events(),
                                          now=MOMENT)
        self.assertEqual([], box["needed"])
        pin = box["pinned"][0]
        self.assertEqual((pin["what"], pin["when"], pin["waypoint"]),
                         (appointment["name"], appointment["when"], appointment["link"]), "the box's own row")
        window.pins = ()
        fire = self.a_feed(window).keep()["appointment"]
        self.assertEqual("Fire Elemental", fire["name"], "no pin either: the schedule's first to start")

    def test_his_pin_stands_while_the_plans_are_read_and_stays_first_when_a_need_comes(self) -> None:
        window = AWindow(self.root)
        window.pins = (self.CONVERGENCE,)
        reading = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("Convergence", "Plans being read; what they need at a set time is filled in after that."),
                         (reading["name"], reading["project_words"]), "the box while the plans are read: his pin")
        window.plans_need(("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas",
                                                              "[&BDQOAAA=]")))
        self.assertEqual("Convergence", self.a_feed(window).keep()["appointment"]["name"],
                         "his pin before a plan's need, as the box orders them since block 41 (his 185)")

    def test_the_command_centers_box_names_each_place_as_the_overlay_does(self) -> None:
        """Block 38, section 5 (his 106): the box said "Mount Balrior" for his pinned Convergence and would say
        "Mount Malestrom" for the Megadestroyer, while the overlay said "Lowland Shore" and "Mount Maelstrom".  One
        function names both now (compass.maps.places.the_games_map_name); the schedule's words only where no
        waypoint of the map data is known."""
        from compass.screens import command as command_screen

        window = AWindow(self.root)
        window.pins = (self.CONVERGENCE,)
        window.plans_need(("Mega", a_named_row("Gift of the Mega", "from the Megadestroyer chest, every day")),
                          ("Nowhere", a_named_row("Gift of Nowhere", "from the Nowhere Boss chest, every day")))
        built = window.plans_ready()
        reference = window.settings.reference.directory
        box = command_screen.appointments(built["store"], built["plans"], window.mine(), events=window.events(),
                                          now=MOMENT, reference_dir=reference)
        self.assertEqual([("Megadestroyer", "Mount Maelstrom"), ("Nowhere Boss", "Somewhere In The Schedule's Words")],
                         [(row["what"], row["where"]) for row in box["needed"]])
        pin = box["pinned"][0]
        self.assertEqual(("Convergence", "Lowland Shore", "[&BK4OAAA=]"), (pin["what"], pin["where"], pin["waypoint"]))
        feed = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("Convergence", "Lowland Shore"), (feed["name"], feed["map"]), "the overlay: his pin, first")
        window.pins = ()
        self.assertEqual("Mount Maelstrom", self.a_feed(window).keep()["appointment"]["map"],
                         "with no pin, the plan's need: the overlay names its map the same way")
        window.pins = (self.CONVERGENCE,)
        self.assertEqual("Mount Balrior", command_screen.appointments(
            built["store"], built["plans"], window.mine(), events=window.events(), now=MOMENT)["pinned"][0]["where"],
            "a box given no map data keeps the schedule's words")

    def test_a_need_the_schedule_has_no_clock_for_is_passed_over(self) -> None:
        window = AWindow(self.root)
        window.plans_need(("Players Start It", a_meta_row("Gift of Waiting", "A Meta Nobody Times", "")))
        appointment = self.a_feed(window).keep()["appointment"]
        self.assertEqual(("Fire Elemental", None), (appointment["name"], appointment["project_words"]),
                         "the schedule's first; no sentence of none - his plans do need an appointment")

    def test_the_next_line_names_the_games_own_map_and_the_schedules_words_only_without_a_waypoint(self) -> None:
        """His 95 (overlay 1b, section 4): the same name the needle's "another map" line uses."""
        window = AWindow(self.root)
        before_it = _dt.datetime(2026, 9, 30, 21, 25, tzinfo=UTC)
        mega = overlay.Feed(window, clock=lambda: before_it, fetch=None).keep()["appointment"]
        self.assertEqual(("Megadestroyer", "Mount Maelstrom", "Mount Maelstrom", "Ruined Cathedral of Blood Waypoint"),
                         (mega["name"], mega["map"], mega["waypoint_map"], mega["waypoint"]),
                         "never the schedule's \"Mount Malestrom\"")
        before_that = _dt.datetime(2026, 9, 30, 20, 45, tzinfo=UTC)
        nowhere = overlay.Feed(window, clock=lambda: before_that, fetch=None).keep()["appointment"]
        self.assertEqual(("Nowhere Boss", "Somewhere In The Schedule's Words", None),
                         (nowhere["name"], nowhere["map"], nowhere["waypoint"]))
        fire = self.a_feed(window).keep()["appointment"]
        self.assertEqual("Metrica Province", fire["map"], "the picture's line as before")

    def test_the_seconds_are_counted_from_the_start_when_the_answer_is_handed_over(self) -> None:
        window = AWindow(self.root)
        feed = self.a_feed(window)
        feed.keep()
        later = feed.answer(MOMENT + _dt.timedelta(seconds=100))
        self.assertEqual(67.0, later["appointment"]["seconds_to_start"])
        self.assertIsNone(later["character"], "the game does not run here")

    def test_while_the_window_warms_up_the_answer_says_so_in_its_own_words(self) -> None:
        """His 95 (overlay 1b, section 2): the add-on is patient while Compass is starting."""
        window = AWindow(self.root)
        feed = self.a_feed(window)
        window.warming_now = "the plans"
        feed.keep()
        self.assertEqual("the plans", feed.answer(MOMENT)["warming"])
        window.warming_now = ""
        feed.keep()
        self.assertNotIn("warming", feed.answer(MOMENT), "settled: no word at all")

    def test_the_run_line_is_the_tabs_row_in_its_own_words(self) -> None:
        world = a_run_of_175_kills()
        window = AWindow(self.root, study=world.study())
        window.playing({**HERE, "character": "El Chavo Del Ochö", "map_id": SANDSWEPT}, MOMENT)
        run = self.a_feed(window).keep()["run"]
        self.assertEqual("Last 25 kills: 19 {KR}, 76% of full", run["ended"])
        self.assertEqual("175 kills · 159 {KR}", run["whole"])
        self.assertEqual("El Chavo Del Ochö", run["character"])

    def test_a_character_with_no_run_says_so_in_the_tabs_words(self) -> None:
        world = a_run_of_175_kills()
        window = AWindow(self.root, study=world.study())
        window.playing(HERE, MOMENT)
        self.assertEqual({"character": "Octavio Mesa", "none": "No run to show."}, self.a_feed(window).keep()["run"])

    def test_the_kill_line_counts_today_and_says_a_first_kill_ever(self) -> None:
        world = AWorld()
        midnight = overlay.local_midnight(MOMENT.timestamp())
        world.kill("Supply Side Jesùs", midnight - 3600, species=6524, name="Fire Elemental")    # yesterday
        for n in range(4):
            world.kill("Supply Side Jesùs", midnight + 600 + 60 * n, species=6524, name="Fire Elemental")
        world.kill("Supply Side Jesùs", midnight + 300, species=21986, name="Branded Human")
        window = AWindow(self.root, study=world.study())
        feed = self.a_feed(window)
        kill = feed.keep()["kill"]
        self.assertEqual((6524, "Fire Elemental", 4, False), (kill["species"], kill["name"], kill["count_today"],
                                                            kill["new_ever"]))
        at_the_first = _dt.datetime.fromtimestamp(midnight + 310, tz=UTC)
        first = overlay.Feed(window, clock=lambda: at_the_first, fetch=None).keep()["kill"]
        self.assertEqual((21986, "Branded Human", 1, True), (first["species"], first["name"], first["count_today"],
                                                           first["new_ever"]))
        self.assertEqual("Supply Side Jesùs", first["character"])

    def test_a_drop_he_has_not_unlocked_is_kept_and_one_buyers_pay_for_is_sold(self) -> None:
        window = AWindow(self.root)
        feed = self.a_feed(window)
        window.hear("drflive:1", {"key": "drflive:1", "at": "2026-09-30T04:11:17.0435781+00:00",
                                  "character": "El Chavo Del Ochö", "items": [[26228, 1], [77403, 1]]})
        drop = feed.keep()["drop"]
        self.assertEqual("keep: Mini Blue Guardian · a mini · not unlocked yet", drop["words"])
        self.assertEqual(("keep", "a mini · not unlocked yet", "Exotic", 26), (drop["verdict"], drop["what"],
                                                                                drop["rarity"], drop["icon_px"]))
        window.hear("drflive:2", {"key": "drflive:2", "at": "2026-09-30T05:53:21.0535235+00:00",
                                  "character": "Octavio Mesa", "items": [[19721, 1], [28780, -1]]})
        drop = feed.keep()["drop"]
        self.assertEqual("sell: Glob of Ectoplasm · 17s 19c", drop["words"])
        self.assertEqual({"g": 0, "s": 17, "c": 19}, drop["coins"])
        self.assertEqual(("sell", "Octavio Mesa", "2026-09-30T05:53:21.0535235+00:00"),
                         (drop["verdict"], drop["character"], drop["at"]))

    def test_an_unlock_he_owns_is_sold_when_buyers_pay_and_says_nothing_when_it_cannot_be_sold(self) -> None:
        window = AWindow(self.root, account=AccountState(unlocks={"minis": {385}}))
        feed = self.a_feed(window)
        window.hear("drflive:3", {"key": "drflive:3", "at": "2026-09-30T04:11:17+00:00", "items": [[77403, 1]]})
        self.assertIsNone(feed.keep()["drop"], "his, and bound: nothing to say")

    def test_the_pictures_come_from_this_pcs_own_folder_and_are_fetched_once(self) -> None:
        asked = []

        def fetch(url: str) -> bytes:
            asked.append(url)
            return PNG

        icons = overlay.Icons(self.root / "icons", fetch)
        self.assertIsNone(icons.data_uri(19721, GLOB.icon), "not on this PC yet: asked for, never waited on")
        for _ in range(50):
            if (self.root / "icons" / "19721.png").is_file():
                break
            time.sleep(0.05)
        said = icons.data_uri(19721, GLOB.icon)
        self.assertEqual("data:image/png;base64," + base64.b64encode(PNG).decode(), said)
        icons.data_uri(19721, GLOB.icon)
        self.assertEqual([GLOB.icon], asked, "asked once")
        self.assertIsNone(overlay.Icons(self.root / "other", fetch).data_uri(1, "https://example.com/x.png"))
        self.assertEqual([GLOB.icon], asked, "only the game's own render service is ever asked")

    def test_no_picture_is_fetched_while_the_tests_run(self) -> None:
        self.assertIsNone(overlay.fetch_from_the_render_service(GLOB.icon))


class TheRoute(unittest.TestCase):
    """GET /api/overlay on a served window of the test world: the kept answer, under 50 ms warmed."""

    def setUp(self) -> None:
        from compass.server import AppState, make_server

        from tests.test_graph import build_world

        self.root = temp_root()
        build_world(self.root)
        a_schedule(self.root)
        the_maps(self.root)
        self.settings = make_settings(self.root)
        self.state = AppState(self.settings)
        self.state.load()
        self.server = make_server(self.settings, self.state, port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.state.stop()
        self.server.shutdown()
        self.server.server_close()

    def get(self) -> dict:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{self.port}/api/overlay", timeout=5) as answer:
            return json.loads(answer.read())

    def test_it_answers_the_kept_feed_within_50_ms(self) -> None:
        self.state.overlay_feed().keep()
        said = self.get()
        self.assertEqual("open", said["compass"])
        self.assertEqual({"compass", "ready", "as_of", "character", "map_id", "run", "appointment", "kill", "drop",
                          "icons", "rotation", "ground", "ms"}, set(said))
        times = []
        for _ in range(20):
            started = time.perf_counter()
            self.get()
            times.append((time.perf_counter() - started) * 1000.0)
        self.assertLess(statistics.median(times), 50.0, times)
        self.assertLess(said["ms"], 5.0, "handed over, never worked out")

    def test_before_the_first_keep_it_says_the_window_is_open_and_not_ready(self) -> None:
        self.assertEqual({"compass": "open", "ready": False}, {k: v for k, v in self.get().items() if k != "ms"})

    def test_a_viewer_answers_it_whatever_the_nas_does(self) -> None:
        from compass.server import CompassHandler

        self.assertIn("/api/overlay", CompassHandler.VIEWER_ALWAYS)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
