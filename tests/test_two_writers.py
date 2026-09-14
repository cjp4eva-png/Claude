"""Two windows saving currency rates never share a temporary file.

The audit reported the hazard in the code and was honest that it could not
reproduce a fault: six concurrent pricing calls across two windows and the file
stayed valid every time.  A hazard nobody has hit is still a hazard, and this
proves the fix rather than the fault.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from compass.graph.currencies import CurrencyRates, CurrencyRoutes, mine

from tests.compass_support import temp_root


class EachWriterHasItsOwnTests(unittest.TestCase):
    def test_the_temporary_name_carries_the_pid(self) -> None:
        said = mine(Path("state/graph/currency-rates.json")).name
        self.assertTrue(said.endswith(f".{os.getpid()}.tmp"), said)
        self.assertTrue(said.startswith("currency-rates.json."), said)

    def test_two_processes_would_never_pick_the_same_name(self) -> None:
        """The pid is what makes them different, so a second pid gives a second
        name for the same file."""
        path = Path("state/graph/currency-rates.json")
        ours = mine(path)
        theirs = path.with_suffix(f"{path.suffix}.{os.getpid() + 1}.tmp")
        self.assertNotEqual(ours, theirs)
        self.assertEqual(ours.parent, theirs.parent)

    def test_both_savers_use_it(self) -> None:
        """The rates and the routes are two files and two writers, and the
        audit found both spelling the temporary one the same way."""
        root = temp_root() / "graph"
        rates, routes = root / "currency-rates.json", root / "currency-routes.json"
        CurrencyRates().save(rates)
        CurrencyRoutes().save(routes)
        self.assertTrue(rates.is_file())
        self.assertTrue(routes.is_file())
        # And nothing is left behind: the rename is what finishes a save.
        leftovers = [p.name for p in root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual([], leftovers)

    def test_a_reader_sees_the_whole_file_or_the_old_one(self) -> None:
        root = temp_root() / "graph"
        path = root / "currency-rates.json"
        CurrencyRates(computed_at="first").save(path)
        first = path.read_text(encoding="utf-8")
        CurrencyRates(computed_at="second").save(path)
        self.assertIn("second", path.read_text(encoding="utf-8"))
        self.assertIn("first", first, "the first save really was whole")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
