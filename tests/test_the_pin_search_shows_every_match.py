"""Block 44, section 1(d) (his 277; the block-43 check's Finding 12): the pin search shows every rift map.

Typing "rift" found 17 rift rows (19 matches), but the page's list showed the first 12 it was sent and the box showed
8 of them; the other 9 - Fireheart Rise among them - appeared only when their names were typed, and nothing said
more existed.  Now the page shows every match it is sent, in a taller box, and the server sends up to 40; past that
it says how many it held back ("and 5 more - type more of the name") and the page shows those words as the last row.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.server import SEARCH_MORE, SEARCH_SHOWN, AppState

from tests.test_one_option_per_boss import MAP_NAMES, _event, _reference

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


class TheServerSendsEveryMatchTests(unittest.TestCase):
    def app(self, events: dict) -> SimpleNamespace:
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        reference = _reference(Path(folder))
        return SimpleNamespace(
            snapshot=lambda: (None, None), events=lambda: events,
            settings=SimpleNamespace(reference=SimpleNamespace(directory=str(reference))),
            _schedule_pairing=lambda where: {**AppState._schedule_pairing(where), "map_names": MAP_NAMES})

    def test_nineteen_matches_are_all_sent_and_nothing_is_held_back(self) -> None:
        events = {f"Rift Hunt {n}": _event(f"Rift Hunt {n}") for n in range(1, 20)}
        said = AppState.command_search(self.app(events), "rift")
        self.assertEqual(19, len(said["matches"]))
        self.assertNotIn("more", said)
        self.assertNotIn("more_words", said)

    def test_past_forty_the_answer_says_how_many_it_held_back(self) -> None:
        events = {f"Rift Hunt {n}": _event(f"Rift Hunt {n}") for n in range(1, 46)}
        said = AppState.command_search(self.app(events), "rift")
        self.assertEqual(SEARCH_SHOWN, len(said["matches"]))
        self.assertEqual(40, SEARCH_SHOWN)
        self.assertEqual(5, said["more"])
        self.assertEqual("and 5 more - type more of the name", said["more_words"])
        self.assertEqual("and {more} more - type more of the name", SEARCH_MORE)


class ThePageShowsWhatItIsSentTests(unittest.TestCase):
    def test_no_cut_at_twelve_and_the_held_back_words_shown(self) -> None:
        script = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertNotIn("options.slice(0, 12)", script)
        self.assertIn("found.more_words", script)

    def test_the_box_is_tall_enough_for_every_rift_map(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn("max-height:min(640px,70vh)", css)


if __name__ == "__main__":
    unittest.main()
