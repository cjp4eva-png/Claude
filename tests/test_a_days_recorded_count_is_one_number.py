"""Block 25, section 4: a past day's "recorded" count is one number from one place (list
item 143).

The check of block 24 (its Finding 6): 17 September's heading read "7,470 recorded" in
one window and "8,086 recorded" in another, on the same copy.  Measured (the block's own
runs): the page's poll for the day it shows (/api/drops/since, every 2 s on a PC with
Black Box's live file - DEDICATED-PC keeps its old one) took the page's newest row, which
comes back on every ask ("at or after"), for a landing; read the whole day again (8.8 s
for 17 September, every 2 s); handed the page a row the tab folds away (a -60 Coin
salvage fee in the day's last second); and headed the day with a second sum of its own
that took nothing folded out: 7,812 events + 274 trade rows = 8,086, where the tab's is
7,812 - 344 folded + 2 trades not folded = 7,470.  Now the day's recorded number is ONE
function (screens.drops.recorded_on) the tab and the poll both go through, and only a row
the day's read does not hold is a landing.
"""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from compass.blackbox import Event
from compass.drops import KIND_DROP, KIND_FOLDED, KIND_PURCHASE, Verdict
from compass.screens import drops as screen
from tests.compass_support import rows_of
from tests.test_alerts_sound_at_once import a_window

DAY, OTHER = "2026-09-17", "2026-09-16"


def at(day: str, clock: str) -> str:
    """A moment of his local day, as the archive stamps it (UTC)."""
    import datetime as _dt

    local = _dt.datetime.fromisoformat(f"{day}T{clock}").astimezone()
    return local.astimezone(_dt.timezone.utc).isoformat()


def an_event(key: str, day: str, clock: str, *, coin: bool = False, quantity: int = 1) -> Event:
    return Event(id=abs(hash(key)) % 100000, dedup_key=key, occurred_at=at(day, clock), character="Babyrasta",
                 entity_kind="currency" if coin else "item", entity_id=1 if coin else 24295, quantity=quantity,
                 name="Coin" if coin else "Vial of Powerful Blood", rarity="" if coin else "Rare")


def the_day() -> dict:
    """17 September in small: two drops, a purchase that stands for one fill of the
    ledger, and in the day's last second a drop and the salvage fee folded beside it."""
    return {"verdicts": [
        (an_event("d1", DAY, "10:00:00"), Verdict(KIND_DROP, says="dropped", confirmed=True)),
        (an_event("p1", DAY, "11:00:00"), Verdict(KIND_PURCHASE, says="bought on the trading post",
                                                  folds=("fill-1",))),
        (an_event("d2", DAY, "23:59:04"), Verdict(KIND_DROP, says="salvaged", confirmed=True)),
        (an_event("fee", DAY, "23:59:04", coin=True, quantity=-60), Verdict(KIND_FOLDED, says="salvage fee",
                                                                             confirmed=False)),
    ], "counted": 4, "read_at": None, "archive_counted": 4}


def the_other_day() -> dict:
    """16 September: a pickup standing for a fill of the 17th's (a cross-day fold)."""
    return {"verdicts": [(an_event("p2", OTHER, "22:00:00"), Verdict(KIND_PURCHASE, says="picked up",
                                                                     folds=("fill-2",)))],
            "counted": 1, "read_at": None, "archive_counted": 1}


def trades() -> list[dict]:
    """The ledger's rows of the 17th: the fill the purchase stands for, the fill the 16th's
    pickup stands for, and one no row stands for."""
    rows = []
    for n, clock in ((1, "10:59:00"), (2, "08:00:00"), (3, "12:00:00")):
        rows.append({**screen.trade_row(SimpleNamespace(at=None, quantity=1, unit_price=100, is_sell=False,
                                                        item_id=24295, source="api", key=f"fill-{n}")),
                     "day": DAY, "at": at(DAY, clock), "fill": f"fill-{n}"})
    return rows


class TheOneDefinitionTests(unittest.TestCase):
    def test_events_less_what_is_folded_and_the_trades_not_stood_for(self) -> None:
        self.assertEqual(4 - 1 + 2, screen.recorded_on(4, the_day()["verdicts"], trades()[1:]))

    def test_with_no_count_the_events_read_and_never_a_trade_twice(self) -> None:
        self.assertEqual(4 - 1 + 1, screen.recorded_on(None, the_day()["verdicts"], trades()[2:]))

    def test_a_day_reads_the_same_alone_and_among_others(self) -> None:
        alone = screen.build([(DAY, the_day()["verdicts"])], since=DAY, until=DAY, trades=trades(),
                             recorded_by_day={DAY: 4})
        both = screen.build([(DAY, the_day()["verdicts"]), (OTHER, the_other_day()["verdicts"])],
                            since=OTHER, until=DAY, trades=trades(), recorded_by_day={DAY: 4, OTHER: 1})
        mine = next(d for d in both["days"] if d["day"] == DAY)
        self.assertEqual(5, alone["days"][0]["recorded"], "4 events - 1 folded + 2 trades no row of its own stands for")
        self.assertEqual((alone["days"][0]["recorded"], alone["days"][0]["shown"]), (mine["recorded"], mine["shown"]))


class ThePollTests(unittest.TestCase):
    """The page's poll for the past day it shows, against the whole tab."""

    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)
        self.reads = []
        self.day, self.other = the_day(), the_other_day()
        self.newer: list[Event] = []
        self.hold: threading.Event | None = None
        archive = SimpleNamespace(present=True, unreachable="", days=lambda limit=14: [(DAY, 4), (OTHER, 1)],
                                  count=lambda day="": 4 if day == DAY else 1, first_day=lambda: OTHER)
        reader = SimpleNamespace(archive=archive, live_here=True, newer_than=lambda after, day="": list(self.newer),
                                 look=lambda **kw: None, due=lambda: False)

        def day_verdicts(day, counted=None, *, landed=False, held_as_read=False):  # noqa: ANN001, ANN202
            self.reads.append((day, landed))
            if self.hold is not None and day == OTHER:
                self.hold.wait(10)
            said = self.day if day == DAY else self.other
            with self.app.lock:
                self.app._drops_days = {**getattr(self.app, "_drops_days", {}), day: said}
            return said

        for name, value in (("reader", lambda: reader), ("_day_verdicts", day_verdicts),
                            ("_trade_rows", lambda: trades()), ("_record_pairs", lambda day: [])):
            patch = mock.patch.object(self.app, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def heading(self) -> tuple[str, int]:
        said = self.app.drops_screen(since=DAY, until=DAY, dates_set=True)
        one = said["days"][0]
        return one["heading"], one["recorded"]

    def test_the_newest_row_again_is_not_a_landing(self) -> None:
        whole = self.app.drops_screen(since=DAY, until=DAY, dates_set=True)
        newest = max(r["at"] for r in rows_of(whole))
        self.newer = [e for e, _ in self.day["verdicts"] if e.occurred_at >= newest]   # "at or after"
        reads = len(self.reads)
        said = self.app.drops_since(day=DAY, after=newest)
        self.assertEqual([], said["rows"], "the folded fee of the same second is never handed to the page")
        self.assertEqual(reads, len(self.reads), "and the day is not read again for it")

    def test_a_row_that_lands_is_headed_as_the_tab_heads_the_day(self) -> None:
        whole = self.app.drops_screen(since=DAY, until=DAY, dates_set=True)
        newest = max(r["at"] for r in rows_of(whole))
        landed = an_event("d3", DAY, "23:59:30")
        self.day = {**self.day, "verdicts": [*self.day["verdicts"], (landed, Verdict(KIND_DROP, says="dropped",
                                                                                     confirmed=True))],
                    "counted": 5, "archive_counted": 5}
        self.newer = [landed]
        said = self.app.drops_since(day=DAY, after=newest)
        # At or after the page's newest, as ever (a row of the same second may land after
        # it; the page keeps each key once) - and never the fee the tab folds away.
        self.assertEqual(["d3", "d2"], [r["key"] for r in said["rows"]])
        heading, recorded = self.heading()
        self.assertEqual((heading, recorded), (said["heading"], said["recorded"]))
        self.assertEqual(5 - 1 + 2, recorded)

    def test_a_days_heading_reads_the_same_while_a_search_runs_and_after(self) -> None:
        before = self.heading()
        self.hold = threading.Event()
        done = threading.Event()
        threading.Thread(target=lambda: (self.app.drops_screen(search="Vial"), done.set()), daemon=True).start()
        ends = time.monotonic() + 10
        while not any(day == OTHER for day, _ in self.reads) and time.monotonic() < ends:
            time.sleep(0.01)
        during = self.heading()                      # the search is holding the 16th open
        self.hold.set()
        self.assertTrue(done.wait(10))
        after = self.heading()
        self.assertEqual(before, during)
        self.assertEqual(before, after)
        self.assertIn("5 recorded", before[0])


if __name__ == "__main__":
    unittest.main()
