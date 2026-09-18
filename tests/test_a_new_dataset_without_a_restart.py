"""Step 6, block 6, section 2: a dataset adopted while the window is open is used.

maps-without-tiles was adopted on DEDICATED-PC at 23:43:44 on 17 September,
reached the mirror a second later and the PC he plays on at 23:43:58; its window
reloaded its data four times after that and /api/map?map=1206 still answered
"picture: None" at 23:48:25.  The reload read the item data again and never
dropped the answers read off the reference store beside it, so the window found
the picture only when somebody restarted it.  map-icons, adopted at 02:45:24 on
18 September, behaved the same way.
"""

from __future__ import annotations

import ast
import base64
import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.manifest import MANIFEST_FILENAME
from compass.server import AppState
from compass.sources.map_icons import Icons, icons_path, key_of
from compass.sources.maps_without_tiles import WithoutTiles, list_path

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world

A_JPEG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffd9")
A_PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452")
MAP = 1206


def a_manifest(reference: Path, sources: dict) -> None:
    (reference / MANIFEST_FILENAME).write_text(
        json.dumps({"generated_at": NOW.isoformat(), "sources": sources}), encoding="utf-8")


def an_entry(name: str, file: str, *, hash: str = "aaa") -> dict:
    return {"name": name, "status": "current", "file": file, "content_hash": hash,
            "adopted_at": NOW.isoformat(), "bytes": 10}


class ADatasetAdoptedWhileItIsOpen(unittest.TestCase):
    """The window was open before the adoption; nothing is restarted."""

    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        a_manifest(self.reference, {"api-items": an_entry("api-items", "api-items/items.jsonl")})
        self.state = AppState(self.settings)
        self.state.load()

    def adopt_the_maps(self) -> None:
        """The refresh job's adoption, as the window sees it: the dataset, then the
        manifest that names it."""
        path = list_path(self.reference)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"what": "checked once", "checked": 900}) + "\n"
            + json.dumps({"map_id": MAP, "name": "Mistlock Sanctuary", "continent": 2,
                          "floor": -31, "rect": [[1, 1], [2, 2]],
                          "picture_file": "Mistlock Sanctuary map.jpg", "picture_type": "image/jpeg",
                          "picture": base64.b64encode(A_JPEG).decode("ascii")}) + "\n",
            encoding="utf-8")
        a_manifest(self.reference, {
            "api-items": an_entry("api-items", "api-items/items.jsonl"),
            "maps-without-tiles": an_entry("maps-without-tiles",
                                           "maps-without-tiles/maps-without-tiles.jsonl")})

    def adopt_the_icons(self) -> None:
        path = icons_path(self.reference)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"what": "the game's own map icons"}) + "\n"
            + json.dumps({"key": key_of("waypoint"), "kind": "waypoint", "width": 32, "height": 32,
                          "png": base64.b64encode(A_PNG).decode("ascii")}) + "\n", encoding="utf-8")
        a_manifest(self.reference, {
            "api-items": an_entry("api-items", "api-items/items.jsonl"),
            "map-icons": an_entry("map-icons", "map-icons/icons.jsonl")})

    def test_the_window_had_no_such_dataset_before_it(self) -> None:
        self.assertEqual(0, len(self.state.maps_without_tiles()), "nothing to find yet")
        self.assertEqual((b"", ""), self.state.map_picture(MAP))

    def test_the_picture_answers_without_a_restart(self) -> None:
        self.assertEqual(0, len(self.state.maps_without_tiles()))     # asked, so it is cached
        self.adopt_the_maps()
        self.assertTrue(self.state.refresh_if_changed(), "the manifest moved")
        self.assertEqual(1, len(self.state.maps_without_tiles()))
        self.assertEqual((A_JPEG, "image/jpeg"), self.state.map_picture(MAP))

    def test_the_icons_answer_without_a_restart(self) -> None:
        self.assertEqual(b"", self.state.map_icon(key_of("waypoint")), "no icons yet")
        self.adopt_the_icons()
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(A_PNG, self.state.map_icon(key_of("waypoint")))

    def test_every_answer_read_off_the_reference_store_is_dropped(self) -> None:
        for name in AppState.REFERENCE_CACHES:
            setattr(self.state, name, "held from before the adoption")
        self.adopt_the_maps()
        self.assertTrue(self.state.refresh_if_changed())
        for name in AppState.REFERENCE_CACHES:
            self.assertIsNone(getattr(self.state, name), f"{name} was kept across an adoption")


class NothingReadOffTheReferenceStoreIsMissedOut(unittest.TestCase):
    """A list of caches per dataset always misses the next dataset, so the list is
    checked against the code rather than kept by hand (the lesson of 17 September's
    guard per file)."""

    def test_every_cache_that_reads_the_reference_store_is_in_the_list(self) -> None:
        source = Path("compass/server.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        missed: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = ast.get_source_segment(source, node) or ""
            if "reference.directory" not in body and 'read_root(self.settings) / "reference"' not in body:
                continue
            for inner in ast.walk(node):
                if not (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)
                        and inner.func.id == "getattr" and len(inner.args) >= 2):
                    continue
                first, second = inner.args[0], inner.args[1]
                if not (isinstance(first, ast.Attribute) and first.attr == "lock") and \
                        not (isinstance(first, ast.Name) and first.id == "self"):
                    continue
                if isinstance(second, ast.Constant) and isinstance(second.value, str) \
                        and second.value.startswith("_") \
                        and second.value not in AppState.REFERENCE_CACHES:
                    missed.append(f"{node.name} keeps {second.value}")
        self.assertEqual([], missed,
                         "these read the reference store and are kept, but are not dropped when "
                         "it is read again")


class ADatasetTheCopyHasNotBroughtYet(unittest.TestCase):
    """The manifest is copied after the datasets beside it, but a big one can still
    land a second later: maps-without-tiles was 8,830,110 bytes and the copy's
    manifest named it at 23:43:57 while the file arrived at 23:43:58."""

    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        a_manifest(self.reference, {
            "api-items": an_entry("api-items", "api-items/items.jsonl"),
            "maps-without-tiles": an_entry("maps-without-tiles",
                                           "maps-without-tiles/maps-without-tiles.jsonl")})
        self.state = AppState(self.settings)
        self.state.load()

    def test_it_is_named_as_waited_for_rather_than_skipped(self) -> None:
        self.assertEqual(["maps-without-tiles"], self.state.datasets_not_here_yet())
        self.assertEqual(["maps-without-tiles"], self.state._waiting_for)

    def test_when_it_lands_the_reference_data_is_read_again(self) -> None:
        self.assertEqual(0, len(self.state.maps_without_tiles()))
        path = list_path(self.reference)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"what": "checked once", "checked": 900}) + "\n"
                        + json.dumps({"map_id": MAP, "name": "Mistlock Sanctuary", "continent": 2,
                                      "floor": -31, "rect": [[1, 1], [2, 2]]}) + "\n",
                        encoding="utf-8")
        # The manifest has not changed: no mark has moved, and the old window read
        # this as "there is no such dataset" for as long as it ran.
        self.assertEqual(self.state._marks["reference"], self.state.reference_mark())
        self.assertTrue(self.state.refresh_if_changed(), "the file it named has landed")
        self.assertEqual(1, len(self.state.maps_without_tiles()))
        self.assertEqual([], self.state._waiting_for, "nothing is waited for twice")

    def test_a_dataset_that_is_here_is_never_waited_for(self) -> None:
        a_manifest(self.reference, {"api-items": an_entry("api-items", "api-items/items.jsonl")})
        self.state.load()
        self.assertEqual([], self.state.datasets_not_here_yet())
        self.assertFalse(self.state.refresh_if_changed())

    def test_the_log_says_what_it_is_waiting_for_and_what_landed(self) -> None:
        said: list[str] = []

        class Heard:
            def info(self, message: str, *args: object) -> None:
                said.append(message % args if args else message)

            def warning(self, message: str, *args: object, **kw: object) -> None:
                said.append(message % args if args else message)

            def debug(self, message: str, *args: object) -> None:
                pass

        self.state.log = Heard()                              # type: ignore[assignment]
        self.state.load()
        self.assertTrue(any("waiting for 1 dataset(s) the manifest names: maps-without-tiles" in line
                            for line in said), said)
        path = list_path(self.reference)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"what": "checked once", "checked": 900}) + "\n", encoding="utf-8")
        self.state.refresh_if_changed()
        self.assertTrue(any(line.startswith("maps-without-tiles landed; reading the reference data again")
                            for line in said), said)


class TheContractsAreAskedOfTheNewCopy(unittest.TestCase):
    """Section 2 asks that the contracts' answers be re-read with the datasets.
    Nothing in the window keeps one: every contract answer is worked out from the
    files when it is asked for, so there is nothing to drop - and this is the test
    that says so, rather than a comment claiming it."""

    def test_the_window_keeps_no_contract_answer(self) -> None:
        source = Path("compass/server.py").read_text(encoding="utf-8")
        for line in source.splitlines():
            if "golden" in line or "questions_about" in line:
                self.fail(f"the window now keeps a contract answer: {line.strip()}")

    def test_the_verifier_is_made_where_it_is_used(self) -> None:
        source = Path("compass/server.py").read_text(encoding="utf-8")
        self.assertEqual(1, source.count("verifier(self.settings)"),
                         "one place, made for the ask and not kept")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
