"""Block 43, section 4 (his 248; the facts' PART 5): the door's first drops question fast.

The door answers from a copy of his state made at its start and removed at its stop, so every drop day it judged was
gone at its next start: the first drops question after a start read 23 days of the account and holdings archive,
judged every line and priced every row - 96 to 305 s (the check of block 42) - and every later one took 2.5 to 7 s.
Now the door keeps the days it judges in its own folder (state\\door\\judged, beside its other files: never in the
copy, never a record kind), under the code that judged them, made again after an install; it warms the drops record
behind the scenes once its data is in - its health row says "warming the drops record: N of M days" - and a question
asked meanwhile answers from the days that are ready and says which days it leaves out.

Block 44, section 1(a) (his 271; the block-43 check's Finding 3): it warms at EVERY start, not only the first after an
install - the kept days read into memory and the few whose prices moved judged again - so the first question after an
ordinary start is as fast as a later one (36.7 s on his live prices before, about 2.4 s for every later question).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import health, readyday
from compass.blackbox import today as _today
from compass.everywhere import DROPS_WARMING
from compass.judged import code_mark, folder_of
from compass.mcp import door as door_module
from compass.mcp.door import door_folder, judged_folder, read_door, setup, switch
from compass.mcp.lookups import LookUps
from compass.mcp.world import (KEPT_CODE_FILE, SKIPPED_FOLDERS, StateCopy, World, judging_again_words,
                                keep_for_this_code, warming_words)

from tests.compass_support import make_settings, temp_root
from tests.test_a_days_recorded_count_is_one_number import DAY, OTHER, the_day, the_other_day, trades
from tests.test_alerts_sound_at_once import a_window
from tests.test_phone_1_lookups import a_look
from tests.test_the_door import a_free_port


def a_folder(test: unittest.TestCase) -> Path:
    root = temp_root()
    test.addCleanup(shutil.rmtree, root, True)
    return root


class TheFolderIsKeptForItsCodeTests(unittest.TestCase):
    def test_made_then_kept_then_made_again_after_an_install(self) -> None:
        folder = judged_folder(a_folder(self) / "state")
        self.assertEqual("made", keep_for_this_code(folder))
        self.assertEqual(code_mark(), json.loads((folder / KEPT_CODE_FILE).read_text(encoding="utf-8"))["code"])
        day = folder / "2026-09-20.judged"
        day.write_text("judged by this code", encoding="utf-8")
        self.assertEqual("kept", keep_for_this_code(folder), "the same code: every judged day stays")
        self.assertTrue(day.is_file())
        (folder / KEPT_CODE_FILE).write_text(json.dumps({"code": "0123456789abcdef"}), encoding="utf-8")
        self.assertEqual("rebuilt", keep_for_this_code(folder), "another code judged them: an install")
        self.assertFalse(day.exists(), "a day judged by other code counts for nothing, so it goes")
        self.assertEqual(code_mark(), json.loads((folder / KEPT_CODE_FILE).read_text(encoding="utf-8"))["code"])

    def test_the_door_keeps_them_beside_its_other_files(self) -> None:
        state = a_folder(self) / "state"
        self.assertEqual(door_folder(state) / "judged", judged_folder(state))


class TheCopyLeavesThemOutTests(unittest.TestCase):
    def test_neither_judged_folder_is_copied_into_the_doors_copy(self) -> None:
        root = a_folder(self)
        his, copy = root / "his", root / "copy"
        for rel in ("drops/judged/2026-09-20.judged", "door/judged/2026-09-21.judged", "drops/drops.jsonl",
                    "door/health.json"):
            (his / rel).parent.mkdir(parents=True, exist_ok=True)
            (his / rel).write_text("x", encoding="utf-8")
        self.assertIn(("drops", "judged"), SKIPPED_FOLDERS)
        self.assertIn(("door", "judged"), SKIPPED_FOLDERS)
        StateCopy(his, copy).top_up()
        self.assertTrue((copy / "drops" / "drops.jsonl").is_file())
        self.assertTrue((copy / "door" / "health.json").is_file())
        self.assertFalse((copy / "drops" / "judged").exists())
        self.assertFalse((copy / "door" / "judged").exists())


class TheDaysGoWhereTheWindowIsToldTests(unittest.TestCase):
    def test_beside_the_state_unless_told_and_the_ready_files_follow(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        self.assertEqual(folder_of(app.settings.storage.state_directory), app._judged_days_folder())
        mine = a_folder(self) / "door" / "judged"
        app.judged_folder = mine
        self.assertEqual(mine, app._judged_days_folder())
        state = app.settings.storage.state_directory
        self.assertTrue(readyday.keep(state, DAY, "a key", the_day()["verdicts"], {"counted": 4}, {}, folder=mine))
        self.assertTrue((mine / f"{DAY}.ready").is_file())
        self.assertFalse(readyday.path_of(state, DAY).exists(), "nothing beside the copy of his state")
        ready = readyday.take(state, DAY, "a key", {}, folder=mine)
        self.assertIsNotNone(ready)
        self.assertEqual(3, ready.read, "the day's rows, the folded fee aside")
        self.assertIsNone(readyday.take(state, DAY, "a key", {}), "not where it was never kept")


class AQuestionWhileItWarmsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)
        self.reads: list[str] = []
        archive = SimpleNamespace(present=True, unreachable="", days=lambda limit=14: [(DAY, 4), (OTHER, 1)],
                                  count=lambda day="": 4 if day == DAY else 1, first_day=lambda: OTHER)
        reader = SimpleNamespace(archive=archive, live_here=True, newer_than=lambda after, day="": [],
                                 look=lambda **kw: None, due=lambda: False, every=SimpleNamespace(
                                     total_seconds=lambda: 600.0))

        def read_the_day(day, **kw):  # noqa: ANN001, ANN003, ANN202
            self.reads.append(day)
            return {**(the_day() if day == DAY else the_other_day()), "read_at": _dt.datetime.now(tz=_dt.timezone.utc)}

        for name, value in (("reader", lambda: reader), ("_read_the_day", read_the_day),
                            ("_trade_rows", lambda: trades()), ("_record_events", lambda day: []),
                            ("_record_lines", lambda: [])):
            patch = mock.patch.object(self.app, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_only_the_ready_days_answer_and_the_rest_are_named(self) -> None:
        self.app._day_verdicts(DAY)                  # the warming has judged the 17th
        self.reads.clear()
        said = self.app.drops_screen(since=OTHER, until=DAY, dates_set=True, ready_only=True)
        self.assertEqual([], self.reads, "a question while it warms judges no day itself")
        self.assertEqual([OTHER], said["not_ready"])
        self.assertEqual([DAY], [d["day"] for d in said["days"] if d.get("rows")])

    def test_a_day_left_out_is_left_out_whole_its_trades_too(self) -> None:
        self.app._day_verdicts(OTHER)                # the warming has judged the 16th, not the 17th
        whole = self.app.drops_screen(since=OTHER, until=DAY, dates_set=True)
        self.assertTrue(any(d["day"] == DAY and d.get("rows") for d in whole["days"]), "the 17th's trades, asked whole")
        self.app._drops_days.pop(DAY, None)
        said = self.app.drops_screen(since=OTHER, until=DAY, dates_set=True, ready_only=True)
        self.assertEqual([DAY], said["not_ready"])
        self.assertEqual([], [d for d in said["days"] if d["day"] == DAY], "no trade row of a day left out")

    def test_with_no_warming_every_day_is_read_as_before(self) -> None:
        said = self.app.drops_screen(since=OTHER, until=DAY, dates_set=True)
        self.assertEqual([DAY, OTHER], self.reads)
        self.assertNotIn("not_ready", said)

    def test_today_not_kept_yet_is_left_out_while_it_warms(self) -> None:
        said = self.app.drops_screen(ready_only=True)
        self.assertEqual([_today()], said["not_ready"])
        self.assertFalse(self.app.today_is_kept(), "the question did not build today itself")


class AWarmedState:
    """The window's state as the warming sees it: three recorded days, today among them; the first day waits for
    the test to let it go, so the warming can be looked at while it runs."""

    judged_folder = None

    def __init__(self) -> None:
        self.loaded = False
        self.go = threading.Event()
        self.warmed: list[str] = []
        self.today = _today()

    def load(self) -> None:
        self.loaded = True

    def recorded_drop_days(self) -> list[str]:
        return [self.today, "2026-09-30", "2026-09-29"]

    def drops_warm_marks(self):  # noqa: ANN201
        return {}, {"code": "made"}

    def warm_drops_day(self, day: str, prices, shared) -> str:  # noqa: ANN001
        self.go.wait(10)
        self.warmed.append(day)
        return "ready" if day == "2026-09-29" else "judged"


class TheWarmingTests(unittest.TestCase):
    def a_world(self, kept: Path | None) -> tuple[World, AWarmedState]:
        root = a_folder(self)
        state = AWarmedState()
        world = World(make_settings(root), scratch_root=root, state_factory=lambda s: state, kept_days=kept,
                      top_up_seconds=3600)
        self.addCleanup(world.close)
        return world, state

    def test_today_first_then_every_day_newest_first_and_the_row_says_how_far(self) -> None:
        kept = a_folder(self) / "door" / "judged"
        world, state = self.a_world(kept)
        world.start()
        deadline = time.monotonic() + 10
        while world.drops_warming() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual({"done": 0, "days": 3}, world.drops_warming())
        self.assertEqual("warming the drops record: 0 of 3 days", world.warming_said())
        self.assertEqual(kept, state.judged_folder, "the window keeps its judged days in the door's folder")
        self.assertEqual("made", world.kept_how)
        state.go.set()
        while world.drops_warming() is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNone(world.drops_warming())
        self.assertEqual("", world.warming_said())
        self.assertEqual([state.today, "2026-09-30", "2026-09-29"], state.warmed, "today once, then newest first")
        self.assertEqual({"days": 3, "done": 3, "judged": 2, "ready": 1, "kept": "made"},
                         {k: v for k, v in world.warmed.items() if k != "seconds"})

    def test_the_warming_is_said_before_the_data_is_said_to_be_in(self) -> None:
        """A question asked the moment the data is in sees the warming: in the section's own truth one asked a
        second after judged every day itself beside it (205 s), because the warming began after the flips list."""
        kept = a_folder(self) / "door" / "judged"
        world, state = self.a_world(kept)
        state.market_screen = lambda: time.sleep(0.5)       # the flips list, a few seconds on his data
        world.start()
        self.assertTrue(world.wait_ready(10))
        self.assertEqual({"done": 0, "days": 3}, world.drops_warming(), "said at once, never after the flips")
        state.go.set()

    def test_the_data_is_not_in_until_the_warming_is_said(self) -> None:
        """The state's own flag is up while the days to warm are still being named: the door is not loaded then, so a
        question waits (or hears "still loading") and never slips through to judge every day itself."""
        kept = a_folder(self) / "door" / "judged"
        world, state = self.a_world(kept)
        naming, named = threading.Event(), threading.Event()
        days = state.recorded_drop_days

        def slowly() -> list[str]:
            naming.set()
            named.wait(10)
            return days()

        state.recorded_drop_days = slowly
        world.start()
        self.assertTrue(naming.wait(10))
        self.assertTrue(state.loaded, "the state's own flag is up")
        self.assertFalse(world.loaded, "...but the door has not said its data is in")
        self.assertIsNone(world.drops_warming())
        named.set()
        self.assertTrue(world.wait_ready(10))
        self.assertTrue(world.loaded)
        self.assertEqual({"done": 0, "days": 3}, world.drops_warming())
        state.go.set()

    def test_a_start_that_finds_the_days_kept_by_this_code_warms_them_too(self) -> None:
        """Block 44, section 1(a) (his 271): EVERY start warms - the kept days are read into memory behind the scenes
        (and a day whose price moved is judged again), so the first question after an ordinary start is as fast as a
        later one; the health row says so while it runs, as after an install."""
        kept = a_folder(self) / "door" / "judged"
        self.assertEqual("made", keep_for_this_code(kept))       # an earlier start of this code made it
        world, state = self.a_world(kept)
        world.start()
        self.assertTrue(world.wait_ready(10))
        self.assertEqual("kept", world.kept_how)
        self.assertEqual(kept, state.judged_folder, "the kept days answer the questions")
        self.assertEqual({"done": 0, "days": 3}, world.drops_warming(), "said at once, at an ordinary start too")
        self.assertEqual("warming the drops record: 0 of 3 days", world.warming_said())
        state.go.set()
        deadline = time.monotonic() + 10
        while world.drops_warming() is not None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual([state.today, "2026-09-30", "2026-09-29"], state.warmed, "today once, then newest first")
        self.assertEqual("kept", world.warmed["kept"])
        self.assertIsNone(world.drops_warming())

    def test_the_pipe_keeps_nothing_and_warms_nothing(self) -> None:
        world, state = self.a_world(None)
        state.go.set()
        world.start()
        world.wait_ready(10)
        time.sleep(0.2)
        self.assertEqual([], state.warmed)
        self.assertIsNone(state.judged_folder)
        self.assertIsNone(world.warmed)

    def test_the_words_count_the_days(self) -> None:
        self.assertEqual("warming the drops record: 4 of 23 days", warming_words(4, 23))
        self.assertEqual("warming the drops record: 0 of 1 day", warming_words(0, 1))


class AStateWhosePricesMoved(AWarmedState):
    """Four recorded days; two of them were kept with a market price that has moved since (block 44, 1(e))."""

    def recorded_drop_days(self) -> list[str]:
        return [self.today, "2026-09-30", "2026-09-29", "2026-09-28"]

    def drops_days_price_moved(self, days, prices):  # noqa: ANN001, ANN201
        return ["2026-09-30", "2026-09-28"]


class AKeptDayJudgedAgainSaysSoTests(unittest.TestCase):
    """Block 44, section 1(e) (the block-43 check's Finding 4): a kept day judged again because a market price its
    judging looked at moved - 14 s for such a day against a third of a second - says so in the health row:
    "judging 6 days again: a price moved".  The warming takes the days kept as they are first, then judges those."""

    def test_the_moved_days_come_last_and_the_row_says_how_many_are_left(self) -> None:
        root = a_folder(self)
        state = AStateWhosePricesMoved()
        kept = root / "door" / "judged"
        world = World(make_settings(root), scratch_root=root, state_factory=lambda s: state, kept_days=kept,
                      top_up_seconds=3600)
        self.addCleanup(world.close)
        said: list[str] = []
        warm = state.warm_drops_day

        def watched(day, prices, shared):  # noqa: ANN001, ANN202
            said.append(world.warming_said())
            return warm(day, prices, shared)

        state.warm_drops_day = watched
        state.go.set()
        world.start()
        deadline = time.monotonic() + 10
        while world.warmed is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual([state.today, "2026-09-29", "2026-09-30", "2026-09-28"], state.warmed,
                         "the days kept as they are first, then the two judged again")
        self.assertEqual(["warming the drops record: 0 of 4 days", "warming the drops record: 1 of 4 days",
                          "judging 2 days again: a price moved", "judging 1 day again: a price moved"], said)
        self.assertEqual(2, world.warmed["price moved"])
        self.assertEqual("", world.warming_said())

    def test_a_question_judging_a_day_again_says_so_after_the_warming(self) -> None:
        root = a_folder(self)
        state = AWarmedState()
        state.go.set()
        world = World(make_settings(root), scratch_root=root, state_factory=lambda s: state,
                      kept_days=root / "door" / "judged", top_up_seconds=3600)
        self.addCleanup(world.close)
        world.start()
        deadline = time.monotonic() + 10
        while world.warmed is None and time.monotonic() < deadline:
            time.sleep(0.02)
        state.judging_again = lambda: 1
        self.assertEqual("judging 1 day again: a price moved", world.warming_said())
        state.judging_again = lambda: 0
        self.assertEqual("", world.warming_said())

    def test_the_words(self) -> None:
        self.assertEqual("judging 6 days again: a price moved", judging_again_words(6))
        self.assertEqual("judging 1 day again: a price moved", judging_again_words(1))

    def test_a_kept_day_whose_looked_at_price_moved_is_named(self) -> None:
        root = a_folder(self)
        folder = root / "judged"
        folder.mkdir()
        index = {"version": readyday.VERSION, "day": "2026-09-30", "key": "k", "prices": {"19721": [1500, 1600]}}
        (folder / "2026-09-30.ready").write_text(json.dumps(index), encoding="utf-8")
        price = SimpleNamespace(buy_price=1500, sell_price=1600)
        moved = SimpleNamespace(buy_price=1501, sell_price=1600)
        from compass.judged import price_of

        index["prices"] = {"19721": price_of(price)}
        (folder / "2026-09-30.ready").write_text(json.dumps(index), encoding="utf-8")
        self.assertFalse(readyday.prices_moved(root, "2026-09-30", {19721: price}, folder=folder))
        self.assertTrue(readyday.prices_moved(root, "2026-09-30", {19721: moved}, folder=folder))
        self.assertFalse(readyday.prices_moved(root, "2026-09-29", {19721: moved}, folder=folder), "kept by no one")

    def test_a_question_counts_the_day_it_judges_again(self) -> None:
        from compass.server import AppState

        app = SimpleNamespace(lock=threading.Lock())
        with AppState._judging_again_for(app, "2026-09-30"):
            self.assertEqual(1, AppState.judging_again(app))
        self.assertEqual(0, AppState.judging_again(app))
        with AppState._judging_again_for(app, None):
            self.assertEqual(0, AppState.judging_again(app))


class ThePhonesAnswerWhileItWarmsTests(unittest.TestCase):
    def test_it_answers_from_the_ready_days_and_names_the_rest(self) -> None:
        look = a_look(a_folder(self))
        look.world.drops_warming = lambda: {"done": 4, "days": 23}
        asked: list[dict] = []

        def the_tab(**question):  # noqa: ANN003, ANN202
            asked.append(question)
            return {"days": [{"day": "2026-09-26", "rows": []}], "since": "2026-09-24", "until": "2026-09-26",
                    "not_ready": ["2026-09-25", "2026-09-24"], "subline": "the Drops tab"}

        look.world.state.drops_screen = the_tab
        said = LookUps.drops(look, day="2026-09-24", until="2026-09-26")
        self.assertTrue(asked[0].get("ready_only"), "the question takes only what is ready")
        self.assertTrue(said["spoken"].startswith(
            "Compass is still warming the drops record (4 of 23 days ready) and this answer leaves out 2 days you "
            "asked for: 2026-09-25 and 2026-09-24; ask again in a few minutes for all of them. "), said["spoken"])
        self.assertEqual(["2026-09-25", "2026-09-24"], said["days_not_ready"])
        self.assertNotIn("sentences_left_out", said)

    def test_with_no_warming_it_asks_as_before(self) -> None:
        look = a_look(a_folder(self))
        asked: list[dict] = []

        def the_tab(since: str = "", until: str = "", search: str = "", dates_set: bool = False) -> dict:
            asked.append({"since": since})
            return {"days": [], "since": since, "until": until, "subline": ""}

        look.world.state.drops_screen = the_tab
        said = LookUps.drops(look, day="2026-09-24")
        self.assertEqual([{"since": "2026-09-24"}], asked)
        self.assertNotIn("still warming", said["spoken"])
        self.assertNotIn("days_not_ready", said)

    def test_the_sentence_is_the_one_in_everywhere(self) -> None:
        self.assertIn("{done} of {days} ready", DROPS_WARMING)


class TheHeartbeatSaysItTests(unittest.TestCase):
    def test_the_health_row_says_the_warming_and_the_door_gets_its_folder(self) -> None:
        from compass.mcp import run_door

        root = a_folder(self)
        settings = make_settings(root)
        state = Path(settings.storage.state_directory)
        setup(state)
        data = read_door(state)
        data["port"] = a_free_port()
        (door_folder(state) / "door.json").write_text(json.dumps(data), encoding="utf-8")
        fake = mock.MagicMock(loaded=True)
        fake.warming_said.return_value = "warming the drops record: 4 of 23 days"
        with mock.patch("compass.mcp.World", return_value=fake) as made:
            runner = threading.Thread(target=run_door, args=(settings,), kwargs={"beat_seconds": 0.05})
            runner.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and door_module.read_health(state).get("doing") != \
                    "warming the drops record: 4 of 23 days":
                time.sleep(0.05)
            self.assertEqual("warming the drops record: 4 of 23 days", door_module.read_health(state)["doing"])
            row = health._door_row(settings, _dt.datetime.now(tz=_dt.timezone.utc))
            # ...and, last, its start and the commit it runs (block 51, section 3): the door runs in this process.
            from compass.processes import look_at
            from compass.version import running_commit

            began = look_at(os.getpid()).started_at.astimezone()
            self.assertEqual(["warming the drops record: 4 of 23 days",
                              f"Alive since {began:%H:%M} · {running_commit()}"], row.notes)
            fake.warming_said.return_value = ""
            while time.monotonic() < deadline and door_module.read_health(state).get("doing") != \
                    "answering questions":
                time.sleep(0.05)
            self.assertEqual("answering questions", door_module.read_health(state)["doing"])
            switch(state, False)
            runner.join(timeout=5)
        self.assertFalse(runner.is_alive())
        self.assertEqual(judged_folder(state), made.call_args.kwargs["kept_days"])


if __name__ == "__main__":
    unittest.main()
