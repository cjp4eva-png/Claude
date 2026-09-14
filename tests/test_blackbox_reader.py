"""Reading Black Box's archive: read-only, and never a move.

The archive belongs to the recorder on the computer he plays on.  Compass reads
it; a write, a lock or a copy would be Compass interfering with the thing that
is recording his drops.  These build an archive of their own with the same
shape, so the tests say the same thing on a machine that has never seen his.
"""

from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

from compass import blackbox

from tests.compass_support import temp_root

#: The tables Compass reads, as the real archive declares them (schema 1,
#: read on 2026-09-14).
SCHEMA = """
CREATE TABLE schema_version (version INTEGER, applied_at TEXT);
CREATE TABLE events (id INTEGER PRIMARY KEY, dedup_key TEXT, source_id INTEGER, machine TEXT,
                     occurred_at TEXT, recorded_at TEXT, character TEXT, magic_find INTEGER,
                     entity_kind TEXT, entity_id INTEGER, quantity INTEGER, map_id INTEGER,
                     activity TEXT, unit_price_copper INTEGER, price_basis TEXT,
                     cost_unit_copper INTEGER, source_entity_id INTEGER,
                     pos_x REAL, pos_y REAL, pos_z REAL);
CREATE TABLE event_class (dedup_key TEXT, class TEXT, reason TEXT, evidence TEXT,
                          classified_at TEXT);
CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, rarity TEXT, item_type TEXT,
                    icon_url TEXT, vendor_value INTEGER, tradable INTEGER, updated_at TEXT,
                    flags TEXT, variant TEXT, magic_find_affected INTEGER,
                    magic_find_source TEXT, description TEXT, level INTEGER,
                    chat_link TEXT, historical INTEGER);
CREATE TABLE maps (id INTEGER PRIMARY KEY, name TEXT, region TEXT, type TEXT, updated_at TEXT);
CREATE TABLE currencies (id INTEGER PRIMARY KEY, name TEXT, icon_url TEXT, updated_at TEXT);
CREATE TABLE sources (id INTEGER PRIMARY KEY, kind TEXT, identity TEXT, machine TEXT,
                      label TEXT, imported_at TEXT, rows_seen INTEGER, rows_imported INTEGER,
                      rows_duplicate INTEGER, rows_invalid INTEGER, covers_from TEXT,
                      covers_to TEXT);
"""


def an_archive(root: Path) -> Path:
    """A small archive with one drop, one move and one currency row."""
    path = root / "archive.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
    conn.execute("INSERT INTO items VALUES (39620,'Queen Bee Infusion','Ascended','UpgradeComponent',"
                 "'q.png',0,1,'',NULL,NULL,0,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO items VALUES (24295,'Vial of Powerful Blood','Rare','CraftingMaterial',"
                 "'v.png',0,1,'',NULL,NULL,1,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO items VALUES (8932,'Half-Eaten Backpack','Exotic','Container',"
                 "'b.png',0,0,'',NULL,NULL,0,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO maps VALUES (1330,'Hearth''s Glow','Tyria','Public','')")
    conn.execute("INSERT INTO currencies VALUES (1,'Coin','c.png','')")
    conn.execute("INSERT INTO sources VALUES (1,'drf','x','CHINO-DESKTOP','',"
                 "'',0,0,0,0,'','')")
    rows = [
        # a drop: a vial out of a backpack
        (1, "k1", 1, "CHINO-DESKTOP", "2026-09-14T06:00:00+00:00", "", "Babyrasta", 0,
         "item", 24295, 1, 1330, "drf-live", 4000, "live", None, 8932, 0.0, 0.0, 0.0),
        # a move: an infusion that came back
        (2, "k2", 1, "CHINO-DESKTOP", "2026-09-14T06:01:00+00:00", "", "Babyrasta", 0,
         "item", 39620, 1, 1330, "drf-live", 900000, "live", None, None, 0.0, 0.0, 0.0),
        # coin
        (3, "k3", 1, "CHINO-DESKTOP", "2026-09-14T06:02:00+00:00", "", "Babyrasta", 0,
         "currency", 1, 111, 1330, "drf-live", None, None, None, 8932, 0.0, 0.0, 0.0),
    ]
    conn.executemany("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")", rows)
    conn.execute("INSERT INTO event_class VALUES ('k2','move',"
                 "'it left your bags again 4 seconds later, in the same play session',NULL,'')")
    conn.commit()
    conn.close()
    return path


class ReadingItTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.path = an_archive(self.root)
        self.archive = blackbox.Archive(self.path)

    def test_it_says_which_schema_it_read(self) -> None:
        self.assertEqual(1, self.archive.schema_version())
        self.assertEqual(1, blackbox.KNOWN_SCHEMA)

    def test_the_counts_it_reports_are_the_archives_own(self) -> None:
        counts = self.archive.table_counts()
        self.assertEqual(3, counts["events"])
        self.assertEqual(1, counts["event_class"])
        self.assertEqual(1, counts["classed_move"])
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                             counts["events"])

    def test_it_is_opened_read_only(self) -> None:
        """Not even a journal beside the file.  A write through this connection
        has to fail, or Compass is interfering with the recorder."""
        self.assertIn("mode=ro", self.archive.uri())
        with self.archive.open() as conn:
            with self.assertRaises(sqlite3.OperationalError) as caught:
                conn.execute("DELETE FROM events")
            self.assertIn("readonly", str(caught.exception).lower())

    def test_a_share_is_spelled_with_four_slashes(self) -> None:
        """Path.as_uri writes \\\\server\\share as file://server/... and SQLite
        refuses that; it reads the machine name as a URI authority."""
        said = blackbox.Archive(r"\\\\192.168.1.88\\NAZ\\x\\archive.db").uri()
        self.assertTrue(said.startswith("file:////192.168.1.88/NAZ/"), said)
        self.assertTrue(said.endswith("?mode=ro"), said)

    def test_the_names_come_off_the_archives_own_tables(self) -> None:
        feed = self.archive.feed(day="2026-09-14")
        by_name = {e.name: e for e in feed}
        self.assertIn("Vial of Powerful Blood", by_name)
        vial = by_name["Vial of Powerful Blood"]
        self.assertEqual("Rare", vial.rarity)
        self.assertEqual("Hearth's Glow", vial.map_name)
        self.assertEqual("Half-Eaten Backpack", vial.source_name)
        self.assertEqual("Babyrasta", vial.character)

    def test_a_currency_row_reads_as_its_currency(self) -> None:
        coin = next(e for e in self.archive.feed(day="2026-09-14") if e.entity_kind == "currency")
        self.assertEqual("Coin", coin.name)
        self.assertTrue(coin.is_coin)
        self.assertEqual("", coin.rarity, "a currency has no rarity")

    def test_what_black_box_classed_as_a_move_arrives_marked(self) -> None:
        moved = next(e for e in self.archive.feed(day="2026-09-14") if e.name == "Queen Bee Infusion")
        self.assertEqual("move", moved.classed)
        self.assertTrue(moved.is_move)
        self.assertIn("left your bags again", moved.class_reason)

    def test_the_history_of_an_item_leaves_moves_out(self) -> None:
        self.assertEqual([], self.archive.history_for(39620), "the infusion only ever moved")
        self.assertEqual(1, len(self.archive.history_for(24295)))

    def test_a_thing_nobody_priced_is_not_worth_nothing(self) -> None:
        coin = next(e for e in self.archive.feed(day="2026-09-14") if e.is_coin)
        self.assertIsNone(coin.worth, "no price on record is not a price of zero")
        vial = next(e for e in self.archive.feed(day="2026-09-14") if e.entity_id == 24295)
        self.assertEqual(4000, vial.worth)

    def test_a_missing_archive_is_an_answer_not_a_crash(self) -> None:
        missing = blackbox.Archive(self.root / "nowhere.db")
        self.assertFalse(missing.present)


class TheReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.path = an_archive(self.root)

    def test_it_looks_again_when_it_is_due_and_not_before(self) -> None:
        import datetime as _dt

        reader = blackbox.Reader(self.path, every_minutes=10)
        now = _dt.datetime(2026, 9, 14, 6, 5, tzinfo=_dt.timezone.utc)
        self.assertTrue(reader.due(now), "it has never looked")
        reader.look(day="2026-09-14", now=now)
        self.assertFalse(reader.due(now + _dt.timedelta(minutes=9)))
        self.assertTrue(reader.due(now + _dt.timedelta(minutes=11)))

    def test_it_keeps_the_newest_it_has_seen(self) -> None:
        reader = blackbox.Reader(self.path)
        reader.look(day="2026-09-14")
        self.assertEqual(3, reader.newest_id)

    def test_an_archive_it_cannot_read_is_said_rather_than_raised(self) -> None:
        reader = blackbox.Reader(self.root / "nowhere.db")
        self.assertEqual([], reader.look(day="2026-09-14"))
        self.assertIn("could not be read", reader.problem)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
