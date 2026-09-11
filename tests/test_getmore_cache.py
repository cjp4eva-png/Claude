"""A worked-out route answer must outlive the data it was worked out from.

Measured 2026-09-11: a walk for an item whose roads pay in a currency took 136 s,
while the resident data reloads about every 5 minutes.  Keyed to the data version,
the answer was stale before it landed and the tab spun for ever.
"""

from __future__ import annotations

import datetime as _dt
import threading
import unittest
from unittest import mock

from compass.server import AppState

from tests.compass_support import make_settings, temp_root


class AnswerOutlivesItsDataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = AppState(make_settings(temp_root()))
        self.state.loaded_at = _dt.datetime(2026, 9, 11, 4, 0, tzinfo=_dt.timezone.utc)
        self.walks: list[tuple] = []
        self.release = threading.Event()

    def fake_walk(self, key, version):        # type: ignore[no-untyped-def]
        self.walks.append((key, version))
        self.release.wait(timeout=5)
        payload = {"cheapest": {"label": "Buy"}, "others": [], "quantity": key[1],
                   "version": self.state.loaded_at.isoformat(), "worked_out_at": "2026-09-11T04:00:10+00:00"}
        with self.state._jobs_lock:
            self.state._jobs[key] = payload
            self.state._jobs_running.discard(key)

    def test_the_first_ask_says_working_and_starts_one_walk(self) -> None:
        with mock.patch.object(AppState, "_run_getmore", self.fake_walk):
            first = self.state.getmore(19721, 250)
            self.assertTrue(first["working"])
            self.state.getmore(19721, 250)
            self.release.set()
        self.assertEqual(1, len(self.walks), "a second ask while one is running must not start another")

    def test_a_data_reload_does_not_throw_the_answer_away(self) -> None:
        with mock.patch.object(AppState, "_run_getmore", self.fake_walk):
            self.state.getmore(19721, 250)
            self.release.set()
            self.walks.clear()
            for _ in range(50):                       # let the fake walk record its answer
                if self.state._jobs:
                    break
                threading.Event().wait(0.02)
            self.assertTrue(self.state._jobs, "the walk recorded an answer")

            # the recorder writes a snapshot and the resident data is swapped
            self.state.loaded_at = _dt.datetime(2026, 9, 11, 4, 5, tzinfo=_dt.timezone.utc)
            answer = self.state.getmore(19721, 250)

        self.assertNotIn("working", answer, "the answer in hand is served, never a blank")
        self.assertEqual("Buy", answer["cheapest"]["label"])
        self.assertTrue(answer["working_on_newer"], "and it says a newer one is being worked out")
        self.assertEqual("2026-09-11T04:00:10+00:00", answer["worked_out_at"], "with how old it is")
        self.assertEqual(1, len(self.walks), "one fresh walk started behind it")

    def test_an_error_is_not_retried_for_ever(self) -> None:
        with self.state._jobs_lock:
            self.state._jobs[(1, 1)] = {"error": "no item with id 1"}
        answer = self.state.getmore(1, 1)
        self.assertEqual("no item with id 1", answer["error"])
        self.assertNotIn("working_on_newer", answer)


if __name__ == "__main__":
    unittest.main()
