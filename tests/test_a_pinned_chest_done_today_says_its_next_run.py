"""A pinned chest done today says its next run after the reset (block 57, section 2; his 422; the block-56 check's
Finding 10).

At 8ea4030 a PINNED chest the game says is done today still said "on now" while its meta ran - Amnytas's chest, done,
pinned, at 00:05 on 12 Oct: "on now, every 2 hours" - where the same chest listed and done said "next at 20:00"; and the
overlay's "Next", the box's first row the schedule clocks, could point at it.  Now a pinned boss or chest done today says
"next at HH:MM" of the first run after the next daily reset - the listed rows' words once done (``command._the_when``,
one function for both) - or "back at" the reset where the schedule has no clock; its place in the box stays the
schedule's clock (``_by_its_start``); and the overlay's "Next" passes over a row done today
(``overlay.box_appointment``), its box built with his account as the Command Center's is (``Feed._account_judged``).
"""

from __future__ import annotations

import datetime as _dt
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from compass import overlay
from compass.account import AccountState, AreaStatus
from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root
from tests.test_the_overlay_feed import MOMENT, AWindow, a_schedule, the_maps, the_unlock_lists

UTC = _dt.timezone.utc
#: 00:05 on 12 Oct his clock (UTC-4): Amnytas's run of 00:00 his clock is on.
NOW = _dt.datetime(2026, 10, 12, 4, 5, tzinfo=UTC)
AMNYTAS = "Amnytas: Hero's Choice Chest"
SKY = "Skywatch Archipelago: Hero's Choice Chest"
NAYOS = "Inner Nayos: Hero's Choice Chest"


def an_entry(name: str, code: str, offset: str) -> dict:
    return {"name": name, "offset": offset, "repeat": "02:00", "duration": 25, "category": "Made",
            "location": name, "apiType": "mapchest", "apiCode": code}


EVENTS = {"Defense of Amnytas": an_entry("Defense of Amnytas", "amnytas_heros_choice_chest", "00:00"),
          "Unlocking the Wizard's Tower": an_entry("Unlocking the Wizard's Tower",
                                                   "skywatch_archipelago_heros_choice_chest", "01:00")}
METAS = {"inner_nayos_heros_choice_chest": types.SimpleNamespace(meta="The Road to Heitor", on_a_timer=False)}


def clock(at: _dt.datetime) -> str:
    return f"{at.astimezone():%H:%M}"


class APinnedChestDoneTodayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.mine.pin(AMNYTAS, kind="map chest", key="mapchest:amnytas_heros_choice_chest")
        self.mine.pin(SKY, kind="map chest", key="mapchest:skywatch_archipelago_heros_choice_chest")

    def box(self, done: set[str] = frozenset()) -> dict:
        def progress(account, thing, lists=None, judged=None):  # noqa: ANN001, ANN202
            return ("done today", True) if thing.what in done else ("not done today", False)

        with mock.patch.object(command, "api_progress", progress):
            return command.appointments(ProjectStore([]), {}, self.mine, EVENTS, NOW,
                                        lists={"metas": METAS, "map_names": {}})

    def pinned(self, **kw) -> dict:  # noqa: ANN003
        return {row["what"]: row for row in self.box(**kw)["pinned"]}

    def test_done_today_during_its_run_says_the_first_run_after_the_reset(self) -> None:
        row = self.pinned(done={AMNYTAS})[AMNYTAS]
        # The next daily reset is 13 Oct 00:00 UTC; Defense of Amnytas's first run at or after it starts then.
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 13, 0, 0, tzinfo=UTC))}", row["when"])
        self.assertTrue(row["done"])
        self.assertEqual("Defense of Amnytas", row["schedule"])

    def test_not_done_during_its_run_still_says_on_now(self) -> None:
        self.assertEqual("on now, every 2 hours", self.pinned()[AMNYTAS]["when"])

    def test_the_same_words_as_the_listed_row_of_the_same_chest_once_done(self) -> None:
        self.mine.add(AMNYTAS, kind="map chest", cadence="daily", key="mapchest:amnytas_heros_choice_chest")
        box = self.box(done={AMNYTAS})
        pinned = next(r for r in box["pinned"] if r["what"] == AMNYTAS)
        listed = next(r for r in box["yours"] if r["what"] == AMNYTAS)
        self.assertEqual(listed["when"], pinned["when"])

    def test_the_box_order_is_the_schedules_clock_with_a_done_pin_after(self) -> None:
        self.assertEqual([AMNYTAS, SKY], [r["what"] for r in self.box()["pinned"]])
        # Block 58, section 2 (his 428): a pin done today follows the pins not done.
        self.assertEqual([SKY, AMNYTAS], [r["what"] for r in self.box(done={AMNYTAS})["pinned"]],
                         "the done pin after the pin not done")

    def test_a_pinned_chest_with_no_timer_done_today_says_back_at_the_reset(self) -> None:
        self.mine.pin(NAYOS, kind="map chest", key="mapchest:inner_nayos_heros_choice_chest")
        self.assertEqual("The Road to Heitor · no timer: players start it", self.pinned()[NAYOS]["when"])
        self.assertEqual(f"back at {clock(_dt.datetime(2026, 10, 13, 0, 0, tzinfo=UTC))}",
                         self.pinned(done={NAYOS})[NAYOS]["when"])

    def test_the_overlays_next_passes_over_a_row_done_today(self) -> None:
        rows = command.rows_in_order(self.box(done={AMNYTAS}))
        found = overlay.box_appointment(rows, EVENTS, NOW)
        self.assertIsNotNone(found)
        self.assertEqual(SKY, found[0]["what"], "the next row not done")
        before = overlay.box_appointment(command.rows_in_order(self.box()), EVENTS, NOW)
        self.assertEqual(AMNYTAS, before[0]["what"], "not done: his first pin, as before")


def a_boss(what: str, key: str) -> SimpleNamespace:
    return SimpleNamespace(id=f"pin-{key}", what=what, kind="world boss", key=f"worldboss:{key}")


class TheFeedsNextTests(unittest.TestCase):
    """Through the overlay's feed itself, on the feed tests' made schedule at 30 Sep 18:42:13 UTC: the Megadestroyer's
    18:30 run is on, the Fire Elemental starts at 18:45."""

    def setUp(self) -> None:
        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)

    def a_window(self, done: set[str]) -> AWindow:
        account = AccountState(unlocks={"minis": set()}, worldbosses=set(done))
        account.areas["worldbosses"] = AreaStatus("worldbosses", True, at="2026-09-30T18:40:00+00:00",
                                                  last_observed="2026-09-30T18:40:00+00:00")
        window = AWindow(self.root, account=account)
        window.pins = (a_boss("Megadestroyer", "megadestroyer"), a_boss("Fire Elemental", "fire_elemental"))
        return window

    def the_feed(self, window: AWindow) -> dict:
        return overlay.Feed(window, clock=lambda: MOMENT, fetch=None).keep()["appointment"]

    def test_a_pin_done_today_is_not_next_the_next_row_is(self) -> None:
        self.assertEqual("Megadestroyer", self.the_feed(self.a_window(set()))["name"], "not done: his first pin")
        self.assertEqual("Fire Elemental", self.the_feed(self.a_window({"megadestroyer"}))["name"])

    def test_the_box_the_feed_builds_has_his_account(self) -> None:
        window = self.a_window({"megadestroyer"})
        feed = overlay.Feed(window, clock=lambda: MOMENT, fetch=None)
        rows, _ = feed._box(MOMENT)
        # Block 58, section 2: the done pin follows the pin not done in the box the feed builds too.
        self.assertEqual(["Fire Elemental", "Megadestroyer"], [r["what"] for r in rows], "the done pin after")
        self.assertEqual([False, True], [bool(r.get("done")) for r in rows])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
