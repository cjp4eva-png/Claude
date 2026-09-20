"""(Block 11.1, section 4) "run the track 3 more times, about 8 h each".

His list, item 8, and still on his real Conflux plan the night block 11 went
live: the Gift of Battle row read

    the Gift of Battle reward track in WvW - World versus World (about 8 h); 3 times over

"3 times over" is arithmetic on a row whose whole job is to tell him what to go
and do.  A row that has to be done over and over says so in the words he would
use, and says how long one of them takes.
"""

from __future__ import annotations

import unittest

from compass.projects.plan import _how_many_runs


class TheWordsTests(unittest.TestCase):
    def test_a_reward_track_is_run_again(self) -> None:
        said = _how_many_runs("the Gift of Battle reward track in WvW - World versus World "
                              "(about 8 h)", 3, 8.0)
        self.assertEqual("run the track 3 more times, about 8 h each", said)

    def test_anything_else_is_done_again(self) -> None:
        said = _how_many_runs("one of 3 events and bounties: rewarded by ...", 4, 0.5)
        self.assertEqual("run it 4 more times, about 30 min each", said)

    def test_the_count_carries_its_commas(self) -> None:
        self.assertIn("1,250 more times", _how_many_runs("a track", 1250, 1.0))

    def test_no_row_says_times_over_any_more(self) -> None:
        from pathlib import Path

        source = (Path(__file__).resolve().parents[1] / "compass" / "projects" / "plan.py")
        said = source.read_text(encoding="utf-8")
        for number, line in enumerate(said.splitlines(), start=1):
            if "times over" in line and "line.how" in line:
                self.fail(f"plan.py:{number} still writes 'times over' onto a row: {line.strip()}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
