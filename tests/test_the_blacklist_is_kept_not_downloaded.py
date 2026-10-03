"""Block 43, section 5 (his 257, "find it"; the facts' PART 6 and PART 7): "tradable" and the dead blacklist.

gw2efficiency's commerce blacklist failed every hour from 1 October 03:26 - 38 failures, a 404 from the npm address -
while its copy of 10 September (469 items) kept driving "tradable".  The game's own flags were compared with it first:
AccountBound and SoulbindOnAcquire (with MonsterOnly, Compass's Item.bound) bind 423 of the 469; the 46 others are
on the trading post's price list, and only the list says they cannot really be listed.  NoSell is not one of those
flags: it is the vendor's - 5,295 items carrying it, unbound and off the list, had sell listings standing on 2
October.  The list's new address was looked for once, logged: the npm registry and gw2efficiency's repository both
answered "not found" - gone, as its legendary list went in September.  So the source is retired: never downloaded
again, its manifest row and its red "70 of 71 current" gone, its copy of 10 September kept on disk and read.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import unittest
from dataclasses import replace
from pathlib import Path

from compass.graph import Graph
from compass.graph.loaders import VERSIONED
from compass.manifest import MANIFEST_FILENAME

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world

NAME = "gw2efficiency-blacklist"


class TheSourceIsRetiredTests(unittest.TestCase):
    def test_it_is_retired_rather_than_left_failing_every_hour(self) -> None:
        from compass.pipeline import RETIRED
        from gw2api.settings import RETIRED_REFERENCE_SOURCES

        self.assertIn(NAME, RETIRED)
        self.assertIn(NAME, RETIRED_REFERENCE_SOURCES)

    def test_nothing_registers_or_downloads_it_any_more(self) -> None:
        from compass.sources import source_names
        from gw2api.settings import KNOWN_REFERENCE_SOURCES, OPTIONS_BY_PATH, WEB_REFERENCE_SOURCES

        self.assertNotIn(NAME, source_names())
        self.assertNotIn(NAME, KNOWN_REFERENCE_SOURCES)
        self.assertNotIn(NAME, WEB_REFERENCE_SOURCES)
        self.assertNotIn(NAME, OPTIONS_BY_PATH["reference.urls"].default, "no address of a package that is gone")
        self.assertNotIn(NAME, VERSIONED, "a copy that never changes is no version the route search rests on")
        self.assertFalse((Path(__file__).resolve().parent.parent / "compass" / "sources" / "gw2efficiency.py")
                         .exists(), "the downloader of a package that is gone")

    def test_a_settings_file_that_still_names_it_is_read_and_the_name_passed_over(self) -> None:
        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        loaded = make_settings(root, web_sources=["estreya", NAME],
                               urls={"estreya": "", NAME: "https://registry.npmjs.org/@gw2efficiency/game-data/latest"},
                               cadence_days={NAME: 7}, auto_adopt={NAME: True})
        self.assertEqual(["estreya"], list(loaded.reference.web_sources))
        self.assertNotIn(NAME, loaded.reference.urls)
        self.assertNotIn(NAME, loaded.reference.cadence_days)


class ItsKeptCopyIsStillReadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_an_item_only_the_list_names_is_still_not_tradable(self) -> None:
        self.assertEqual({6}, set(self.ref.blacklist), "the kept copy is read where it is")
        ok, why = self.graph.tradable(self.ref.items[6])
        self.assertFalse(ok)
        self.assertIn("gw2efficiency blacklist", why)

    def test_nosell_is_the_vendors_flag_and_never_cannot_be_listed(self) -> None:
        listed = replace(self.ref.items[3], flags=frozenset({"NoSell"}))
        self.assertTrue(listed.no_sell)
        self.assertEqual((True, "tradable"), self.graph.tradable(listed))

    def test_the_games_own_binding_flags_still_say_it(self) -> None:
        for flag in ("AccountBound", "SoulbindOnAcquire"):
            bound = replace(self.ref.items[3], flags=frozenset({flag}))
            ok, why = self.graph.tradable(bound)
            self.assertFalse(ok, flag)
            self.assertIn("cannot be listed on the trading post", why)


class CheckCountsTheKeptCopyTests(unittest.TestCase):
    """`check` measured the list's contract off its manifest row - gone with the retirement - and printed "contract
    not checked: nothing counted yet" for good, one more "need attention" at every check.  The kept copy is counted
    off its own file, as the records Compass keeps itself are."""

    def test_the_kept_copy_satisfies_its_contract(self) -> None:
        from compass.cli import OK, _contract_line, contract_verdict
        from compass.contracts import load_contracts, measure

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        folder = root / "reference" / NAME
        folder.mkdir(parents=True)
        (folder / "commerce-blacklist.json").write_text(json.dumps(
            {"version": "0.1.81", "items": [{"id": 20000 + n, "name": f"item {n}"} for n in range(469)]}),
            encoding="utf-8")
        contract = load_contracts()[NAME]
        counts = measure(contract, rows={}, reference_dir=root / "reference")
        self.assertEqual({"items": 469}, counts)
        line = _contract_line(NAME, counts, "", root / "reference")
        mark, said = contract_verdict(NAME, counts, line, root / "reference")
        self.assertIs(OK, mark, said)
        self.assertTrue(said.startswith("contract satisfied"), said)

    def test_a_pc_without_the_copy_says_no_data_yet(self) -> None:
        from compass.cli import OK, _contract_line, contract_verdict
        from compass.contracts import load_contracts, measure

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        (root / "reference").mkdir()
        counts = measure(load_contracts()[NAME], rows={}, reference_dir=root / "reference")
        self.assertEqual({}, counts)
        mark, said = contract_verdict(NAME, counts, _contract_line(NAME, counts, "", root / "reference"),
                                      root / "reference")
        self.assertIs(OK, mark)
        self.assertEqual("no data yet: it has not been pulled on this PC", said)


class TheHealthCardPassesItOverTests(unittest.TestCase):
    def test_a_retired_row_left_in_the_manifest_is_not_counted(self) -> None:
        from compass import health

        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        settings = make_settings(root)
        reference = Path(settings.reference.directory)
        reference.mkdir(parents=True, exist_ok=True)
        now = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        (reference / MANIFEST_FILENAME).write_text(json.dumps({"version": 1, "sources": {
            "api-items": {"name": "api-items", "status": "current", "fetched_at": now, "last_verified": now},
            NAME: {"name": NAME, "status": "stale", "fetched_at": "2026-09-10T06:01:38+00:00",
                   "last_verified": "2026-09-24T06:32:00+00:00",
                   "failure_reason": "could not fetch: not found: endpoint or ids do not exist"}}}), encoding="utf-8")
        cell = health._reference_cell(settings, _dt.datetime.now(tz=_dt.timezone.utc), {})
        self.assertEqual("1 of 1 current", cell.value)
        self.assertFalse(cell.problem, "no red card for a source that can never be current again")


if __name__ == "__main__":
    unittest.main()
