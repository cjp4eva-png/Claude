"""The position sender stops cleanly even when it is stopped while it starts (block 42, section 2(g); the rotation
check's question 178, his 161).

The rotation coding chat's trace (prompts/rotation-1-runs/runs/tests-rotations-1.txt), and once more in block 42's
own run of tests.test_the_overlay_feed: "RuntimeError: cannot join thread before it is started" - stop() joined a
thread start() had made and not started yet (the window closing while its sender starts).  stop() now joins only a
thread that runs; one made and not started ends by itself once it starts, on the stop and the None it is handed."""

from __future__ import annotations

import threading
import unittest
from types import SimpleNamespace

from compass.maps.sender import Sender


class TheSenderStopsBeforeItStarts(unittest.TestCase):
    def sender(self) -> Sender:
        return Sender(reader=SimpleNamespace(read=lambda: None), send_to="127.0.0.1", port=9, every_seconds=0.05)

    def test_stopped_between_making_its_threads_and_starting_them(self) -> None:
        sender = self.sender()
        # Exactly the race: the threads made, not started.
        sender._after_thread = threading.Thread(target=sender._write_down, name="compass-position-record", daemon=True)
        sender._thread = threading.Thread(target=sender._run, name="compass-position-sender", daemon=True)
        after, run = sender._after_thread, sender._thread
        sender.stop()                                   # raised "cannot join thread before it is started"
        self.assertIsNone(sender._thread)
        self.assertIsNone(sender._after_thread)
        # Started late, both end by themselves: the stop is set, and the record thread is handed its None.
        after.start()
        run.start()
        after.join(2.0)
        run.join(2.0)
        self.assertFalse(after.is_alive() or run.is_alive())

    def test_stopped_right_after_it_is_made_or_started(self) -> None:
        self.sender().stop()                            # never started
        for _ in range(20):
            sender = self.sender()
            sender.start()
            sender.stop()
            self.assertIsNone(sender._thread)
            self.assertIsNone(sender._after_thread)

    def test_stopped_from_another_thread_while_it_starts(self) -> None:
        failures: list[BaseException] = []
        for _ in range(50):
            sender = self.sender()
            starting = threading.Thread(target=sender.start, daemon=True)
            starting.start()
            try:
                sender.stop()
            except BaseException as exc:  # noqa: BLE001 - counted below
                failures.append(exc)
            starting.join(2.0)
            sender.stop()
        self.assertEqual([], failures)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
