"""Shared places: the journeys two projects have in common."""

from __future__ import annotations

import unittest

from compass.projects import places
from compass.projects.model import Project, ProjectStore
from compass.projects.plan import Line, Plan

FORGE = "any Mystic Forge, Lion's Arch, Mystic Plaza"
BABYRASTA = "Babyrasta, Weaponsmith 500, any crafting station"
MIYANI = "Miyani, Trader's Forum; nearest waypoint Trader's Forum Waypoint (Lion's Arch)"


def a_line(step: str, *, source: str = "tp_buy", how: str = "trading post",
           need: int = 1, have: int = 0, waypoints: tuple[str, ...] = ()) -> Line:
    line = Line(state="READY", kind="buy", step=step, need=need, have=have, how=how,
                source=source)
    line.waypoints = list(waypoints)
    return line


def a_world(*plans: tuple[str, list[Line]]) -> tuple[ProjectStore, dict[str, Plan]]:
    store = ProjectStore()
    built: dict[str, Plan] = {}
    for name, lines in plans:
        project = Project(name=name, priority="High", item_id=1, started_at="2026-09-01")
        store.projects.append(project)
        plan = Plan(project=project)
        plan.lines = lines
        built[name] = plan
    return store, built


class TheSamePlaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store, self.plans = a_world(
            ("Conflux", [
                a_line("Ancient Bone", source="forge", how=FORGE),
                a_line("Armored Scale", source="forge", how=FORGE),
                a_line("Philosopher's Stone", source="vendor_buy", how=MIYANI, need=848,
                       waypoints=("[&BBAEAAA=]",)),
                a_line("Gift of Blood", source="craft", how=BABYRASTA),
                a_line("Large Bone", source="tp_buy"),
                a_line("Memory of Battle", source="tp_buy"),
            ]),
            ("Coalescence", [
                a_line("Amalgamated Gemstone", source="forge", how=FORGE),
                a_line("Philosopher's Stone", source="vendor_buy", how=MIYANI, need=2248,
                       waypoints=("[&BBAEAAA=]",)),
                a_line("Gift of Claws", source="craft", how=BABYRASTA),
                a_line("Gift of Scales", source="craft", how=BABYRASTA),
                a_line("Large Bone", source="tp_buy"),
                a_line("Large Claw", source="tp_buy"),
            ]))
        self.found = {p.what: p for p in places.shared_places(
            self.store, self.plans, forge_waypoint="[&BPMJAAA=]")}

    def test_the_forge_is_one_trip_for_every_step_that_goes_through_it(self) -> None:
        forge = self.found["any Mystic Forge"]
        self.assertEqual("3 forge steps", forge.for_what)
        self.assertEqual([("Conflux", 2), ("Coalescence", 1)], forge.projects)
        self.assertEqual("[&BPMJAAA=]", forge.waypoint)

    def test_a_vendor_both_projects_visit_names_what_each_buys(self) -> None:
        miyani = self.found["Miyani, Trader's Forum"]
        self.assertEqual("Philosopher's Stones", miyani.for_what)
        self.assertEqual({"Conflux": 848, "Coalescence": 2248}, dict(miyani.projects))
        self.assertEqual("[&BBAEAAA=]", miyani.waypoint)

    def test_a_crafter_counts_the_gifts_not_the_projects(self) -> None:
        who = self.found["Babyrasta, Weaponsmith 500"]
        self.assertEqual("3 gifts to craft", who.for_what)
        self.assertEqual({"Conflux": 1, "Coalescence": 2}, dict(who.projects))

    def test_the_trading_post_lists_only_what_both_buy(self) -> None:
        tp = self.found["the trading post"]
        self.assertEqual("Large Bone", tp.for_what)

    def test_every_count_equals_the_lines_it_was_built_from(self) -> None:
        """The one thing this table must never do is drift from the plans."""
        forge = self.found["any Mystic Forge"]
        for name, count in forge.projects:
            with self.subTest(project=name):
                lines = [l for l in self.plans[name].lines if l.source == "forge"]
                self.assertEqual(len(lines), count)
        miyani = self.found["Miyani, Trader's Forum"]
        for name, count in miyani.projects:
            with self.subTest(project=name):
                lines = [l for l in self.plans[name].lines
                         if l.source == "vendor_buy" and l.step == "Philosopher's Stone"]
                self.assertEqual(sum(l.need - l.have for l in lines), count)


class OnlySharedPlacesTests(unittest.TestCase):
    def test_a_vendor_one_project_visits_is_that_projects_errand(self) -> None:
        store, plans = a_world(
            ("Conflux", [a_line("Certificate of Heroics", source="vendor_buy",
                                how="Legendary Retired Commander Burn Razor, Armistice Bastion")]),
            ("Coalescence", [a_line("Large Bone", source="tp_buy")]))
        self.assertEqual([], [p.what for p in places.shared_places(store, plans)])

    def test_an_activity_one_project_does_is_that_projects_work(self) -> None:
        """The panel answers what these projects have in common.  World versus
        World for Conflux alone, and raids for Coalescence alone, are each one
        project's own work, and a row naming one project answers nothing."""
        store, plans = a_world(
            ("Conflux", [a_line("WvW Skirmish Claim Ticket", source="currency",
                                how="WvW skirmish rewards"),
                         a_line("Gift of Battle", source="unknown",
                                how="the Gift of Battle reward track in WvW - World versus World")]),
            ("Coalescence", [a_line("Legendary Insight", source="currency", how="raids")]))
        self.assertEqual([], [p.what for p in places.shared_places(store, plans)])

    def test_an_activity_both_projects_do_is_shared_like_any_other_place(self) -> None:
        store, plans = a_world(
            ("Conflux", [a_line("WvW Skirmish Claim Ticket", source="currency",
                                how="WvW skirmish rewards")]),
            ("Coalescence", [a_line("Memory of Battle", source="currency",
                                    how="WvW skirmish rewards")]))
        found = {p.what: p for p in places.shared_places(store, plans)}
        self.assertIn("WvW - World versus World", found)
        self.assertEqual({"Conflux", "Coalescence"},
                         {n for n, _ in found["WvW - World versus World"].projects})

    def test_every_row_names_at_least_two_projects(self) -> None:
        store, plans = a_world(
            ("Conflux", [a_line("Ancient Bone", source="forge", how=FORGE),
                         a_line("WvW Skirmish Claim Ticket", source="currency",
                                how="WvW skirmish rewards")]),
            ("Coalescence", [a_line("Mystic Clover", source="forge", how=FORGE),
                             a_line("Legendary Insight", source="currency", how="raids")]))
        for place in places.shared_places(store, plans):
            self.assertGreater(len(place.projects), 1, place.what)

    def test_one_project_on_its_own_shares_no_place(self) -> None:
        store, plans = a_world(("Conflux", [a_line("Ancient Bone", source="forge", how=FORGE)]))
        self.assertEqual([], [p.what for p in places.shared_places(store, plans)])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
