"""No sound after the game closes (block 36, section 2; the check of cef1e4f, Finding 2; his 43).

The check closed a made game at 03:11:39 and at 03:19:27 - 7 min 48 s later - a watch that turned met SOUNDED on the
playing PC's window: "the game runs here" was the window's own MumbleLink reader, asked only when a screen or a watch
asks, and a tick that differs from the one remembered from its last look counted as the game moving - the closed
game's frozen block always differs from a tick seen minutes ago.  Now:

(a) the watch's sound asks the window's own game session (``game_runs_here`` = ``_game_runs_here``, the test the drop
    alerts use): open while the game's block ticks here, closed when the game's process is gone or the block has not
    ticked for 30 s - kept every second by the sender;
(b) the reader itself is honest after a pause: a look that has never looked, or last looked ``STOPPED_SECONDS`` or
    more ago, reads the block again a tenth of a second later, and the game is moving only if the tick moved.
"""

from __future__ import annotations

import datetime as dt
import mmap
import os
import struct
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import conditions as c
from compass.maps import mumble
from tests.compass_support import make_settings, temp_root
from tests.test_the_games_own_position import AFakeMapping, a_block, a_ticking_game
from tests.test_the_watches_in_plain_words import ECTO, READ, Price, an_open_session

NOW = dt.datetime(2026, 9, 30, 3, 11, 39, tzinfo=dt.timezone.utc)


class TheReaderAfterAPause(unittest.TestCase):
    def reader(self, blocks: list, *, running: bool) -> mumble.Reader:
        self.clock = [NOW]
        return mumble.Reader(now=lambda: self.clock[0], open_it=lambda tag: AFakeMapping(blocks), machine="B36-PC",
                             pause=a_ticking_game(blocks) if running else (lambda seconds: None))

    def test_the_checks_frozen_block_asked_eight_minutes_later_is_not_running(self) -> None:
        """The check's s5_frozen.py: the reader saw tick 99 while the game ran; the game ended at tick 240 and its
        block stayed; asked again 8 minutes later, the first look used to say "the game runs here"."""
        blocks = [a_block(tick=99)]
        reader = self.reader(blocks, running=True)
        self.assertIsNotNone(reader.look(), "while the game runs")
        blocks[0] = a_block(tick=240)                    # it ticked on to 240, then closed: the block stays
        reader.pause = lambda seconds: None              # ...and nothing ticks it any more
        self.clock[0] = NOW + dt.timedelta(minutes=8)
        self.assertIsNone(reader.look(), "8 minutes later: the tick differs from 99, and did not move")
        self.assertEqual((240, 240), reader.second_read, "the two reads a tenth of a second apart")
        self.clock[0] += dt.timedelta(seconds=1)
        self.assertIsNone(reader.look(), "a second later, the same frozen tick: still not running")

    def test_a_new_reader_of_a_frozen_block_says_not_running(self) -> None:
        """The check's last line: a NEW reader, its first look 17 s after the game ended, said running."""
        reader = self.reader([a_block(tick=240)], running=False)
        self.assertIsNone(reader.look())
        self.assertEqual((240, 240), reader.second_read)

    def test_a_block_ticking_between_the_two_reads_is_running(self) -> None:
        blocks = [a_block(tick=240)]
        reader = self.reader(blocks, running=True)
        self.assertIsNotNone(reader.look())
        self.assertEqual((240, 241), reader.second_read)
        blocks[0] = a_block(tick=29_041)                 # 8 minutes of a game at 60 a second
        self.clock[0] = NOW + dt.timedelta(minutes=8)
        self.assertIsNotNone(reader.look(), "8 minutes later, the game still ticking: running")
        self.assertEqual((29_041, 29_042), reader.second_read)

    def test_a_look_a_moment_after_the_last_keeps_todays_rule(self) -> None:
        blocks = [a_block(tick=10)]
        reader = self.reader(blocks, running=True)
        self.assertIsNotNone(reader.look())
        asked = []
        reader.pause = lambda seconds: asked.append(seconds)
        blocks[0] = a_block(tick=50)
        self.clock[0] = NOW + dt.timedelta(seconds=1)
        self.assertIsNotNone(reader.look(), "a second after the last look: a new tick is proof")
        self.assertEqual([], asked, "no second read")
        self.clock[0] = NOW + dt.timedelta(seconds=1 + mumble.STOPPED_SECONDS + 1)
        self.assertIsNone(reader.look(), "the same tick six seconds on: stopped, as before")

    def test_the_game_back_after_a_close_is_running_again(self) -> None:
        blocks = [a_block(tick=240)]
        reader = self.reader(blocks, running=False)
        self.assertIsNone(reader.look(), "closed")
        blocks[0] = a_block(tick=3)                      # a new game session writes its own ticks
        self.clock[0] = NOW + dt.timedelta(seconds=1)
        self.assertIsNotNone(reader.look(), "the moment the tick moves")

    def test_the_pause_is_a_tenth_of_a_second(self) -> None:
        self.assertEqual(0.1, mumble.SECOND_READ_SECONDS)
        waited = []
        reader = mumble.Reader(now=lambda: NOW, open_it=lambda tag: AFakeMapping([a_block(tick=7)]),
                               pause=waited.append)
        reader.look()
        self.assertEqual([0.1], waited)


@unittest.skipUnless(os.name == "nt", "the game's block is a Windows named mapping")
class TheRealSharedMemory(unittest.TestCase):
    """The same with a real named block under a scratch name (never "MumbleLink"): a made game ticks it at 60 a
    second on a thread, stops, and the reader - its clock moved 8 minutes - reads it for real, twice."""

    TAG = "CompassTestB36FrozenBlock"

    def test_frozen_then_ticking_again(self) -> None:
        writer = mmap.mmap(-1, mumble.BLOCK_BYTES, tagname=self.TAG, access=mmap.ACCESS_WRITE)
        self.addCleanup(writer.close)
        tick = [99]
        running = threading.Event()
        stop = threading.Event()

        def game() -> None:
            while not stop.is_set():
                if running.is_set():
                    tick[0] += 1
                    writer.seek(0)
                    writer.write(a_block(tick=tick[0]))
                time.sleep(1 / 60)

        writer.seek(0)
        writer.write(a_block(tick=tick[0]))
        thread = threading.Thread(target=game, daemon=True)
        running.set()
        thread.start()
        self.addCleanup(lambda: (stop.set(), thread.join(2)))
        clock = [NOW]
        reader = mumble.Reader(tag=self.TAG, now=lambda: clock[0], machine="B36-PC")
        self.addCleanup(reader.close)
        self.assertIsNotNone(reader.look(), "the made game ticking")
        time.sleep(0.1)                                  # it plays on past the tick the reader remembers...
        running.clear()                                  # ...and closes; its block stays, frozen
        time.sleep(0.2)
        clock[0] = NOW + dt.timedelta(minutes=8)
        self.assertIsNone(reader.look(), f"8 minutes later: frozen at {reader.second_read}")
        first, second = reader.second_read
        self.assertEqual(first, second)
        running.set()                                    # the game again
        time.sleep(0.2)
        clock[0] += dt.timedelta(minutes=8)
        self.assertIsNotNone(reader.look(), "ticking between the two reads")
        first, second = reader.second_read
        self.assertGreater(second, first)
        print(f"\n[the frozen block] stopped: {first} and {first}; running again: {reader.second_read}")


class TheSoundFollowsTheGameSession(unittest.TestCase):
    def a_window(self, root: Path, session: object) -> object:
        import threading as _threading

        from compass.server import AppState

        settings = make_settings(root)
        mine = c.WatchList(settings.storage.state_directory)
        mine.add(c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000, sound="ding.wav"))

        class Market:
            prices_at = READ
            prices = {ECTO: Price(buy=2000, sell=2500)}

            def ensure_books(self, ids):  # noqa: ANN001, ANN202
                return None

            def book(self, item_id):  # noqa: ANN001, ANN202
                return None

        class Graph:
            market = Market()

        state = AppState.__new__(AppState)
        state.lock = _threading.RLock()
        state.log = mock.Mock()
        state.settings = settings
        state.graph, state.ledger = Graph(), object()
        state._own = session
        return state

    @staticmethod
    def lines(state) -> list[str]:  # noqa: ANN001
        return [call.args[1] for call in state.log.info.call_args_list if call.args and call.args[0] == "watch met %s"]

    def test_with_the_session_open_it_sounds_once(self) -> None:
        root = temp_root()
        session, _ = an_open_session(make_settings(root))
        state = self.a_window(root, session)
        self.assertEqual("ding.wav", state.watch_sound()["sound"])
        self.assertIsNone(state.watch_sound(), "once")
        self.assertIn("sound=ding.wav", self.lines(state)[0])

    def test_the_session_closed_by_the_games_process_gone_sounds_nothing(self) -> None:
        root = temp_root()
        settings = make_settings(root)
        session, alive = an_open_session(settings)
        alive[0] = False
        session.quiet()                                  # the sender's next quiet second: the process is gone
        self.assertFalse(session.open)
        closed = [row for row in __import__("compass.maps.own", fromlist=["x"]).read_sessions(root / "state")
                  if row["kind"] == "closed"]
        self.assertEqual("the game's process is gone", closed[0]["because"])
        state = self.a_window(root, session)
        self.assertIsNone(state.watch_sound())
        said = self.lines(state)
        self.assertEqual(1, len(said))
        self.assertIn("heard_here=no: the game is not running on this PC, so it sounds nothing here", said[0])
        self.assertNotIn("sound=", said[0])
        self.assertEqual(1, c.Sounded(settings.storage.state_directory).turned_since(""), "the quiet line counts it")

    def test_a_window_whose_reader_would_say_running_still_asks_the_session(self) -> None:
        """The check's fault itself: the window's own reader holds a closed game's frozen block."""
        root = temp_root()
        session, alive = an_open_session(make_settings(root))
        alive[0] = False
        session.quiet()
        state = self.a_window(root, session)
        state._mumble = mock.Mock(look=mock.Mock(return_value=object()))
        self.assertIsNone(state.watch_sound())
        state._mumble.look.assert_not_called()

    def test_a_dedicated_pc_shaped_window_sounds_nothing(self) -> None:
        state = self.a_window(temp_root(), None)
        self.assertIsNone(state.watch_sound())
        self.assertIn("heard_here=no", self.lines(state)[0])

    def test_the_game_started_again_sounds_once_more(self) -> None:
        root = temp_root()
        settings = make_settings(root)
        session, alive = an_open_session(settings)
        alive[0] = False
        session.quiet()
        state = self.a_window(root, session)
        self.assertIsNone(state.watch_sound(), "closed: nothing")
        state.graph.market.prices = {ECTO: Price(buy=2000, sell=3500)}   # not met again
        self.assertIsNone(state.watch_sound())
        state._own, _ = an_open_session(settings)                        # the game started again
        state.graph.market.prices = {ECTO: Price(buy=2000, sell=2500)}   # met again
        self.assertEqual("ding.wav", state.watch_sound()["sound"])
        self.assertEqual(2, c.Sounded(settings.storage.state_directory).turned_since(""))


if __name__ == "__main__":
    unittest.main()
