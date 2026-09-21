"""The store's data from more than the wiki's list (block 13, section 2).

Two new loads: the game's own catalogue and schedule (thatshaman's one file),
and every store thing's own wiki page with its dated history.  Neither goes on
the network here: the file and the wiki are answered by fakes.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from compass.sources import gemstore_catalogue as C
from compass.sources import wiki_gemstore_history as H

from tests.compass_support import make_settings, temp_root

NOW = _dt.datetime(2026, 9, 21, 12, 0, tzinfo=_dt.timezone.utc)


def a_catalogue(**overrides) -> dict:
    items = {f"G{n:04d}": {"name": f"Thing {n}", "i18n": {}, "id": 1000 + n, "image": f"img{n}", "flags": []}
             for n in range(2000)}
    items["BAG"] = {"name": "Bag Slot Expansion", "i18n": {}, "id": 19993, "image": "442e8e22", "flags": ["giftable"]}
    schedule = [{"item": f"G{n:04d}", "category": "C", "start": "2026-09-18T16:00:00Z",
                 "end": "2026-10-02T16:00:00Z"} for n in range(320)]
    document = {"build": 207032, "categories": {"C": {"name": "Style"}}, "items": items, "schedule": schedule}
    document.update(overrides)
    return document


class TheCatalogueTests(unittest.TestCase):
    def _validate(self, document: dict):
        path = temp_root() / "gemstore.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return C.GemStoreCatalogueSource().validate(path)

    def test_a_whole_file_passes_and_is_counted(self) -> None:
        found = self._validate(a_catalogue())
        self.assertEqual([], found.problems)
        self.assertEqual(4, found.counts["top_keys"])
        self.assertEqual(2001, found.counts["items"])
        self.assertEqual(320, found.counts["schedule"])
        self.assertEqual(320, found.counts["schedule_items_in_items"])
        self.assertEqual("build 207032", found.version)

    def test_a_schedule_row_naming_nothing_is_refused(self) -> None:
        document = a_catalogue()
        document["schedule"].append({"item": "NOT-THERE", "category": "C", "start": "2026-09-18T16:00:00Z",
                                     "end": "2026-10-02T16:00:00Z"})
        self.assertTrue(any("not in items" in p for p in self._validate(document).problems))

    def test_a_time_that_does_not_parse_is_refused(self) -> None:
        document = a_catalogue()
        document["schedule"][0]["end"] = "next Tuesday"
        self.assertTrue(any("not a UTC time" in p for p in self._validate(document).problems))

    def test_a_missing_top_key_and_a_thin_file_are_refused(self) -> None:
        document = a_catalogue()
        del document["categories"]
        document["items"] = dict(list(document["items"].items())[:1000])
        problems = self._validate(document).problems
        self.assertTrue(any("missing top keys: categories" in p for p in problems))
        self.assertTrue(any(p.startswith("items: only") for p in problems))

    def test_things_without_a_name_and_a_picture_are_counted_against_it(self) -> None:
        document = a_catalogue()
        for thing in list(document["items"].values())[:200]:
            thing["image"] = ""
        self.assertTrue(any("carry a name and a picture" in p for p in self._validate(document).problems))

    def test_2050_means_no_date(self) -> None:
        self.assertTrue(C.is_no_date("2050-01-01T16:00:00Z"))
        self.assertFalse(C.is_no_date("2026-09-25T16:00:00Z"))
        self.assertEqual(_dt.datetime(2026, 9, 25, 16, tzinfo=_dt.timezone.utc), C.parse_utc("2026-09-25T16:00:00Z"))

    def test_its_address_and_its_clock(self) -> None:
        source = C.GemStoreCatalogueSource()
        self.assertEqual("https://www.thatshaman.com/tools/gemstore/gemstore.json", source.default_url)
        self.assertEqual(7, source.default_cadence_days)
        self.assertTrue(source.refresh_on_game_build and source.keep_history)
        self.assertIsNone(source.is_due(None, NOW, None), "no file on the NAS to look at")


PAGES = {
    "Bag Slot Expansion": ("{{Gem Store history}}\n{{Gem Store history table row|2012-08-25|live}}\n"
                           "* New · Only purchasable directly from bag interface\n"
                           "{{Gem Store history table row|2026-09-15|2026-09-22|20%}}\n"
                           "{{Gem Store history table row|unknown|2013|}}\n", "2026-09-15T10:00:00Z"),
    "Witch's Outfit": ("{{Gem Store history table row|2012-10-22|unknown}}\n* New\n"
                       "{{Gem Store history table row|2026-09-11|2026-09-25|20%}}\n"
                       "* [[Gem Store/Anniversary Sales#2014 Anniversary Sale|Anniversary Sale (2014)]]\n",
                       "2026-09-11T10:00:00Z"),
    "Foggy Day Forest Homestead Sky": ("{{Gem Store history table row|2026-06-08|live}}\n", "2026-06-08T00:00:00Z"),
    "Flower Fashion Package": ("{{Gem store combo infobox\n| description = A bouquet: [[Flower Eyepatch Skin]] and "
                               "the ''Flower Corsage''.\n| cost = 500\n}}\n"
                               "{{Gem Store history table row|2026-09-04|2026-09-18|20%}}\n", "2026-09-18T20:00:00Z"),
    "Rare Thing (container)": ("{{Gem Store history table row|2020-01-01|2020-01-08}}\n", "2020-01-08T00:00:00Z"),
}
REDIRECTS = {"Foggy Forest Homestead Sky": "Foggy Day Forest Homestead Sky"}
FILES = {"File:Flower Fashion Package.png": "https://wiki.guildwars2.com/images/f/f0/Flower_Fashion_Package.png"}


class FakeWiki:
    """Answers the three questions the load asks: pages, icon files, recent changes."""

    def __init__(self, edited: tuple[str, ...] = ()) -> None:
        self.asked: list[dict] = []
        self.edited = edited
        self.clock = SimpleNamespace(now=lambda: NOW)

    def get_json(self, url: str) -> dict:
        params = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        self.asked.append(params)
        if params.get("list") == "recentchanges":
            return {"query": {"recentchanges": [{"title": t} for t in self.edited]}}
        titles = params["titles"].split("|")
        redirects = [{"from": t, "to": REDIRECTS[t]} for t in titles if t in REDIRECTS]
        pages = []
        for title in titles:
            landed = REDIRECTS.get(title, title)
            if landed in PAGES:
                text, stamp = PAGES[landed]
                pages.append({"title": landed, "revisions": [{"timestamp": stamp,
                                                              "slots": {"main": {"content": text}}}]})
            elif title in FILES:
                pages.append({"title": title, "imageinfo": [{"url": FILES[title]}],
                              "revisions": [{"timestamp": "2026-03-17T00:00:00Z", "slots": {"main": {"content": ""}}}]})
            else:
                pages.append({"title": title, "missing": True})
        return {"query": {"pages": pages, "redirects": redirects}}


def a_reference(root: Path, names: list[str]) -> Path:
    reference = root / "reference"
    (reference / "gemstore-catalogue").mkdir(parents=True)
    (reference / "gemstore-catalogue" / "gemstore.json").write_text(json.dumps(
        {"build": 1, "categories": {}, "schedule": [],
         "items": {f"G{n}": {"name": name, "image": "x"} for n, name in enumerate(names)}}), encoding="utf-8")
    (reference / "gemstore").mkdir()
    (reference / "gemstore" / "gemstore.json").write_text(json.dumps(
        {"_compass": {"page_timestamp": "2026-09-17T22:10:02Z"},
         "entries": [{"item": "Witch's Outfit", "availability": "available", "cost": "560"}]}), encoding="utf-8")
    (reference / "api-items").mkdir()
    (reference / "api-items" / "items.jsonl").write_text(
        "\n".join(json.dumps({"id": i, "name": n}) for i, n in
                  ((19993, "Bag Slot Expansion"), (1, "Witch's Outfit"), (2, "Foggy Day Forest Homestead Sky"))),
        encoding="utf-8")
    (reference / "manifest.json").write_text(json.dumps({"game_build": 207318, "sources": {}}), encoding="utf-8")
    return reference


class TheHistoriesTests(unittest.TestCase):
    NAMES = ["Bag Slot Expansion", "Foggy Forest Homestead Sky", "Flower Fashion Package", "Rare Thing"]

    def setUp(self) -> None:
        self.root = temp_root()
        a_reference(self.root, self.NAMES)
        self.settings = make_settings(self.root)

    def _read(self, wiki: FakeWiki) -> tuple[Path, dict]:
        source = H.WikiGemStoreHistorySource(http=wiki)
        self.reads = getattr(self, "reads", 0) + 1
        staging = self.root / f"staging-{self.reads}"
        fetched = source.fetch(staging, self.settings)
        rows = {r["name"]: r for r in H.read_rows(fetched.path)}
        return fetched.path, rows

    def test_the_rows_are_read_as_dated_periods(self) -> None:
        rows, undated = H.history_rows(PAGES["Bag Slot Expansion"][0])
        self.assertEqual(1, undated, "a row that starts with words is not kept")
        self.assertEqual([{"from": "2012-08-25", "to": "live", "off": "",
                           "note": "New · Only purchasable directly from bag interface"},
                          {"from": "2026-09-15", "to": "2026-09-22", "off": "20%", "note": ""}], rows)
        witch, _ = H.history_rows(PAGES["Witch's Outfit"][0])
        self.assertEqual("Anniversary Sale (2014)", witch[1]["note"])
        self.assertEqual("unknown", witch[0]["to"])

    def test_a_batch_ends_at_fifty_titles_or_before_the_address_is_too_long(self) -> None:
        short = [f"Thing {n}" for n in range(120)]
        self.assertEqual([50, 50, 20], [len(b) for b in H.batches(short)])
        files = [f"File:A Rather Long Appearance Package Name {n}.png" for n in range(50)]
        found = H.batches(files)
        self.assertGreater(len(found), 1, "fifty long titles are not one request")
        from urllib.parse import quote

        self.assertTrue(all(sum(len(quote(t, safe="")) + 3 for t in b) <= H.MAX_TITLES_CHARS for b in found))
        self.assertEqual(files, [t for b in found for t in b], "every title, once, in order")

    def test_a_bundle_keeps_its_store_text(self) -> None:
        self.assertEqual("A bouquet: Flower Eyepatch Skin and the Flower Corsage.",
                         H.bundle_description(PAGES["Flower Fashion Package"][0]))
        self.assertEqual("", H.bundle_description(PAGES["Bag Slot Expansion"][0]))

    def test_a_full_read_asks_every_name_keeps_the_rename_and_the_icon(self) -> None:
        wiki = FakeWiki()
        path, rows = self._read(wiki)
        names = set(self.NAMES) | {"Witch's Outfit"}
        self.assertEqual(names, set(rows))
        self.assertEqual("Foggy Day Forest Homestead Sky", rows["Foggy Forest Homestead Sky"]["redirect"])
        self.assertEqual(FILES["File:Flower Fashion Package.png"], rows["Flower Fashion Package"]["icon"])
        self.assertTrue(rows["Flower Fashion Package"]["icon_asked"])
        self.assertFalse(rows["Bag Slot Expansion"]["icon_asked"], "it has an API item of its own name")
        self.assertTrue(rows["Rare Thing"]["container"], "found on its (container) page")
        self.assertEqual("2026-09-15T10:00:00Z", rows["Bag Slot Expansion"]["edited_at"])
        header = H.read_header(path)
        self.assertEqual("full", header["mode"])
        self.assertEqual(207318, header["game_build"])
        self.assertEqual(len(wiki.asked), header["requests"])
        self.assertLessEqual(max(len(a["titles"].split("|")) for a in wiki.asked if "titles" in a), 50)

    def test_a_second_run_asks_only_for_what_was_edited(self) -> None:
        path, _ = self._read(FakeWiki())
        live = self.root / "reference" / H.DIRNAME
        live.mkdir(parents=True, exist_ok=True)
        (live / H.FILENAME).write_bytes(path.read_bytes())
        quiet = FakeWiki()
        again, rows = self._read(quiet)
        self.assertEqual(1, len(quiet.asked), "a quiet day is one request: the recent changes")
        self.assertEqual("top-up", H.read_header(again)["mode"])
        self.assertEqual(H.WikiGemStoreHistorySource().content_hash(path),
                         H.WikiGemStoreHistorySource().content_hash(again), "and it reads as unchanged")
        busy = FakeWiki(edited=("Bag Slot Expansion",))
        self._read(busy)
        asked = [a["titles"] for a in busy.asked if "titles" in a]
        self.assertEqual(["Bag Slot Expansion"], asked)

    def test_a_new_game_build_reads_everything_again(self) -> None:
        path, _ = self._read(FakeWiki())
        live = self.root / "reference" / H.DIRNAME
        live.mkdir(parents=True, exist_ok=True)
        (live / H.FILENAME).write_bytes(path.read_bytes())
        (self.root / "reference" / "manifest.json").write_text(json.dumps({"game_build": 207400, "sources": {}}),
                                                                encoding="utf-8")
        wiki = FakeWiki()
        again, _ = self._read(wiki)
        self.assertEqual("full", H.read_header(again)["mode"])
        self.assertNotEqual(H.WikiGemStoreHistorySource().content_hash(path),
                            H.WikiGemStoreHistorySource().content_hash(again))

    def test_the_contract_floors_and_the_dates(self) -> None:
        path, _ = self._read(FakeWiki())
        found = H.WikiGemStoreHistorySource().validate(path)
        self.assertTrue(any(p.startswith("names: only") for p in found.problems), "a thin read is refused")
        self.assertFalse(any("not a date" in p for p in found.problems))


class TheListKeepsItsOwnEditTimeTests(unittest.TestCase):
    def test_the_list_keeps_the_wiki_pages_last_edit_time(self) -> None:
        from compass.sources.wiki import GemStoreSource

        class Http:
            clock = SimpleNamespace(now=lambda: NOW)

        source = GemStoreSource(http=Http())

        class Wiki:
            def page_contents(self, titles):  # noqa: ANN001, ANN201
                return {"Gem Store/data": {"pageid": 1, "revid": 3197732, "timestamp": "2026-09-17T22:10:02Z",
                                           "wikitext": ""}}

        source.wiki = lambda settings: Wiki()           # type: ignore[method-assign]
        root = temp_root()
        fetched = source.fetch(root / "staging", make_settings(root))
        header = json.loads(fetched.path.read_text(encoding="utf-8"))["_compass"]
        self.assertEqual("2026-09-17T22:10:02Z", header["page_timestamp"])


if __name__ == "__main__":
    unittest.main()
