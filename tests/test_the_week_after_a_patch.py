"""(9.3) A week of daily refreshes after a patch.

The game is patched and then filled in over the days that follow: the wiki's
pages by people, ArenaNet's own lists by ArenaNet.  At 17:5x on 15 September the
legendaryarmory endpoint still answered with the 205 entries it had before the
patch while the wiki's weapon table already carried Wages of Stars.  Compass saw
the build change - the recorder asks every minute, the refresh job every hour -
and topped up at the change and then weekly.  What was missing was the days in
between: four wiki sources had a fortnight of daily refreshes of their own and
nothing else had any.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.pipeline import DAILY_AFTER_A_BUILD_CHANGE_DAYS, ReferenceStore
from compass.refresh import daily_words

from tests.compass_support import FakeClock, make_settings, temp_root

PATCH = _dt.datetime(2026, 9, 15, 16, 32, 45, tzinfo=_dt.timezone.utc)


class Source:
    """One dataset, with or without a clock that includes the build change."""

    kind = "web"
    group = "web"
    confidence = "confirmed"
    live_filename = "rows.jsonl"
    default_cadence_days = 7
    default_auto_adopt = True
    is_due_looks_upstream = False
    #: This stand-in lists what the store reads off a source, so it carries
    #: these two the way the real base class does: nothing here is built out of
    #: local data, so there is no builder to have changed.
    builder_version = 0
    builds_from_local_data = False

    def __init__(self, name: str, *, follows: bool) -> None:
        self.name = name
        self.description = name
        self.refresh_on_game_build = follows

    def is_due(self, entry, now, store):         # noqa: ANN001, ARG002
        return None


class ApiSource(Source):
    """An ArenaNet dataset: it answers for itself, and says "unchanged"."""

    kind = "arenanet"
    group = "api"
    is_due_looks_upstream = True

    def is_due(self, entry, now, store):         # noqa: ANN001, ARG002
        if entry is None or not entry.has_copy or entry.status in ("stale", "failed"):
            return None
        if entry.game_build != store.game_build:
            return True, f"game build changed {entry.game_build} -> {store.game_build}"
        return None if store.cadence_days(self.name) > 0 else (False, "game build unchanged")


def a_store(root: Path, clock, sources, *, build: int = 207032, seen: str = PATCH.isoformat(),
            entry_build: int | None = None):
    """A store with a manifest that has just seen a game update.

    ``entry_build`` is what the copies on disk were taken under, for the case
    where the game has moved on again since.
    """
    from compass.manifest import MANIFEST_FILENAME

    path = Path(root) / "reference" / MANIFEST_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "game_build": build,
        "game_update": {"build": build, "previous": 205780, "seen_at": seen},
        "sources": {s.name: {"name": s.name, "status": "current",
                             "game_build": entry_build if entry_build is not None else build,
                             "file": f"{s.name}/{s.live_filename}",
                             "fetched_at": PATCH.isoformat(),
                             "last_verified": PATCH.isoformat()} for s in sources},
    }, indent=1), encoding="utf-8")
    store = ReferenceStore(make_settings(root), sources, clock=clock)
    store.game_build = build
    return store


class TheWeekOfDailyRefreshesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.wiki = Source("wiki-requirements", follows=True)
        self.api = ApiSource("api-items", follows=False)
        self.clock = FakeClock(PATCH)
        self.store = a_store(self.root, self.clock, [self.wiki, self.api])

    def due(self, name: str, days: float) -> tuple[bool, str]:
        due, why, _ = self.store.decide(name, PATCH + _dt.timedelta(days=days))
        return due, why

    def test_it_is_seven_days(self) -> None:
        self.assertEqual(7.0, DAILY_AFTER_A_BUILD_CHANGE_DAYS)

    def test_a_wiki_source_is_due_again_a_day_after_the_patch(self) -> None:
        due, why = self.due("wiki-requirements", 1.1)
        self.assertTrue(due, why)
        self.assertIn("daily for the week after the update", why)

    def test_and_an_api_list_is_too(self) -> None:
        """The block's own point: the API's lists are filled in over the days
        after a patch exactly as the wiki's pages are, and nothing read them
        again until their weekly clock came round."""
        due, why = self.due("api-items", 1.1)
        self.assertTrue(due, why)
        self.assertIn("daily for the week after the update", why)

    def test_within_the_same_day_it_is_not(self) -> None:
        due, why = self.due("wiki-requirements", 0.5)
        self.assertFalse(due)
        self.assertIn("while the update is new", why)
        self.assertIn("12 h ago", why)

    def test_and_after_the_seven_days_the_ordinary_clock_is_back(self) -> None:
        """The block's own truth: eight days on, the ordinary clock again."""
        due, why = self.due("wiki-requirements", 8)
        self.assertTrue(due, why)
        self.assertIn("refreshed every 7", why)
        self.assertNotIn("after the update", why)

    def test_a_source_a_patch_does_not_touch_is_left_alone_throughout(self) -> None:
        clock = FakeClock(PATCH)
        gemstore = Source("gemstore", follows=False)
        store = a_store(temp_root(), clock, [gemstore])
        due, why, _ = store.decide("gemstore", PATCH + _dt.timedelta(days=1.1))
        self.assertFalse(due, why)
        self.assertIn("refreshed every 7", why)

    def test_with_no_update_on_record_nothing_changes(self) -> None:
        store = a_store(temp_root(), FakeClock(PATCH), [Source("wiki-events", follows=True)],
                        seen="")
        self.assertIsNone(store.days_left_of_the_week(PATCH + _dt.timedelta(days=1.1)))
        due, why, _ = store.decide("wiki-events", PATCH + _dt.timedelta(days=1.1))
        self.assertFalse(due, why)

    def test_a_source_that_says_it_is_due_for_a_better_reason_keeps_it(self) -> None:
        """"the game build changed" says more than "the week after the update"."""
        store = a_store(self.root, self.clock, [self.wiki, self.api], build=207100,
                        entry_build=207032)
        due, why, _ = store.decide("api-items", PATCH + _dt.timedelta(days=1.1))
        self.assertTrue(due)
        self.assertIn("game build changed", why)

    def test_how_much_of_the_week_is_left(self) -> None:
        self.assertAlmostEqual(6.0, self.store.days_left_of_the_week(PATCH + _dt.timedelta(days=1)),
                               places=3)
        self.assertIsNone(self.store.days_left_of_the_week(PATCH + _dt.timedelta(days=7.1)))

    def test_when_the_ordinary_clocks_resume(self) -> None:
        until = self.store.daily_until(PATCH + _dt.timedelta(days=1))
        self.assertEqual(PATCH + _dt.timedelta(days=7), until)
        self.assertIsNone(self.store.daily_until(PATCH + _dt.timedelta(days=8)))

    def test_no_source_carries_a_window_of_its_own_any_more(self) -> None:
        """One rule, one number.  Four wiki sources had a fortnight and nothing
        else had anything."""
        folder = Path(__file__).resolve().parent.parent / "compass"
        offenders = [p.name for p in folder.rglob("*.py")
                     if "daily_for_days_after_a_build_change" in p.read_text(encoding="utf-8")]
        self.assertEqual([], offenders)


class TheWordsWhileItLastsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        a_store(self.root, FakeClock(PATCH), [Source("wiki-events", follows=True)])

    def test_the_sentence(self) -> None:
        said = daily_words(self.settings, now=PATCH + _dt.timedelta(days=1))
        self.assertEqual("daily until 22 September, after the update of the 15th", said)

    def test_and_nothing_at_all_once_the_week_is_over(self) -> None:
        self.assertEqual("", daily_words(self.settings, now=PATCH + _dt.timedelta(days=7.1)))

    def test_nor_with_no_update_on_record(self) -> None:
        a_store(self.root, FakeClock(PATCH), [Source("wiki-events", follows=True)], seen="")
        self.assertEqual("", daily_words(self.settings, now=PATCH + _dt.timedelta(days=1)))

    def test_a_folder_it_cannot_read_says_nothing(self) -> None:
        self.assertEqual("", daily_words(make_settings(temp_root() / "nowhere")))

    def test_status_prints_it(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "cli.py").read_text(
            encoding="utf-8")
        self.assertIn('print(f"  after a game update    {said}")', said)

    def test_and_so_does_the_health_windows_reference_row(self) -> None:
        from compass.health import _reference_cell

        cell = _reference_cell(self.settings, PATCH + _dt.timedelta(days=1),
                               {"behind_the_update": []})
        self.assertIn("daily until 22 September, after the update of the 15th", cell.detail)

    def test_and_says_nothing_there_once_the_week_is_over(self) -> None:
        from compass.health import _reference_cell

        cell = _reference_cell(self.settings, PATCH + _dt.timedelta(days=8),
                               {"behind_the_update": []})
        self.assertNotIn("daily until", cell.detail)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
