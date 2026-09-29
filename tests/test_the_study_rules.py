"""The rules of the diminishing-returns study, in the product (block DR1, section 2).

The picture of 28 September measured every rule on his data (its drlib.py); the product reads the
master records instead of the picture's copies.  These tests build a small world of records - the
positions and an own track, the karma record, the drop record and Black Box's archive, the game's
map list - and hold each rule to its words: a run and its 10-minute gap, a drop tied to the first
kill at or after it within 6 s, the blocks of 25, the five maps by name, the window's plain line
and its detail adding up, the characters table.  The truths on his real data are the block's own
(prompts/block-dr1-runs).
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import unittest
from pathlib import Path

from compass.karma import sources
from compass.karma.record import marked
from compass.karma.study import Study, before_plain, block_summary, blocks_of_25, since_plain

from tests.compass_support import temp_root

UTC = _dt.timezone.utc
T0 = _dt.datetime(2026, 9, 27, 20, 0, tzinfo=UTC).timestamp()
SANDSWEPT, KOURNA, DRAGONFALL, DRAGONFALL_STORY, BITTERFROST, MISTLOCK, SIXTH = 1271, 1288, 1317, 1318, 1178, 1206, 1999
MAPS = [(SANDSWEPT, "Sandswept Isles", "Public"), (KOURNA, "Domain of Kourna", "Public"),
        (1263, "Domain of Istan", "Public"), (1301, "Jahai Bluffs", "Public"), (DRAGONFALL, "Dragonfall", "Public"),
        (DRAGONFALL_STORY, "Dragonfall", "Instance"), (BITTERFROST, "Bitterfrost Frontier", "Public"),
        (MISTLOCK, "Mistlock Sanctuary", "Public"), (SIXTH, "A Sixth Map", "Public")]


def stamp(t: float) -> str:
    return _dt.datetime.fromtimestamp(t, UTC).isoformat()


def z(t: float) -> str:
    return _dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class AWorld:
    """A small world of records under a temporary folder."""

    def __init__(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.reference = self.root / "reference"
        (self.reference / "api-maps").mkdir(parents=True)
        (self.reference / "api-maps" / "maps.jsonl").write_text(
            "".join(json.dumps({"id": i, "name": n, "type": t}) + "\n" for i, n, t in MAPS), encoding="utf-8")
        (self.reference / "api-items").mkdir(parents=True)
        (self.reference / "api-items" / "items.jsonl").write_text(json.dumps(
            {"id": 86374, "name": "Karmic Retribution", "description": "Double-click to gain 200 karma.",
             "rarity": "Masterwork", "icon": "https://render.guildwars2.com/kr.png"}) + "\n", encoding="utf-8")
        self.master = self.state / "karma"
        self.master.mkdir(parents=True)
        self.addon = self.root / "addon-karma"
        self.addon.mkdir()
        (self.state / "drops").mkdir(parents=True)
        self.archive = self.root / "archive.db"
        self.readings: dict[str, list[tuple[float, int, str, bool]]] = {}
        self.lines: list[bytes] = []
        self.drops: list[dict] = []

    # -- what the world holds
    def be(self, character: str, map_id: int, start: float, end: float, *, every: float = 10.0,
           machine: str = "CHINO-DESKTOP", own: bool = False) -> None:
        t = start
        while t <= end:
            self.readings.setdefault("own" if own else "heard", []).append((t, map_id, character, own, machine))
            t += every

    def kill(self, character: str, t: float, species: int = 5175, name: str = "Mark II Golem") -> None:
        self.lines.append(json.dumps({"t": z(t), "kind": "tagged", "character": character, "species": species,
                                      "name": name, "killing_blow": True}).encode())

    def drop(self, character: str, t: float, *, kr: int = 1, karma: int = 0, machine: str = "DEDICATED-PC") -> None:
        at = _dt.datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f") + "0+00:00"
        items = [[86374, kr]] if kr else []
        currencies = [[2, karma]] if karma else []
        key = f"{character}|{at}|{','.join([f'i:{i}:{d}' for i, d in items] + [f'c:{i}:{d}' for i, d in currencies])}"
        self.drops.append({"kind": "drop", "key": f"drflive:x:{len(self.drops)}:{machine}", "drop_key": key, "at": at,
                           "character": character, "items": items, "currencies": currencies, "machine": machine,
                           "heard_at": at})

    def write(self) -> None:
        folder = self.state / "positions"
        (folder / "own" / "CHINO-DESKTOP").mkdir(parents=True, exist_ok=True)
        for kind, rows in self.readings.items():
            path = (folder / "own" / "CHINO-DESKTOP" / "2026-09-27.jsonl") if kind == "own" else (folder / "2026-09-27.jsonl")
            with path.open("w", encoding="utf-8") as out:
                for t, map_id, character, _own, machine in sorted(rows):
                    out.write(json.dumps({"position": {"machine": machine, "character": character, "map_id": map_id,
                                                       "at": stamp(t), "ui": {"in_combat": False}}}) + "\n")
        (self.master / "2026-09-27.jsonl").write_bytes(
            b"".join(marked(raw, "CHINO-DESKTOP", "2026-09-28T00:00:00+00:00") for raw in self.lines))
        with (self.state / "drops" / "drops.jsonl").open("w", encoding="utf-8") as out:
            for row in self.drops:
                out.write(json.dumps(row) + "\n")

    def study(self, *, archive: bool = False) -> Study:
        self.write()
        made = Study(sources.Positions(self.state), sources.Karma(self.master, machine="DEDICATED-PC"),
                     sources.Drops([self.state / "drops" / "drops.jsonl"], self.archive if archive else None),
                     sources.Reference(self.reference))
        made.refresh()
        return made


def a_farming_evening() -> AWorld:
    """Ana on Sandswept Isles 20:00-20:30 (UTC), 30 kills 20 s apart from 20:01, a drop 2 s before each
    of the first 20; then 5 kills 11 minutes after the last; then logged out."""
    world = AWorld()
    world.be("Ana", SANDSWEPT, T0, T0 + 30 * 60)
    for n in range(30):
        world.kill("Ana", T0 + 60 + 20 * n)
        if n < 20:
            world.drop("Ana", T0 + 60 + 20 * n - 2)
    last = T0 + 60 + 20 * 29
    for n in range(5):
        world.kill("Ana", last + 11 * 60 + 10 * n)
    return world


class RunsAndTies(unittest.TestCase):
    def test_a_run_ends_at_a_gap_over_ten_minutes(self) -> None:
        study = a_farming_evening().study()
        runs = study.runs_for("Ana", 0, T0 + 3600)
        self.assertEqual([30, 5], [len(r["kills"]) for r in runs])
        self.assertEqual([20, 0], [r["kr_total"] for r in runs])

    def test_a_drop_ties_to_the_first_kill_at_or_after_it_within_6_s(self) -> None:
        world = AWorld()
        world.be("Ana", SANDSWEPT, T0, T0 + 600)
        for t in (100, 200, 300):
            world.kill("Ana", T0 + t)
        world.drop("Ana", T0 + 96)       # 4 s before a kill: tied
        world.drop("Ana", T0 + 193)      # 7 s before the next kill: untied
        world.drop("Ana", T0 + 300)      # at the kill itself: tied
        world.drop("Ana", T0 + 302)      # after the last kill: untied
        world.drop("Ana", T0 + 94)       # 6 s before the run's first kill: outside the run's window
        study = world.study()
        run = study.runs_for("Ana", 0, T0 + 600)[0]
        self.assertEqual([1, 0, 1], run["kr_of"])
        self.assertEqual(2, run["kr_unmatched"], "the drops of 193 and 302; the one of 94 is not the run's")

    def test_a_cluster_on_a_map_that_pays_nothing_is_no_run(self) -> None:
        world = AWorld()
        world.be("Ana", BITTERFROST, T0, T0 + 600)
        world.kill("Ana", T0 + 100)
        study = world.study()
        self.assertEqual([], study.runs_for("Ana", 0, T0 + 600))
        self.assertEqual(1, len(study.kill_clusters_for("Ana", 0, T0 + 600)))


class BlocksOfTwentyFive(unittest.TestCase):
    def test_the_rate_is_the_drops_out_of_25_and_the_filling_block_its_share_of_25(self) -> None:
        kills = [(float(i), 1, "x") for i in range(27)]
        kr_of = [1] * 20 + [0] * 5 + [1, 0]
        blocks = blocks_of_25(kills, kr_of)
        self.assertEqual([(25, 20, 80, False), (2, 1, 50, True)], [(b["n"], b["kr"], b["pct"], b["filling"]) for b in blocks])
        self.assertEqual(4, blocks[1]["pct_of_25"])
        said = block_summary({"blocks": blocks, "kills": kills, "kr_total": 21})
        self.assertEqual((False, 20, 80, 20, 80), (said["under25"], said["first_kr"], said["first_pct"],
                                                    said["last_kr"], said["last_pct"]))

    def test_a_run_under_25_kills_says_its_own_total(self) -> None:
        kills = [(float(i), 1, "x") for i in range(4)]
        blocks = blocks_of_25(kills, [0, 1, 0, 0])
        said = block_summary({"blocks": blocks, "kills": kills, "kr_total": 1})
        self.assertEqual((True, 4, 1, 25), (said["under25"], said["n"], said["last_kr"], said["last_pct"]))


class TheMapsThatPay(unittest.TestCase):
    def test_the_five_by_name_from_the_game_s_own_list_the_open_map_first(self) -> None:
        study = AWorld().study()
        found = study.five_map_ids()
        self.assertEqual({"Sandswept Isles": [SANDSWEPT], "Domain of Kourna": [KOURNA], "Domain of Istan": [1263],
                          "Jahai Bluffs": [1301], "Dragonfall": [DRAGONFALL]}, found)
        self.assertEqual({SANDSWEPT, KOURNA, 1263, 1301, DRAGONFALL}, study.kr_map_ids())

    def test_a_drop_on_a_sixth_map_makes_it_pay_from_its_moment(self) -> None:
        world = AWorld()
        world.be("Ana", SIXTH, T0, T0 + 600)
        world.drop("Ana", T0 + 300)
        study = world.study()
        self.assertNotIn(SIXTH, study.at(T0 + 299).kr_map_ids())
        self.assertIn(SIXTH, study.at(T0 + 300).kr_map_ids())

    def test_a_drop_heard_while_nothing_said_where_he_stood_makes_no_map_pay(self) -> None:
        world = AWorld()
        world.be("Monitored", MISTLOCK, T0, T0 + 60)
        world.drop("Monitored", T0 + 3 * 86400)   # three days later, no reading near it
        study = world.study()
        self.assertEqual(MISTLOCK, study.map_at("Monitored", T0 + 3 * 86400), "the picture's rule would say Mistlock")
        self.assertIsNone(study.map_where("Monitored", T0 + 3 * 86400))
        self.assertNotIn(MISTLOCK, study.at(T0 + 4 * 86400).kr_map_ids())


class TheWindowsWords(unittest.TestCase):
    def test_since_the_run_the_plain_line_counts_the_whole_window_and_the_detail_adds_up(self) -> None:
        world = a_farming_evening()
        world.be("Ana", BITTERFROST, T0 + 3 * 3600, T0 + 3 * 3600 + 20 * 60)
        study = world.study()
        runs = study.runs_for("Ana", 0, T0 + 5 * 3600)
        story = study.window_story("Ana", runs[-1]["end"], T0 + 3 * 3600 + 20 * 60)
        # The last kill at 20:22:20; on Sandswept Isles until 20:30 (7.7 min), logged out until 23:00
        # (2.5 h), then 20 min on Bitterfrost Frontier: 27.7 min played, rounded to the minute, and
        # the detail's minutes shared out by the largest remainder so they add up to it.
        self.assertEqual("Since the run: played 28 min, logged out 3 h. Now on Bitterfrost Frontier.", since_plain(story))
        self.assertEqual("8 min on Sandswept Isles without fighting, then logged out 3 h there, then 20 min on "
                         "Bitterfrost Frontier without fighting.", study.detail_sentence(story["parts"]))
        self.assertEqual("equal", story["sum_check"]["verdict"])

    def test_the_before_it_plain_line(self) -> None:
        self.assertEqual("Straight after the run before.", before_plain({"played_minutes": 0.2, "out_minutes": 0}))
        self.assertEqual("Played 22 min before it.", before_plain({"played_minutes": 22.1, "out_minutes": 0}))
        self.assertEqual("Not played, logged out 93 h before it.", before_plain({"played_minutes": 0, "out_minutes": 93 * 60}))
        self.assertEqual("Played 33 min, logged out 1 h before it.",
                         before_plain({"played_minutes": 33.1, "out_minutes": 65.6}))

    def test_more_than_three_stretches_begin_the_last_of_it(self) -> None:
        world = AWorld()
        for n, map_id in enumerate((BITTERFROST, MISTLOCK, BITTERFROST, MISTLOCK)):
            world.be("Ana", map_id, T0 + n * 600, T0 + n * 600 + 300)
        world.be("Ana", SANDSWEPT, T0 + 4 * 600, T0 + 4 * 600 + 300)
        world.kill("Ana", T0 + 4 * 600 + 200)
        study = world.study()
        story = study.window_story("Ana", T0, T0 + 4 * 600 + 200)
        self.assertTrue(study.detail_sentence(story["parts"]).startswith("The last of it: "))
        self.assertEqual('"The last of it:" (plain line larger)', story["sum_check"]["verdict"])


class TheCharactersTable(unittest.TestCase):
    def test_who_is_in_it_and_in_what_order(self) -> None:
        world = a_farming_evening()
        world.be("Remamis", BITTERFROST, T0, T0 + 600, machine="LAPTOP")
        world.kill("Remamis", T0 + 100)                  # a kill, no Karmic Retribution ever
        world.drop("Babyrasta", T0 - 9 * 86400)          # a drop before any kill was counted
        study = world.study()
        rows = study.table_rows(T0 + 3600)
        self.assertEqual(["Ana", "Remamis", "Babyrasta"], [r["character"] for r in rows])
        self.assertEqual([False, True, True], [r["no_kill_data"] for r in rows])
        self.assertEqual("no_kr_kills", rows[1]["kind"])
        self.assertEqual("kr_before_kill_counts", rows[2]["kind"])
        self.assertEqual(5, rows[0]["run_kills"], "the last run: the five after the gap")

    def test_the_karma_one_gives_is_read_from_the_item_s_own_words(self) -> None:
        self.assertEqual(200, AWorld().study().kr_item_karma()["karma"])


class WhatTheStudyReads(unittest.TestCase):
    def test_one_row_per_drop_the_two_hearings_folded_and_the_archive_before_the_record(self) -> None:
        world = AWorld()
        world.drop("Ana", T0 + 10, machine="DEDICATED-PC")
        world.drops.append(dict(world.drops[-1], key="drflive:y:0:CHINO", machine="CHINO-DESKTOP"))  # the other hearing
        world.drop("Ana", T0 + 20, kr=-1, karma=200)     # a double-click: Karma in, one Karmic Retribution out
        with sqlite3.connect(world.archive) as db:
            db.executescript("""
                CREATE TABLE events (id INTEGER PRIMARY KEY, dedup_key TEXT, occurred_at TEXT, machine TEXT, character TEXT,
                  entity_kind TEXT, entity_id INTEGER, quantity INTEGER, map_id INTEGER, activity TEXT,
                  unit_price_copper INTEGER, price_basis TEXT, source_entity_id INTEGER, magic_find INTEGER);
                CREATE TABLE items (id INTEGER, name TEXT, rarity TEXT, icon_url TEXT, tradable INTEGER, item_type TEXT);
                CREATE TABLE currencies (id INTEGER, name TEXT, icon_url TEXT);
                CREATE TABLE maps (id INTEGER, name TEXT);
                CREATE TABLE event_class (dedup_key TEXT, class TEXT, reason TEXT);""")
            at = world.drops[0]["at"]
            rows = [(1, "a", at, "X", "Ana", "item", 86374, 1),              # the same drop the record holds
                    (2, "b", "2026-09-20T10:00:00.0000000+00:00", "X", "Ana", "item", 86374, 3),
                    (3, "c", "2026-09-20T11:00:00.0000000+00:00", "X", "Ana", "item", 86374, 1)]
            db.executemany("INSERT INTO events (id, dedup_key, occurred_at, machine, character, entity_kind, entity_id,"
                           " quantity) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
            db.execute("INSERT INTO event_class VALUES ('c', 'move', 'moved between characters')")
        study = world.study(archive=True)
        self.assertEqual([3, 1], [d.q for d in study.drops.kr], "the archive's older drop, then the record's one")
        self.assertEqual([200], [d.q for d in study.drops.karma])
        self.assertEqual(200, study.karma_in("Ana", T0, T0 + 60))

    def test_this_pc_s_own_add_on_file_is_read_in_place_of_its_lines_in_the_master(self) -> None:
        world = a_farming_evening()
        world.write()
        own = world.addon / "2026-09-27.jsonl"
        own.write_bytes(b"\n".join(world.lines + [b"not JSON"]) + b"\n")
        extra = json.dumps({"t": z(T0 + 5000), "kind": "tagged", "character": "Ana", "species": 1,
                            "name": "Crab", "killing_blow": True}).encode()
        with own.open("ab") as out:
            out.write(extra + b"\n")                       # a kill the master has not had yet
        karma = sources.Karma(world.master, addon=world.addon, machine="CHINO-DESKTOP")
        karma.refresh()
        self.assertEqual(36, len(karma.addon_kills["Ana"]), "the 35 once, and the newest from the add-on's own file")
        self.assertEqual(1, karma.unreadable)
        elsewhere = sources.Karma(world.master, machine="DEDICATED-PC")
        elsewhere.refresh()
        self.assertEqual(35, len(elsewhere.addon_kills["Ana"]))

    def test_an_own_row_takes_the_second_the_recorder_heard(self) -> None:
        world = AWorld()
        world.be("Ana", SANDSWEPT, T0, T0 + 30)
        world.be("Ana", KOURNA, T0, T0 + 30, own=True)
        study = world.study()
        self.assertEqual([KOURNA] * 4, study.positions_for("Ana")[1])


if __name__ == "__main__":
    unittest.main()
