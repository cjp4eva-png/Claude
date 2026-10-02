"""Block 43, section 1(j) (his 252 and 258): the health page's refresh row names the rotations source, and a known source
his settings leave out.

The install of 2 October: the row named Peu Research Center ("read with the reference data at a game update; last read
...") but not the rotations source, which counted only among "70 of 71 current".  And the block-42 check's Finding 13:
a settings file whose own reference.web_sources list pins the set skips a source added to the code later without a
word - the rotations source would never have been read, and `check` would still say ok.  The row now says both:
"rotations: read with the reference data at a game update; last read 2 October, build 208039", and "left out by your
settings: snowcrows-rotations" when his list leaves it out.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import health
from compass.processes import Running
from gw2api.settings import WEB_REFERENCE_SOURCES

from tests.compass_support import make_settings, temp_root

NOW = _dt.datetime(2026, 10, 2, 21, 0, tzinfo=_dt.timezone.utc)
ROTATIONS = {"game_build": 208039, "adopted_at": "2026-10-02T20:37:49+00:00",
             "last_verified": "2026-10-02T20:37:49+00:00"}


def a_manifest(settings, **sources) -> None:  # noqa: ANN001
    path = Path(settings.reference.directory) / "manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sources": sources}), encoding="utf-8")


def the_row(settings) -> dict:  # noqa: ANN001
    state = Path(settings.storage.state_directory) / "refresh"
    state.mkdir(parents=True, exist_ok=True)
    (state / "health.json").write_text(json.dumps({
        "written_at": (NOW - _dt.timedelta(seconds=20)).isoformat(), "alive": True, "doing": "waiting for the next hour",
        "passes": 1, "adoptions": 2, "game_build": 208039, "game_update": None, "next_due": None,
        "backoff_until": None, "last_adoption": None, "behind_the_update": []}), encoding="utf-8")
    (state / "refresh.pid").write_text("Dedicated-PC pid=3 run\n", encoding="utf-8")
    with mock.patch.object(health, "look_at", lambda pid: Running(3, None, 32.0)):
        return health._refresh_row(settings, NOW).to_dict()


class TheRotationsSourceIsNamedTests(unittest.TestCase):
    def test_named_the_peu_way(self) -> None:
        settings = make_settings(temp_root())
        a_manifest(settings)
        self.assertEqual("rotations: read with the reference data at a game update; not read yet",
                         health._rotations_words(settings))
        a_manifest(settings, **{"snowcrows-rotations": ROTATIONS})
        self.assertEqual("rotations: read with the reference data at a game update; last read 2 October, build 208039",
                         health._rotations_words(settings))

    def test_the_refresh_row_names_it_after_peu(self) -> None:
        settings = make_settings(temp_root())
        a_manifest(settings, **{"snowcrows-rotations": ROTATIONS})
        notes = the_row(settings)["notes"]
        peu = next(i for i, n in enumerate(notes) if n.startswith("Peu Research Center: "))
        self.assertEqual("rotations: read with the reference data at a game update; last read 2 October, build 208039",
                         notes[peu + 1])


class ASourceHisSettingsLeaveOutTests(unittest.TestCase):
    def test_nothing_is_said_when_his_settings_load_every_source(self) -> None:
        settings = make_settings(temp_root())
        self.assertEqual("", health._left_out_words(settings))
        self.assertFalse([n for n in the_row(settings)["notes"] if n.startswith("left out by your settings")])

    def test_a_list_that_leaves_one_out_names_it_on_the_row(self) -> None:
        pinned = [name for name in WEB_REFERENCE_SOURCES if name != "snowcrows-rotations"]
        settings = make_settings(temp_root(), web_sources=pinned)
        self.assertEqual("left out by your settings: snowcrows-rotations", health._left_out_words(settings))
        self.assertIn("left out by your settings: snowcrows-rotations", the_row(settings)["notes"])

    def test_every_one_left_out_is_named(self) -> None:
        settings = make_settings(temp_root(), web_sources=["estreya", "wardrobe"])
        said = health._left_out_words(settings)
        self.assertEqual(len(WEB_REFERENCE_SOURCES) - 2, len(said.split(": ", 1)[1].split(", ")))
        self.assertIn("snowcrows-rotations", said)
        self.assertNotIn("estreya", said)


if __name__ == "__main__":
    unittest.main()
