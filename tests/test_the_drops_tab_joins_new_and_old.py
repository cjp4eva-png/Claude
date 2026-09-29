"""The Drops tab joins new and old, and the three old Black Box defects are
solved once (block 17, section 7).

Every reader of drops reads Compass's own drop record beside Black Box's archive:
the archive for everything before the switch, the record from the switch on,
and where both hold the same drop - the days both listen - one row, Compass's,
joined on who, when to the seventh digit, which thing and how many.  The three
defects Black Box's rows carried are proven gone on the new record: a slot
change is never a drop, a worth never comes from one listing, and a bound thing
is never valued as tradable.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import blackbox, drf, droprecord
from compass.blackbox import KIND_DROP, Event
from compass.drops import (Holdings, classify, classify_all, joined_with_the_record, map_not_known,
                           read_day, where_you_got_it)
from compass.everywhere import NO_MAP, NO_MAP_HEARD
from compass.graph.model import Item
from compass.screens import drops as screen
from tests.compass_support import make_settings, rows_of, temp_root
from tests.test_blackbox_reader import SCHEMA
from tests.test_the_drop_record import message

UTC = _dt.timezone.utc
DAY = "2026-09-14"
RING, DUST, BAG, VIAL = 80002, 24277, 8932, 24295


def at7(hour: int, minute: int, second: int, seven: str = "1234567") -> str:
    return f"{DAY}T{hour:02d}:{minute:02d}:{second:02d}.{seven}+00:00"


def an_archive(root: Path, rows: list[tuple]) -> blackbox.Archive:
    """Black Box's archive in its own shape: rows of (key, at, character,
    kind, id, quantity, map_id, unit price, source id, magic find)."""
    path = root / "archive.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
    conn.execute("INSERT INTO items VALUES (24295,'Vial of Powerful Blood','Rare','CraftingMaterial',"
                 "'v.png',0,1,'',NULL,NULL,1,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO items VALUES (24277,'Pile of Crystalline Dust','Rare','CraftingMaterial',"
                 "'d.png',0,1,'',NULL,NULL,1,NULL,NULL,0,NULL,0)")
    conn.execute("INSERT INTO items VALUES (8932,'Half-Eaten Backpack','Exotic','Container',"
                 "'b.png',0,0,'',NULL,NULL,0,NULL,NULL,80,NULL,0)")
    conn.execute("INSERT INTO maps VALUES (1330,'Hearth''s Glow','Tyria','Public','')")
    conn.execute("INSERT INTO currencies VALUES (1,'Coin','c.png','')")
    conn.execute("INSERT INTO sources VALUES (1,'drf','x','CHINO-DESKTOP','','',0,0,0,0,'','')")
    for n, (key, at, who, kind, entity, qty, map_id, unit, source, mf) in enumerate(rows, start=1):
        conn.execute("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")",
                     (n, key, 1, "CHINO-DESKTOP", at, "", who, mf, kind, entity, qty, map_id, "drf-live",
                      unit, "live" if unit is not None else None, None, source, 0.0, 0.0, 0.0))
    conn.commit()
    conn.close()
    return blackbox.Archive(path)


def a_graph() -> SimpleNamespace:
    items = {RING: Item(id=RING, name="Mistborn Band", type="Trinket", rarity="Ascended", level=80,
                        vendor_value=0, flags=frozenset({"AccountBound"}), icon="https://render/ring.png"),
             DUST: Item(id=DUST, name="Pile of Crystalline Dust", type="CraftingMaterial", rarity="Rare", level=0,
                        vendor_value=8, flags=frozenset(), icon="https://render/dust.png"),
             BAG: Item(id=BAG, name="Half-Eaten Backpack", type="Container", rarity="Exotic", level=80,
                       vendor_value=0, flags=frozenset({"AccountBound", "NoSell"}), icon="https://render/bag.png"),
             VIAL: Item(id=VIAL, name="Vial of Powerful Blood", type="CraftingMaterial", rarity="Rare", level=80,
                        vendor_value=0, flags=frozenset(), icon="https://render/vial.png")}
    # What buyers pay (the highest buy order) beside the one troll listing a
    # seller put up at a price nobody pays.
    prices = {DUST: SimpleNamespace(buy_price=2104, sell_price=9999999),
              VIAL: SimpleNamespace(buy_price=3900, sell_price=4100),
              BAG: SimpleNamespace(buy_price=500000, sell_price=900000)}
    reference = SimpleNamespace(items=items, currencies={1: "Coin"}, currency_icons={})
    return SimpleNamespace(reference=reference, market=SimpleNamespace(prices=prices),
                           tradable=lambda item: (not item.bound, "tradable" if not item.bound else "bound"))


def a_line(stamp: str, items: dict, *, ordinal: int = 1, machine: str = "CHINO-DESKTOP", where=None,  # noqa: ANN001
           mf: int = 312, curr: dict | None = None) -> dict:
    hearing = drf.Hearing(machine=machine, connection="c0ffee", ordinal=ordinal,
                          arrived_at=_dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    return droprecord.Builder(machine=machine, where=where,
                              map_name=lambda map_id: {1330: "Hearth's Glow"}.get(map_id)).build(
        drf.parse(message(stamp, items, curr, mf=mf)), hearing)


def events_of(lines: list[dict], graph=None) -> list[Event]:  # noqa: ANN001
    out: list[Event] = []
    for drop in droprecord.fold(lines):
        out.extend(droprecord.to_events(drop, graph or a_graph()))
    return out


def a_snapshot(folder: Path, when: str, rows: list[dict], kind: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    # Named as the recorder names a read, by its own HHMMSS: a past day is judged by the
    # reads until it settled, off the folder and the name (block 33, section 2), so a
    # fixture in the next UTC date's folder sits where its content says.
    name = when[11:19].replace(":", "")
    with gzip.open(folder / f"{name}-{kind}.jsonl.gz", "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"kind": kind, "started_at": when}}) + chr(10))
        for row in rows:
            out.write(json.dumps(row) + chr(10))
        out.write(json.dumps({"_compass_end": {"records": len(rows), "problems": []}}) + chr(10))


def reads(root: Path, bags: list[tuple[str, dict]], worn: list[tuple[str, dict]] = (),  # noqa: ANN001
          bound: dict[str, dict] | None = None, day: str = DAY) -> Holdings:
    """The recorder's holdings reads (bags, bank, materials) and its account
    reads (what is worn), as it writes them; ``bound`` adds, read by read, copies
    the read says are bound to the account."""
    for when, held in bags:
        rows = [{"item_id": i, "count": c, "location": "bank"} for i, c in held.items()]
        rows += [{"item_id": i, "count": c, "location": "character", "binding": "Account",
                  "character": "Don Ramon"} for i, c in (bound or {}).get(when, {}).items()]
        a_snapshot(root / "market" / "holdings" / when[:10], when, rows, "holdings")
    for when, held in worn:
        a_snapshot(root / "market" / "account" / when[:10], when,
                   [{"kind": "equipped", "item_id": i, "count": c, "location": "Ring1"} for i, c in held.items()],
                   "account")
    return Holdings.over(root, [day])


# ------------------------------------------------------------------ the join --

class OneRowPerDropTests(unittest.TestCase):
    """The archive's rows, the record's and the shared ones, counted."""

    def setUp(self) -> None:
        self.root = temp_root()
        # Black Box heard three drops: two Compass heard too (the day both
        # listen), one before Compass listened.
        self.archive = an_archive(self.root, [
            ("drflive:aa:1:i:24277", at7(16, 0, 1), "Babyrasta", "item", DUST, 3, 1330, 2104, None, 312),
            ("drflive:aa:2:i:24295", at7(16, 0, 2), "Babyrasta", "item", VIAL, 1, 1330, 4000, BAG, 312),
            ("drflive:aa:0:i:24295", at7(15, 0, 0), "Babyrasta", "item", VIAL, 2, 1330, 4000, None, 250),
        ])
        stamp = lambda hh, mm, ss: f"{DAY}T{hh:02d}:{mm:02d}:{ss:02d}.1234567Z"  # noqa: E731
        self.lines = [a_line(stamp(16, 0, 1), {DUST: 3}, ordinal=1),
                      a_line(stamp(16, 0, 2), {BAG: -1, VIAL: 1}, ordinal=2),
                      # ...and two only Compass heard, after Black Box stopped.
                      a_line(stamp(17, 0, 0), {DUST: 5}, ordinal=3),
                      a_line(stamp(17, 0, 5), {VIAL: 4}, ordinal=4)]
        self.record = events_of(self.lines)

    def test_the_rows_are_the_archives_plus_the_records_less_the_shared(self) -> None:
        feed = self.archive.feed(day=DAY, limit=5000)
        joined = joined_with_the_record(feed, self.record)
        ours = [e for e in joined if e.source == "compass"]
        theirs = [e for e in joined if e.source != "compass"]
        # 3 archive rows, 5 record rows (the backpack's -1 is a row of its own),
        # 2 shared: 3 + 5 - 2 = 6 rows, one per drop.
        self.assertEqual((3, 5), (len(feed), len(self.record)))
        self.assertEqual(6, len(joined))
        self.assertEqual(5, len(ours))
        self.assertEqual(1, len(theirs), "only the drop Compass never heard stays Black Box's")
        self.assertEqual(at7(15, 0, 0), theirs[0].occurred_at)

    def test_the_shared_row_is_compasss(self) -> None:
        joined = joined_with_the_record(self.archive.feed(day=DAY, limit=5000), self.record)
        dust = [e for e in joined if e.entity_id == DUST and e.occurred_at == at7(16, 0, 1)]
        self.assertEqual(1, len(dust))
        self.assertEqual("compass", dust[0].source)

    def test_two_identical_drops_in_one_second_stay_two(self) -> None:
        feed = self.archive.feed(day=DAY, limit=5000)
        twin = [e for e in feed if e.entity_id == DUST]
        joined = joined_with_the_record(feed + twin, [e for e in self.record
                                                      if e.entity_id == DUST and e.quantity == 3])
        self.assertEqual(2, len([e for e in joined if e.entity_id == DUST and e.quantity == 3]),
                         "the record holds one of them; the archive's second stays")

    def test_the_day_is_read_once_with_the_record_beside_the_archive(self) -> None:
        verdicts, _ = read_day(self.archive, self.root / "compass-archive", day=DAY, record=self.record,
                               types={BAG: "Container"})
        self.assertEqual(6, len(verdicts))
        self.assertEqual(sorted((e.occurred_at for e, _ in verdicts), reverse=True),
                         [e.occurred_at for e, _ in verdicts], "newest first")

    def test_a_record_with_no_archive_still_reads(self) -> None:
        gone = blackbox.Archive(self.root / "not-there.db")
        verdicts, _ = read_day(gone, self.root / "compass-archive", day=DAY, record=self.record)
        self.assertEqual(5, len(verdicts))

    def test_where_you_got_it_shows_the_records_drop(self) -> None:
        said = where_you_got_it(self.archive, VIAL, record=[e for e in self.record if e.entity_id == VIAL])
        # The archive's two vials (one shared) and the record's two: three rows.
        self.assertEqual(3, len(said["rows"]))
        self.assertEqual([4, 1, 2], [row["quantity"] for row in said["rows"]])
        self.assertEqual("opened: Half-Eaten Backpack", said["rows"][1]["from"])

    def test_where_you_got_it_with_the_archive_gone_shows_the_record(self) -> None:
        gone = blackbox.Archive(self.root / "not-there.db")
        said = where_you_got_it(gone, VIAL, record=[e for e in self.record if e.entity_id == VIAL])
        self.assertEqual(2, len(said["rows"]))


# ----------------------------------------------------- a map nobody heard --

class AMapNobodyHeardTests(unittest.TestCase):
    def test_a_drop_heard_while_the_window_was_closed_shows_its_map_in_the_not_known_box(self) -> None:
        closed = events_of([a_line(f"{DAY}T17:00:00.1234567Z", {DUST: 5})])[0]
        self.assertIsNone(closed.map_id)
        self.assertTrue(map_not_known(closed))
        row = screen.row_of(closed, classify(closed))
        self.assertEqual((NO_MAP, NO_MAP_HEARD), (row["map_not_known"], row["map_not_known_why"]))
        self.assertEqual("Babyrasta", row["who"])

    def test_a_drop_the_window_placed_names_its_map(self) -> None:
        # The game's own reading, this second (a Reading since block 26, section 5).
        placed = lambda c, a: droprecord.Reading(map_id=1330, x=1.0, y=2.0, z=3.0, at=a, from_the_game=True)  # noqa: E731
        heard = events_of([a_line(f"{DAY}T17:00:00.1234567Z", {DUST: 5}, where=placed)])[0]
        row = screen.row_of(heard, classify(heard))
        self.assertEqual("", row["map_not_known"])
        self.assertEqual("Babyrasta · Hearth's Glow", row["who"])

    def test_black_boxs_rows_without_a_map_are_not_compasss_ignorance(self) -> None:
        old = Event(id=1, dedup_key="k", occurred_at=at7(15, 0, 0), character="Babyrasta",
                    entity_kind="item", entity_id=DUST, quantity=1)
        self.assertFalse(map_not_known(old))
        self.assertEqual("", screen.row_of(old, classify(old))["map_not_known"])

    def test_the_item_screen_says_it_the_same_way(self) -> None:
        root = temp_root()
        gone = blackbox.Archive(root / "not-there.db")
        closed = events_of([a_line(f"{DAY}T17:00:00.1234567Z", {DUST: 5})])
        row = where_you_got_it(gone, DUST, record=closed)["rows"][0]
        self.assertEqual((NO_MAP, NO_MAP_HEARD), (row["map"], row["map_not_known"]))


# ----------------------------------------------- the three old defects, once --

class ASlotChangeIsNeverADropTests(unittest.TestCase):
    """Black Box counted gear coming out of a slot as a drop.  On Compass's
    record the ring taken off arrives in the bags; the account's own total - bags
    and worn together - did not go up, so it is never a drop that sounds."""

    def setUp(self) -> None:
        self.root = temp_root() / "archive"
        self.ring = events_of([a_line(f"{DAY}T16:00:00.1234567Z", {RING: 1})])[0]

    def test_a_ring_taken_off_is_not_a_drop(self) -> None:
        held = reads(self.root,
                     bags=[(f"{DAY}T15:50:00+00:00", {RING: 0}), (f"{DAY}T16:10:00+00:00", {RING: 1}),
                           (f"{DAY}T16:20:00+00:00", {RING: 1})],
                     worn=[(f"{DAY}T15:50:00+00:00", {RING: 1}), (f"{DAY}T16:10:00+00:00", {RING: 0}),
                           (f"{DAY}T16:20:00+00:00", {RING: 0})])
        said = classify(self.ring, holdings=held)
        self.assertFalse(said.confirmed, "worn before, in the bags after: the same one ring")
        self.assertFalse(said.sounds)

    def test_while_the_worn_read_has_not_come_it_waits(self) -> None:
        held = reads(self.root,
                     bags=[(f"{DAY}T15:50:00+00:00", {RING: 0}), (f"{DAY}T16:10:00+00:00", {RING: 1})],
                     worn=[(f"{DAY}T15:50:00+00:00", {RING: 1})])
        said = classify(self.ring, holdings=held)
        self.assertFalse(said.sounds, "nothing says it did not come off; it waits for the worn read")

    def test_a_ring_that_really_dropped_while_one_is_worn_is_confirmed(self) -> None:
        held = reads(self.root,
                     bags=[(f"{DAY}T15:50:00+00:00", {RING: 0}), (f"{DAY}T16:10:00+00:00", {RING: 1})],
                     worn=[(f"{DAY}T15:50:00+00:00", {RING: 1}), (f"{DAY}T16:10:00+00:00", {RING: 1})])
        self.assertTrue(classify(self.ring, holdings=held).confirmed)

    def test_a_drop_put_on_at_once_is_still_a_drop(self) -> None:
        held = reads(self.root,
                     bags=[(f"{DAY}T15:50:00+00:00", {RING: 0}), (f"{DAY}T16:10:00+00:00", {RING: 0})],
                     worn=[(f"{DAY}T15:50:00+00:00", {RING: 0}), (f"{DAY}T16:10:00+00:00", {RING: 0})])
        # He held none anywhere: its arrival is the whole of the proof.
        self.assertTrue(classify(self.ring, holdings=held).confirmed)


class TheEveningsReadsCountTests(unittest.TestCase):
    """The recorder files its reads under the UTC date; his day on his clock
    runs past it.  Found proving the slot change: a read at nine in the evening
    his time sits in tomorrow's folder, and was never read."""

    def test_his_day_is_the_utc_folders_it_covers(self) -> None:
        from compass.drops import utc_folders

        start = _dt.datetime.strptime(DAY, "%Y-%m-%d")
        first = start.astimezone(UTC).date().isoformat()
        last = ((start + _dt.timedelta(days=1)).astimezone(UTC) - _dt.timedelta(microseconds=1)).date().isoformat()
        self.assertEqual(sorted({first, last}), utc_folders([DAY]))
        self.assertIn(DAY, utc_folders([DAY]))

    def test_a_read_after_utc_midnight_confirms_an_evening_drop(self) -> None:
        root = temp_root() / "archive"
        # His evening: a quarter to midnight on his clock, whatever that is in UTC.
        evening = _dt.datetime.strptime(f"{DAY} 23:45:00", "%Y-%m-%d %H:%M:%S").astimezone(UTC)
        before = (evening - _dt.timedelta(minutes=10)).isoformat()
        after = (evening + _dt.timedelta(minutes=10)).isoformat()
        held = reads(root, bags=[(before, {DUST: 5}), (after, {DUST: 8})])
        self.assertEqual(2, held.reads, "both reads of his evening are read, whichever UTC folder they are in")
        dust = Event(id=1, dedup_key="k", occurred_at=evening.isoformat(), character="Babyrasta",
                     entity_kind="item", entity_id=DUST, quantity=3)
        self.assertTrue(classify(dust, holdings=held).confirmed)


class AWorthNeverComesFromOneListingTests(unittest.TestCase):
    """Black Box valued a drop at one listing - a seller's troll price.  Compass
    values a drop by what buyers pay."""

    def test_the_dust_is_worth_what_buyers_pay(self) -> None:
        dust = events_of([a_line(f"{DAY}T16:00:01.1234567Z", {DUST: 3})])[0]
        self.assertEqual(3 * 2104, dust.worth)
        self.assertNotEqual(3 * 9999999, dust.worth, "never the one listing at 999g 99s 99c")
        self.assertEqual(droprecord.PRICE_BASIS, dust.price_basis)
        self.assertEqual("what buyers pay", dust.price_basis)

    def test_a_thing_nobody_bids_on_is_worth_what_the_vendor_pays_never_a_listing(self) -> None:
        """Block 24, section 1: with no buy order up the vendor's 8c is the worth,
        said on the row; never the one listing at 999g 99s 99c."""
        graph = a_graph()
        graph.market.prices[DUST] = SimpleNamespace(buy_price=0, sell_price=9999999)
        dust = events_of([a_line(f"{DAY}T16:00:01.1234567Z", {DUST: 3})], graph)[0]
        self.assertEqual((3 * 8, droprecord.VENDOR_BASIS), (dust.worth, dust.price_basis))
        self.assertEqual(screen.BASIS_VENDOR, screen.row_of(dust, classify(dust))["basis"])

    def test_with_nothing_the_vendor_pays_it_says_no_buyer_never_prices_the_listing(self) -> None:
        graph = a_graph()
        graph.market.prices[VIAL] = SimpleNamespace(buy_price=None, sell_price=9999999)
        vial = events_of([a_line(f"{DAY}T16:00:01.1234567Z", {VIAL: 3})], graph)[0]
        self.assertIsNone(vial.worth)
        row = screen.row_of(vial, classify(vial))
        self.assertEqual((None, screen.BASIS_NO_BUYER, 9999999), (row["worth"], row["basis"], row["sell"]))
        self.assertEqual("no buyer waiting · sellers ask 999g 99s 99c", row["worth_text"])


class ABoundThingIsNeverTradableTests(unittest.TestCase):
    """Black Box valued bound bags as if they could be sold.  On Compass's record
    a bound thing is not tradable and has no worth; its row reads what the tab
    reads today for a thing that cannot be sold."""

    def test_a_bound_bag_has_no_worth(self) -> None:
        bag = events_of([a_line(f"{DAY}T16:00:01.1234567Z", {BAG: 1})])[0]
        self.assertFalse(bag.tradable)
        self.assertIsNone(bag.worth, "the market's 50g buy order is for somebody else's unbound bag")
        row = screen.row_of(bag, classify(bag))
        self.assertIsNone(row["worth"])
        self.assertEqual(screen.NOT_PRICED, row["worth_text"])

    def test_a_bound_ring_has_no_worth_either(self) -> None:
        ring = events_of([a_line(f"{DAY}T16:00:01.1234567Z", {RING: 1})])[0]
        self.assertEqual((False, None), (ring.tradable, ring.worth))

    def test_the_boosts_leather_bags_are_bound_by_the_reads_though_their_id_is_tradable(self) -> None:
        """18 September: four fifteen-slot Leather Bags out of a level-80 boost,
        given under the tradable id 8936; Black Box valued them at a troll
        listing, 5,893g 50s 92c.  The account's read after them holds four more
        bound copies than the read before: not tradable, not priced, silent."""
        leather, boost = 8936, 78586
        graph = a_graph()
        graph.reference.items[leather] = Item(id=leather, name="Leather Bag", type="Bag", rarity="Fine", level=0,
                                              vendor_value=0, flags=frozenset({"NoSalvage"}), icon="")
        graph.reference.items[boost] = Item(id=boost, name="Level-80 Boost Gear", type="Container", rarity="Basic",
                                            level=0, vendor_value=0, flags=frozenset({"AccountBound"}), icon="")
        graph.market.prices[leather] = SimpleNamespace(buy_price=150000, sell_price=14733773)
        stamp = "2026-09-18T07:19:17.1926845Z"
        record = events_of([a_line(stamp, {boost: -1, leather: 4})], graph)
        bags = [e for e in record if e.entity_id == leather]
        self.assertEqual(4 * 150000, bags[0].worth, "by the item's id alone it would be priced")
        root = temp_root() / "archive"
        held = reads(root, bags=[("2026-09-18T07:14:00+00:00", {}), ("2026-09-18T07:24:36+00:00", {})],
                     bound={"2026-09-18T07:24:36+00:00": {leather: 4}}, day="2026-09-18")
        judged = dict((e.entity_id, (e, v)) for e, v in classify_all(record, holdings=held))
        event, verdict = judged[leather]
        self.assertEqual((False, None), (event.tradable, event.worth))
        row = screen.row_of(event, verdict)
        self.assertEqual((None, screen.NOT_PRICED), (row["worth"], row["worth_text"]))
        from compass.alerts import Alerts, Rule, evaluate

        fired = evaluate([judged[leather]], Alerts([Rule(1, True, 100, sound="bell.wav")]), have_sound=lambda s: True)
        self.assertFalse(any(one.sounded for one in fired), "a bound bag never sounds")

    def test_black_boxs_own_row_of_them_reads_the_same(self) -> None:
        leather = 8936
        old = Event(id=120044452, dedup_key="drflive:x:1:i:8936", occurred_at="2026-09-18T07:19:17.1926845+00:00",
                    character="Don Ramon", entity_kind="item", entity_id=leather, quantity=4, name="Leather Bag",
                    tradable=True, unit_price_copper=14733773, price_basis="live")
        self.assertEqual(58935092, old.worth, "5,893g 50s 92c, as Black Box said")
        root = temp_root() / "archive"
        held = reads(root, bags=[("2026-09-18T07:14:00+00:00", {}), ("2026-09-18T07:24:36+00:00", {})],
                     bound={"2026-09-18T07:24:36+00:00": {leather: 4}}, day="2026-09-18")
        (event, _), = classify_all([old], holdings=held)
        self.assertIsNone(event.worth)

    def test_black_boxs_rows_of_a_thing_compass_cannot_sell_lose_their_price(self) -> None:
        """The boost's bags again, from Black Box's archive: Compass's own list
        says the API offers them and nobody can sell them."""
        root = temp_root()
        archive = an_archive(root, [
            ("drflive:bb:1:i:8936", at7(16, 8, 2), "Don Ramon", "item", 8936, 4, 1206, 14733773, None, 407),
            ("drflive:bb:2:i:24277", at7(16, 8, 3), "Don Ramon", "item", DUST, 1, 1206, 2104, None, 407)])
        verdicts, _ = read_day(archive, root / "compass-archive", day=DAY, cannot_sell=lambda item: item == 8936)
        worth = {e.entity_id: e.worth for e, _ in verdicts}
        self.assertEqual({8936: None, DUST: 2104}, worth)
        kept, _ = read_day(archive, root / "compass-archive", day=DAY)
        self.assertEqual(58935092, {e.entity_id: e.worth for e, _ in kept}[8936], "only when asked")

    def test_a_tradable_copy_that_arrived_unbound_keeps_its_worth(self) -> None:
        dust = events_of([a_line(f"{DAY}T16:00:01.1234567Z", {DUST: 3})])
        root = temp_root() / "archive"
        held = reads(root, bags=[(f"{DAY}T15:50:00+00:00", {DUST: 5}), (f"{DAY}T16:10:00+00:00", {DUST: 8})])
        (event, _), = classify_all(dust, holdings=held)
        self.assertEqual(3 * 2104, event.worth)


# ------------------------------------------------------------------ the words --

class TheSublineTests(unittest.TestCase):
    def test_letter_for_letter(self) -> None:
        self.assertEqual(
            "everything you picked up and your trading-post trades, newest first: drops, what you sold, "
            "what you spent · Compass hears your drops the moment they land · everything from before the "
            "switch is Black Box's archive, kept for ever",
            screen.build()["subline"])


# ------------------------------------------------------------- the window --

class TheWindowReadsTheRecordTests(unittest.TestCase):
    """The window's own readers: the day, the item screen and the map's last drop."""

    def setUp(self) -> None:
        from compass.server import AppState

        self.root = temp_root()
        self.app = AppState(make_settings(self.root))
        self.app.graph = a_graph()
        # The game's own reading, this second (a Reading since block 26, section 5).
        placed = lambda c, a: droprecord.Reading(map_id=1330, x=1.0, y=2.0, z=3.0, at=a, from_the_game=True)  # noqa: E731
        now = _dt.datetime.now(tz=UTC).replace(microsecond=0)
        self.stamp = lambda s: (now - _dt.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%S") + ".1234567Z"  # noqa: E731
        path = droprecord.record_path(self.app.settings.storage.state_directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [a_line(self.stamp(60), {DUST: 3}, ordinal=1, where=placed),
                 a_line(self.stamp(30), {VIAL: 2}, ordinal=2)]
        with path.open("w", encoding="utf-8") as out:
            for line in lines:
                out.write(json.dumps(line) + chr(10))
        self.lines = lines

    def test_the_days_rows_come_from_the_record(self) -> None:
        from compass.blackbox import today

        said = self.app.drops_screen(since=today(), until=today())
        names = [row["name"] for row in rows_of(said)]
        self.assertIn("Pile of Crystalline Dust", names)
        self.assertIn("Vial of Powerful Blood", names)
        vial = [row for row in rows_of(said) if row["name"] == "Vial of Powerful Blood"][0]
        self.assertEqual(NO_MAP, vial["map_not_known"])

    def test_the_day_counts_the_records_rows_as_recorded(self) -> None:
        """Never "2,584 of 2,578 recorded": what the day holds is Black Box's rows
        and the record's own."""
        from compass.blackbox import today

        day = self.app.drops_screen(since=today(), until=today())["days"][0]
        self.assertEqual(2, day["shown"])
        self.assertEqual(2, day["recorded"])
        self.assertIn("2 recorded", day["heading"])

    def test_the_item_screen_hears_it(self) -> None:
        found = self.app.record_events_for(VIAL)
        self.assertEqual([2], [e.quantity for e in found])

    def test_the_maps_last_drop_is_the_records_newest_with_a_map(self) -> None:
        drop = self.app._last_drop()
        self.assertIsNotNone(drop)
        self.assertEqual(1330, drop.map_id)
        self.assertEqual(self.lines[0]["at"], drop.at)

    def test_a_line_added_to_the_file_is_read_without_reading_the_file_again(self) -> None:
        before = len(self.app._record_lines())
        path = droprecord.record_path(self.app.settings.storage.state_directory)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(a_line(self.stamp(5), {DUST: 1}, ordinal=3)) + chr(10))
        self.assertEqual(before + 1, len(self.app._record_lines()))

    def test_a_file_written_again_is_read_again_from_its_start(self) -> None:
        """A merge that rewrites the file, or a new file in its place, however
        long: never read from where the old one ended."""
        self.assertEqual(2, len(self.app._record_lines()))
        path = droprecord.record_path(self.app.settings.storage.state_directory)
        again = [dict(line, character="Don Ramon") for line in self.lines]
        again.append(a_line(self.stamp(5), {DUST: 1}, ordinal=3))
        with path.open("w", encoding="utf-8") as out:
            for line in again:
                out.write(json.dumps(line) + chr(10))
        said = self.app._record_lines()
        self.assertEqual(["Don Ramon", "Don Ramon", "Babyrasta"], [line["character"] for line in said])


if __name__ == "__main__":
    unittest.main()
