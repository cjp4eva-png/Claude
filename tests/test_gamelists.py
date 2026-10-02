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

from tests.compass_support import outside_the_test_folder, temp_root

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

#: The game's own lists of the rift maps, as the refresh job keeps them (block 40, section 5): category 365's moving
#: list (today's and tomorrow's) and 423's fixed four; the achievements name them and count their tiers.
RIFT_CATEGORIES = [
    {"id": 365, "name": "Weekly Rift Hunting", "observed_at": "2026-09-30T23:20:02Z",
     "achievements": [{"id": 7061}, {"id": 7040}], "tomorrow": [{"id": 7061}, {"id": 7663}]},
    {"id": 423, "name": "Janthir Wilds Rift Hunting", "observed_at": "2026-09-30T23:20:02Z",
     "achievements": [{"id": 8201}], "tomorrow": [{"id": 8201}]},
]
RIFT_ACHIEVEMENTS = [
    {"id": 7061, "name": "Mount Maelstrom Incursions", "flags": ["Weekly"], "tiers": [{"count": n} for n in range(1, 6)]},
    {"id": 7040, "name": "Southsun Cove Incursions", "flags": ["Weekly"], "tiers": [{"count": n} for n in range(1, 6)]},
    {"id": 7663, "name": "Auric Basin Incursions", "flags": ["Weekly"], "tiers": [{"count": n} for n in range(1, 4)]},
    {"id": 8201, "name": "Lowland Shore Incursions", "flags": ["Weekly"], "tiers": [{"count": n} for n in range(1, 6)]},
]


def a_reference(root: Path) -> Path:
    reference = root / "reference"
    (reference / "api-raids").mkdir(parents=True)
    (reference / "api-dungeons").mkdir(parents=True)
    (reference / "api-achievement-categories").mkdir(parents=True)
    (reference / "api-achievements").mkdir(parents=True)
    (reference / "api-raids" / "raids.jsonl").write_text(
        "\n".join(json.dumps(r) for r in RAIDS), encoding="utf-8")
    (reference / "api-dungeons" / "dungeons.jsonl").write_text(
        "\n".join(json.dumps(d) for d in DUNGEONS), encoding="utf-8")
    (reference / "api-achievement-categories" / "achievements-categories.jsonl").write_text(
        "\n".join(json.dumps(r) for r in RIFT_CATEGORIES), encoding="utf-8")
    (reference / "api-achievements" / "achievements.jsonl").write_text(
        "\n".join(json.dumps(r) for r in RIFT_ACHIEVEMENTS), encoding="utf-8")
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


class TheChestsAndBossesTests(unittest.TestCase):
    """Two of these ids are not names at all, which is the whole point of the
    table: title case would print them as though they were."""

    def test_a_chest_carries_the_colon_the_id_does_not(self) -> None:
        self.assertEqual("Verdant Brink: Hero's Choice Chest",
                         gamelists.MAP_CHESTS["verdant_brink_heros_choice_chest"])

    def test_the_chest_whose_id_names_a_map_that_no_longer_exists(self) -> None:
        """ArenaNet's id says wild_island; the map is Janthir Syntri."""
        self.assertEqual("Janthir Syntri: Hero's Choice Chest",
                         gamelists.MAP_CHESTS["wild_island_heros_choice_chest"])

    def test_a_boss_keeps_its_small_words_small(self) -> None:
        self.assertEqual("Tequatl the Sunless", gamelists.WORLD_BOSSES["tequatl_the_sunless"])
        self.assertEqual("Claw of Jormag", gamelists.WORLD_BOSSES["claw_of_jormag"])

    def test_two_ids_that_are_not_the_name_of_anything(self) -> None:
        self.assertEqual("Of Mists and Monsters",
                         gamelists.WORLD_BOSSES["mists_and_monsters_titans"])
        self.assertEqual("Triple Trouble", gamelists.WORLD_BOSSES["triple_trouble_wurm"])

    def test_an_id_nobody_has_named_stays_an_id(self) -> None:
        self.assertEqual("brand_new_boss", gamelists.named(gamelists.WORLD_BOSSES,
                                                           "brand_new_boss"))


class TheRealChestsAndBossesTests(unittest.TestCase):
    def setUp(self) -> None:
        from gw2api.settings import load_settings

        with outside_the_test_folder("the point of this one is his own reference data "
                                     "on this machine; it only reads"):
            self.reference = Path(load_settings().reference.directory)
        if not (self.reference / "api-worldbosses").exists():
            self.skipTest("no reference data on this machine")

    def rows(self, folder: str, filename: str) -> list:
        import json

        path = self.reference / folder / filename
        with path.open(encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        return [r["id"] for r in rows if r.get("id")]

    def test_every_world_boss_on_this_machine_has_a_name(self) -> None:
        for key in self.rows("api-worldbosses", "worldbosses.jsonl"):
            with self.subTest(id=key):
                self.assertIn(key, gamelists.WORLD_BOSSES)

    def test_every_map_chest_on_this_machine_has_a_name(self) -> None:
        for key in self.rows("api-mapchests", "mapchests.jsonl"):
            with self.subTest(id=key):
                self.assertIn(key, gamelists.MAP_CHESTS)


class TheRiftMapsTests(unittest.TestCase):
    """From the game's own lists since block 40 (section 5), never gw2.app's weekly feed."""

    def test_every_map_the_games_lists_name_with_its_place_and_its_waypoint(self) -> None:
        root = temp_root()
        rifts = {r.achievement_id: r for r in gamelists.rifts(a_reference(root))}
        self.assertEqual({7061, 7040, 7663, 8201}, set(rifts), "today's list and tomorrow's, of every rift category")
        south = rifts[7040]
        self.assertEqual(("Southsun Cove Incursions", "Southsun Cove", "[&BNAGAAA=]", "Lion Point Waypoint", 5),
                         (south.name, south.map, south.waypoint, south.waypoint_name, south.tiers),
                         "the kept table's waypoint, its code checked against the game's map data when it was kept")
        maelstrom = rifts[7061]
        self.assertEqual(("Mount Maelstrom", "", ""), (maelstrom.map, maelstrom.waypoint, maelstrom.waypoint_name),
                         "a map the kept table lacks, with no map data on disk: its name, no waypoint guessed")
        self.assertEqual(3, rifts[7663].tiers, "its tiers counted from the achievement")

    def test_a_map_the_table_lacks_gets_its_first_waypoint_from_the_games_map_data(self) -> None:
        """Block 43, section 1(b) (his 206): Auric Basin, Dry Top and Fireheart Rise had no waypoint in the pin search.
        A map with no table entry starts from its first waypoint - the lowest point-of-interest id of type waypoint
        in the game's own map data - whatever order the file gives them in, and never a landmark."""
        root = temp_root()
        reference = a_reference(root)
        a_map = {"id": 39, "name": "Mount Maelstrom", "default_floor": 1,
                 "map_rect": [[-10000, -10000], [10000, 10000]], "continent_rect": [[0, 0], [1000, 1000]],
                 "points_of_interest": {
                     "1100": {"id": 1100, "name": "Later Waypoint", "type": "waypoint", "coord": [10, 10],
                              "chat_link": "[&BEwEAAA=]"},
                     "900": {"id": 900, "name": "A Landmark", "type": "landmark", "coord": [20, 20],
                             "chat_link": "[&BIQDAAA=]"},
                     "1001": {"id": 1001, "name": "First Waypoint", "type": "waypoint", "coord": [30, 30],
                              "chat_link": "[&BOkDAAA=]"}}}
        floor = {"compass_kind": "floor", "id": 1, "continent_id": 1,
                 "regions": {"4": {"name": "Maguuma Jungle", "maps": {"39": a_map}}}}
        (reference / "api-continents").mkdir(parents=True)
        (reference / "api-continents" / "continents.jsonl").write_text(
            json.dumps({"_compass": {"dataset": "api-continents"}}) + "\n" + json.dumps(floor) + "\n", encoding="utf-8")
        rifts = {r.achievement_id: r for r in gamelists.rifts(reference)}
        maelstrom = rifts[7061]
        self.assertEqual(("Mount Maelstrom", "[&BOkDAAA=]", "First Waypoint"),
                         (maelstrom.map, maelstrom.waypoint, maelstrom.waypoint_name))
        self.assertEqual(("[&BNAGAAA=]", "Lion Point Waypoint"), (rifts[7040].waypoint, rifts[7040].waypoint_name),
                         "the kept table still wins where it has the map")
        self.assertEqual(("", ""), (rifts[7663].waypoint, rifts[7663].waypoint_name),
                         "Auric Basin is not in this made map data: no waypoint guessed")

    def test_the_kept_table_is_the_programs_own(self) -> None:
        self.assertEqual(14, len(gamelists._kept_waypoints()))
        self.assertTrue(str(gamelists.RIFT_WAYPOINTS).endswith(str(Path("compass") / "curated" / "rift-waypoints.json")))

    def test_no_lists_is_no_rifts_rather_than_a_crash(self) -> None:
        root = temp_root()
        self.assertEqual([], gamelists.rifts(root / "nothing"))


class TheRealDataStillFitsTheTableTests(unittest.TestCase):
    """The one test that catches the table going stale: every id the reference
    data on this machine returns has a name written down for it."""

    def setUp(self) -> None:
        from gw2api.settings import load_settings

        with outside_the_test_folder("the point of this one is his own reference data "
                                     "on this machine; it only reads"):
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


class TheSearchRanksWholeWordsFirstTests(unittest.TestCase):
    """"rift" is the whole of the word the rift maps answer to and only the tail
    of "Snowden Drifts"."""

    def setUp(self) -> None:
        from compass.server import AT_A_WORD, AT_THE_START, INSIDE, NO_MATCH, _how_well, _matched

        self.how_well, self.matched = _how_well, _matched
        self.start, self.word, self.inside, self.none = AT_THE_START, AT_A_WORD, INSIDE, NO_MATCH

    def test_the_start_of_the_name_beats_the_start_of_a_word(self) -> None:
        self.assertEqual(self.start, self.how_well("Rift Hunting", "rift"))
        self.assertEqual(self.word, self.how_well("Weekly Rift Hunting", "rift"))

    def test_the_start_of_a_word_beats_the_middle_of_one(self) -> None:
        self.assertEqual(self.word, self.how_well("Amnoon Waypoint", "way"))
        self.assertEqual(self.inside, self.how_well("Snowden Drifts", "rift"))

    def test_nothing_at_all_is_no_match(self) -> None:
        self.assertEqual(self.none, self.how_well("Snowden Drifts", "orichalcum"))

    def test_a_thing_is_ranked_by_the_best_of_everything_it_answers_to(self) -> None:
        """A rift map answers to its own name, its map, and the words "rift" and
        "incursion" - and the best of those is what ranks it."""
        self.assertEqual(self.start,
                         self.matched("rift", "Amnytas Incursions", "Amnytas", "rift", "incursion"))
        self.assertEqual(self.inside, self.matched("rift", "Snowden Drifts"))

    def test_the_punctuation_between_words_does_not_hide_the_word(self) -> None:
        self.assertEqual(self.word, self.how_well("Ascalonian Catacombs: Hodgins", "hodgins"))
        self.assertEqual(self.word, self.how_well("Greer, the Blightbringer", "blight"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
