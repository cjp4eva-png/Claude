"""(phone 2, section 2) "Stop recording" closes the phone door too, "Start recording" opens it again.

His decision of 27 September (THE list item 169): "need to keep it consistent, its not
like i would ever stop recording unless i were to stop playing guild wars 2 all
together".  The door runs only while its own switch is on AND the recording is not
stopped; Stop and Start never change the switch.  Stop ends a running door at once;
while stopped the keeper starts none and ends one it finds running at its next look,
with no grace; Start starts it at once when its switch is on and none when it is off.
The door's row, wherever it is shown, is a stopped row in the muted colour while the
recording is stopped with the switch on - never red.

The stand-in processes are those of tests/test_phone_1_door_job.py, with Windows'
own answer (``compass.processes.look_at``) given the same live set, so the door's
heartbeat reads as a real door's: a door that was ended leaves its "alive" heartbeat
behind with a pid nothing holds.  The real processes are tools/phone_truth_recorder.py.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import recorder_program as program
from compass.mcp.door import door_folder, read_door, setup, switch
from compass.processes import Running

from tests.compass_support import make_settings, temp_root

NOW = _dt.datetime(2026, 9, 28, 14, 0, tzinfo=_dt.timezone.utc)

ENDED = "door ended: you stopped recording"
STARTED = "door started: you started recording"


class Clock:
    def __init__(self) -> None:
        self.at = NOW

    def __call__(self) -> _dt.datetime:
        return self.at

    def later(self, seconds: float) -> None:
        self.at += _dt.timedelta(seconds=seconds)


class StandIns(unittest.TestCase):
    """A scratch store with the door set up (switch on), a clock, and stand-in processes."""

    #: When each stand-in process began, as Windows would say; None for "cannot tell".
    began: dict[int, _dt.datetime | None]

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        setup(self.state)
        self.clock = Clock()
        self.live: set[int] = set()
        self.began = {}
        self.started: list[int] = []
        self.ended: list[int] = []
        for where in ("compass.processes.look_at", "compass.health.look_at"):
            looked = mock.patch(where, side_effect=self.look_at)
            looked.start()
            self.addCleanup(looked.stop)
        self.program = self.make_program(alive=lambda pid: pid in self.live)

    def make_program(self, **more) -> program.RecorderProgram:
        return program.RecorderProgram(self.settings, now=self.clock, start=lambda job: None,
                                       start_door=self.start_door, end=self.end, **more)

    def look_at(self, pid):  # noqa: ANN001, ANN201 - Windows' answer, from the stand-in set
        return Running(pid=int(pid), started_at=self.began.get(int(pid))) if pid and int(pid) in self.live else None

    def start_door(self) -> int:
        pid = 60_000 + 4 * len(self.started)
        self.started.append(pid)
        self.live.add(pid)
        self.began.setdefault(pid, self.clock())
        return pid

    def end(self, pid: int) -> bool:
        self.ended.append(pid)
        self.live.discard(pid)
        return True

    def beat(self, pid: int) -> None:
        """The door's heartbeat, as `door run` writes it every ten seconds."""
        folder = door_folder(self.state)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "health.json").write_text(json.dumps({
            "alive": True, "pid": pid, "written_at": self.clock().isoformat(), "doing": "answering questions",
            "port": 8871, "last_question": None}), encoding="utf-8")

    def door_json(self) -> str:
        return (door_folder(self.state) / "door.json").read_text(encoding="utf-8")

    def door_look(self) -> list[str]:
        """The keeper's look at the door, while the recording runs: the three are not the
        door's business, and a look with the recording stopped is the keeper's whole look."""
        did: list[str] = []
        self.program.keep_door(did)
        return did

    def door_events(self) -> list[tuple[str, str]]:
        return [(e["did"], e["words"]) for e in self.program.events if e["job"] == program.DOOR_KEY]


class StopClosesTheDoor(StandIns):
    def test_the_events_words(self):
        self.assertEqual(ENDED, program.ENDED_BY_YOU.format(name=program.DOOR_NAME))
        self.assertEqual(STARTED, program.STARTED_BY_YOU.format(name=program.DOOR_NAME))

    def test_switch_on_stop_ends_the_door_at_once_and_none_is_started_over_five_looks(self):
        switch_before = self.door_json()
        self.assertEqual([program.DOOR_STARTED], self.door_look())
        door = self.started[0]
        self.clock.later(20)
        self.beat(door)
        self.clock.later(10)
        self.assertEqual([], self.door_look(), "an answering door is left alone")
        self.program.stop_recording()
        self.assertEqual([door], self.ended, "ended at once, by the stop itself")
        self.assertNotIn(door, self.live)
        self.assertEqual(("ended", ENDED), self.door_events()[-1])
        for _ in range(5):
            self.clock.later(program.KEEPER_SECONDS)
            self.assertEqual([], self.program.look())
        self.assertEqual([door], self.started, "no door started over five looks")
        self.assertEqual([door], self.ended, "and nothing else ended")
        self.assertEqual(switch_before, self.door_json(), "the switch is never changed")
        self.assertTrue(read_door(self.state)["on"])

    def test_start_recording_starts_the_door_at_once(self):
        self.door_look()
        self.beat(self.started[0])
        self.program.stop_recording()
        switch_before = self.door_json()
        self.program.start_recording()
        self.assertEqual(2, len(self.started), "started at once, by the start itself")
        self.assertIn(self.started[1], self.live)
        self.assertEqual(("started", STARTED), self.door_events()[-1])
        self.assertEqual(self.started[1], self.program.door_pid)
        self.clock.later(program.KEEPER_SECONDS)
        self.assertEqual([], self.door_look(), "the new door is given its time to load, not started twice")
        self.assertEqual(2, len(self.started))
        self.assertEqual(switch_before, self.door_json())

    def test_a_door_still_loading_is_ended_by_the_stop(self):
        self.door_look()                                  # started, no heartbeat yet
        self.program.stop_recording()
        self.assertEqual(self.started, self.ended)
        self.assertEqual(("ended", ENDED), self.door_events()[-1])

    def test_switch_off_before_the_stop_start_recording_starts_no_door(self):
        switch(self.state, False)
        switch_before = self.door_json()
        self.program.stop_recording()
        self.program.start_recording()
        for _ in range(5):
            self.clock.later(program.KEEPER_SECONDS)
            self.door_look()
        self.assertEqual([], self.started)
        self.assertEqual([], self.door_events())
        self.assertEqual(switch_before, self.door_json(), "the switch is never changed")
        self.assertFalse(read_door(self.state)["on"])

    def test_a_door_found_running_while_stopped_is_ended_at_the_next_look_with_no_grace(self):
        self.program.stop_recording()
        by_hand = 61_000
        self.live.add(by_hand)
        self.beat(by_hand)                                # "python -m compass door run" while stopped
        self.assertEqual([ENDED], self.program.look())
        self.assertEqual([by_hand], self.ended)
        self.clock.later(program.KEEPER_SECONDS)
        self.assertEqual([], self.program.look())
        self.assertEqual([], self.started)

    def test_start_recording_starts_no_second_door_beside_one_already_answering(self):
        self.program.stop_recording()
        by_hand = 61_000
        self.live.add(by_hand)
        self.beat(by_hand)
        self.program.start_recording()                    # before the keeper's next look ended it
        self.assertEqual([], self.started)

    def test_the_keepers_health_file_carries_the_doors_events(self):
        self.door_look()
        self.program.stop_recording()
        self.program.start_recording()
        said = json.loads((program.program_dir(self.settings) / program.HEALTH_FILENAME).read_text(encoding="utf-8"))
        words = [e["words"] for e in said["events"] if e["job"] == program.DOOR_KEY]
        self.assertEqual([program.DOOR_STARTED, ENDED, STARTED], words)


class APidHandedOnIsNeverTheDoor(StandIns):
    """Windows hands a pid on.  The heartbeat keeps saying "alive" after its door was ended or
    the PC shut down, so after a restart its pid may be any program's: that program is never
    ended as the door, by the keeper or by the stop."""

    def setUp(self) -> None:
        super().setUp()
        self.program = self.make_program()               # Windows' own answer: identity is checked

    def old_heartbeat_with_its_pid_handed_on(self) -> int:
        pid = 62_000
        self.beat(pid)                                    # the door's last beat, before the restart
        self.live.add(pid)
        self.began[pid] = self.clock() + _dt.timedelta(minutes=5)      # another program, begun after it
        self.clock.later(3600)
        return pid

    def test_the_keeper_does_not_end_it_and_starts_the_door(self):
        other = self.old_heartbeat_with_its_pid_handed_on()
        self.assertEqual([program.DOOR_STARTED], self.door_look())
        self.assertNotIn(other, self.ended)
        self.assertEqual(1, len(self.started))

    def test_the_stop_does_not_end_it(self):
        other = self.old_heartbeat_with_its_pid_handed_on()
        self.program.stop_recording()
        self.program.look()
        self.assertEqual([], self.ended)
        self.assertIn(other, self.live)

    def test_a_real_frozen_door_is_still_ended(self):
        pid = 62_004
        self.live.add(pid)
        self.began[pid] = self.clock() - _dt.timedelta(minutes=1)
        self.beat(pid)                                    # its last beat, after it began
        self.clock.later(600)                             # silent for ten minutes
        did = self.door_look()
        self.assertEqual([pid], self.ended)
        self.assertIn("heartbeat stopped", did[0])

    def test_the_door_this_program_started_is_known_by_when_it_began(self):
        self.door_look()
        ours = self.started[0]
        self.assertEqual(ours, self.program._our_door())  # noqa: SLF001
        self.began[ours] = self.clock() + _dt.timedelta(hours=2)   # the same pid, another program's now
        self.assertEqual(0, self.program._our_door())    # noqa: SLF001
        self.program.stop_recording()
        self.assertEqual([], self.ended)


class TheDoorsRowWhileStopped(StandIns):
    SAID = "stopped with the recording at {clock} · Claude on your phone gets no answers until you start it again"

    def door_row(self, *, recorder: bool) -> dict:
        from compass.health import picture

        found = picture(self.settings, fresh=True, recorder=recorder)
        return next(r for r in found["programs"] if r["key"] == "door"), found

    def stop_with_the_door_answering(self) -> str:
        self.door_look()
        self.beat(self.started[0])
        self.program.stop_recording()
        clock = program.stopped_clock(self.settings)
        self.assertRegex(clock, r"^\d\d:\d\d$")
        return clock

    def test_the_words_are_the_prompts(self):
        self.assertEqual(self.SAID, program.DOOR_STOPPED)

    def test_on_the_compass_recorders_page_it_is_a_muted_stopped_row_never_red(self):
        clock = self.stop_with_the_door_answering()
        row, found = self.door_row(recorder=True)
        self.assertEqual(self.SAID.format(clock=clock), row["saying"])
        self.assertEqual(("stopped", "muted", True, False, [], ""),
                         (row["chip"], row["tone"], row["muted"], row["problem"], row["notes"], row["also"]))
        self.assertNotIn("door", found["problems"])
        refresh = next(r for r in found["programs"] if r["key"] == "refresh")
        self.assertEqual((refresh["tone"], refresh["muted"]), (row["tone"], row["muted"]),
                         "the muted colour of the other stopped rows")

    def test_in_every_other_place_the_row_is_shown_it_says_the_same(self):
        clock = self.stop_with_the_door_answering()
        # The health page outside the Compass Recorder, and the local question server's health.
        row, found = self.door_row(recorder=False)
        self.assertEqual((self.SAID.format(clock=clock), "stopped", "muted", True, False),
                         (row["saying"], row["chip"], row["tone"], row["muted"], row["problem"]))
        self.assertNotIn("door", found["problems"])
        # The phone's own health question.
        from compass.mcp.tools import Questions

        said = Questions(None, health_settings=self.settings).health()
        self.assertIn(f"The door: stopped with the recording at {clock}, Claude on your phone gets no answers "
                      f"until you start it again", said["spoken"])
        self.assertFalse([r for r in said["rows"] if r.get("name") == "Door" and r.get("problem")])

    def test_even_before_the_keeper_has_ended_a_door_it_reads_stopped(self):
        self.door_look()
        self.beat(self.started[0])
        folder = program.program_dir(self.settings)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / program.STOPPED_FILENAME).write_text(json.dumps({"at": NOW.isoformat(), "by": "you"}),
                                                       encoding="utf-8")
        row, _ = self.door_row(recorder=True)
        self.assertEqual("stopped", row["chip"])

    def test_while_recording_the_row_is_as_today(self):
        from compass.health import DOOR_WAITING

        self.door_look()
        self.clock.at = _dt.datetime.now(tz=_dt.timezone.utc)
        self.beat(self.started[0])
        row, _ = self.door_row(recorder=True)
        self.assertEqual(("open", "busy", False, DOOR_WAITING.format(port=8871)),
                         (row["chip"], row["tone"], row["muted"], row["saying"]))
        self.program.stop_recording()
        self.program.start_recording()
        self.beat(self.started[-1])
        row, _ = self.door_row(recorder=True)
        self.assertEqual(("open", "busy", False), (row["chip"], row["tone"], row["muted"]))

    def test_switched_off_and_stopped_it_reads_closed_as_today(self):
        switch(self.state, False)
        self.program.stop_recording()
        row, _ = self.door_row(recorder=True)
        self.assertEqual(("closed", "ok", "closed", False), (row["chip"], row["tone"], row["saying"], row["muted"]))

    def test_the_page_draws_a_muted_row_in_the_muted_colour(self):
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "health.js").read_text(encoding="utf-8")
        self.assertIn('"hchip hchip-" + (r.muted ? "muted" : r.tone)', page)
        self.assertIn('(r.problem ? " bad" : "") + (r.muted ? " muted" : "")', page)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
