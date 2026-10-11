"""The words on every PC (block 53, section 5).

The Projects screen's account line read "account read 12 min ago" beside the Refresh control, and "the game's API
updates bags and bank about every 5 minutes" after it.  Now on every PC: "your account as read on <PC> at HH:MM; the
game's API is up to about five minutes behind the game", with the next read's time when one is due ("next read at
HH:MM") - this PC's own next read while a cycle of its own runs, the recording PC's next ten-minute read while it is
still to come, the earlier of the two.  The Refresh control's words are section 2's; nothing else on the screen moves.
Since block 55 (section 2; his 408) the floor goes on: "..., and the bank and material storage can take longer".
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass import own_reads
from compass.account import AccountState
from compass.screens import projects as projects_screen

from tests.compass_support import make_settings, temp_root
from tests.every_pc_support import T0, a_snapshot, a_viewer_window, hhmm, holdings, named, viewer_settings
from tests.test_the_key_in_the_window import GOOD, Base

UTC = _dt.timezone.utc
FLOOR = "the game's API is up to about five minutes behind the game, and the bank and material storage can take longer"


class TheWordsTests(unittest.TestCase):
    def test_the_blocks_sentences(self) -> None:
        self.assertEqual("your account as read on {pc} at {clock}", projects_screen.ACCOUNT_LINE)
        self.assertEqual(", published {clock}", projects_screen.ACCOUNT_PUBLISHED)
        self.assertEqual(FLOOR, projects_screen.ACCOUNT_FLOOR)
        self.assertEqual("next read at {clock}", projects_screen.ACCOUNT_NEXT)
        self.assertEqual("no API key is set on this PC, so it cannot read the account", projects_screen.NO_KEY_HERE)


class AsAViewerTests(Base):
    def setUp(self) -> None:
        super().setUp()
        named(self)
        self.app = a_viewer_window(self, self.root, key=GOOD,
                                   base_url=f"http://127.0.0.1:{self.api.server_address[1]}")

    def test_after_its_own_read_this_pc_and_its_next_read(self) -> None:
        said = self.app.read_account_now()
        read = _dt.datetime.fromisoformat(self.app.graph.account.holdings_at)
        line = self.app.account_read(_dt.datetime.now(tz=UTC))["line"]
        self.assertEqual(said["line"], line)
        self.assertEqual(f"your account as read on CHINO-DESKTOP at {hhmm(read)}; {FLOOR}; next read at "
                         f"{hhmm(read + _dt.timedelta(minutes=10))}", line,
                         "nothing published: its own ten-minute cycle is the next read")

    def test_a_published_read_and_the_recorders_next(self) -> None:
        import json

        from compass.publish import PUBLISHED_FILENAME

        fresh = _dt.datetime.now(tz=UTC).replace(microsecond=0) - _dt.timedelta(minutes=2)
        a_snapshot(Path(self.app.settings.storage.directory) / "market" / "holdings", fresh, holdings(3), name="rec")
        (Path(self.app.settings.storage.published_directory) / PUBLISHED_FILENAME).write_text(json.dumps({
            "parts": {"archive": {"machine": "DEDICATED-PC",
                                  "published_at": (fresh + _dt.timedelta(minutes=1)).isoformat()}}}),
            encoding="utf-8")
        self.app._take_the_account()
        line = self.app.account_read(_dt.datetime.now(tz=UTC))["line"]
        self.assertEqual(f"your account as read on DEDICATED-PC at {hhmm(fresh)}, published "
                         f"{hhmm(fresh + _dt.timedelta(minutes=1))}; {FLOOR}; next read at "
                         f"{hhmm(fresh + _dt.timedelta(minutes=10))}", line)


class AsTheRecordingPcTests(unittest.TestCase):
    def test_its_line_names_itself_and_the_recorders_next_read(self) -> None:
        from compass.graph import Graph
        from compass.server import AppState

        from tests.test_graph import build_world

        named(self, "DEDICATED-PC")
        root = temp_root()
        settings = make_settings(root)
        app = AppState(settings)
        self.addCleanup(app._stop.set)
        ref, market = build_world(root / "world")
        read = _dt.datetime.now(tz=UTC).replace(microsecond=0) - _dt.timedelta(minutes=3)
        a_snapshot(Path(settings.storage.directory) / "market" / "holdings", read, holdings(4), name="rec")
        app.graph = Graph(ref, market, AccountState.load(settings.storage.directory))
        self.assertEqual(f"your account as read on DEDICATED-PC at {hhmm(read)}; {FLOOR}; next read at "
                         f"{hhmm(read + _dt.timedelta(minutes=10))}", app.account_read(_dt.datetime.now(tz=UTC))["line"])
        self.assertIsNone(getattr(app, "own_reads", None), "no reader of its own on the recording PC")

    def test_a_read_older_than_its_cycle_no_next_read_is_said(self) -> None:
        from compass.graph import Graph
        from compass.server import AppState

        from tests.test_graph import build_world

        named(self, "DEDICATED-PC")
        root = temp_root()
        settings = make_settings(root)
        app = AppState(settings)
        self.addCleanup(app._stop.set)
        ref, market = build_world(root / "world")
        read = _dt.datetime.now(tz=UTC).replace(microsecond=0) - _dt.timedelta(minutes=25)
        a_snapshot(Path(settings.storage.directory) / "market" / "holdings", read, holdings(4), name="rec")
        app.graph = Graph(ref, market, AccountState.load(settings.storage.directory))
        self.assertEqual(f"your account as read on DEDICATED-PC at {hhmm(read)}; {FLOOR}",
                         app.account_read(_dt.datetime.now(tz=UTC))["line"])


class TheNextReadOfItsOwnTests(Base):
    def test_while_its_cycle_runs_and_none_when_the_published_read_is_fresh(self) -> None:
        named(self)
        viewer = viewer_settings(self.root / "chino", key=GOOD,
                                 base_url=f"http://127.0.0.1:{self.api.server_address[1]}")
        state = {"now": T0, "published": None, "answering": False}
        reads = own_reads.OwnReads(viewer, "CHINO-DESKTOP", key=lambda: GOOD, game_running=lambda: False,
                                   now=lambda: state["now"],
                                   published=lambda: (state["published"], state["answering"]))
        reads.tick(T0)
        later = T0 + _dt.timedelta(minutes=3)
        self.assertEqual(T0 + _dt.timedelta(minutes=10), reads.next_at(later))
        state.update(published=later, answering=True)
        self.assertIsNone(reads.next_at(later))


class ThePageTests(unittest.TestCase):
    def test_the_projects_screen_draws_the_line_and_nothing_else_moves(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "web" / "projects.js").read_text(encoding="utf-8")
        at = said.index("function renderAccount")
        body = said[at:said.index("function renderPlan", at)]
        self.assertIn('$("plan-account").textContent = a.line ||', body)
        self.assertIn('$("plan-account-note").textContent = "";', body)
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<span id="plan-account"></span>', page)
        self.assertIn('<button type="button" class="btnish" id="plan-refresh">Refresh</button>', page)


if __name__ == "__main__":
    unittest.main()
