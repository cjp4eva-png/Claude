"""Two small things of block 34, section 11: the gem line says this PC's time (g), and the stills' browser
never reaches the network (j).

(g) The check of 687be43, Finding 16: "the gem rate follows the recorded exchange: ... (recorded 2026-09-28
    19:23)" printed the recording's UTC time in a log whose every other time is this PC's (15:23 here).
(j) The DR2 check, Finding 15: Edge does not take the HTTP(S)_PROXY variables, so a still's browser fetched
    the icons the reference names from the game's image server, and a profile kept between runs drew them
    from its cache after.  take_the_stills.py seals its browser itself, with a profile of its own each run.
"""

from __future__ import annotations

import datetime as _dt
import inspect
import unittest
from pathlib import Path
from unittest import mock

from compass.graph.currencies import CurrencyRate, Rung
from compass.server import AppState

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]


class TheGemLine(unittest.TestCase):
    def test_the_recording_is_said_on_this_pcs_clock(self) -> None:
        state = AppState.__new__(AppState)
        state.log = mock.MagicMock()
        state.settings = mock.MagicMock()
        state.reprice_today_if_the_values_moved = lambda: None
        gem = CurrencyRate(4, "Gem", "exchange", [Rung(100, 100, 27690, ()), Rung(10000, 10000, 2769000, ())],
                           priced_from="2026-09-28T19:23:00+00:00")
        with mock.patch("compass.graph.factory.follow_the_exchange", return_value=gem):
            state._follow_the_exchange(mock.MagicMock())
        words, *args = state.log.info.call_args.args
        said = words % tuple(args)
        here = _dt.datetime(2026, 9, 28, 19, 23, tzinfo=_dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
        self.assertTrue(said.endswith(f"(recorded {here})"), said)


class TheStillsBrowserIsSealed(unittest.TestCase):
    def setUp(self) -> None:
        import sys

        sys.path.insert(0, str(ROOT))
        from tools import take_the_stills

        self.tool = take_the_stills

    def test_it_passes_the_closed_port_itself(self) -> None:
        self.assertEqual("--proxy-server=http://127.0.0.1:9", self.tool.SEALED)
        body = inspect.getsource(self.tool.main)
        self.assertIn('"--headless=new", "--disable-gpu", "--hide-scrollbars", SEALED,', body)

    def test_a_profile_of_its_own_each_run_removed_after(self) -> None:
        body = inspect.getsource(self.tool.main)
        self.assertIn('profile = Path(tempfile.mkdtemp(prefix=f"{PROFILE}-"))', body)
        self.assertLess(body.index("close_what_we_started(edge, profile=profile)"),
                        body.index("remove_the_profile(profile)"))
        folder = temp_root() / f"{self.tool.PROFILE}-x"
        (folder / "Default" / "Cache").mkdir(parents=True)
        (folder / "Default" / "Cache" / "f_000001").write_bytes(b"an icon kept from an earlier run")
        self.assertTrue(self.tool.remove_the_profile(folder, wait=2.0))
        self.assertFalse(folder.exists())

    def test_its_processes_are_found_by_its_own_folders_whole_path(self) -> None:
        # Block 35, section 8: by the profile's name alone, two runs at once ended each other's browsers.
        body = inspect.getsource(self.tool.ours_left)
        self.assertIn("names_the_profile(command, profile)", body)
        self.assertTrue(self.tool.names_the_profile("msedge.exe --user-data-dir=C:\\t\\p-1 x", "C:\\t\\p-1"))
        self.assertFalse(self.tool.names_the_profile("msedge.exe --user-data-dir=C:\\t\\p-12 x", "C:\\t\\p-1"))


if __name__ == "__main__":
    unittest.main()
