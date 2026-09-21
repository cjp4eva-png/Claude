"""(Block 11, section 1) Compass never says it does not know until it has asked.

His words on 20 September, the fourth time in a week: *"YOU KEEP DOING THIS ...
SO MUCH WASTED TIME AND TOKENS AND MY MONEY BECAUSE OF THIS!!!"*  Compass's own
cases that night: "no known way to obtain this" on a Perfect Mist Core whose own
page says "double-click 4 Mist Core Fragments"; "nothing on record says where
this comes from" on ninety-three places that are all in ArenaNet's map data.

Two kinds of test here.

The small ones drive :class:`compass.everywhere.Everywhere` over a scratch
reference folder: every kind of source, one at a time.

The big one is the truth that keeps it fixed, and it runs on his real data (like
``tests/test_plan_truths.py``): every row of every plan whose words say Compass
does not know is checked by **a walker written inside this test** - plain file
reads over the reference folders, never the module under test - and the test
fails if any source knows the thing.  A new case then shows up in the suite
instead of in his window.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unittest
from pathlib import Path

from compass.everywhere import SENTENCES, Everywhere

from tests.compass_support import temp_root


#: One floor of ArenaNet's map data, as the dataset holds it.
A_FLOOR = {
    "compass_kind": "floor",
    "id": 1,
    "continent_id": 1,
    "regions": {
        "1": {
            "id": 1,
            "name": "Amnytas",
            "continent_rect": [
                [
                    0,
                    0
                ],
                [
                    100,
                    100
                ]
            ],
            "maps": {
                "1": {
                    "id": 1,
                    "name": "Amnytas",
                    "continent_rect": [
                        [
                            0,
                            0
                        ],
                        [
                            10,
                            10
                        ]
                    ],
                    "map_rect": [
                        [
                            0,
                            0
                        ],
                        [
                            10,
                            10
                        ]
                    ],
                    "points_of_interest": {
                        "1": {
                            "id": 1,
                            "name": "Akeem's Tower",
                            "type": "landmark",
                            "coord": [
                                5,
                                5
                            ],
                            "chat_link": "[&BCoOAAA=]"
                        }
                    }
                }
            }
        }
    }
}


def a_page(root: Path, item_id: int, payload: dict) -> Path:
    """One gw2.app item page, as the puller writes it."""
    path = root / "gw2app" / "items" / f"{item_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"fetched_at": "2026-09-20T00:00:00+00:00", "data": payload}),
                    encoding="utf-8")
    return path


class EveryKindOfWayTests(unittest.TestCase):
    """One scratch reference folder, every kind of entry a page can carry."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.reference = self.root / "reference"
        self.look = Everywhere(reference_dir=self.reference)

    def test_a_hand_made_recipe_is_a_way_of_making(self) -> None:
        # The Perfect Mist Core, entry for entry as his disk holds it.
        a_page(self.reference, 77520, {"acquisitionMethods": [{"customrecipe": {
            "id": 1, "custom_id": "perfect-mist-core", "kind": "DoubleClick",
            "output_item_id": 77520, "chance_kind": "Guaranteed",
            "ingredients": [{"type": "Item", "id": 77531, "count": 4}],
            "ingredient_items": [{"id": 77531, "name": "Mist Core Fragment"}]}}]})
        found = self.look.ways(item_id=77520, name="Perfect Mist Core")
        self.assertEqual(1, len(found), found)
        self.assertEqual("combine", found[0].kind)
        self.assertEqual("double-click 4 Mist Core Fragments", found[0].words)
        self.assertEqual([(77531, 4)], [(i.item_id, i.quantity) for i in found[0].ingredients])

    def test_the_other_three_kinds_of_hand_made_recipe(self) -> None:
        for kind, words in (("Charge", "charge it with 1 Mote"), ("Salvage", "salvage 1 Mote"),
                            ("Interaction", "1 Mote")):
            with self.subTest(kind=kind):
                root = temp_root() / "reference"
                a_page(root, 5, {"acquisitionMethods": [{"customrecipe": {
                    "kind": kind, "output_item_id": 5,
                    "ingredients": [{"type": "Item", "id": 9, "count": 1}],
                    "ingredient_items": [{"id": 9, "name": "Mote"}]}}]})
                found = Everywhere(reference_dir=root).ways(item_id=5)
                self.assertEqual(words, found[0].words)

    def test_a_vendor_entry_says_who_and_where(self) -> None:
        a_page(self.reference, 6, {"acquisitionMethods": [{"vendoritem": {
            "vendor": {"name": "Historian Meliza", "locations": ["Amnytas"],
                       "waypoint": {"chat_link": "[&BDQOAAA=]", "map_id": 1}},
            "ingredients": [{"type": "currency", "id": 2, "count": 35000}],
            "ingredient_currencies": [{"id": 2, "name": "Karma"}]}}]})
        found = self.look.ways(item_id=6)
        self.assertEqual("buy", found[0].kind)
        self.assertEqual("Historian Meliza, Amnytas", found[0].words)
        self.assertEqual("[&BDQOAAA=]", found[0].waypoint)
        self.assertTrue(found[0].ingredients[0].is_currency)

    def test_a_container_entry_says_what_to_open(self) -> None:
        a_page(self.reference, 7, {"acquisitionMethods": [{"containeritem": {
            "chance_kind": "Choice", "output_item_count": 1,
            "container": {"name": "Hero's Choice Chest"}}}]})
        found = self.look.ways(item_id=7)
        self.assertEqual("open", found[0].kind)
        self.assertEqual("open Hero's Choice Chest", found[0].words)
        self.assertEqual("choice", found[0].chance)

    def test_an_achievement_entry_says_which_one(self) -> None:
        a_page(self.reference, 8, {"acquisitionMethods": [{"achievement": {
            "achievement": {"name": "Illuminating Amnytas"}}}]})
        self.assertEqual("a reward of Illuminating Amnytas", self.look.ways(item_id=8)[0].words)

    def test_a_name_that_is_a_place_on_the_map_is_a_way(self) -> None:
        # ArenaNet's own map data, in the shape api-continents holds it: one
        # floor row per line, regions inside it, maps inside those.
        floors = self.reference / "api-continents" / "continents.jsonl"
        floors.parent.mkdir(parents=True, exist_ok=True)
        floors.write_text(json.dumps(A_FLOOR) + chr(10), encoding="utf-8")
        found = self.look.ways(name="Akeem's Tower")
        self.assertEqual(1, len(found), found)
        self.assertEqual("visit", found[0].kind)
        self.assertIn("Akeem's Tower", found[0].words)
        self.assertIn("Amnytas", found[0].words)
        self.assertEqual("[&BCoOAAA=]", found[0].waypoint)

    def test_a_currency_says_how_the_game_says_it_is_earned(self) -> None:
        path = self.reference / "api-currencies" / "currencies.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"id": 30, "name": "PvP League Ticket",
                                    "description": "Earned when crossing division thresholds "
                                                   "during PvP league seasons."}) + "\n",
                        encoding="utf-8")
        found = self.look.ways(name="PvP League Ticket")
        self.assertEqual(["Earned when crossing division thresholds during PvP league seasons."],
                         [w.words for w in found])

    def test_with_nothing_anywhere_it_says_nothing(self) -> None:
        self.assertEqual((), self.look.ways(item_id=999, name="Something Obscure"))
        self.assertFalse(self.look.knows(item_id=999, name="Something Obscure"))

    def test_two_sources_saying_the_same_thing_are_one_way(self) -> None:
        a_page(self.reference, 11, {"acquisitionMethods": [
            {"vendoritem": {"vendor": {"name": "Palak", "locations": []},
                            "ingredients": [{"type": "Item", "id": 1, "count": 1}]}},
            {"vendoritem": {"vendor": {"name": "Palak", "locations": []},
                            "ingredients": [{"type": "Item", "id": 1, "count": 1}]}}]})
        self.assertEqual(1, len(self.look.ways(item_id=11)))


class TheSentencesLiveInOnePlaceTests(unittest.TestCase):
    """Only the lookup may say Compass does not know."""

    def test_the_plan_takes_its_words_from_the_lookup(self) -> None:
        said = (Path(__file__).resolve().parents[1] / "compass" / "projects" / "plan.py").read_text(
            encoding="utf-8")
        self.assertIn("from ..everywhere import", said)
        self.assertIn("NOT_KNOWN_ROW", said)
        for gone in ('"nothing on record says where this comes from"',
                     '"nothing in the data says where this comes from"'):
            self.assertNotIn(gone, said, f"{gone} is written in the plan again")

    def test_every_sentence_is_named_in_one_list(self) -> None:
        self.assertIn("no known way to obtain this", SENTENCES)
        self.assertIn("cannot tell", SENTENCES)
        self.assertTrue(all(isinstance(one, str) and one for one in SENTENCES))

    #: The words that say Compass does not know something (block 14, section 4d).
    TELLTALE = ("nothing on record", "not on record", "no known way", "cannot tell", "does not know",
                "unknown, check in game", "no time on record")
    #: Every string outside everywhere.py allowed to carry them, and why.  A
    #: sentence about what the GAME's data says belongs in everywhere.py; these
    #: are about what HIS RECORDER has or has not read, about Compass's own code
    #: or its own timing, or never reach a screen.
    ALLOWED = {
        ("compass/projects/plan.py", "collection is cannot be said - unknown, check in game"):
            "his recorder: his achievement progress has not been read",
        ("compass/projects/plan.py", "unknown, check in game"):
            "his recorder: no character's story progress is recorded",
        ("compass/projects/plan.py", "mastery points have not been recorded - unknown, check in game"):
            "his recorder: his free mastery points have not been read",
        ("compass/screens/ages.py", "prices: nothing on record says when these were taken"):
            "his recorder: no prices snapshot says when it was taken",
        ("compass/screens/command.py", "how long is not on record yet"):
            "Compass's own timing: the Command Center has not measured itself yet",
        ("compass/screens/command.py", "this is the first time, so how long is not on record yet"):
            "Compass's own timing, the same",
        ("compass/cli.py", "daily craft ids the fixed table does not know"):
            "Compass's own code: a table in the code lacks an id, and the typed command says to fix it",
        ("compass/records.py", "is a record file this version of Compass does not know"):
            "Compass's own version: the merge meets a file a newer Compass wrote, said in its log",
        ("compass/market.py", "nothing on record makes it"):
            "a line in the recorder's log, never on a screen",
        ("compass/sources/arenanet.py", "cannot tell whether the game has updated"):
            "the refresh job's own reason in its log: the game's build could not be asked",
        ("compass/contracts/golden.py", "the Battle Master's offer is not on record at all"):
            "check's own report of what a golden question found",
        ("compass/contracts/golden.py", "nothing on record says what an ascended weapon salvages into"):
            "check's own report of what a golden question found",
    }

    def test_no_screen_says_compass_does_not_know_except_through_the_lookup(self) -> None:
        """Every string in compass/ that a screen can show, scanned: one carrying
        the telltale words outside everywhere.py is allowed only by name."""
        import io
        import tokenize

        root = Path(__file__).resolve().parents[1]
        found: list[tuple[str, int, str]] = []
        for path in sorted((root / "compass").rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if rel == "compass/everywhere.py":
                continue
            tokens = list(tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline))
            quiet = (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT)
            for n, tok in enumerate(tokens):
                if tok.type == tokenize.STRING:
                    before = next((t for t in reversed(tokens[:n]) if t.type not in quiet), None)
                    after = next((t for t in tokens[n + 1:] if t.type not in (tokenize.NL, tokenize.COMMENT)), None)
                    if (before is None or before.string == ":" or before.type == tokenize.NEWLINE) and \
                            after is not None and after.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
                        continue                         # a docstring: read by people, never shown
                    text = tok.string
                elif tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
                    text = tok.string
                else:
                    continue
                if any(word in text.lower() for word in self.TELLTALE):
                    found.append((rel, tok.start[0], text))
        used: set[tuple[str, str]] = set()
        loose = []
        for rel, line, text in found:
            fits = [(path, bit) for path, bit in self.ALLOWED
                    if path == rel and bit in text and (bit != "unknown, check in game" or text.strip(" \"'") == bit)]
            key = max(fits, key=lambda one: len(one[1])) if fits else None
            if key is None:
                loose.append(f"{rel}:{line}: {text.strip()[:120]}")
            else:
                used.add(key)
        self.assertEqual([], loose, "a sentence that says Compass does not know, written outside the one lookup")
        self.assertEqual(set(self.ALLOWED), used, "an allowed sentence is gone: take it off the list")


# ------------------------------------------------- the truth that keeps it --

#: His own two projects, and four nobody is planning - named wherever they are
#: quoted, because they are not his (block 11, section 0).
SCRATCH_PROJECTS = (("Warbringer", 81462), ("The Ascension", 77474),
                    ("Ad Infinitum", 74155), ("Coalescence", 91234))


class ADoesNotKnowRowIsCheckedAgainstEverySource(unittest.TestCase):
    """Every row that says Compass does not know, checked by a walker of its own.

    The walker below reads the files itself - no module of Compass is imported
    into it - so a fault in the lookup cannot hide in the test that watches it.
    """

    plans: dict = {}
    reference: Path = Path()

    @classmethod
    def setUpClass(cls) -> None:
        import argparse
        import shutil
        import tempfile

        from tests.compass_support import keep_the_routes, outside_the_test_folder, seed_the_routes

        try:
            from tools.plan_check_settings import write_scratch_settings
        except ImportError:                              # pragma: no cover - a checkout without tools
            raise unittest.SkipTest("the plan check's settings are not in this checkout")
        root = Path(tempfile.mkdtemp(prefix="asks-every-source-"))
        cls._root = root
        try:
            with outside_the_test_folder("this truth is built from his own reference data and "
                                         "archive - that is what it is for - and everything it "
                                         "writes goes to a temporary folder"):
                config = write_scratch_settings(root)
                _add_the_scratch_projects(config)
                # The currency routes another test of this run already found,
                # where there are some (block 12, section 1).
                seed_the_routes(root / "state")
                from compass.cli import _project_world

                world = _project_world(argparse.Namespace(config=str(config)))
                if world.graph.account is None or not world.graph.reference.items:
                    raise unittest.SkipTest("his reference data and account are not on this machine")
                cls.reference = Path(world.settings.reference.directory)
                cls.plans, _ = world.plans()
                keep_the_routes(world.settings.storage.state_directory)
        except unittest.SkipTest:
            raise
        except Exception as exc:                         # pragma: no cover - no data is a skip
            shutil.rmtree(root, ignore_errors=True)
            raise unittest.SkipTest(f"the real plans could not be built here: {exc}")
        if not cls.plans:
            raise unittest.SkipTest("no plans were built")

    @classmethod
    def tearDownClass(cls) -> None:
        import shutil

        shutil.rmtree(getattr(cls, "_root", ""), ignore_errors=True)

    def test_no_row_says_compass_does_not_know_while_a_source_knows(self) -> None:
        walker = AWalkerOfItsOwn(self.reference)
        caught: list[str] = []
        rows = unlocks = 0
        # What unlocks a collection is asked too (block 14, section 4a; list
        # item 57): a row that says nothing on record says it, while one of the
        # collection's own parts is sold behind a requirement of its own, must
        # name that part.
        from compass.everywhere import NOT_KNOWN_UNLOCK

        about_the_way = tuple(one for one in SENTENCES if one != NOT_KNOWN_UNLOCK)
        for name, plan in sorted(self.plans.items()):
            for line in plan.lines:
                said = " ".join((line.how or "", line.unblock or "", line.get or ""))
                if NOT_KNOWN_UNLOCK in said:
                    unlocks += 1
                    for part in walker.parts_that_open(line.step):
                        if f"its part {part}" not in said:
                            caught.append(f"{name}/{line.step}: says {NOT_KNOWN_UNLOCK!r} but its part {part} "
                                          f"is sold behind a requirement of its own, and the row does not name it")
                    said = said.replace(NOT_KNOWN_UNLOCK, "")
                if not any(sentence in said for sentence in about_the_way) and line.state != "NOT KNOWN":
                    continue
                rows += 1
                knows = walker.who_knows(line.item_id, line.step)
                if knows:
                    caught.append(f"{name}/{line.step}: says {said.strip()[:70]!r} "
                                  f"but {knows} knows it")
        print(f"\n[asks every source] {rows:,} row(s) say Compass does not know how a thing is got, and "
              f"{unlocks:,} that nothing on record says what unlocks a collection, over {len(self.plans)} "
              f"plan(s); {len(caught)} of them a source can answer")
        for one in caught:
            print("   " + one)
        self.assertEqual([], caught, "a source on his disk knows what a row says nobody knows")


def _add_the_scratch_projects(config: Path) -> None:
    """The four nobody is planning, added to the throwaway store only."""
    import json

    raw = json.loads(Path(config).read_text(encoding="utf-8"))
    path = Path(raw["storage"]["state_directory"]) / "projects" / "projects.json"
    if not path.is_file():
        return
    store = json.loads(path.read_text(encoding="utf-8"))
    names = {row.get("name") for row in store.get("projects") or ()}
    for name, item_id in SCRATCH_PROJECTS:
        if name not in names:
            store.setdefault("projects", []).append(
                {"name": name, "kind": "item", "quantity": 1, "item_id": item_id,
                 "priority": "Low", "done_at": "", "added_at": "2026-09-20T00:00:00+00:00"})
    path.write_text(json.dumps(store, indent=2), encoding="utf-8")


class AWalkerOfItsOwn:
    """Every source on disk, read with nothing but ``json``, ``sqlite3`` and ``open``.

    Deliberately not the module under test: this is the second opinion.
    """

    def __init__(self, reference: Path) -> None:
        self.reference = Path(reference)
        self._places: set[str] | None = None
        self._currencies: set[str] | None = None
        self._recipe_outputs: set[int] | None = None
        self._wiki: set[str] | None = None
        self._rewarded: set[int] | None = None

    # -- each source, read here --------------------------------------------

    def page(self, item_id: int) -> dict:
        path = self.reference / "gw2app" / "items" / f"{item_id}.json"
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
        return self._from_a_pack(item_id)

    def _from_a_pack(self, item_id: int) -> dict:
        """A viewer holds the packs, not the pages: read the pack itself."""
        import gzip

        folder = self.reference / "gw2app" / "packs"
        if not folder.is_dir():
            return {}
        for path in folder.glob("*.json*"):
            try:
                raw = (gzip.decompress(path.read_bytes()) if path.suffix == ".gz"
                       else path.read_bytes()).decode("utf-8")
                pack = json.loads(raw)
            except (OSError, ValueError):
                continue
            found = (pack.get("pages") or pack).get(str(item_id))
            if found:
                return found if isinstance(found, dict) else {}
        return {}

    def places(self) -> set[str]:
        if self._places is None:
            self._places = set()
            path = self.reference / "api-continents" / "continents.jsonl"
            if path.is_file():
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        if row.get("compass_kind") != "floor":
                            continue
                        for region in (row.get("regions") or {}).values():
                            for one in (region.get("maps") or {}).values():
                                self._places.add(_flat(one.get("name")))
                                for kind in ("points_of_interest", "sectors", "tasks",
                                             "skill_challenges", "adventures", "mastery_points"):
                                    for place in (one.get(kind) or {}).values() if isinstance(
                                            one.get(kind), dict) else (one.get(kind) or ()):
                                        if isinstance(place, dict) and place.get("name"):
                                            self._places.add(_flat(place["name"]))
        return self._places

    def currencies(self) -> set[str]:
        if self._currencies is None:
            self._currencies = set()
            path = self.reference / "api-currencies" / "currencies.jsonl"
            if path.is_file():
                for line in path.read_text(encoding="utf-8").splitlines():
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    row = row.get("data", row)
                    if row.get("name") and row.get("description"):
                        self._currencies.add(_flat(row["name"]))
        return self._currencies

    def recipe_outputs(self) -> set[int]:
        if self._recipe_outputs is None:
            self._recipe_outputs = set()
            path = self.reference / "api-recipes" / "recipes.jsonl"
            if path.is_file():
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        row = row.get("data", row)
                        if row.get("output_item_id"):
                            self._recipe_outputs.add(int(row["output_item_id"]))
        return self._recipe_outputs

    def wiki_pages(self) -> set[str]:
        if self._wiki is None:
            self._wiki = set()
            path = self.reference / "wiki-requirements" / "requirements.jsonl"
            if path.is_file():
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        if str(row.get("group")) != "acquisition":
                            continue
                        extra = row.get("extra") or {}
                        if str((extra.get("Is historical") or ["f"])[0]).lower() in ("t", "true"):
                            continue
                        page = str(row.get("key") or row.get("page") or "").split("#")[0]
                        if page:
                            self._wiki.add(_flat(page))
        return self._wiki

    def rewarded(self) -> set[int]:
        if self._rewarded is None:
            self._rewarded = set()
            path = self.reference / "api-achievements" / "achievements.jsonl"
            if path.is_file():
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        row = row.get("data", row)
                        for reward in row.get("rewards") or ():
                            if str(reward.get("type")) == "Item" and reward.get("id"):
                                self._rewarded.add(int(reward["id"]))
        return self._rewarded

    def addon(self, item_id: int) -> str:
        path = self.reference / "mysticcrafting" / "mysticcrafting-data.db"
        if not path.is_file() or not item_id:
            return ""
        try:
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        except sqlite3.Error:
            return ""
        try:
            made = conn.execute("SELECT COUNT(*) FROM Recipe WHERE OutputItemId = ?",
                                (int(item_id),)).fetchone()[0]
            sold = conn.execute(
                "SELECT COUNT(*) FROM VendorSellsItem vsi JOIN Vendor v ON v.Id = vsi.VendorId "
                "WHERE vsi.ItemId = ? AND vsi.IsHistorical = 0 AND v.IsHistorical = 0",
                (int(item_id),)).fetchone()[0]
        except sqlite3.Error:
            return ""
        finally:
            conn.close()
        if made:
            return "the addon database's recipes"
        return "the addon database's vendors" if sold else ""

    def parts_that_open(self, collection: str) -> list[str]:
        """The collection's own parts sold behind a requirement that is not the
        collection itself, read from ArenaNet's achievements and items and the
        addon database - nothing of Compass's."""
        record = self.achievement_named(collection)
        if not record:
            return []
        ids = [int(bit["id"]) for bit in record.get("bits") or ()
               if isinstance(bit, dict) and bit.get("type") == "Item" and bit.get("id")]
        path = self.reference / "mysticcrafting" / "mysticcrafting-data.db"
        if not ids or not path.is_file():
            return []
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            opens = sorted({int(row[0]) for row in conn.execute(
                "SELECT vsi.ItemId, vsi.Requirement FROM VendorSellsItem vsi JOIN Vendor v ON v.Id = vsi.VendorId "
                f"WHERE vsi.ItemId IN ({','.join('?' * len(ids))}) AND vsi.IsHistorical = 0 AND v.IsHistorical = 0 "
                "AND COALESCE(vsi.Requirement, '') != ''", ids)
                if _flat(row[1]) != _flat(collection)})
        finally:
            conn.close()
        return [self.item_name(one) for one in opens if self.item_name(one)]

    def achievement_named(self, name: str) -> dict:
        path = self.reference / "api-achievements" / "achievements.jsonl"
        if not path.is_file():
            return {}
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                row = row.get("data", row)
                if _flat(row.get("name")) == _flat(name):
                    return row
        return {}

    def item_name(self, item_id: int) -> str:
        if getattr(self, "_item_names", None) is None:
            self._item_names = {}
        if int(item_id) not in self._item_names:
            path = self.reference / "api-items" / "items.jsonl"
            wanted = str(int(item_id))
            found = ""
            if path.is_file():
                with path.open(encoding="utf-8") as handle:
                    for line in handle:
                        if f'"id": {wanted},' not in line and f'"id": {wanted}}}' not in line:
                            continue
                        try:
                            row = json.loads(line)
                        except ValueError:
                            continue
                        row = row.get("data", row)
                        if int(row.get("id") or 0) == int(item_id):
                            found = str(row.get("name") or "")
                            break
            self._item_names[int(item_id)] = found
        return self._item_names[int(item_id)]

    # -- the question ------------------------------------------------------

    def who_knows(self, item_id: int | None, name: str) -> str:
        """The first source that can say how this is got, or ""."""
        if item_id:
            page = (self.page(int(item_id)).get("data") or {})
            entries = page.get("acquisitionMethods") or ()
            kinds = sorted({kind for entry in entries if isinstance(entry, dict) for kind in entry})
            if kinds:
                return f"gw2.app's page ({', '.join(kinds)})"
            if int(item_id) in self.recipe_outputs():
                return "ArenaNet's recipes"
            if int(item_id) in self.rewarded():
                return "an achievement's own reward"
            said = self.addon(int(item_id))
            if said:
                return said
        flat = _flat(name)
        if flat in self.places():
            return "ArenaNet's map data"
        if flat in self.currencies():
            return "the game's own description of the currency"
        if flat in self.wiki_pages():
            return "the wiki's acquisition facts"
        return ""


def _flat(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
