""""On" an open map, "in" an instance (block DR2, section 4).

The tab put "on" before every map's name but Mistlock Sanctuary's and Armistice Bastion's, so 30 story
instances read wrong - "Last seen 29 Sep 00:58 as Babyrasta on On the Threshold: Camp", "on Into the
Void" - and map 1150, which the game's list names "", read "on " and nothing.  Now the word comes from
the map's kind in the game's own list (reference/api-maps): "on" an open map ("Public"), "in" every
other kind, the two stay "in" whatever their kind says; a map with no name reads "map <id>".  The 30
names, their ids and kinds are the check's list (prompts/block-dr1-runs/check/f3-map-names.txt), read
from his api-maps of 15 September.
"""

from __future__ import annotations

import json
import unittest

from compass.karma import sources
from compass.karma.study import Study
from compass.screens import returns

from tests.compass_support import temp_root
from tests.test_the_study_rules import AWorld, SANDSWEPT, T0

#: The check's 30 story instances whose names read wrong after "on", every id of each.
THIRTY = {
    "After the Storm": (532, 533), "Among the Kodan": (427,), "Behind Enemy Lines": (1378,),
    "Beneath a Cold Moon": (525,), "Beneath the Canopy: Command Complex": (1606,),
    "Beneath the Canopy: Foothold Bivouac": (1591,), "Beneath the Waves": (534,),
    "From the Ashes—The Deadeye": (1300,), "In Snaff's Footsteps": (574,), "In the Ruins": (259, 260),
    "Into the Labyrinth": (1021,), "Into the Mists": (400,), "Into the Obscure: Bastion of the Obscure": (1504,),
    "Into the Obscure: The Wizard's Tower": (1516,),
    "Into the Valley of Shadow: Alliance Staging Ground": (1580,),
    "Into the Valley of Shadow: Valley of Agony": (1579,), "Into the Woods": (185,), "On Red Alert": (701,),
    "On the Case: Excavation Yard": (1488,), "On the Mend": (226,), "On the Sly: Sanctum Harbor": (1602,),
    "On the Threshold: Camp": (1613, 1614), "Out of the Skies": (388,), "Through the Looking Glass": (751, 778),
    "Through the Veil": (393, 401), "To Kill a God": (1234,), "To the Core": (730,),
    "Under Pressure: Ordnance Depot": (1631,), "Under Siege": (714,), "Within Your Grasp: Ritual Grounds": (1617,),
}
#: The open maps the five approved pages name, and a few of every other kind.
OPEN = {1271: "Sandswept Isles", 1288: "Domain of Kourna", 1178: "Bitterfrost Frontier", 1330: "Grothmar Valley",
        1343: "Bjora Marches", 1452: "Janthir Syntri", 53: "Sparkfly Fen", 1490: "Inner Nayos", 1517: "Amnytas",
        34: "Caledon Forest", 1509: "Wayfarer Foothills", 1316: "Shipwreck Strand"}
OTHER = [(38, "Eternal Battlegrounds", "Center"), (1099, "Red Desert Borderlands", "RedHome"),
         (350, "Heart of the Mists", "Pvp"), (1206, "Mistlock Sanctuary", "Public"),
         (1315, "Armistice Bastion", "Unknown"), (1150, "", "Public")]


def a_reference():  # noqa: ANN201
    root = temp_root() / "reference"
    (root / "api-maps").mkdir(parents=True)
    rows = [{"id": i, "name": n, "type": "Instance"} for n, ids in THIRTY.items() for i in ids]
    rows += [{"id": i, "name": n, "type": "Public"} for i, n in OPEN.items()]
    rows += [{"id": i, "name": n, "type": t} for i, n, t in OTHER]
    (root / "api-maps" / "maps.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    reference = sources.Reference(root)
    reference.refresh()
    return reference


class TheWordComesFromTheMapsKind(unittest.TestCase):
    def setUp(self) -> None:
        world = AWorld()
        self.study = Study(sources.Positions(world.state), sources.Karma(world.master), sources.Drops([], None),
                           a_reference())

    def test_every_one_of_the_thirty_reads_in(self) -> None:
        said = {name: {self.study.at_map(i) for i in ids} for name, ids in THIRTY.items()}
        self.assertEqual(30, len(said))
        self.assertEqual({name: {f"in {name}"} for name in THIRTY}, said)

    def test_an_open_map_reads_on_and_every_other_kind_in(self) -> None:
        self.assertEqual([f"on {n}" for n in OPEN.values()], [self.study.at_map(i) for i in OPEN])
        self.assertEqual(["in Eternal Battlegrounds", "in Red Desert Borderlands", "in Heart of the Mists",
                          "in Mistlock Sanctuary", "in Armistice Bastion", "on map 1150"],
                         [self.study.at_map(i) for i, _n, _t in OTHER],
                         "the two stay in whatever their kind says; a map with no name reads map 1150")
        self.assertEqual("in map 99999", self.study.at_map(99999), "a map the list does not have is no open map")

    def test_a_fight_on_two_kinds_of_map(self) -> None:
        self.assertEqual("on Caledon Forest and Sparkfly Fen", self.study.maps_phrase([34, 53]))
        self.assertEqual("on Caledon Forest and in Into the Woods", self.study.maps_phrase([34, 185]))


class ThePagesWords(unittest.TestCase):
    def test_not_in_the_game_last_seen_in_an_instance(self) -> None:
        world = AWorld()
        world.be("Babyrasta", 1613, T0, T0 + 60)
        study = world.study()
        study.reference = a_reference()
        said = returns.top(study, T0 + 3 * 3600)
        self.assertEqual("out", said["state"])
        self.assertTrue(said["line"].endswith(" as Babyrasta in On the Threshold: Camp."), said["line"])

    def test_the_map_line_and_the_last_run_on_an_open_map(self) -> None:
        world = AWorld()
        world.be("Ana", SANDSWEPT, T0, T0 + 600)
        study = world.study()
        study.reference = a_reference()
        self.assertEqual("You are Ana on Sandswept Isles. This map drops {KR}.",
                         returns.the_map_line("Ana", study.at_map(SANDSWEPT), True))
