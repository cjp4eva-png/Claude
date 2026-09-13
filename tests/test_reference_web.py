"""The website sources, against a fake transport.

Spec §7 cases: 6 (a changed Disclosure of Odds page is flagged with a diff,
never adopted silently), 7 (a paginated wiki category is fetched completely
with no duplicates), 8 (an interrupted wiki pull resumes without re-fetching
finished pages), 11 (wiki rows carry ``estimated``), plus the downloader's
politeness and the gem-store change feed.
"""

from __future__ import annotations

import gzip
import io
import json
import tarfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlparse

from gw2api.clock import ManualClock
from gw2api.config import RetryConfig
from gw2api.errors import TransportError
from gw2api.retry import BackoffPolicy
from gw2api.settings import KNOWN_REFERENCE_SOURCES, WEB_REFERENCE_SOURCES
from gw2api.testing import FakeTransport, RecordedCall, Stub

from compass.http import HttpClient, HttpError
from compass.pipeline import ReferenceStore
from compass.sources import source_names, web_source_names
from compass.sources.arenanet import read_rows
from compass.sources.blacklion import DisclosureOfOddsSource, split_sections
from compass.sources.estreya import EstreyaEventsSource
from compass.sources.gw2efficiency import BLACKLIST_MEMBER, CommerceBlacklistSource, parse_blacklist_js
from compass.sources.wardrobe import WardrobeAnalyserSource
from compass.sources.wiki import DropRatesSource, GemStoreSource, WikiClient, parse_gem_store_entries

from compass.manifest import SourceEntry
from tests.compass_support import (FakeClock, estreya_document, make_settings, temp_root,
                                   wardrobe_document, write_estreya)


def http_for(transport: FakeTransport, *, throttle: float = 0.0) -> tuple[HttpClient, ManualClock]:
    clock = ManualClock()
    http = HttpClient(transport=transport, clock=clock, throttle_seconds=throttle, max_attempts=3,
                      backoff=BackoffPolicy(RetryConfig(max_attempts=3, jitter=False)))
    return http, clock


class HttpClientTests(unittest.TestCase):
    def test_sends_a_real_user_agent_and_returns_the_body(self) -> None:
        transport = FakeTransport().respond("example.test/a", body={"ok": True})
        http, _ = http_for(transport)
        self.assertEqual({"ok": True}, http.get_json("https://example.test/a"))
        self.assertIn("GW2Compass", transport.calls[0].headers["User-Agent"])

    def test_throttles_requests_to_the_same_host(self) -> None:
        transport = FakeTransport(default=Stub(body=[]))
        http, clock = http_for(transport, throttle=1.0)
        http.get("https://example.test/a")
        http.get("https://example.test/b")
        http.get("https://other.test/c")
        self.assertEqual([1.0], clock.slept, "one second between the two example.test calls, none for the other host")

    def test_retries_transient_failures_then_gives_up_with_a_plain_message(self) -> None:
        transport = FakeTransport().fail("example.test", TransportError("reset"), times=3)
        http, _ = http_for(transport)
        with self.assertRaises(HttpError) as caught:
            http.get("https://example.test/x")
        self.assertIn("gave up after 3 attempts", str(caught.exception))
        self.assertEqual(3, transport.call_count)

    def test_a_404_is_not_retried(self) -> None:
        transport = FakeTransport().respond("example.test", status=404)
        http, _ = http_for(transport)
        with self.assertRaises(HttpError):
            http.get("https://example.test/x")
        self.assertEqual(1, transport.call_count)

    def test_a_503_is_reported_as_unavailable_not_hammered(self) -> None:
        transport = FakeTransport().respond("example.test", status=503)
        http, _ = http_for(transport)
        with self.assertRaises(HttpError) as caught:
            http.get("https://example.test/x")
        self.assertIn("unavailable", str(caught.exception))
        self.assertEqual(1, transport.call_count)


class DownloadedFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.transport = FakeTransport()
        self.http, self.clock = http_for(self.transport)
        # The real floors are sized for the real datasets; these tests use tiny ones.
        for cls in (EstreyaEventsSource, WardrobeAnalyserSource):
            patcher = mock.patch.object(cls, "floors", {})
            patcher.start()
            self.addCleanup(patcher.stop)

    def store(self, source, **overrides: Any) -> ReferenceStore:
        settings = make_settings(self.root, urls={}, **overrides)      # real default URLs, fake transport
        return ReferenceStore(settings, [source], clock=self.clock)

    def test_estreya_is_downloaded_and_versioned_from_the_file(self) -> None:
        doc = estreya_document([f"e{i}" for i in range(70)], version="3.4.0")
        self.transport.respond("files.estreya.de", body=doc)
        source = EstreyaEventsSource(self.http)
        store = self.store(source, cadence_days={"estreya": 7})
        outcome = store.refresh("estreya")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual("3.4.0", outcome.version)
        self.assertEqual("https://files.estreya.de/blish-hud/event-table/v1/events.json",
                         store.manifest.get("estreya").origin)

    def test_first_load_falls_back_to_the_nas_copy_when_the_download_fails(self) -> None:
        self.transport.fail("files.estreya.de", TransportError("offline"), times=3)
        write_estreya(self.root / "nas" / "gw2-event-schedule-CURRENT-v3.3.0.json",
                      [f"e{i}" for i in range(70)], version="3.3.0")
        source = EstreyaEventsSource(self.http)
        outcome = self.store(source).refresh("estreya")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual("3.3.0", outcome.version)
        self.assertIn("download failed", self.store(source).manifest.get("estreya").origin)

    def test_a_later_download_failure_marks_stale_instead_of_using_an_old_nas_copy(self) -> None:
        self.transport.respond("files.estreya.de", body=estreya_document([f"e{i}" for i in range(70)], version="3.4.0"))
        write_estreya(self.root / "nas" / "gw2-event-schedule-CURRENT-v3.3.0.json",
                      [f"e{i}" for i in range(70)], version="3.3.0")
        source = EstreyaEventsSource(self.http)
        store = self.store(source)
        store.refresh("estreya")
        self.transport.fail("files.estreya.de", TransportError("offline"), times=3)
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("failed", outcome.action)
        self.assertEqual("3.4.0", store.manifest.get("estreya").upstream_version, "the newer copy stays")
        self.assertEqual("stale", store.manifest.get("estreya").status)

    def test_wardrobe_takes_its_version_from_last_modified(self) -> None:
        doc = wardrobe_document(list(range(1, 7001)))
        self.transport.respond("immortius.xyz", body=doc, headers={"Last-Modified": "Thu, 10 Sep 2026 05:04:05 GMT"})
        source = WardrobeAnalyserSource(self.http)
        outcome = self.store(source).refresh("wardrobe")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual("modified 2026-09-10", outcome.version)
        self.assertEqual(7000, outcome.counts["records"])


# --------------------------------------------------------------------------- #
# A fake wiki                                                                 #
# --------------------------------------------------------------------------- #

class FakeWiki:
    """Answers categorymembers (paged) and revisions (batched) like MediaWiki."""

    def __init__(self, pages: dict[str, tuple[int, int, str]], *, page_size: int = 500) -> None:
        self.pages = pages            # title -> (pageid, revid, wikitext)
        self.page_size = page_size
        self.fail_batches_containing: set[str] = set()
        self.content_requests: list[list[str]] = []

    def __call__(self, call: RecordedCall) -> Stub:
        q = {k: v[0] for k, v in call.params.items()}
        if q.get("list") == "categorymembers":
            titles = sorted(self.pages)
            offset = int(q.get("cmcontinue", "0"))
            chunk = titles[offset:offset + self.page_size]
            body: dict[str, Any] = {"query": {"categorymembers": [
                {"pageid": self.pages[t][0], "ns": 0, "title": t} for t in chunk]}}
            if offset + self.page_size < len(titles):
                body["continue"] = {"cmcontinue": str(offset + self.page_size), "continue": "-||"}
            return Stub(body=body)
        if q.get("prop") == "revisions":
            titles = q["titles"].split("|")
            self.content_requests.append(titles)
            if any(t in self.fail_batches_containing for t in titles):
                return Stub(status=500)
            pages = []
            for t in titles:
                if t in self.pages:
                    pageid, revid, text = self.pages[t]
                    pages.append({"pageid": pageid, "ns": 0, "title": t, "revisions": [
                        {"revid": revid, "timestamp": "2026-09-01T00:00:00Z",
                         "slots": {"main": {"content": text}}}]})
                else:
                    pages.append({"ns": 0, "title": t, "missing": True})
            return Stub(body={"batchcomplete": True, "query": {"pages": pages}})
        return Stub(status=400, body={"error": {"info": f"unexpected query {q}"}})


class WikiCategoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.pages = {f"Bag {i:03}/Drop rate": (1000 + i, 5000 + i, f"== Bag {i} ==\n|samples={i * 10}")
                      for i in range(120)}
        self.wiki = FakeWiki(self.pages, page_size=50)
        self.transport = FakeTransport().handle("wiki.guildwars2.com/api.php", self.wiki)
        self.http, self.clock = http_for(self.transport)
        self.source = DropRatesSource(self.http)
        self.source.floor = 0

    def store(self) -> ReferenceStore:
        return ReferenceStore(make_settings(self.root), [self.source], clock=self.clock)

    def test_every_page_of_a_paginated_category_is_fetched_once(self) -> None:          # case 7
        store = self.store()
        outcome = store.refresh("wiki-drop-rates")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual(120, outcome.counts["pages"])
        rows = list(read_rows(store.live_path(self.source)))
        self.assertEqual(120, len({r["title"] for r in rows}))
        self.assertEqual(3, len(self.transport.calls_to("list=categorymembers")), "3 pages of 50 members")
        self.assertEqual(3, len(self.wiki.content_requests), "120 titles in batches of 50")
        self.assertEqual(120, sum(len(b) for b in self.wiki.content_requests), "no title fetched twice")

    def test_rows_carry_estimated_confidence_and_the_raw_wikitext(self) -> None:        # case 11
        store = self.store()
        store.refresh("wiki-drop-rates")
        row = next(read_rows(store.live_path(self.source)))
        self.assertEqual("estimated", row["confidence"])
        self.assertEqual("wiki", row["source"])
        self.assertIn("samples=", row["wikitext"])
        self.assertEqual("estimated", store.manifest.get("wiki-drop-rates").confidence)

    def test_an_interrupted_pull_resumes_without_refetching_finished_pages(self) -> None:   # case 8
        self.wiki.fail_batches_containing = {"Bag 060/Drop rate"}
        store = self.store()
        outcome = store.refresh("wiki-drop-rates")
        self.assertEqual("failed", outcome.action)
        self.assertIn("resumes", outcome.message)
        first_run = len(self.wiki.content_requests)
        self.wiki.fail_batches_containing = set()
        self.wiki.content_requests.clear()
        outcome = store.refresh("wiki-drop-rates")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual(2, len(self.wiki.content_requests), "only the two unfinished batches")
        self.assertNotIn("Bag 000/Drop rate", [t for b in self.wiki.content_requests for t in b])
        self.assertEqual(120, outcome.counts["pages"])

    def test_unchanged_when_no_page_was_edited(self) -> None:
        store = self.store()
        store.refresh("wiki-drop-rates")
        self.clock.advance(40 * 86400)
        self.assertEqual("unchanged", store.refresh("wiki-drop-rates").action)

    def test_edits_show_up_as_a_readable_diff(self) -> None:
        store = self.store()
        store.refresh("wiki-drop-rates")
        self.pages["Bag 007/Drop rate"] = (1007, 9999, "edited")
        self.pages["New Chest/Drop rate"] = (2000, 6000, "new")
        del self.pages["Bag 001/Drop rate"]
        outcome = store.refresh("wiki-drop-rates", force=True)
        self.assertEqual("adopted", outcome.action, outcome.message)
        text = "\n".join(outcome.changes)
        self.assertIn("pages added: 1", text)
        self.assertIn("pages removed: 1", text)
        self.assertIn("pages edited: 1 (e.g. Bag 007/Drop rate)", text)


GEM_DATA = """{{Gem store data header}}
{{Gem store entry
| item = Abyss Stalker Outfit
| availability = available
| cost = 700
| section = Style
| subsection = [[Outfit]]s
}}
{{Gem store entry
| item = Account Bump
| availability = available
| cost = 800
| section = Utility
| subsection = Utility combos
}}
{{Gem store entry
| item = "/Hiss" Emote Tome
| availability = unavailable
| cost = 300
| section = Style
| subsection = [[Emote]]s
| note = {{tooltip|returns|sometimes}}
}}
"""


class GemStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.wiki = FakeWiki({"Gem Store/data": (293524, 3191834, GEM_DATA)})
        self.transport = FakeTransport().handle("wiki.guildwars2.com/api.php", self.wiki)
        self.http, self.clock = http_for(self.transport)
        self.source = GemStoreSource(self.http)
        self.source.floor = 0

    def store(self) -> ReferenceStore:
        return ReferenceStore(make_settings(self.root), [self.source], clock=self.clock)

    def test_entries_are_parsed_with_nested_templates_and_links_intact(self) -> None:
        entries = parse_gem_store_entries(GEM_DATA)
        self.assertEqual(3, len(entries))
        self.assertEqual({"item": "Abyss Stalker Outfit", "availability": "available", "cost": "700",
                          "section": "Style", "subsection": "[[Outfit]]s"}, entries[0])
        self.assertEqual("{{tooltip|returns|sometimes}}", entries[2]["note"])

    def test_first_load_and_version_from_the_revision(self) -> None:
        store = self.store()
        outcome = store.refresh("gemstore")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual({"entries": 3, "available": 2, "sections": 2}, outcome.counts)
        self.assertEqual("revision 3191834 (2026-09-01)", outcome.version)

    def test_the_change_feed_reports_new_removed_and_price_changes_and_keeps_history(self) -> None:
        store = self.store()
        store.refresh("gemstore")
        self.clock.advance(2 * 86400)
        updated = (GEM_DATA.replace("| cost = 700", "| cost = 560")
                   .replace("| availability = unavailable", "| availability = available")
                   .replace("| item = Account Bump", "| item = Total Makeover Kit"))
        self.wiki.pages["Gem Store/data"] = (293524, 3200000, updated)
        outcome = store.refresh("gemstore")
        self.assertEqual("adopted", outcome.action, outcome.message)
        text = "\n".join(outcome.changes)
        self.assertIn("price change: Abyss Stalker Outfit 700 -> 560 gems", text)
        self.assertIn('availability: "/Hiss" Emote Tome unavailable -> available', text)
        self.assertIn("new: Total Makeover Kit (800 gems, available)", text)
        self.assertIn("removed: Account Bump", text)
        history = sorted((store.source_dir("gemstore") / "history").iterdir())
        self.assertEqual(1, len(history), "the outgoing version is kept")
        log = store.changes_log("gemstore")
        self.assertEqual(1, len(log))
        self.assertIn("price change: Abyss Stalker Outfit 700 -> 560 gems", log[0]["changes"])

    def test_a_same_revision_refetch_is_unchanged(self) -> None:
        store = self.store()
        store.refresh("gemstore")
        self.clock.advance(2 * 86400)
        self.assertEqual("unchanged", store.refresh("gemstore").action)
        self.assertFalse((store.source_dir("gemstore") / "history").exists())


ODDS_HTML = """<html><head><title>Disclosure of Odds – Guild Wars 2 Support</title></head><body>
<div class="header">nav</div>
<div class="article-column c_3"><div class="content-body article-body c_4">
<h2><strong>Disclosure of Odds in Black Lion Chests</strong></h2>
<p>Each chest gives four items.<div class="inner">Common items have a 100% chance.</div></p>
<h3><strong>Odds Table</strong></h3>
<table><tr><td>Black Lion Statuette</td><td>100.00%</td></tr>
<tr><td>Transmutation Charge (5)</td><td>15.53%</td></tr><tr><td>Revive Orb</td><td>15.53%</td></tr>
{rows}</table>
<h2><strong>Disclosure of Odds in Dye Kits</strong></h2><p>Each kit has 25 dyes at 4% each.</p>
</div><div class="article-attachments">none</div></div><footer>foot</footer></body></html>"""
ODDS_ROWS = "".join(f"<tr><td>Item {i}</td><td>{i}.{i}%</td></tr>" for i in range(45))


class DisclosureOfOddsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.transport = FakeTransport()
        self.http, self.clock = http_for(self.transport)
        self.source = DisclosureOfOddsSource(self.http)

    def store(self) -> ReferenceStore:
        return ReferenceStore(make_settings(self.root, urls={}), [self.source], clock=self.clock)

    def page(self, rows: str = ODDS_ROWS) -> str:
        return ODDS_HTML.replace("{rows}", rows)

    def test_the_article_body_is_extracted_into_sections(self) -> None:
        from compass.sources.blacklion import extract_article_body
        sections = split_sections(extract_article_body(self.page()))
        self.assertEqual(["Disclosure of Odds in Black Lion Chests", "Odds Table", "Disclosure of Odds in Dye Kits"],
                         [s["heading"] for s in sections])
        self.assertIn("Common items have a 100% chance.", sections[0]["text"])
        self.assertIn("Transmutation Charge (5) 15.53%", sections[1]["text"])
        self.assertNotIn("none", sections[-1]["text"], "attachments div is outside the body")

    def test_first_load_is_adopted_and_confirmed(self) -> None:
        self.transport.respond("help.guildwars2.com", body=None, headers={})
        self.transport.replace("help.guildwars2.com", [Stub(status=200, body=None)])
        # FakeTransport JSON-encodes bodies; hand it raw HTML through a custom stub.
        raw = self.page().encode()
        self.transport.replace("help.guildwars2.com", [])
        self.transport.handle("help.guildwars2.com", lambda call: _RawStub(raw))
        store = self.store()
        outcome = store.refresh("blacklion-odds")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual("confirmed", store.manifest.get("blacklion-odds").confidence)
        self.assertGreaterEqual(outcome.counts["percentages"], 40)

    def test_a_changed_number_is_adopted_and_says_what_changed(self) -> None:      # case 6
        # Decided by the owner on 2026-09-12: under an automatic refresh,
        # "held for review" means the change is never put into use at all.  It
        # adopts, and the word-level diff is what says ArenaNet changed the odds.
        pages = [self.page().encode(), self.page().replace("15.53%", "14.00%", 1).encode()]
        self.transport.handle("help.guildwars2.com", lambda call: _RawStub(pages.pop(0)))
        store = self.store()
        store.refresh("blacklion-odds")
        self.clock.advance(8 * 86400)
        outcome = store.refresh("blacklion-odds")
        self.assertEqual("adopted", outcome.action, outcome.message)
        text = "\n".join(outcome.changes)
        self.assertIn("section changed: Odds Table", text)
        self.assertIn("was: 15.53%", text)
        self.assertIn("now: 14.00%", text)
        self.assertEqual("current", store.manifest.get("blacklion-odds").status)

    def test_a_change_can_still_be_held_back_by_asking_for_it(self) -> None:
        # The review path is not gone; it is no longer anybody's default.
        pages = [self.page().encode(), self.page().replace("15.53%", "14.00%", 1).encode()]
        self.transport.handle("help.guildwars2.com", lambda call: _RawStub(pages.pop(0)))
        from compass.pipeline import ReferenceStore
        settings = make_settings(self.root, auto_adopt={"blacklion-odds": False})
        store = ReferenceStore(settings, [self.source], clock=self.clock)
        store.refresh("blacklion-odds")
        self.clock.advance(8 * 86400)
        self.assertEqual("needs_review", store.refresh("blacklion-odds").action)

    def test_styling_changes_alone_are_unchanged(self) -> None:
        pages = [self.page().encode(), self.page().replace('class="inner"', 'class="inner fancy"').encode()]
        self.transport.handle("help.guildwars2.com", lambda call: _RawStub(pages.pop(0)))
        store = self.store()
        store.refresh("blacklion-odds")
        self.clock.advance(8 * 86400)
        self.assertEqual("unchanged", store.refresh("blacklion-odds").action)

    def test_a_page_without_the_odds_table_is_rejected(self) -> None:
        raw = self.page(rows="").replace("Odds Table", "Something Else").encode()
        self.transport.handle("help.guildwars2.com", lambda call: _RawStub(raw))
        outcome = self.store().refresh("blacklion-odds")
        self.assertEqual("rejected", outcome.action)


class _RawStub(Stub):
    """A Stub whose body is raw bytes rather than JSON."""

    def __init__(self, raw: bytes, status: int = 200) -> None:
        super().__init__(status=status)
        self._raw = raw

    def to_response(self, url: str):  # type: ignore[override]
        from gw2api.transport import Headers, HTTPResponse
        return HTTPResponse(status=self.status, url=url, headers=Headers({}), body=self._raw)


def package_tarball(js: str) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        data = js.encode()
        info = tarfile.TarInfo(BLACKLIST_MEMBER)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


BLACKLIST_JS = "const X = [\n" + "".join(
    f"    {{ id: {20000 + i}, name: 'Item {i}' }},\n" for i in range(30)) + "    { id: 99, name: 'O\\'Brien' },\n];\n"


class CommerceBlacklistTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.transport = FakeTransport()
        self.http, self.clock = http_for(self.transport)
        self.source = CommerceBlacklistSource(self.http)

    def serve(self, version: str, js: str) -> None:
        self.transport.replace("registry.npmjs.org/@gw2efficiency/game-data/latest", [Stub(body={
            "version": version, "dist": {"tarball": f"https://registry.npmjs.org/x/game-data-{version}.tgz"}})])
        self.transport.handle(f"game-data-{version}.tgz", lambda call: _RawStub(package_tarball(js)))

    def store(self) -> ReferenceStore:
        return ReferenceStore(make_settings(self.root, urls={}), [self.source], clock=self.clock)

    def test_the_js_module_is_parsed_including_escaped_quotes(self) -> None:
        items = parse_blacklist_js(BLACKLIST_JS)
        self.assertEqual(31, len(items))
        self.assertEqual({"id": 99, "name": "O'Brien"}, items[-1])

    def test_first_load_records_the_package_version(self) -> None:
        self.serve("0.1.81", BLACKLIST_JS)
        outcome = self.store().refresh("gw2efficiency-blacklist")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual("0.1.81", outcome.version)
        self.assertEqual(31, outcome.counts["items"])

    def test_a_new_published_version_is_picked_up_weekly_and_adopted(self) -> None:
        # It used to be pinned for ever (cadence 0) and held for review.  Under
        # automation that is a list of untradable items that never updates
        # again, and every new one would read as buyable.
        self.serve("0.1.81", BLACKLIST_JS)
        store = self.store()
        store.refresh("gw2efficiency-blacklist")
        self.serve("0.1.82", BLACKLIST_JS + "\n// { id: 1, name: 'x' }")
        self.clock.advance(2 * 86400)
        self.assertEqual("not_due", store.refresh("gw2efficiency-blacklist").action,
                         "the published version is checked weekly, not daily")
        self.clock.advance(6 * 86400)
        outcome = store.refresh("gw2efficiency-blacklist")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertIn("items added: 1", "\n".join(outcome.changes))


class AnUnknownVersionTests(unittest.TestCase):
    """A version nobody can read is unknown, not changed."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock()

    def test_the_wardrobe_does_not_download_itself_every_hour(self) -> None:
        # Its version lives in an HTTP header and its version_of reads the file
        # and answers None by design.  Comparing that None with the recorded
        # header version read as a change, and 6.8 MB came down every hour to be
        # adopted as "unchanged" every time.
        from compass.sources.wardrobe import WardrobeAnalyserSource

        source = WardrobeAnalyserSource()
        self.assertIsNone(source.version_of(Path("anything")),
                          "this is the source whose version cannot be read from the file")

        settings = make_settings(self.root, cadence_days={"wardrobe": 30})
        store = ReferenceStore(settings, [source], clock=self.clock)
        nas = Path(settings.reference.local_files_directory)
        nas.mkdir(parents=True, exist_ok=True)
        (nas / source.live_filename).write_text(json.dumps({"items": []}), encoding="utf-8")
        entry = store.manifest.set(SourceEntry(
            name="wardrobe", status="current", file="wardrobe/x.json",
            upstream_version="modified 2026-09-12",
            fetched_at=self.clock.now().isoformat(),
            last_verified=self.clock.now().isoformat()))

        self.clock.advance(days=1)
        due, why = store.is_due("wardrobe")
        self.assertFalse(due, why)
        self.assertIn("refreshed every 30", why, "the clock decides, not an unreadable version")

        self.clock.advance(days=30)
        due, why = store.is_due("wardrobe")
        self.assertTrue(due, why)
        self.assertIn("refreshed every 30", why)


class RegistryTests(unittest.TestCase):
    def test_web_names_match_their_setting(self) -> None:
        self.assertEqual(list(WEB_REFERENCE_SOURCES), list(web_source_names()))

    def test_curated_and_web_names_match_the_map_setting(self) -> None:
        self.assertEqual(sorted(KNOWN_REFERENCE_SOURCES), sorted(source_names()))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
