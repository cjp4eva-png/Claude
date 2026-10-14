"""A chest or boss on his list shows its meta's time (block 56, section 3; THE list item 202; his 411).

His three Hero's Choice Chests (Skywatch Archipelago, Inner Nayos, Amnytas), listed as daily activities of kind "map
chest" on 11 Oct, all said "back at 20:00" - the next daily reset - at 00:05 on 12 Oct, done today or not, while the
same chest pinned takes the schedule's clock.  Now a listed boss or chest the schedule clocks - paired as a pin of it is
- says the schedule's own clock while it is not done today ("on now" / "next at HH:MM, every N hours"), and once done
today "next at" the first run after the next daily reset; a listed row the schedule does not know says the words a pin
of it says while not done today (block 57, section 1), "back at" once done.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from unittest import mock

from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root

UTC = _dt.timezone.utc
#: 00:05 on 12 Oct his clock (UTC-4).
NOW = _dt.datetime(2026, 10, 12, 4, 5, tzinfo=UTC)


def an_entry(name: str, code: str, offset: str) -> dict:
    return {"name": name, "offset": offset, "repeat": "02:00", "duration": 20, "category": "End of Dragons",
            "location": name, "apiType": "mapchest", "apiCode": code,
            "wiki": "https://wiki.guildwars2.com/wiki/" + name.replace(" ", "_")}


EVENTS = {"Skywatch Made Meta": an_entry("Skywatch Made Meta", "skywatch_archipelago_heros_choice_chest", "00:30"),
          "Nayos Made Meta": an_entry("Nayos Made Meta", "inner_nayos_heros_choice_chest", "01:10"),
          "Amnytas Made Meta": an_entry("Amnytas Made Meta", "amnytas_heros_choice_chest", "01:00")}
CHESTS = [("Skywatch Archipelago: Hero's Choice Chest", "skywatch_archipelago_heros_choice_chest"),
          ("Inner Nayos: Hero's Choice Chest", "inner_nayos_heros_choice_chest"),
          ("Amnytas: Hero's Choice Chest", "amnytas_heros_choice_chest")]


def clock(at: _dt.datetime) -> str:
    return f"{at.astimezone():%H:%M}"


class ListedChestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        for what, code in CHESTS:
            self.mine.add(what, kind="map chest", cadence="daily", key=f"mapchest:{code}")

    def box(self, done: set[str] = frozenset(), events: dict | None = None) -> dict:
        def progress(account, thing, lists=None, judged=None):  # noqa: ANN001, ANN202
            return ("done today", True) if thing.what in done else ("not done today", False)

        with mock.patch.object(command, "api_progress", progress):
            return command.appointments(ProjectStore([]), {}, self.mine, EVENTS if events is None else events, NOW)

    def rows(self, **kw) -> dict:  # noqa: ANN003
        return {row["what"]: row for row in self.box(**kw)["yours"]}

    def test_not_done_today_says_the_schedules_own_clock_as_a_pin_does(self) -> None:
        rows = self.rows()
        sky = rows["Skywatch Archipelago: Hero's Choice Chest"]
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 12, 4, 30, tzinfo=UTC))}, every 2 hours", sky["when"])
        self.assertEqual("Skywatch Made Meta", sky["schedule"])
        nayos = rows["Inner Nayos: Hero's Choice Chest"]
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 12, 5, 10, tzinfo=UTC))}, every 2 hours", nayos["when"])

    def test_a_run_that_is_on_says_on_now(self) -> None:
        events = dict(EVENTS, **{"Skywatch Made Meta": an_entry("Skywatch Made Meta",
                                                                "skywatch_archipelago_heros_choice_chest", "00:00")})
        self.assertEqual("on now, every 2 hours", self.rows(events=events)["Skywatch Archipelago: Hero's Choice Chest"]["when"])

    def test_the_same_words_as_the_pin_of_the_same_chest(self) -> None:
        self.mine.pin("Skywatch Archipelago: Hero's Choice Chest", kind="map chest",
                      key="mapchest:skywatch_archipelago_heros_choice_chest")
        box = self.box()
        pinned = next(r for r in box["pinned"] if r["what"].startswith("Skywatch"))
        listed = next(r for r in box["yours"] if r["what"].startswith("Skywatch"))
        self.assertEqual(pinned["when"], listed["when"])
        self.assertEqual(pinned["schedule"], listed["schedule"])

    def test_done_today_says_the_first_run_after_the_next_reset(self) -> None:
        rows = self.rows(done={"Amnytas: Hero's Choice Chest"})
        # The next daily reset is 13 Oct 00:00 UTC; the entry's first run after it, 01:00 UTC.
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 13, 1, 0, tzinfo=UTC))}",
                         rows["Amnytas: Hero's Choice Chest"]["when"])
        self.assertEqual("Amnytas Made Meta", rows["Amnytas: Hero's Choice Chest"]["schedule"])

    def test_a_run_at_the_reset_itself_is_the_first_after_it(self) -> None:
        events = dict(EVENTS, **{"Amnytas Made Meta": an_entry("Amnytas Made Meta", "amnytas_heros_choice_chest",
                                                               "00:00")})
        rows = self.rows(done={"Amnytas: Hero's Choice Chest"}, events=events)
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 13, 0, 0, tzinfo=UTC))}",
                         rows["Amnytas: Hero's Choice Chest"]["when"])

    def test_a_listed_row_the_schedule_does_not_know_says_the_pins_words(self) -> None:
        # Block 57, section 1 (his 421): a boss or chest the schedule has no clock for says, while not done today, the
        # words a pin of it says - here "no time on record", the wiki naming no meta for it either; what is not a boss
        # or a chest keeps "back at".
        self.mine.add("Nowhere: Hero's Choice Chest", kind="map chest", cadence="daily", key="mapchest:nowhere_chest")
        self.mine.add("water the plants")
        rows = self.rows()
        reset = clock(_dt.datetime(2026, 10, 13, 0, 0, tzinfo=UTC))
        self.assertEqual("no time on record", rows["Nowhere: Hero's Choice Chest"]["when"])
        self.assertEqual("", rows["Nowhere: Hero's Choice Chest"]["schedule"])
        self.assertEqual(f"back at {reset}", rows["water the plants"]["when"])
        self.assertEqual(f"back at {reset}", self.rows(done={"Nowhere: Hero's Choice Chest"})[
            "Nowhere: Hero's Choice Chest"]["when"], "done today: back at the reset, as before")

    def test_a_time_he_gave_it_stays_his(self) -> None:
        self.mine.add("Amnytas again", kind="map chest", cadence="daily", at="14:00",
                      key="mapchest:amnytas_heros_choice_chest")
        self.assertEqual("at 14:00", self.rows()["Amnytas again"]["when"])

    def test_the_box_order_and_the_overlays_next_do_not_take_his_listed_rows(self) -> None:
        box = self.box()
        self.assertEqual([], command.rows_in_order(box), "his pins and his plans' rows only; he has neither here")
        self.assertEqual([what for what, _ in CHESTS], [row["what"] for row in box["yours"]], "the order he listed")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
