"""Block 23, section 4: "Where you got it" lists only the places he really got it (list
item 121; block 21's finding 5).

The Item screen's list read the archive's arrivals and never asked the drops reader, so
a swap pop-out, a purchase and a thing taken out of gear all appeared as places he got
the item - on his data the Gray Polysaturating Reverberating Infusion listed four rows
where one was a drop.  Now each row is listed only when the Drops tab's own verdict is
a real acquisition, in the Drops tab's own words; and the Item screen never waits for
the days those verdicts come from.
"""

from __future__ import annotations

import datetime as _dt
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import drops
from compass.blackbox import KIND_DROP, KIND_MOVE, KIND_PURCHASE, Event
from compass.drops import (ACQUIRED, KIND_CRAFTED, KIND_FORGED, KIND_MADE, KIND_SWAPPED, KIND_TAKEN_OUT,
                           NEVER_SEEN, Verdict, is_an_acquisition, where_you_got_it)

ROOT = Path(__file__).resolve().parent.parent


def an_event(n: int, *, quantity: int = 1, item: int = 89007, day: str = "2026-09-18") -> Event:
    at = f"{day}T22:{n:02d}:00.0000000+00:00"
    return Event(id=n, dedup_key=f"k{n}", machine="CHINO-DESKTOP", occurred_at=at, character="Roba Vieja",
                 magic_find=0, entity_kind="item", entity_id=item, quantity=quantity, map_id=1,
                 activity="drf-live", unit_price_copper=None, price_basis="", map_name="Sandswept Isles",
                 name="Polysaturating Reverberating Infusion (Gray)", rarity="Ascended", icon_url="")


class AnArchive:
    def __init__(self, rows: list[Event]) -> None:
        self.rows = rows
        self.asked = 0

    def history_for(self, item_id: int, *, limit: int = 200) -> list[Event]:
        self.asked = limit
        return [e for e in self.rows if e.entity_id == item_id and e.quantity > 0][:limit]

    def first_day(self) -> str:
        return "2026-08-11"

    def item_types(self, ids):  # noqa: ANN001, ANN201
        return {}


class TheRuleTests(unittest.TestCase):
    def test_the_kinds_that_are_places_he_got_it(self) -> None:
        self.assertEqual((KIND_DROP, KIND_CRAFTED, KIND_FORGED, KIND_MADE), ACQUIRED)
        for kind in (KIND_SWAPPED, KIND_TAKEN_OUT, KIND_PURCHASE, KIND_MOVE):
            self.assertFalse(is_an_acquisition(Verdict(kind)), kind)
        self.assertFalse(is_an_acquisition(None), "a row with no verdict is not listed")

    def test_only_the_drop_is_listed_in_the_drops_tabs_words(self) -> None:
        rows = [an_event(26, quantity=1), an_event(25, quantity=1), an_event(11, quantity=1), an_event(2, quantity=1)]
        verdicts = {"k26": Verdict(KIND_TAKEN_OUT, says="taken out of your ring"),
                    "k25": Verdict(KIND_PURCHASE, says="bought 1 on the trading post"),
                    "k11": Verdict(KIND_DROP, says="dropped"),
                    "k2": Verdict(KIND_SWAPPED, says="taken out of your gear when X went in")}
        said = where_you_got_it(AnArchive(rows), 89007, verdict_of=lambda e: verdicts[e.dedup_key],
                                words=lambda e, v: (f"the tab's words: {v.says}", ""))
        self.assertEqual(["the tab's words: dropped"], [r["from"] for r in said["rows"]])
        self.assertEqual([rows[2].local_time()], [r["time"] for r in said["rows"]], "the 22:11 UTC row")

    def test_a_drop_not_yet_confirmed_carries_the_drops_tabs_waiting_words(self) -> None:
        """Block 24, section 8: the Red's 20 Sep 20:39:16 row read "dropped" here and
        "dropped · seen in game 20:39:16, not in the API's reads" on the Drops tab."""
        from compass.screens.drops import row_of
        from compass.server import _from_and_waiting

        rows = [an_event(11, quantity=1), an_event(2, quantity=1)]
        verdicts = {"k11": Verdict(KIND_DROP, says="dropped", confirmed=False,
                                   waiting="seen in game 20:39:16, not in the API's reads"),
                    "k2": Verdict(KIND_DROP, says="dropped")}
        said = where_you_got_it(AnArchive(rows), 89007, verdict_of=lambda e: verdicts[e.dedup_key],
                                words=lambda e, v: _from_and_waiting(row_of(e, v)))
        self.assertEqual([("dropped", "seen in game 20:39:16, not in the API's reads"), ("dropped", "")],
                         [(r["from"], r["waiting"]) for r in said["rows"]])
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("""(r.waiting ? '<span class="unconf"> · ' + r.waiting + "</span>" : "")""", page)

    def test_crafted_forged_and_made_are_places_he_got_it(self) -> None:
        rows = [an_event(n) for n in (5, 4, 3)]
        kinds = {"k5": KIND_CRAFTED, "k4": KIND_FORGED, "k3": KIND_MADE}
        said = where_you_got_it(AnArchive(rows), 89007, verdict_of=lambda e: Verdict(kinds[e.dedup_key], says="x"))
        self.assertEqual(3, len(said["rows"]))

    def test_nothing_that_qualifies_says_the_empty_sentence(self) -> None:
        rows = [an_event(n) for n in (5, 4)]
        said = where_you_got_it(AnArchive(rows), 89007,
                                verdict_of=lambda e: Verdict(KIND_PURCHASE, says="bought for 500 Tales of Dungeon Delving"))
        self.assertEqual([], said["rows"])
        self.assertEqual(NEVER_SEEN.format(since="which begins on 2026-08-11"), said["none"])

    def test_the_newest_real_ones_are_found_past_a_run_of_purchases(self) -> None:
        rows = [an_event(n) for n in range(59, 0, -1)]
        archive = AnArchive(rows)
        said = where_you_got_it(archive, 89007, limit=5,
                                verdict_of=lambda e: Verdict(KIND_DROP if e.id < 3 else KIND_PURCHASE, says="dropped"))
        self.assertEqual(200, archive.asked, "more arrivals are looked at than are listed")
        self.assertEqual([rows[-2].local_time(), rows[-1].local_time()], [r["time"] for r in said["rows"]])


class TheItemScreenNeverWaitsTests(unittest.TestCase):
    def test_being_worked_out_at_once_then_the_list(self) -> None:
        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        app = AppState(make_settings(temp_root()))
        # The window's data is in: before it nothing is read at all (block 25, section 1).
        app.graph = SimpleNamespace()
        rows = [an_event(11, day="2026-09-18")]
        archive = AnArchive(rows)
        read = threading.Event()
        release = threading.Event()

        def day_verdicts(day, counted=None, *, landed=False, held_as_read=False):  # noqa: ANN001, ANN202
            read.set()
            release.wait(10)
            app._drops_days = {**getattr(app, "_drops_days", {}), day: {"verdicts": [(rows[0], Verdict(KIND_DROP, says="dropped"))]}}
            return app._drops_days[day]

        with mock.patch.object(type(app), "reader", lambda self: SimpleNamespace(archive=archive)), \
                mock.patch.object(type(app), "record_events_for", lambda self, item_id: []), \
                mock.patch.object(type(app), "_day_verdicts", staticmethod(day_verdicts)):
            started = time.monotonic()
            first = app.where_you_got_it(89007)
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertEqual((True, "being worked out", 89007), (first["working"], first["none"], first["item_id"]))
            self.assertTrue(read.wait(5), "the day is read behind the screen")
            release.set()
            ends = time.monotonic() + 10
            while app.where_you_got_it(89007).get("working") and time.monotonic() < ends:
                time.sleep(0.05)
            said = app.where_you_got_it(89007)
        self.assertEqual(["dropped"], [r["from"] for r in said["rows"]])

    def test_the_page_asks_again_while_it_is_worked_out(self) -> None:
        page = (ROOT / "compass" / "web" / "app.js").read_text(encoding="utf-8")
        body = page[page.index("function renderWhereYouGotIt(w)"):page.index("var BOOK_CAP = 10")]
        self.assertIn('api("/api/where-you-got-it?item=" + encodeURIComponent(w.item_id)).then(renderWhereYouGotIt);',
                      body)
        self.assertIn("String(d.item.id) !== String(w.item_id)", body, "only for the item still on screen")


class ARowTheDaysReadDoesNotHoldTests(unittest.TestCase):
    def test_it_is_judged_on_its_own_second(self) -> None:
        from tests.compass_support import temp_root
        from tests.test_blackbox_reader import SCHEMA
        from compass.blackbox import Archive

        path = temp_root() / "archive.db"
        conn = sqlite3.connect(path)
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
        for n, (at, item, qty) in enumerate((("2026-08-12T10:00:00.1000000+00:00", 5, 1),
                                             ("2026-08-12T10:00:00.9000000+00:00", 6, -1),
                                             ("2026-08-12T10:00:01.0000000+00:00", 7, 1),
                                             ("2026-08-12T09:59:59.9999999+00:00", 8, 1)), start=1):
            conn.execute("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")",
                         (n, f"k{n}", 1, "CHINO-DESKTOP", at, "", "Babyrasta", 0, "item", item, qty, None,
                          "drf-live", None, "", None, None, 0.0, 0.0, 0.0))
        conn.commit()
        conn.close()
        second = Archive(path).of_the_second("2026-08-12T10:00:00.5000000+00:00")
        self.assertEqual(["k1", "k2"], [e.dedup_key for e in second], "the one second, oldest first")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
