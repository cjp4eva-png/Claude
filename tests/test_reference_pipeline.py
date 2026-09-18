"""The refresh pipeline, exercised through a fake source so the guarantees are
tested on their own, independent of any real parser.

Spec §7 cases covered here: 1 (fetch failure keeps the copy and marks stale),
2 (count collapse rejected), 5 (auto-adopt off -> needs_review, live copy
untouched), 9 (adoption interrupted mid-write leaves the live copy valid),
10 (every manifest entry carries source, fetched_at, version, confidence),
12 (every source unreachable -> still runs from what is cached).
"""

from __future__ import annotations

import json
import logging
import unittest
from pathlib import Path
from typing import Any

from gw2api.settings import Settings

from compass.manifest import Manifest
from compass.pipeline import Fetched, ReferenceSource, ReferenceStore, Validation

from tests.compass_support import FakeClock, make_settings, temp_root


class FakeSource(ReferenceSource):
    """A source whose upstream is a dict the test controls."""

    name = "estreya"          # a real, documented name so settings validate
    kind = "test"
    confidence = "curated"
    description = "fake"
    live_filename = "data.json"
    #: What the settings defaults used to supply for this name.  The clocks and
    #: the adopt rule live on the source class now, so the fake carries its own.
    default_cadence_days = 7
    default_auto_adopt = True

    def __init__(self) -> None:
        self.upstream: dict[str, Any] | None = {"version": "1", "rows": list(range(10))}
        self.fail_with: Exception | None = None
        self.crash_after_partial_write = False
        self.fetches = 0
        #: A count of things the source could NOT account for, when a test wants
        #: one.  Left out of the counts entirely unless it is set, so the tests
        #: that assert the whole record_counts dict are untouched.
        self.missing: int | None = None
        #: A count of this source's own that is a note rather than a record - the
        #: shape the legendary list's "on the wiki with no item yet" has.  The
        #: builder is what says which of its counts are notes (block 5, 3).
        self.waiting_on_the_game: int | None = None

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        self.fetches += 1
        if self.fail_with is not None:
            raise self.fail_with
        target = staging / self.live_filename
        if self.crash_after_partial_write:
            target.write_text('{"version": "broken", "rows": [1, 2', encoding="utf-8")
            raise OSError("connection dropped mid-download")
        target.write_text(json.dumps(self.upstream), encoding="utf-8")
        return Fetched(path=target, origin="fake://upstream", upstream_version=str(self.upstream["version"]))

    def validate(self, path: Path) -> Validation:
        data = json.loads(path.read_text(encoding="utf-8"))
        counts = {"rows": len(data["rows"])}
        notes: set[str] = set()
        if self.missing is not None:
            counts["missing"] = self.missing
        if self.waiting_on_the_game is not None:
            counts["on the wiki with no item yet"] = self.waiting_on_the_game
            notes.add("on the wiki with no item yet")
        return Validation(counts=counts, version=str(data.get("version")), notes=notes)

    def diff(self, old: Path, new: Path) -> list[str]:
        a = set(json.loads(old.read_text())["rows"])
        b = set(json.loads(new.read_text())["rows"])
        return [f"rows added: {sorted(b - a)}", f"rows removed: {sorted(a - b)}"]


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock()
        self.source = FakeSource()
        self.log = logging.getLogger("gw2api.reference")

    def store(self, **overrides: Any) -> ReferenceStore:
        settings = make_settings(self.root, **overrides)
        return ReferenceStore(settings, [self.source], clock=self.clock, logger=self.log)

    def live(self, store: ReferenceStore) -> Path:
        return store.live_path(self.source)

    # -- first load ---------------------------------------------------------

    def test_first_load_adopts_and_records_provenance(self) -> None:
        store = self.store()
        outcome = store.refresh("estreya")
        self.assertEqual("adopted", outcome.action)
        self.assertTrue(self.live(store).is_file())
        entry = store.manifest.get("estreya")
        assert entry is not None
        self.assertEqual("current", entry.status)
        self.assertEqual("curated", entry.confidence)           # case 10
        self.assertEqual("1", entry.upstream_version)
        self.assertEqual(self.clock.now().isoformat(), entry.fetched_at)
        self.assertTrue(entry.content_hash.startswith("sha256:"))
        self.assertEqual({"rows": 10}, entry.record_counts)
        self.assertEqual("fake://upstream", entry.origin)
        # And it is on disk, not just in memory.
        reloaded = Manifest.load(store.manifest.path)
        self.assertEqual(entry.to_dict(), reloaded.get("estreya").to_dict())

    def test_staging_is_cleaned_up_after_success(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.assertFalse(store.staging_dir("estreya").exists())

    # -- a game update ------------------------------------------------------

    def test_a_build_change_is_written_down_the_moment_it_is_seen(self) -> None:
        # Before anything is refreshed: a window opened mid-refresh has to be
        # able to say "the game updated on Tuesday; this data is from before it".
        store = self.store()
        store.note_game_build(205780)
        store.refresh("estreya")
        self.assertEqual(205780, store.manifest.get("estreya").game_build,
                         "a web source cannot say what build it was taken under; the store can")
        self.assertIsNone(store.manifest.game_update)
        self.assertEqual([], store.behind_the_update())

        self.clock.advance(days=3)
        with self.assertLogs(self.log, level="WARNING"):
            self.assertTrue(store.note_game_build(205900))
        update = store.manifest.game_update
        self.assertEqual({"build": 205900, "previous": 205780}, {k: update[k] for k in ("build", "previous")})
        self.assertEqual(self.clock.now().isoformat(), update["seen_at"])
        self.assertEqual([], store.behind_the_update(),
                         "this source does not follow the build, so it is not behind anything")
        # And it is on disk, for whoever opens the window next.
        from compass.manifest import Manifest
        self.assertEqual(205900, Manifest.load(store.manifest.path).game_build)

    def test_a_source_that_follows_the_build_is_due_when_it_changes(self) -> None:
        self.source.refresh_on_game_build = True
        try:
            store = self.store()
            store.note_game_build(205780)
            store.refresh("estreya")
            due, why = store.is_due("estreya")
            self.assertFalse(due, why)
            store.note_game_build(205900)
            due, why = store.is_due("estreya")
            self.assertTrue(due)
            self.assertIn("game build changed 205780 -> 205900", why)
            self.assertEqual(["estreya"], store.behind_the_update(),
                             "it follows the build, so it is holding data from before the update")
            store.refresh("estreya", force=True)
            self.assertEqual([], store.behind_the_update(), "and adopting clears it")
        finally:
            self.source.refresh_on_game_build = False

    def test_it_is_topped_up_daily_for_the_week_after_an_update(self) -> None:
        # Editors fill a patch in over days, and so does ArenaNet, so a weekly
        # clock would miss most of it; a week later the weekly clock takes over
        # again.  Seven days, one rule, for everything a game update touches -
        # four wiki sources used to carry a fortnight of their own and nothing
        # else had any window at all.
        self.source.refresh_on_game_build = True
        try:
            store = self.store(cadence_days={"estreya": 7})
            store.note_game_build(205780)
            store.refresh("estreya")
            store.note_game_build(205900)
            store.refresh("estreya", force=True)          # catches up on the change

            self.clock.advance(days=0.5)
            due, why = store.is_due("estreya")
            self.assertFalse(due, why)
            self.assertIn("daily while the update is new", why)

            self.clock.advance(days=0.6)
            due, why = store.is_due("estreya")
            self.assertTrue(due, why)
            self.assertIn("daily for the week after the update", why)

            store.refresh("estreya", force=True)
            self.clock.advance(days=8)
            due, why = store.is_due("estreya")
            self.assertTrue(due, why)
            self.assertIn("refreshed every 7", why, "past the week, the weekly clock again")
        finally:
            self.source.refresh_on_game_build = False

    def test_a_source_that_ignores_the_build_keeps_its_own_clock(self) -> None:
        store = self.store(cadence_days={"estreya": 7})
        store.note_game_build(205780)
        store.refresh("estreya")
        store.note_game_build(205900)
        due, why = store.is_due("estreya")
        self.assertFalse(due, why)
        self.assertIn("refreshed every 7", why)

    # -- a look that found nothing is still a look --------------------------

    def test_a_look_that_found_nothing_is_written_down(self) -> None:
        # The job stats the file on the NAS every day and finds it unchanged.
        # Nothing recorded that, so the manifest kept saying "last verified"
        # three days ago and the screen said "overdue" for ever about a file
        # being looked at daily.
        self.source.is_due_looks_upstream = True
        try:
            store = self.store(cadence_days={"estreya": 1})
            store.refresh("estreya")
            self.clock.advance(days=2)
            self.source.is_due = lambda entry, now, s: (False, "the file has not changed")
            outcome = store.refresh("estreya")
            self.assertEqual("not_due", outcome.action)
            entry = store.manifest.get("estreya")
            self.assertEqual(self.clock.now().isoformat(), entry.last_checked)
            self.assertEqual(0.0, entry.age_days(self.clock.now()),
                             "how old it is counts from the look, not the last adoption")
            self.assertFalse(store.overdue(entry, self.clock.now()),
                             "a source looked at within its clock is never overdue")
        finally:
            self.source.is_due_looks_upstream = False
            del self.source.is_due

    def test_the_look_is_written_down_by_the_pass_that_decides(self) -> None:
        # The job only calls refresh() for what it has decided is due, so a
        # source that is looked at and found unchanged never reaches it.  That
        # is the one case the note exists for, so the note goes where the
        # deciding happens.
        self.source.is_due_looks_upstream = True
        try:
            store = self.store(cadence_days={"estreya": 1})
            store.refresh("estreya")
            self.clock.advance(days=2)
            self.source.is_due = lambda entry, now, s: (False, "the file has not changed")
            self.assertEqual([], store.what_is_due(), "nothing is due")
            entry = store.manifest.get("estreya")
            self.assertEqual(self.clock.now().isoformat(), entry.last_checked)
            self.assertFalse(store.overdue(entry, self.clock.now()))
            # And on disk, for the status screen that reads it next.
            from compass.manifest import Manifest
            self.assertEqual(entry.last_checked,
                             Manifest.load(store.manifest.path).get("estreya").last_checked)
        finally:
            self.source.is_due_looks_upstream = False
            del self.source.is_due

    def test_the_calendar_saying_not_yet_is_not_a_look(self) -> None:
        # If it were, a source would reset its own clock every time anybody
        # asked, and would never come due again.
        store = self.store(cadence_days={"estreya": 7})
        store.refresh("estreya")
        first = store.manifest.get("estreya").last_verified
        self.clock.advance(days=3)
        self.assertEqual("not_due", store.refresh("estreya").action)
        self.assertEqual([], store.what_is_due())
        entry = store.manifest.get("estreya")
        self.assertIsNone(entry.last_checked)
        self.assertEqual(first, entry.last_verified)
        self.assertAlmostEqual(3.0, entry.age_days(self.clock.now()), places=3)

    # -- case 1: fetch failure ---------------------------------------------

    def test_fetch_failure_keeps_the_existing_copy_and_marks_stale(self) -> None:
        store = self.store()
        store.refresh("estreya")
        before = self.live(store).read_text()
        self.source.fail_with = ConnectionError("NAS is off")
        with self.assertLogs(self.log, level="WARNING") as captured:
            outcome = store.refresh("estreya", force=True)
        self.assertEqual("failed", outcome.action)
        self.assertEqual(before, self.live(store).read_text(), "the live copy must be untouched")
        entry = store.manifest.get("estreya")
        self.assertEqual("stale", entry.status)
        self.assertIn("NAS is off", entry.failure_reason)
        self.assertTrue(any("NAS is off" in line for line in captured.output), "reason must be logged")

    def test_fetch_failure_with_nothing_loaded_is_failed_not_stale(self) -> None:
        store = self.store()
        self.source.fail_with = FileNotFoundError("no such file")
        outcome = store.refresh("estreya")
        self.assertEqual("failed", outcome.action)
        self.assertEqual("failed", store.manifest.get("estreya").status)
        self.assertFalse(self.live(store).exists())

    # -- case 2: count collapse --------------------------------------------

    def test_a_count_collapse_is_rejected_not_adopted(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.source.upstream = {"version": "2", "rows": [1]}       # 10 -> 1
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("rejected", outcome.action)
        self.assertIn("collapsed", outcome.message)
        self.assertEqual(10, len(json.loads(self.live(store).read_text())["rows"]))
        self.assertEqual("stale", store.manifest.get("estreya").status)
        self.assertEqual({"rows": 10}, store.manifest.get("estreya").record_counts)

    def test_fewer_missing_rows_is_adopted_not_refused(self) -> None:
        """api-skins, refused every hour from 18:32 on 15 September.

        Two skin ids the API had never had data for started resolving, so the
        count of things it could not account for fell from 2 to 0 - the data
        getting better - and the guard read it as the dataset collapsing.
        """
        store = self.store()
        self.source.missing = 2
        store.refresh("estreya")
        self.assertEqual({"rows": 10, "missing": 2}, store.manifest.get("estreya").record_counts)

        self.source.missing = 0
        self.source.upstream = {"version": "2", "rows": list(range(10))}
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("adopted", outcome.action)
        self.assertEqual({"rows": 10, "missing": 0}, store.manifest.get("estreya").record_counts)

    def test_but_the_fall_is_still_shown_in_the_diff(self) -> None:
        """It is a change, and he should see it; it is just not a refusal."""
        store = self.store()
        self.source.missing = 2
        store.refresh("estreya")
        self.source.missing = 0
        self.source.upstream = {"version": "2", "rows": list(range(10))}
        with self.assertLogs(self.log, level="INFO") as captured:
            store.refresh("estreya", force=True)
        self.assertTrue(any("missing: 2 -> 0" in line for line in captured.output),
                        str(captured.output))

    def test_and_a_real_collapse_beside_it_is_still_refused(self) -> None:
        """The guard is not switched off: only the keys that count faults are
        exempt, and the records themselves are still watched."""
        store = self.store()
        self.source.missing = 2
        store.refresh("estreya")
        self.source.missing = 0
        self.source.upstream = {"version": "2", "rows": [1]}       # 10 -> 1
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("rejected", outcome.action)
        self.assertIn("rows 10 -> 1", outcome.message)
        self.assertNotIn("missing", outcome.message)

    def test_a_sub_count_the_builder_calls_a_note_may_fall_to_zero(self) -> None:
        """The legendary list, refused on every pass from 19:23 on 17 September.

        Build 207242 gave the last legendary the wiki listed without a game item
        its item, so "on the wiki with no item yet" rightly fell from 1 to 0 -
        and the guard read a note falling away as the dataset collapsing.  The
        copy in use stayed at build 207177 and the health window said "1 problem"
        until this was fixed.
        """
        store = self.store()
        self.source.waiting_on_the_game = 1
        store.refresh("estreya")
        self.assertEqual({"rows": 10, "on the wiki with no item yet": 1},
                         store.manifest.get("estreya").record_counts)

        self.source.waiting_on_the_game = 0
        self.source.upstream = {"version": "2", "rows": list(range(10))}
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("adopted", outcome.action)
        self.assertEqual({"rows": 10, "on the wiki with no item yet": 0},
                         store.manifest.get("estreya").record_counts)

    def test_and_the_fall_is_written_down_in_the_log_and_the_manifest(self) -> None:
        store = self.store()
        self.source.waiting_on_the_game = 1
        store.refresh("estreya")
        self.source.waiting_on_the_game = 0
        self.source.upstream = {"version": "2", "rows": list(range(10))}
        with self.assertLogs(self.log, level="INFO") as captured:
            store.refresh("estreya", force=True)
        self.assertTrue(any("on the wiki with no item yet 1 -> 0" in line for line in captured.output),
                        str(captured.output))
        notes = store.manifest.get("estreya").notes
        self.assertTrue(any("on the wiki with no item yet 1 -> 0" in note for note in notes), notes)

    def test_but_the_record_count_falling_below_the_threshold_is_still_refused(self) -> None:
        """The guard is not switched off by a note: the records themselves are
        still watched, and a dataset that really collapsed is still refused."""
        store = self.store()
        self.source.waiting_on_the_game = 1
        store.refresh("estreya")
        self.source.waiting_on_the_game = 0
        self.source.upstream = {"version": "2", "rows": [1, 2]}      # 10 -> 2, below 80%
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("rejected", outcome.action)
        self.assertIn("record count collapsed: rows 10 -> 2", outcome.message)
        self.assertNotIn("on the wiki", outcome.message)
        self.assertEqual(10, len(json.loads(self.live(store).read_text())["rows"]),
                         "the copy in use is untouched")

    def test_which_counts_are_faults_rather_than_records(self) -> None:
        from compass.pipeline import NOT_A_COLLAPSE

        self.assertIn("missing", NOT_A_COLLAPSE)
        self.assertIn("invalid", NOT_A_COLLAPSE)
        self.assertNotIn("rows", NOT_A_COLLAPSE)
        self.assertNotIn("records", NOT_A_COLLAPSE)
        self.assertNotIn("with a precursor", NOT_A_COLLAPSE,
                         "fewer precursors found IS a loss and must still refuse")

    def test_a_modest_decrease_within_the_threshold_is_allowed(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.source.upstream = {"version": "2", "rows": list(range(9))}   # 10 -> 9, within 80%
        self.assertEqual("adopted", store.refresh("estreya", force=True).action)

    # -- unchanged -----------------------------------------------------------

    def test_an_identical_upstream_is_reported_unchanged_and_verified(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.clock.advance(days=8)
        outcome = store.refresh("estreya")
        self.assertEqual("unchanged", outcome.action)
        entry = store.manifest.get("estreya")
        self.assertEqual(self.clock.now().isoformat(), entry.last_verified)
        self.assertNotEqual(entry.last_verified, entry.fetched_at, "fetched_at is when the copy arrived")

    # -- planning ------------------------------------------------------------

    def test_not_due_until_the_cadence_has_elapsed(self) -> None:
        store = self.store(cadence_days={"estreya": 7})
        store.refresh("estreya")
        self.clock.advance(days=6)
        self.assertEqual("not_due", store.refresh("estreya").action)
        self.clock.advance(days=2)
        self.assertEqual("unchanged", store.refresh("estreya").action)

    def test_cadence_zero_means_manual_only(self) -> None:
        store = self.store(cadence_days={"estreya": 0})
        store.refresh("estreya")
        self.clock.advance(days=400)
        self.assertEqual("not_due", store.refresh("estreya").action)
        self.assertEqual("unchanged", store.refresh("estreya", force=True).action)

    def test_a_stale_source_is_retried_without_force(self) -> None:
        store = self.store(cadence_days={"estreya": 30})
        store.refresh("estreya")
        self.source.fail_with = OSError("blip")
        store.refresh("estreya", force=True)
        self.source.fail_with = None
        self.assertEqual("unchanged", store.refresh("estreya").action)
        self.assertEqual("current", store.manifest.get("estreya").status)

    # -- case 5: auto-adopt off ----------------------------------------------

    def test_auto_adopt_off_holds_the_update_for_review(self) -> None:
        store = self.store(auto_adopt={"estreya": False})
        store.refresh("estreya")
        before = self.live(store).read_text()
        self.source.upstream = {"version": "2", "rows": list(range(12))}
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("needs_review", outcome.action)
        self.assertEqual(before, self.live(store).read_text(), "live copy untouched")
        entry = store.manifest.get("estreya")
        self.assertEqual("needs_review", entry.status)
        self.assertEqual({"rows": 12}, entry.pending["record_counts"])
        self.assertEqual("2", entry.pending["upstream_version"])
        self.assertTrue((store.root / entry.pending["file"]).is_file())
        self.assertIn("rows: 10 -> 12", entry.pending["changes"])
        self.assertIn("rows added: [10, 11]", entry.pending["changes"])

    def test_adopting_a_held_update_puts_it_in_use(self) -> None:
        store = self.store(auto_adopt={"estreya": False})
        store.refresh("estreya")
        self.source.upstream = {"version": "2", "rows": list(range(12))}
        store.refresh("estreya", force=True)
        outcome = store.adopt_pending("estreya")
        self.assertEqual("adopted", outcome.action)
        self.assertEqual(12, len(json.loads(self.live(store).read_text())["rows"]))
        entry = store.manifest.get("estreya")
        self.assertEqual("current", entry.status)
        self.assertIsNone(entry.pending)
        self.assertEqual("2", entry.upstream_version)
        self.assertEqual({"rows": 12}, entry.record_counts)

    def test_rejecting_a_held_update_keeps_the_current_copy(self) -> None:
        store = self.store(auto_adopt={"estreya": False})
        store.refresh("estreya")
        self.source.upstream = {"version": "2", "rows": list(range(12))}
        store.refresh("estreya", force=True)
        pending_file = store.root / store.manifest.get("estreya").pending["file"]
        outcome = store.reject_pending("estreya")
        self.assertEqual("unchanged", outcome.action)
        self.assertFalse(pending_file.exists())
        entry = store.manifest.get("estreya")
        self.assertEqual("current", entry.status)
        self.assertEqual("1", entry.upstream_version)

    def test_first_load_does_not_need_review_even_with_auto_adopt_off(self) -> None:
        # There is nothing to compare against, and nothing loaded is worse.
        store = self.store(auto_adopt={"estreya": False})
        self.assertEqual("adopted", store.refresh("estreya").action)

    def test_a_held_update_is_dropped_when_upstream_reverts(self) -> None:
        store = self.store(auto_adopt={"estreya": False})
        store.refresh("estreya")
        original = dict(self.source.upstream)
        self.source.upstream = {"version": "2", "rows": list(range(12))}
        store.refresh("estreya", force=True)
        self.source.upstream = original
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("unchanged", outcome.action)
        self.assertIsNone(store.manifest.get("estreya").pending)
        self.assertEqual("current", store.manifest.get("estreya").status)

    # -- case 9: atomicity -----------------------------------------------------

    def test_a_crash_mid_fetch_leaves_the_live_copy_valid(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.source.crash_after_partial_write = True
        outcome = store.refresh("estreya", force=True)
        self.assertEqual("failed", outcome.action)
        json.loads(self.live(store).read_text())        # still parses
        self.assertEqual("stale", store.manifest.get("estreya").status)
        # Staging is kept so a resumable source can continue; the next good
        # fetch overwrites it and clears it.
        self.source.crash_after_partial_write = False
        self.assertEqual("unchanged", store.refresh("estreya", force=True).action)
        self.assertFalse(store.staging_dir("estreya").exists())

    def test_the_live_copy_is_never_written_in_place(self) -> None:
        store = self.store()
        store.refresh("estreya")
        first = self.live(store).stat().st_ino, self.live(store).stat().st_mtime_ns
        self.source.upstream = {"version": "2", "rows": list(range(11))}
        store.refresh("estreya", force=True)
        # The file was replaced, not appended to or truncated.
        self.assertEqual(11, len(json.loads(self.live(store).read_text())["rows"]))
        self.assertNotEqual(first[1], self.live(store).stat().st_mtime_ns)

    # -- case 12: everything unreachable -------------------------------------

    def test_status_still_works_when_every_source_is_unreachable(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.source.fail_with = ConnectionError("no network")
        store.refresh("estreya", force=True)
        rows = store.status_rows()
        self.assertEqual(1, len(rows))
        self.assertEqual("stale", rows[0]["status"])
        self.assertTrue(rows[0]["file_present"])
        self.assertEqual({"rows": 10}, rows[0]["record_counts"])
        self.assertIn("no network", rows[0]["failure_reason"])

    def test_status_reports_never_loaded_sources_distinctly(self) -> None:
        rows = self.store().status_rows()
        self.assertEqual("never loaded", rows[0]["status"])
        self.assertFalse(rows[0]["file_present"])

    def test_status_flags_overdue_sources(self) -> None:
        store = self.store(cadence_days={"estreya": 7})
        store.refresh("estreya")
        self.assertFalse(store.status_rows()[0]["overdue"])
        self.clock.advance(days=8)
        self.assertTrue(store.status_rows()[0]["overdue"])

    # -- manifest ----------------------------------------------------------------

    def test_a_cut_manifest_is_read_from_its_last_good_copy(self) -> None:
        """(C12.3) Not "rename it aside and run refresh --force": the copy kept at every save."""
        store = self.store()
        store.refresh("estreya")
        store.manifest.path.write_text("{ not json", encoding="utf-8")
        again = self.store()
        self.assertEqual("current", again.manifest.get("estreya").status)
        self.assertIn("the reference manifest is unreadable since", again.manifest.problem)
        self.assertIn("the copy from", again.manifest.problem)

    def test_a_cut_manifest_with_no_whole_copy_is_an_error_without_the_old_remedy(self) -> None:
        store = self.store()
        store.refresh("estreya")
        store.manifest.path.write_text("{ not json", encoding="utf-8")
        store.manifest.path.with_name("manifest.json.last-good").unlink()
        from compass.manifest import ManifestError
        with self.assertRaises(ManifestError) as caught:
            self.store()
        self.assertNotIn("refresh --force", str(caught.exception))
        self.assertIn("no whole copy", str(caught.exception))

    def test_unknown_source_names_are_refused_with_the_valid_list(self) -> None:
        from compass.pipeline import RefreshError
        with self.assertRaises(RefreshError) as caught:
            self.store().refresh("nonsense")
        self.assertIn("estreya", str(caught.exception))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
