"""The Projects screen: the view it builds, the plan it prints, and the routes.

The layout itself is the owner's and is not up for testing.  What is tested is
that the screen fills it in from one shared column list, says where every number
comes from, and never shows a figure it has made up.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.graph import Graph
from compass.projects import (
    COLUMNS,
    Claim,
    Earned,
    EarnedTable,
    Overlap,
    PlanBuilder,
    Project,
    ProjectStore,
    Reservations,
    SHOWN,
    plan_all,
)
from compass.screens import projects as screen

from tests.test_projects_plan import build_world
from tests.compass_support import temp_root


class TheViewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)
        self.store = ProjectStore([
            Project(name="Aurora", item_id=5, priority="High", started_at="2026-02-01T00:00:00+00:00"),
            Project(name="Vision", item_id=6, priority="Medium", started_at="2026-01-01T00:00:00+00:00"),
        ])
        self.plans, self.reservations = plan_all(self.store, graph=self.graph)

    def view(self, **kwargs):
        return screen.build(self.store, self.plans, self.reservations, [], **kwargs)

    def test_the_first_project_in_the_order_is_the_one_open(self) -> None:
        view = self.view()
        self.assertEqual("Aurora", view.open_project)
        self.assertTrue(view.tabs[0]["open"])
        self.assertFalse(view.tabs[1]["open"])

    def test_asking_for_a_project_opens_that_one(self) -> None:
        view = self.view(open_name="Vision")
        self.assertEqual("Vision", view.open_project)
        self.assertEqual("Vision", view.header["name"])

    def test_ten_tabs_are_shown_and_the_rest_fold(self) -> None:
        store = ProjectStore([Project(name=f"P{i}", item_id=2, started_at=f"2026-01-{i:02d}")
                              for i in range(1, 14)])
        plans, reservations = plan_all(store, graph=self.graph)
        view = screen.build(store, plans, reservations, [])
        self.assertEqual(screen.TABS, len(view.tabs))
        self.assertEqual(3, len(view.folded))

    def test_a_finished_project_folds_away_and_says_when_it_finished(self) -> None:
        self.store.projects.append(Project(name="Twilight", item_id=2,
                                           done_at="2026-08-30T16:00:00+00:00"))  # midday: his day too (block 58, 4)
        plans, reservations = plan_all(self.store, graph=self.graph)
        view = screen.build(self.store, plans, reservations, [])
        folded = [t for t in view.folded if t["name"] == "Twilight"]
        self.assertEqual(1, len(folded))
        self.assertEqual("Done: Twilight", folded[0]["label"])
        self.assertIn("2026-08-30", folded[0]["note"])

    def test_the_header_carries_the_priority_in_capitals_and_the_removal_question(self) -> None:
        header = self.view().header
        self.assertEqual("HIGH", header["chip"])
        self.assertEqual("High", header["priority"])
        self.assertEqual("Remove Aurora?", header["remove_asks"])

    def test_five_boxes_in_the_design_s_order_each_saying_where_its_number_comes_from(self) -> None:
        # Five since 2026-09-20: "Not known" stands beside "Blocked" so that
        # "Blocked 0" can never sit above a row nobody knows how to get.
        boxes = self.view().summary
        self.assertEqual(["Progress", "Left to spend", "Time left", "Blocked", "Not known"],
                         [b["title"] for b in boxes])
        self.assertEqual(["t3", "t1", "t4", "t5", "t6"], [b["tint"] for b in boxes])
        for box in boxes:
            self.assertTrue(box["sub"], f"the {box['title']} box does not say where its number comes from")

    def test_the_progress_box_carries_a_bar_and_the_others_do_not(self) -> None:
        boxes = {b["key"]: b for b in self.view().summary}
        self.assertIn("bar", boxes["progress"])
        self.assertNotIn("bar", boxes["spend"])

    def test_the_time_box_says_what_sets_the_waiting(self) -> None:
        box = next(b for b in self.view().summary if b["key"] == "time")
        self.assertTrue("waiting set by" in box["sub"] or "nothing in this plan has to wait" in box["sub"],
                        box["sub"])

    def test_the_blocked_box_names_the_first_blocked_step_or_says_nothing_is(self) -> None:
        box = next(b for b in self.view().summary if b["key"] == "blocked")
        self.assertTrue(box["sub"])

    def test_the_not_known_box_names_the_first_of_them_or_says_there_are_none(self) -> None:
        box = next(b for b in self.view().summary if b["key"] == "not-known")
        plan = self.plans["Aurora"]
        unknown = [l for l in plan.lines if l.state == "NOT KNOWN"]
        self.assertEqual(f"{len(unknown):,} step" + ("" if len(unknown) == 1 else "s"), box["value"])
        if unknown:
            self.assertIn(unknown[0].step, box["sub"])
        else:
            self.assertEqual("Compass knows a way for every step", box["sub"])

    def test_the_columns_are_the_shared_list_with_their_widths(self) -> None:
        view = self.view()
        self.assertEqual([c.key for c in COLUMNS], [c["key"] for c in view.columns])
        self.assertEqual([c.label for c in COLUMNS], [c["label"] for c in view.columns])
        # 104px for the state: NOT KNOWN reads on one line (2026-09-20).
        self.assertEqual(["104px", "70px", "1 1 300px", "60px", "60px", "120px", "100px",
                          "1.5 1 260px", "190px"], [c["width"] for c in view.columns])

    def test_every_line_is_sent_and_the_screen_is_told_how_many_to_show(self) -> None:
        view = self.view()
        self.assertEqual(len(self.plans["Aurora"].lines), len(view.lines))
        self.assertEqual(SHOWN, view.shown)
        self.assertEqual(len(view.lines), view.total)

    def test_the_subtitle_says_how_many_of_how_many_only_when_some_are_folded(self) -> None:
        short = self.plans["Aurora"]
        text = screen.subtitle(short)
        if len(short.lines) <= SHOWN:
            self.assertNotIn("shown", text)
        else:
            self.assertIn(f"of {len(short.lines)} shown", text)

    def test_no_projects_at_all_says_what_to_do_rather_than_showing_an_empty_frame(self) -> None:
        view = screen.build(ProjectStore(), {}, Reservations(), [])
        self.assertIn("New project", view.empty)
        self.assertEqual([], view.lines)

    def test_the_shared_panel_says_the_rule_and_says_so_when_nothing_overlaps(self) -> None:
        shared = self.view().shared
        self.assertIn("priority", shared["rule"])
        self.assertEqual([], shared["sentences"])
        self.assertTrue(shared["none"])

    def test_an_overlap_reaches_the_panel_as_a_sentence(self) -> None:
        overlap = Overlap(item="Mystic Clover", item_id=1, wanted=231, held=106,
                          claims=[Claim("Aurora", 1, "Mystic Clover", 77)])
        shared = screen.build(self.store, self.plans, self.reservations, [overlap]).shared
        self.assertEqual(1, len(shared["sentences"]))
        self.assertIn("Mystic Clover", shared["sentences"][0])

    def test_the_view_turns_into_json_the_page_can_read(self) -> None:
        payload = self.view().to_dict()
        json.dumps(payload)                       # it must survive the trip
        for key in ("tabs", "folded", "open", "header", "summary", "columns", "lines",
                    "shown", "total", "shared", "notes", "unconfirmed", "priorities"):
            self.assertIn(key, payload)

    def test_an_unconfirmed_row_is_named_on_the_view_so_the_screen_can_say_so(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=False)])
        plans, reservations = plan_all(self.store, graph=self.graph, earned=earned)
        view = screen.build(self.store, plans, reservations, [])
        self.assertIn("Gift of Battle", view.unconfirmed)
        line = next(l for l in view.lines if l["step"] == "Gift of Battle")
        self.assertTrue(line["unconfirmed"])
        self.assertIn("check in game", line["how"])


class ThePrintedPlanTests(unittest.TestCase):
    """The same plan as text: the typed command the owner can paste anywhere."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)
        self.plan = PlanBuilder(graph=self.graph).build(Project(name="Aurora", item_id=5))

    def test_it_prints_the_title_the_four_boxes_and_the_columns(self) -> None:
        text = screen.print_plan(self.plan)
        self.assertIn("The plan for Aurora", text)
        for box in ("Progress", "Left to spend", "Time left", "Blocked"):
            self.assertIn(box, text)
        for column in COLUMNS:
            self.assertIn(column.label or "state", text)

    def test_every_line_is_printed_not_only_the_ten_the_screen_shows(self) -> None:
        text = screen.print_plan(self.plan)
        for line in self.plan.lines:
            self.assertIn(line.step[:20], text, f"{line.step} is missing from the printed plan")

    def test_the_start_now_step_is_marked_in_the_text_too(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph, earned=earned,
                           pace={"Gift of Battle": 1}).build(Project(name="Aurora", item_id=5))
        self.assertIn("START NOW", screen.print_plan(plan))

    def test_what_could_not_be_answered_is_printed_rather_than_left_out(self) -> None:
        text = screen.print_plan(self.plan)
        for note in self.plan.notes:
            self.assertIn(note[:40], text)

    def test_the_footnote_about_blocked_steps_and_time_gates_is_there(self) -> None:
        self.assertIn(screen.PLAN_FOOTNOTE, screen.print_plan(self.plan))

    def test_unconfirmed_rows_are_named_at_the_foot(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=False)])
        plan = PlanBuilder(graph=self.graph, earned=earned).build(Project(name="Aurora", item_id=5))
        text = screen.print_plan(plan)
        self.assertIn("check in game", text)
        self.assertIn("Gift of Battle", text)


if __name__ == "__main__":
    unittest.main()
