"""Do next says why it is empty (block 27, section 6; list item 156; the check of block 26,
Finding 10; his "5 yes to all four" of 26 September 21:2x).

His store has held no project since 16:35 on the 26th, when he removed Obsidian Light
Pants himself, and the Command Center's Do next read "6 shown" over an empty box on both
PCs - a blank, against the rule that missing data says so in place.  Now, where the rows
go: with no project, the Projects screen's own sentence in its own pattern, and the
subline's count reads "nothing to show yet"; with projects but nothing he can do now,
"Nothing to do next: " and the reason each plan gives, in the plan's own words, and the
count reads "nothing to show"; with actions, "6 shown" and the rows as ever.  The gauges
say what they would show instead of standing blank.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.projects import Project, ProjectStore
from compass.projects.plan import EVERY_STEP_DONE, EVERY_STEP_WAITS, Plan, Summary
from compass.screens import command
from compass.screens import projects as projects_screen

from tests.test_command_center import a_line, a_plan, a_world

NOW = _dt.datetime(2026, 9, 27, 2, 0, tzinfo=_dt.timezone.utc)


def the_panel(store: ProjectStore, plans: dict, **kw) -> dict:
    built = command.build(store, plans, now=NOW, **kw)
    return {"none": built["do_next"]["none"], "subline": built["do_next"]["subline"],
            "rows": len(built["do_next"]["actions"]), "gauges": built["gauges"].get("none", ""),
            "bars": len(built["gauges"]["bars"])}


def a_blocked_plan(name: str = "Obsidian Light Pants") -> tuple[Project, Plan]:
    project, plan = a_plan(name, "High", [a_line("Coalescence I: Unbridled", state="BLOCKED")])
    plan.summary = Summary(steps_done=16, steps_total=33, blocked=1,
                           blocked_first="Coalescence I: Unbridled is not unlocked: loot a victory chest "
                                         "from any raid encounter")
    return project, plan


class NoProjectTests(unittest.TestCase):
    def test_the_sentence_where_the_rows_go(self) -> None:
        said = the_panel(ProjectStore([]), {})
        self.assertEqual("No projects yet.  Use + New project on the Projects screen and name a legendary, a "
                         "collection, a skin or an item, and what to do next appears here.", said["none"])
        self.assertEqual(0, said["rows"])

    def test_the_subline_says_nothing_to_show_yet_and_keeps_the_price_age(self) -> None:
        said = the_panel(ProjectStore([]), {})["subline"]
        self.assertIn(" · nothing to show yet · ", said)
        self.assertNotIn("6 shown", said)
        self.assertTrue(said.startswith(command.SUBLINE))
        self.assertTrue(said.split(" · nothing to show yet · ")[1], "the price age stays")

    def test_the_gauges_say_what_would_be_there(self) -> None:
        said = the_panel(ProjectStore([]), {})
        self.assertEqual(0, said["bars"])
        self.assertEqual("No projects yet: a bar appears here for each long job a project waits on.", said["gauges"])

    def test_a_projects_file_that_did_not_read_is_never_called_no_projects(self) -> None:
        store = ProjectStore([])
        store.unreadable = "your projects file is unreadable since 10:07"
        said = the_panel(store, {})
        self.assertEqual("Your projects file is unreadable since 10:07.", said["none"])
        self.assertNotIn("nothing to show yet", said["subline"])
        # ...and the Projects screen says the same sentence, from the same function.
        view = projects_screen.build(store, {}, None)
        self.assertEqual(said["none"], view.empty)

    def test_while_the_plans_are_read_the_reading_words_stand_there_instead(self) -> None:
        built = command.build(ProjectStore([]), {}, reading=True, now=NOW)
        self.assertEqual("", built["do_next"]["none"])
        self.assertEqual("", built["gauges"]["none"])
        self.assertTrue(built["reading_what"])

    def test_the_projects_screen_keeps_its_own_sentence(self) -> None:
        view = projects_screen.build(ProjectStore([]), {}, None)
        self.assertEqual("No projects yet.  Use + New project and name a legendary, a collection, "
                         "a skin or an item, and its plan appears here.", view.empty)


class ProjectsWithNothingToDoTests(unittest.TestCase):
    def test_a_plan_the_game_stops_says_what_stops_it(self) -> None:
        store, plans = a_world(a_blocked_plan())
        said = the_panel(store, plans)
        self.assertEqual("Nothing to do next: Obsidian Light Pants: Coalescence I: Unbridled is not unlocked: "
                         "loot a victory chest from any raid encounter", said["none"])
        self.assertIn(" · nothing to show · ", said["subline"])
        self.assertEqual("None of your projects waits on a long job today.", said["gauges"])

    def test_each_plan_says_its_own_reason(self) -> None:
        pants = a_blocked_plan()
        waits = a_plan("Conflux", "Medium", [a_line("Gift of Battle", state="WAITING")])
        waits[1].summary = Summary(steps_total=4, days_left=5, days_set_by="Gift of Battle")
        unknown = a_plan("Aurora", "Medium", [a_line("Something", state="NOT KNOWN")])
        unknown[1].summary = Summary(steps_total=3, not_known=1, not_known_first="Something")
        store, plans = a_world(pants, waits, unknown)
        said = the_panel(store, plans)["none"]
        self.assertTrue(said.startswith("Nothing to do next: Obsidian Light Pants: Coalescence I"), said)
        self.assertIn("; Conflux: waiting set by Gift of Battle", said)
        self.assertIn("; Aurora: Compass has no way on record for Something", said)

    def test_the_reasons_are_the_projects_screens_own_words(self) -> None:
        summary = Summary(steps_total=4, days_left=5, days_set_by="Gift of Battle", not_known_first="Something")
        self.assertEqual("waiting set by Gift of Battle", summary.waiting_words())
        self.assertEqual("Compass has no way on record for Something", summary.not_known_words())
        self.assertEqual("waiting set by a daily limit", Summary(days_left=2).waiting_words())
        self.assertEqual(EVERY_STEP_DONE, Summary(steps_done=3, steps_total=3).nothing_ready_words())
        self.assertEqual(EVERY_STEP_WAITS, Summary(steps_done=1, steps_total=3).nothing_ready_words())

    def test_every_project_done(self) -> None:
        project = Project(name="Obsidian Light Pants", kind="item", done_at="2026-09-26T16:00:00")
        said = the_panel(ProjectStore([project]), {})
        self.assertEqual("Nothing to do next: every project is done", said["none"])
        self.assertIn(" · nothing to show · ", said["subline"])


class ProjectsWithActionsTests(unittest.TestCase):
    def test_six_shown_and_the_rows_as_ever(self) -> None:
        store, plans = a_world(a_plan("Conflux", "High", [a_line("Bought thing")]))
        said = the_panel(store, plans)
        self.assertEqual("", said["none"])
        self.assertIn(" · 6 shown · ", said["subline"])
        self.assertEqual(1, said["rows"])


class OneJudgeOfTheStoreTests(unittest.TestCase):
    """Block 28, section 3 (list item 161; the check of block 27, Finding 2): over a projects
    file that did not read the gauges said "No projects yet: ..." while Do next and the
    Projects screen said "Your projects file is unreadable since 10:07." - the gauges had a
    copy of the judge of their own.  Now one function says what the store holds, and every
    panel that words its emptiness reads it."""

    def unreadable(self) -> ProjectStore:
        store = ProjectStore([])
        store.unreadable = "your projects file is unreadable since 10:07"
        return store

    def test_over_a_file_that_did_not_read_the_three_sentences_are_one(self) -> None:
        store = self.unreadable()
        said = the_panel(store, {})
        view = projects_screen.build(store, {}, None)
        self.assertEqual("Your projects file is unreadable since 10:07.", said["none"])
        self.assertEqual(said["none"], said["gauges"], "the gauges say Do next's sentence")
        self.assertEqual(said["none"], view.empty, "and the Projects screen too")
        self.assertIn(" · nothing to show · ", said["subline"])
        self.assertNotIn("nothing to show yet", said["subline"])

    def test_with_no_project_the_words_of_block_27_unchanged(self) -> None:
        said = the_panel(ProjectStore([]), {})
        self.assertEqual(command.NO_PROJECTS, said["none"])
        self.assertEqual("No projects yet: a bar appears here for each long job a project waits on.", said["gauges"])
        self.assertIn(" · nothing to show yet · ", said["subline"])

    def test_the_judge_says_each_state(self) -> None:
        self.assertEqual(command.STORE_UNREADABLE, command.store_state(self.unreadable()))
        self.assertEqual(command.STORE_NO_PROJECT, command.store_state(ProjectStore([])))
        done = Project(name="Obsidian Light Pants", kind="item", done_at="2026-09-26T16:00:00")
        self.assertEqual(command.STORE_ALL_DONE, command.store_state(ProjectStore([done])))
        store, _ = a_world(a_blocked_plan())
        self.assertEqual(command.STORE_PROJECTS, command.store_state(store))
        self.assertEqual("None of your projects waits on a long job today.", command.gauges_none(store))

    def test_a_file_that_did_not_read_with_a_whole_copy_still_shows_the_copys_projects(self) -> None:
        store, plans = a_world(a_blocked_plan())
        store.unreadable = "your projects file is unreadable since 10:07; the copy from 10:06 is being used"
        view = projects_screen.build(store, plans, None)
        self.assertEqual("", view.empty)
        self.assertEqual("Obsidian Light Pants", view.open_project)
        self.assertEqual("Your projects file is unreadable since 10:07; the copy from 10:06 is being used.",
                         command.gauges_none(store))

    def test_there_is_no_second_judge_in_the_command_center(self) -> None:
        from pathlib import Path

        source = (Path(command.__file__)).read_text(encoding="utf-8")
        judge = source[source.index("def store_state("):source.index("def nothing_to_do(")]
        rest = source.replace(judge, "")
        self.assertIn("not store.active and not store.finished", judge)
        self.assertNotIn("not store.active and not store.finished", rest)
        self.assertNotIn("store.unreadable", rest.replace("said = store.unreadable", ""),
                         "the file's state is read by the one judge (and unread_words' own sentence)")



class TheItemScreensProjectsRowTests(unittest.TestCase):
    """Block 29, section 6a (the check of block 28, Finding 9): the Item screen's projects row
    said "no project needs this" whatever state the projects file was in - three copies of the
    sentence, none asking the one judge.  Over a projects file that did not read it says what
    Do next, the gauges and the Projects screen say; with no project, as ever."""

    def test_over_an_unreadable_file_the_four_sentences_are_one(self) -> None:
        from compass.projects.sharing import none_words, plan_all

        store = ProjectStore([])
        store.unreadable = "your projects file is unreadable since 10:07"
        _, reservations = plan_all(store, graph=None)
        said = the_panel(store, {})
        view = projects_screen.build(store, {}, None)
        row = none_words(reservations)
        self.assertEqual("Your projects file is unreadable since 10:07.", row)
        self.assertEqual({said["none"], said["gauges"], view.empty, row}, {row})
        self.assertEqual(row, reservations.why(19721), "the plans' own words say it too")

    def test_with_no_project_it_says_no_project_needs_this(self) -> None:
        from compass.projects.sharing import NO_PROJECT_NEEDS_THIS, none_words, plan_all

        _, reservations = plan_all(ProjectStore([]), graph=None)
        self.assertEqual("no project needs this", none_words(reservations))
        self.assertEqual(NO_PROJECT_NEEDS_THIS, reservations.why(19721))

    def test_the_sentence_has_one_copy(self) -> None:
        from pathlib import Path

        root = Path(command.__file__).resolve().parent.parent
        found = [path.relative_to(root).as_posix() for path in root.rglob("*.py")
                 if '"no project needs this"' in path.read_text(encoding="utf-8")]
        self.assertEqual(["projects/sharing.py"], found)


class TheStillsToolTakesAStoreWithNoProjectTests(unittest.TestCase):
    """The stills tool waited for three Do next rows before its Command Center still; on a
    store with no project it would have waited its seven minutes and said the screen
    never said it was ready.  And with no plan it took no Projects still at all."""

    def test_the_command_center_is_ready_with_its_words(self) -> None:
        from unittest import mock

        from tools import take_the_stills as stills

        with mock.patch.object(stills, "the_plans", return_value=[]):
            shots = stills.the_shots("http://127.0.0.1:1")
        first = shots[0]
        self.assertEqual("1-command-center.png", first[0])
        self.assertIn(stills.DO_NEXT_SAYS_WHY, first[3])
        self.assertIn("2-projects-none.png", [shot[0] for shot in shots], "the Projects screen's own sentence")

    def test_with_plans_the_projects_stills_are_named_for_them(self) -> None:
        from unittest import mock

        from tools import take_the_stills as stills

        with mock.patch.object(stills, "the_plans", return_value=["Obsidian Light Pants"]):
            names = [shot[0] for shot in stills.the_shots("http://127.0.0.1:1")]
        self.assertIn("2-projects-obsidian-light-pants.png", names)
        self.assertNotIn("2-projects-none.png", names)



class TheProjectsScreenWithNoProjectTests(unittest.TestCase):
    def test_its_sentence_alone_never_two_empty_boxes_under_it(self) -> None:
        from pathlib import Path

        web = Path(__file__).resolve().parent.parent / "compass" / "web"
        page = (web / "projects.js").read_text(encoding="utf-8")
        empty = page[page.index("if (d.empty && !d.header.name) {"):page.index("    renderHeader(d);")]
        self.assertIn('$("plan-panel").hidden = true;', empty)
        self.assertIn('$("shared-panel").hidden = true;', empty)
        self.assertIn('$("plan-panel").hidden = false;', empty, "and shown again with a project")
        self.assertIn('id="plan-panel"', (web / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
