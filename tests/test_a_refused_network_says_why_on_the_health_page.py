"""Block 48, (c) (the block-47 check's T34 and Finding 5): A REFUSED NETWORK SAYS WHY ON THE HEALTH PAGE.

When a network built after a packs read is refused (the check's T34: an archive missing from Compass's copy between the
read and the build - "nodes 882,520 of 1,000,000", the build naming "shinystrails.taco": "not in the copy here"), the
health page showed only "72 of 73 current" in red and the refusal repeated every hourly pass; the reason lived in the
refresh log alone.  Now the refresh row's routes line says, while a refused build stands, "the network built at <time>
was refused: <the refusal's reason as the log writes it>; the network in use stays (<its maps> maps, built <its
time>)", and it is gone when a build is accepted.  On made files and made packs (never his).
"""

from __future__ import annotations

import json
import shutil
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from compass import health

from tests.compass_support import make_settings, temp_root
from tests.test_the_packs_and_the_walked_network import a_pack
from tests.test_the_refresh_row_names_its_sources import a_manifest, the_row
from tests.test_the_way_in_words_and_on_the_health_page import local, the_routes

BUILT = "2026-10-03T21:58:00+00:00"
REFUSED_AT = "2026-10-03T22:00:00+00:00"
REASON = "rejected as invalid: below the contract's floor: nodes 882,520 of 1,000,000"


def refused(how: str = "refused", reason: str = REASON) -> dict:
    return {"status": "stale", "failure_reason": reason, "failed_at": REFUSED_AT,
            "failed_under": {"game_build": 208039, "builder_version": 3, "how": how}}


class TheWordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        the_routes(self.settings, built_at=BUILT, maps=406, size=10_366_907)

    def test_while_a_refused_build_stands(self) -> None:
        a_manifest(self.settings, routes=refused())
        self.assertEqual(f"routes: the network built at {local(REFUSED_AT)} was refused: below the contract's floor: "
                         f"nodes 882,520 of 1,000,000; the network in use stays (406 maps, built {local(BUILT)})",
                         health._routes_words(self.settings))

    def test_gone_when_a_build_is_accepted(self) -> None:
        a_manifest(self.settings, routes={"status": "current", "failure_reason": None, "failed_at": None,
                                          "failed_under": None})
        self.assertEqual(f"routes: 406 maps, 10 MB, rebuilt {local(BUILT)}", health._routes_words(self.settings))
        a_manifest(self.settings)
        self.assertEqual(f"routes: 406 maps, 10 MB, rebuilt {local(BUILT)}", health._routes_words(self.settings),
                         "no entry at all: as before")

    def test_a_build_that_failed_another_way_is_not_said_refused(self) -> None:
        a_manifest(self.settings, routes=refused(how="failed", reason="could not fetch: no map has a network"))
        self.assertEqual(f"routes: 406 maps, 10 MB, rebuilt {local(BUILT)}", health._routes_words(self.settings))

    def test_the_golden_questions_refusal_keeps_its_words(self) -> None:
        said = ("the new copy was refused by the golden questions and the copy in use was put back: "
                "lowland-shores-walked-network: no: 12 nodes")
        a_manifest(self.settings, routes=refused(reason=said))
        self.assertIn(f"was refused: {said}; the network in use stays", health._routes_words(self.settings))

    def test_on_the_row_in_the_routes_lines_place(self) -> None:
        a_manifest(self.settings, routes=refused())
        notes = the_row(self.settings)["notes"]
        self.assertEqual(1, sum(1 for n in notes if n.startswith("routes: ")), "one routes line")
        line = next(n for n in notes if n.startswith("routes: "))
        self.assertTrue(line.startswith(f"routes: the network built at {local(REFUSED_AT)} was refused: "), line)
        self.assertEqual(notes.index(line) - 1, next(i for i, n in enumerate(notes) if n.startswith("marker packs: ")))


def _contracts_without_the_waypoints_floor() -> dict:
    """The contracts as they are, but the routes' waypoints floor at 0: a made reference holds no map data."""
    from compass.contracts import contract as contract_module

    made = contract_module.load_contracts()
    routes = made["routes"]
    made["routes"] = replace(routes, requires=tuple(replace(r, minimum=0) if r.name == "waypoints" else r
                                                    for r in routes.requires))
    return made


class TheArchiveMissingBetweenTheReadAndTheBuildTests(unittest.TestCase):
    """The check's T34 on made packs: the packs read accepted (exactly his list), then one archive taken from Compass's
    copy before the build - the build is not from exactly his list any more, the floors judge it, it is refused."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root, check_contracts=True)
        self.packs = Path(self.settings.reference.directory) / "blish-packs"
        for name, map_id in (("Made.taco", 1550), ("Other.taco", 1551), ("shinystrails.taco", 1552)):
            a_pack(self.packs / name, map_id=map_id, mtime=time.time() - 3600)
        lists = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        lists.mkdir(parents=True)
        (lists / "packs-in-blish.json").write_text(json.dumps({
            "machine": "CHINO-DESKTOP", "written_at": "2026-10-03T12:00:00+00:00",
            "packs": {"Made.taco": [1, 1], "Other.taco": [1, 1], "shinystrails.taco": [1, 1]}}), encoding="utf-8")

    def refresh(self, name: str):  # noqa: ANN201
        from compass.pipeline import ReferenceStore
        from compass.routes.source import BlishPacksSource, RoutesSource

        with mock.patch("compass.contracts.load_contracts", _contracts_without_the_waypoints_floor):
            return ReferenceStore(self.settings, [RoutesSource(), BlishPacksSource()]).refresh(name, force=True)

    def test_said_while_it_stands_and_gone_once_a_build_is_accepted(self) -> None:
        self.assertEqual("adopted", self.refresh("blish-packs").action)
        first = self.refresh("routes")
        self.assertEqual("adopted", first.action, first.message)
        in_use = health._routes_words(self.settings)
        self.assertTrue(in_use.startswith("routes: 3 maps, "), in_use)
        kept = self.root / "shinystrails.taco"
        shutil.move(str(self.packs / "shinystrails.taco"), str(kept))
        outcome = self.refresh("routes")
        self.assertEqual("rejected", outcome.action)
        self.assertTrue(outcome.message.startswith("rejected as invalid: below the contract's floor: maps 2 of 200; "
                                                   "below the contract's floor: nodes "), outcome.message)
        words = health._routes_words(self.settings)
        reason = outcome.message[len("rejected as invalid: "):-len(" (existing copy kept)")]
        self.assertRegex(words, r"^routes: the network built at .+ was refused: ")
        self.assertIn(f"was refused: {reason}; the network in use stays (3 maps, built ", words)
        shutil.move(str(kept), str(self.packs / "shinystrails.taco"))
        again = self.refresh("routes")
        self.assertIn(again.action, ("adopted", "unchanged"), again.message)
        self.assertTrue(health._routes_words(self.settings).startswith("routes: 3 maps, "), "gone once accepted")


if __name__ == "__main__":
    unittest.main()
