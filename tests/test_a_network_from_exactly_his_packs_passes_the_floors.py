"""Block 47, (a) (the block-46 report's Finding 3; the block-46 check's Findings 3 and 15): A WALKED NETWORK BUILT FROM
EXACTLY THE PACKS HIS BLISH FOLDERS LIST PASSES THE ROUTES' COUNT FLOORS, AS THE PACKS READ DOES SINCE BLOCK 46 (a).

The routes' contract asks at least 200 maps and 1,000,000 nodes.  The check measured that no single pack's deletion
crosses them, but Lady Elyssa with Lady Elyssa AP (about 850,000 nodes) or with Tekkit's All-in-One (about 700,000)
would - the network built without them refused at every pass and their trails kept in the way for good.  Now a network
built from a packs copy that is exactly the listed packs - every one read whole by the packs read AND by the build:
in the copy, opened, every trail file found, their ground in it - is never refused by the floors of its maps and nodes,
nor by their fall against the copy in use.  Every other floor and question stands: the waypoints' floor, the golden
questions, and a network from his walks alone (no pack read: a corrupt copy) is still refused.  On made packs and made
rows (never his).
"""

from __future__ import annotations

import json
import shutil
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from compass.pipeline import ReferenceStore, contract_problems

from tests.compass_support import make_settings, temp_root
from tests.test_the_packs_and_the_walked_network import a_pack


def _contracts_without_the_waypoints_floor() -> dict:
    """The contracts as they are, but the routes' waypoints floor at 0: a made reference holds no map data, so no
    waypoint - the other two floors are what these tests are about."""
    from compass.contracts import contract as contract_module

    made = contract_module.load_contracts()
    routes = made["routes"]
    made["routes"] = replace(routes, requires=tuple(replace(r, minimum=0) if r.name == "waypoints" else r
                                                    for r in routes.requires))
    return made


class TheFloorsSetAsideTests(unittest.TestCase):
    def test_only_the_named_floors_and_each_still_required(self) -> None:
        counts = {"maps": 3, "nodes": 900, "waypoints": 945, "markers": 0, "bytes": 1}
        self.assertEqual(["below the contract's floor: maps 3 of 200", "below the contract's floor: nodes 900 of "
                          "1,000,000"], contract_problems("routes", counts))
        self.assertEqual([], contract_problems("routes", counts, set_aside={"maps", "nodes"}))
        self.assertEqual(["below the contract's floor: waypoints 12 of 450"],
                         contract_problems("routes", dict(counts, waypoints=12), set_aside={"maps", "nodes"}),
                         "every other floor stands")
        missing = contract_problems("routes", {"maps": 3, "waypoints": 945}, set_aside={"maps", "nodes"})
        self.assertEqual(["the contract requires fields this does not have: nodes"], missing,
                         "a floor set aside is still required to be there")

    def test_the_networks_own_word(self) -> None:
        from compass.routes.source import RoutesSource

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        path = root / "routes.json"
        (root / "next").mkdir()
        (root / "next" / "1550.bin").write_bytes(b"made")
        said = {"maps": {"1550": {"nodes": 900, "waypoints": 6}}, "bytes": 4,
                "built from exactly his Blish folders list": ["Made.taco"]}
        path.write_text(json.dumps(said), encoding="utf-8")
        judged = RoutesSource().validate(path)
        self.assertEqual({"maps", "nodes"}, judged.floors_set_aside)
        self.assertTrue({"maps", "nodes", "bytes", "markers"} <= judged.notes, "nor their fall against the copy in use")
        self.assertNotIn("waypoints", judged.notes)
        path.write_text(json.dumps(dict(said, **{"built from exactly his Blish folders list": None})), encoding="utf-8")
        judged = RoutesSource().validate(path)
        self.assertEqual(set(), judged.floors_set_aside, "any other network meets every floor")
        self.assertEqual({"markers"}, judged.notes)


class TheNetworksFloorsTests(unittest.TestCase):
    """The packs source and the routes source with the contracts' floors on, the way the refresh job runs them: made
    packs sit far under the routes' floors (200 maps, 1,000,000 nodes, 450 waypoints)."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root, check_contracts=True)
        self.reference = Path(self.settings.reference.directory)
        self.packs = self.reference / "blish-packs"
        self.packs.mkdir(parents=True)
        a_pack(self.packs / "Made.taco", mtime=time.time() - 3600)
        a_pack(self.packs / "Other.taco", map_id=1551, mtime=time.time() - 3600)
        lists = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        lists.mkdir(parents=True)
        (lists / "packs-in-blish.json").write_text(json.dumps({
            "machine": "CHINO-DESKTOP", "written_at": "2026-10-03T12:00:00+00:00",
            "packs": {"Made.taco": [1, 1], "Other.taco": [1, 1]}}), encoding="utf-8")
        # His own walk on a third map, mount 0, a metre a second: the network from his walks alone.
        day = Path(self.settings.storage.state_directory) / "positions" / "2026-10-03.jsonl"
        day.parent.mkdir(parents=True)
        day.write_text("".join(json.dumps({"position": {
            "map_id": 1552, "x": float(k), "y": 5.0, "z": 0.0, "at": f"2026-10-03T12:00:{k:02d}+00:00",
            "machine": "CHINO-DESKTOP", "character": "Made", "mount": 0}}) + "\n" for k in range(40)), encoding="utf-8")

    def store(self) -> ReferenceStore:
        from compass.routes.source import BlishPacksSource, RoutesSource

        return ReferenceStore(self.settings, [RoutesSource(), BlishPacksSource()])

    def routes(self) -> dict:
        return json.loads((self.reference / "routes" / "routes.json").read_text(encoding="utf-8"))

    def routes_once(self, *, waypoints_floor: bool = True):  # noqa: ANN201
        if waypoints_floor:
            return self.store().refresh("routes", force=True)
        with mock.patch("compass.contracts.load_contracts", _contracts_without_the_waypoints_floor):
            return self.store().refresh("routes", force=True)

    def test_exactly_his_listed_packs_pass_the_floors_of_maps_and_nodes(self) -> None:
        self.assertEqual("adopted", self.store().refresh("blish-packs").action)
        outcome = self.routes_once()
        self.assertEqual("rejected", outcome.action)
        self.assertEqual("rejected as invalid: below the contract's floor: waypoints 0 of 450 (nothing loaded)",
                         outcome.message, "the maps and the nodes set aside; the waypoints' floor stands")
        outcome = self.routes_once(waypoints_floor=False)
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual(3, outcome.counts["maps"], "under the floor of 200")
        self.assertLess(outcome.counts["nodes"], 1_000_000)
        said = self.routes()
        self.assertEqual(["Made.taco", "Other.taco"], said["built from exactly his Blish folders list"])
        self.assertEqual({}, said["packs not read whole"])

    def test_a_read_from_before_any_list_meets_every_floor(self) -> None:
        self.store().refresh("blish-packs")
        packs = self.packs / "packs.json"
        packs.write_text(json.dumps(dict(json.loads(packs.read_text(encoding="utf-8")),
                                         **{"his Blish folders list": None})), encoding="utf-8")
        nodes = self.nodes_of_a_build()
        outcome = self.routes_once(waypoints_floor=False)
        self.assertEqual("rejected", outcome.action)
        self.assertEqual(f"rejected as invalid: below the contract's floor: maps 3 of 200; below the contract's floor: "
                         f"nodes {nodes:,} of 1,000,000 (nothing loaded)", outcome.message)

    def nodes_of_a_build(self) -> int:
        """The nodes the made packs and his made walk build into (the network's own count, built in scratch)."""
        from compass.routes.source import build_networks

        into = self.root / "counted"
        into.mkdir(exist_ok=True)
        return sum(int(m["nodes"]) for m in build_networks(self.settings, into)["maps"].values())

    def test_a_corrupt_copy_is_a_network_from_his_walks_alone_and_meets_the_floors(self) -> None:
        self.store().refresh("blish-packs")
        for name in ("Made.taco", "Other.taco"):
            (self.packs / name).write_bytes(b"not an archive any more")
        outcome = self.routes_once(waypoints_floor=False)
        self.assertEqual("rejected", outcome.action)
        self.assertTrue(outcome.message.startswith("rejected as invalid: below the contract's floor: maps 1 of 200; "
                                                   "below the contract's floor: nodes "), outcome.message)
        from compass.routes.source import build_networks

        made = build_networks(self.settings, self.root / "counted-corrupt")
        self.assertEqual(["1552"], sorted(made["maps"]), "his walk alone")
        self.assertIsNone(made["built from exactly his Blish folders list"])
        self.assertEqual({"Made.taco", "Other.taco"}, set(made["packs not read whole"]))
        self.assertIn("is not an archive Compass can open", made["packs not read whole"]["Made.taco"])

    def test_a_pack_missing_from_the_copy_meets_the_floors(self) -> None:
        self.store().refresh("blish-packs")
        (self.packs / "Other.taco").unlink()
        from compass.routes.source import build_networks

        made = build_networks(self.settings, self.root / "counted-missing")
        self.assertIsNone(made["built from exactly his Blish folders list"])
        self.assertEqual({"Other.taco": "not in the copy here"}, made["packs not read whole"])
        outcome = self.routes_once(waypoints_floor=False)
        self.assertEqual("rejected", outcome.action)
        self.assertIn("below the contract's floor: maps 2 of 200", outcome.message)

    def test_listed_packs_with_no_ground_are_not_his_packs_network(self) -> None:
        from compass.routes.source import build_networks, exactly_his_list

        self.store().refresh("blish-packs")
        packs = self.packs / "packs.json"
        said = json.loads(packs.read_text(encoding="utf-8"))
        self.assertEqual(["Made.taco", "Other.taco"], exactly_his_list(said))
        packs.write_text(json.dumps(dict(said, trails=[])), encoding="utf-8")       # every pack a pack of markers alone
        made = build_networks(self.settings, self.root / "counted-no-ground")
        self.assertEqual(["1552"], sorted(made["maps"]))
        self.assertIsNone(made["built from exactly his Blish folders list"], "a network from his walks alone")

    def test_exactly_his_list_and_every_other_read(self) -> None:
        from compass.routes.source import exactly_his_list

        packs = [{"name": "B.taco", "problems": []}, {"name": "A.taco", "problems": []}]
        self.assertEqual(["A.taco", "B.taco"], exactly_his_list({"packs": packs, "his Blish folders list": ["A.taco",
                                                                                                          "B.taco"]}))
        self.assertIsNone(exactly_his_list({"packs": packs, "his Blish folders list": None}), "no list")
        self.assertIsNone(exactly_his_list({"packs": packs, "his Blish folders list": []}), "a list held back")
        self.assertIsNone(exactly_his_list({"packs": packs, "his Blish folders list": ["A.taco", "B.taco", "C.taco"]}),
                          "half read: a pack listed and not read")
        self.assertIsNone(exactly_his_list({"packs": [dict(packs[0], problems=["x.trl: named by a trail, not in the "
                                                                                 "archive"]), packs[1]],
                                            "his Blish folders list": ["A.taco", "B.taco"]}), "one read with a problem")
        self.assertIsNone(exactly_his_list("not a read"))


if __name__ == "__main__":
    unittest.main()
