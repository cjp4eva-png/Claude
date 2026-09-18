"""(block 9, section 3) The puller says what it is doing while it starts.

On 18 September the owner powered DEDICATED-PC off and on by mistake.  Every
program came back by itself at 18:46:40-46.  The puller fetched pages until
18:48:33 and then said nothing until 18:56:21 - "gw2app re-read build=207318
pages=74278 ... the game updated; every cached item page is read again, plans
first" - and 18:56:31 "gw2app pages bundled pages=74175 bundles=256 seconds=60".
It was using the processor the whole time.

Its health file still carried the OLD process's 18:45:03 until 18:56:38, so for
ten minutes the health window said "1 problem - gw2.app puller frozen - Alive
since 18:46, but nothing heard since 18:45" and told him to end pythonw.exe PID
25152 in Task Manager.  It was not frozen; it was preparing the re-read and
bundling, silently.  A health row that tells him to kill a working program is
worse than no row.

So: the health file is written when it starts, and kept written through its
start-up work, with a word for each piece of it.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
from pathlib import Path

from gw2api.testing import FakeTransport, Stub

from compass import health as health_module
from compass.gw2app import (BUNDLING, FEEDS, HEALTH_FILENAME, PREPARING_THE_REREAD,
                            READING_THE_CACHE, Gw2AppPuller)

from tests.test_gw2app import prices_body, puller_for
from tests.compass_support import temp_root


class ASlowStartTests(unittest.TestCase):
    """A puller over a cache with a pending re-read and a slow bundler."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.transport = FakeTransport(default=Stub(body={"ok": True}))
        for name, (path, _) in FEEDS.items():
            self.transport.handle(path.split("?")[0], lambda c, name=name: Stub(body={"feed": name}))
        self.transport.handle("/prices?", lambda c: Stub(
            body=prices_body(int(c.url.split("/items/")[1].split("/")[0]))))
        self.transport.handle("/items/", lambda c: Stub(
            body={"item": {"id": int(c.url.split("/items/")[1].split("?")[0])},
                  "acquisitionMethods": [], "usedIn": []}))

    def a_puller(self) -> Gw2AppPuller:
        puller, _clock = puller_for(self.root, self.transport, priority=[5],
                                    tradable=[5, 7], everything=[3, 5, 7])
        return puller

    def health_of(self, puller: Gw2AppPuller) -> dict:
        path = Path(puller.state_dir) / HEALTH_FILENAME
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    # -- what it says, and when ---------------------------------------------

    def test_the_health_file_is_written_before_any_of_the_work(self) -> None:
        """The one on disk is the last process's; this writes its own first."""
        puller = self.a_puller()
        stop = threading.Event()
        stop.set()                                # ends the loop at its first look
        puller.run(stop=stop)
        said = self.health_of(puller)
        self.assertTrue(said.get("written_at"), "a health file of its own")

    def test_and_it_says_what_it_is_doing_while_it_reads_its_cache(self) -> None:
        puller = self.a_puller()
        seen: list[str] = []

        real = puller.build_plan

        def slow_plan():  # noqa: ANN202
            seen.append(str(self.health_of(puller).get("doing") or ""))
            return real()

        puller.build_plan = slow_plan            # type: ignore[method-assign]
        puller._feed_due = lambda name: False    # type: ignore[method-assign]
        puller.next_task()
        self.assertEqual([READING_THE_CACHE], seen,
                         "the word is on disk BEFORE the work, not after it")
        self.assertEqual("", str(self.health_of(puller).get("doing") or ""),
                         "and gone when the work is done")

    def test_and_while_it_prepares_a_re_read(self) -> None:
        puller = self.a_puller()
        seen: list[str] = []
        real = puller._reread_order

        def slow_order(build):  # noqa: ANN001, ANN202
            seen.append(str(self.health_of(puller).get("doing") or ""))
            return real(build)

        puller._reread_order = slow_order        # type: ignore[method-assign]
        puller._done["items"] = {3, 5, 7}
        self.assertTrue(puller.start_reread(207318))
        self.assertEqual(["preparing the re-read for build 207318"], seen)
        self.assertEqual(PREPARING_THE_REREAD.format(build=207318), seen[0])

    def test_and_while_it_bundles_the_pages(self) -> None:
        puller = self.a_puller()
        seen: list[str] = []
        real = puller.packs.save_if_due

        def slow_save(now=None):  # noqa: ANN001, ANN202
            seen.append(str(self.health_of(puller).get("doing") or ""))
            return real(now)

        puller.packs.save_if_due = slow_save     # type: ignore[method-assign]
        puller.packs.due = lambda now=None: True  # type: ignore[method-assign]
        puller._done["items"] = set(range(74175))
        puller.write_health()
        self.assertEqual([BUNDLING.format(pages="74,175")], seen)
        self.assertEqual(["bundling 74,175 pages"], seen)

    def test_a_beat_lands_at_least_every_thirty_seconds_through_slow_work(self) -> None:
        """Half the minute the health window waits before it says frozen."""
        puller = self.a_puller()
        self.assertEqual(30.0, puller.WORKING_BEAT_SECONDS)
        self.assertLess(puller.WORKING_BEAT_SECONDS,
                        health_module.HEARTBEAT_ALLOWANCE.total_seconds(),
                        "a beat must land before the row would call it frozen")

        beats: list[float] = []
        real = puller.write_health

        def note(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
            beats.append(time.monotonic())
            return real(*args, **kwargs)

        puller.write_health = note               # type: ignore[method-assign]
        # The real wall clock, because the heartbeat runs on it: a short beat for
        # the test, and one whole beat of work.
        puller.WORKING_BEAT_SECONDS = 0.05       # type: ignore[misc]
        with puller._beating("reading its cache"):
            time.sleep(0.3)
        self.assertGreaterEqual(len(beats), 3,
                                f"one write before the work and a beat while it runs: {beats}")

    def test_the_beat_never_waits_for_the_bundler_it_is_beating_through(self) -> None:
        """Bundling takes a minute; a heartbeat that saved the lanes too would be
        the silence it is there to prevent."""
        puller = self.a_puller()
        saves: list[str] = []
        puller.packs.save_if_due = lambda now=None: saves.append("packs") or []  # type: ignore[method-assign]
        puller.sources.save_if_due = lambda now=None: saves.append("sources")    # type: ignore[method-assign]
        puller.write_health(save_lanes=False)
        self.assertEqual([], saves)
        puller.write_health()
        self.assertEqual(["sources"], saves, "and the bundler only when it is due")

    def test_the_words_are_the_block_s(self) -> None:
        self.assertEqual("reading its cache", READING_THE_CACHE)
        self.assertEqual("preparing the re-read for build 207318",
                         PREPARING_THE_REREAD.format(build=207318))
        self.assertEqual("bundling 74,175 pages", BUNDLING.format(pages="74,175"))


class WhatTheHealthRowSaysTests(unittest.TestCase):
    """The row says the word, never "frozen", while the health file is fresh."""

    def a_row(self, health: dict, *, quiet_minutes: float = 0.0):  # noqa: ANN201
        import datetime as _dt
        from unittest import mock

        now = _dt.datetime(2026, 9, 18, 18, 50, tzinfo=_dt.timezone.utc)
        written = now - _dt.timedelta(minutes=quiet_minutes)
        said = {"written_at": written.isoformat(), "requests": 1200, "queued": 0,
                "cached": {"items": 74175}, "missing": {"item": 41}, **health}
        with mock.patch.object(health_module, "_read_json", return_value=(said, "")), \
                mock.patch.object(health_module, "_running",
                                  return_value=_AliveSince(now - _dt.timedelta(minutes=4))):
            return health_module._puller_row(_Settings(), now)

    def test_a_working_puller_says_what_it_is_doing(self) -> None:
        row = self.a_row({"doing": "preparing the re-read for build 207318"})
        self.assertEqual("working", row.chip.word)
        self.assertEqual("Preparing the re-read for build 207318", row.saying)
        self.assertFalse(row.problem, "and it is not a problem to be acted on")

    def test_and_bundling_says_bundling(self) -> None:
        row = self.a_row({"doing": "bundling 74,175 pages"})
        self.assertEqual("Bundling 74,175 pages", row.saying)
        self.assertEqual("working", row.chip.word)

    def test_frozen_is_for_a_health_file_that_has_gone_stale(self) -> None:
        """The fault of 18 September: the FILE was old, not the program idle."""
        row = self.a_row({"doing": "bundling 74,175 pages"}, quiet_minutes=20)
        self.assertIn("frozen", row.chip.word)
        self.assertTrue(row.problem)

    def test_and_a_puller_with_nothing_to_say_says_what_it_said_before(self) -> None:
        row = self.a_row({"doing": "", "next_check_at": None})
        self.assertEqual("idle", row.chip.word)
        self.assertIn("Everything cached", row.saying)


class _AliveSince:
    def __init__(self, started) -> None:  # noqa: ANN001
        self.started_at = started
        self.memory_mb = 120.0
        self.pid = 25152


class _Settings:
    class storage:                               # noqa: N801 - a stand-in, not a class of ours
        state_directory = "C:/nowhere/state"
        published_directory = ""

    class viewer:                                # noqa: N801
        local_copy_directory = ""


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
