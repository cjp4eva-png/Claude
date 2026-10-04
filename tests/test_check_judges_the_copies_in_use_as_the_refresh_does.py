"""Block 48, (a) (the block-47 report's Finding 1): `python -m compass check` JUDGES THE COPIES IN USE AS THE REFRESH
DOES.

Since block 46 (a) and block 47 (a) the refresh accepts a packs read of exactly his listed packs, every one read whole,
under the packs' count floors, and the network built from it under the routes' count floors (maps, nodes) - but
`check` still measured the copies in use against the same floors: with Lady Elyssa and Lady Elyssa AP gone it printed
"[fail] blish-packs: contract NOT satisfied - 2 short: trail_files 4,453 of 5,000; markers 2,006 of 3,000" and
"[fail] routes: contract NOT satisfied - 1 short: nodes 882,567 of 1,000,000" while nothing was refused.  Now `check`
sets the count floors aside under the refresh's own condition, and its line says so in the design's words; every other
check stands (a count still required to be there; the routes' waypoints' floor); with no list from any PC the lines are
as they were.  On made files and made packs (never his).
"""

from __future__ import annotations

import json
import shutil
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from compass.cli import OK, BAD, _contract_line, contract_verdict
from compass.routes.source import (PACKS_FLOORS_SET_ASIDE, ROUTES_FLOORS_SET_ASIDE, floors_set_aside_in_use)

from tests.compass_support import make_settings, temp_root
from tests.test_the_packs_and_the_walked_network import a_pack

#: The two copies in use after Lady Elyssa and Lady Elyssa AP left (the block-47 check's (a) run): the packs read at
#: 16 and the network built from it.
PACKS_AT_16 = {"packs": 16, "trails": 7985, "trail_files": 4453, "maps": 270, "markers": 2006}
ROUTES_AT_210 = {"maps": 210, "nodes": 882567, "waypoints": 889, "markers": 2006, "bytes": 4367914}
LISTED = [f"Pack{n:02d}.taco" for n in range(16)]


def _packs_json(reference: Path, *, listed: list[str] | None, packs: list[str], problems: dict | None = None) -> None:
    folder = reference / "blish-packs"
    folder.mkdir(parents=True, exist_ok=True)
    said = {"read_at": "2026-10-03T21:53:00+00:00", "his Blish folders list": listed, "taken out this time": [],
            "packs": [{"name": name, "problems": (problems or {}).get(name, [])} for name in packs],
            "trails": [], "markers": []}
    (folder / "packs.json").write_text(json.dumps(said), encoding="utf-8")


def _routes_json(reference: Path, *, listed: list[str] | None) -> None:
    folder = reference / "routes"
    folder.mkdir(parents=True, exist_ok=True)
    said = {"built_at": "2026-10-03T21:54:00+00:00", "maps": {}, "bytes": 0,
            "built from exactly his Blish folders list": listed, "packs not read whole": {}}
    (folder / "routes.json").write_text(json.dumps(said), encoding="utf-8")


class TheRuleTests(unittest.TestCase):
    """``floors_set_aside_in_use``: the refresh's condition, read off the copy in use."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.reference = self.root / "reference"

    def test_exactly_his_listed_packs_every_one_whole(self) -> None:
        _packs_json(self.reference, listed=LISTED, packs=list(reversed(LISTED)))
        aside, words = floors_set_aside_in_use("blish-packs", self.reference)
        self.assertEqual({"packs", "trails", "trail_files", "maps", "markers"}, set(aside), "every count floor")
        self.assertEqual("the count floors set aside: the copy is exactly the packs his Blish folders list, every one "
                         "read whole", words, "the design's words")

    def test_any_other_packs_copy_meets_every_floor(self) -> None:
        for listed, packs, problems, why in (
                (None, LISTED, None, "a read from before any list, or a list held back"),
                (LISTED[:15], LISTED, None, "a pack the list does not name"),
                (LISTED, LISTED[:15], None, "a listed pack not read"),
                (LISTED, LISTED, {LISTED[3]: ["Pack03.taco is not an archive Compass can open"]},
                 "a pack not read whole")):
            _packs_json(self.reference, listed=listed, packs=packs, problems=problems)
            self.assertEqual((frozenset(), ""), floors_set_aside_in_use("blish-packs", self.reference), why)

    def test_the_network_built_from_exactly_his_list(self) -> None:
        _routes_json(self.reference, listed=LISTED)
        aside, words = floors_set_aside_in_use("routes", self.reference)
        self.assertEqual({"maps", "nodes"}, set(aside), "the waypoints' floor stands")
        self.assertEqual("the count floors set aside: built from exactly the packs his Blish folders list", words)
        _routes_json(self.reference, listed=None)
        self.assertEqual((frozenset(), ""), floors_set_aside_in_use("routes", self.reference),
                         "a network from a copy before any list, or not read whole by the build, or his walks alone")

    def test_nothing_there_or_another_dataset(self) -> None:
        self.assertEqual((frozenset(), ""), floors_set_aside_in_use("blish-packs", self.reference))
        self.assertEqual((frozenset(), ""), floors_set_aside_in_use("routes", self.reference))
        (self.reference / "routes").mkdir(parents=True)
        (self.reference / "routes" / "routes.json").write_text("not json", encoding="utf-8")
        self.assertEqual((frozenset(), ""), floors_set_aside_in_use("routes", self.reference))
        self.assertEqual((frozenset(), ""), floors_set_aside_in_use("api-items", self.reference))


class TheCheckLineTests(unittest.TestCase):
    """`check`'s contract line for the two copies in use (cli._contract_line and contract_verdict, as cmd_check runs
    them)."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.reference = self.root / "reference"

    def line(self, dataset: str, counts: dict) -> tuple[str, str]:
        return contract_verdict(dataset, counts, _contract_line(dataset, counts, "2026-10-03", self.reference),
                                self.reference)

    def test_both_lines_after_his_two_packs_left(self) -> None:
        _packs_json(self.reference, listed=LISTED, packs=LISTED)
        _routes_json(self.reference, listed=LISTED)
        self.assertEqual((OK, "contract satisfied (4 checked; the count floors set aside: the copy is exactly the packs "
                              "his Blish folders list, every one read whole)"), self.line("blish-packs", PACKS_AT_16))
        self.assertEqual((OK, "contract satisfied (3 checked; the count floors set aside: built from exactly the packs "
                              "his Blish folders list)"), self.line("routes", ROUTES_AT_210))

    def test_with_no_list_from_any_pc_the_lines_are_as_they_were(self) -> None:
        _packs_json(self.reference, listed=None, packs=LISTED)
        _routes_json(self.reference, listed=None)
        self.assertEqual((BAD, "contract NOT satisfied - 2 short: trail_files 4,453 of 5,000; markers 2,006 of 3,000"),
                         self.line("blish-packs", PACKS_AT_16))
        self.assertEqual((BAD, "contract NOT satisfied - 1 short: nodes 882,567 of 1,000,000"),
                         self.line("routes", ROUTES_AT_210))
        full = {"packs": 18, "trails": 14563, "trail_files": 10817, "maps": 459, "markers": 6741}
        self.assertEqual((OK, "contract satisfied (4 checked)"), self.line("blish-packs", full), "today's line")
        self.assertEqual((OK, "contract satisfied (3 checked)"),
                         self.line("routes", {"maps": 406, "nodes": 2197119, "waypoints": 945}))

    def test_every_other_check_stands(self) -> None:
        _packs_json(self.reference, listed=LISTED, packs=LISTED)
        _routes_json(self.reference, listed=LISTED)
        self.assertEqual((BAD, "contract NOT satisfied - 1 short: waypoints 12 of 450"),
                         self.line("routes", dict(ROUTES_AT_210, waypoints=12)), "the waypoints' floor stands")
        self.assertEqual((BAD, "contract NOT satisfied - 1 missing: nodes"),
                         self.line("routes", {"maps": 210, "waypoints": 889}), "a count set aside is still required")
        self.assertEqual((BAD, "contract NOT satisfied - 1 missing: markers"),
                         self.line("blish-packs", {k: v for k, v in PACKS_AT_16.items() if k != "markers"}))

    def test_without_the_reference_folder_the_line_is_as_it_was(self) -> None:
        _packs_json(self.reference, listed=LISTED, packs=LISTED)
        self.assertEqual("contract NOT satisfied - 2 short: trail_files 4,453 of 5,000; markers 2,006 of 3,000",
                         _contract_line("blish-packs", PACKS_AT_16, "2026-10-03"))


def _contracts_without_the_waypoints_floor() -> dict:
    """The contracts as they are, but the routes' waypoints floor at 0: a made reference holds no map data."""
    from compass.contracts import contract as contract_module

    made = contract_module.load_contracts()
    routes = made["routes"]
    made["routes"] = replace(routes, requires=tuple(replace(r, minimum=0) if r.name == "waypoints" else r
                                                    for r in routes.requires))
    return made


class TheRefreshAndTheCheckAgreeTests(unittest.TestCase):
    """End to end on made packs, far under every floor: what the refresh accepted, `check` passes - its counts taken
    from the manifest as cmd_check takes them."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root, check_contracts=True)
        self.reference = Path(self.settings.reference.directory)
        packs = self.reference / "blish-packs"
        packs.mkdir(parents=True)
        a_pack(packs / "Made.taco", mtime=time.time() - 3600)
        a_pack(packs / "Other.taco", map_id=1551, mtime=time.time() - 3600)
        self.lists = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        self.lists.mkdir(parents=True)

    def listed(self, names: list[str]) -> None:
        (self.lists / "packs-in-blish.json").write_text(json.dumps({
            "machine": "CHINO-DESKTOP", "written_at": "2026-10-03T12:00:00+00:00",
            "packs": {name: [1, 1] for name in names}}), encoding="utf-8")

    def store(self):  # noqa: ANN201
        from compass.pipeline import ReferenceStore
        from compass.routes.source import BlishPacksSource, RoutesSource

        return ReferenceStore(self.settings, [RoutesSource(), BlishPacksSource()])

    def check_line(self, dataset: str) -> tuple[str, str]:
        from compass.contracts import load_contracts, measure

        rows = {row["source"]: row for row in self.store().status_rows()}
        counts = measure(load_contracts()[dataset], rows=rows, reference_dir=self.reference)
        return contract_verdict(dataset, counts, _contract_line(dataset, counts, rows[dataset].get("fetched_at") or "",
                                                                self.reference), self.reference)

    def test_what_the_refresh_accepted_check_passes(self) -> None:
        self.listed(["Made.taco", "Other.taco"])
        self.assertEqual("adopted", self.store().refresh("blish-packs").action)
        self.assertEqual((OK, f"contract satisfied (4 checked; {PACKS_FLOORS_SET_ASIDE})"), self.check_line("blish-packs"))
        with mock.patch("compass.contracts.load_contracts", _contracts_without_the_waypoints_floor):
            outcome = self.store().refresh("routes", force=True)
            self.assertEqual("adopted", outcome.action, outcome.message)
            self.assertEqual((OK, f"contract satisfied (3 checked; {ROUTES_FLOORS_SET_ASIDE})"), self.check_line("routes"))


if __name__ == "__main__":
    unittest.main()
