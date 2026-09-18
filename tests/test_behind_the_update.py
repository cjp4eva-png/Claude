"""(2) "Behind the update" means build-change sources only.

On 15 September the health window's reference row read "41 of 45 current · 3
still from before the update", and the three were the gem store, the wardrobe
and gw2efficiency's legendary list.  The gem store rotates on a daily clock and
the wardrobe is a file on the NAS read every thirty days: neither has ever
cared what ArenaNet shipped, so neither was ever going to catch up, and the row
would have carried that sentence for ever.

``ReferenceStore.behind_the_update`` already asked the right question.  The
health file did not: it listed every source whose recorded build differed from
the current one, whatever its clock was.

(5) And the holdback word: the watch form's note said "everything you hold",
which is a different number the moment a holdback is set.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import unittest
from pathlib import Path

from tests.compass_support import FakeClock, make_settings, temp_root

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


class Quiet:
    def info(self, *a, **k) -> None: pass
    def debug(self, *a, **k) -> None: pass
    def warning(self, *a, **k) -> None: pass
    def error(self, *a, **k) -> None: pass


class Source:
    """The two shapes that matter: one that follows the build and one that does not."""

    kind = "web"
    group = "web"
    confidence = "confirmed"
    live_filename = "rows.jsonl"
    default_auto_adopt = True

    def __init__(self, name: str, *, follows: bool) -> None:
        self.name = name
        self.description = name
        self.refresh_on_game_build = follows


class Store:
    """Just enough of a ReferenceStore for the job to learn from."""

    def __init__(self, sources: dict) -> None:
        self.sources = sources
        self.game_build = 207032
        self.on_step = None

    def follows_the_build(self, name: str) -> bool:
        source = self.sources.get(name)
        return bool(source is not None and (source.refresh_on_game_build or source.kind == "arenanet"))

    def note_game_build(self, build):            # noqa: ARG002
        return False

    def behind_the_update(self):
        return []

    def what_is_due(self, *a, **k):              # noqa: ARG002
        return []


#: His three, as the manifest had them on 15 September: one whose clock includes
#: the build change, two that have never heard of it.
SOURCES = {"api-items": Source("api-items", follows=True),
           "gw2efficiency-legendaries": Source("gw2efficiency-legendaries", follows=True),
           "gemstore": Source("gemstore", follows=False),
           "wardrobe": Source("wardrobe", follows=False)}


def a_manifest(root: Path, builds: dict[str, int], current: int) -> None:
    """A manifest with each source's recorded build, and the game's."""
    from compass.manifest import MANIFEST_FILENAME

    path = Path(root) / "reference" / MANIFEST_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "game_build": current,
        "sources": {name: {"name": name, "status": "current", "game_build": build,
                           "fetched_at": "2026-09-15T12:00:00+00:00",
                           "last_verified": "2026-09-15T12:00:00+00:00"}
                    for name, build in builds.items()},
    }, indent=1), encoding="utf-8")


class WhatIsBehindTheUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 0, tzinfo=_dt.timezone.utc))
        # His case exactly: the game moved to 207032; four sources still say
        # 205780; two of them follow the build and two do not.
        a_manifest(self.root, {"api-items": 207032, "gw2efficiency-legendaries": 205780,
                               "gemstore": 205780, "wardrobe": 205780}, 207032)

    def job(self):                               # type: ignore[no-untyped-def]
        from compass.refresh import RefreshJob

        job = RefreshJob(self.settings, clock=self.clock, logger=Quiet(),
                         store_provider=lambda: Store(SOURCES), build_provider=lambda: 207032)
        return job

    def test_a_clock_only_source_on_an_old_build_is_not_behind(self) -> None:
        """The block's own truth."""
        job = self.job()
        job.check()
        behind = job.health_payload()["behind_the_update"]
        self.assertNotIn("gemstore", behind, "a daily clock has never heard of a game update")
        self.assertNotIn("wardrobe", behind, "a file on the NAS read every thirty days, likewise")

    def test_a_build_bound_source_on_an_old_build_is(self) -> None:
        job = self.job()
        job.check()
        self.assertEqual(["gw2efficiency-legendaries"], job.health_payload()["behind_the_update"])

    def test_one_already_on_the_current_build_is_not(self) -> None:
        job = self.job()
        job.check()
        self.assertNotIn("api-items", job.health_payload()["behind_the_update"])

    def test_with_everything_caught_up_nothing_is_behind(self) -> None:
        a_manifest(self.root, {"api-items": 207032, "gw2efficiency-legendaries": 207032,
                               "gemstore": 205780, "wardrobe": 205780}, 207032)
        job = self.job()
        job.check()
        self.assertEqual([], job.health_payload()["behind_the_update"])

    def test_before_the_first_pass_it_says_nothing_rather_than_the_wrong_thing(self) -> None:
        """Only the store knows which clocks include the build, and the health
        file is written a minute at a time by a thread that must not build one."""
        job = self.job()
        self.assertIsNone(job.follows_the_build)
        self.assertEqual([], job.health_payload()["behind_the_update"])

    def test_the_store_is_still_the_one_that_knows(self) -> None:
        job = self.job()
        job.check()
        self.assertEqual({"api-items", "gw2efficiency-legendaries"}, job.follows_the_build)


class TheReferenceRowTests(unittest.TestCase):
    """What the health window draws from it."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.now = _dt.datetime(2026, 9, 15, 17, 0, tzinfo=_dt.timezone.utc)
        a_manifest(self.root, {f"source-{n}": 207032 for n in range(45)}, 207032)

    def cell(self, behind: list[str]):           # type: ignore[no-untyped-def]
        from compass.health import _reference_cell

        return _reference_cell(self.settings, self.now, {"behind_the_update": behind})

    def test_with_nothing_build_bound_behind_it_counts_them_all_current(self) -> None:
        self.assertEqual("45 of 45 current", self.cell([]).value)

    def test_and_names_the_count_only_for_the_ones_that_really_are(self) -> None:
        # A dataset that is in the manifest: one behind is one fewer current,
        # taken away once (correction 12 section 2).
        said = self.cell(["source-3"]).value
        self.assertEqual("44 of 45 current · 1 still from before the update", said)

    def test_a_failed_one_is_not_taken_away_twice(self) -> None:
        """The audit's pass 1: three datasets stale after failing, and behind.

        They are already out of the current count; the window used to take them
        away again and said 39 of 45 when 42 were current.
        """
        from compass.manifest import Manifest, MANIFEST_FILENAME

        manifest = Manifest.load(self.root / "reference" / MANIFEST_FILENAME)
        for name in ("source-1", "source-2", "source-3"):
            manifest.sources[name].status = "stale"
        manifest.save()
        said = self.cell(["source-1", "source-2", "source-3"]).value
        self.assertEqual("42 of 45 current · 3 still from before the update", said)

    def test_it_takes_the_list_from_the_refresh_job_and_does_not_work_it_out(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "health.py").read_text(
            encoding="utf-8")
        at = said.index("def _reference_cell")
        body = said[at:said.index(chr(10) + "def ", at + 10)]
        self.assertIn('refresh.get("behind_the_update")', body)
        self.assertNotIn("follows_the_build", body, "one place decides this, and it is the job")


class TheHoldbackWordTests(unittest.TestCase):
    """(5) The count is everything held less any holdback, and says so."""

    #: One sentence written over two lines of source; the joins come out before
    #: it is read, so it can be pinned as he reads it.
    JOINS = re.compile(r'"\s*' + chr(10) + r'\s*\+\s*"')

    def said(self) -> str:
        return self.JOINS.sub("", (WEB / "market.js").read_text(encoding="utf-8"))

    def test_the_words(self) -> None:
        """Block 7, section 4 took the count off "everything you hold" altogether:
        while the plans are worked out again the last claims stand, so the note
        says which claims the count is against rather than that there are none."""
        self.assertIn('var COUNT_OLDER = "your safe-to-sell count · from the claims as they were, '
                      'being worked out again";', self.said())
        self.assertIn('var COUNT_NONE = "your projects have not been planned yet, so there is no '
                      'count yet";', self.said())

    def test_it_no_longer_says_everything_you_hold_at_all(self) -> None:
        self.assertNotIn("everything you hold", self.said())

    def test_the_settled_words_are_untouched(self) -> None:
        self.assertIn('var COUNT_IS = "your safe-to-sell count";', self.said())

    def test_the_figure_it_describes_really_takes_the_holdback_off(self) -> None:
        """The words have to be true of the number beside them."""
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        self.assertIn("safe = None if reservations is None else max(0, (held or 0) - reserved - held_back)",
                      said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
