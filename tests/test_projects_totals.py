"""One line per thing, and every number on it the whole plan's.

The cost model asks its question once per parent: the Spirit of the Springer
needs seventy-five Elegy Mosaics, and so do the Jackal, the Skimmer and the
Raptor.  One line per thing is right - he goes and earns them once - but every
number on that line has to be the plan's own, and for a while only the quantity
was: the line read "248 needed, 56 held, costs nothing", the count from the whole
tree and the price and the holding from one node of it.
"""

from __future__ import annotations

import unittest

from compass.account import AccountState, AreaStatus, Holding
from compass.graph import Graph
from compass.graph.model import Step
from compass.projects import DONE, PlanBuilder, Project

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world


def a_graph(account: AccountState | None = None) -> Graph:
    ref, market = build_world(temp_root())
    return Graph(ref, market, account)


def an_account(**held: int) -> AccountState:
    account = AccountState()
    for area in ("holdings", "wallet"):
        account.areas[area] = AreaStatus(area, True)
    for item_id, total in held.items():
        account.holdings[int(item_id.lstrip("i"))] = Holding(total, {"bank": total})
    return account


def a_tree(*children: Step, name: str = "Goal", kind: str = "forge") -> Step:
    return Step(kind, 99, name, 1, 0, "estimated", "", children=list(children))


def an_input(name: str, quantity: int, *, item_id: int = 3, have: int = 0,
             total: int | None = 100, kind: str = "tp_buy", children=()) -> Step:
    return Step(kind, item_id, name, quantity, total, "estimated", "", have=have,
                children=list(children))


class AddingUpOverEveryParentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.builder = PlanBuilder(graph=a_graph())

    def test_the_quantity_is_the_sum_over_the_parents(self) -> None:
        tree = a_tree(a_tree(an_input("Beryl Crystal", 75), name="A"),
                      a_tree(an_input("Beryl Crystal", 75), name="B"))
        wanted = self.builder._demand([tree])
        self.assertEqual(150, wanted[(3, "Beryl Crystal")][0])

    def test_so_is_what_the_rest_costs(self) -> None:
        tree = a_tree(a_tree(an_input("Beryl Crystal", 75, total=300), name="A"),
                      a_tree(an_input("Beryl Crystal", 75, total=300), name="B"))
        self.assertEqual(600, self.builder._demand([tree])[(3, "Beryl Crystal")][2])

    def test_one_unpriced_parent_leaves_the_whole_of_it_unpriced(self) -> None:
        tree = a_tree(a_tree(an_input("Beryl Crystal", 75, total=300), name="A"),
                      a_tree(an_input("Beryl Crystal", 75, total=None), name="B"))
        self.assertIsNone(self.builder._demand([tree])[(3, "Beryl Crystal")][2])

    def test_an_items_own_promotion_seed_is_not_more_of_it_wanted(self) -> None:
        # A forge that makes two hundred Vicious Claws out of lesser ones wants
        # one Vicious Claw per throw.  Those twenty-eight are part of the two
        # hundred, not twenty-eight more.
        seed = an_input("Vicious Claw", 28, item_id=3)
        promotion = an_input("Vicious Claw", 200, item_id=3, kind="forge", children=[seed])
        tree = a_tree(promotion, a_tree(an_input("Vicious Claw", 20, item_id=3), name="Other"))
        self.assertEqual(220, self.builder._demand([tree])[(3, "Vicious Claw")][0])

    def test_the_node_that_speaks_for_a_thing_is_the_one_that_gets_the_rest(self) -> None:
        # A node reporting what he already holds knows no route; a line wearing
        # its kind says "have" over a shortfall with nothing under it.
        owned = Step("owned", 3, "Beryl Crystal", 50, 0, "confirmed", "", have=50)
        buying = an_input("Beryl Crystal", 200, kind="tp_buy")
        self.builder._demand([a_tree(a_tree(owned, name="A"), a_tree(buying, name="B"))])
        self.assertEqual("tp_buy", self.builder.speaks_for[(3, "Beryl Crystal")].kind)


class WhatHeHoldsIsTheAccountsNumberTests(unittest.TestCase):
    """Not what one node of one tree happened to be handed."""

    def a_plan(self, *, holds: int, reserved: int = 0):
        account = an_account(i3=holds)
        builder = PlanBuilder(graph=a_graph(account),
                              reserved={3: reserved} if reserved else None)
        tree = a_tree(a_tree(an_input("Beryl Crystal", 100, have=20), name="A"))
        from compass.projects.plan import Plan
        plan = Plan(project=Project(name="x"))
        builder.demand = builder._demand([tree])
        builder._walk([tree], plan, set(), depth=0)
        return plan

    def test_have_is_what_the_account_holds(self) -> None:
        line = next(l for l in self.a_plan(holds=1_396).lines if l.step == "Beryl Crystal")
        self.assertEqual(1_396, line.have, "not the fifty one node of the tree was handed")

    def test_what_an_earlier_project_reserved_is_taken_off_it(self) -> None:
        line = next(l for l in self.a_plan(holds=56, reserved=20).lines
                    if l.step == "Beryl Crystal")
        self.assertEqual(36, line.have)

    def test_enough_of_it_is_done(self) -> None:
        line = next(l for l in self.a_plan(holds=500).lines if l.step == "Beryl Crystal")
        self.assertEqual(DONE, line.state)
        self.assertEqual("have", line.kind, "a met need is not work, and says so")


if __name__ == "__main__":                      # pragma: no cover
    unittest.main()
