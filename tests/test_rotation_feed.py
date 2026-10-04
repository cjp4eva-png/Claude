"""The overlay feed's "rotation" (rotation 1, section 2): the build HE PICKED for the character the game says he is
on - his pick decides, never the match (block 42, section 2(b); his 167) - its precast and its loop with each step's
key slot and ms, the food and the utility with how many he holds; always his pick list, the builds his bar matches
first; and with no pick, no strip: "no rotation from Compass yet: pick a build".  His pick is read from the add-on's
own settings file (or builds.json's, where the game runs on the recording PC).
On the samples of tests/test_rotations.py (never the network).
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.everywhere import (HOLDINGS_NOT_READ, NONE_HELD, NOT_IN_THE_CHARACTERS_RECORD, PICK_A_BUILD,
                               ROTATION_NOT_READ_YET)
from compass.rotations import build as build_module
from compass.rotations import builds_path, build_path, match
from compass.rotations.feed import RotationPart
from compass.rotations.skills import Reference

from tests.compass_support import make_settings, temp_root
from tests.test_rotations import REFERENCE, SLUG, antiquary_record, deadeye_record, parsed


class TheFeedsRotation(unittest.TestCase):
    """The overlay answer's "rotation", on a made builds.json and the build file the pass makes."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        row, page, log, rows = parsed()
        document, _ = build_module.make(row, page, log, Reference(REFERENCE), read_at="t", game_build=207970)
        path = build_path(self.reference, "thief", SLUG)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        answered = match.match([antiquary_record(), deadeye_record()], rows, Reference(REFERENCE))
        builds_path(self.reference).write_text(json.dumps({
            "characters": answered, "builds": {SLUG: {"slug": SLUG, "file": f"thief/{SLUG}.json"}}}), encoding="utf-8")

    def feed(self, held: dict | None) -> SimpleNamespace:
        from compass.overlay import Icons

        items = {91878: SimpleNamespace(id=91878, name="Cilantro and Cured Meat Flatbread", rarity="Ascended", icon=""),
                 9476: SimpleNamespace(id=9476, name="Master Tuning Crystal", rarity="Fine", icon="")}
        account = None
        if held is not None:
            holdings = {item: SimpleNamespace(total=sum(places.values()), by_location=places) for item, places in held.items()}
            account = SimpleNamespace(loaded=True, holdings=holdings)
        graph = SimpleNamespace(reference=SimpleNamespace(items=items), account=account)
        state = SimpleNamespace(settings=self.settings, graph=graph)
        return SimpleNamespace(state=state, icons=Icons(self.root / "icons", None), log=None)

    def pick(self, character: str, slug: str) -> None:
        """His pick as builds.json carries it where the game runs on the recording PC."""
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        for entry in said["characters"]:
            if entry["character"] == character:
                entry["pick"] = slug
        builds_path(self.reference).write_text(json.dumps(said), encoding="utf-8")

    def test_no_pick_no_strip_and_the_list_the_likeliest_first(self) -> None:
        """Block 42, section 2(b): his bar matches the Antiquary build, and still no rotation until he picks one."""
        said = RotationPart(self.feed({91878: {"shared": 25}})).answer("Seianyx")
        self.assertIsNone(said["build"])
        self.assertEqual(PICK_A_BUILD, said["reason"])
        self.assertEqual("no rotation from Compass yet: pick a build", said["reason"])
        self.assertEqual(([], []), (said["loop"], said["precast"]))
        self.assertEqual((SLUG, True), (said["choices"][0]["slug"], said["choices"][0]["ready"]))
        self.assertGreater(len(said["choices"]), 1, "every build of his elite specialisation, none left out")
        self.assertTrue(all(c["ready"] is False for c in said["choices"][1:]), "only the likeliest is read")

    def test_his_pick_gives_the_build_its_loop_and_his_counts(self) -> None:
        self.pick("Seianyx", SLUG)
        said = RotationPart(self.feed({91878: {"shared": 25}})).answer("Seianyx")
        self.assertEqual("Condition Antiquary - Spear", said["build"]["name"])
        self.assertTrue(said["build"]["picked"])
        self.assertEqual("", said["reason"])
        self.assertEqual(SLUG, said["choices"][0]["slug"], "the list rides along, in its order")
        self.assertEqual(12345, said["build"]["dps"])
        self.assertEqual(10, len(said["loop"]))
        self.assertEqual({"skill_id": 73041, "name": "Mantis Sting", "slot": "weapon2", "set": "A", "ms": 0,
                          "duration": 400, "note": ""}, said["loop"][0])
        self.assertEqual(6, len(said["precast"]))
        self.assertEqual(("you hold 25", "in the shared inventory slots"), (said["food"]["words"], said["food"]["where"]))
        self.assertEqual((0, NONE_HELD), (said["utility"]["held"], said["utility"]["words"]))
        self.assertNotIn("price", json.dumps(said))

    def test_each_step_slotted_on_his_own_bar(self) -> None:
        self.pick("Seianyx", SLUG)
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        for character in said["characters"]:
            if character["character"] == "Seianyx":
                # His bar: Prepare Thousand Needles in the third utility slot, not the page's second.
                character["bar"]["utilities"] = [13037, 13028, 13026]
        builds_path(self.reference).write_text(json.dumps(said), encoding="utf-8")
        answer = RotationPart(self.feed({})).answer("Seianyx")
        needles = next(s for s in answer["precast"] if s["skill_id"] == 13026)
        self.assertEqual("utility3", needles["slot"])

    def test_holdings_not_read_are_never_none(self) -> None:
        self.pick("Seianyx", SLUG)
        said = RotationPart(self.feed(None)).answer("Seianyx")
        self.assertEqual((None, HOLDINGS_NOT_READ), (said["food"]["held"], said["food"]["words"]))

    def test_no_match_no_pick_the_same_sentence_and_the_list(self) -> None:
        said = RotationPart(self.feed({})).answer("El Chavo")
        self.assertIsNone(said["build"])
        self.assertEqual(PICK_A_BUILD, said["reason"])
        self.assertTrue(said["choices"])
        # Every build of his profession since block 49: the one read is the Antiquary build, no Deadeye one.
        self.assertEqual([SLUG], [c["slug"] for c in said["choices"] if c["ready"]])
        # builds.json still says why no build is first on his list.
        entry = next(c for c in json.loads(builds_path(self.reference).read_text(encoding="utf-8"))["characters"]
                     if c["character"] == "El Chavo")
        self.assertEqual("no benchmark build matches El Chavo's bar: Thief, Deadeye, Pistol & Pistol / Shortbow",
                         entry["sentence"])

    def test_his_pick_from_the_add_ons_folder(self) -> None:
        folder = self.root / "docs" / "Guild Wars 2" / "addons" / "compass-overlay"
        folder.mkdir(parents=True)
        (folder / "overlay.json").write_text(json.dumps({"rotation_picks": {"El Chavo": "made-p-deadeye-axe"}}),
                                             encoding="utf-8")
        with mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(folder), "COMPASS_PATHS_ONLY_UNDER": str(self.root)}):
            said = RotationPart(self.feed({})).answer("El Chavo")
        self.assertEqual(ROTATION_NOT_READ_YET.format(build="Power Deadeye - Axe & Dagger / Pistol"), said["reason"])

    def test_his_pick_from_the_add_ons_folder_for_a_character_whose_bar_matches(self) -> None:
        folder = self.root / "docs" / "Guild Wars 2" / "addons" / "compass-overlay"
        folder.mkdir(parents=True)
        (folder / "overlay.json").write_text(json.dumps({"rotation_picks": {"Seianyx": SLUG}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(folder), "COMPASS_PATHS_ONLY_UNDER": str(self.root)}):
            said = RotationPart(self.feed({})).answer("Seianyx")
        self.assertEqual(("Condition Antiquary - Spear", True), (said["build"]["name"], said["build"]["picked"]))

    def test_a_character_not_in_the_record(self) -> None:
        said = RotationPart(self.feed({})).answer("Nobody")
        self.assertEqual(NOT_IN_THE_CHARACTERS_RECORD.format(name="Nobody"), said["reason"])

    def test_no_game_here_no_rotation(self) -> None:
        self.assertIsNone(RotationPart(self.feed({})).answer(""))


if __name__ == "__main__":
    unittest.main()
