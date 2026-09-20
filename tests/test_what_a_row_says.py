"""(Block 11, section 7) What a row says, in his words.

His own list, in his own order:

* every row that MAKES something names what it is made from - *"all the things
  you are telling me to craft are missing their actual crafting
  recipe.....................how do we not catch this for fucks sake?"*;
* a forge with a random result says the average that covers the need;
* no raw wiki sentence on a row: a short plain line, and the rest behind the
  small "i";
* a requirement he already meets says nothing;
* no source talk;
* a wallet currency's row says how it is earned in the game's own words;
* the ways list's column is "cost", never "coin", and a seller with no
  waypoint says why.
"""

from __future__ import annotations

import unittest

from compass.account import AccountState, AreaStatus
from compass.graph import Graph
from compass.graph.model import Step
from compass.projects import Line, Plan, PlanBuilder, Project

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world


class ARowThatMakesSomethingTests(unittest.TestCase):
    """What one run takes, how many runs, and what he holds of each."""

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        account = AccountState()
        account.areas["holdings"] = AreaStatus("holdings", True)
        self.graph = Graph(ref, market, account)
        self.builder = PlanBuilder(graph=self.graph)

    def a_row(self, kind: str = "craft", runs: int = 2, gives=None) -> Line:
        step = Step(kind, 1, "Gift of Scales", 2, None, "certain", "",
                    each_run=(("Armored Scale", 100), ("Large Scale", 250)), runs=runs, gives=gives)
        line = Line(state="READY", kind=kind, step="Gift of Scales", need=2, have=0, item_id=1,
                    how="Babyrasta, Weaponsmith 500, any crafting station")
        self.builder._what_it_is_made_from(line, step)
        return line

    def test_the_row_names_every_ingredient_with_its_count(self) -> None:
        line = self.a_row()
        self.assertIn("2 crafts: each 100 Armored Scale + 250 Large Scale", line.how)
        self.assertTrue(line.how.startswith("Babyrasta, Weaponsmith 500, any crafting station,"),
                        line.how)

    def test_one_run_reads_as_a_list_and_not_as_a_count(self) -> None:
        line = self.a_row(runs=1)
        self.assertIn(": 100 Armored Scale + 250 Large Scale", line.how)
        self.assertNotIn("1 crafts", line.how)

    def test_the_forge_calls_its_runs_throws(self) -> None:
        self.assertIn("2 throws: each", self.a_row(kind="forge").how)

    def test_a_random_forge_says_what_it_gives(self) -> None:
        line = self.a_row(kind="forge", gives=(5, 12, 8.5))
        self.assertIn("gives 5 to 12 (about 8.5)", line.how)

    def test_what_he_holds_of_each_is_behind_the_icon(self) -> None:
        # Where the item data of this fixture has no such item, the hover says
        # so rather than a zero: "not counted" is not "you have none".
        line = self.a_row()
        self.assertIn("Armored Scale (", line.explain)
        self.assertIn("Large Scale (", line.explain)
        self.assertNotIn("you have", line.how, "the row says the recipe; the hover says his shelf")

    def test_a_row_that_makes_nothing_is_left_alone(self) -> None:
        step = Step("vendor_buy", 1, "Gift of Scales", 2, None, "certain", "")
        line = Line(state="READY", kind="buy", step="Gift of Scales", need=2, have=0, item_id=1,
                    how="a seller")
        self.builder._what_it_is_made_from(line, step)
        self.assertEqual("a seller", line.how)


class NoRawWikiSentenceTests(unittest.TestCase):
    """A short plain line, and the whole of it behind the icon."""

    def setUp(self) -> None:
        self.root = temp_root()
        ref, market = build_world(self.root)
        self.builder = PlanBuilder(graph=Graph(ref, market, None))

    def test_the_line_is_the_first_sentence_and_names_no_source(self) -> None:
        line = Line(state="READY", kind="earn", step="Legendary Insight", need=1, have=0)
        said = self.builder._in_a_few_words(
            line, "Up to 77 Legendary Insights can be acquired per week. The rest come from "
                  "raids, every daily bounty and 10 quickplay raids.")
        self.assertTrue(said.startswith("Up to 77 Legendary Insights"), said)
        self.assertNotIn("the wiki", said.lower())
        self.assertIn("quickplay raids", line.explain, "the whole of it is behind the icon")

    def test_a_row_with_nothing_to_quote_says_nothing(self) -> None:
        line = Line(state="READY", kind="earn", step="x", need=1, have=0)
        self.assertEqual("", self.builder._in_a_few_words(line, ""))
        self.assertEqual("", line.explain)


class TheWaysListTests(unittest.TestCase):
    """"cost", in whatever it is paid in, and why a seller has no chat code."""

    def a_way(self, **fields):
        from compass.projects.ways import Way

        row = {"key": "vendor:x", "words": "Somebody, Somewhere", "copper": None,
               "wants": 2853, "currency": "Astral Acclaim", "holds": 405}
        row.update(fields)
        return Way(**row)

    def test_a_currency_way_says_what_it_costs_and_what_he_holds(self) -> None:
        said = self.a_way().to_dict()
        self.assertEqual("2,853 Astral Acclaim", said["cost"])
        self.assertEqual("405", said["you_have"])
        self.assertEqual("", said["coin"], "\"0 in coin\" was a number about the wrong thing")

    def test_a_coin_way_says_the_coin(self) -> None:
        said = self.a_way(copper=135250, wants=0, currency="").to_dict()
        self.assertIn("g", said["cost"])
        self.assertEqual("", said["you_have"])

    def test_an_unread_wallet_says_nothing_about_what_he_holds(self) -> None:
        self.assertEqual("", self.a_way(holds=-1).to_dict()["you_have"])

    def test_a_seller_with_no_code_says_why(self) -> None:
        from compass.projects.ways import NO_WAYPOINT, NO_WAYPOINT_WVW, _no_code

        self.assertEqual([NO_WAYPOINT_WVW], _no_code("World vs. World", ""))
        self.assertEqual([NO_WAYPOINT], _no_code("Hall of Memories", ""))
        self.assertEqual([], _no_code("Hall of Memories", "[&BNgJAAA=]"))


class ARequirementHeMeetsTests(unittest.TestCase):
    def test_an_expansion_he_owns_says_nothing(self) -> None:
        from compass.account import AccountState
        from compass.graph.gates import read

        account = AccountState(account_record={"access": ["GuildWars2", "JanthirWilds"]})
        account.areas["account"] = AreaStatus("account", True)
        gate = read("[[Guild Wars 2: Janthir Wilds]]", account)
        self.assertTrue(gate.met)
        self.assertEqual("", gate.says)

    def test_one_he_does_not_own_is_still_said(self) -> None:
        from compass.account import AccountState
        from compass.graph.gates import read

        account = AccountState(account_record={"access": ["GuildWars2"]})
        account.areas["account"] = AreaStatus("account", True)
        gate = read("[[Guild Wars 2: End of Dragons]]", account)
        self.assertFalse(gate.met)
        self.assertIn("End of Dragons", gate.says)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
