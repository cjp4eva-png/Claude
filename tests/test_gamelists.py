"""The lists the API ticks, and the names the game gives them.

The names are a curated table, so the tests that matter are the ones that catch
it drifting away from the data: an id the API returns that nobody has named, and
a name that is only an id in title case.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass import gamelists

from tests.compass_support import temp_root

RAIDS = [
    {"id": "forsaken_thicket", "wings": [
        {"id": "spirit_vale", "events": [
            {"id": "vale_guardian", "type": "Boss"},
            {"id": "spirit_woods", "type": "Checkpoint"},
            {"id": "gorseval", "type": "Boss"},
            {"id": "sabetha", "type": "Boss"}]}]},
    {"id": "bastion_of_the_penitent", "wings": [
        {"id": "bastion_of_the_penitent", "events": [
            {"id": "cairn", "type": "Boss"},
            {"id": "mursaat_overseer", "type": "Boss"},
            {"id": "samarog", "type": "Boss"},
            {"id": "deimos", "type": "Boss"}]}]},
]

DUNGEONS = [
    {"id": "ascalonian_catacombs", "paths": [
        {"id": "ac_story", "type": "Story"},
        {"id": "hodgins", "type": "Explorable"},
        {"id": "detha", "type": "Explorable"},
        {"id": "tzark", "type": "Explorable"}]},
    {"id": "sorrows_embrace", "paths": [
        {"id": "se_story", "type": "Story"},
        {"id": "fergg", "type": "Explorable"},
        {"id": "rasalov", "type": "Explorable"},
        {"id": "koptev", "type": "Explorable"}]},
]

RIFT_FEED = {
    "source": "gw2app", "feed": "weekly-rift-hunting",
    "data": {
        "next_reset": "2026-09-14T07:30:00Z", "rotation_week": 5,
        "achievements": {
            "7061": {"id": 7061, "name": "Mount Maelstrom Incursions",
                     "flags": ["Weekly"], "tiers": [{"count": n} for n in range(1, 6)]},
        },
        "expansions": [{"name": "SOTO", "zones": [
            {"map_id": 39, "achievement_id": 7061,
             "location": {"name": "Crucible of Eternity Waypoint", "type": "Waypoint",
                          "chat_link": "[&BDoBAAA=]", "map": {"id": 39, "name": "Mount Maelstrom"}}}]}],
    },
}


def a_reference(root: Path) -> Path:
    reference = root / "reference"
    (reference / "api-raids").mkdir(parents=True)
    (reference / "api-dungeons").mkdir(parents=True)
    (reference / "gw2app" / "feeds").mkdir(parents=True)
    (reference / "api-raids" / "raids.jsonl").write_text(
        "\n".join(json.dumps(r) for r in RAIDS), encoding="utf-8")
    (reference / "api-dungeons" / "dungeons.jsonl").write_text(
        "\n".join(json.dumps(d) for d in DUNGEONS), encoding="utf-8")
    (reference / "gw2app" / "feeds" / "weekly-rift-hunting.json").write_text(
        json.dumps(RIFT_FEED), encoding="utf-8")
    return reference


class TheNamesAreTheGamesTests(unittest.TestCase):
    def test_a_wing_and_its_encounters_read_as_the_game_writes_them(self) -> None:
        root = temp_root()
        wings = gamelists.wings(a_reference(root))
        self.assertEqual(["Spirit Vale", "Bastion of the Penitent"], [w.name for w in wings])
        self.assertEqual(["Vale Guardian", "Spirit Woods", "Gorseval the Multifarious",
                          "Sabetha the Saboteur"], [e.name for e in wings[0].encounters])

    def test_a_wing_knows_which_raid_it_belongs_to(self) -> None:
        root = temp_root()
        wings = gamelists.wings(a_reference(root))
        self.assertEqual("Forsaken Thicket", wings[0].raid)

    def test_a_path_keeps_the_name_the_game_uses_not_arenanets_spelling(self) -> None:
        """The API's id for Sorrow's Embrace path 2 is "rasalov"; the character
        is Rasolov, and the screen says what the game says."""
        root = temp_root()
        dungeons = gamelists.dungeons(a_reference(root))
        paths = {p.id: p.name for d in dungeons for p in d.paths}
        self.assertEqual("Rasolov", paths["rasalov"])

    def test_no_name_was_made_by_title_casing_an_id(self) -> None:
        """Title case capitalises the small words - "Bastion Of The Penitent" -
        which is the tell that nobody looked the name up.  A single word that
        happens to match its own id is fine: Hodgins is Hodgins."""
        every = (list(gamelists.WINGS.items()) + list(gamelists.DUNGEONS.items())
                 + list(gamelists.ENCOUNTERS.items()) + list(gamelists.PATHS.items())
                 + list(gamelists.RAIDS.items()))
        for key, name in every:
            with self.subTest(id=key):
                for small in (" Of ", " The ", " In ", " And ", " A "):
                    self.assertNotIn(small, name, f"{name!r} reads as title case")

    def test_the_names_that_title_case_would_get_wrong(self) -> None:
        self.assertEqual("Bastion of the Penitent", gamelists.WINGS["bastion_of_the_penitent"])
        self.assertEqual("The Key of Ahdashim", gamelists.WINGS["the_key_of_ahdashim"])
        self.assertEqual("The Voice in the Void", gamelists.ENCOUNTERS["voice_in_the_void"])
        self.assertEqual("Protect the caged prisoners", gamelists.ENCOUNTERS["bandit_trio"])
        self.assertEqual("Siege the Stronghold", gamelists.ENCOUNTERS["escort"])
        self.assertEqual("Cleanse the camp", gamelists.ENCOUNTERS["camp"])
        self.assertEqual("Caudecus's Manor", gamelists.DUNGEONS["caudecus_manor"])
        self.assertEqual("The Ruined City of Arah", gamelists.DUNGEONS["ruined_city_of_arah"])
        self.assertEqual("Front door", gamelists.PATHS["front_door"])

    def test_a_wing_of_bosses_says_bosses_and_one_with_a_checkpoint_does_not(self) -> None:
        root = temp_root()
        wings = {w.id: w for w in gamelists.wings(a_reference(root))}
        self.assertEqual("encounters", wings["spirit_vale"].word, "Spirit Woods is not a boss")
        self.assertEqual("bosses", wings["bastion_of_the_penitent"].word)

    def test_an_id_nobody_has_named_falls_back_to_itself_never_to_a_guess(self) -> None:
        root = temp_root()
        reference = a_reference(root)
        (reference / "api-raids" / "raids.jsonl").write_text(json.dumps(
            {"id": "new_raid", "wings": [{"id": "new_wing",
                                          "events": [{"id": "new_boss", "type": "Boss"}]}]}),
            encoding="utf-8")
        wings = gamelists.wings(reference)
        self.assertEqual("new_wing", wings[0].name)
        self.assertEqual("new_boss", wings[0].encounters[0].name)


class TheRiftMapsTests(unittest.TestCase):
    def test_each_map_carries_its_place_and_its_waypoint(self) -> None:
        root = temp_root()
        rifts = gamelists.rifts(a_reference(root))
        self.assertEqual(1, len(rifts))
        rift = rifts[0]
        self.assertEqual("Mount Maelstrom Incursions", rift.name)
        self.assertEqual("Mount Maelstrom", rift.map)
        self.assertEqual("[&BDoBAAA=]", rift.waypoint)
        self.assertEqual("Crucible of Eternity Waypoint", rift.waypoint_name)
        self.assertEqual(5, rift.tiers)

    def test_no_feed_is_no_rifts_rather_than_a_crash(self) -> None:
        root = temp_root()
        self.assertEqual([], gamelists.rifts(root / "nothing"))


class TheRealDataStillFitsTheTableTests(unittest.TestCase):
    """The one test that catches the table going stale: every id the reference
    data on this machine returns has a name written down for it."""

    def setUp(self) -> None:
        from gw2api.settings import load_settings

        self.reference = Path(load_settings().reference.directory)
        if not (self.reference / "api-raids" / "raids.jsonl").exists():
            self.skipTest("no reference data on this machine")

    def test_every_wing_and_encounter_has_a_name(self) -> None:
        for wing in gamelists.wings(self.reference):
            with self.subTest(wing=wing.id):
                self.assertIn(wing.id, gamelists.WINGS)
                for boss in wing.encounters:
                    self.assertIn(boss.id, gamelists.ENCOUNTERS, f"{boss.id} unnamed")

    def test_every_dungeon_and_path_has_a_name(self) -> None:
        for dungeon in gamelists.dungeons(self.reference):
            with self.subTest(dungeon=dungeon.id):
                self.assertIn(dungeon.id, gamelists.DUNGEONS)
                for path in dungeon.paths:
                    self.assertIn(path.id, gamelists.PATHS, f"{path.id} unnamed")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
