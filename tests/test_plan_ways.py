"""The ways fold: what a plan line could do instead, and what it will not guess."""

from __future__ import annotations

import json
import unittest
from dataclasses import dataclass, field
from typing import Any

from compass.graph.curated import VendorCost, VendorOffer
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


def offer(vendor: str, currency_id: int, each: int, *, weekly: int | None = None,
          daily: int | None = None, requirement: str = "", also_at: int = 0,
          where: tuple[str, ...] = ()) -> VendorOffer:
    """A vendor offer as the cost model walks it: the thing that carries a cap."""
    return VendorOffer(id=1, vendor_id=1, vendor_name=vendor, item_id=19976, quantity=1,
                       costs=(VendorCost("currency", currency_id, each),),
                       daily_cap=daily, weekly_cap=weekly, total_cap=None, character_cap=None,
                       requirement=requirement, locations=where, x=None, y=None, also_at=also_at)


class Offers:
    def __init__(self, *found: VendorOffer) -> None:
        self.found = found

    def vendor_offers(self, item_id: int) -> tuple[VendorOffer, ...]:
        return self.found


class Season:
    loaded = True

    def ending_words(self, *, this_one: bool = False) -> str:
        return f"{'this one' if this_one else 'this season'} ends 15 September"


class FakeGraph:
    """Only the parts a way asks for: the offers, and when the season ends."""

    def __init__(self, *found: VendorOffer) -> None:
        self.curated = Offers(*found)
        self.vault = Season()
        self.places = None
        self.gw2app = None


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

    def test_a_way_that_costs_a_currency_says_what_it_costs(self) -> None:
        # "0 in coin" was a number about the wrong thing: what it costs is the
        # currency, and what he holds of it stands beside it (block 11,
        # section 7, his item 11).
        vault = next(w for w in self.ways() if "Wizard's Vault" in w.words)
        self.assertIsNone(vault.copper)
        said = vault.to_dict()
        self.assertEqual("", said["coin"])
        self.assertEqual("2,853 Astral Acclaim", said["cost"])
        self.assertEqual("405", said["you_have"])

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

    def test_a_way_he_cannot_pay_for_never_says_now(self) -> None:
        """Nothing caps how many Manfred will sell, so the vendor is "now". The
        vendor is not the question: he is 1,897 Magnetite Shards short, and a
        time column reading "now" beside "you have 1,273" is a lie."""
        manfred = next(w for w in self.ways() if "Manfred" in w.words)
        self.assertEqual("short by 1,897 Magnetite Shard", manfred.time)
        self.assertEqual(1897, manfred.short_by)
        self.assertEqual("Magnetite Shard", manfred.short_currency)
        self.assertIsNone(manfred.days, "words that are not a number are not ranked")

    def test_with_a_measured_pace_it_is_how_long_earning_them_takes(self) -> None:
        """The plan knows how fast he earns it, so the way takes that long and
        "fastest" can weigh it against every other."""
        found = ways.ways_for(a_line(), data=self.data, account=self.account,
                              currencies=CURRENCIES, earn_pace={"Magnetite Shard": 150})
        manfred = next(w for w in found if "Manfred" in w.words)
        self.assertEqual("13 d", manfred.time, "1,897 short at 150 a day, rounded up")
        self.assertEqual(13, manfred.days)

    def test_a_way_he_can_pay_for_still_says_now(self) -> None:
        rich = ways.ways_for(a_line(), data=self.data,
                             account=Wallet(**{"Astral Acclaim": 99999,
                                               "Magnetite Shard": 99999}),
                             currencies=CURRENCIES)
        manfred = next(w for w in rich if "Manfred" in w.words)
        self.assertEqual("", manfred.short)
        self.assertEqual("now", manfred.time)

    def test_no_fold_row_says_now_while_it_says_he_is_short(self) -> None:
        """The truth the owner asked for by name, over every way in the fold."""
        for way in self.ways():
            if way.short:
                self.assertNotEqual("now", way.time, way.words)

    def test_no_way_in_the_fold_has_an_empty_time(self) -> None:
        for way in self.ways():
            self.assertNotEqual("", way.time, way.words)


class ThePaceOfAWayTests(unittest.TestCase):
    """The time column, out of the offer's own cap - never out of the air."""

    def setUp(self) -> None:
        self.data = Facts(**{"Mystic Coin": [
            sells("Manfred Njallson", "Magnetite Shard", 10, where="Lion's Arch Aerodrome"),
            sells("Wizard's Vault", "Astral Acclaim", 9),
        ]})
        self.account = Wallet(**{"Astral Acclaim": 405, "Magnetite Shard": 1273})
        self.account.vault_limits = {19976: 60}
        self.graph = FakeGraph(offer("Manfred Njallson", 1, 10, weekly=10,
                                     where=("Lion's Arch Aerodrome",)),
                               offer("Wizard's Vault", 0, 9))

    def ways(self, **kw: Any) -> list[ways.Way]:
        line = a_line()
        line.item_id = 19976
        return ways.ways_for(line, data=self.data, account=self.account,
                             currencies=CURRENCIES, graph=self.graph, **kw)

    def test_a_weekly_cap_becomes_weeks(self) -> None:
        """317 to get, ten a week: thirty-two weeks, and the row says both."""
        manfred = next(w for w in self.ways() if "Manfred" in w.words)
        self.assertEqual("32 weeks", manfred.time)
        self.assertIn("10 a week", manfred.after)
        self.assertEqual(32 * 7, manfred.days)

    def test_the_vaults_season_is_a_season_and_not_a_number_of_days(self) -> None:
        vault = next(w for w in self.ways() if "Wizard's Vault" in w.words)
        self.assertIn("60 a season", vault.after)
        self.assertEqual("more than one season · this one ends 15 September", vault.time)
        self.assertIsNone(vault.days, "nobody publishes how long the next season is")

    def test_a_daily_cap_becomes_days(self) -> None:
        graph = FakeGraph(offer("Whispers of Wind", 1, 1, daily=1))
        data = Facts(**{"Mystic Coin": [sells("Whispers of Wind", "Magnetite Shard", 1)]})
        line = a_line()
        line.item_id = 19976
        found = ways.ways_for(line, data=data, account=self.account,
                              currencies=CURRENCIES, graph=graph)
        theirs = next(w for w in found if "Whispers" in w.words)
        self.assertEqual("317 days, one a day", theirs.time)
        self.assertEqual(317, theirs.days)

    def test_a_way_longer_than_the_project_says_so_and_is_never_chosen(self) -> None:
        found = self.ways(project="Coalescence", days=8, plan_for=ways.FASTEST)
        manfred = next(w for w in found if "Manfred" in w.words)
        self.assertEqual("longer than Coalescence's 8", manfred.too_long)
        self.assertFalse(manfred.in_use)

    def test_planned_for_speed_the_quickest_way_that_fits_is_in_use(self) -> None:
        found = self.ways(project="Coalescence", days=8, plan_for=ways.FASTEST)
        in_use = [w for w in found if w.in_use]
        self.assertEqual(1, len(in_use))
        self.assertEqual(0, in_use[0].days, "the trading post is now")

    def test_a_way_that_charges_a_currency_carries_how_short_he_is(self) -> None:
        """A line planned for speed says "75 Elegy Mosaic, now"; the fold it was
        chosen from was the only place that said he has sixty-five."""
        found = self.ways(project="Coalescence", days=8, plan_for=ways.FASTEST)
        vault = next(w for w in found if "Wizard's Vault" in w.words)
        self.assertEqual("needs 2,853 Astral Acclaim, you have 405", vault.short)

    def test_planned_for_speed_a_pick_of_his_still_wins(self) -> None:
        found = self.ways(project="Coalescence", days=8, plan_for=ways.FASTEST,
                          picked={"key": "vendor:Manfred Njallson"})
        self.assertEqual(["vendor:Manfred Njallson"], [w.key for w in found if w.in_use])

    def test_a_festival_vendor_is_not_one_of_the_three_while_the_festival_is_off(self) -> None:
        """The route already refuses it; the fold must not offer what the route
        will not walk, and the next cheapest way takes the place."""
        data = Facts(**{"Mystic Coin": [
            sells("Super Adventure Box Weekly Trader", "Astral Acclaim", 5),
            sells("Wizard's Vault", "Astral Acclaim", 9),
            sells("Manfred Njallson", "Magnetite Shard", 10, where="Lion's Arch Aerodrome"),
        ]})
        graph = FakeGraph(offer("Super Adventure Box Weekly Trader", 0, 5, weekly=3,
                                requirement="the festival Super Adventure Festival"),
                          offer("Wizard's Vault", 0, 9),
                          offer("Manfred Njallson", 1, 10, weekly=10))
        line = a_line()
        line.item_id = 19976
        said = [w.words for w in ways.ways_for(line, data=data, account=self.account,
                                               currencies=CURRENCIES, graph=graph)]
        self.assertFalse(any("Super Adventure" in w for w in said), said)
        self.assertTrue(any("Manfred" in w for w in said), said)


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
