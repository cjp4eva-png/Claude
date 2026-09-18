"""Step 6, block 7, section 1: the trades reload keeps what it has read.

On a viewer over the NAS the mirror keeps every transactions snapshot the
recorder has ever written, and the ledger read all of them again whenever a new
one landed: "reloaded trades in 5.9 s" at 06:17:12 and "reloaded trades in
25.8 s" at 06:23:10 on 18 September, about every six minutes.  It folds in only
what is new now, and the answer is the same as a whole read - which is what this
holds it to, snapshot by snapshot, removals included.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.archive import SnapshotWriter
from compass.transactions import Ledger, add_manual

from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 18, 12, 0, tzinfo=_dt.timezone.utc)


def a_snapshot(archive: Path, at: _dt.datetime, *, run: str, history: list[dict],
               current: list[dict] = (), areas: list[dict] = (), complete: bool = True) -> Path:
    writer = SnapshotWriter.start(archive, "transactions", run * 32, at)
    writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
    writer.write_rows([*history, *current, *areas])
    if not complete:
        return writer.part
    return writer.finish({"records": len(history) + len(current) + len(areas), "new_history": len(history)})


def bought(id_: int, item: int, price: int, when: str) -> dict:
    return {"kind": "history_buy", "id": id_, "item_id": item, "price": price, "quantity": 10,
            "created": when, "purchased": when}


def sold(id_: int, item: int, price: int, when: str) -> dict:
    return {"kind": "history_sell", "id": id_, "item_id": item, "price": price, "quantity": 5,
            "created": when, "purchased": when}


def listing(id_: int, item: int, price: int, quantity: int, when: str) -> dict:
    return {"kind": "current_sell", "id": id_, "item_id": item, "price": price,
            "quantity": quantity, "created": when}


def same(a: Ledger, b: Ledger) -> list[str]:
    """Everything a screen reads off a ledger, compared."""
    said = []
    if {i: [(t.kind, t.key, t.quantity, t.unit_price, t.source) for t in sorted(v, key=lambda t: t.key)]
            for i, v in a.history.items() if v} != \
       {i: [(t.kind, t.key, t.quantity, t.unit_price, t.source) for t in sorted(v, key=lambda t: t.key)]
            for i, v in b.history.items() if v}:
        said.append("history")
    for what in ("open_buys", "open_sells"):
        one = {i: sorted((t.key, t.quantity, t.unit_price) for t in v)
               for i, v in getattr(a, what).items() if v}
        two = {i: sorted((t.key, t.quantity, t.unit_price) for t in v)
               for i, v in getattr(b, what).items() if v}
        if one != two:
            said.append(what)
    for what in ("delivery", "delivery_coins", "areas", "recorded_since", "current_at", "snapshots"):
        if getattr(a, what) != getattr(b, what):
            said.append(what)
    return said


class TheFoldedAnswerIsTheWholeAnswer(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive" / "market"
        self.manual = self.root / "state" / "ledger" / "manual.jsonl"

    def whole(self) -> Ledger:
        return Ledger.load(self.root / "archive", self.manual)

    def folded(self, held: Ledger) -> Ledger:
        return Ledger.load(self.root / "archive", self.manual, again=held)

    def test_snapshot_by_snapshot_it_says_what_a_whole_read_says(self) -> None:
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                   history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00")],
                   current=[listing(9001, 100, 500, 7, "2026-09-18T11:10:00+00:00")],
                   areas=[{"kind": "area", "area": "current_sell", "observed": True}])
        held = self.whole()
        self.assertEqual(1, held.snapshots)

        # ...a second sweep: one new trade, the same one repeated, and the open
        # order partly filled.
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=24), run="b",
                   history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00"),
                            sold(2, 100, 900, "2026-09-18T11:20:00+00:00")],
                   current=[listing(9001, 100, 500, 3, "2026-09-18T11:10:00+00:00")],
                   areas=[{"kind": "area", "area": "current_sell", "observed": True}])
        folded = self.folded(held)
        self.assertEqual([], same(folded, self.whole()), "the folded ledger must say what a whole read says")
        self.assertEqual(2, folded.snapshots)
        self.assertEqual(2, len(folded.history[100]), "the repeated trade was not counted twice")
        self.assertEqual(3, folded.listed(100), "the newest sweep's open orders, not the older ones as well")

        # ...a third with no current rows at all: what is open still stands.
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=18), run="c",
                   history=[sold(3, 101, 40, "2026-09-18T11:40:00+00:00")])
        folded = self.folded(folded)
        self.assertEqual([], same(folded, self.whole()))
        self.assertEqual(3, folded.listed(100))

    def test_only_the_new_snapshot_is_opened(self) -> None:
        for run, at in (("a", 30), ("b", 24), ("c", 18)):
            a_snapshot(self.archive, NOW - _dt.timedelta(minutes=at), run=run,
                       history=[bought(ord(run), 100, 200, "2026-09-18T11:00:00+00:00")])
        held = self.whole()
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=12), run="d",
                   history=[bought(ord("d"), 100, 200, "2026-09-18T11:50:00+00:00")])
        from compass import transactions as module

        read: list[str] = []
        real = module.iter_snapshot

        def watched(path, *args, **kw):                        # noqa: ANN001, ANN202
            read.append(str(path))
            return real(path, *args, **kw)

        module.iter_snapshot = watched                         # type: ignore[assignment]
        try:
            folded = self.folded(held)
        finally:
            module.iter_snapshot = real                        # type: ignore[assignment]
        self.assertEqual(1, len(read), f"only the new snapshot was opened: {read}")
        self.assertIn("dddddddd.jsonl", read[0])
        self.assertEqual([], same(folded, self.whole()))

    def test_a_snapshot_that_has_left_takes_its_rows_with_it(self) -> None:
        first = a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                           history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00")])
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=24), run="b",
                   history=[sold(2, 100, 900, "2026-09-18T11:20:00+00:00")])
        held = self.whole()
        self.assertEqual(2, len(held.history[100]))
        first.unlink()                                         # the copy pruned an older day
        folded = self.folded(held)
        self.assertEqual([], same(folded, self.whole()))
        self.assertEqual(1, folded.snapshots)
        self.assertEqual(["history_sell"], [t.kind for t in folded.history[100]],
                         "the rows of a snapshot that has gone are not kept")

    def test_a_snapshot_whose_bytes_changed_is_read_again(self) -> None:
        path = a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                          history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00")])
        held = self.whole()
        path.unlink()
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                   history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00"),
                            sold(7, 100, 800, "2026-09-18T11:05:00+00:00")])
        folded = self.folded(held)
        self.assertEqual([], same(folded, self.whole()))
        self.assertEqual(2, len(folded.history[100]))

    def test_his_own_entries_are_read_again_and_never_doubled(self) -> None:
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                   history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00")])
        add_manual(self.manual, item_id=100, kind="arrived", quantity=3, unit_price=None, when=NOW)
        held = self.whole()
        self.assertEqual(2, len(held.history[100]))
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=24), run="b",
                   history=[sold(2, 100, 900, "2026-09-18T11:20:00+00:00")])
        folded = self.folded(held)
        self.assertEqual([], same(folded, self.whole()))
        self.assertEqual(1, len([t for t in folded.history[100] if t.source == "manual"]),
                         "his entry is read again at every read, and only once")
        add_manual(self.manual, item_id=100, kind="left", quantity=1, unit_price=None, when=NOW)
        folded = self.folded(folded)
        self.assertEqual(2, len([t for t in folded.history[100] if t.source == "manual"]))
        self.assertEqual([], same(folded, self.whole()))

    def test_the_ledger_it_was_given_is_left_as_it_was(self) -> None:
        """A screen may be reading the old one while the new one is folded."""
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                   history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00")])
        held = self.whole()
        before = {i: list(v) for i, v in held.history.items()}
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=24), run="b",
                   history=[sold(2, 100, 900, "2026-09-18T11:20:00+00:00")])
        folded = self.folded(held)
        self.assertEqual(before, held.history, "the ledger handed in was changed")
        self.assertNotEqual(len(held.history[100]), len(folded.history[100]))

    def test_an_unfinished_snapshot_is_not_counted_and_is_read_again(self) -> None:
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=30), run="a",
                   history=[bought(1, 100, 200, "2026-09-18T11:00:00+00:00")])
        held = self.whole()
        a_snapshot(self.archive, NOW - _dt.timedelta(minutes=24), run="b",
                   history=[sold(2, 100, 900, "2026-09-18T11:20:00+00:00")], complete=False)
        folded = self.folded(held)
        self.assertEqual(1, folded.snapshots, "a snapshot still being written is not one")
        self.assertEqual([], same(folded, self.whole()))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
