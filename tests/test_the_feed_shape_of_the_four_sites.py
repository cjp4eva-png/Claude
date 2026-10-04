"""THE FEED SHAPE (block 49, section 4; shared with the add-on's overlay 10 word for word).

rotation.choices / rotation.choices_wvw: {"slug", "name", "site", "mode", "specialisation", "low_intensity", "updated",
"apm", "ready", "says", "words"}; rotation.kind "loop" | "priority"; for "priority": rotation.opener, rotation.priority
and rotation.words "use these off cooldown, in this order"; for "loop": precast and loop as before.  On a made
builds.json and made build files (never a site's own text).
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.everywhere import USE_OFF_COOLDOWN
from compass.rotations import build_path, builds_path
from compass.rotations.feed import RotationPart
from compass.rotations.sites import entry, make_file, step
from compass.rotations.skills import Reference

from tests.compass_support import make_settings, temp_root
from tests.test_rotations import REFERENCE

SHAPE = ["slug", "name", "site", "mode", "specialisation", "low_intensity", "updated", "apm", "ready", "says", "words"]
BAR = {"heal": 13021, "utilities": [13037, 13093, 13028], "elite": 13082}


class TheFeedShape(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        ref = Reference(REFERENCE)
        made = entry(site="aw2.help", slug="aw2-made", url="https://made.example/a", name="Made Staff [pDPS]",
                     mode="raid", profession="thief", specialisation="Daredevil", updated="2026-01-02, Balance: 2026-01",
                     low_intensity=True, apm=20, bar=BAR, weapons=[["Staff"]])
        priority = make_file(made, kind="priority",
                             opener=[step(ref, 13082, profession="thief", bar=BAR, sets={"A": ("Staff",)}, part="opener")],
                             steps=[step(ref, s, profession="thief", bar=BAR, sets={"A": ("Staff",)})
                                    for s in (30775, 29911, 13037)], read_at="t", game_build=1)
        loop = make_file(dict(made, slug="metabattle-made", site="MetaBattle", low_intensity=False), kind="loop",
                         opener=[step(ref, 13082, profession="thief", bar=BAR, sets={}, part="opener")],
                         steps=[step(ref, s, profession="thief", bar=BAR, sets={}) for s in (30520, -1, 30597)],
                         read_at="t", game_build=1)
        for document in (priority, loop):
            path = build_path(self.reference, "thief", document["slug"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(document), encoding="utf-8")
        choice = {"slug": "aw2-made", "name": "Made Staff [pDPS]", "profession": "thief", "site": "aw2.help",
                  "mode": "raid", "specialisation": "Daredevil", "low_intensity": True,
                  "updated": "2026-01-02, Balance: 2026-01", "apm": 20, "ready": True, "says": "",
                  "words": "Made Staff [pDPS] · aw2.help · 2026-01-02, Balance: 2026-01 · 20 apm"}
        loop_choice = dict(choice, slug="metabattle-made", site="MetaBattle", low_intensity=False, apm=None,
                           words="Made Staff [pDPS] · MetaBattle · 2026-01-02, Balance: 2026-01")
        wvw = dict(choice, slug="guildjen-wvw", site="GuildJen", mode="wvw", ready=False, apm=None,
                   says="no rotation Compass can read: made", low_intensity=False,
                   words="Made · GuildJen · no rotation Compass can read")
        builds_path(self.reference).write_text(json.dumps({"characters": [
            {"character": "Made Thief", "profession": "Thief", "bar": BAR, "sets": {"A": ["Staff"]},
             "choices": [choice, loop_choice], "choices_wvw": [wvw], "pick": None}], "builds": {}}), encoding="utf-8")

    def answer(self, pick: str | None) -> dict:
        overlay = self.root / "addon"
        overlay.mkdir(exist_ok=True)
        (overlay / "overlay.json").write_text(json.dumps({"rotation_picks": {"Made Thief": pick} if pick else {}}),
                                              encoding="utf-8")
        feed = SimpleNamespace(state=SimpleNamespace(settings=self.settings, graph=None),
                               icons=SimpleNamespace(fetch=None, data_uri=lambda *a, **k: None), log=None)
        with mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(overlay)}):
            return RotationPart(feed).answer("Made Thief")

    def test_every_entry_in_the_shape_and_the_wvw_builds_apart(self) -> None:
        said = self.answer(None)
        self.assertEqual([SHAPE, SHAPE], [list(c) for c in said["choices"]])
        self.assertEqual([SHAPE], [list(c) for c in said["choices_wvw"]])
        self.assertEqual({"slug": "aw2-made", "name": "Made Staff [pDPS]", "site": "aw2.help", "mode": "raid",
                          "specialisation": "Daredevil", "low_intensity": True,
                          "updated": "2026-01-02, Balance: 2026-01", "apm": 20, "ready": True, "says": "",
                          "words": "Made Staff [pDPS] · aw2.help · 2026-01-02, Balance: 2026-01 · 20 apm"},
                         said["choices"][0])
        self.assertEqual(("guildjen-wvw", "wvw", False), (said["choices_wvw"][0]["slug"], said["choices_wvw"][0]["mode"],
                                                          said["choices_wvw"][0]["ready"]))
        self.assertEqual("no rotation from Compass yet: pick a build", said["reason"])

    def test_a_priority_pick(self) -> None:
        said = self.answer("aw2-made")
        self.assertEqual(("priority", USE_OFF_COOLDOWN), (said["kind"], said["words"]))
        self.assertEqual("use these off cooldown, in this order", said["words"])
        self.assertEqual([13082], [s["skill_id"] for s in said["opener"]])
        self.assertEqual([30775, 29911, 13037], [s["skill_id"] for s in said["priority"]])
        self.assertEqual(["skill_id", "name", "slot", "set", "ms", "duration", "note"], list(said["priority"][0]))
        self.assertEqual(("weapon4", "utility1"), (said["priority"][0]["slot"], said["priority"][2]["slot"]))
        self.assertEqual(([], []), (said["precast"], said["loop"]), "a priority is never a loop")
        self.assertEqual(("aw2.help", "priority"), (said["build"]["site"], said["build"]["kind"]))

    def test_a_loop_pick_as_before(self) -> None:
        said = self.answer("metabattle-made")
        self.assertEqual("loop", said["kind"])
        self.assertEqual([13082], [s["skill_id"] for s in said["precast"]])
        self.assertEqual([30520, -1, 30597], [s["skill_id"] for s in said["loop"]])
        self.assertEqual("swap", said["loop"][1]["slot"])
        self.assertNotIn("priority", said)
        self.assertNotIn("words", said)

    def test_a_pick_among_the_wvw_builds_with_no_rotation_says_why(self) -> None:
        said = self.answer("guildjen-wvw")
        self.assertIsNone(said["build"])
        self.assertEqual("no rotation Compass can read: made", said["reason"])

    def test_a_builds_json_of_before_reads_as_before(self) -> None:
        """Block 48's builds.json (no site, no words): every entry still in the shape, kind "loop"."""
        builds_path(self.reference).write_text(json.dumps({"characters": [
            {"character": "Made Thief", "profession": "Thief", "choices": [
                {"slug": "made-old", "name": "Condition Made - Spear", "profession": "thief"}], "pick": None}],
            "builds": {"made-old": {"slug": "made-old", "file": None, "cannot_read": "made reason"}}}), encoding="utf-8")
        said = self.answer(None)
        self.assertEqual(SHAPE, list(said["choices"][0]))
        self.assertEqual(("Snow Crows", "raid", False, "Compass cannot read this build's page: made reason",
                          "Condition Made - Spear · Snow Crows · no rotation Compass can read"),
                         tuple(said["choices"][0][k] for k in ("site", "mode", "ready", "says", "words")))
        self.assertEqual(("loop", []), (said["kind"], said["choices_wvw"]))


if __name__ == "__main__":
    unittest.main()
