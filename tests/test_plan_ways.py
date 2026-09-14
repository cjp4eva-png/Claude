"""The ways fold: what a plan line could do instead, and what it will not guess."""

from __future__ import annotations

import json
import unittest
from dataclasses import dataclass, field
from typing import Any

from compass.projects import ways
from compass.projects.model import DEFAULT_PLAN_FOR, PLAN_FOR, Project, ProjectStore
from compass.projects.plan import Line


@dataclass
class Fact:
    property: str
    extra: dict[str, Any] = field(default_factory=dict)


class Facts:
    """Stands in for the wiki's acquisition data."""

    def __init__(self, **pages: list[Fact]) -> None:
        self.pages = pages

    def for_page(self, name: str, group: str = "") -> list[Fact]:
        return self.pages.get(name, [])


def cost(currency: str, each: int) -> str:
    return json.dumps({"Has item currency": {"item": [currency]},
                       "Has item value": {"item": [str(each)]}})


def sells(vendor: str, currency: str, each: int, *, where: str = "",
          historical: str = "f") -> Fact:
    extra = {"Has vendor": [vendor], "Has item cost": [cost(currency, each)],
             "Is historical": [historical]}
    if where:
        extra["Located in"] = [where]
    return Fact("Sells item", extra)


class Wallet:
    """An account whose wallet has been read."""

    def __init__(self, **held: int) -> None:
        self.held = held

    def area_observed(self, area: str) -> bool:
        return area == "wallet"

    @property
    def wallet(self) -> dict[int, int]:
        return {i: v for i, (_, v) in enumerate(self.held.items())}


CURRENCIES = {0: "Astral Acclaim", 1: "Magnetite Shard"}


class UnreadWallet:
    def area_observed(self, area: str) -> bool:
        return False

    wallet: dict[int, int] = {}


def a_line(step: str = "Mystic Coin", *, need: int = 503, have: int = 186,
           how: str = "uses up 186 you hold; obtaining the other 317: "
                      "bought up the sell listings, lowest 2g 00s 99c each",
           copper: int | None = 6_376_901) -> Line:
    line = Line(state="READY", kind="buy", step=step, need=need, have=have, how=how)
    line.get_copper = copper
    return line


class TheWaysOfGettingTheRestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = Facts(**{"Mystic Coin": [
            sells("Manfred Njallson", "Magnetite Shard", 10, where="Lion's Arch Aerodrome"),
            sells("Wizard's Vault", "Astral Acclaim", 9),
        ]})
        self.account = Wallet(**{"Astral Acclaim": 405, "Magnetite Shard": 1273})

    def ways(self, **kw: Any) -> list[ways.Way]:
        return ways.ways_for(a_line(), data=self.data, account=self.account,
                             currencies=CURRENCIES, **kw)

    def test_the_way_in_use_is_the_one_the_plan_is_walking(self) -> None:
        first = self.ways()[0]
        self.assertTrue(first.in_use)
        self.assertEqual("bought up the sell listings, lowest 2g 00s 99c each", first.words)

    def test_a_priced_way_leads_and_the_currency_ways_follow_it(self) -> None:
        """"0 in coin" is not cheaper than 643 gold: it is a different question,
        and one he cannot answer until he has the Astral Acclaim."""
        said = [w.words for w in self.ways()]
        self.assertTrue(said[0].startswith("bought up"), said)
        self.assertIn("Wizard's Vault", said[1])
        self.assertIn("Manfred Njallson", said[2])

    def test_a_currency_way_says_how_short_he_is(self) -> None:
        vault = next(w for w in self.ways() if "Wizard's Vault" in w.words)
        self.assertEqual("needs 2,853 Astral Acclaim, you have 405", vault.short)
        manfred = next(w for w in self.ways() if "Manfred" in w.words)
        self.assertEqual("needs 3,170 Magnetite Shard, you have 1,273", manfred.short)

    def test_a_vendor_carries_the_place_he_stands_in(self) -> None:
        manfred = next(w for w in self.ways() if "Manfred" in w.words)
        self.assertEqual("Lion's Arch Aerodrome", manfred.place)
        self.assertIn("Lion's Arch Aerodrome", manfred.words)

    def test_a_way_that_costs_a_currency_says_so_rather_than_nothing(self) -> None:
        vault = next(w for w in self.ways() if "Wizard's Vault" in w.words)
        self.assertIsNone(vault.copper)
        self.assertEqual("0 in coin", vault.to_dict()["coin"])

    def test_an_unread_wallet_never_says_he_is_short(self) -> None:
        found = ways.ways_for(a_line(), data=self.data, account=UnreadWallet(),
                              currencies=CURRENCIES)
        for way in found:
            self.assertEqual("", way.short, "nobody has read the wallet")

    def test_a_vendor_who_stopped_selling_it_is_not_a_way(self) -> None:
        data = Facts(**{"Mystic Coin": [
            sells("Gone Vendor", "Astral Acclaim", 9, historical="t"),
            sells("Wizard's Vault", "Astral Acclaim", 9),
        ]})
        said = [w.words for w in ways.ways_for(a_line(), data=data, account=self.account,
                                               currencies=CURRENCIES)]
        self.assertFalse(any("Gone Vendor" in w for w in said), said)

    def test_three_at_most(self) -> None:
        data = Facts(**{"Mystic Coin": [sells(f"Vendor {n}", "Astral Acclaim", n)
                                        for n in range(1, 9)]})
        self.assertEqual(3, len(ways.ways_for(a_line(), data=data, account=self.account,
                                              currencies=CURRENCIES)))

    def test_the_fold_says_what_the_ways_are_ways_of(self) -> None:
        self.assertEqual("the three cheapest ways for the other 317, by coin",
                         ways.fold_words(317))

    def test_a_line_with_one_way_has_nothing_to_fold(self) -> None:
        self.assertEqual(1, len(ways.ways_for(a_line(), data=Facts(), account=self.account,
                                              currencies=CURRENCIES)))

    def test_the_pace_is_left_blank_rather_than_invented(self) -> None:
        """A vendor's weekly limit is what turns 3,170 shards into 32 weeks, and
        no dataset on this machine records it."""
        manfred = next(w for w in self.ways() if "Manfred" in w.words)
        self.assertEqual("", manfred.time)


class ThePickTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = Facts(**{"Mystic Coin": [
            sells("Wizard's Vault", "Astral Acclaim", 9)]})

    def test_with_no_pick_the_plans_own_way_is_in_use(self) -> None:
        found = ways.ways_for(a_line(), data=self.data)
        self.assertTrue(found[0].in_use)
        self.assertEqual(["in use"], [w.to_dict()["state"] for w in found if w.in_use])

    def test_a_picked_way_is_the_one_in_use_and_the_others_offer_themselves(self) -> None:
        found = ways.ways_for(a_line(), data=self.data,
                              picked={"key": "vendor:Wizard's Vault"})
        in_use = [w for w in found if w.in_use]
        self.assertEqual(1, len(in_use))
        self.assertIn("Wizard's Vault", in_use[0].words)
        self.assertEqual(["let Compass choose"], [w.to_dict()["action"] for w in in_use])
        self.assertEqual(["use this"],
                         [w.to_dict()["action"] for w in found if not w.in_use])


class ThePlanForSwitchTests(unittest.TestCase):
    def test_cheapest_is_the_default(self) -> None:
        self.assertEqual("cheapest", DEFAULT_PLAN_FOR)
        self.assertEqual(("cheapest", "fastest"), PLAN_FOR)
        self.assertEqual("cheapest", Project(name="Conflux").plan_for)

    def test_a_project_saved_before_this_existed_loads_as_cheapest(self) -> None:
        """The field did not exist, so the file does not carry it - and every
        project he already has must come back unchanged."""
        store = ProjectStore()
        store.projects.append(Project(**{"name": "Conflux", "priority": "High"}))
        self.assertEqual("cheapest", store.get("Conflux").plan_for)

    def test_he_can_flip_it_and_nothing_else_can(self) -> None:
        store = ProjectStore([Project(name="Conflux")])
        self.assertTrue(store.set_plan_for("Conflux", "fastest"))
        self.assertEqual("fastest", store.get("Conflux").plan_for)
        self.assertFalse(store.set_plan_for("Conflux", "prettiest"))
        self.assertEqual("fastest", store.get("Conflux").plan_for)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
