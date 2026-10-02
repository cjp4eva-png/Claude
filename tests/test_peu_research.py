"""Peu Research Center: the reader that asks it at a game update, and the dataset it becomes.

The site has no published API; it has one it uses for itself, and every URL
here was taken from its own page requests.  These tests hold the two things
that matter about borrowing somebody's private API: that we ask exactly what
was discovered and nothing invented, and that we ask politely.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass import sources
from compass.http import HttpClient, HttpError
from compass.pipeline import ReferenceStore, RefreshError, write_last_build
from compass.sources import peu
from compass.sources.peu import (CURRENCIES, EXCHANGEABLES, GLYPHS, PROVENANCE, PeuReader,
                                 PeuResearchSource, load_peu, pages)

from gw2api.errors import TransportError

from tests.compass_support import FakeClock, make_settings, temp_root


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


def the_site(asked: list[str], *, value: float = 2341.0):  # noqa: ANN201
    """A stand-in for the site: every page answers the same two measurements."""
    http = mock.Mock()

    def answer(url: str) -> Answer:
        asked.append(url)
        return Answer({"benchmarks": [{"name": "Rich Orichalcum Vein", "value": value},
                                      {"name": "Orichalcum Ore", "value": 683.0}]})

    http.get.side_effect = answer
    return http


class TheReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.asked: list[str] = []
        self.http = the_site(self.asked)
        self.logger = mock.Mock()
        self.reader = PeuReader(self.settings, http=self.http, logger=self.logger)

    def logged(self) -> list[str]:
        """Every line the reader wrote, rendered as the log file would hold it."""
        said = []
        for call in self.logger.info.call_args_list + self.logger.warning.call_args_list:
            shape, *rest = call.args
            said.append(shape % tuple(rest) if rest else shape)
        return said

    def test_it_asks_once_every_two_seconds_and_never_on_a_clock(self) -> None:
        """Block 41, section 6 (his 163): once, and again at every game update - the weekly lane went."""
        self.assertEqual(2.0, PeuReader.SECONDS_BETWEEN)
        self.assertEqual((0, True), (PeuResearchSource.default_cadence_days, PeuResearchSource.refresh_on_game_build))
        self.assertFalse(hasattr(peu, "PeuLane"), "the puller's weekly lane went")
        self.assertFalse(hasattr(PeuReader, "EVERY_DAYS"))

    def test_a_page_is_kept_with_its_provenance_and_the_build_it_was_read_under(self) -> None:
        page = next(p for p in pages() if p.section == "nodes")
        self.assertTrue(self.reader.fetch_one(page, 207970))
        held = json.loads(self.reader.path_of(page).read_text(encoding="utf-8"))
        self.assertEqual((PROVENANCE, page.url, 207970), (held["source"], held["url"], held["read_under_build"]))
        self.assertIn("fetched_at", held)

    def test_a_whole_read_asks_every_page_once(self) -> None:
        self.assertEqual([], self.reader.read_all(207970))
        self.assertEqual([p.url for p in pages()], self.asked)

    def test_every_request_is_written_down(self) -> None:
        # Thirty-three requests to somebody else's site left no record at all on
        # 2026-09-13, and a pace nobody can read off a log is a pace nobody can
        # hold us to.  Url, status, bytes, seconds, and which page it was for.
        page = next(p for p in pages() if p.section == "nodes")
        self.assertTrue(self.reader.fetch_one(page, 207970))
        lines = [line for line in self.logged() if line.startswith("peu page")]
        self.assertEqual(1, len(lines), self.logged())
        for wanted in (f"page={page.section}/{page.key}", f"url={page.url}", "status=200", "bytes=", "seconds="):
            self.assertIn(wanted, lines[0])

    def test_a_request_the_site_refused_is_written_down_too(self) -> None:
        self.http.get.side_effect = RuntimeError("429 Too Many Requests")
        self.assertFalse(self.reader.fetch_one(pages()[0], 207970))
        line = next(line for line in self.logged() if line.startswith("peu page"))
        self.assertIn("status=error", line)
        self.assertIn("429", line)
        self.assertIn("seconds=", line)

    def test_the_downloader_does_not_write_the_same_request_again(self) -> None:
        # The reader writes the request line itself; the downloader's own identical
        # line is turned down to warnings so the log holds it once.
        reader = PeuReader(self.settings)
        self.assertEqual(logging.WARNING, reader.http.log.level)
        self.assertTrue(reader.http.log.name.endswith("gw2app.peu.http"))

    def test_it_stands_off_for_the_rest_of_the_pass_when_the_site_says_too_many(self) -> None:
        def refuse(url: str) -> Answer:
            self.asked.append(url)
            raise RuntimeError("429 Too Many Requests")

        self.http.get.side_effect = refuse
        missed = self.reader.read_all(207970)
        self.assertEqual(1, len(self.asked), "not one more request after the 429")
        self.assertEqual(33, len(missed))
        self.assertIn("429", self.reader.stood_off)
        self.assertTrue(any(line.startswith("peu standing off") for line in self.logged()), self.logged())

    def test_an_answer_that_is_not_json_is_not_kept(self) -> None:
        bad = mock.Mock()
        bad.body = b"<html>the site is down</html>"
        self.http.get.side_effect = lambda url: bad
        page = pages()[0]
        self.assertFalse(self.reader.fetch_one(page, 207970))
        self.assertFalse(self.reader.path_of(page).is_file())

    # -- block 42, section 1(b) (question 226): a site that does not answer costs a pass three pages, not 33 -------

    def test_a_pass_gives_up_after_three_pages_in_a_row_that_do_not_answer(self) -> None:
        def silent(url: str) -> Answer:
            self.asked.append(url)
            raise HttpError(f"could not download {url}: gave up after 5 attempts: timed out", url=url, status=None,
                            attempts=5)

        self.http.get.side_effect = silent
        missed = self.reader.read_all(207970)
        self.assertEqual(3, peu.SILENT_PAGES_GIVE_UP)
        self.assertEqual([p.url for p in pages()[:3]], self.asked, "the fourth page is never asked")
        self.assertEqual(33, len(missed))
        self.assertEqual("gave up after three in a row; tried again at the next pass", self.reader.gave_up)
        self.assertEqual(peu.GAVE_UP, self.reader.gave_up)
        self.assertEqual((3, 0), (self.reader.tried, self.reader.answered), "the pages TRIED are counted")
        self.assertEqual("Peu Research Center: 3 of 33 pages tried, none answered; gave up after three in a row; tried "
                         "again at the next pass - not read: " + ", ".join(f"{p.section}/{p.key}" for p in pages()[:3]),
                         peu.tried_words(self.reader))
        self.assertTrue(any(line.startswith("peu giving up") for line in self.logged()), self.logged())

    def test_a_page_that_answers_starts_the_count_again(self) -> None:
        def every_third_answers(url: str) -> Answer:
            self.asked.append(url)
            if len(self.asked) % 3:
                raise HttpError(f"could not download {url}: connection refused", url=url, status=None)
            return Answer({"benchmarks": [{"name": "Rich Orichalcum Vein", "value": 2341.0}]})

        self.http.get.side_effect = every_third_answers
        missed = self.reader.read_all(207970)
        self.assertEqual(33, len(self.asked), "two silent pages, then one that answers: never three in a row")
        self.assertEqual(22, len(missed))
        self.assertEqual("", self.reader.gave_up)

    def test_a_site_that_answers_with_a_refusal_is_not_silence(self) -> None:
        def not_found(url: str) -> Answer:
            self.asked.append(url)
            raise HttpError(f"could not download {url}: not found", url=url, status=404)

        self.http.get.side_effect = not_found
        self.assertEqual(33, len(self.reader.read_all(207970)))
        self.assertEqual(33, len(self.asked), "a 404 is an answer: every page is asked")
        self.assertEqual("", self.reader.gave_up)

    def test_through_the_real_downloader_a_refused_site_costs_fifteen_tries(self) -> None:
        """Five tries a page (settings.client.retry), three pages: 15 - where block 41's sealed pass made 165."""
        tried: list[str] = []

        class Refused:
            def request(self, method, url, *, headers=None, timeout=None):  # noqa: ANN001, ANN201
                tried.append(url)
                raise TransportError("No connection could be made because the target machine actively refused it",
                                     url=url)

        http = HttpClient.from_settings(self.settings, throttle_seconds=PeuReader.SECONDS_BETWEEN,
                                        transport=Refused(), clock=FakeClock())
        reader = PeuReader(self.settings, http=http, logger=self.logger)
        missed = reader.read_all(207970)
        self.assertEqual(5, self.settings.client.retry.max_attempts)
        self.assertEqual(15, len(tried), "three pages of five tries each")
        self.assertEqual({p.url for p in pages()[:3]}, set(tried))
        self.assertEqual((33, peu.GAVE_UP), (len(missed), reader.gave_up))

    def test_the_failure_the_refresh_job_writes_down_says_it_gave_up(self) -> None:
        root = temp_root()
        settings = make_settings(root)
        write_last_build(settings, 207970, "2026-10-01T00:00:00+00:00")
        source = PeuResearchSource(http=mock.Mock())
        source.http.get.side_effect = lambda url: (_ for _ in ()).throw(
            HttpError(f"could not download {url}: timed out", url=url, status=None))
        with self.assertRaises(RefreshError) as said:
            source.fetch(root / "staging", settings)
        # Block 43, section 1(g) (his 247): the pages TRIED, not "33 pages of 33 could not be read" when 3 were tried.
        self.assertIn("Peu Research Center: 3 of 33 pages tried, none answered; gave up after three in a row; tried "
                      "again at the next pass - not read: ", str(said.exception))
        self.assertNotIn("33 pages of 33", str(said.exception))
        self.assertEqual(3, source.http.get.call_count)

    def test_some_pages_read_before_the_silence_are_counted_as_answered(self) -> None:
        def read_ten_then_silent(url: str) -> Answer:
            self.asked.append(url)
            if len(self.asked) > 10:
                raise HttpError(f"could not download {url}: timed out", url=url, status=None)
            return Answer({"benchmarks": [{"name": "Rich Orichalcum Vein", "value": 2341.0}]})

        self.http.get.side_effect = read_ten_then_silent
        self.reader.read_all(207970)
        self.assertEqual((13, 10), (self.reader.tried, self.reader.answered))
        self.assertTrue(peu.tried_words(self.reader).startswith(
            "Peu Research Center: 13 of 33 pages tried, 10 answered; gave up after three in a row"),
            peu.tried_words(self.reader))


class TheDatasetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        write_last_build(self.settings, 207970, "2026-10-01T00:00:00+00:00")
        self.asked: list[str] = []
        self.source = PeuResearchSource(http=the_site(self.asked))
        self.staging = self.root / "staging"

    def header(self, path: Path) -> dict:
        with path.open(encoding="utf-8") as handle:
            return json.loads(handle.readline())["_compass"]

    def test_it_reads_the_33_pages_under_the_build_and_assembles_them(self) -> None:
        fetched = self.source.fetch(self.staging, self.settings)
        self.assertEqual(33, len(self.asked))
        header = self.header(fetched.path)
        self.assertEqual(PROVENANCE, header["provenance"])
        self.assertEqual((33, 33, []), (header["requested"], header["returned"], header["missing_ids"]))
        # Every URL asked, written down, so what was asked is never a matter of memory.
        self.assertEqual(sorted(p.url for p in pages()), sorted(header["urls"]))
        page = json.loads((Path(self.settings.reference.directory) / "peu-research" / "nodes" / "all.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(207970, page["read_under_build"], "each page file records the build it was read under")

    def test_the_same_figures_make_the_same_bytes(self) -> None:
        """An unchanged read is "unchanged" to the refresh job: never adopted or published as new."""
        first = self.source.fetch(self.staging, self.settings).path.read_bytes()
        again = self.source.fetch(self.root / "staging-again", self.settings).path.read_bytes()
        self.assertEqual(66, len(self.asked), "the pages were read twice")
        self.assertEqual(hashlib.sha256(first).hexdigest(), hashlib.sha256(again).hexdigest())
        for word in (b"request_id", b"fetched_at", b"read_under_build"):
            self.assertNotIn(word, first)

    def test_every_row_carries_where_it_came_from(self) -> None:
        fetched = self.source.fetch(self.staging, self.settings)
        rows = [json.loads(l) for l in fetched.path.read_text(encoding="utf-8").splitlines()[1:]]
        self.assertEqual(33, len(rows))
        for row in rows:
            self.assertEqual((PROVENANCE, "peu_research"), (row["provenance"], row["source"]))

    def test_a_page_that_could_not_be_read_makes_the_pass_a_failure(self) -> None:
        def one_refused(url: str) -> Answer:
            self.asked.append(url)
            if "salvageables" in url:
                raise RuntimeError("timed out")
            return Answer({"benchmarks": [{"name": "Rich Orichalcum Vein", "value": 2341.0}]})

        self.source.http.get.side_effect = one_refused
        with self.assertRaises(RefreshError) as said:
            self.source.fetch(self.staging, self.settings)
        self.assertIn("Peu Research Center: 33 of 33 pages tried, 32 answered; ", str(said.exception))
        self.assertTrue(str(said.exception).endswith(" - not read: salvageables/all"), str(said.exception))
        self.assertEqual(33, len(self.asked), "every other page was still asked once")

    def test_a_page_file_that_is_missing_is_named_not_passed_over(self) -> None:
        self.source.fetch(self.staging, self.settings)
        page = next(p for p in pages() if p.section == "salvageables")
        (Path(self.settings.reference.directory) / "peu-research" / page.section / page.filename).unlink()
        header = self.header(self.source.assemble(self.root / "staging-2", self.settings).path)
        self.assertEqual((32, ["salvageables/all"]), (header["returned"], header["missing_ids"]))

    def test_a_page_that_answered_with_nothing_is_refused(self) -> None:
        # A name the site does not know answers with nothing - which is what a
        # guessed name looks like, and is never adopted quietly.
        self.source.fetch(self.staging, self.settings)
        page = pages()[0]
        path = Path(self.settings.reference.directory) / "peu-research" / page.section / page.filename
        held = json.loads(path.read_text(encoding="utf-8"))
        held["data"] = []
        path.write_text(json.dumps(held), encoding="utf-8")
        result = self.source.validate(self.source.assemble(self.root / "staging-2", self.settings).path)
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
        with self.assertRaises(RefreshError):
            self.source.assemble(self.staging, self.settings)


class TheGameUpdateTests(unittest.TestCase):
    """The two weekly tests, as game-update tests (block 41, section 6): due at a new build, never on a clock - and
    daily for the week after an update, the rule of every source an update touches."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.clock = FakeClock(_dt.datetime(2026, 10, 1, 0, 0, tzinfo=_dt.timezone.utc))
        self.asked: list[str] = []
        self.source = PeuResearchSource(http=the_site(self.asked))

    def store(self) -> ReferenceStore:
        return ReferenceStore(self.settings, [self.source], clock=self.clock, logger=logging.getLogger("t"))

    def read_under(self, build: int) -> ReferenceStore:
        store = self.store()
        store.note_game_build(build)
        outcome = store.refresh("peu-research")
        self.assertIn(outcome.action, ("adopted", "unchanged"), outcome)
        return store

    def due(self, build: int) -> tuple[bool, str]:
        store = self.store()
        store.note_game_build(build)
        return store.is_due("peu-research")

    def test_read_under_this_build_it_is_not_due_however_old(self) -> None:
        self.read_under(207970)
        self.clock.advance(days=30)
        self.assertEqual((False, "refreshes only with --force"), self.due(207970))

    def test_a_new_game_build_makes_it_due(self) -> None:
        self.read_under(207890)
        self.clock.advance(days=3)
        self.assertEqual((True, "game build changed 207890 -> 207970"), self.due(207970))

    def test_and_daily_for_the_week_after_the_update(self) -> None:
        self.read_under(207890)
        self.clock.advance(days=1)
        self.read_under(207970)                                # the update, read at once
        self.assertEqual(66, len(self.asked))
        self.clock.advance(seconds=6 * 3600)
        self.assertFalse(self.due(207970)[0], "not twice in a day")
        self.clock.advance(seconds=19 * 3600)
        self.assertEqual((True, "refreshed daily for the week after the update (7 days)"), self.due(207970))
        self.clock.advance(days=8)
        self.assertEqual((False, "refreshes only with --force"), self.due(207970))

    def test_an_unchanged_read_is_not_adopted_again(self) -> None:
        self.read_under(207890)
        self.clock.advance(days=1)
        store = self.store()
        store.note_game_build(207970)
        self.assertEqual("unchanged", store.refresh("peu-research").action, "the same figures: the same bytes")
        self.assertEqual(207970, store.manifest.get("peu-research").game_build, "stamped with the build it read under")

    def test_the_refresh_job_reads_it_among_its_web_sources(self) -> None:
        self.assertIn("peu-research", sources.web_source_names())


class TheHealthWordsTests(unittest.TestCase):
    """The Peu words left the puller's row with its lane, and the refresh job's row names the source (section 6)."""

    def test_the_refresh_job_s_row_names_it_read_with_the_reference_data(self) -> None:
        from compass import health

        settings = make_settings(temp_root())
        manifest = Path(settings.reference.directory) / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        self.assertEqual("Peu Research Center: read with the reference data at a game update; not read yet",
                         health._peu_words(settings))
        manifest.write_text(json.dumps({"sources": {"peu-research": {
            "game_build": 207318, "adopted_at": "2026-09-27T06:46:06+00:00",
            "last_verified": "2026-09-27T12:00:00+00:00"}}}), encoding="utf-8")
        self.assertEqual("Peu Research Center: read with the reference data at a game update; last read 27 September, "
                         "build 207318", health._peu_words(settings))

    def test_the_puller_s_row_says_nothing_of_it_any_more(self) -> None:
        from compass import health
        from compass.processes import Running

        now = _dt.datetime(2026, 10, 2, 6, 3, tzinfo=_dt.timezone.utc)
        said = {"written_at": now.isoformat(), "requests": 10, "queued": 0, "cached": {"items": 74311},
                "missing": {}, "peu": {"working": False, "pages": 33, "done": 33,
                                       "checked_at": "2026-09-27T05:54:20+00:00"}}
        with mock.patch.object(health, "_read_json", return_value=(said, "")), \
                mock.patch.object(health, "_running", return_value=Running(2, now, 60.0)):
            row = health._puller_row(make_settings(temp_root()), now)
        self.assertFalse([note for note in row.notes if "Peu" in note], row.notes)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
