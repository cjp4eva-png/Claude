"""Block 25, section 5: two words made exactly the picture's (list item 144).

The picture of blocks 24-25 (prompts/mockups/block-24-25-picture): its script titles
the stopped recorder's button "start the recording again" (picture.js line 98), and
its stylesheet draws the stopped chip with the muted colour as its border too
(picture.html, .hchip-muted).  Block 24 built "start the recording" and a border in
the line colour."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass import recorder_program as rp

ROOT = Path(__file__).resolve().parent.parent


class TheTwoWordsTests(unittest.TestCase):
    def test_the_stopped_button_says_start_the_recording_again(self) -> None:
        self.assertEqual("start the recording again", rp.MENU_TITLE_START)
        self.assertEqual("stop the recording", rp.MENU_TITLE_STOP)

    def test_the_stopped_chip_is_muted_border_and_all(self) -> None:
        css = (ROOT / "compass" / "web" / "app.css").read_text(encoding="utf-8")
        rules = re.findall(r"\.hchip-muted\{([^}]*)\}", css)
        self.assertEqual(["color:var(--muted);border-color:var(--muted)"], rules)


if __name__ == "__main__":
    unittest.main()
