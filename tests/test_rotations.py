"""The rotation helper's reference data and its part of the overlay's feed (rotation 1, sections 1 and 2).

On MADE samples in the shape the readers read (block 42, section 2(d); his 170 "swap for made up pages"),
gzipped under tests/fixtures/rotations/: a made benchmarks list of 52 builds, the made build page of "Condition
Antiquary - Spear" (slug made-spear) and its made benchmark log - never the network, and nothing of Snow Crows'
pages or of a real log in this repository (the survey's copies live on his PC alone).  They carry the game's own
skill, item, trait and specialisation numbers, which the reference slice holds.  The Combat Simulator's preset is
a MADE one in the same shape too (its own files are kept on his PC alone and never enter this repository).
Compass's reference is a slice of his (the thief's and the necromancer's skills, the two professions, their
specialisations, the page's items).
"""

from __future__ import annotations

import gzip
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from gw2api.transport import Headers, HTTPResponse

from compass.everywhere import BEFORE_THE_LOG, NO_CAST_IN_THE_LOG
from compass.http import HttpClient
from compass.pipeline import ReferenceStore
from compass.rotations import build as build_module
from compass.rotations import builds_path, build_path, match, shapes
from compass.rotations.skills import Reference
from compass.rotations.accessibuilds import LIST_URL as ACCESSIBUILDS_URL
from compass.rotations.source import (BENCHMARKS_URL, Puller, SIMULATOR_MANIFEST, SIMULATOR_RAW,
                                      SnowCrowsRotationsSource)

from tests.compass_support import make_settings, temp_root

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "rotations"
REFERENCE = FIXTURES / "reference"
SLUG = "made-spear"
PAGE_URL = "https://snowcrows.com/builds/raids/thief/" + SLUG
PERMALINK = "made-20260101-000000_golem"


def unzipped(name: str) -> bytes:
    return gzip.decompress((FIXTURES / name).read_bytes())


PAGE = unzipped("made-build.html.gz")
LIST = unzipped("made-benchmarks.html.gz")
LOG = unzipped("made-log.json.gz")
#: A MADE preset in the simulator's shape (the survey's section 3.1): the manifest, the build, the rotation.
MANIFEST = json.dumps([{"section": "Antiquary", "presets": [{
    "label": "Condition (Spear)", "build": "data/gw2/builds/thief/b-made.json",
    "rotation": "data/gw2/rotations/thief/r-made.json", "snowCrowsUrl": PAGE_URL,
    "benchmarkDps": 42022, "upToDate": True}]}]).encode()
PRESET_BUILD = json.dumps({"schemaVersion": 3, "profession": "thief", "rune": "Trapper", "relic": "Blightbringer",
                           "food": "Cilantro and Cured Meat Flatbread", "utility": "Tuning Icicle",
                           "selectedSkills": {"Heal": "Signet of Malice", "Elite": "Skritt Scuffle"}}).encode()
PRESET_ROTATION = json.dumps({"rotation": [
    "Prepare Thousand Needles", {"type": "wait", "durationMs": 30000}, "__combat_start", "Distracting Throw",
    "Prepare Thousand Needles", "Mistburn Mortar", "Forged Surfer Dash", "Skritt Scuffle", "Entangling Asp",
    "Falling Spider", {"type": "cast", "skillId": 56898, "concurrentOffsetMs": 280}, "Chak Shield"]}).encode()


def parsed() -> tuple[dict, dict, dict, list]:
    rows = shapes.benchmarks(LIST.decode())
    row = next(r for r in rows if r["slug"] == SLUG)
    return row, shapes.build_page(PAGE.decode()), shapes.log(json.loads(LOG)), rows


class TheSamplesRead(unittest.TestCase):
    def test_the_log_sample_is_its_42_casts(self) -> None:
        log = shapes.log(json.loads(LOG))
        self.assertEqual(42, len(log["casts"]))
        self.assertEqual(12345, log["dps"])
        self.assertEqual(205000, log["game_build"])
        self.assertEqual({57409, 9967, 9283}, {c["buff_id"] for c in log["consumables"]})
        self.assertEqual({"id": 72927, "ms": -200, "duration": 360}, {k: log["casts"][0][k] for k in ("id", "ms", "duration")})

    def test_the_page_by_number(self) -> None:
        _, page, _, _ = parsed()
        self.assertEqual(PERMALINK, page["log"])
        self.assertEqual({"heal": 13050, "utilities": [13037, 13026, 13028], "elite": 77255}, page["bar"])
        self.assertEqual((91878, 9476), (page["food"], page["utility"]))
        self.assertEqual([13026], page["precast"])
        self.assertEqual([[13028, 77397, 56898], [72927], [77255]], page["opener"])
        self.assertEqual([[73041, 72896, 73076], [72927, 72896, 73076], [72927, 72896, 72904, 73005]], page["sequences"])
        self.assertEqual([28, 44, 77], [s["id"] for s in page["specializations"]])

    def test_the_list_of_52_builds_in_its_own_order(self) -> None:
        rows = shapes.benchmarks(LIST.decode())
        self.assertEqual(52, len(rows))
        row = rows[2]
        self.assertEqual((3, SLUG, "Antiquary", "Condition Antiquary", "Spear", 23456, PERMALINK),
                         (row["rank"], row["slug"], row["specialisation"], row["name"], row["weapons"], row["best"],
                          row["log"]))
        self.assertEqual("Condition Antiquary - Spear", shapes.full_name(row))

    def test_the_weapon_words(self) -> None:
        self.assertEqual([("Rifle",), ("Dagger", "Dagger")], shapes.weapon_sets("Made - Rifle / Dagger &amp; Dagger"))
        self.assertEqual([("Longbow",), ("Axe", "Torch")], shapes.weapon_sets("Longbow / Axe & Torch"))


#: The Reaper's page writes its loop as named loops (its own markup, cut to the parts the reader reads).
NAMED_LOOPS = (
    '<h3 id="loop">Loop</h3><span class="md"><ol>'
    '<li>Spear <i class="fas fa-arrow-right mx-1"></i> Weapon Swap to Greatsword</li><li>Shroud</li></ol></span>'
    '<div x-on:click="showExpander = !showExpander" class="text-lg font-medium cursor-pointer"><i class="fa-solid mr-4">'
    '</i>Shroud Loop</div><div><span class="md"><ol><li><span data-armory-embed="skills" data-armory-ids="10672" '
    'data-armory-size="20"></span></li><li>Enter <span data-armory-embed="skills" data-armory-ids="30792" '
    'data-armory-size="20"></span></li></ol></span></div>'
    '<div x-on:click="showExpander = !showExpander" class="text-lg font-medium cursor-pointer"><i class="fa-solid mr-4">'
    '</i>Spear Loop</div><div><span class="md"><ol><li><span data-armory-embed="skills" data-armory-ids="73013" '
    'data-armory-size="20"></span></li><li><span data-armory-embed="skills" data-armory-ids="73012" data-armory-size="20">'
    '</span> <i class="fas fa-arrow-right mx-1"></i> <span data-armory-embed="skills" data-armory-ids="73116" '
    'data-armory-size="20"></span></li></ol></span></div>')


class TheTwoWaysAPageWritesItsLoop(unittest.TestCase):
    def test_named_loops_in_the_order_the_loop_list_names_them(self) -> None:
        self.assertEqual([[73013, 73012, 73116], [shapes.SWAP], [10672, 30792]], shapes.loop_of(NAMED_LOOPS))

    def test_sequences_joined_by_arrows(self) -> None:
        _, page, _, _ = parsed()
        self.assertEqual(3, len(page["sequences"]))

    def test_a_step_the_log_lacks_does_not_stop_the_rest(self) -> None:
        log = shapes.log(json.loads(LOG))
        found, matched = build_module.first_repetition([73041, 13096, 72896, 73076], log["casts"])
        self.assertIsNone(found[1])
        self.assertEqual(3, matched)
        self.assertEqual([72896, 73076], [log["casts"][found[i]]["id"] for i in (2, 3)])


class ShapeChecks(unittest.TestCase):
    def test_a_page_with_no_log_is_refused(self) -> None:
        with self.assertRaisesRegex(shapes.ShapeChanged, "links no benchmark log"):
            shapes.build_page(PAGE.decode().replace("dps.report", "elsewhere.example"))

    def test_a_page_with_no_skill_sequence_is_refused(self) -> None:
        # Block 43, section 3: the refusal names every way Compass reads a loop now, none of which this page has.
        with self.assertRaisesRegex(shapes.ShapeChanged, "the build page's rotation has no loop Compass can read: no "
                                                         "skills joined by arrows, no named loops, no loop part or "
                                                         "loop table, no priority table or list"):
            shapes.build_page(PAGE.decode().replace("fa-arrow-right", "fa-arrow-left"))

    def test_a_log_with_no_rotation_is_refused(self) -> None:
        said = json.loads(LOG)
        said["players"][0]["rotation"] = []
        with self.assertRaisesRegex(shapes.ShapeChanged, "no rotation"):
            shapes.log(said)

    def test_a_list_that_lost_its_rows_is_refused(self) -> None:
        text = LIST.decode()
        forty_first = [m.start() for m in re.finditer(r"x-bind:class=", text)][40]
        with self.assertRaisesRegex(shapes.ShapeChanged, "at least 50"):
            shapes.benchmarks(text[:forty_first])


class TheBuildFile(unittest.TestCase):
    def setUp(self) -> None:
        self.row, self.page, self.log, _ = parsed()
        self.ref = Reference(REFERENCE)

    def test_the_slots_of_the_bar(self) -> None:
        bar = self.page["bar"]
        sets = {"A": ("Spear",)}
        slot = lambda s: self.ref.slot_of(s, profession="thief", bar=bar, sets=sets)  # noqa: E731
        self.assertEqual(("weapon2", "A"), slot(72896))      # a chain's follow-up: weapon skill 2, like its lead
        self.assertEqual(("weapon4", "A"), slot(72927))
        self.assertEqual(("utility2", ""), slot(13026))
        self.assertEqual(("utility2", ""), slot(56898))      # Prepare Thousand Needles flipped
        self.assertEqual(("profession2", ""), slot(77277))   # Mistburn Mortar, an artifact
        self.assertEqual(("profession2", ""), slot(76633))   # the log's Forged Surfer Dash, by the list's name
        self.assertEqual(("profession1", ""), slot(77397))
        self.assertEqual(("elite", ""), slot(77255))

    def test_the_loop_as_the_page_writes_it_timed_by_the_log(self) -> None:
        document, _ = build_module.make(self.row, self.page, self.log, self.ref, read_at="t", game_build=207970)
        loop = document["loop"]
        self.assertEqual([73041, 72896, 73076, 72927, 72896, 73076, 72927, 72896, 72904, 73005],
                         [s["skill_id"] for s in loop])
        self.assertEqual({"steps": 10, "matched": 10, "from_ms": 10000}, {k: document["loop_in_the_log"][k]
                                                                         for k in ("steps", "matched", "from_ms")})
        self.assertEqual([0, 1000, 1500, 2100, 2500, 3000, 4200, 4600, 5100, 5750], [s["ms"] for s in loop])
        self.assertEqual(["weapon2", "weapon2", "weapon2", "weapon4", "weapon2", "weapon2", "weapon4", "weapon2",
                          "weapon3", "weapon1"], [s["slot"] for s in loop])
        self.assertEqual(["Mantis Sting", "Entangling Asp"], [s["name"] for s in loop[:2]])
        self.assertEqual(400, loop[0]["duration"])
        self.assertTrue(all(s["note"] == "" for s in loop))

    def test_the_food_and_utility_from_the_page_with_the_logs_buffs_beside_them(self) -> None:
        document, _ = build_module.make(self.row, self.page, self.log, self.ref, read_at="t", game_build=207970)
        self.assertEqual({"item_id": 91878, "name": "Cilantro and Cured Meat Flatbread", "log_buff_id": 57409,
                          "log_buff_name": "Cilantro and Cured Meat Flatbread"}, document["food"])
        self.assertEqual((9476, 9967), (document["utility"]["item_id"], document["utility"]["log_buff_id"]))
        self.assertEqual(12345, document["log"]["dps"])
        self.assertIn("Snow Crows shows 23,456 beside the log; the log's own 12,345 is shown", document["disagreements"])
        self.assertEqual("Superior Rune of the Trapper", document["gear"]["rune"]["name"])
        self.assertEqual(18, document["gear"]["infusions"]["count"])

    def test_the_precast_as_the_page_lists_it(self) -> None:
        document, _ = build_module.make(self.row, self.page, self.log, self.ref, read_at="t", game_build=207970)
        self.assertEqual([13026, 13028, 77397, 56898, 72927, 77255], [s["skill_id"] for s in document["precast"]])
        self.assertEqual(["precast", "opener"], sorted({s["part"] for s in document["precast"]}, reverse=True))

    def test_a_step_the_log_never_cast_says_so(self) -> None:
        page = dict(self.page, sequences=[[73041, 72896], [13096]])   # 13096: a utility the benchmark never cast
        document, _ = build_module.make(self.row, page, self.log, self.ref, read_at="t", game_build=1)
        self.assertEqual(NO_CAST_IN_THE_LOG, document["loop"][2]["note"])
        self.assertIsNone(document["loop"][2]["ms"])
        precast = dict(self.page, precast=[13002])
        document, _ = build_module.make(self.row, precast, self.log, self.ref, read_at="t", game_build=1)
        self.assertEqual(BEFORE_THE_LOG, document["precast"][0]["note"])

    def test_the_simulators_order_matched_to_the_log_and_its_utility_overruled(self) -> None:
        preset = {"label": "Condition (Spear)", "up_to_date": True, "benchmark_dps": 42022,
                  "build_file": json.loads(PRESET_BUILD), "rotation_list": json.loads(PRESET_ROTATION)["rotation"]}
        document, order = build_module.make(self.row, self.page, self.log, self.ref, read_at="t", game_build=1,
                                            preset=preset)
        self.assertIn("the simulator's utility is Tuning Icicle; the page's Master Tuning Crystal is used "
                      "(the gear, the food and the utility come from the page)", document["disagreements"])
        rows = order["order"]
        self.assertEqual({"wait_ms": 30000}, rows[1])
        self.assertEqual({"combat_start": True}, rows[2])
        self.assertEqual((72927, -200), (rows[3]["skill_id"], rows[3]["ms"]))
        self.assertEqual(None, rows[-1]["ms"])          # Chak Shield: in the preset, not in the log
        self.assertEqual(1, order["counts"]["not_in_the_log"])
        self.assertNotIn("order", document)             # the preset's list stays on this PC


# ---------------------------------------------------------------- the pass --

class FakeSites:
    """The three hosts, answered from the samples: every address asked is written down."""

    def __init__(self, *, page: bytes = PAGE) -> None:
        self.page = page
        self.asked: list[str] = []

    def request(self, method: str, url: str, *, headers=None, timeout=None, body=None) -> HTTPResponse:  # noqa: ANN001
        self.asked.append(url)
        answers = {BENCHMARKS_URL: LIST, PAGE_URL: self.page,
                   f"https://dps.report/getJson?permalink={PERMALINK}": LOG,
                   SIMULATOR_MANIFEST.format(profession="thief"): MANIFEST,
                   SIMULATOR_RAW + "data/gw2/builds/thief/b-made.json": PRESET_BUILD,
                   SIMULATOR_RAW + "data/gw2/rotations/thief/r-made.json": PRESET_ROTATION}
        if url in answers:
            return HTTPResponse(200, url, Headers({"Content-Length": str(len(answers[url]) // 10)}), answers[url])
        return HTTPResponse(404, url, Headers(), b"")


def antiquary_record(name: str = "Seianyx") -> dict:
    """A made character whose active bar is the survey's build: Antiquary (77), a spear (Yassith's Impaler)."""
    return {"name": name, "value": {
        "name": name, "profession": "Thief", "level": 80,
        "build_tabs": [{"is_active": True, "build": {
            "specializations": [{"id": 28, "traits": [1164, 1292, 1291]}, {"id": 44, "traits": [1252, 1190, 1706]},
                                {"id": 77, "traits": [2346, 2431, 2348]}],
            "skills": {"heal": 13050, "utilities": [13037, 13026, 13028], "elite": 77255}}}],
        "equipment_tabs": [{"is_active": True, "equipment": [{"slot": "WeaponA1", "id": 73580, "stats": {"id": 1268}}]}]}}


def deadeye_record(name: str = "El Chavo") -> dict:
    """A Deadeye (58) with two pistols and a short bow: no benchmark build has those."""
    return {"name": name, "value": {
        "name": name, "profession": "Thief", "level": 80,
        "build_tabs": [{"is_active": True, "build": {
            "specializations": [{"id": 28, "traits": []}, {"id": 35, "traits": []}, {"id": 58, "traits": []}],
            "skills": {"heal": 13050, "utilities": [13002, 13035, 13046], "elite": 13082}}}],
        "equipment_tabs": [{"is_active": True, "equipment": [
            {"slot": "WeaponA1", "id": 95808, "stats": {"id": 161}}, {"slot": "WeaponA2", "id": 30693, "stats": {"id": 161}},
            {"slot": "WeaponB1", "id": 46771}]}]}}


class ThePass(unittest.TestCase):
    """The source as the refresh job's pass runs it: once per game build, and no request when nothing is new."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        reference = Path(self.settings.reference.directory)
        reference.mkdir(parents=True, exist_ok=True)
        for part in ("api-skills", "api-professions", "api-specializations", "api-items", "api-itemstats"):
            target = reference / part
            target.mkdir(parents=True, exist_ok=True)
            for f in (REFERENCE / part).iterdir():
                (target / f.name).write_bytes(f.read_bytes())
        self.reference = reference
        self.sites = FakeSites()
        self.records = [antiquary_record(), deadeye_record()]

    def store(self, build: int, *, only=None) -> tuple[ReferenceStore, SnowCrowsRotationsSource]:
        http = HttpClient(transport=self.sites, throttle_seconds=0.0, max_attempts=1)
        puller = Puller(self.reference / "rotations" / "requests.log", http=http, sleep=lambda s: None)
        source = SnowCrowsRotationsSource(puller=puller, only=only, addon_dir=self.root / "no-add-on",
                                          characters_of=lambda: (self.records, "2026-10-01T18:52:00+00:00", "x.jsonl.gz"))
        store = ReferenceStore(self.settings, [source])
        store.note_game_build(build)
        return store, source

    def logged(self) -> list[str]:
        path = self.reference / "rotations" / "requests.log"
        return path.read_text(encoding="utf-8").splitlines()[1:] if path.is_file() else []

    def test_one_pass_then_nothing_at_the_same_build_then_one_read_per_build_at_a_new_one(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        outcome = store.refresh("snowcrows-rotations")
        self.assertEqual("adopted", outcome.action, outcome.message)
        first = list(self.sites.asked)
        # Snow Crows' AccessiBuilds list after the benchmarks list (block 49, section 1(a)); these made sites have
        # none, so the pass goes on without it.
        self.assertEqual([BENCHMARKS_URL, ACCESSIBUILDS_URL, PAGE_URL, f"https://dps.report/getJson?permalink={PERMALINK}",
                          SIMULATOR_MANIFEST.format(profession="thief"), SIMULATOR_RAW + "data/gw2/builds/thief/b-made.json",
                          SIMULATOR_RAW + "data/gw2/rotations/thief/r-made.json"], first)
        self.assertEqual(7, len(self.logged()))
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        self.assertEqual(207970, said["game_build"])
        made = json.loads(build_path(self.reference, "thief", SLUG).read_text(encoding="utf-8"))
        self.assertEqual(("Condition Antiquary - Spear", 207970, 12345), (made["name"], made["game_build"], made["log"]["dps"]))
        self.assertTrue((self.reference / "rotations" / "rotation-sources" / "thief" / SLUG / "simulator-rotation.json").is_file())
        self.assertTrue((self.reference / "rotations" / "rotation-sources" / "thief" / SLUG / "order.json").is_file())

        # The same game build: not due, no request at all.
        store, _ = self.store(207970, only={SLUG})
        self.assertFalse(store.is_due("snowcrows-rotations")[0])
        self.assertEqual("not_due", store.refresh("snowcrows-rotations").action)
        self.assertEqual(first, self.sites.asked)
        self.assertEqual(7, len(self.logged()))

        # A new game build: the list once, and the build read once again.
        store, _ = self.store(207971, only={SLUG})
        self.assertEqual("adopted", store.refresh("snowcrows-rotations").action)
        again = self.sites.asked[len(first):]
        self.assertEqual(first, again)
        self.assertEqual(14, len(self.logged()))

    def test_a_page_that_changed_shape_keeps_the_old_file(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        before = build_path(self.reference, "thief", SLUG).read_text(encoding="utf-8")
        self.sites.page = PAGE.replace(b"dps.report", b"elsewhere.example")
        store, _ = self.store(207971, only={SLUG})
        store.refresh("snowcrows-rotations")
        self.assertEqual(before, build_path(self.reference, "thief", SLUG).read_text(encoding="utf-8"))
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        self.assertIn("kept: the new read was refused", said["builds"][SLUG]["said"])

    def test_a_page_refused_at_this_game_build_waits_for_the_next(self) -> None:
        self.sites.page = PAGE.replace(b"fa-arrow-right", b"fa-arrow-left")
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        asked = len(self.sites.asked)
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        self.assertEqual(207970, said["builds"][SLUG]["refused_at_game_build"])
        self.assertTrue((self.reference / "rotations" / "rotation-sources" / "thief" / SLUG / "page.html.gz").is_file())
        store, _ = self.store(207970, only={SLUG})
        self.assertFalse(store.is_due("snowcrows-rotations")[0])
        self.assertEqual(asked, len(self.sites.asked))

    def test_newer_code_makes_the_file_again_from_what_is_kept_with_no_request(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        asked = len(self.sites.asked)
        with mock.patch.object(build_module, "MADE_BY", build_module.MADE_BY + 1):
            store, _ = self.store(207970, only={SLUG})
            self.assertTrue(store.is_due("snowcrows-rotations")[0])
            self.assertEqual("adopted", store.refresh("snowcrows-rotations").action)
            made = json.loads(build_path(self.reference, "thief", SLUG).read_text(encoding="utf-8"))
            self.assertEqual(build_module.MADE_BY, made["made_by"])
        self.assertEqual(asked, len(self.sites.asked))

    def test_the_golden_question_asks_the_builds_read(self) -> None:
        from compass.contracts.golden import _every_character_has_its_build_or_its_sentence as ask

        self.assertTrue(ask({"settings": self.settings})[0], "it waits while nothing is read")
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        ok, got, _ = ask({"settings": self.settings})
        self.assertTrue(ok, got)
        # Block 43, section 3: every build of the pick lists counted, in the health page's words.
        self.assertIn("rotations: 8 builds, 1 read, 0 cannot be read, 7 not read yet; 1 build read, each loop timed "
                      "by its own log, every other with its reason (a pass limited to 1 of them", got)
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        said["limited_to"] = None
        said["builds"] = {}                       # no build at all in an unlimited pass: the one refusal (block 44)
        builds_path(self.reference).write_text(json.dumps(said), encoding="utf-8")
        ok, got, _ = ask({"settings": self.settings})
        self.assertFalse(ok)
        self.assertEqual("the copy holds no build: not one build of the pick lists was read", got)
        said.pop("counts")                        # a builds.json older code made: the question waits
        builds_path(self.reference).write_text(json.dumps(said), encoding="utf-8")
        ok, got, waits = ask({"settings": self.settings})
        self.assertEqual((True, ""), (ok, got))
        self.assertIn("read by older code", waits)

    def test_every_request_is_written_down_with_its_host_path_and_bytes(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        cells = self.logged()[3].split("\t")
        self.assertEqual(("dps.report", f"/getJson?permalink={PERMALINK}", "200", str(len(LOG))), tuple(cells[1:5]))

    def test_a_host_not_on_the_list_is_never_asked(self) -> None:
        puller = Puller(self.root / "r.log", http=HttpClient(transport=self.sites, throttle_seconds=0.0), sleep=lambda s: None)
        with self.assertRaisesRegex(Exception, "not one of the rotation puller's hosts"):
            puller.get("https://example.com/")
        self.assertEqual([], self.sites.asked)


class TheMatch(unittest.TestCase):
    def setUp(self) -> None:
        _, _, _, self.rows = parsed()
        self.ref = Reference(REFERENCE)

    def test_his_bar_matched_or_the_sentence_with_the_builds_to_pick_from(self) -> None:
        answered = match.match([antiquary_record(), deadeye_record()], self.rows, self.ref)
        antiquary, deadeye = answered
        self.assertEqual(SLUG, antiquary["matched"]["slug"])
        self.assertIn("Thief, Antiquary, Spear; condition by the gear's stats", antiquary["why"])
        self.assertIsNone(deadeye["matched"])
        self.assertEqual("no benchmark build matches El Chavo's bar: Thief, Deadeye, Pistol & Pistol / Shortbow",
                         deadeye["sentence"])
        self.assertTrue(deadeye["choices"])
        # Every build of his profession since block 49 (section 3), not his elite specialisation's alone.
        self.assertTrue(all(c["profession"] == "thief" for c in deadeye["choices"]))
        self.assertTrue({"Deadeye", "Antiquary"} <= {c["specialisation"] for c in deadeye["choices"]})

    def test_every_character_has_its_pick_list_the_match_only_orders_it(self) -> None:
        """Block 42, section 2(b) (his 167), widened by block 49 (section 3; his 337): EVERY build of his profession,
        the specialisations in alphabetical order (the core profession's last), within each the builds his bar matches
        first - the likeliest as "matched" - then the rest in the gear's order; none left out, and nothing picked."""
        antiquary, deadeye = match.match([antiquary_record(), deadeye_record()], self.rows, self.ref)
        thieves = [r["slug"] for r in self.rows if r["profession"] == "thief"]
        self.assertEqual(sorted(thieves), sorted(c["slug"] for c in antiquary["choices"]), "every thief build")
        specs = [c["specialisation"] for c in antiquary["choices"]]
        self.assertEqual(sorted(specs, key=lambda s: (s == "Thief", s)), specs, "the specialisations in a fixed order")
        first_antiquary = next(c for c in antiquary["choices"] if c["specialisation"] == "Antiquary")
        self.assertEqual(SLUG, first_antiquary["slug"], "the likeliest first within its specialisation")
        self.assertEqual(antiquary["matched"]["slug"], first_antiquary["slug"])
        self.assertEqual("", antiquary["sentence"])
        self.assertIsNone(antiquary["pick"])
        self.assertEqual(sorted(thieves), sorted(c["slug"] for c in deadeye["choices"]))
        # In the gear's order where his bar matches none, within each specialisation: a "Power" build before a
        # "Condition" one for gear without condition damage, damage before boons, then Snow Crows' own order.
        deadeyes = [c for c in deadeye["choices"] if c["specialisation"] == "Deadeye"]
        kinds = [c["name"].split(" ")[0].lower() for c in deadeyes]
        self.assertEqual(sorted(kinds, key=lambda k: k != "power"), kinds)

    def test_every_build_of_every_pick_list_is_read(self) -> None:
        """Block 43, section 3 (his 241): every build of every character's pick list is read at a game update - no pick
        ever says "not read yet", and nothing has to travel from the PC he picks on."""
        answered = match.match([antiquary_record(), deadeye_record()], self.rows, self.ref)
        source = SnowCrowsRotationsSource(addon_dir=temp_root() / "no-add-on")
        every = {c["slug"] for entry in answered for c in entry["choices"]}
        antiquaries = {r["slug"] for r in self.rows if r["profession"] == "thief" and r.get("specialisation") == "Antiquary"}
        self.assertEqual(every, set(source._to_pull(answered)))
        self.assertTrue(antiquaries <= every, "the matched character's whole list too, not its likeliest alone")

    def test_rotation_1s_set_when_asked_for(self) -> None:
        """Block 42, section 2(b)'s set, kept behind ``pull_every_choice``: the likeliest of a character his bar
        matches, his pick, and every build of a no-match character's list."""
        answered = match.match([antiquary_record(), deadeye_record()], self.rows, self.ref)
        source = SnowCrowsRotationsSource(addon_dir=temp_root() / "no-add-on")
        source.pull_every_choice = False
        # A no-match character's whole list is every build of its profession since block 49.
        deadeyes = {r["slug"] for r in self.rows if r["profession"] == "thief"}
        self.assertEqual({SLUG} | deadeyes, set(source._to_pull(answered)))
        other = answered[0]["choices"][1]["slug"]
        answered[0]["pick"] = other
        self.assertEqual({SLUG, other} | deadeyes, set(source._to_pull(answered)), "and his pick")

    def test_a_bar_with_no_elite_says_so(self) -> None:
        core = deadeye_record("Mule")
        core["value"]["build_tabs"][0]["build"]["specializations"] = [{"id": None, "traits": []}] * 3
        answered = match.match([core], self.rows, self.ref)
        self.assertEqual("no benchmark build matches Mule's bar: Thief, no elite specialisation, "
                         "Pistol & Pistol / Shortbow", answered[0]["sentence"])

    def test_his_pick_is_read_from_the_add_ons_own_settings(self) -> None:
        root = temp_root()
        (root / "overlay.json").write_text(json.dumps({"rotation_picks": {"El Chavo": "made-p-deadeye-axe",
                                                                          "Seianyx": SLUG}}), encoding="utf-8")
        answered = match.match([deadeye_record(), antiquary_record()], self.rows, self.ref, match.read_picks(root))
        self.assertEqual("made-p-deadeye-axe", answered[0]["pick"])
        self.assertEqual(SLUG, answered[1]["pick"], "a character whose bar matches is picked for too (block 42, 2(b))")

    def test_requests_log_writes_every_attempt_retries_included(self) -> None:
        """Block 42, section 2(f) (the rotation check's 176): one line per attempt, not one per address."""
        answers = [HTTPResponse(502, BENCHMARKS_URL, Headers(), b"busy"),
                   HTTPResponse(200, BENCHMARKS_URL, Headers({"Content-Length": "9"}), b"the list!")]

        class Busy:
            def request(self, method, url, *, headers=None, timeout=None, body=None):  # noqa: ANN001, ANN201
                return answers.pop(0)

        root = temp_root()
        from tests.compass_support import FakeClock

        http = HttpClient(transport=Busy(), throttle_seconds=0.0, max_attempts=2, clock=FakeClock())
        puller = Puller(root / "requests.log", http=http, sleep=lambda s: None)
        self.assertEqual(b"the list!", puller.get(BENCHMARKS_URL))
        lines = (root / "requests.log").read_text(encoding="utf-8").splitlines()[1:]
        self.assertEqual(2, len(lines), lines)
        self.assertEqual(("snowcrows.com", "/benchmarks", "502", "0"), tuple(lines[0].split("\t")[1:5]))
        self.assertTrue(lines[0].split("\t")[6], "the retried attempt says its problem")
        self.assertEqual(("snowcrows.com", "/benchmarks", "200", "9", "9", ""), tuple(lines[1].split("\t")[1:7]))
        self.assertEqual(2, puller.made)

    def test_the_tidiness_of_the_merge(self) -> None:
        """Block 42, section 2(f): everywhere.py lists rotation 1's names once; skills.py says eighteen slots."""
        from compass import everywhere
        from compass.rotations import skills

        self.assertEqual(len(everywhere.__all__), len(set(everywhere.__all__)))
        self.assertEqual(18, len(skills.SLOTS))
        source = Path(skills.__file__).read_text(encoding="utf-8")
        self.assertIn("THE SLOTS are the eighteen the add-on learns keys for", source)
        self.assertIn("#: The eighteen slots", source)
        self.assertNotIn("thirteen", source)

    def test_two_sets_of_the_page_are_two_sets_of_his(self) -> None:
        self.assertTrue(match.sets_match([("Rifle",), ("Dagger", "Dagger")], {"A": ("Rifle",), "B": ("Dagger", "Dagger")}))
        self.assertFalse(match.sets_match([("Dagger", "Dagger"), ("Dagger", "Dagger")], {"A": ("Dagger", "Dagger")}))
        self.assertFalse(match.sets_match([("Spear",)], {"A": ("Staff",)}))


if __name__ == "__main__":
    unittest.main()
