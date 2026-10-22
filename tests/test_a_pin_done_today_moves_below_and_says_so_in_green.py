"""A pin done today moves below the pins not done, and says "done today" in green (block 58, section 2; his 428 and
429; the block-57 report's Finding 3, its check's Finding 8).

At 8a96340 a pinned chest done today kept its place at the top of the Appointments box - at 00:05 a done Amnytas pin
"next at 20:00" stood above Skywatch "next at 01:00, every 2 hours", though the overlay's "Next" already skipped it -
and its "done today" was plain grey where the listed row's is green.  Now, within the pins, the rows done today follow
the rows not done (each group in today's order), and the page draws a done pin's tick in the checklist's "ok" class,
the listed row's green; the overlay's "Next" is unchanged.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path
from unittest import mock

from compass import overlay
from compass.projects import ProjectStore
from compass.screens import command

from compass.command import Mine

from tests.compass_support import temp_root
from tests.test_a_pinned_chest_done_today_says_its_next_run import AMNYTAS, EVENTS, METAS, NAYOS, NOW, SKY, clock

UTC = _dt.timezone.utc
WEB = Path(command.__file__).resolve().parents[1] / "web"


class APinDoneTodayMovesBelow(unittest.TestCase):
    def setUp(self) -> None:
        # Three pinned chests at 00:05 on 12 Oct his clock, pinned in this order.
        self.mine = Mine(path=Mine.file(temp_root() / "state"))
        self.mine.pin(AMNYTAS, kind="map chest", key="mapchest:amnytas_heros_choice_chest")
        self.mine.pin(SKY, kind="map chest", key="mapchest:skywatch_archipelago_heros_choice_chest")
        self.mine.pin(NAYOS, kind="map chest", key="mapchest:inner_nayos_heros_choice_chest")

    def box(self, done: set[str] = frozenset()) -> dict:
        def progress(account, thing, lists=None, judged=None):  # noqa: ANN001, ANN202
            return ("done today", True) if thing.what in done else ("not done today", False)

        with mock.patch.object(command, "api_progress", progress):
            return command.appointments(ProjectStore([]), {}, self.mine, EVENTS, NOW,
                                        lists={"metas": METAS, "map_names": {}})

    def order(self, done: set[str] = frozenset()) -> list[str]:
        return [row["what"] for row in self.box(done=done)["pinned"]]

    def test_three_pins_at_0005_amnytas_done(self) -> None:
        self.assertEqual([AMNYTAS, SKY, NAYOS], self.order(), "none done: the schedule's clock, as before")
        self.assertEqual([SKY, NAYOS, AMNYTAS], self.order({AMNYTAS}))
        pinned = {row["what"]: row for row in self.box(done={AMNYTAS})["pinned"]}
        self.assertEqual(f"next at {clock(_dt.datetime(2026, 10, 13, 0, 0, tzinfo=UTC))}", pinned[AMNYTAS]["when"])
        self.assertEqual("next at " + clock(_dt.datetime(2026, 10, 12, 5, 0, tzinfo=UTC)) + ", every 2 hours",
                         pinned[SKY]["when"])

    def test_each_group_keeps_todays_order(self) -> None:
        self.assertEqual([NAYOS, AMNYTAS, SKY], self.order({AMNYTAS, SKY}),
                         "the two done pins after the one not done, in the schedule's order")
        self.assertEqual([AMNYTAS, SKY, NAYOS], self.order({AMNYTAS, SKY, NAYOS}), "all done: today's order")

    def test_a_done_pin_follows_the_pinned_game_tasks_too(self) -> None:
        box = self.box(done={AMNYTAS})
        self.assertEqual(AMNYTAS, box["pinned"][-1]["what"])
        self.assertTrue(all(not row.get("done") for row in box["pinned"][:-1]))

    def test_the_overlays_next_is_unchanged(self) -> None:
        found = overlay.box_appointment(command.rows_in_order(self.box(done={AMNYTAS})), EVENTS, NOW)
        self.assertEqual(SKY, found[0]["what"])
        self.assertEqual(_dt.datetime(2026, 10, 12, 5, 0, tzinfo=UTC), found[2])

    def test_the_page_draws_a_done_pins_tick_in_the_listed_rows_green(self) -> None:
        js = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertIn('if (row.tick && row.done) {', js)
        self.assertIn('detail.appendChild(el("span", "ok", cut < 0 ? row.tick : row.tick.slice(0, cut)));', js)
        # The listed row's tick: the same class, no new colour.
        self.assertIn('detail.appendChild(el("span", tick.ok ? "ok" : "notyet", tick.text));', js)
        self.assertIn(".ok{color:var(--up)}", (WEB / "app.css").read_text(encoding="utf-8"))

if __name__ == "__main__":  # pragma: no cover
    unittest.main()
