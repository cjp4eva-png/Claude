"""A PC on its own keeps its plans current (block 53, section 4).

When the NAS or DEDICATED-PC could not be reached (he is away with the laptop), a viewer's holdings stayed at the last
published read until the NAS was back: its own reads ran only while the game ran here (every five minutes, and a
minute after a drop).  Now a window with a key also reads its own account every ten minutes - the recorder's cycle -
whenever the published read it can see is older than ten minutes or the NAS does not answer, whether the game runs or
not; never two readers at once on one PC; never on the recording PC, whose recorder reads there.  The health page's
row for that PC's window says "reads its own account every 10 min" while it does.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import own_reads

from tests.compass_support import make_settings, temp_root
from tests.every_pc_support import T0, named, viewer_settings
from tests.test_the_key_in_the_window import GOOD, Base, ScratchApi

UTC = _dt.timezone.utc


class TheTenMinuteCycleTests(Base):
    def setUp(self) -> None:
        super().setUp()
        named(self)
        self.viewer = viewer_settings(self.root / "chino", key=GOOD,
                                      base_url=f"http://127.0.0.1:{self.api.server_address[1]}")
        self.now = T0
        self.game = False
        self.published_at: _dt.datetime | None = T0 - _dt.timedelta(minutes=11)
        self.answering = True

    def reads(self, *, key: str | None = GOOD) -> own_reads.OwnReads:
        return own_reads.OwnReads(self.viewer, "CHINO-DESKTOP", key=lambda: key, game_running=lambda: self.game,
                                  now=lambda: self.now, published=lambda: (self.published_at, self.answering))

    def at(self, minutes: float) -> _dt.datetime:
        self.now = T0 + _dt.timedelta(minutes=minutes)
        return self.now

    def test_the_nas_away_a_read_every_ten_minutes(self) -> None:
        self.answering = False
        reads = self.reads()
        taken = [(m, said["why"]) for m in (0, 4, 9.9, 10, 15, 20) for said in [reads.tick(self.at(m))] if said]
        self.assertEqual([(0, own_reads.NAS_AWAY), (10, own_reads.NAS_AWAY), (20, own_reads.NAS_AWAY)], taken)
        self.assertEqual(3, len(list((reads.root / "holdings").rglob("*.jsonl.gz"))),
                         "each read in the recorder's shape, under this PC's own store")

    def test_the_published_read_old_a_read_and_fresh_none(self) -> None:
        reads = self.reads()
        self.assertEqual(own_reads.PUBLISHED_OLD, reads.tick(self.at(0))["why"])
        self.published_at = self.at(12) - _dt.timedelta(minutes=2)
        self.assertIsNone(reads.tick(self.at(12)), "the published read is two minutes old: no read of its own")
        self.published_at = self.at(30) - _dt.timedelta(minutes=10, seconds=30)
        self.assertEqual(own_reads.PUBLISHED_OLD, reads.tick(self.at(30))["why"])

    def test_no_published_read_at_all_is_an_old_one(self) -> None:
        self.published_at = None
        self.assertEqual(own_reads.PUBLISHED_OLD, self.reads().tick(self.at(0))["why"])

    def test_never_without_a_key(self) -> None:
        self.answering = False
        self.assertIsNone(self.reads(key=None).tick(self.at(0)))
        self.assertEqual([], [p for p in ScratchApi.asked if p != "/v2/build"])

    def test_while_the_game_runs_every_five_minutes_as_before(self) -> None:
        self.game = True
        self.published_at = T0
        reads = self.reads()
        taken = [(m, said["why"]) for m in (0, 4, 5, 9) for said in [reads.tick(self.at(m))] if said]
        self.assertEqual([(0, own_reads.EVERY_FIVE), (5, own_reads.EVERY_FIVE)], taken)

    def test_a_look_that_fails_is_a_nas_that_does_not_answer(self) -> None:
        def broken() -> tuple:
            raise OSError("the share did not answer")

        reads = own_reads.OwnReads(self.viewer, "CHINO-DESKTOP", key=lambda: GOOD, game_running=lambda: False,
                                   now=lambda: self.now, published=broken)
        self.assertEqual(own_reads.NAS_AWAY, reads.due(self.at(0)))


class TheWindowsCycleTests(unittest.TestCase):
    def test_a_viewers_window_reads_on_the_published_read_and_the_nas(self) -> None:
        from compass.server import AppState

        from tests.every_pc_support import a_snapshot, holdings

        named(self)
        app = AppState(viewer_settings(temp_root(), key=None))
        self.addCleanup(app._stop.set)
        reader = app.own_reader()
        self.assertEqual(app.published_read, reader.published)
        at, answering = app.published_read()
        self.assertEqual((None, True), (at, answering), "nothing published yet; the mirror folder answers")
        now = _dt.datetime.now(tz=UTC).replace(microsecond=0)
        a_snapshot(Path(app.settings.storage.directory) / "market" / "holdings", now, holdings(1), name="rec")
        self.assertEqual(now, app.published_read()[0])

    def test_the_recording_pcs_window_adds_no_cycle(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        at = said.index("            if self.reads_copy:\n                # The owner's files are taken by the copy's")
        self.assertIn("self.start_own_reads()", said[at:at + 800], "started on a PC that only views")
        self.assertIsNone(own_reads.own_account_root(make_settings(temp_root())))


class TheHealthRowTests(unittest.TestCase):
    def test_the_words_while_it_reads_on_its_own_cycle(self) -> None:
        last = {"at": T0.isoformat(), "ok": True, "why": own_reads.PUBLISHED_OLD}
        self.assertEqual("reads its own account every 10 min",
                         own_reads.cycle_words(last, T0 + _dt.timedelta(minutes=9)))
        self.assertEqual("reads its own account every 10 min",
                         own_reads.cycle_words({**last, "why": own_reads.NAS_AWAY}, T0 + _dt.timedelta(minutes=9)))
        self.assertEqual("", own_reads.cycle_words({**last, "why": own_reads.EVERY_FIVE}, T0))
        self.assertEqual("", own_reads.cycle_words({**last, "why": own_reads.PRESSED}, T0))
        self.assertEqual("", own_reads.cycle_words(last, T0 + _dt.timedelta(minutes=40)), "it stopped")

    def test_the_windows_row_on_its_health_page(self) -> None:
        from compass import health

        named(self)
        settings = viewer_settings(temp_root(), key=GOOD)
        now = _dt.datetime.now(tz=UTC)
        beat = Path(settings.storage.state_directory) / "window" / health.WINDOW_BEAT
        beat.parent.mkdir(parents=True)

        def row(why: str) -> health.Row:
            beat.write_text(json.dumps({"written_at": now.isoformat(), "machine": "CHINO-DESKTOP",
                                        "read_mirror_at": now.isoformat(), "commit": "abc1234",
                                        "started_at": now.isoformat(),
                                        "own_reads": {"at": now.isoformat(), "ok": True, "why": why}}),
                            encoding="utf-8")
            return health._own_window_row(settings, now)

        self.assertEqual("reads its own account every 10 min", row(own_reads.PUBLISHED_OLD).notes[0])
        self.assertNotIn("reads its own account every 10 min", row(own_reads.EVERY_FIVE).notes)

    def test_the_heartbeat_carries_its_own_reads_on_every_viewer(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(encoding="utf-8")
        at = said.index("    def beat(self) -> None:")
        self.assertIn("if self.reads_copy or self.viewer:", said[at:said.index("\n    def ", at + 10)])


if __name__ == "__main__":
    unittest.main()
