"""(4) The puller re-reads gw2.app after a game update.

Decided on 12 September and never built: gw2.app's item pages are its own
reading of the game's data, so after a patch they say something different.
Nothing in the puller had any notion of a game build.  After the 12:32 update on
15 September its 13:43 idle check re-read no item page at all - 0 since 12:30 -
and the only thing it noticed was that gw2.app was missing forty-one more items
than before (101 to 142).

So: at each idle check it reads the build the refresh job wrote down, and when
that build is not the one it last re-read for, every cached item page goes into
a queue - what his plans need first, then what he holds or watches, then the
rest - worked through at its own lane's pace, resumable across restarts, with
how far it has got in its health file.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path

from compass.gw2app import Gw2AppPuller, LAST_BUILD_FILE

from tests.compass_support import FakeClock, make_settings, temp_root


class Quiet:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, *a, **k) -> None:
        self.lines.append(str(a))

    def debug(self, *a, **k) -> None: pass

    def warning(self, *a, **k) -> None:
        self.lines.append("WARNING " + str(a))

    def error(self, *a, **k) -> None: pass


class FakeHttp:
    """Answers every item page, and remembers the order it was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def get_json(self, url: str, **kwargs):      # noqa: ANN001, ARG002
        self.asked.append(url)
        return {"id": int(url.rsplit("/items/", 1)[1].split("?")[0]), "name": "a thing"}


#: What he has cached: his plans want three of them, he holds two others, and
#: the rest are the long tail.
PLAN = [19721, 19976, 24295]
HELD = [12134, 19700]
REST = [100, 200, 300]
CACHED = PLAN + HELD + REST


def write_build(settings, build: int | None) -> None:  # type: ignore[no-untyped-def]
    path = Path(settings.storage.state_directory).joinpath(*LAST_BUILD_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    if build is None:
        path.write_text("{}", encoding="utf-8")
        return
    path.write_text(json.dumps({"game_build": build, "seen_at": "2026-09-15T16:53:16+00:00"}),
                    encoding="utf-8")


def a_puller(root: Path, clock, http=None, log=None, **over):  # type: ignore[no-untyped-def]
    settings = make_settings(root)
    options = {"item_ids": lambda: CACHED, "tradable_ids": lambda: (),
               "priority_ids": lambda: HELD, "plan_ids": lambda: PLAN}
    options.update(over)
    puller = Gw2AppPuller(settings, http=http or FakeHttp(), clock=clock, logger=log or Quiet(),
                          **options)
    # Every feed already fetched, so none is due: the feeds come first of all
    # and are unchanged by any of this.
    from compass.gw2app import FEEDS

    for name in FEEDS:
        puller.feed_path(name).parent.mkdir(parents=True, exist_ok=True)
        puller.feed_path(name).write_text(
            json.dumps({"fetched_at": clock.now().isoformat(), "data": {}}), encoding="utf-8")
    # Every item already cached: a re-read is about pages he has.
    for item_id in CACHED:
        puller.item_path(item_id).parent.mkdir(parents=True, exist_ok=True)
        puller.item_path(item_id).write_text(
            json.dumps({"fetched_at": clock.now().isoformat(), "data": {"id": item_id}}),
            encoding="utf-8")
    puller._done["items"] = set(CACHED)
    return settings, puller


class TheBuildItLastReadForTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 43, tzinfo=_dt.timezone.utc))
        self.settings, self.puller = a_puller(self.root, self.clock)

    def test_it_reads_the_build_the_refresh_job_wrote_down(self) -> None:
        self.assertIsNone(self.puller.last_build_seen(), "nothing written yet")
        write_build(self.settings, 207032)
        self.assertEqual(207032, self.puller.last_build_seen())

    def test_a_file_it_cannot_read_is_no_build(self) -> None:
        path = Path(self.settings.storage.state_directory).joinpath(*LAST_BUILD_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{", encoding="utf-8")
        self.assertIsNone(self.puller.last_build_seen())

    def test_with_no_build_written_nothing_is_queued(self) -> None:
        self.assertFalse(self.puller.start_reread())
        self.assertEqual([], self.puller.progress.reread_left)


class TheOrderThePagesAreReadInTests(unittest.TestCase):
    """The block's own truth: plan items first, then held, then the rest."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 43, tzinfo=_dt.timezone.utc))
        self.log = Quiet()
        self.settings, self.puller = a_puller(self.root, self.clock, log=self.log)
        write_build(self.settings, 207032)

    def test_a_build_change_queues_every_cached_page(self) -> None:
        self.assertTrue(self.puller.start_reread())
        self.assertEqual(len(CACHED), self.puller.progress.reread_total)
        self.assertEqual(set(CACHED), set(self.puller.progress.reread_left))

    def test_in_that_order(self) -> None:
        self.puller.start_reread()
        left = self.puller.progress.reread_left
        self.assertEqual(sorted(PLAN), left[:3], "what his plans need")
        self.assertEqual(sorted(HELD), left[3:5], "then what he holds or watches")
        self.assertEqual(sorted(REST), left[5:], "then the rest")

    def test_a_page_he_does_not_have_cached_is_not_re_read(self) -> None:
        """Anything uncached is fetched for the first time by the ordinary queue."""
        self.puller._done["items"] = set(CACHED) - {300}
        self.puller.start_reread()
        self.assertNotIn(300, self.puller.progress.reread_left)

    def test_plans_that_will_not_build_are_not_a_reason_to_skip_it(self) -> None:
        def angry():
            raise RuntimeError("the wiki facts are not loaded")

        _, puller = a_puller(self.root, self.clock, log=self.log, plan_ids=angry)
        puller._done["items"] = set(CACHED)
        self.assertTrue(puller.start_reread(207032))
        self.assertEqual(sorted(HELD), puller.progress.reread_left[:2], "holdings lead instead")
        self.assertTrue(any("could not ask what the plans need" in line for line in self.log.lines))

    def test_it_says_so_in_the_log_with_the_first_three(self) -> None:
        self.puller.start_reread()
        said = " ".join(self.log.lines)
        self.assertIn("gw2app re-read", said)
        self.assertIn("build=207032", said)
        self.assertIn(f"pages={len(CACHED)}", said)
        self.assertIn("plans first", said)


class WorkingThroughTheQueueTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 43, tzinfo=_dt.timezone.utc))
        self.http = FakeHttp()
        self.settings, self.puller = a_puller(self.root, self.clock, http=self.http)
        write_build(self.settings, 207032)
        self.puller.start_reread()

    def test_the_re_read_comes_before_the_ordinary_queue(self) -> None:
        task = self.puller.next_task()
        self.assertEqual("item", task.kind)
        self.assertEqual(str(sorted(PLAN)[0]), task.key)

    def test_the_daily_feeds_still_come_first_of_all(self) -> None:
        """They are unchanged: the block says so, and a feed is a day old at most."""
        from compass.gw2app import FEEDS

        self.assertEqual("item", self.puller.next_task().kind, "no feed is due yet")
        first = next(iter(FEEDS))
        self.puller.feed_path(first).unlink()    # one feed never fetched
        task = self.puller.next_task()
        self.assertEqual("feed", task.kind, "a due feed still leads a re-read")
        self.assertEqual(first, task.key)

    def test_each_page_done_leaves_the_queue_and_is_written_down(self) -> None:
        before = len(self.puller.progress.reread_left)
        self.puller.step()
        self.assertEqual(before - 1, len(self.puller.progress.reread_left))
        saved = json.loads((Path(self.settings.storage.state_directory) / "gw2app" /
                            "progress.json").read_text(encoding="utf-8"))
        self.assertEqual(before - 1, len(saved["reread_left"]))

    def test_it_works_through_all_of_them_in_order(self) -> None:
        for _ in range(len(CACHED)):
            self.puller.step()
        self.assertEqual([], self.puller.progress.reread_left)
        asked = [int(u.rsplit("/items/", 1)[1].split("?")[0]) for u in self.http.asked]
        self.assertEqual(sorted(PLAN) + sorted(HELD) + sorted(REST), asked)

    def test_and_then_records_the_build_as_done(self) -> None:
        for _ in range(len(CACHED)):
            self.puller.step()
        self.assertEqual(207032, self.puller.progress.reread_done_build)
        self.assertFalse(self.puller.start_reread(), "and does not start it again")

    def test_a_page_gw2app_does_not_have_still_leaves_the_queue(self) -> None:
        """A 404 is an answer.  It used to be possible to queue for ever on one."""
        from compass.http import HttpError

        class Gone:
            def get_json(self, url, **kwargs):   # noqa: ANN001, ARG002
                raise HttpError("gone", url=url, status=404)

        self.puller.http = Gone()
        before = len(self.puller.progress.reread_left)
        self.puller.step()
        self.assertEqual(before - 1, len(self.puller.progress.reread_left))


class ItCarriesOnWhereItWasTests(unittest.TestCase):
    """Resumable across restarts: the queue is saved, not rebuilt."""

    def test_a_new_puller_picks_the_queue_up(self) -> None:
        root = temp_root()
        clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 43, tzinfo=_dt.timezone.utc))
        settings, puller = a_puller(root, clock)
        write_build(settings, 207032)
        puller.start_reread()
        for _ in range(3):
            puller.step()
        left = list(puller.progress.reread_left)
        self.assertTrue(left)

        _, again = a_puller(root, clock)
        self.assertEqual(left, again.progress.reread_left)
        self.assertEqual(207032, again.progress.reread_build)
        self.assertFalse(again.start_reread(), "it does not start over")
        self.assertEqual(str(left[0]), again.next_task().key)

    def test_a_second_update_starts_a_new_one(self) -> None:
        root = temp_root()
        clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 43, tzinfo=_dt.timezone.utc))
        settings, puller = a_puller(root, clock)
        write_build(settings, 207032)
        puller.start_reread()
        for _ in range(len(CACHED)):
            puller.step()
        write_build(settings, 207100)
        self.assertTrue(puller.start_reread())
        self.assertEqual(len(CACHED), len(puller.progress.reread_left))


class WhatTheHealthFileAndTheRowSayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 9, 15, 17, 43, tzinfo=_dt.timezone.utc))
        self.settings, self.puller = a_puller(self.root, self.clock)
        write_build(self.settings, 207032)
        self.puller.start_reread()

    def test_the_health_file_says_how_far_through_it_is(self) -> None:
        self.puller.step()
        self.puller.step()
        said = self.puller.health_payload()
        self.assertEqual(f"re-read for build 207032: 2 of {len(CACHED)} pages", said["re_read"])
        self.assertEqual(207032, said["re_read_build"])
        self.assertEqual(len(CACHED) - 2, said["re_read_left"])

    def test_and_says_when_it_is_done(self) -> None:
        for _ in range(len(CACHED)):
            self.puller.step()
        said = self.puller.health_payload()
        self.assertIn("done", said["re_read"])
        self.assertEqual(0, said["re_read_left"])

    def test_before_any_update_it_says_nothing_about_a_re_read(self) -> None:
        _, fresh = a_puller(temp_root(), self.clock)
        self.assertIsNone(fresh.health_payload()["re_read"])

    def test_the_health_windows_puller_row_shows_it(self) -> None:
        from compass.health import _puller_row

        self.puller.step()
        self.write_health_and_pid()
        row = _puller_row(self.settings, self.clock.now())
        self.assertEqual("working", row.chip.word)
        self.assertIn(f"Re-read for build 207032: 1 of {len(CACHED)} pages", row.saying)

    def test_and_says_what_it_finished_when_it_is_done(self) -> None:
        from compass.health import _puller_row

        for _ in range(len(CACHED)):
            self.puller.step()
        self.write_health_and_pid()
        row = _puller_row(self.settings, self.clock.now())
        self.assertEqual("idle", row.chip.word)
        self.assertTrue(any("re-read for build 207032" in note for note in row.notes))

    def write_health_and_pid(self):              # type: ignore[no-untyped-def]
        """The health file as the puller writes it, with the process alive.

        Whether a pid file names a live process is the health window's own
        business and has its own tests; this is about the words on the row.
        """
        import os
        from unittest import mock

        from compass.processes import Running

        self.puller.write_health()
        state = Path(self.settings.storage.state_directory) / "gw2app"
        state.mkdir(parents=True, exist_ok=True)
        (state / "puller.pid").write_text(str(os.getpid()), encoding="utf-8")
        patch = mock.patch("compass.health.look_at",
                           lambda pid: Running(pid=os.getpid(), memory_mb=34.0))
        patch.start()
        self.addCleanup(patch.stop)


class TheIdleCheckStartsItTests(unittest.TestCase):
    def test_the_loop_asks_at_the_idle_check(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "gw2app.py").read_text(
            encoding="utf-8")
        at = said.index("    def run(self")
        body = said[at:said.index(chr(10) + "    # ", at)]
        self.assertIn("if self.start_reread():", body)
        self.assertLess(body.index("start_reread"), body.index("IDLE_SECONDS"),
                        "asked before it settles down to wait an hour")

    def test_the_cli_tells_it_what_the_plans_need(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "cli.py").read_text(
            encoding="utf-8")
        self.assertIn("plan_ids=lambda: sorted(_plan_item_ids(args))", said)
        at = said.index("def _plan_item_ids")
        body = said[at:said.index(chr(10) + "def ", at + 10)]
        self.assertIn("plan_all(", body)
        self.assertNotIn("price_what_the_plans_spend", body,
                         "unpriced on purpose: a puller must not write his currency rates")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
