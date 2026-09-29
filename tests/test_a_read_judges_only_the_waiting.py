"""Block 29, section 3: when a read lands, only the drops still waiting for it are judged
again - never the whole day (the flood test's Finding 5; his "Add it" of 27 September:
a drop is judged against the account's reads around it, never against the day).

A verdict that is final never changes; only one still waiting can - a thing he already held,
"seen in game, not yet confirmed" until a read shows more of it than the read before; and
every row since the last read, whose read after it has not come.  A new read of what he
holds judges those again, by the same function the whole day is built by; a new read of the
ledger judges again the rows from the earliest moment a fact of it can reach.  A line another
PC heard joins as a landing does.  The day is built whole only where every verdict's inputs
change.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import droprecord, keptday
from compass.drops import SNAPSHOTS_READ, Holdings, Verdict
from compass.keptday import KeptDay
from compass.screens import drops as screen
from tests.test_alerts_sound_at_once import a_read
from tests.test_the_day_is_judged_the_same_both_ways import (DUST, ECTO, QUARTZ, ORE, a_line, a_window, stamp,
                                                             the_day, differences)

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc


def settled(app, seconds: float = 10.0) -> None:  # noqa: ANN001
    """The judging thread and any build behind the screen have finished."""
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        with app._today_done:
            building = app._today_building
        if not building and app.judging_done():
            return
        time.sleep(0.02)
    raise AssertionError("the judging did not finish")


class Judged:
    """The kept day's one judging of a row, counted."""

    def __init__(self) -> None:
        self.rows: list[str] = []
        self._judge = KeptDay._judge

    def __call__(self, kept, entry):  # noqa: ANN001, ANN204
        self.rows.append(entry.base.dedup_key)
        return self._judge(kept, entry)


class ANewReadOfWhatHeHoldsTests(unittest.TestCase):
    def test_only_the_waiting_are_judged_again(self) -> None:
        # Reads at 200 and 40 minutes ago; the day's drops between 100 and 60 minutes ago:
        # every one has both its reads, so only a drop still waiting can move.
        app = a_window(reads_ago=(200.0, 40.0))
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=100)
        for n in range(60):
            at = start + _dt.timedelta(seconds=40 * n)
            items = {DUST: 1} if n % 3 == 0 else {QUARTZ: 2 + n % 5}   # dust he holds, quartz he does not
            app._write_the_alerts_log(app.heard_at_once(a_line(at, items, {}, n + 1)))
        kept = app.kept_today()
        waiting = sorted(entry.base.dedup_key for entry in kept.waiting)
        self.assertEqual(20, len(waiting), "the dust waits for a read that shows more of it")
        a_read(app, {DUST: 60, ECTO: 300}, minutes_ago=1.0)                 # the next read: dust up by 20
        judged = Judged()
        with mock.patch.object(KeptDay, "_judge", lambda kept_, entry: judged(kept_, entry)):
            app.judge_the_waiting("a new read of what he holds")
            settled(app)
        self.assertEqual(waiting, sorted(judged.rows), "N waiting, N judged again, 0 others")
        self.assertEqual(0, len(kept.waiting), "the read confirmed every one of them")
        heard = the_day(app)
        app._build_today()
        self.assertEqual([], differences(heard, the_day(app)), "the same as the day built whole")

    def test_the_rows_since_the_last_read_wait_for_the_next(self) -> None:
        app = a_window(reads_ago=(200.0,))
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        for n in range(30):
            app._write_the_alerts_log(app.heard_at_once(a_line(start + _dt.timedelta(seconds=30 * n),
                                                                {QUARTZ: 1, ORE: 2}, {}, n + 1)))
        a_read(app, {DUST: 40, QUARTZ: 30, ORE: 60}, minutes_ago=0.5)
        judged = Judged()
        with mock.patch.object(KeptDay, "_judge", lambda kept_, entry: judged(kept_, entry)):
            app.judge_the_waiting("a new read of what he holds")
            settled(app)
        self.assertEqual(60, len(judged.rows), "every thing since the read before: its read after landed")
        heard = the_day(app)
        app._build_today()
        self.assertEqual([], differences(heard, the_day(app)))

    def a_day(self, rows: int, waiting: int) -> tuple[KeptDay, Holdings]:
        app = a_window(reads_ago=(200.0, 95.0))
        self.addCleanup(app._stop.set)
        day = app.today_kept()["day"]
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=190)
        judged = []
        for n in range(rows):
            at = start + _dt.timedelta(milliseconds=(90 * 60 * 1000 // rows) * n)
            item = DUST if n < waiting else (ECTO, QUARTZ, ORE)[n % 3]
            event = droprecord.to_events({"key": f"drflive:day:{n}", "at": droprecord.stamp7(stamp(at)),
                                          "character": "Supply Side Jesuz", "items": [[item, 1]], "currencies": [],
                                          "seen_by": ["CHINO-DESKTOP"]}, app.graph)[0]
            verdict = (Verdict("drop", says="dropped", confirmed=False, waiting="seen in game, not yet confirmed")
                       if n < waiting else Verdict("drop", says="dropped"))
            judged.append((event, verdict))
        judged.reverse()
        inputs = app._day_inputs(day, app.trades_asked_at())
        kept = KeptDay.built_from(day, judged, inputs, row_of=lambda e, v: {"kind": v.kind, "name": e.name,
                                                                           "worth": e.worth})
        kept.row_of = screen.row_of
        a_read(app, {DUST: 4000, ECTO: 300}, minutes_ago=1.0)
        return kept, Holdings.over(app.settings.storage.directory, [day], None)

    def test_a_thousand_waiting_cost_the_same_in_a_day_of_a_thousand_and_of_a_hundred_thousand(self) -> None:
        took = {}
        for rows in (1000, 100000):
            kept, holdings = self.a_day(rows, 1000)
            started = time.perf_counter()
            again = kept.waiting_for_reads(holdings)
            kept.inputs.holdings = holdings
            kept.judge_again(again)
            took[rows] = time.perf_counter() - started
            self.assertEqual(1000, len(again))
            self.assertEqual(0, len(kept.waiting))
        print(f"[a read] 1,000 waiting: day of 1,000 {took[1000]:.3f} s; day of 100,000 {took[100000]:.3f} s")
        self.assertLess(took[100000], 2 * took[1000] + 0.05)


def a_gear_read(app, worn: dict, *, minutes_ago: float) -> None:  # noqa: ANN001
    """The recorder's read of what is worn: each thing socketed in a piece's slot."""
    import gzip

    at = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=minutes_ago)
    folder = Path(app.settings.storage.directory) / "market" / "account" / at.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / f"{at:%H%M%S}-cccccccc.jsonl.gz", "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"kind": "account", "started_at": at.isoformat()}}) + "\n")
        for item_id, (count, slot) in worn.items():
            out.write(json.dumps({"kind": "socketed", "what": "infusion", "item_id": item_id, "count": count,
                                  "slot": slot, "location": "Equipped"}) + "\n")
        out.write(json.dumps({"_compass_end": {"records": len(worn)}}) + "\n")


class AThingTakenOutAndPutBackTests(unittest.TestCase):
    """Found by the equivalence truth on his 24 September: a Queen Bee Infusion taken out of
    his boots at 14:26:22 and put back read "not in the API's reads" when the row that came
    out landed before the one that went back in, and "taken out of your boots" built whole:
    the row that goes back in changes the one that came out (``drops.taken_out_of``)."""

    def test_the_one_that_came_out_reads_taken_out_once_the_other_lands(self) -> None:
        infusion = DUST                                    # a thing he wears, for the test's reads
        app = a_window(reads_ago=(200.0,), held={ECTO: 5})
        self.addCleanup(app._stop.set)
        a_gear_read(app, {infusion: (1, "Boots")}, minutes_ago=30.0)
        a_gear_read(app, {infusion: (1, "Boots")}, minutes_ago=2.0)
        at = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=20)
        app._write_the_alerts_log(app.heard_at_once(a_line(at, {infusion: 1}, {}, 1)))
        out = [row for row in app.today_kept()["rows"] if row["item_id"] == infusion]
        self.assertEqual("drop", out[0]["kind"], "the other half has not landed yet")
        app._write_the_alerts_log(app.heard_at_once(a_line(at + _dt.timedelta(minutes=3), {infusion: -1}, {}, 2)))
        rows = {row["quantity"]: row for row in app.today_kept()["rows"]}
        self.assertEqual("taken out", rows[1]["kind"])
        self.assertEqual("taken out of your boots", rows[1]["from"])
        heard = the_day(app)
        app._build_today()
        self.assertEqual([], differences(heard, the_day(app)))


class ANewReadOfTheLedgerTests(unittest.TestCase):
    def test_it_judges_again_only_the_rows_a_new_fact_can_reach(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=60)
        for n in range(60):
            app._write_the_alerts_log(app.heard_at_once(a_line(start + _dt.timedelta(minutes=n), {ECTO: 100}, {},
                                                                n + 1)))
        # A read of the ledger holding one fill of 100 Glob of Ectoplasm, 10 minutes ago.
        fill_at = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=10, seconds=30)
        folder = Path(app.settings.storage.directory) / "market" / "transactions" / fill_at.strftime("%Y-%m-%d")
        folder.mkdir(parents=True, exist_ok=True)
        import gzip

        with gzip.open(folder / f"{fill_at:%H%M%S}-bbbbbbbb.jsonl.gz", "wt", encoding="utf-8") as out:
            out.write(json.dumps({"_compass": {"kind": "transactions", "started_at": fill_at.isoformat()}}) + "\n")
            out.write(json.dumps({"kind": "history_buy", "id": "fill-1", "item_id": ECTO, "quantity": 100,
                                  "price": 1700, "created": fill_at.isoformat(), "purchased": fill_at.isoformat()})
                      + "\n")
            out.write(json.dumps({"_compass_end": {"records": 1}}) + "\n")
        from tests.test_alerts_sound_at_once import a_ledger_read

        a_ledger_read(app, seconds_from_now=-5)
        judged = Judged()
        with mock.patch.object(KeptDay, "_judge", lambda kept_, entry: judged(kept_, entry)):
            app.check_today()
            settled(app)
        reach = fill_at - _dt.timedelta(seconds=60)          # a fill reaches a minute before it
        expected = sum(1 for n in range(60) if start + _dt.timedelta(minutes=n) >= reach)
        self.assertEqual(expected, len(judged.rows), "the rows from the fill's reach, and none before")
        kinds = [row["from"] for row in app.today_kept()["rows"]]
        self.assertTrue(any(said.startswith("bought 100 on the trading post") for said in kinds), kinds[:5])
        heard = the_day(app)
        app._build_today()
        self.assertEqual([], differences(heard, the_day(app)))


    def test_a_listing_made_long_ago_reaches_only_its_minute_and_a_half(self) -> None:
        """Found by the read-by-read truth on his 26 September: a ledger read holding a listing
        made hours before judged the whole day again from the listing's making.  A listing
        reaches only a thing that left the bags within 90 s of it."""
        import gzip

        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=60)
        for n in range(60):
            items = {ECTO: -5} if n == 15 else {ECTO: 100}
            app._write_the_alerts_log(app.heard_at_once(a_line(start + _dt.timedelta(minutes=n), items, {}, n + 1)))
        made = start + _dt.timedelta(minutes=15, seconds=20)
        folder = Path(app.settings.storage.directory) / "market" / "transactions" / made.strftime("%Y-%m-%d")
        folder.mkdir(parents=True, exist_ok=True)
        read_at = _dt.datetime.now(tz=UTC) - _dt.timedelta(seconds=30)
        with gzip.open(folder / f"{read_at:%H%M%S}-dddddddd.jsonl.gz", "wt", encoding="utf-8") as out:
            out.write(json.dumps({"_compass": {"kind": "transactions", "started_at": read_at.isoformat()}}) + chr(10))
            out.write(json.dumps({"kind": "current_sell", "id": "listing-1", "item_id": ECTO, "quantity": 5,
                                  "price": 1800, "created": made.isoformat()}) + chr(10))
            out.write(json.dumps({"_compass_end": {"records": 1}}) + chr(10))
        from tests.test_alerts_sound_at_once import a_ledger_read

        a_ledger_read(app, seconds_from_now=-5)
        judged = Judged()
        with mock.patch.object(KeptDay, "_judge", lambda kept_, entry: judged(kept_, entry)):
            app.check_today()
            settled(app)
        self.assertEqual(3, len(judged.rows), "the rows of 15, 16 and 14 minutes in: a minute and a half each side")
        rows = {row["quantity"]: row for row in app.today_kept()["rows"]}
        self.assertEqual("listed on the trading post", rows[-5]["from"])
        heard = the_day(app)
        app._build_today()
        self.assertEqual([], differences(heard, the_day(app)))


class NoWholeDayForWhatIsNotTheWholeDayTests(unittest.TestCase):
    def test_a_follower_behind_its_own_record_makes_no_build(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        app.today_kept()
        builds = app._today_builds
        gate = threading.Event()
        real = app.heard_at_once
        app.follow_the_record()
        time.sleep(0.4)
        with mock.patch.object(app, "heard_at_once", lambda line: (gate.wait(10), real(line))[1]):
            writer = droprecord.Writer(app.settings, machine="DEDICATED-PC")
            now = _dt.datetime.now(tz=UTC)
            for n in range(20):
                writer.put(a_line(now + _dt.timedelta(milliseconds=n), {QUARTZ: 1}, {}, 70 + n, machine="DEDICATED-PC"))
            writer.stop()
            time.sleep(0.6)
            for _ in range(3):
                app.check_today()                       # the follower is behind its own record
            self.assertEqual(builds, app._today_builds, "no build for lines this PC is judging")
            gate.set()
            settled(app)
        self.assertEqual(builds, app._today_builds)
        self.assertEqual(20, sum(1 for row in app.today_kept()["rows"] if row["name"] == "Quartz Crystal"))

    def test_a_line_of_another_pc_joins_without_a_build(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        published = Path(app.settings.storage.state_directory).parent / "copy" / "drops.jsonl"
        published.parent.mkdir(parents=True, exist_ok=True)
        published.write_text("", encoding="utf-8")
        app.published_record_path = lambda: published
        app.today_kept()
        builds = app._today_builds
        line = a_line(_dt.datetime.now(tz=UTC), {QUARTZ: 3}, {}, 1, machine="DEDICATED-PC")
        with published.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line) + "\n")
        app.check_today()
        settled(app)
        self.assertEqual(builds, app._today_builds)
        self.assertEqual(["Quartz Crystal"], [row["name"] for row in app.today_kept()["rows"]])
        app.check_today()
        settled(app)
        self.assertEqual(1, len(app.today_kept()["rows"]), "looked at once")

    def test_each_look_at_the_other_pcs_lines_starts_where_the_last_ended(self) -> None:
        from compass.blackbox import today

        app = a_window()
        self.addCleanup(app._stop.set)
        published = Path(app.settings.storage.state_directory).parent / "copy" / "drops.jsonl"
        published.parent.mkdir(parents=True, exist_ok=True)
        now = _dt.datetime.now(tz=UTC)
        lines = [a_line(now + _dt.timedelta(milliseconds=n), {QUARTZ: 1}, {}, 200 + n, machine="DEDICATED-PC")
                 for n in range(30)]
        published.write_text("".join(json.dumps(line) + "\n" for line in lines[:20]), encoding="utf-8")
        app.published_record_path = lambda: published
        app.today_kept()
        app.check_today()
        settled(app)
        self.assertEqual(20, len(app.today_kept()["rows"]))
        looked: list[str] = []
        real = KeptDay.heard

        def counting(kept, key):  # noqa: ANN001, ANN202
            looked.append(key)
            return real(kept, key)

        def look() -> list[str]:
            looked.clear()
            with mock.patch.object(KeptDay, "heard", counting):
                return [str(line.get("key")) for line in app._lines_from_elsewhere(today())]

        with published.open("a", encoding="utf-8") as out:
            out.write("".join(json.dumps(line) + "\n" for line in lines[20:]))
        new = look()
        self.assertEqual([str(line["key"]) for line in lines[20:]], new)
        self.assertEqual(10, len(looked), "the twenty looked at before are not looked at again")
        self.assertEqual([], look())
        self.assertEqual([], looked, "nothing new, nothing looked at")
        # The file written again (a merge): read from its start, every line looked at once more.
        published.unlink()
        published.write_text("".join(json.dumps(line) + "\n" for line in reversed(lines)), encoding="utf-8")
        look()
        self.assertEqual(30, len(looked))

    def test_a_second_whole_build_reads_no_snapshot_that_did_not_move(self) -> None:
        app = a_window(reads_ago=(200.0, 120.0, 40.0))
        self.addCleanup(app._stop.set)
        app.today_kept()
        before = SNAPSHOTS_READ[0]
        app._build_today()
        self.assertEqual(before, SNAPSHOTS_READ[0], "every read kept by its name and write time")
        a_read(app, {DUST: 50}, minutes_ago=1.0)
        app._build_today()
        self.assertEqual(before + 1, SNAPSHOTS_READ[0], "only the new one read")

    def test_two_builds_never_overlap(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        app.today_kept()
        running, most = [0], [0]
        real = type(app)._build_today

        def build(self_):  # noqa: ANN001, ANN202
            running[0] += 1
            most[0] = max(most[0], running[0])
            time.sleep(0.05)
            try:
                return real(self_)
            finally:
                running[0] -= 1

        with mock.patch.object(type(app), "_build_today", build):
            for why in ("a new day", "one", "two", "three"):
                app.drops_today_stale(why)
            settled(app)
        self.assertEqual(1, most[0])

    def test_what_still_builds_the_day_whole(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        causes = sorted(set(__import__("re").findall(r'drops_today_stale\("([^"]+)"\)', source)))
        self.assertEqual(["Black Box's archive moved", "a new day", "the reference read again"], causes)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
