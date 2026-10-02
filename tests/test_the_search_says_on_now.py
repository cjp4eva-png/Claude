"""The pin search says "On now." for a thing whose run is on (block 41, section 1d; the block-40 check's Finding 15
= question 216: at 23:53 the search said "Night in Castora | Next at 23:40." and "Help the Outposts in Tangled
Depths | Next at 22:50." - both running then - while the box said "on now" for a pinned event during its run).

The search's note comes from the clock the Appointments box and the overlay's "Next" count from
(``compass.overlay.run_or_next``, through ``estreya.next_said``); after the run, "Next at HH:MM." again.  The weekly
key - a week long, every week, always on - keeps its next start."""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from types import SimpleNamespace

from compass.sources.estreya import ON_NOW, load_events, next_said

from tests.test_the_pin_search_offers_everything import SCHEDULE, local, utc


class NextSaid(unittest.TestCase):
    def setUp(self) -> None:
        from tests.compass_support import temp_root

        root = temp_root()
        (root / "estreya").mkdir(parents=True)
        (root / "estreya" / "events.json").write_text(json.dumps(SCHEDULE), encoding="utf-8")
        self.events = load_events(root)

    def test_during_a_run_on_now_and_the_run_s_own_start(self) -> None:
        # The first Preparations window: every 2 hours from 00:00 UTC, 5 minutes long.
        self.assertEqual((utc(6), ON_NOW), next_said(self.events["First Preparations on Dragon's End"], utc(6, 2)))

    def test_after_the_run_the_next_start(self) -> None:
        self.assertEqual((utc(8), f"Next at {local(utc(8))}."),
                         next_said(self.events["First Preparations on Dragon's End"], utc(6, 6)))

    def test_before_the_run_its_start(self) -> None:
        self.assertEqual((utc(6), f"Next at {local(utc(6))}."),
                         next_said(self.events["First Preparations on Dragon's End"], utc(5, 59)))

    def test_the_weekly_key_always_on_keeps_its_next_start(self) -> None:
        start, said = next_said(self.events["Weekly Black Lion Key"], utc(20, 43))
        self.assertTrue(said.startswith("Next on "), said)


class TheSearch(unittest.TestCase):
    """AppState.command_search at a moment inside the first Preparations run (06:02 UTC, 29 Sep)."""

    def setUp(self) -> None:
        from tests.test_the_appointments_hold_everything import MATCH, a_reference as tasks_reference, an_account

        reference = tasks_reference()
        (reference / "estreya").mkdir(parents=True, exist_ok=True)
        (reference / "estreya" / "events.json").write_text(json.dumps(SCHEDULE), encoding="utf-8")
        events = load_events(reference)
        account = an_account(match=MATCH)
        from compass.server import AppState

        self.app = SimpleNamespace(
            snapshot=lambda: (SimpleNamespace(account=account, reference=SimpleNamespace(items={})), None),
            events=lambda: events, settings=SimpleNamespace(reference=SimpleNamespace(directory=str(reference))),
            _schedule_pairing=lambda where: {**AppState._schedule_pairing(where), "map_names": {}})

    def search(self, typed: str, at: _dt.datetime) -> list[tuple[str, str]]:
        from unittest import mock

        from compass.server import AppState

        class Pinned(_dt.datetime):
            @classmethod
            def now(cls, tz=None):  # noqa: ANN001, ANN206
                return at if tz is None else at.astimezone(tz)

        with mock.patch("compass.server._dt.datetime", Pinned):
            return [(m["what"], m["note"]) for m in AppState.command_search(self.app, typed)["matches"]]

    def test_a_running_window_says_on_now_and_comes_first(self) -> None:
        self.assertEqual([("First Preparations on Dragon's End", "On now."),
                          ("Second Preparations on Dragon's End", f"Next at {local(utc(6, 13))}."),
                          ("Third Preparations on Dragon's End", f"Next at {local(utc(6, 53))}.")],
                         self.search("preparations", utc(6, 2)))

    def test_after_its_run_the_next_start_again(self) -> None:
        found = dict(self.search("preparations", utc(6, 6)))
        self.assertEqual(f"Next at {local(utc(8))}.", found["First Preparations on Dragon's End"])


if __name__ == "__main__":
    unittest.main()
