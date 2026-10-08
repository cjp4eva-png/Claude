"""The Compass Recorder's own commit is on its page (block 52, section 3; question 382 of 7 Oct, the block-51 report's
Finding 3).

Block 51 put the commit each program runs on its row of the health page - but the page has a row for every program
except the Compass Recorder itself, whose commit was only in its health file and on `status`.  Now its heading says it:
"Compass Recorder on DEDICATED-PC · e83f19e" - the commit the keeper itself started on, never "commit not written"
(it is its own).  The heading where the Compass Recorder does not serve the page - the health window on a PC that only
views, a Compass window's own /health - says the same of the program serving it: "Compass on CHINO-DESKTOP · e83f19e".
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from compass import version
from compass.health import WINDOW_HEADING, picture, window_heading
from compass.processes import machine_name
from compass.recorder_program import HEADING, HEALTH_FILENAME, program_dir
from tests.compass_support import make_settings, temp_root

MADE = {"commit": "1a2b3c4", "read_at": "2026-10-07T23:42:45+00:00"}


class TheHeadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.machine = machine_name().upper()

    def test_the_words(self) -> None:
        self.assertEqual("Compass Recorder on {machine} · {commit}", HEADING)
        self.assertEqual("Compass on {machine} · {commit}", WINDOW_HEADING)

    def test_the_recorders_page_names_the_commit_it_started_on(self) -> None:
        with mock.patch.dict(version._RUNNING, MADE, clear=True):
            said = picture(self.settings, fresh=True, recorder=True)
        self.assertEqual(f"Compass Recorder on {self.machine} · 1a2b3c4", said["title"])

    def test_never_commit_not_written_even_when_its_health_file_lacks_the_key(self) -> None:
        folder = program_dir(self.settings)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / HEALTH_FILENAME).write_text(json.dumps({"machine": self.machine, "pid": 1}), encoding="utf-8")
        with mock.patch.dict(version._RUNNING, MADE, clear=True):
            said = picture(self.settings, fresh=True, recorder=True)
        self.assertNotIn(version.NOT_WRITTEN, said["title"])
        self.assertTrue(said["title"].endswith("· 1a2b3c4"), said["title"])

    def test_a_page_the_recorder_does_not_serve_names_its_own_program(self) -> None:
        with mock.patch.dict(version._RUNNING, MADE, clear=True):
            said = picture(self.settings, fresh=True)
            self.assertEqual(f"Compass on {self.machine} · 1a2b3c4", window_heading())
        self.assertEqual(f"Compass on {self.machine} · 1a2b3c4", said["title"])

    def test_the_commit_is_read_once(self) -> None:
        with mock.patch.dict(version._RUNNING, {}, clear=True), \
                mock.patch.object(version, "read_commit", side_effect=["1a2b3c4", "ffffff0"]) as read:
            first = picture(self.settings, fresh=True, recorder=True)["title"]
            again = picture(self.settings, fresh=True, recorder=True)["title"]
        self.assertEqual(first, again)
        self.assertEqual(1, read.call_count, "read at the first ask - the program's start - and never again")


class ThePageTests(unittest.TestCase):
    def test_the_page_draws_the_title_as_its_heading(self) -> None:
        page = (Path(__file__).resolve().parents[1] / "compass" / "web" / "health.js").read_text(encoding="utf-8")
        self.assertIn('$("h-title").textContent = d.title;', page)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
