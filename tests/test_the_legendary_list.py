"""(7) Compass's own legendary list.

gw2efficiency stopped publishing theirs: the GitHub repository
``gw2efficiency/static-data`` is deleted, the npm package ``gw2e-static-data``
was unpublished on 2026-09-14 with no versions left, and the refresh job failed
on the URL every hour.  The list is built here instead, from four things
already on this machine, and nothing in it is guessed.

The wiki's weapon table is the awkward one, and these drive it with the real
shapes: a section heading that is the generation, columns that move between
generations, one row holding two legendaries, a dash for "there is no
precursor" - and, beside that dash, gifts shifted one column to the left, so a
reader counting columns finds "Gift of the Survivors" where a precursor would
be.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.sources.legendaries import (EQUIPMENT, LIST_PAGES, PAGES, WEAPON_TABLE,
                                         LegendariesSource, build_rows, load_legendaries,
                                         names_in, plain_words, read_list_table,
                                         read_weapon_table, resolve_precursor, set_prefix,
                                         tables_in, which_side)

from tests.compass_support import temp_root

#: The weapon table's real shapes, cut down to the rows that matter.
WEAPONS = """=== Generation 1 ===
{| {{STDT|crafting sortable left}}
! Name
! Weapon type
! class="unsortable" | Crafting<sup>[[#note_crafting|1]]</sup>
! [[Precursor weapon]]
! [[Gift#Gifts of Legendary Weapons|Legendary weapon gift]]
|-
| {{item icon|The Bifrost|large=1}}
| style="text-align:center" | [[Staff]]
| style="text-align:center" | {{Artificer}}{{Huntsman}}
| {{item icon|The Legend}}
| {{item icon|Gift of The Bifrost}}
|-
| {{item icon|Meteorlogicus|large=1}}
| style="text-align:center" | [[Scepter]]
| style="text-align:center" | {{Artificer}}
| {{item icon|Storm (weapon)|Storm}}
| {{item icon|Gift of Meteorlogicus}}
|}

=== Generation 2 ===
{| {{STDT|crafting sortable left}}
! Name
! Weapon type
! Expansion
! class="unsortable" | Crafting
! [[Precursor weapon]]
|-
| {{item icon|Astralaria|large=1}}
| style="text-align:center" | [[Axe]]
| style="text-align:center" | {{HoT}}
| style="text-align:center" | {{Huntsman}}
| {{item icon|The Mechanism}}
|}

=== Standalone weapons ===
{| {{STDT|crafting sortable left}}
! Name
! Weapon type
! Expansion
! Crafting
! [[Precursor weapon]]
! [[Gift#Gifts of Legendary Weapons|Legendary weapon gift]]
|-
| {{item icon|Klobjarne Geirr|large=1}}<sup> [[#klobjarnevariants|1]]</sup>
| style="text-align:center" | [[Spear]]
| style="text-align:center" | {{JW}}
| style="text-align:center" | {{Weaponsmith}}<sup> [[#klobjarne_crafting|2]]</sup>
| {{item icon|Nyr Hrammr}}
| {{item icon|Gift of Klobjarne Geirr}}
|-
| {{item icon|Ancora Bellum|large=1}}<br>{{item icon|Ancora Pax|large=1}}
| style="text-align:center" | [[Spear]] / [[Staff]]<sup>[[#AethericAncorWeapons|3]]</sup>
| style="text-align:center" | {{VoE}}
| style="text-align:center" | -
| {{item icon|Gift of the Survivors}}<sup>[[#VoEGift|4]]</sup>
| {{item icon|Gift of the People}}<sup>[[#VoEGift|4]]</sup>
|-
| {{item icon|Wages of Stars|large=1}}<sup>[[#VoEQuarterly|5]]</sup>
| style="text-align:center" | [[Sword]]
| style="text-align:center" | {{VoE}}
| style="text-align:center" | -
| -
| -
|}
"""

ARMOR = """== List of legendary armor ==
{| {{STDT|equip left sortable}}
! Name !! Type !! Acquisition !! Achievements / Notes

|-
! style="text-align:left" | [[Perfected Envoy armor]]
| [[Armor set]]
| {{HoT|20px}} [[Raid]]s
| [[Envoy Armor I]]

|-
! style="text-align:left" | [[Ardent Glorious armor]] ([[Glorious Hero's armor|Glorious Hero's]], [[Mistforged Glorious Hero's armor|Mistforged]])
| [[Armor set]]
| {{HoT|20px}} [[Player vs Player]]
| Requires placement.

|-
! style="text-align:left" | [[Triumphant Hero's armor]] ([[Mistforged Triumphant Hero's armor|Mistforged]])
| [[Armor set]]
| {{HoT|20px}} [[World vs World]]
| Requires [[WvW Rank]] 500.

|-
! style="text-align:left" | [[Obsidian armor]]
| [[Armor set]]
| {{SotO|20px}} Open world [[PvE]]
| A visual upgrade is available.
|}
"""

TRINKETS = """== List of legendary trinkets ==
{| {{STDT|equip left sortable}}
! Name !! Type !! Unique !! Acquisition !! Related achievements
|-
! style="text-align:left" | {{item icon|Conflux}}
| [[Ring]]
| No
| [[World versus World]]
| {{achievement icon|Emblem of the Conqueror}}
|-
! style="text-align:left" | {{item icon|Transcendence}}
| [[Amulet]]
| Yes
| [[Player versus Player]]
| {{achievement icon|Emblem of Victory}}
|-
! style="text-align:left" | {{item icon|Aurora}}
| [[Accessory]]
| Yes
| [[Living World Season 3]]
| {{achievement icon|Aurora: Awakening}}
|}
"""

BACKS = """== List of legendary back items ==
{| {{STDT|equip left}}
! Name !! Acquisition !! Related achievements
|-
! style="text-align:left" | {{item icon|Ad Infinitum}}
| [[Fractals of the Mists]]
| {{achievement icon|Legendary Backpacks}}
|-
! style="text-align:left" | {{item icon|Warbringer}}
| [[World vs World]]
| {{achievement icon|A Legend in the Making}}
|}
"""


class ReadingTheWeaponTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.read = read_weapon_table(WEAPONS)

    def test_the_section_heading_is_the_generation(self) -> None:
        self.assertEqual(1, self.read["The Bifrost"]["generation"])
        self.assertEqual(2, self.read["Astralaria"]["generation"])
        self.assertIsNone(self.read["Klobjarne Geirr"]["generation"],
                          "the standalone weapons are not a generation")

    def test_the_precursor_column_is_found_by_its_header(self) -> None:
        """Generation 2 has an expansion column that generation 1 has not; a
        reader counting from the left would take the crafting column."""
        self.assertEqual("The Legend", self.read["The Bifrost"]["precursor_name"])
        self.assertEqual("The Mechanism", self.read["Astralaria"]["precursor_name"])
        self.assertEqual("Nyr Hrammr", self.read["Klobjarne Geirr"]["precursor_name"])

    def test_one_row_can_hold_two_legendaries(self) -> None:
        self.assertIn("Ancora Bellum", self.read)
        self.assertIn("Ancora Pax", self.read)
        self.assertEqual("Standalone weapons", self.read["Ancora Pax"]["section"])

    def test_a_dash_is_an_answer(self) -> None:
        self.assertEqual("", self.read["Wages of Stars"]["precursor_name"])

    def test_a_disambiguated_page_keeps_its_page_name_here(self) -> None:
        """"Storm (weapon)" is the page; the item is "Storm".  The bracket comes
        off where the name is looked up, not where it is read."""
        self.assertEqual("Storm (weapon)", self.read["Meteorlogicus"]["precursor_name"])

    def test_large_is_a_template_parameter_and_not_a_name(self) -> None:
        self.assertEqual(["The Bifrost"], names_in("{{item icon|The Bifrost|large=1}}"))
        self.assertEqual("The Bifrost", plain_words("{{item icon|The Bifrost|large=1}}"))
        self.assertEqual("Storm", plain_words("{{item icon|Storm (weapon)|Storm}}"))


class ReadingTheListTablesTests(unittest.TestCase):
    def test_the_armour_page_lists_sets_with_where_they_come_from(self) -> None:
        rows = dict(read_list_table(ARMOR))
        self.assertEqual("HoT Raids", rows["Perfected Envoy armor"])
        self.assertEqual("HoT Player vs Player", rows["Ardent Glorious armor"])
        self.assertEqual("HoT World vs World", rows["Triumphant Hero's armor"])

    def test_a_row_naming_two_sets_gives_both(self) -> None:
        names = [name for name, _ in read_list_table(ARMOR)]
        self.assertIn("Glorious Hero's armor", names)
        self.assertIn("Mistforged Glorious Hero's armor", names)

    def test_the_trinket_and_back_pages_list_items(self) -> None:
        self.assertEqual({"Conflux", "Transcendence", "Aurora"},
                         {n for n, _ in read_list_table(TRINKETS)})
        self.assertEqual({"Ad Infinitum", "Warbringer"},
                         {n for n, _ in read_list_table(BACKS)})

    def test_which_side_reads_the_wikis_own_words(self) -> None:
        self.assertEqual("WvW", which_side("HoT World vs World"))
        self.assertEqual("WvW", which_side("World versus World"))
        self.assertEqual("PvP", which_side("HoT Player vs Player"))
        self.assertEqual("PvP", which_side("PvP League"))
        self.assertEqual("PvE", which_side("Fractals of the Mists"))
        self.assertEqual("PvE", which_side("SotO Open world PvE"))

    def test_a_set_page_title_is_a_prefix_of_its_pieces(self) -> None:
        self.assertEqual("Perfected Envoy", set_prefix("Perfected Envoy armor"))
        self.assertEqual("Ardent Glorious", set_prefix("Ardent Glorious armor (Glorious Hero's)"))
        self.assertEqual("Eikasia, Mists-Grasper", set_prefix("Eikasia, Mists-Grasper"))

    def test_only_the_list_of_table_is_read(self) -> None:
        """The armour page also holds the crafting tables for each set."""
        more = ARMOR + "\n== Full set costs ==\n{| {{STDT}}\n! Name !! Acquisition\n|-\n| x || y\n|}\n"
        self.assertEqual(len(read_list_table(ARMOR)), len(read_list_table(more)))


def an_item(item_id: int, name: str, kind: str, skin: int | None = None) -> dict:
    return {"id": item_id, "name": name, "type": kind, "rarity": "Legendary",
            **({"default_skin": skin} if skin is not None else {})}


class BuildingTheListTests(unittest.TestCase):
    """Membership is the game's own answer, and everything else says who said so."""

    def setUp(self) -> None:
        self.items = {
            30698: an_item(30698, "The Bifrost", "Weapon", 4683),
            29180: {"id": 29180, "name": "The Legend", "type": "Weapon", "rarity": "Exotic"},
            106273: an_item(106273, "Ancora Bellum", "Weapon", 13306),
            105653: an_item(105653, "Ancora Pax", "Weapon", 13334),
            106712: {"id": 106712, "name": "Gift of the Survivors", "type": "CraftingMaterial",
                     "rarity": "Legendary"},
            93105: an_item(93105, "Conflux", "Trinket"),
            81462: an_item(81462, "Warbringer", "Back", 7272),
            83348: an_item(83348, "Ardent Glorious Breastplate", "Armor", 5622),
            84481: an_item(84481, "Sublime Mistforged Triumphant Hero's Breastplate", "Armor", 1),
            80387: an_item(80387, "Perfected Envoy Helmet", "Armor", 2),
            91505: {"id": 91505, "name": "Legendary Sigil", "type": "UpgradeComponent",
                    "rarity": "Legendary"},
            101582: {"id": 101582, "name": "Legendary Relic", "type": "Relic",
                     "rarity": "Legendary"},
            88567: an_item(88567, "The Bifrost", "Weapon", 4683),     # the duplicate row
        }
        self.armory = [{"id": i} for i in (30698, 106273, 105653, 93105, 81462, 83348, 84481,
                                           80387, 91505, 101582)]
        self.by_name = {}
        for item in self.items.values():
            name = str(item["name"])
            if name not in self.by_name or int(item["id"]) < self.by_name[name]:
                self.by_name[name] = int(item["id"])
        self.rows, self.left_out = build_rows(
            armory=self.armory, items=self.items, weapons=read_weapon_table(WEAPONS),
            lists={"armor": read_list_table(ARMOR), "trinket": read_list_table(TRINKETS),
                   "back": read_list_table(BACKS)},
            by_name=self.by_name)
        self.by_id = {r["id"]: r for r in self.rows}

    def test_every_armory_id_that_is_equipment_is_in_the_list(self) -> None:
        self.assertEqual({30698, 106273, 105653, 93105, 81462, 83348, 84481, 80387},
                         set(self.by_id))

    def test_and_the_ones_that_are_not_are_written_down_rather_than_dropped(self) -> None:
        said = {r["id"]: r["why"] for r in self.left_out["armory_ids_that_are_not_equipment"]}
        self.assertEqual({91505, 101582}, set(said))
        self.assertIn("not equipment", said[91505])

    def test_so_is_legendary_equipment_the_armory_does_not_take(self) -> None:
        """The duplicate Bifrost row, and the Slumbering trinkets on his data."""
        said = self.left_out["legendary_equipment_with_no_armory_id"]
        self.assertEqual([{"id": 88567, "name": "The Bifrost", "type": "Weapon"}], said)

    def test_a_weapon_carries_its_generation_and_precursor(self) -> None:
        row = self.by_id[30698]
        self.assertEqual("weapon", row["type"])
        self.assertEqual(1, row["generation"])
        self.assertEqual("The Legend", row["precursor_name"])
        self.assertEqual(29180, row["precursor_id"])
        self.assertEqual(4683, row["skin"])

    def test_and_says_where_each_of_those_came_from(self) -> None:
        said = self.by_id[30698]["from"]
        self.assertEqual("api-legendaryarmory", said["id"])
        self.assertEqual("api-items", said["name"])
        self.assertIn(WEAPON_TABLE, said["generation"])
        self.assertIn(WEAPON_TABLE, said["precursor"])

    def test_a_precursor_that_is_not_a_weapon_is_not_a_precursor(self) -> None:
        """The whole Ancora case: the wiki shifts the gifts one column left
        because there is no precursor, so the precursor column holds a gift."""
        for item_id in (106273, 105653):
            row = self.by_id[item_id]
            self.assertIsNone(row["precursor_name"])
            self.assertIsNone(row["precursor_id"])
            self.assertIn("not a weapon in the item data", row["from"]["precursor"])
            self.assertIsNone(row["generation"])

    def test_a_disambiguated_precursor_page_finds_its_item(self) -> None:
        items = {29166: {"id": 29166, "name": "Storm", "type": "Weapon", "rarity": "Exotic"}}
        self.assertEqual((29166, "Storm"),
                         resolve_precursor("Storm (weapon)", {"Storm": 29166}, items))

    def test_and_one_that_names_nothing_at_all_is_no_precursor(self) -> None:
        self.assertEqual((None, ""), resolve_precursor("-", {}, {}))
        self.assertEqual((None, ""), resolve_precursor("", {}, {}))

    def test_an_armour_piece_takes_its_side_from_its_set(self) -> None:
        self.assertEqual("PvP", self.by_id[83348]["source"])
        self.assertIn("Ardent Glorious set", self.by_id[83348]["from"]["source"])
        self.assertEqual("PvE", self.by_id[80387]["source"])

    def test_a_longer_set_name_around_a_shorter_one_still_finds_it(self) -> None:
        """"Sublime Mistforged Triumphant Hero's Breastplate" is part of the
        Mistforged Triumphant Hero's set, and read as PvE while only the front
        of the name was looked at."""
        self.assertEqual("WvW", self.by_id[84481]["source"])

    def test_a_trinket_or_a_back_takes_its_side_from_its_own_list(self) -> None:
        self.assertEqual("WvW", self.by_id[93105]["source"])
        self.assertEqual("WvW", self.by_id[81462]["source"])
        self.assertIn("the list it is named in", self.by_id[93105]["from"]["source"])

    def test_a_weapon_with_no_side_named_anywhere_is_PvE(self) -> None:
        self.assertEqual("PvE", self.by_id[30698]["source"])
        self.assertIn(WEAPON_TABLE, self.by_id[30698]["from"]["source"])


class ThePrecursorCrossCheckTests(unittest.TestCase):
    """Two people writing the same fact down, and a row that says whether they agree."""

    def rows(self, recipes):                     # type: ignore[no-untyped-def]
        items = {30698: an_item(30698, "The Bifrost", "Weapon", 4683),
                 29180: {"id": 29180, "name": "The Legend", "type": "Weapon", "rarity": "Exotic"}}
        rows, _ = build_rows(armory=[{"id": 30698}], items=items,
                             weapons=read_weapon_table(WEAPONS), lists={},
                             by_name={"The Legend": 29180}, forge_recipes=recipes)
        return rows[0]

    def a_recipe(self, *item_ids):               # type: ignore[no-untyped-def]
        class Ingredient:
            def __init__(self, item_id):
                self.item_id = item_id

        class Recipe:
            ingredients = tuple(Ingredient(i) for i in item_ids)

        return lambda item_id: (Recipe(),)       # noqa: ARG005

    def test_the_forge_recipe_taking_the_precursor_is_recorded(self) -> None:
        self.assertIs(True, self.rows(self.a_recipe(29180, 19721))["precursor_in_the_recipe"])

    def test_and_so_is_its_not_taking_it(self) -> None:
        self.assertIs(False, self.rows(self.a_recipe(19721))["precursor_in_the_recipe"])

    def test_with_no_addon_nothing_is_claimed_either_way(self) -> None:
        self.assertIsNone(self.rows(None)["precursor_in_the_recipe"])

    def test_nor_when_the_addon_has_no_recipe_for_it(self) -> None:
        self.assertIsNone(self.rows(lambda item_id: ())["precursor_in_the_recipe"])


class WhatTheFileMustHoldTests(unittest.TestCase):
    """The contract, checked before a copy is put in use."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.source = LegendariesSource()

    def a_file(self, rows: list[dict], header: dict | None = None) -> Path:
        path = self.root / "legendaries.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as out:
            out.write(json.dumps({"_compass": {"endpoint": "wiki", **(header or {})}}) + "\n")
            for row in rows:
                out.write(json.dumps(row) + "\n")
        return path

    def enough(self) -> list[dict]:
        rows = [{"id": 1000 + n, "name": f"weapon {n}", "type": "weapon", "generation": 3,
                 "precursor_name": f"pre {n}", "precursor_id": 2000 + n} for n in range(56)]
        rows += [{"id": 3000 + n, "name": f"armour {n}", "type": "armor"} for n in range(132)]
        rows += [{"id": 4000 + n, "name": f"trinket {n}", "type": "trinket"} for n in range(10)]
        rows += [{"id": 5000 + n, "name": f"back {n}", "type": "back"} for n in range(4)]
        return rows

    def test_a_whole_list_passes(self) -> None:
        result = self.source.validate(self.a_file(self.enough()))
        self.assertEqual([], result.problems)
        self.assertEqual(202, result.counts["legendaries"])
        self.assertEqual(56, result.counts["weapons"])
        self.assertEqual(132, result.counts["armors"])

    def test_too_few_of_any_kind_is_refused(self) -> None:
        rows = [r for r in self.enough() if r["type"] != "trinket"]
        problems = self.source.validate(self.a_file(rows)).problems
        self.assertTrue(any("trinket" in p for p in problems), problems)

    def test_a_first_or_second_generation_weapon_without_a_precursor_is_refused(self) -> None:
        rows = self.enough()
        rows[0] = {**rows[0], "generation": 1, "precursor_name": None, "precursor_id": None}
        problems = self.source.validate(self.a_file(rows)).problems
        self.assertTrue(any("generation 1 and has no precursor" in p for p in problems), problems)

    def test_a_third_generation_one_without_one_is_not(self) -> None:
        rows = self.enough()
        rows[0] = {**rows[0], "generation": 3, "precursor_name": None, "precursor_id": None}
        self.assertEqual([], self.source.validate(self.a_file(rows)).problems)

    def test_an_id_both_in_the_list_and_left_out_of_it_is_refused(self) -> None:
        rows = self.enough()
        path = self.a_file(rows, header={"armory_ids_that_are_not_equipment": [{"id": rows[0]["id"]}]})
        problems = self.source.validate(path).problems
        self.assertTrue(any("both in the list and left out" in p for p in problems), problems)

    def test_a_disagreement_with_the_addon_is_counted_and_named(self) -> None:
        rows = self.enough()
        rows[0] = {**rows[0], "precursor_in_the_recipe": False}
        result = self.source.validate(self.a_file(rows))
        self.assertEqual(1, result.counts["precursor the forge recipe does not take"])
        self.assertEqual([], result.problems, "a disagreement is worth knowing, not worth refusing")

    def test_what_changed_is_said_in_names(self) -> None:
        before = self.a_file(self.enough())
        after_rows = self.enough()[:-1] + [{"id": 9999, "name": "a new one", "type": "back"}]
        after = self.root / "after.jsonl"
        after.write_text(json.dumps({"_compass": {"endpoint": "wiki"}}) + "\n"
                         + "\n".join(json.dumps(r) for r in after_rows) + "\n", encoding="utf-8")
        said = " ".join(self.source.diff(before, after))
        self.assertIn("added: a new one", said)
        self.assertIn("gone: back 3", said)


class TheOldSourceIsGoneTests(unittest.TestCase):
    def test_it_is_retired_rather_than_left_failing_every_hour(self) -> None:
        from compass.pipeline import RETIRED

        self.assertIn("gw2efficiency-legendaries", RETIRED)

    def test_nothing_registers_it_any_more(self) -> None:
        from compass.sources import source_names

        self.assertNotIn("gw2efficiency-legendaries", source_names())
        self.assertIn("legendaries", source_names())

    def test_nor_do_the_settings(self) -> None:
        from gw2api.settings import KNOWN_REFERENCE_SOURCES, WEB_REFERENCE_SOURCES

        self.assertNotIn("gw2efficiency-legendaries", KNOWN_REFERENCE_SOURCES)
        self.assertIn("legendaries", KNOWN_REFERENCE_SOURCES)
        self.assertIn("legendaries", WEB_REFERENCE_SOURCES)

    def test_nothing_reads_the_file_it_left_behind(self) -> None:
        """It stays on disk as a record of what it said, and nothing loads it.

        The only place its name may still appear is the retirement list, which
        is what takes it out of the manifest.
        """
        said = (Path(__file__).resolve().parent.parent / "compass").rglob("*.py")
        offenders = [p.name for p in said
                     if p.name not in ("legendaries.py", "pipeline.py")
                     and "gw2efficiency-legendaries" in p.read_text(encoding="utf-8")]
        self.assertEqual([], offenders)

    def test_the_source_module_itself_is_gone(self) -> None:
        self.assertFalse((Path(__file__).resolve().parent.parent / "compass" / "sources" /
                          "gw2efficiency_legendaries.py").exists())


class WhatReadsTheListTests(unittest.TestCase):
    def test_the_walks_cross_check_reads_it(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "cli.py").read_text(
            encoding="utf-8")
        self.assertIn("from .sources.legendaries import load_legendaries", said)
        self.assertIn("python -m compass refresh legendaries", said)

    def test_load_legendaries_reads_the_new_folder(self) -> None:
        root = temp_root()
        path = root / "legendaries" / "legendaries.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"_compass": {"endpoint": "wiki"}}) + "\n"
                        + json.dumps({"id": 30698, "name": "The Bifrost"}) + "\n", encoding="utf-8")
        self.assertEqual([30698], [r["id"] for r in load_legendaries(root)])

    def test_and_says_nothing_before_it_has_been_built(self) -> None:
        self.assertEqual([], load_legendaries(temp_root()))

    def test_the_four_pages_are_named_in_one_place(self) -> None:
        self.assertEqual((WEAPON_TABLE, "Legendary armor", "Legendary trinket",
                          "Legendary back item"), PAGES)
        self.assertEqual({"armor", "trinket", "back"}, set(LIST_PAGES.values()))
        self.assertEqual({"weapon", "armor", "trinket", "back"}, set(EQUIPMENT.values()))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
