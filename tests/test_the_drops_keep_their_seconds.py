"""A drop's time keeps its seconds everywhere it is shown (block 16, section 2;
list item 104; his words: "i NEED the seconds").

Black Box keeps the stamp to the fraction of a second; the Drops tab wrote
hours and minutes.  Now every screen that shows when a drop landed shows
HH:MM:SS - the Drops tab (Black Box's rows and his trades), the item screen's
"Where you got it", the map's "the drop that chose this map", the alerts panel
and the alert band - and the time's hover holds the whole stamp, fraction and
UTC value included.
"""

from __future__ import annotations

import datetime as _dt
import re
import unittest
from pathlib import Path

from compass.blackbox import Event
from compass.drops import Verdict
from compass.screens import drops as screen
from gw2api.clock import drop_clock, full_stamp

ROOT = Path(__file__).resolve().parents[1]
TOME_ARRIVED = "2026-09-10T03:15:29.4409832+00:00"


def local(stamp: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(stamp[:26] + "+00:00").astimezone()


class TheClockTests(unittest.TestCase):
    def test_to_the_second_on_his_clock(self) -> None:
        self.assertEqual(f"{local(TOME_ARRIVED):%H:%M:%S}", drop_clock(TOME_ARRIVED))
        self.assertEqual("", drop_clock(""))

    def test_the_hover_holds_the_whole_stamp_with_its_own_fraction_and_utc(self) -> None:
        said = full_stamp(TOME_ARRIVED)
        self.assertEqual(f"{local(TOME_ARRIVED):%Y-%m-%d %H:%M:%S}.4409832 your time · "
                         "2026-09-10 03:15:29.4409832 UTC", said)


class TheRowsTests(unittest.TestCase):
    def test_black_box_s_row_for_event_2247(self) -> None:
        event = Event(id=2247, dedup_key="k", occurred_at=TOME_ARRIVED, character="Octavio Mesa",
                      entity_id=109895, quantity=1, name='"/Popcorn" Emote Tome')
        row = screen.row_of(event, Verdict(kind="drop"))
        self.assertEqual(f"{local(TOME_ARRIVED):%H:%M:%S}", row["time"])
        self.assertTrue(row["time_full"].endswith("2026-09-10 03:15:29.4409832 UTC"))
        self.assertRegex(row["time"], r"^\d\d:\d\d:\d\d$")


class NoPlaceStillCutsTheSecondsTests(unittest.TestCase):
    """A fault named in one place is fixed in every place it lives."""

    def test_the_places_that_show_a_drops_time(self) -> None:
        drops_screen = (ROOT / "compass" / "screens" / "drops.py").read_text(encoding="utf-8")
        self.assertNotRegex(drops_screen, r'"time": f"\{local:%H:%M\}"')
        drops = (ROOT / "compass" / "drops.py").read_text(encoding="utf-8")
        self.assertIn('%Y-%m-%d %H:%M:%S}" if e.at()', drops, "Where you got it")
        map_screen = (ROOT / "compass" / "screens" / "map.py").read_text(encoding="utf-8")
        body = map_screen[map_screen.index("def drop_words"):map_screen.index("def position_card")]
        self.assertIn("drop_clock(at)", body, "the drop that chose this map")
        settings = (ROOT / "compass" / "screens" / "settings.py").read_text(encoding="utf-8")
        self.assertIn('"at": drop_clock(at) or at', settings, "the alerts panel")
        self.assertIn('said = f"today {at:%H:%M:%S}"', settings, "the alert band")
        blackbox = (ROOT / "compass" / "blackbox.py").read_text(encoding="utf-8")
        self.assertIn("return drop_clock(self.occurred_at)", blackbox, "every Black Box event")

    def test_the_pages_show_the_whole_stamp_on_hover(self) -> None:
        drops_js = (ROOT / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        self.assertIn("if (r.time_full) time.title = r.time_full;", drops_js)
        app_js = (ROOT / "compass" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("r.time_full ? ' title=\"'", app_js)
        css = (ROOT / "compass" / "web" / "app.css").read_text(encoding="utf-8")
        width = re.search(r"\.drow \.d-time\{flex:0 0 (\d+)px", css)
        self.assertGreaterEqual(int(width.group(1)), 64, "room for HH:MM:SS")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
