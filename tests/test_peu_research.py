"""Peu Research Center: the lane that fetches it, and the dataset it becomes.

The site has no published API; it has one it uses for itself, and every URL
here was taken from its own page requests.  These tests hold the two things
that matter about borrowing somebody's private API: that we ask exactly what
was discovered and nothing invented, and that we ask politely.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass.sources.peu import (CURRENCIES, EXCHANGEABLES, GLYPHS, PROVENANCE, PeuLane,
                                 PeuResearchSource, load_peu, pages)

from tests.compass_support import make_settings, temp_root


class Answer:
    def __init__(self, body: Any, status: int = 200) -> None:
        self.body = json.dumps(body).encode("utf-8")
        self.headers: dict[str, str] = {}
        self.status = status


class WhatItAsksFor(unittest.TestCase):
    def test_every_url_is_one_the_site_asks_itself(self) -> None:
        # Discovered by watching the site's own page requests on 2026-09-13, one
        # page at a time.  Nothing here was derived from a page address: the
        # page is /exchangeables/writ-of-dragons-end and the request is
        # "Writ of Dragon's End".
        urls = {p.url for p in pages()}
        self.assertIn("https://peuresearchcenter.com/api/benchmarks/nodes/[]/sell_price/0.85", urls)
        self.assertIn("https://peuresearchcenter.com/api/benchmarks/heros-choice-chests/[]/sell_price/0.85", urls)
        self.assertIn("https://peuresearchcenter.com/api/tools/salvageables/sell_price/0.85", urls)
        self.assertIn("https://peuresearchcenter.com/api/exchangeables/Writ%20of%20Dragon%27s%20End/[]/sell_price/0.85",
                      urls)
        self.assertTrue(any("benchmarks/node-farms/" in u and "Scavenger" in u for u in urls))

    def test_the_glyph_set_is_the_sites_own(self) -> None:
        farm = next(p for p in pages() if p.section == "node-farms")
        for glyph in GLYPHS:
            self.assertIn(glyph, farm.url)
        self.assertEqual(10, len(GLYPHS))

    def test_the_six_sections_and_nothing_else(self) -> None:
        self.assertEqual({"node-farms", "nodes", "heros-choice-chests", "salvageables",
                          "currencies-to-gold", "exchangeables"}, {p.section for p in pages()})
        self.assertEqual(33, len(pages()))
        self.assertEqual(len(CURRENCIES) + 2, sum(1 for p in pages() if p.section == "currencies-to-gold"))
        self.assertEqual(len(EXCHANGEABLES), sum(1 for p in pages() if p.section == "exchangeables"))

    def test_no_two_pages_write_to_the_same_file(self) -> None:
        names = [f"{p.section}/{p.filename}" for p in pages()]
        self.assertEqual(len(names), len(set(names)))


class TheLaneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.asked: list[str] = []
        self.http = mock.Mock()
        self.http.get.side_effect = lambda url: self._answer(url)
        self.logger = mock.Mock()
        self.lane = PeuLane(self.settings, http=self.http, logger=self.logger)

    def logged(self) -> list[str]:
        """Every line the lane wrote, rendered as the log file would hold it."""
        said = []
        for call in self.logger.info.call_args_list + self.logger.warning.call_args_list:
            shape, *rest = call.args
            said.append(shape % tuple(rest) if rest else shape)
        return said

    def _answer(self, url: str) -> Answer:
        self.asked.append(url)
        return Answer({"benchmarks": [{"name": "Rich Orichalcum Vein", "value": 2341.0}]})

    def test_it_asks_once_every_two_seconds(self) -> None:
        # The site is one person's.  Thirty-three requests at this pace is about
        # a minute of their time, once a week.
        self.assertEqual(2.0, PeuLane.SECONDS_BETWEEN)
        self.assertEqual(7.0, PeuLane.EVERY_DAYS)

    def test_a_page_is_kept_with_its_provenance(self) -> None:
        page = next(p for p in pages() if p.section == "nodes")
        self.assertTrue(self.lane.fetch_one(page))
        held = json.loads(self.lane.path_of(page).read_text(encoding="utf-8"))
        self.assertEqual(PROVENANCE, held["source"])
        self.assertEqual(page.url, held["url"])
        self.assertIn("fetched_at", held)

    def test_a_page_read_this_week_is_not_asked_for_again(self) -> None:
        page = next(p for p in pages() if p.section == "nodes")
        self.lane.fetch_one(page)
        self.assertNotIn(page, self.lane.due())
        # And a week later it is.
        later = _dt.datetime.now(tz=_dt.timezone.utc) + _dt.timedelta(days=8)
        self.assertIn(page.url, [p.url for p in self.lane.due(later)])

    def test_the_cache_is_the_resume_point(self) -> None:
        # A run that stops half way costs nothing but the pages it had not
        # reached: there is no separate progress file to lose.
        first = pages()[0]
        self.lane.fetch_one(first)
        again = PeuLane(self.settings, http=self.http)
        self.assertEqual(len(pages()) - 1, len(again.due()))

    def test_every_request_is_written_down(self) -> None:
        # Thirty-three requests to somebody else's site left no record at all on
        # 2026-09-13, and a pace nobody can read off a log is a pace nobody can
        # hold us to.  Url, status, bytes, seconds, and which page it was for.
        page = next(p for p in pages() if p.section == "nodes")
        self.assertTrue(self.lane.fetch_one(page))
        lines = [line for line in self.logged() if line.startswith("peu ")]
        self.assertEqual(1, len(lines), self.logged())
        for wanted in (f"page={page.section}/{page.key}", f"url={page.url}",
                       "status=200", "bytes=", "seconds="):
            self.assertIn(wanted, lines[0])

    def test_a_request_the_site_refused_is_written_down_too(self) -> None:
        self.http.get.side_effect = RuntimeError("429 Too Many Requests")
        self.assertFalse(self.lane.fetch_one(pages()[0]))
        line = next(line for line in self.logged() if line.startswith("peu "))
        self.assertIn("status=error", line)
        self.assertIn("429", line)
        self.assertIn("seconds=", line)

    def test_one_line_per_request_and_no_page_written_twice(self) -> None:
        for page in pages()[:3]:
            self.lane.fetch_one(page)
        self.assertEqual(3, len([line for line in self.logged() if line.startswith("peu ")]))

    def test_the_downloader_does_not_write_the_same_request_again(self) -> None:
        # The lane writes the request line itself; the downloader's own identical
        # line is turned down to warnings so the log holds it once.
        import logging

        lane = PeuLane(self.settings)
        self.assertEqual(logging.WARNING, lane.http.log.level)
        self.assertTrue(lane.http.log.name.endswith("gw2app.peu.http"))

    def test_it_stands_off_when_the_site_says_too_many(self) -> None:
        self.http.get.side_effect = RuntimeError("429 Too Many Requests")
        self.assertFalse(self.lane.fetch_one(pages()[0]))
        self.assertGreater(self.lane.backoff_until, 0)
        self.assertEqual(1, self.lane.errors)

    def test_an_answer_that_is_not_json_is_not_kept(self) -> None:
        bad = mock.Mock()
        bad.body = b"<html>the site is down</html>"
        self.http.get.side_effect = lambda url: bad
        page = pages()[0]
        self.assertFalse(self.lane.fetch_one(page))
        self.assertFalse(self.lane.path_of(page).is_file())

    def test_one_pass_fetches_everything_due_and_says_where_it_got_to(self) -> None:
        stop = threading.Event()
        with mock.patch.object(threading.Event, "wait", return_value=False):
            self.lane._one_pass(stop)
        self.assertEqual(len(pages()), len(self.asked))
        status = self.lane.status()
        self.assertEqual({"working": False, "pages": 33, "done": 33},
                         {k: status[k] for k in ("working", "pages", "done")})
        self.assertEqual(2.0, status["seconds_between"])


class TheDatasetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.source = PeuResearchSource()
        self.staging = self.root / "staging"
        http = mock.Mock()
        http.get.side_effect = lambda url: Answer(
            {"benchmarks": [{"name": "Rich Orichalcum Vein", "value": 2341.0},
                            {"name": "Orichalcum Ore", "value": 683.0}]})
        lane = PeuLane(self.settings, http=http)
        for page in pages():
            lane.fetch_one(page)

    def test_it_assembles_what_the_lane_cached_and_asks_the_site_for_nothing(self) -> None:
        fetched = self.source.fetch(self.staging, self.settings)
        with fetched.path.open(encoding="utf-8") as handle:
            header = json.loads(handle.readline())["_compass"]
        self.assertEqual(PROVENANCE, header["provenance"])
        self.assertEqual(33, header["requested"])
        self.assertEqual(33, header["returned"])
        self.assertEqual([], header["missing_ids"])
        # Every URL asked, written down, so what was asked is never a matter of memory.
        self.assertEqual(sorted(p.url for p in pages()), sorted(header["urls"]))

    def test_every_row_carries_where_it_came_from(self) -> None:
        fetched = self.source.fetch(self.staging, self.settings)
        rows = [json.loads(l) for l in fetched.path.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(PROVENANCE, row["provenance"])
            self.assertIn("pulled_at", row)

    def test_a_page_the_lane_never_got_is_named_not_passed_over(self) -> None:
        page = next(p for p in pages() if p.section == "salvageables")
        (Path(self.settings.reference.directory) / "peu-research" / page.section / page.filename).unlink()
        fetched = self.source.fetch(self.staging, self.settings)
        with fetched.path.open(encoding="utf-8") as handle:
            header = json.loads(handle.readline())["_compass"]
        self.assertEqual(32, header["returned"])
        self.assertEqual(["salvageables/all"], header["missing_ids"])

    def test_a_page_that_answered_with_nothing_is_refused(self) -> None:
        # A name the site does not know answers with nothing - which is what a
        # guessed name looks like, and is never adopted quietly.
        page = pages()[0]
        path = Path(self.settings.reference.directory) / "peu-research" / page.section / page.filename
        held = json.loads(path.read_text(encoding="utf-8"))
        held["data"] = []
        path.write_text(json.dumps(held), encoding="utf-8")
        fetched = self.source.fetch(self.staging, self.settings)
        result = self.source.validate(fetched.path)
        self.assertTrue(result.problems)
        self.assertIn("came back with no measurements", result.problems[0])

    def test_the_dataset_reads_back_by_section(self) -> None:
        fetched = self.source.fetch(self.staging, self.settings)
        live = Path(self.settings.reference.directory) / "peu-research" / "peu-research.jsonl"
        live.parent.mkdir(parents=True, exist_ok=True)
        live.write_bytes(fetched.path.read_bytes())
        sections = load_peu(self.settings.reference.directory)
        self.assertEqual({"node-farms", "nodes", "heros-choice-chests", "salvageables",
                          "currencies-to-gold", "exchangeables"}, set(sections))
        self.assertEqual(17, len(sections["currencies-to-gold"]))

    def test_it_refuses_to_make_a_dataset_out_of_nothing(self) -> None:
        import shutil
        shutil.rmtree(Path(self.settings.reference.directory) / "peu-research")
        from compass.pipeline import RefreshError
        with self.assertRaises(RefreshError):
            self.source.fetch(self.staging, self.settings)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
