"""The five-minute lane: the items he watches, the flips list and his open orders
and listings (block 18, section 3; his words: "Add my open orders and listings
to the five minute group").

The lane was his manual list, his conditions and everything he holds - 634 to
669 items read every five minutes, 643 MB a day.  Now it is his manual list,
his watch conditions, the fast flips list (worked out by the recorder after
every hourly full book, on the fold's own thread) and the items of his open
buy orders and sell listings; what he holds rides the hourly full book.  The
lane is a plain file of this PC, and the five-minute run reads exactly its ids.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from compass.archive import SnapshotWriter, iter_snapshot
from compass.conditions import DEPTH, Watch, WatchList
from compass.market import LANE_FILENAME, LANE_NO_FLIPS_YET, LANE_WORDS
from compass.moves import MovesFolder, MovesStore
from tests.compass_support import temp_root
from tests.test_market import MarketBase


class LaneBase(MarketBase):
    def a_condition(self, item_id: int) -> None:
        WatchList(self.settings.storage.state_directory).add(
            Watch(id="", item_id=item_id, name=f"item {item_id}", kind=DEPTH, price=10, units=5))

    def open_orders(self, *orders: tuple[int, str]) -> None:
        """One transactions snapshot with these open buy orders and sell listings:
        what is open is the newest snapshot's alone."""
        at = self.clock.now() - _dt.timedelta(minutes=1)
        writer = SnapshotWriter.start(Path(self.settings.storage.directory) / "market", "transactions", "t" * 32, at)
        writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
        writer.write_rows([{"kind": kind, "id": n, "item_id": item_id, "quantity": 3, "price": 100,
                            "created": at.isoformat()} for n, (item_id, kind) in enumerate(orders, start=1)])
        writer.finish({"records": len(orders), "complete": True})

    def an_open_order(self, item_id: int) -> None:
        self.open_orders((item_id, "current_buy"))

    def flips_of(self, *ids: int):  # noqa: ANN201
        return mock.patch("compass.flips.find", return_value=([mock.Mock(item_id=i) for i in ids], {"counting": ""}))

    def lane_file(self) -> dict:
        return json.loads((Path(self.settings.storage.state_directory) / "market" / LANE_FILENAME)
                          .read_text(encoding="utf-8"))


class WhatIsOnTheLaneTests(LaneBase):
    def test_his_list_his_conditions_the_flips_list_and_his_open_orders(self) -> None:
        self.watchlist.add(3)
        self.a_condition(5)
        self.open_orders((7, "current_buy"), (11, "current_sell"))
        recorder = self.recorder()
        recorder.run_job(recorder.jobs["holdings"])            # he holds 2, 5 and 9
        with self.flips_of(9, 13, 99999):                     # 99999 is not on the trading post
            recorder.work_out_the_lane()
        lane = self.lane_file()
        self.assertEqual(([3], [5], [9, 13], [7, 11]),
                         (lane["manual"], lane["conditions"], lane["flips"], lane["orders"]))
        self.assertEqual([3, 5, 7, 9, 11, 13], lane["ids"])
        self.assertNotIn(2, lane["ids"], "held and nothing else: it rides the hourly full book")
        self.assertEqual(self.clock.now().isoformat(), lane["at"])

    def test_until_the_first_flips_list_the_lane_is_the_other_three(self) -> None:
        self.watchlist.add(3)
        self.an_open_order(7)
        recorder = self.recorder()
        self.assertEqual([3, 7], recorder.watch_ids())
        lane = self.lane_file()
        self.assertEqual(([], None), (lane["flips"], lane["at"]))
        self.assertEqual(LANE_NO_FLIPS_YET, recorder.lane_health()["lane_stale"])

    def test_the_five_minute_run_reads_exactly_the_files_ids(self) -> None:
        self.watchlist.add(3)
        self.an_open_order(7)
        recorder = self.recorder()
        with self.flips_of(9, 13):
            recorder.work_out_the_lane()
        run = recorder.run_job(recorder.jobs["listings-watch"])
        self.assertTrue(run.ok, run.error)
        header, rows, _ = iter_snapshot(self.snapshots("listings-watch")[-1])
        self.assertEqual(self.lane_file()["ids"], sorted(int(r["id"]) for r in rows))
        self.assertEqual(len(self.lane_file()["ids"]), header["ids_requested"])

    def test_a_condition_added_later_joins_at_the_next_run(self) -> None:
        recorder = self.recorder()
        with self.flips_of(9):
            recorder.work_out_the_lane()
        self.a_condition(5)
        self.assertEqual([5, 9], recorder.watch_ids(), "the flips list kept, his new condition added")
        self.assertEqual([5, 9], self.lane_file()["ids"])

    def test_what_is_open_is_the_newest_snapshots_alone_and_older_ones_are_not_opened(self) -> None:
        self.open_orders((7, "current_buy"))
        self.clock.advance(360)
        self.open_orders((11, "current_sell"))
        recorder = self.recorder()
        with mock.patch("compass.market.iter_snapshot", wraps=iter_snapshot) as opened:
            self.assertEqual([11], recorder.lane_now()["orders"], "the order on 7 was filled or cancelled")
            self.assertEqual(1, opened.call_count, "only the newest transactions snapshot is read")
            recorder.lane_now()
            self.assertEqual(1, opened.call_count, "an unchanged snapshot is not read again")

    def test_while_the_fold_cannot_answer_the_lane_keeps_its_list(self) -> None:
        recorder = self.recorder()
        with self.flips_of(9):
            recorder.work_out_the_lane()
        with mock.patch("compass.flips.find", return_value=([], {"counting": "folding the week's books: 3 of 90"})):
            recorder.work_out_the_lane()
        self.assertEqual([9], self.lane_file()["flips"])


class WhatItSaysTests(LaneBase):
    def test_the_jobs_words(self) -> None:
        self.assertEqual("order-book depth for the items you watch, the flips list and your open orders and listings",
                         LANE_WORDS)
        self.assertEqual(LANE_WORDS, self.recorder().jobs["listings-watch"].description)

    def test_the_health_files_counts(self) -> None:
        self.watchlist.add(3)
        self.a_condition(5)
        self.an_open_order(7)
        recorder = self.recorder()
        recorder.run_job(recorder.jobs["holdings"])
        with self.flips_of(9, 13):
            recorder.work_out_the_lane()
        said = recorder.health_payload()["watchlist"]
        self.assertEqual((1, 1, 2, 1, 5), (said["manual"], said["conditions"], said["flips"], said["orders"], said["lane"]))
        self.assertEqual(4, said["holdings"], "kept for the holdings job: 2, 5, 9 and 19721")
        self.assertEqual("", said["lane_stale"])

    def test_a_flips_list_older_than_three_hours_is_said(self) -> None:
        recorder = self.recorder()
        with self.flips_of(9):
            recorder.work_out_the_lane()
        self.clock.advance(3 * 3600 + 60)
        said = recorder.lane_health()["lane_stale"]
        when = (self.clock.now() - _dt.timedelta(seconds=3 * 3600 + 60)).astimezone().strftime("%H:%M")
        self.assertEqual(f"the flips list on the five-minute lane was worked out at {when}, more than 3 hours ago", said)
        self.assertEqual([9], recorder.watch_ids(), "read all the same")


class TheFoldsThreadTests(unittest.TestCase):
    def test_the_lane_is_worked_out_right_after_the_fold_on_its_thread(self) -> None:
        order: list[str] = []
        folder = MovesFolder(MovesStore(temp_root() / "series"), temp_root(),
                             after_fold=lambda: order.append(f"lane on {threading.current_thread().name}"))
        with mock.patch.object(folder, "fold_now", side_effect=lambda: order.append("fold")):
            folder.wake()
            self.assertTrue(folder.wait(5))
        self.assertEqual(["fold", "lane on compass-moves"], order)

    def test_a_stopped_fold_does_not_work_it_out(self) -> None:
        called: list[int] = []
        folder = MovesFolder(MovesStore(temp_root() / "series"), temp_root(), after_fold=lambda: called.append(1))
        folder._stop.set()
        with mock.patch.object(folder, "fold_now", return_value=0):
            folder._run()
        self.assertEqual([], called)


if __name__ == "__main__":
    unittest.main()
