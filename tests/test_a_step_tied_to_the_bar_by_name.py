"""Block 48, (d) (THE list item 195; the facts prompts\\2026-10-04-overlay-9-facts.md, 195 and Findings 1): A PAGE STEP
TIED TO THE PAGE'S BAR BY NAME WHEN THE NUMBER AND THE FLIP SKILL MISS.

`Reference.slot_of` tied a step to the page's bar by skill number or by the bar skill's flip skill only.  Snow Crows'
page names Sword of Justice 9168 in its bar and 55027 in its opener (api-skills: four skills called "Sword of Justice" -
9168, 44846, 55027, 55019 - one icon), so the step's slot was "" and the add-on drew no key; the same for 23 steps in 9
builds (Well of Darkness, Well of Suffering, Grenade Kit).  Now the bar skill of the same NAME ties it, then a bar
skill whose flip has that name; the number and the flip still come first, and a name on no bar changes nothing.  The
build files are made again at the next read (MADE_BY 5).  On a made skills list (never his).
"""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from compass.rotations import build as build_module
from compass.rotations.skills import Reference

from tests.compass_support import temp_root

SKILLS = [
    # The page's bar of power-dragonhunter-radiance-longbow-greatsword: Purification; Procession of Blades, Sword of
    # Justice, Hallowed Ground; Dragon's Maw (api-skills' numbers).
    {"id": 9158, "name": "Purification", "slot": "Heal", "professions": ["Guardian"]},
    {"id": 30364, "name": "Procession of Blades", "slot": "Utility", "professions": ["Guardian"]},
    {"id": 9168, "name": "Sword of Justice", "slot": "Utility", "professions": ["Guardian"], "flip_skill": 44846},
    {"id": 44846, "name": "Sword of Justice", "slot": "Utility", "professions": ["Guardian"]},
    {"id": 55027, "name": "Sword of Justice", "slot": "Utility", "professions": ["Guardian"], "flip_skill": 55019},
    {"id": 55019, "name": "Sword of Justice", "slot": "Utility", "professions": ["Guardian"]},
    {"id": 9093, "name": "Hallowed Ground", "slot": "Utility", "professions": ["Guardian"]},
    {"id": 30783, "name": "Dragon's Maw", "slot": "Elite", "professions": ["Guardian"]},
    # A bar skill whose flip has a name another number carries (made): the flip's name ties it.
    {"id": 70001, "name": "Prepare a Made Trap", "slot": "Utility", "professions": ["Guardian"], "flip_skill": 70002},
    {"id": 70002, "name": "A Made Trap", "slot": "Utility", "professions": ["Guardian"]},
    {"id": 70003, "name": "A Made Trap", "slot": "Utility", "professions": ["Guardian"]},
    # A weapon skill, and a skill on no bar.
    {"id": 9112, "name": "Symbol of Energy", "slot": "Weapon_4", "weapon_type": "Longbow", "professions": ["Guardian"]},
    {"id": 70010, "name": "Nowhere on the Bar", "slot": "Utility", "professions": ["Guardian"]},
]
BAR = {"heal": 9158, "utilities": [30364, 9168, 9093], "elite": 30783}


class TheNameTiesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "api-skills").mkdir()
        (self.root / "api-skills" / "skills.jsonl").write_text("".join(json.dumps(s) + "\n" for s in SKILLS),
                                                                encoding="utf-8")
        (self.root / "api-professions").mkdir()
        (self.root / "api-professions" / "professions.jsonl").write_text(json.dumps({
            "id": "Guardian", "name": "Guardian", "skills": [],
            "weapons": {"Longbow": {"skills": [{"id": 9112, "slot": "Weapon_4"}]}}}) + "\n", encoding="utf-8")
        self.ref = Reference(self.root)

    def slot(self, skill_id: int, bar: dict = BAR) -> tuple[str, str]:
        return self.ref.slot_of(skill_id, profession="guardian", bar=bar, sets={"A": ("Longbow",)})

    def test_sword_of_justice_from_the_opener_gets_the_pages_utility2(self) -> None:
        self.assertEqual(("utility2", ""), self.slot(55027), "55027 by its name: the bar's 9168")
        self.assertEqual(("utility2", ""), self.slot(55019), "and 55027's own flip, by the same name")

    def test_the_number_and_the_flip_still_come_first(self) -> None:
        self.assertEqual(("utility2", ""), self.slot(9168))
        self.assertEqual(("utility2", ""), self.slot(44846), "9168's flip")
        self.assertEqual(("utility1", ""), self.slot(30364))
        self.assertEqual(("weapon4", "A"), self.slot(9112), "a weapon skill as before")

    def test_a_bar_skills_flip_by_its_name(self) -> None:
        bar = dict(BAR, utilities=[30364, 70001, 9093])
        self.assertEqual(("utility2", ""), self.slot(70002, bar), "the flip by its number, as before")
        self.assertEqual(("utility2", ""), self.slot(70003, bar), "another number of the flip's name")

    def test_a_name_on_no_bar_changes_nothing(self) -> None:
        self.assertEqual(("", ""), self.slot(70010))
        bar = dict(BAR, utilities=[30364, 9093])
        self.assertEqual(("", ""), self.slot(55027, bar), "no Sword of Justice on this bar: no slot, as before")

    def test_a_revenants_legends_by_name_too(self) -> None:
        bar = {"heal": 9158, "utilities": [30364, 9093], "elite": 30783,
               "legends": [{"heal": 9158, "utilities": [30364, 9093, 9168], "elite": 30783}]}
        self.assertEqual(("utility3", ""), self.slot(55027, bar))


class TheFilesAreMadeAgainTests(unittest.TestCase):
    def test_the_version_mark_moved(self) -> None:
        # 5 since block 48 (d); 6 since block 49 (the page's own words and the four sites' fields on every file).
        self.assertGreaterEqual(build_module.MADE_BY, 5, "every file made by older code is made again at the next pass")


if __name__ == "__main__":
    unittest.main()
