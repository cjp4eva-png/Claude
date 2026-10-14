"""A chest with no timer says so on his list (block 57, section 1; his 421; the block-56 report's Finding 1).

At 8ea4030 Inner Nayos's Hero's Choice Chest, listed by him, kept "back at 20:00" - the next daily reset - while not done
today: its meta, "The Road to Heitor", has no timer (players start it) and no schedule entry, and a listed row the
schedule did not know kept its reset words, while a PIN of the same chest said "The Road to Heitor · no timer: players
start it".  Now a boss or chest he listed takes, while it is not done today, the very words a pin of the same thing takes
(``command._the_pin_s_when``, the pins' own path - one function); once done today, "back at <the next reset>" as before.
A chest the schedule clocks keeps its clock (block 56, section 3).
"""

from __future__ import annotations

import datetime as _dt
import types
import unittest
from unittest import mock

from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root

UTC = _dt.timezone.utc
#: 00:05 on 12 Oct his clock (UTC-4).
NOW = _dt.datetime(2026, 10, 12, 4, 5, tzinfo=UTC)
NAYOS = "Inner Nayos: Hero's Choice Chest"
SKY = "Skywatch Archipelago: Hero's Choice Chest"
TIMED = "Somewhere Timed: Hero's Choice Chest"
#: What the wiki says pays each chest (compass.sources.wiki_metas facts, as the window's pairing gives them).
METAS = {"inner_nayos_heros_choice_chest": types.SimpleNamespace(meta="The Road to Heitor", on_a_timer=False),
         "somewhere_timed_heros_choice_chest": types.SimpleNamespace(meta="A Made Timed Meta", on_a_timer=True)}
EVENTS = {"Skywatch Made Meta": {"name": "Skywatch Made Meta", "offset": "00:30", "repeat": "02:00", "duration": 20,
                                 "category": "End of Dragons", "location": "Skywatch", "apiType": "mapchest",
                                 "apiCode": "skywatch_archipelago_heros_choice_chest"}}


def clock(at: _dt.datetime) -> str:
    return f"{at.astimezone():%H:%M}"


class AListedChestWithNoTimerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.mine.add(SKY, kind="map chest", cadence="daily", key="mapchest:skywatch_archipelago_heros_choice_chest")
        self.mine.add(NAYOS, kind="map chest", cadence="daily", key="mapchest:inner_nayos_heros_choice_chest")
        self.mine.add(TIMED, kind="map chest", cadence="daily", key="mapchest:somewhere_timed_heros_choice_chest")

    def box(self, done: set[str] = frozenset()) -> dict:
        def progress(account, thing, lists=None, judged=None):  # noqa: ANN001, ANN202
            return ("done today", True) if thing.what in done else ("not done today", False)

        with mock.patch.object(command, "api_progress", progress):
            return command.appointments(ProjectStore([]), {}, self.mine, EVENTS, NOW,
                                        lists={"metas": METAS, "map_names": {}})

    def test_not_done_today_says_the_pins_words_for_no_timer(self) -> None:
        row = next(r for r in self.box()["yours"] if r["what"] == NAYOS)
        self.assertEqual("The Road to Heitor · no timer: players start it", row["when"])
        self.assertEqual("", row["schedule"])

    def test_the_very_words_of_a_pin_of_the_same_chest(self) -> None:
        self.mine.pin(NAYOS, kind="map chest", key="mapchest:inner_nayos_heros_choice_chest")
        box = self.box()
        pinned = next(r for r in box["pinned"] if r["what"] == NAYOS)
        listed = next(r for r in box["yours"] if r["what"] == NAYOS)
        self.assertEqual(pinned["when"], listed["when"])
        self.assertEqual("The Road to Heitor · no timer: players start it", pinned["when"])

    def test_a_meta_on_a_timer_the_schedule_has_not_says_no_time_on_record(self) -> None:
        row = next(r for r in self.box()["yours"] if r["what"] == TIMED)
        self.assertEqual("A Made Timed Meta · no time on record", row["when"])

    def test_done_today_says_back_at_the_next_reset(self) -> None:
        row = next(r for r in self.box(done={NAYOS})["yours"] if r["what"] == NAYOS)
        self.assertEqual(f"back at {clock(_dt.datetime(2026, 10, 13, 0, 0, tzinfo=UTC))}", row["when"])

    def test_a_chest_the_schedule_clocks_keeps_its_clock(self) -> None:
        row = next(r for r in self.box()["yours"] if r["what"] == SKY)
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 12, 4, 30, tzinfo=UTC))}, every 2 hours", row["when"])
        self.assertEqual("Skywatch Made Meta", row["schedule"])

    def test_one_function_for_the_pin_and_the_listed_row(self) -> None:
        import inspect

        source = inspect.getsource(command)
        self.assertEqual(1, source.count("_the_entry_s_clock(event, now) if event else _no_time_for("),
                         "the pin's words for a boss or chest are made in one place")
        self.assertEqual(2, source.count("_no_time_for("), "its definition and its one use")
        # Both go through _the_when since block 57, section 2 (a pin done today takes the listed rows' words).
        self.assertIn("_the_when(pin, event,", source)
        self.assertIn("_the_when(activity, event,", source)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
