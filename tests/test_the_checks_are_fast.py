"""(Block 12, section 1) The checks get fast first.

Block 11 took 11 h 43 min, and 71 % of that was the machine waiting inside tool
calls.  What the waiting was made of, measured on 20 September, and what holds
each fix in place:

- a missing file read as "in use" after any real refusal, and was retried with
  real pauses (52 s of the suite);
- every map drawn through the server asked ArenaNet's tile service over the
  internet (about 95 s of the suite);
- the stills tool left its hidden browser running, and a second run would have
  talked to it;
- the suite said nothing about where its time went, module by module.
"""

from __future__ import annotations

import socket
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.compass_support import make_settings, temp_root

ROOT = Path(__file__).resolve().parent.parent


class AMissingFileIsMissingTests(unittest.TestCase):
    """compass/shared.py read a stale error code off ctypes."""

    @unittest.skipUnless(sys.platform == "win32", "the stale code is a Windows one")
    def test_after_a_real_refusal_a_missing_file_still_reads_as_missing(self) -> None:
        import ctypes

        from compass import shared

        folder = temp_root()
        # What any real "in use" refusal seen through a checked binding leaves
        # behind in ctypes' own copy of the error: 32, a sharing violation.
        ctypes.WinDLL("kernel32", use_last_error=True).SetLastError(32)
        self.assertEqual(32, ctypes.get_last_error())
        with self.assertRaises(FileNotFoundError):
            shared.open_shared(folder / "not-there.json")

    @unittest.skipUnless(sys.platform == "win32", "the stale code is a Windows one")
    def test_and_it_is_not_waited_for(self) -> None:
        import ctypes

        from compass import shared

        folder = temp_root()
        ctypes.WinDLL("kernel32", use_last_error=True).SetLastError(32)
        started = time.monotonic()
        with self.assertRaises(FileNotFoundError):
            shared.read_bytes(folder / "not-there.json")
        self.assertLess(time.monotonic() - started, 0.09, "no retry pause for a file that is not there")

    def test_a_file_that_is_there_is_still_read(self) -> None:
        from compass import shared

        path = temp_root() / "there.json"
        path.write_text('{"yes": 1}', encoding="utf-8")
        self.assertEqual({"yes": 1}, shared.read_json(path))


class NoTestReachesTheTileServiceTests(unittest.TestCase):
    def test_a_cache_made_without_an_http_gets_the_stand_in(self) -> None:
        from compass.maps.tiles import TileCache

        import tests

        root = temp_root()
        cache = TileCache(make_settings(root))
        self.assertIsInstance(cache.http(), tests._NoTileService)

    def test_a_map_payload_asks_the_internet_nothing(self) -> None:
        from compass.maps import maps_on_disk
        from compass.maps.places import map_names
        from compass.server import AppState

        import tests
        from tests.test_map_places import BAVA, a_folder

        maps_on_disk.cache_clear()
        map_names.cache_clear()
        folder = a_folder(BAVA)
        state = AppState(make_settings(folder.parent))
        before = tests._NoTileService.asked
        started = time.monotonic()
        state.map_payload({"map": ["1574"]})
        self.assertLess(time.monotonic() - started, 1.0, "and nothing waited on the internet")
        # The probe runs behind the read now (block 26, section 1), and asks the stand-in.
        ends = time.monotonic() + 5
        while tests._NoTileService.asked <= before and time.monotonic() < ends:
            time.sleep(0.02)
        self.assertGreater(tests._NoTileService.asked, before, "the probe was asked of the stand-in")

    def test_a_test_about_fetching_still_gets_its_own_http(self) -> None:
        from compass.maps.tiles import TileCache

        mine = object()
        self.assertIs(mine, TileCache(make_settings(temp_root()), http=mine).http())


class TheStillsToolClosesWhatItStartedTests(unittest.TestCase):
    def test_a_taken_port_stops_it_before_anything_starts(self) -> None:
        from tools import take_the_stills as stills

        with mock.patch.object(stills, "who_holds", return_value="msedge.exe (pid 4242) is listening"), \
                mock.patch.object(stills.subprocess, "Popen", side_effect=AssertionError("started")), \
                mock.patch.object(sys, "argv", ["take_the_stills.py", "http://127.0.0.1:1",
                                                str(temp_root())]), \
                mock.patch("builtins.print") as said:
            self.assertEqual(1, stills.main())
        words = " ".join(str(a) for call in said.call_args_list for a in call.args)
        self.assertIn("stopped before starting: msedge.exe (pid 4242) is listening", words)

    def test_an_earlier_runs_browser_stops_it_too(self) -> None:
        from tools import take_the_stills as stills

        with mock.patch.object(stills, "who_holds", return_value=""), \
                mock.patch.object(stills, "ours_left", return_value=[(77, "msedge.exe --user-data-dir=x")]), \
                mock.patch.object(stills.subprocess, "Popen", side_effect=AssertionError("started")), \
                mock.patch.object(sys, "argv", ["take_the_stills.py", "http://127.0.0.1:1",
                                                str(temp_root())]), \
                mock.patch("builtins.print") as said:
            self.assertEqual(1, stills.main())
        words = " ".join(str(a) for call in said.call_args_list for a in call.args)
        self.assertIn("still alive on the compass-stills-profile profile (pid 77)", words)

    def test_whose_process_holds_a_port_is_said_by_name(self) -> None:
        from tools import take_the_stills as stills

        if sys.platform != "win32":
            self.skipTest("the tool asks Windows")
        listening = socket.socket()
        listening.bind(("127.0.0.1", 0))
        listening.listen(1)
        try:
            said = stills.who_holds(listening.getsockname()[1])
        finally:
            listening.close()
        self.assertIn("python", said.lower(), said)
        self.assertIn(f"is listening on port", said)

    def test_the_last_line_says_how_many_are_left(self) -> None:
        source = (ROOT / "tools" / "take_the_stills.py").read_text(encoding="utf-8")
        self.assertIn("left = close_what_we_started(edge)", source)
        self.assertIn("the browser this run started is closed:", source)


class TheSuiteSaysWhereItsTimeGoesTests(unittest.TestCase):
    def test_every_module_is_timed_with_its_set_up(self) -> None:
        from tools.time_the_suite import ModuleByModule, module_of

        loader = unittest.TestLoader()
        one = loader.loadTestsFromName("tests.test_the_checks_are_fast.TheSuiteSaysWhereItsTimeGoesTests"
                                       ".test_the_name_is_the_module")
        self.assertEqual("tests.test_the_checks_are_fast", module_of(unittest.TestSuite([one])))
        timed = ModuleByModule([unittest.TestSuite([one])])
        result = unittest.TestResult()
        timed.run(result)
        self.assertEqual(1, result.testsRun)
        self.assertEqual(1, len(timed.times))
        seconds, name, count = timed.times[0]
        self.assertEqual(("tests.test_the_checks_are_fast", 1), (name, count))
        self.assertGreaterEqual(seconds, 0.0)

    def test_the_name_is_the_module(self) -> None:
        self.assertTrue(True)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
