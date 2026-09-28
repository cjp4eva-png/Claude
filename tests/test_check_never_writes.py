"""Asking a question about the owner's data must not change the owner's data.

`check` prices the currencies a plan pays in, the way every reader of the rates
does, and then wrote the answer into his store.  At 21:43:22 on 14 September it
rewrote state/graph/currency-rates.json from inside a commit: the pre-commit
hook ran check, check asked a question, and his file changed under him.

A reader that leaves a mark is not a reader.  The figures are worked out into
the graph that asked for them and nothing is written down.
"""

from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

from compass.graph import Graph
from compass.graph.factory import (ensure_rates, price_what_the_plans_spend, rates_path,
                                   routes_path)

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world


class NothingIsWrittenWhenNobodyAskedToSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.settings = make_settings(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_the_rates_are_worked_out_and_not_written_down(self) -> None:
        rates, worked_out = ensure_rates(self.settings, self.graph, save=False)
        self.assertTrue(worked_out, "it really did work them out")
        self.assertTrue(rates.rates, "and they are in hand")
        self.assertIs(rates, self.graph.currency_rates, "for the graph that asked")
        self.assertFalse(rates_path(self.settings).is_file(), "and nothing was written")
        self.assertFalse(routes_path(self.settings).is_file(), "the routes file either")

    def test_a_file_that_already_exists_is_left_exactly_as_it_was(self) -> None:
        """The owner's case: a file on disk, and a check that re-priced."""
        ensure_rates(self.settings, self.graph)
        path = rates_path(self.settings)
        before = (os.stat(path).st_mtime_ns, path.read_bytes())

        self.market.prices_at = "2026-09-11T09:00:00+00:00"     # a newer snapshot lands
        # Worked out again for certain: this world holds only gold and the gem, and since
        # block 31 (section 5) gold rests on no price and the gem on the exchange alone, so
        # a newer prices snapshot makes neither stale by itself.
        _, worked_out = ensure_rates(self.settings, self.graph, save=False, force=True)
        self.assertTrue(worked_out, "the stale rate really was worked out again")
        self.assertEqual(before, (os.stat(path).st_mtime_ns, path.read_bytes()),
                         "his currency-rates.json was rewritten by a question")

    def test_the_same_for_the_call_a_plan_makes(self) -> None:
        ensure_rates(self.settings, self.graph)
        path = rates_path(self.settings)
        before = (os.stat(path).st_mtime_ns, path.read_bytes())
        self.market.prices_at = "2026-09-11T09:00:00+00:00"

        class Line:
            step, source, kind, ways = "", "", "", ()

        class Plan:
            lines = [Line()]

        price_what_the_plans_spend(self.settings, self.graph, [Plan()], save=False)
        self.assertEqual(before, (os.stat(path).st_mtime_ns, path.read_bytes()))

    def test_saving_is_still_what_happens_by_default(self) -> None:
        """The window and the typed commands share the file on purpose."""
        ensure_rates(self.settings, self.graph)
        self.assertTrue(rates_path(self.settings).is_file())


class TheGoldenQuestionsNeverSaveTests(unittest.TestCase):
    """Every question goes through one door, and that door does not write."""

    def test_the_plan_a_question_builds_prices_without_saving(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "contracts"
                / "golden.py").read_text(encoding="utf-8")
        at = said.index("def _a_plan")
        body = said[at:said.index(chr(10) + "def ", at + 10)]
        self.assertIn("price_what_the_plans_spend", body)
        call = re.search(r"price_what_the_plans_spend\((?:[^()]|\([^()]*\))*\)", body)
        self.assertIsNotNone(call)
        self.assertIn("save=False", call.group(0),
                      "a question rewrote the owner's rates file for having been asked")

    def test_it_is_the_only_way_a_question_builds_a_plan(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "contracts"
                / "golden.py").read_text(encoding="utf-8")
        self.assertEqual(1, said.count("price_what_the_plans_spend("),
                         "a second door would be a second way to write his store")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
