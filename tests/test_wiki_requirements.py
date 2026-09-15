"""The wiki pull: the reset past 5,000, and acquisition filed under the item."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from compass.pipeline import RefreshError
from tests.compass_support import temp_root
from compass.sources.wiki_requirements import (
    ACQUISITION_QUERIES,
    ALL_QUERIES,
    FINER_PREFIXES,
    RESET_AT,
    SLICE_PREFIXES,
    SemanticAsk,
    WikiRequirementsSource,
    _rows_from,
    flatten,
)


class FakeAsk(SemanticAsk):
    """An ask endpoint that behaves as the wiki does, restart and all."""

    def __init__(self, pages: dict[str, list[str]]) -> None:
        self.pages = pages                      # prefix -> titles
        self.requests_made = 0
        self.asked: list[str] = []

    def page(self, query: str):                 # type: ignore[override]
        self.requests_made += 1
        self.asked.append(query)
        prefix = query.split("[[~", 1)[1].split("*", 1)[0]
        offset = int(query.split("offset=", 1)[1])
        titles = self.pages.get(prefix, [])
        window = titles[offset:offset + 500]
        results = {t: {"printouts": {}} for t in window}
        end = offset + 500
        if end >= len(titles):
            return results, None
        if offset >= RESET_AT:
            return {t: {"printouts": {}} for t in titles[:500]}, 500   # the silent restart
        return results, end


class ResetGuardTests(unittest.TestCase):
    def test_a_continue_offset_at_or_below_the_offset_asked_for_is_an_overflow(self) -> None:
        source = WikiRequirementsSource()
        asker = FakeAsk({"A": [f"A{i}" for i in range(6_000)]})
        _, overflowed = asker.slice(ALL_QUERIES[0], "A")
        self.assertTrue(overflowed, "the restart must never be read as the end of the data")

    def test_a_slice_that_overflows_is_cut_finer_until_it_does_not(self) -> None:
        source = WikiRequirementsSource()
        big = {"A": [f"A{i}" for i in range(6_000)]}
        for character in SLICE_PREFIXES:
            big[f"A{character}"] = [f"A{character}-{i}" for i in range(10)]
        found = source._walk(FakeAsk(big), ALL_QUERIES[0], "A")
        self.assertGreater(len(found), 5_000, "the finer cuts bring back what the cap hid")
        self.assertIn(f"A{SLICE_PREFIXES[0]}-0", found)

    def test_a_slice_that_will_not_cut_finer_is_an_error_not_a_silent_truncation(self) -> None:
        source = WikiRequirementsSource()
        endless = {}
        def pages(prefix: str) -> list[str]:
            return [f"{prefix}{i}" for i in range(6_000)]
        class Endless(FakeAsk):
            def __init__(self) -> None:
                super().__init__({})
            def page(self, query):              # type: ignore[override]
                self.requests_made += 1
                prefix = query.split("[[~", 1)[1].split("*", 1)[0]
                offset = int(query.split("offset=", 1)[1])
                titles = pages(prefix)
                if offset >= RESET_AT:
                    return {t: {"printouts": {}} for t in titles[:500]}, 500
                return {t: {"printouts": {}} for t in titles[offset:offset + 500]}, offset + 500
        with self.assertRaises(RefreshError) as caught:
            source._walk(Endless(), ALL_QUERIES[0], "A")
        self.assertIn("silently truncated", str(caught.exception))

    def test_a_slice_that_fits_is_walked_to_its_end(self) -> None:
        asker = FakeAsk({"B": [f"B{i}" for i in range(1_200)]})
        found, overflowed = asker.slice(ALL_QUERIES[0], "B")
        self.assertFalse(overflowed)
        self.assertEqual(1_200, len(found))


class SilentCapTests(unittest.TestCase):
    """The other way the wiki stops at five thousand: without saying so.

    The restart above is loud once you know to look for it.  This one is not:
    the page that reaches 5,000 comes back with no continue offset at all, which
    is exactly what the end of a slice looks like.  Nine letters of the
    item-level availability pull stopped dead on 5,000 that way, and Slumbering
    Conflux - the discontinued item the whole pull exists to find - was in the
    part that never arrived.
    """

    class Capped(SemanticAsk):
        """Answers at most 5,000 per prefix, then simply offers no more."""

        def __init__(self, titles: list[str]) -> None:
            self.titles = titles
            self.requests_made = 0

        def page(self, query: str):             # type: ignore[override]
            self.requests_made += 1
            prefix = query.split("[[~", 1)[1].split("*", 1)[0].lower()
            offset = int(query.split("offset=", 1)[1])
            matching = [t for t in self.titles if t.lower().startswith(prefix)][:RESET_AT]
            results = {t: {"printouts": {}} for t in matching[offset:offset + 500]}
            end = offset + 500
            return results, (end if end < len(matching) else None)

    def test_a_slice_that_stops_dead_on_the_cap_is_an_overflow(self) -> None:
        asker = self.Capped([f"A{i:05d}" for i in range(9_000)])
        found, overflowed = asker.slice(ALL_QUERIES[0], "A")
        self.assertEqual(RESET_AT, len(found))
        self.assertTrue(overflowed, "5,000 and no continue offset is the cap, not the end")

    def test_what_the_cap_hid_comes_back_after_the_finer_cut(self) -> None:
        titles = [f"S{chr(97 + i % 20)}{i:05d}" for i in range(6_000)] + ["Slumbering Conflux"]
        found = WikiRequirementsSource()._walk(self.Capped(titles), ALL_QUERIES[0], "S")
        self.assertIn("Slumbering Conflux", found,
                      "the item past the cap is exactly the one the plan needs")
        self.assertGreater(len(found), RESET_AT)

    def test_the_finer_cut_is_spelled_the_way_the_wiki_spells_titles(self) -> None:
        # MediaWiki capitalises the first letter, so the first cut can be all
        # capitals.  From the second character on the wiki's ~ is case-sensitive:
        # [[~AB*]] matches nothing while [[~Ab*]] matches two hundred pages.  A
        # cut made of capitals therefore finds nothing, every time, and the
        # overflowing slice quietly keeps the five thousand the cap left it.
        self.assertIn("b", FINER_PREFIXES)
        self.assertIn(" ", FINER_PREFIXES, "\"A (Pipe Organ)\" has a space second")
        for wildcard in ("*", "?"):
            self.assertNotIn(wildcard, FINER_PREFIXES,
                             "the ~ pattern's own wildcards cannot be asked for literally")

    def test_a_cut_made_only_of_capitals_would_find_nothing(self) -> None:
        titles = ["S" + "abcdefghij"[i % 10] + f"{i:05d}" for i in range(6_000)]
        found = WikiRequirementsSource()._walk(self.Capped(titles), ALL_QUERIES[0], "S")
        self.assertGreater(len(found), RESET_AT, "lower-case second characters are reachable")


class TheCapLeavesAMarkInTheFileTests(unittest.TestCase):
    """The finished file is checked for the cap as well as the walk.

    The whole-query check watches for a page count of exactly 5,000.  A query
    asked in sixty-four slices, nine of which stopped dead on the cap, has a
    total nowhere near 5,000 - which is how this got through twice.
    """

    def a_file(self, tmp, pages: int) -> Path:
        path = Path(tmp) / "requirements.jsonl"
        lines = [json.dumps({"_compass": {
            "kind": "wiki-requirements", "endpoint": "ask",
            "fetched_at": "2026-09-11T00:00:00+00:00", "source": "gw2_wiki",
            "confidence": "estimated", "request_id": "r" * 32}})]
        lines += [json.dumps({"key": f"A{i:06d}", "property": "Sells item", "value": "x",
                              "group": "acquisition", "source_page": f"A{i:06d}#vendor1"})
                  for i in range(pages)]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_a_slice_sitting_on_the_cap_is_a_problem(self) -> None:
        from compass.sources.wiki_requirements import RESET_AT, WikiRequirementsSource
        found = WikiRequirementsSource().validate(self.a_file(temp_root(), RESET_AT))
        self.assertTrue(any("that is the cap, not the end of the data" in p for p in found.problems),
                        found.problems)

    def test_a_slice_above_the_cap_is_the_finer_cut_working(self) -> None:
        # 14,111 pages under "S" is not a truncation; it is what the cut brought
        # back from behind the cap.
        from compass.sources.wiki_requirements import RESET_AT, WikiRequirementsSource
        found = WikiRequirementsSource().validate(self.a_file(temp_root(), RESET_AT * 3))
        self.assertEqual([], [p for p in found.problems if "cap" in p])

    def test_a_slice_below_the_cap_is_not(self) -> None:
        from compass.sources.wiki_requirements import WikiRequirementsSource
        found = WikiRequirementsSource().validate(self.a_file(temp_root(), 120))
        self.assertEqual([], [p for p in found.problems if "cap" in p])


class RecipesFromTheWikiTests(unittest.TestCase):
    """The game's API publishes crafting recipes and not one Mystic Forge recipe.

    The wiki writes both down: a recipe hangs off the page of the thing it makes
    as <page>#recipeN, and its ingredients are records under it.  A recipe is its
    whole ingredient list, so the list stays on one row rather than becoming four
    unrelated facts.
    """

    def a_logbook(self) -> dict:
        def record(index: int, quantity: int, name: str) -> dict:
            return {"Has ingredient index": {"item": [index]},
                    "Has ingredient quantity": {"item": [quantity]},
                    "Has ingredient name": {"item": [{"fulltext": name}]}}
        return {"Meditation Logbook#recipe1": {"printouts": {"Has ingredient": [
            record(1, 1, "Transcendental Ink"), record(2, 1, "Transcendental Binding"),
            record(3, 1, "Transcendental Parchment"), record(4, 100, "Pulsing Brandspark")]}}}

    def rows(self) -> list[dict]:
        query = next(q for q in ALL_QUERIES if q.name == "Has ingredient")
        return list(_rows_from(self.a_logbook(), query, observed="t", request_id="r",
                               api_url="u", confidence="estimated"))

    def test_the_whole_recipe_is_one_row_filed_under_what_it_makes(self) -> None:
        rows = self.rows()
        self.assertEqual(1, len(rows), "a recipe is one recipe, not four facts")
        self.assertEqual("Meditation Logbook", rows[0]["key"])
        self.assertEqual("Meditation Logbook#recipe1", rows[0]["source_page"])

    def test_the_ingredients_keep_their_quantities_and_their_order(self) -> None:
        extra = self.rows()[0]["extra"]
        self.assertEqual(["Transcendental Ink", "Transcendental Binding",
                          "Transcendental Parchment", "Pulsing Brandspark"],
                         extra["Has ingredient name"])
        self.assertEqual(["1", "1", "1", "100"], extra["Has ingredient quantity"])

    def test_a_sub_object_with_no_ingredients_is_not_a_recipe(self) -> None:
        query = next(q for q in ALL_QUERIES if q.name == "Has ingredient")
        self.assertEqual([], list(_rows_from({"Thing#recipe1": {"printouts": {}}}, query,
                                             observed="t", request_id="r", api_url="u",
                                             confidence="estimated")))


class WalkVersionTests(unittest.TestCase):
    def test_how_the_walk_cuts_its_slices_is_part_of_every_fingerprint(self) -> None:
        # A fix to the cutting changes what comes back just as surely as changing
        # the question does, so the answers already on disk must be re-gathered.
        from compass.sources import wiki_requirements as module

        before = ALL_QUERIES[0].fingerprint()
        with mock.patch.object(module, "WALK_VERSION", "999"):
            self.assertNotEqual(before, ALL_QUERIES[0].fingerprint())


class AcquisitionIsFiledUnderTheItemTests(unittest.TestCase):
    def test_who_sells_it_is_looked_up_by_the_item_not_by_the_vendor(self) -> None:
        query = next(q for q in ACQUISITION_QUERIES if q.name == "Sells item")
        results = {"Alisa#vendor38": {"printouts": {
            "Sells item": [{"fulltext": "Mystic Clover"}],
            "Has vendor": [{"fulltext": "Alisa"}],
            "Has item cost": ["2 Spirit Shards"],
            "Located in": [{"fulltext": "Lion's Arch"}],
        }}}
        rows = list(_rows_from(results, query, observed="t", request_id="r", api_url="u", confidence="estimated"))
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("Mystic Clover", row["key"], "filed under the thing produced")
        self.assertEqual("Alisa#vendor38", row["source_page"], "and it still says where the fact was written")
        self.assertEqual(["Alisa"], row["extra"]["Has vendor"])
        self.assertEqual(["2 Spirit Shards"], row["extra"]["Has item cost"])

    def test_one_sub_object_naming_two_items_becomes_two_facts(self) -> None:
        query = next(q for q in ACQUISITION_QUERIES if q.name == "Contains item")
        results = {"Bag of Snatched Goods#contains20": {"printouts": {
            "Contains item": [{"fulltext": "Copper Ore"}, {"fulltext": "Iron Ore"}],
            "Contained in": [{"fulltext": "Bag of Snatched Goods"}],
        }}}
        rows = list(_rows_from(results, query, observed="t", request_id="r", api_url="u", confidence="estimated"))
        self.assertEqual({"Copper Ore", "Iron Ore"}, {r["key"] for r in rows})

    def test_a_fact_about_the_page_itself_stays_filed_under_that_page(self) -> None:
        query = next(q for q in ALL_QUERIES if q.name == "Has prerequisite")
        results = {"Aurora": {"printouts": {"Has prerequisite": [{"fulltext": "Mystic Clover"}]}}}
        rows = list(_rows_from(results, query, observed="t", request_id="r", api_url="u", confidence="estimated"))
        self.assertEqual("Aurora", rows[0]["key"])
        self.assertEqual("Mystic Clover", rows[0]["value"])


class IdentityTests(unittest.TestCase):
    def test_the_pull_asks_for_the_api_id_of_every_page(self) -> None:
        self.assertIn("Has game id", [q.name for q in ALL_QUERIES])

    def test_the_pull_asks_for_the_in_game_instruction_on_a_collection_part(self) -> None:
        self.assertIn("Has collection hint", [q.name for q in ALL_QUERIES])


class FlattenTests(unittest.TestCase):
    def test_a_value_that_names_a_page_keeps_the_page_title(self) -> None:
        self.assertEqual("Mystic Clover", flatten({"fulltext": "Mystic Clover", "fullurl": "//x"}))

    def test_a_plain_value_comes_through_as_written(self) -> None:
        self.assertEqual("400", flatten(400))


class SliceAlphabetTests(unittest.TestCase):
    def test_the_accented_capitals_the_game_allows_are_sliced(self) -> None:
        from compass.sources.wiki_requirements import ACCENTED_CAPITALS, SLICE_PREFIXES
        # Measured on the wiki 2026-09-11: [[~E*]] does not match a title spelled
        # with an acute, and four item pages are only reachable through the
        # accented slice.
        self.assertEqual(22, len(ACCENTED_CAPITALS))
        for letter in ACCENTED_CAPITALS:
            self.assertIn(letter, SLICE_PREFIXES)

    def test_the_alphabet_matches_the_name_fixture(self) -> None:
        from compass.sources.wiki_requirements import ACCENTED_CAPITALS
        from tests.test_url_encoding import ALLOWED_ACCENTS
        upper = {c for c in ALLOWED_ACCENTS if c.isupper()}
        self.assertEqual(upper, set(ACCENTED_CAPITALS), "one list of allowed letters, used in both places")

    def test_a_title_character_the_wiki_will_not_slice_is_kept_out(self) -> None:
        from compass.sources.wiki_requirements import SLICE_PREFIXES
        self.assertNotIn("[", SLICE_PREFIXES, "the wiki answers it as a wildcard matching everything")


class DroppedPropertiesTests(unittest.TestCase):
    """The rewrite lost four properties; the pipeline's own count guard caught it."""

    def test_every_property_the_first_pull_had_is_still_asked_for(self) -> None:
        from compass.sources.wiki_requirements import ALL_QUERIES
        asked = {q.name for q in ALL_QUERIES}
        for name in ("Has story step number", "Has achievement objectives",
                     "Salvages into", "Has recipe source"):
            self.assertIn(name, asked)

    def test_what_a_thing_salvages_into_is_filed_under_what_it_produces(self) -> None:
        from compass.sources.wiki_requirements import ALL_QUERIES, _rows_from
        query = next(q for q in ALL_QUERIES if q.name == "Salvages into")
        results = {"Berserker's Pearl Carver": {"printouts": {
            "Salvages into": [{"fulltext": "Glob of Ectoplasm"}]}}}
        rows = list(_rows_from(results, query, observed="t", request_id="r", api_url="u", confidence="estimated"))
        self.assertEqual("Glob of Ectoplasm", rows[0]["key"],
                         "the question a plan asks is where the ectoplasm comes from")
        self.assertEqual("Berserker's Pearl Carver", rows[0]["source_page"])


class ItsClockTests(unittest.TestCase):
    def test_it_tops_up_weekly_and_at_a_build_change(self) -> None:
        # Decided by the owner on 2026-09-12, replacing "loaded once and
        # refreshed by hand": the refresh runs by itself now, and the wiki is
        # where a patch is written down - over days, not in the first hour.
        # The days in between are the store's to decide, for every source a
        # game update touches and not for four wiki ones alone.
        from compass.pipeline import DAILY_AFTER_A_BUILD_CHANGE_DAYS

        self.assertEqual(7, WikiRequirementsSource.default_cadence_days)
        self.assertTrue(WikiRequirementsSource.refresh_on_game_build)
        self.assertEqual(7.0, DAILY_AFTER_A_BUILD_CHANGE_DAYS)
        self.assertTrue(WikiRequirementsSource.default_auto_adopt,
                        "it adopts under its own 35-property contract, with nobody waiting")


class TopUpTests(unittest.TestCase):
    """Asking only for what the wiki has edited, and replacing those pages."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.staging = self.root / "staging"
        self.parts = self.staging / "parts"
        self.parts.mkdir(parents=True)
        self.source = WikiRequirementsSource()

    def a_part(self, query_name: str, rows: list[dict]) -> Path:
        from compass.sources.wiki_requirements import _safe_name
        path = self.parts / (_safe_name(query_name) + ".jsonl")
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return path

    def test_a_changed_page_replaces_every_fact_it_contributed(self) -> None:
        # The whole point: a vendor whose price changed must not end up with the
        # old price sitting beside the new one, and an offer taken off a page
        # must actually go.
        query = next(q for q in ALL_QUERIES if q.name == "Has game id")
        self.a_part(query.name, [
            {"key": "Old Sword", "property": "Has game id", "value": "111",
             "source_page": "Old Sword", "group": "identity", "extra": {}},
            {"key": "Untouched Bow", "property": "Has game id", "value": "222",
             "source_page": "Untouched Bow", "group": "identity", "extra": {}},
            {"key": "Gone Thing", "property": "Has game id", "value": "333",
             "source_page": "Gone Thing", "group": "identity", "extra": {}},
        ])
        state = {query.name: {"fingerprint": query.fingerprint(), "prefixes": list(SLICE_PREFIXES),
                              "facts": 3, "pulled_at": "2026-09-05T00:00:00+00:00"}}

        def walk(asker, q, prefix, depth=0, *, since="", subobjects=False):
            if q.name == "pages changed":
                # Two pages were edited; the third was not.
                return {"Old Sword": {}, "Gone Thing": {}}
            if q.name != query.name or subobjects:
                return {}
            # Old Sword still has the fact, with a new value.  Gone Thing no
            # longer answers the query at all: its fact was removed.
            return {"Old Sword": {"printouts": {"Has game id": [999]}}}

        self.source.http = mock.Mock(clock=mock.Mock(now=lambda: _FakeNow()))
        settings = mock.Mock(reference=mock.Mock(wiki_api_url="u"))
        with mock.patch("compass.sources.wiki_requirements.walk_slices", side_effect=walk):
            report = self.source._top_up(mock.Mock(requests_made=4), settings, self.parts,
                                         state, "2026-09-04", "r" * 32)

        from compass.sources.wiki_requirements import _safe_name
        rows = [json.loads(l) for l in
                (self.parts / (_safe_name(query.name) + ".jsonl")).read_text(encoding="utf-8").splitlines()]
        by_page = {r["source_page"]: r["value"] for r in rows}
        self.assertEqual({"Untouched Bow": "222", "Old Sword": "999"}, by_page,
                         "the untouched page keeps its fact, the edited one is replaced, "
                         "and the page that lost the fact loses it here too")
        self.assertEqual(2, report["facts_dropped"])
        self.assertEqual(1, report["facts_added"])
        self.assertEqual(2, report["pages_changed"])
        self.assertEqual(2, state[query.name]["facts"])
        self.assertEqual("2026-09-04", state[query.name]["topped_up_from"])

    def test_a_query_whose_question_changed_is_left_for_the_full_walk(self) -> None:
        query = next(q for q in ALL_QUERIES if q.name == "Has game id")
        self.a_part(query.name, [{"key": "A", "property": query.name, "value": "1",
                                  "source_page": "A", "group": "identity", "extra": {}}])
        state = {query.name: {"fingerprint": "a-different-question", "facts": 1,
                              "pulled_at": "2026-09-05T00:00:00+00:00"}}
        self.source.http = mock.Mock(clock=mock.Mock(now=lambda: _FakeNow()))
        settings = mock.Mock(reference=mock.Mock(wiki_api_url="u"))
        with mock.patch("compass.sources.wiki_requirements.walk_slices",
                        side_effect=lambda *a, **k: {"A": {}} if a[1].name == "pages changed" else {}):
            report = self.source._top_up(mock.Mock(requests_made=1), settings, self.parts,
                                         state, "2026-09-04", "r" * 32)
        self.assertEqual({}, report["queries"], "it is being walked in full, so it is left alone")
        self.assertEqual(1, len(list((self.parts / "has-game-id.jsonl").read_text().splitlines())))

    def test_the_sub_object_half_is_asked_as_well(self) -> None:
        # Sells item, Contains item and Has ingredient live on sub-objects, and
        # a sub-object has no modification date: asking them by date answers
        # nothing at all.  They are reached through the page they hang off.
        query = next(q for q in ALL_QUERIES if q.name == "Sells item")
        asked = []

        def walk(asker, q, prefix, depth=0, *, since="", subobjects=False):
            asked.append((q.name, subobjects))
            return {}

        self.source.http = mock.Mock(clock=mock.Mock(now=lambda: _FakeNow()))
        settings = mock.Mock(reference=mock.Mock(wiki_api_url="u"))
        state = {query.name: {"fingerprint": query.fingerprint(), "facts": 0,
                              "pulled_at": "2026-09-05T00:00:00+00:00"}}
        with mock.patch("compass.sources.wiki_requirements.walk_slices", side_effect=walk):
            self.source._top_up(mock.Mock(requests_made=1), settings, self.parts, state,
                                "2026-09-04", "r" * 32)
        self.assertIn((query.name, False), asked)
        self.assertIn((query.name, True), asked)

    def test_the_condition_reaches_sub_objects_through_their_page(self) -> None:
        from compass.sources.wiki_requirements import _changed
        self.assertEqual("[[Modification date::>=2026-09-04]]", _changed("2026-09-04", False))
        self.assertEqual("[[-Has subobject::<q>[[Modification date::>=2026-09-04]]</q>]]",
                         _changed("2026-09-04", True))
        self.assertEqual("", _changed("", True), "a full pull asks for everything")

    def test_the_start_date_is_a_day_before_the_last_pull(self) -> None:
        from compass.sources.wiki_requirements import since_date
        self.assertEqual("2026-09-11", since_date("2026-09-12T15:29:00+00:00"))
        self.assertIsNone(since_date(None))
        self.assertIsNone(since_date("not a date"))


class _FakeNow:
    def isoformat(self) -> str:
        return "2026-09-12T00:00:00+00:00"


class TruncationIsRefusedTests(unittest.TestCase):
    def test_a_query_that_stopped_on_the_cap_is_reported_as_a_problem(self) -> None:
        source = WikiRequirementsSource()
        with mock.patch("compass.sources.wiki_requirements.read_header",
                        return_value={"pages_per_query": {"Sells item": 5_500}, "missing_ids": []}), \
             mock.patch("compass.sources.wiki_requirements.read_rows", return_value=[]):
            result = source.validate(mock.Mock())
        self.assertTrue(any("cap" in p for p in result.problems))


if __name__ == "__main__":
    unittest.main()


class SeedingFromTheCopyInUseTests(unittest.TestCase):
    """Adding one property must cost one property, even after staging is cleared.

    A successful adoption deletes the staging folder, so without this the next
    run would start from nothing and ask the wiki for all thirty-odd queries
    again - an hour of its time to add one.
    """

    def setUp(self) -> None:
        from tests.compass_support import temp_root
        self.root = temp_root()
        self.live = self.root / "requirements.jsonl"
        self.staging = self.root / "staging"
        self.source = WikiRequirementsSource()

    def write_live(self, *, queries, prefixes, fingerprints=None, rows=None) -> None:
        import json
        header = {"_compass": {"kind": "wiki-requirements", "endpoint": "ask", "fetched_at": "2026-09-11T00:00:00+00:00",
                               "source": "gw2_wiki", "confidence": "curated", "request_id": "r" * 32,
                               "queries": list(queries), "slice_prefixes": list(prefixes)}}
        if fingerprints is not None:
            header["_compass"]["query_fingerprints"] = dict(fingerprints)
        with self.live.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows or ():
                out.write(json.dumps(row) + "\n")

    def a_row(self, name: str, page: str) -> dict:
        return {"key": page, "property": name, "value": page, "group": "requires",
                "source_page": page, "pulled_at": "2026-09-11T00:00:00+00:00",
                "api_url": "https://wiki.guildwars2.com/api.php", "request_id": "r" * 32,
                "source": "gw2_wiki", "confidence": "curated"}

    def test_a_query_the_copy_answers_is_credited_with_its_rows_and_slices(self) -> None:
        import json
        name = ALL_QUERIES[0].name
        self.write_live(queries=[name], prefixes=SLICE_PREFIXES,
                        rows=[self.a_row(name, "Ash Legion Spy Kit"), self.a_row(name, "Bolt")])
        taken = self.source.seed_from(self.live, self.staging)
        self.assertEqual([name], taken)
        progress = json.loads((self.staging / "progress.json").read_text(encoding="utf-8"))
        entry = progress["queries"][name]
        self.assertEqual(2, entry["facts"])
        self.assertEqual(2, entry["pages"])
        self.assertEqual(sorted(SLICE_PREFIXES), entry["prefixes"])
        self.assertEqual(ALL_QUERIES[0].fingerprint(), entry["fingerprint"])

    def test_a_query_the_copy_does_not_hold_is_not_credited(self) -> None:
        name = ALL_QUERIES[0].name
        self.write_live(queries=[name, "Contains item in reward track"], prefixes=SLICE_PREFIXES,
                        rows=[self.a_row(name, "Bolt")])
        taken = self.source.seed_from(self.live, self.staging)
        self.assertEqual([name], taken, "a query the header claims but the rows do not hold is still to pull")

    def test_a_query_whose_question_has_changed_is_not_credited(self) -> None:
        name = ALL_QUERIES[0].name
        self.write_live(queries=[name], prefixes=SLICE_PREFIXES,
                        fingerprints={name: "notthesameatall"},
                        rows=[self.a_row(name, "Bolt")])
        self.assertEqual([], self.source.seed_from(self.live, self.staging),
                         "it asks something else now, so its old answer is not an answer")

    def test_a_header_that_does_not_say_which_slices_were_walked_credits_nothing(self) -> None:
        name = ALL_QUERIES[0].name
        self.write_live(queries=[name], prefixes=[], rows=[self.a_row(name, "Bolt")])
        self.assertEqual([], self.source.seed_from(self.live, self.staging),
                         "work that cannot be shown to have been done is not credited")

    def test_only_the_slices_this_code_would_walk_today_are_credited(self) -> None:
        import json
        name = ALL_QUERIES[0].name
        self.write_live(queries=[name], prefixes=["A", "B", "%%not a prefix%%"],
                        rows=[self.a_row(name, "Bolt")])
        self.source.seed_from(self.live, self.staging)
        progress = json.loads((self.staging / "progress.json").read_text(encoding="utf-8"))
        self.assertEqual(["A", "B"], progress["queries"][name]["prefixes"])

    def test_a_missing_copy_is_not_an_error(self) -> None:
        self.assertEqual([], self.source.seed_from(self.root / "nothing-here.jsonl", self.staging))


class TheHeaderSaysWhatEachQueryAskedTests(unittest.TestCase):
    def test_every_query_is_fingerprinted_and_no_two_are_alike(self) -> None:
        prints = {q.name: q.fingerprint() for q in ALL_QUERIES}
        self.assertEqual(len(ALL_QUERIES), len(set(prints.values())),
                         "two queries with the same fingerprint would credit each other's work")


class TheContentHashSeesEverythingTests(unittest.TestCase):
    """A fact is its key, its property, its value *and* what stands beside it.

    The vendor, the price, the odds and whether the offer is still in the game
    all live in the fact's ``extra``.  A hash that skipped them called a pull
    that added availability to 75,514 vendor offers "unchanged" and discarded it.
    """

    def setUp(self) -> None:
        from tests.compass_support import temp_root
        self.root = temp_root()
        self.source = WikiRequirementsSource()

    def write(self, name: str, rows) -> "object":
        import json
        from pathlib import Path
        path = self.root / name
        header = {"_compass": {"kind": "wiki-requirements", "endpoint": "ask",
                               "fetched_at": "2026-09-11T00:00:00+00:00", "source": "gw2_wiki",
                               "confidence": "curated", "request_id": "r" * 32}}
        with path.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows:
                out.write(json.dumps(row) + "\n")
        return path

    def a_row(self, **extra):
        return {"key": "Gift of Battle", "property": "Sells item", "value": "Gift of Battle",
                "group": "acquisition", "source_page": "Battle Master#vendor1",
                "pulled_at": "t", "extra": extra}

    def test_adding_availability_changes_the_hash(self) -> None:
        plain = self.write("a.jsonl", [self.a_row(**{"Has vendor": ["Battle Master"]})])
        marked = self.write("b.jsonl", [self.a_row(**{"Has vendor": ["Battle Master"],
                                                      "Has availability": ["Historical"]})])
        self.assertNotEqual(self.source.content_hash(plain), self.source.content_hash(marked))

    def test_a_changed_price_changes_the_hash(self) -> None:
        cheap = self.write("c.jsonl", [self.a_row(**{"Has item cost": ["100 Badges"]})])
        dear = self.write("d.jsonl", [self.a_row(**{"Has item cost": ["500 Badges"]})])
        self.assertNotEqual(self.source.content_hash(cheap), self.source.content_hash(dear))

    def test_the_same_facts_in_a_different_order_are_not_a_change(self) -> None:
        one = self.write("e.jsonl", [self.a_row(**{"Has vendor": ["A", "B"]})])
        two = self.write("f.jsonl", [self.a_row(**{"Has vendor": ["B", "A"]})])
        self.assertEqual(self.source.content_hash(one), self.source.content_hash(two))

    def test_when_it_was_fetched_is_not_content(self) -> None:
        now = self.write("g.jsonl", [{**self.a_row(), "pulled_at": "2026-01-01"}])
        later = self.write("h.jsonl", [{**self.a_row(), "pulled_at": "2026-09-11"}])
        self.assertEqual(self.source.content_hash(now), self.source.content_hash(later))
