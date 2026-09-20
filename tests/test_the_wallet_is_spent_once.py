"""(Block 11, section 5) What he holds is spent first, and counted once.

His rule of 20 September: "it should obviously see what i own and suggest i buy
things with what i already have, and then show me the other way too to get the
rest and should say it."

Two faults it answers, both measured on his own data:

* The Ascension wants 125 PvP League Tickets over five purchases and he holds
  60.  The ticket row read "need 70, have 60" - the plan counted only what his
  own sixty had not already paid for, and then set the whole sixty against it.
  The truth is 125 wanted, 60 held, 65 to earn.
* He holds 1,630 Static Charge and the plan told him to go and earn five Cases
  of Captured Lightning, while a seller on that map hands one over for 250
  Static Charge.
"""

from __future__ import annotations

import unittest

from compass.account import AccountState, AreaStatus
from compass.everywhere import Ingredient, Way
from compass.graph import Graph
from compass.projects import Line, Plan, PlanBuilder, Project, READY, WAITING

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world


class AWalletThatSaysWhatItBuys:
    """A lookup with one seller in it, who takes a currency."""

    def __init__(self, each: int = 250, currency: str = "Static Charge",
                 seller: str = "Astral Ward Protector, Wizard's Ascent") -> None:
        self.way = Way(kind="buy", words=seller, source="test", place="Wizard's Ascent",
                       waypoint="[&BCsOAAA=]",
                       ingredients=(Ingredient(item_id=None, quantity=each, name=currency,
                                               currency_id=72),))

    def ways(self, *, item_id=None, name=""):
        return (self.way,)


class WhatHeHoldsIsSpentFirstTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        account = AccountState(wallet={72: 1630})
        account.areas["wallet"] = AreaStatus("wallet", True)
        self.graph = Graph(ref, market, account)
        self.builder = PlanBuilder(graph=self.graph)
        self.builder._everywhere = AWalletThatSaysWhatItBuys()
        self.builder._currency_ids = {"Static Charge": 72}

    def a_plan(self, *lines: Line) -> Plan:
        plan = Plan(project=Project(name="x"))
        plan.lines = list(lines)
        self.builder._spend_what_he_holds(plan)
        return plan

    def test_the_row_says_what_his_wallet_buys_now(self) -> None:
        line = Line(state=WAITING, kind="earn", step="Case of Captured Lightning", need=5,
                    have=0, item_id=100267, how="one of 2 containers")
        self.a_plan(line)
        self.assertEqual("5 now: 1,250 Static Charge", line.get)
        self.assertIn("buy all 5 now from Astral Ward Protector", line.how)
        self.assertIn("with 1,250 of your 1,630 Static Charge", line.how)
        self.assertEqual(READY, line.state, "his own wallet pays for it, so it is not waiting")
        self.assertIn("[&BCsOAAA=]", line.waypoints)

    def test_what_the_wallet_cannot_cover_keeps_the_way_it_had(self) -> None:
        line = Line(state=WAITING, kind="earn", step="Pouch of Stardust", need=5, have=0,
                    item_id=100269, how="one of 2 containers: Amnytas: Hero's Choice Chest")
        self.builder._everywhere = AWalletThatSaysWhatItBuys(each=250, currency="Static Charge")
        self.graph.account.wallet[72] = 355
        self.a_plan(line)
        self.assertEqual("1 now: 250 Static Charge", line.get)
        self.assertIn("buy 1 now", line.how)
        self.assertIn("Amnytas: Hero's Choice Chest", line.how, "the other way is still on the row")
        self.assertEqual(WAITING, line.state)

    def test_the_same_wallet_is_never_handed_to_two_rows(self) -> None:
        # Five purchases, sixty tickets: the plan used to tell him he could make
        # all five now, 125 tickets' worth.
        self.graph.account.wallet[30] = 60
        self.builder._currency_ids = {"PvP League Ticket": 30}
        self.builder._everywhere = AWalletThatSaysWhatItBuys(
            each=25, currency="PvP League Ticket", seller="League Vendor, Hall of Memories")
        cheap = Line(state=READY, kind="buy", step="Certificate of Support", need=1, have=0,
                     item_id=1, how="League Vendor")
        dear = Line(state=READY, kind="buy", step="Elite's Wings of Glory", need=1, have=0,
                    item_id=2, how="League Vendor")
        self.a_plan(cheap, dear)
        self.assertIn("with 25 of your 60", cheap.how)
        self.assertIn("with 25 of your 35", dear.how, "what the first row left, not the whole again")

    def test_a_row_the_wallet_cannot_reach_at_all_is_left_alone(self) -> None:
        self.graph.account.wallet[72] = 10
        line = Line(state=WAITING, kind="earn", step="Case of Captured Lightning", need=5,
                    have=0, item_id=100267, how="one of 2 containers")
        self.a_plan(line)
        self.assertEqual("one of 2 containers", line.how)
        self.assertEqual(WAITING, line.state)

    def test_a_done_row_is_never_rewritten(self) -> None:
        line = Line(state="DONE", kind="have", step="Case of Captured Lightning", need=5,
                    have=5, item_id=100267, how="you already hold them")
        self.a_plan(line)
        self.assertEqual("you already hold them", line.how)


class AWalletCurrencyIsCountedWholeTests(unittest.TestCase):
    """The ticket row: what the PLAN wants, not what his own sixty left over."""

    def test_every_node_counts_even_where_the_wallet_covers_it(self) -> None:
        from compass.graph.model import Step

        root = temp_root()
        ref, market = build_world(root)
        account = AccountState(wallet={30: 60})
        account.areas["wallet"] = AreaStatus("wallet", True)
        builder = PlanBuilder(graph=Graph(ref, market, account))
        # The five purchases of The Ascension, as the cost model hands them over:
        # the first three fully paid for out of the wallet, the last two not.
        nodes = [Step("vendor_buy", 1, "Certificate of Support", 5, None, "certain",
                      children=[Step("currency", None, "PvP League Ticket", 25, None, "certain",
                                     have=25)]),
                 Step("vendor_buy", 2, "Recruit's Wings of Glory", 1, None, "certain",
                      children=[Step("currency", None, "PvP League Ticket", 10, None, "certain",
                                     have=10)]),
                 Step("vendor_buy", 3, "Champion's Wings of Glory", 1, None, "certain",
                      children=[Step("currency", None, "PvP League Ticket", 30, None, "certain",
                                     have=5)])]
        wanted = builder._demand(nodes)
        self.assertEqual((65, 40, None), wanted[(None, "PvP League Ticket")][:3],
                         "25 + 10 + 30 wanted, and 25 + 10 + 5 of them already paid from the wallet")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
