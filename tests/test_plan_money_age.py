"""The money on a plan: rates worked out on demand, and an age on every figure.

The audit found a plan that was only correct because a different screen had once
built a cache, and money on it priced from three-day-old prices with nothing on
the screen saying so.  Both halves are tested here: who asks for the rates, and
what the screens say about their age.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.graph.factory import currencies_a_plan_pays_in
from compass.screens import ages

NOW = _dt.datetime(2026, 9, 14, 12, 0, tzinfo=_dt.timezone.utc)


class Reference:
    def __init__(self, currencies) -> None:
        self.currencies = currencies


class Graph:
    def __init__(self, currencies) -> None:
        self.reference = Reference(currencies)


class Line:
    def __init__(self, step="", source="", kind="", ways=()) -> None:
        self.step, self.source, self.kind, self.ways = step, source, kind, list(ways)


class Plan:
    def __init__(self, *lines) -> None:
        self.lines = list(lines)


CURRENCIES = {1: "Coin", 4: "Gem", 15: "Badge of Honor", 26: "WvW Skirmish Claim Ticket",
              23: "Spirit Shard", 39: "Elegy Mosaic"}


class WhichCurrenciesAPlanPaysInTests(unittest.TestCase):
    def graph(self) -> Graph:
        return Graph(CURRENCIES)

    def test_a_currency_line_names_the_currency_it_is(self) -> None:
        plan = Plan(Line(step="Badge of Honor", source="currency"),
                    Line(step="Mystic Coin", source="tp_buy"))
        self.assertEqual({15}, currencies_a_plan_pays_in([plan], self.graph()))

    def test_a_vendor_way_names_what_that_vendor_charges(self) -> None:
        """A way in a line's fold pays in a currency the line itself never does."""
        plan = Plan(Line(step="Spirit of the Jackal", source="tp_buy",
                         ways=[{"currency": "Elegy Mosaic"}, {"currency": ""}]))
        self.assertEqual({39}, currencies_a_plan_pays_in([plan], self.graph()))

    def test_coin_and_gems_are_never_worked_out_from_a_route(self) -> None:
        """Coin is gold already, and the gem rate comes from the exchange."""
        plan = Plan(Line(step="Coin", source="currency"), Line(step="Gem", source="currency"))
        self.assertEqual(set(), currencies_a_plan_pays_in([plan], self.graph()))

    def test_something_that_is_not_a_wallet_currency_matches_nothing(self) -> None:
        plan = Plan(Line(step="Copper-Fed Salvage-o-Matic", source="currency"))
        self.assertEqual(set(), currencies_a_plan_pays_in([plan], self.graph()))

    def test_every_plan_is_asked_not_only_the_open_one(self) -> None:
        first = Plan(Line(step="Badge of Honor", source="currency"))
        second = Plan(Line(step="Spirit Shard", source="currency"))
        self.assertEqual({15, 23}, currencies_a_plan_pays_in([first, second], self.graph()))


class WhatAMoneyLineSaysAboutItsAgeTests(unittest.TestCase):
    def test_it_says_when_the_prices_were_taken_and_how_long_ago(self) -> None:
        said = ages.when("2026-09-14T11:57:00+00:00", NOW)
        self.assertTrue(said.startswith("prices from "), said)
        self.assertTrue(said.endswith("3 min ago"), said)

    def test_three_day_old_prices_read_as_three_days_old(self) -> None:
        """The state the audit found, now said out loud."""
        self.assertIn("days ago", ages.when("2026-09-11T04:25:43+00:00", NOW))

    def test_no_stamp_says_so_rather_than_looking_fresh(self) -> None:
        self.assertEqual("prices: nothing on record says when these were taken",
                         ages.when("", NOW))
        self.assertEqual("prices: nothing on record says when these were taken",
                         ages.when("banana", NOW))

    def test_while_it_is_being_worked_out_it_says_that(self) -> None:
        """Never a blank and never nought: nought is a price, this is an absence."""
        self.assertEqual("currency values being worked out",
                         ages.when("2026-09-14T11:57:00+00:00", NOW, working=True))
        self.assertEqual("currency values being worked out", ages.when("", NOW, working=True))


class WhatTheScreensCarryTests(unittest.TestCase):
    """Every money line on both screens says how old its prices are."""

    def test_the_left_to_spend_tile_carries_an_age(self) -> None:
        from compass.projects import Project
        from compass.projects.plan import Plan as RealPlan
        from compass.screens import projects as screen

        plan = RealPlan(project=Project(name="Conflux", kind="item"))
        boxes = screen._summary_boxes(plan, "2026-09-14T11:57:00+00:00", NOW)
        spend = next(b for b in boxes if b["key"] == "spend")
        self.assertIn("prices from ", spend["sub"])
        self.assertIn("3 min ago", spend["sub"])

    def test_the_do_next_panel_carries_an_age(self) -> None:
        from compass.projects import ProjectStore
        from compass.screens import command as screen

        built = screen.build(ProjectStore([]), {}, prices_from="2026-09-14T11:57:00+00:00",
                             now=NOW)
        self.assertIn("prices from ", built["do_next"]["subline"])

    def test_both_say_the_same_thing_while_the_rates_are_being_worked_out(self) -> None:
        from compass.projects import Project, ProjectStore
        from compass.projects.plan import Plan as RealPlan
        from compass.screens import command as command_screen, projects as projects_screen

        plan = RealPlan(project=Project(name="Conflux", kind="item"))
        spend = next(b for b in projects_screen._summary_boxes(plan, "", NOW, True)
                     if b["key"] == "spend")
        built = command_screen.build(ProjectStore([]), {}, pricing=True, now=NOW)
        self.assertIn("currency values being worked out", spend["sub"])
        self.assertIn("currency values being worked out", built["do_next"]["subline"])



class WhyItIsNotPricedTests(unittest.TestCase):
    """"Not priced" on its own is the one thing the screen must never say."""

    def why(self, **kw):
        from compass.projects.plan import why_not_priced

        return why_not_priced(type("S", (), {"kind": "", "name": "", "note": "", **kw})())

    def test_a_currency_is_earned_not_bought(self) -> None:
        self.assertEqual("it is earned, not bought", self.why(kind="currency"))

    def test_the_engines_own_words_for_it_count_too(self) -> None:
        self.assertEqual("it is earned, not bought",
                         self.why(note="cannot be bought with gold"))
        self.assertEqual("it is earned, not bought",
                         self.why(note="no gold value on record for Elegy Mosaic"))

    def test_anything_else_has_no_listing_anybody_recorded(self) -> None:
        self.assertEqual("no price on record for Essence of Annihilation",
                         self.why(name="Essence of Annihilation"))

    def test_with_no_name_at_all_it_still_says_something(self) -> None:
        self.assertEqual("nothing on record prices it", self.why())

    def test_a_collection_row_with_no_price_says_it_once_and_whole(self) -> None:
        """Block 14: the plan's own "not priced: {why}" pattern and the lookup's
        sentence shared one name, and 36 rows of the sweep said "not priced: not
        priced: {why}"."""
        from compass.projects.plan import NOT_PRICED_AT_ALL, Line, not_priced

        self.assertEqual("not priced: nothing on record prices it", not_priced(NOT_PRICED_AT_ALL))
        self.assertEqual("not priced: nothing on record prices it", Line(state="READY", kind="earn", step="x", need=1, have=0).get)

    def test_the_reason_survives_the_engine_word_stripper(self) -> None:
        """It used to be stripped with the jargon, leaving the cell blank."""
        from compass.projects.plan import _no_engine_talk

        self.assertEqual("not priced: it is earned, not bought",
                         _no_engine_talk("not priced: it is earned, not bought",
                                         only_jargon=True))

    def test_the_engines_own_list_of_names_is_still_stripped_from_a_how(self) -> None:
        from compass.projects.plan import _no_engine_talk

        self.assertEqual("", _no_engine_talk("not priced: Agate Orb, Sapphire Orb"))

    def test_the_summary_tile_says_why_as_well(self) -> None:
        from compass.projects.plan import Summary

        self.assertEqual("not priced: nothing on this plan has a gold figure",
                         Summary(left_to_spend=None).spend_text())
if __name__ == "__main__":  # pragma: no cover
    unittest.main()
