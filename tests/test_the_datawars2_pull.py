"""History 1, section 3: DataWars2's daily history, pulled once, politely, resumably.

Against a stand-in on 127.0.0.1 that serves the check's saved answers (tests/datawars2_standin.py):
Ectoplasm and Mystic Coin come in one request, a line a day with every column of each era, the
manifest right; a run stopped between the two continues at the second; errors are asked again
after 5, 30 and 120 seconds and five in a row stop the run; nothing is asked faster than once a
second, and the pull says who it is.  No test here reaches the site.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from compass.history import datawars2
from compass.history.datawars2 import AnswerError, fetch, item_list, pull_datawars2, rows_by_item
from compass.history.store import TWINS, HistoryStore

from tests.compass_support import temp_root
from tests.datawars2_standin import StandIn, saved_rows

LOCAL = {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}


class Heard(list):
    def __call__(self, text: str) -> None:
        self.append(text)


class Waits:
    """time.sleep, written down and not slept."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.waits.append(round(seconds, 3))


def saved_count(item: int) -> tuple[int, int]:
    """(rows, distinct days) in the saved answer for one item."""
    _, rows = saved_rows()
    days = {line.split(",")[1][:10] for line in rows[item]}
    return len(rows[item]), len(days)


class ThePull(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, LOCAL)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = temp_root() / "history"

    def test_two_items_in_one_request_every_era_the_manifest_right(self) -> None:
        heard = Heard()
        with StandIn() as site:
            said = pull_datawars2(HistoryStore(self.root), [19721, 19976], say=heard, base=site.url)
        self.assertEqual([path for _, path in site.asked], ["/gw2/v2/history/csv?itemID=19721,19976"])
        self.assertEqual(site.agents, ["GW2 Compass one-time history load (personal use)"])
        self.assertEqual((said.requests, said.items_done, said.errors, said.stopped), (1, 2, 0, ""))
        store = HistoryStore(self.root)
        for item, (rows, days) in ((19721, (4970, 4961)), (19976, (5001, 4999))):
            self.assertEqual(saved_count(item), (rows, days))
            lines = store.lines("daily", item)
            self.assertEqual(len(lines), days)
            self.assertEqual(len(lines) + sum(len(l.get(TWINS, ())) for l in lines), rows)
            by_day = {l["at"]: l for l in lines}
            first, sold, avg = by_day["2012-10-12"], by_day["2019-03-21"], by_day["2019-07-14"]
            self.assertIn("buy_price_max", first)
            self.assertNotIn("buy_price_avg", first)
            self.assertNotIn("buy_sold", first)
            self.assertIn("buy_value", by_day["2018-07-23"])
            self.assertIn("buy_sold", sold)
            self.assertNotIn("buy_price_avg", sold)
            self.assertIn("buy_price_avg", avg)
            self.assertEqual((avg["buy"], avg["sold"], avg["bought"]),
                             (avg["buy_price_avg"], avg["sell_sold"], avg["buy_sold"]))
            said_item = store.manifest.source(item, "daily", "datawars2")
            self.assertEqual((said_item["rows"], said_item["lines"], said_item["first"], said_item["last"]),
                             (rows, days, "2012-10-12", "2026-09-29"))
        run = store.manifest.run("datawars2")
        self.assertEqual((run["items_total"], run["items_done"], run["requests"]), (2, 2, 1))
        self.assertGreater(run["wire_bytes"], 0)
        self.assertLess(run["wire_bytes"], run["body_bytes"], "the answer came packed")
        self.assertIn("DataWars2 pull: 2 of 2 items done", " ".join(heard))

    def test_the_rows_are_the_saved_answers_cell_for_cell(self) -> None:
        with StandIn() as site:
            pull_datawars2(HistoryStore(self.root), [19721], say=Heard(), base=site.url)
            text = site.answer_for([19721]).encode("utf-8")
        wanted = rows_by_item(text)[19721]
        lines = HistoryStore(self.root).lines("daily", 19721)
        kept = [row for line in lines for row in [line, *line.get(TWINS, ())]]
        self.assertEqual(len(kept), len(wanted))
        for row in wanted:
            match = [k for k in kept if k["date"] == row["date"]]
            self.assertEqual(len(match), 1, row["date"])
            for name, value in row.items():
                self.assertEqual(match[0][name], value, f"{row['date']} {name}")

    def test_a_run_stopped_after_the_first_item_continues_at_the_second(self) -> None:
        first = Heard()

        def say(text: str) -> None:
            first.append(text)
            if text.startswith("DataWars2 pull: 1 of 2 items done"):
                raise KeyboardInterrupt

        with StandIn() as site:
            with self.assertRaises(KeyboardInterrupt):
                pull_datawars2(HistoryStore(self.root), [19721, 19976], say=say, base=site.url, every=1)
            store = HistoryStore(self.root)
            self.assertEqual([store.done("daily", i, "datawars2") for i in (19721, 19976)], [True, False])
            again = Heard()
            said = pull_datawars2(store, [19721, 19976], say=again, base=site.url, every=1)
        self.assertEqual([path for _, path in site.asked], ["/gw2/v2/history/csv?itemID=19721,19976",
                                                            "/gw2/v2/history/csv?itemID=19976"])
        self.assertEqual(again[0], "DataWars2 pull: 2 items on the list, 1 already pulled, 1 to go; 2 a request, "
                                   "a request at most every 1 s")
        self.assertEqual((said.already, said.items_done), (1, 1))
        self.assertEqual(len(HistoryStore(self.root).lines("daily", 19721)), 4961, "the first item untouched")

    def test_errors_are_asked_again_after_5_30_and_120_seconds_and_five_stop_it(self) -> None:
        waits, heard = Waits(), Heard()
        with StandIn() as site:
            site.fail(5, "503")
            said = pull_datawars2(HistoryStore(self.root), [19721, 19976], say=heard, base=site.url, sleep=waits)
        self.assertEqual(waits.waits[:1], [5.0])
        self.assertEqual([w for w in waits.waits if w >= 5], [5.0, 30.0, 120.0, 120.0])
        self.assertEqual(len(site.asked), 5)
        self.assertEqual(said.stopped, "stopped after 5 errors in a row (the last: HTTP 503); nothing more was "
                                       "asked of DataWars2. Run the same line again later to continue.")
        self.assertIn("DataWars2 pull: the request for 19721, 19976 failed: HTTP 503 (1 error in a row)", heard)
        self.assertFalse(HistoryStore(self.root).done("daily", 19721, "datawars2"))
        self.assertEqual(HistoryStore(self.root).manifest.run("datawars2")["stopped"], said.stopped)

    def test_an_error_that_passes_resets_the_count(self) -> None:
        waits = Waits()
        with StandIn() as site:
            site.fail(2, "html")
            said = pull_datawars2(HistoryStore(self.root), [19721, 19976, 555], per_request=2, say=Heard(),
                                  base=site.url, sleep=waits)
        self.assertEqual((said.errors, said.stopped, said.items_done), (2, "", 3))
        self.assertEqual([w for w in waits.waits if w >= 5], [5.0, 30.0])

    def test_a_timeout_is_an_error(self) -> None:
        waits, heard = Waits(), Heard()
        with StandIn() as site:
            site.hold_seconds = 1.5
            site.fail(1, "timeout")
            said = pull_datawars2(HistoryStore(self.root), [19721], say=heard, base=site.url, sleep=waits,
                                  get=lambda url: fetch(url, timeout=0.5))
        self.assertEqual((said.errors, said.items_done), (1, 1))
        self.assertIn("timed out", " ".join(heard))

    def test_a_404_pair_is_asked_alone_and_an_empty_item_again_at_the_end(self) -> None:
        heard = Heard()
        with StandIn() as site:
            site.fail(2, "404")
            said = pull_datawars2(HistoryStore(self.root), [19721, 19976], say=heard, base=site.url,
                                  sleep=Waits())
        self.assertEqual([p for _, p in site.asked], ["/gw2/v2/history/csv?itemID=19721,19976",
                                                      "/gw2/v2/history/csv?itemID=19721",
                                                      "/gw2/v2/history/csv?itemID=19976",
                                                      "/gw2/v2/history/csv?itemID=19721"])
        self.assertEqual((said.errors, said.items_done, said.requests), (0, 2, 4), "every 404 counted")
        store = HistoryStore(self.root)
        self.assertEqual(store.manifest.source(19721, "daily", "datawars2")["rows"], 4970, "rows the second time")
        self.assertEqual(store.manifest.source(19976, "daily", "datawars2")["rows"], 5001)
        self.assertIn("DataWars2 pull: item 19721 is not on DataWars2 (HTTP 404); written down as no rows", heard)
        self.assertIn("DataWars2 pull: item 19721 answered when asked again: 4,970 rows, 2012-10-12 to 2026-09-29.",
                      heard)

    def test_an_item_with_no_history_is_done_with_no_file(self) -> None:
        with StandIn() as site:
            pull_datawars2(HistoryStore(self.root), [555], say=Heard(), base=site.url)
        store = HistoryStore(self.root)
        self.assertTrue(store.done("daily", 555, "datawars2"))
        self.assertFalse(store.file("daily", 555).exists())

    def test_never_faster_than_one_request_a_second(self) -> None:
        with self.assertRaises(ValueError):
            pull_datawars2(HistoryStore(self.root), [1], seconds_between=0.5, say=Heard(), base="http://127.0.0.1:9")
        with StandIn() as site:
            pull_datawars2(HistoryStore(self.root), [19721, 19976, 555, 556], per_request=1, say=Heard(),
                           base=site.url)
        gaps = [b - a for (a, _), (b, _) in zip(site.asked, site.asked[1:])]
        self.assertEqual(len(gaps), 5, "four items, and the two with no rows asked again")
        self.assertTrue(all(gap >= 0.99 for gap in gaps), gaps)

    def test_the_answer_must_be_the_history_csv(self) -> None:
        self.assertEqual(rows_by_item(b""), {})
        with self.assertRaises(AnswerError):
            rows_by_item(b"<html>maintenance</html>")
        header, _ = saved_rows()
        self.assertEqual(rows_by_item((header + "\n").encode()), {})


class TheEmptyItemsAreAskedOnceMore(unittest.TestCase):
    """History 1b, section 3 (the check of caffc04, Finding 5): a 404 was final."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, LOCAL)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = temp_root() / "history"

    def test_an_item_that_answers_rows_the_second_time_gets_them(self) -> None:
        heard = Heard()
        with StandIn() as site:
            site.not_found(19721, times=1)
            said = pull_datawars2(HistoryStore(self.root), [19721, 19976], per_request=1, say=heard, base=site.url)
        self.assertEqual([p for _, p in site.asked], ["/gw2/v2/history/csv?itemID=19721",
                                                      "/gw2/v2/history/csv?itemID=19976",
                                                      "/gw2/v2/history/csv?itemID=19721"])
        self.assertEqual(heard[-4:], [
            "DataWars2 pull: 2 of 2 items done, " + heard[-4].split("items done, ")[1],
            "DataWars2 pull: 1 item came back with no rows; each is asked once more, alone",
            "DataWars2 pull: item 19721 answered when asked again: 4,970 rows, 2012-10-12 to 2026-09-29.",
            heard[-1]])
        self.assertTrue(heard[-1].startswith("DataWars2 pull: done - 2 items pulled in "))
        self.assertTrue(heard[-1].endswith("; 1 item with no rows asked again, 0 of them still empty"))
        self.assertEqual((said.asked_again, said.still_empty, said.requests), (1, 0, 3))
        store = HistoryStore(self.root)
        entry = store.manifest.source(19721, "daily", "datawars2")
        self.assertEqual((entry["rows"], entry["lines"]), (4970, 4961))
        self.assertNotIn("asked", entry)

    def test_an_item_that_answers_404_twice_stays_empty_and_is_named(self) -> None:
        heard = Heard()
        with StandIn() as site:
            site.not_found(555, times=2)
            said = pull_datawars2(HistoryStore(self.root), [19721, 555], say=heard, base=site.url)
        self.assertEqual([p for _, p in site.asked], ["/gw2/v2/history/csv?itemID=19721,555",
                                                      "/gw2/v2/history/csv?itemID=19721",
                                                      "/gw2/v2/history/csv?itemID=555",
                                                      "/gw2/v2/history/csv?itemID=555"])
        self.assertIn("DataWars2 had nothing for item 555 (asked twice).", heard)
        self.assertTrue(heard[-1].endswith("; 1 item with no rows asked again, 1 of them still empty"))
        self.assertEqual((said.requests, said.still_empty), (4, 1))
        store = HistoryStore(self.root)
        self.assertEqual(store.manifest.source(555, "daily", "datawars2")["asked"], 2)
        run = store.manifest.run("datawars2")
        self.assertEqual((run["requests"], run["asked_again"], run["still_empty"]), (4, 1, 1))
        self.assertEqual(run["wire_bytes"], said.wire_bytes)
        self.assertGreater(said.wire_bytes, 280_000)
        # a third run asks it no more
        with StandIn() as site:
            pull_datawars2(HistoryStore(self.root), [19721, 555], say=Heard(), base=site.url)
        self.assertEqual(site.asked, [])

    def test_the_bytes_of_every_404_are_counted(self) -> None:
        answers: list[int] = []

        def get(url: str):
            answer = fetch(url)
            answers.append(answer.wire)
            return answer

        with StandIn() as site:
            site.not_found(555, times=5)
            said = pull_datawars2(HistoryStore(self.root), [555, 19976], per_request=2, say=Heard(), base=site.url,
                                  get=get)
        self.assertEqual(len(answers), 4)
        self.assertEqual((said.requests, said.wire_bytes), (4, sum(answers)))

    def test_a_run_stopped_before_its_end_asks_nothing_again_and_says_nothing(self) -> None:
        heard: list[str] = []

        def say(text: str) -> None:
            heard.append(text)
            if text.startswith("DataWars2 pull: 2 of 3 items done"):
                raise KeyboardInterrupt

        with StandIn() as site:
            site.not_found(555, times=9)
            with self.assertRaises(KeyboardInterrupt):
                pull_datawars2(HistoryStore(self.root), [555, 19721, 19976], per_request=1, say=say, base=site.url,
                               every=1)
        self.assertEqual([p for _, p in site.asked], ["/gw2/v2/history/csv?itemID=555",
                                                      "/gw2/v2/history/csv?itemID=19721"])
        self.assertFalse([t for t in heard if "asked once more" in t or "asked twice" in t])

    def test_an_empty_item_of_a_stopped_run_is_asked_at_the_end_of_the_next(self) -> None:
        """A declared step past "in this run": an item emptied by a run that was stopped would otherwise
        never have its second ask, since the next run finds it written down and passes it by."""
        with StandIn() as site:
            site.not_found(555, times=1)
            site.fail(0)
            stopped = Heard()

            def say(text: str) -> None:
                stopped.append(text)
                if text.startswith("DataWars2 pull: 1 of 2 items done"):
                    raise KeyboardInterrupt

            with self.assertRaises(KeyboardInterrupt):
                pull_datawars2(HistoryStore(self.root), [555, 19721], per_request=1, say=say, base=site.url, every=1)
            heard = Heard()
            pull_datawars2(HistoryStore(self.root), [555, 19721], per_request=1, say=heard, base=site.url)
        self.assertEqual([p for _, p in site.asked], ["/gw2/v2/history/csv?itemID=555",
                                                      "/gw2/v2/history/csv?itemID=19721",
                                                      "/gw2/v2/history/csv?itemID=555"])
        self.assertIn("DataWars2 had nothing for item 555 (asked twice).", heard)

    def test_a_run_stopped_by_errors_asks_nothing_again(self) -> None:
        with StandIn() as site:
            site.not_found(555, times=1)
            said = pull_datawars2(HistoryStore(self.root), [555, 19721], per_request=1, say=Heard(), base=site.url,
                                  sleep=Waits())
            self.assertEqual(said.asked_again, 1)
        with StandIn() as site:
            site.fail(5, "503")
            said = pull_datawars2(HistoryStore(self.root), [556], per_request=1, say=Heard(), base=site.url,
                                  sleep=Waits())
        self.assertTrue(said.stopped)
        self.assertEqual((said.asked_again, len(site.asked)), (0, 5))


class TheItemList(unittest.TestCase):
    def test_the_list_is_the_newest_prices_snapshot(self) -> None:
        from compass.archive import SnapshotWriter

        prices = temp_root() / "archive" / "market" / "prices"
        for when, ids in (("2026-09-28T10:00:00", [24, 68]), ("2026-09-29T10:00:00", [24, 68, 19721])):
            writer = SnapshotWriter.start(prices.parent, "prices", "abcdef12",
                                          _dt.datetime.fromisoformat(when).replace(tzinfo=_dt.timezone.utc))
            writer.write_header({"kind": "prices"})
            writer.write_rows({"id": i, "buys": {}, "sells": {}} for i in ids)
            writer.finish({"records": len(ids)})
        items, name = item_list(prices)
        self.assertEqual(items, [24, 68, 19721])
        self.assertEqual(name, "2026-09-29/100000-abcdef12.jsonl.gz")


class TheCommand(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, LOCAL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_command_pulls_logs_and_shows_the_progress_in_status(self) -> None:
        from compass.archive import SnapshotWriter
        from compass.cli import main

        base = temp_root()
        root, nas = base / "history", base / "nas"
        prices = base / "archive" / "market" / "prices"
        writer = SnapshotWriter.start(prices.parent, "prices", "abcdef12",
                                      _dt.datetime(2026, 9, 29, 10, tzinfo=_dt.timezone.utc))
        writer.write_header({"kind": "prices"})
        writer.write_rows({"id": i} for i in (19721, 19976, 555))
        writer.finish({"records": 3})
        out = io.StringIO()
        with StandIn() as site, contextlib.redirect_stdout(out):
            code = main(["history", "pull-datawars2", "--into", str(root), "--nas", str(nas), "--all",
                         "--prices", str(prices), "--site", site.url])
        said = out.getvalue()
        self.assertEqual(code, 0, said)
        self.assertIn("the item list: 2026-09-29/100000-abcdef12.jsonl.gz", said)
        self.assertIn("DataWars2 pull: done - 3 items pulled", said)
        self.assertIn(f"The NAS copy at {nas}: it holds every file of the store", said)
        self.assertEqual(json.loads((root / "items.json").read_text(encoding="utf-8"))["items"], [555, 19721, 19976])
        self.assertIn("DataWars2 pull: 3 items on the list", (root / "logs" / "pull-datawars2.log").read_text(
            encoding="utf-8"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["history", "status", "--into", str(root)])
        page = out.getvalue()
        self.assertIn("daily from DataWars2: 3 of 3 items read, 0 not", page)
        self.assertIn("The DataWars2 pull: 3 of 3 items done; nothing left", page)
        self.assertIn("(+1 item the source had nothing for)", page)

    def test_faster_than_a_second_is_refused(self) -> None:
        from compass.cli import main

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["history", "pull-datawars2", "--into", str(temp_root() / "h"), "--items", "19721",
                         "--seconds-between", "0.5"])
        self.assertEqual(code, 2)
        self.assertIn("never asks faster than one request a second", out.getvalue())


#: The check's driver (prompts/history-1c-runs/check/x2-a-stop-after-the-rename.txt), kept in the test: the pull run
#: in a process of its own and killed the way a power cut or a kill stops it - no finally, nothing saved - right after
#: daily/19721 took its name and before its journal line.  The code under test is not touched.
KILLED_AFTER_THE_RENAME = """
import os, sys
sys.path.insert(0, {code!r})
from compass.history import store as store_module
real = store_module.write_lines
def write_lines(path, lines):
    said = real(path, lines)
    if path.name == "19721.jsonl.gz":
        os._exit(9)
    return said
store_module.write_lines = write_lines
from compass.cli import main
sys.exit(main(sys.argv[1:]))
"""


class AStopAfterTheRename(unittest.TestCase):
    """History 1d, section 1 (the check of 36f4a6e, Finding 1): the pull stopped right after a two-source file took
    its name and before its journal line; the same line again said "done", left the entry with the old file's size
    and sha256 and the NAS without DataWars2's years, while status said the NAS held every file."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, LOCAL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *line: str) -> tuple[int, str]:
        from compass.cli import main

        out = io.StringIO()
        with mock.patch("compass.history.gw2ei.running_programs", lambda: []), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = main(list(line))
        return code, out.getvalue()

    def test_the_same_line_again_heals_the_entry_and_the_nas_copy(self) -> None:
        import subprocess
        import sys

        from compass.history import store as store_module
        from compass.history.store import sha256_of
        from tests.history_fixture import make_market_db

        for how in ("ctrl-c", "kill"):
            with self.subTest(how=how):
                base = temp_root()
                (base / "GW2EI").mkdir()
                db = make_market_db(base / "GW2EI" / "market.db", items=(19721,))
                root, nas = base / "history", base / "nas"
                code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas",
                                          str(nas), "--kinds", "daily")
                self.assertEqual(code, 0, said)
                old = HistoryStore(root).manifest.entry(19721, "daily")
                target, there = root / "daily" / "19721.jsonl.gz", nas / "daily" / "19721.jsonl.gz"
                with StandIn() as site:
                    pull = ["history", "pull-datawars2", "--into", str(root), "--nas", str(nas), "--items", "19721",
                            "--site", site.url]
                    if how == "ctrl-c":
                        real = store_module.write_lines

                        def stopped(path: Path, lines) -> tuple[str, int]:
                            said = real(path, lines)
                            if path.name == "19721.jsonl.gz":
                                raise KeyboardInterrupt           # the key, right after the rename
                            return said

                        with mock.patch.object(store_module, "write_lines", stopped):
                            code, said = self.run_cli(*pull)
                        self.assertIn("Stopped. Every item pulled so far is kept", said)
                    else:
                        driver = base / "killed_after_the_rename.py"
                        driver.write_text(KILLED_AFTER_THE_RENAME.format(code=str(Path(__file__).resolve().parents[1])),
                                          encoding="utf-8")
                        done = subprocess.run([sys.executable, str(driver), *pull], capture_output=True, text=True,
                                              encoding="utf-8", errors="replace")
                        self.assertEqual(done.returncode, 9, done.stdout + done.stderr)
                    stopped_entry = HistoryStore(root).manifest.entry(19721, "daily")
                    self.assertEqual((stopped_entry["sha256"], stopped_entry["bytes"]), (old["sha256"], old["bytes"]),
                                     "the entry still the old file's")
                    self.assertNotEqual(sha256_of(target), old["sha256"], "the two-source file took its name")
                    code, said = self.run_cli(*pull)                   # the same line again
                self.assertEqual(code, 0, said)
                self.assertIn("DataWars2 pull: done - 1 item pulled", said)
                self.assertNotIn("did not match on the NAS", said)
                store = HistoryStore(root, nas=nas)
                entry = store.manifest.entry(19721, "daily")
                self.assertEqual((entry["sha256"], entry["bytes"]), (sha256_of(target), target.stat().st_size),
                                 "the entry is the file's own")
                self.assertEqual(sorted(entry["sources"]), ["datawars2", "gw2ei"])
                self.assertEqual(there.read_bytes(), target.read_bytes(), "the NAS copy is the store's file")
                on_the_nas = store.nas.manifest.entry(19721, "daily")
                self.assertEqual((on_the_nas["sha256"], on_the_nas["lines"]), (entry["sha256"], entry["lines"]))
                self.assertEqual(sorted(on_the_nas["sources"]), ["datawars2", "gw2ei"])
                self.assertEqual(store.waiting_for_the_nas(), 0)
                code, page = self.run_cli("history", "status", "--into", str(root), "--nas", str(nas))
                self.assertIn(f"  The NAS copy at {nas}: it holds every file of the store", page.splitlines(),
                              "and it is true: the bytes are the same")
                code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas",
                                          str(nas), "--kinds", "daily")
                self.assertIn("GW2EI import, daily: done in 0 s - 0 items written, 1 already there", said)
                self.assertEqual(HistoryStore(root).manifest.entry(19721, "daily"), entry, "nothing changes")


if __name__ == "__main__":
    unittest.main()
