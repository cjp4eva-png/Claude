"""Step 6, block 7, section 4: a safe-to-sell count is never the unreserved one.

The plans are dropped whenever the prices or the account move and take about
half a minute to work out again.  For that half minute nothing had claimed
anything, so the Item screen's safe-to-sell showed everything he holds: 1,727
Globs of Ectoplasm at 06:23 on 18 September where 1,204 were free, with only a
note beside it.  Now the last claims worked out stand, and say so; and where none
has ever been worked out there is no count at all.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.server import BEING_WORKED_OUT, NO_COUNT_YET, NOT_PLANNED_YET, AppState

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world
from tests.test_graph_account import character, write_account


class Claim:
    def __init__(self, project: str, units: int) -> None:
        self.project, self.units, self.pinned = project, units, False

    def describe(self) -> str:
        return f"{self.units:,} to {self.project}"


class Reservations:
    def __init__(self, claims: dict[int, list[Claim]]) -> None:
        self.claims = claims


class TheCountStandsOnTheLastClaims(unittest.TestCase):
    ITEM = 1

    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        write_account(self.root, characters=[character("Babyrasta")],
                      holdings={self.ITEM: {"materials": 1727}})
        self.state = AppState(make_settings(self.root))
        self.state.load()

    def committed(self) -> dict:
        said = self.state.item_screen(self.ITEM) if hasattr(self.state, "item_screen") else None
        if said is None:
            from compass.server import item_payload

            graph, ledger = self.state.snapshot()
            reservations, older = self.state.reservations_or_the_last()
            said = item_payload(graph, ledger, self.state.series,
                                graph.reference.items[self.ITEM], quantity=None,
                                now=NOW, holdback=None, material_ids=self.state.material_ids,
                                reservations=reservations, reserved_older=older,
                                plans_reading=self.state.reservations() is None)
        return said["position_tab"]["committed"]

    def test_with_no_plan_ever_worked_out_there_is_no_count(self) -> None:
        said = self.committed()
        self.assertIsNone(said["safe_to_sell"], "a count nothing has claimed against is not a count")
        self.assertEqual(NO_COUNT_YET, said["safe_note"])
        self.assertEqual(NOT_PLANNED_YET, said["reserved_note"])
        self.assertEqual(0, said["reserved"])

    def test_with_the_plans_in_hand_it_is_the_count(self) -> None:
        self.state._plans = {"reservations": Reservations({self.ITEM: [Claim("Conflux", 523)]})}
        said = self.committed()
        self.assertEqual(1204, said["safe_to_sell"], "1,727 held less 523 claimed")
        self.assertEqual("", said["safe_note"])
        self.assertFalse(said["reserved_older"])
        self.assertEqual("523 to Conflux", said["reserved_note"])

    def test_while_they_are_worked_out_again_the_last_claims_stand(self) -> None:
        held = Reservations({self.ITEM: [Claim("Conflux", 523)]})
        self.state._plans = {"reservations": held}
        self.state._last_reservations = held
        self.state._plans = None                               # a prices reload dropped them
        said = self.committed()
        self.assertEqual(1204, said["safe_to_sell"], "never 1,727 while nothing has claimed")
        self.assertTrue(said["reserved_older"])
        self.assertEqual(BEING_WORKED_OUT, said["safe_note"])
        self.assertEqual(f"523 to Conflux · {BEING_WORKED_OUT}", said["reserved_note"])

    def test_and_the_new_claims_take_over_when_they_land(self) -> None:
        self.state._last_reservations = Reservations({self.ITEM: [Claim("Conflux", 523)]})
        self.state._plans = {"reservations": Reservations({self.ITEM: [Claim("Conflux", 600)]})}
        said = self.committed()
        self.assertEqual(1127, said["safe_to_sell"])
        self.assertFalse(said["reserved_older"])
        self.assertEqual("600 to Conflux", said["reserved_note"])


class WhatTheStateAnswers(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.state = AppState(make_settings(self.root))
        self.state.load()

    def test_nothing_worked_out_yet(self) -> None:
        self.assertEqual((None, False), self.state.reservations_or_the_last())

    def test_the_plans_in_hand(self) -> None:
        held = Reservations({})
        self.state._plans = {"reservations": held}
        self.assertEqual((held, False), self.state.reservations_or_the_last())

    def test_the_last_ones_while_they_are_rebuilt(self) -> None:
        held = Reservations({})
        self.state._last_reservations = held
        self.state._plans = None
        self.assertEqual((held, True), self.state.reservations_or_the_last())

    def test_a_plan_build_writes_the_last_ones_down(self) -> None:
        source = (__import__("pathlib").Path("compass/server.py")).read_text(encoding="utf-8")
        self.assertIn("self._last_reservations = reservations", source)
        # ...and nothing clears them when the plans are dropped.
        self.assertNotIn("_last_reservations = None", source.replace(
            "self._last_reservations: Any = None", ""))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
