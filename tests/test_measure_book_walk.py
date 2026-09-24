"""How deep the books are walked, and the setting it sets (block 18, section 1).

The script tools/measure_book_walk.py measures, on a copy of his store, how many
levels of each book Compass's own readers walk; N is twice the deepest,
rounded up to the next ten, never under 20 and never over 200, and N is the
default of market.book_levels, whose own words say when it was measured and
which item set it.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

from gw2api.settings import (BOOK_LEVELS_MEASURED, DEFAULT_BOOK_LEVELS, OPTIONS_BY_PATH, load_settings)
from tests.compass_support import make_settings, paths_inside, temp_root

ROOT = Path(__file__).resolve().parents[1]


def the_script():
    spec = importlib.util.spec_from_file_location("measure_book_walk", ROOT / "tools" / "measure_book_walk.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TheRuleTests(unittest.TestCase):
    def test_twice_the_deepest_rounded_up_to_the_next_ten(self) -> None:
        rule = the_script().the_rule
        self.assertEqual([20, 20, 20, 30, 50, 60, 200], [rule(d) for d in (0, 1, 10, 11, 25, 26, 100)])

    def test_never_over_two_hundred(self) -> None:
        rule = the_script().the_rule
        self.assertEqual([200, 200, 200], [rule(d) for d in (101, 265, 10_000)])

    def test_the_spread_names_the_deepest(self) -> None:
        script = the_script()
        walks = [script.Walked(n, 1000 + n, f"thing {n}", n * 10) for n in range(1, 21)]
        said = script.spread(walks)
        self.assertEqual((20, 10.5, 19), (said["count"], said["median"], said["p95"]))
        self.assertEqual((20, "thing 20"), (said["max"], said["at"].name))


class TheSettingTests(unittest.TestCase):
    def test_the_default_is_the_measured_n(self) -> None:
        self.assertEqual(200, DEFAULT_BOOK_LEVELS)
        self.assertEqual(200, make_settings(temp_root()).market.book_levels)

    def test_its_words_say_when_and_what_set_it(self) -> None:
        words = OPTIONS_BY_PATH["market.book_levels"].description
        self.assertIn(BOOK_LEVELS_MEASURED, words)
        self.assertIn("2026-09-24", words)
        self.assertIn("935 Reclaimed Torch", words)

    def test_empty_or_nought_keeps_every_level(self) -> None:
        root = temp_root()
        for value in (None, 0):
            path = root / f"config-{value}.json"
            raw = paths_inside(root)
            raw["api_key"] = None
            raw.setdefault("market", {})["book_levels"] = value
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertIsNone(load_settings(path).market.book_levels, value)


if __name__ == "__main__":
    unittest.main()
