"""Block 23, section 2: the Market's fast flips list is stored on its own, and the walk
starts when a sweep lands (list item 124; block 22's finding 4).

Both lists were worked out in one thread and stored together at the end, and the
walk started only when the Market tab was opened: the flips box said "being worked
out" through the slow walk it does not show (7.4 s at a start, 23.4 s after a new
sweep), and the first Market visit after a sweep waited about 48 s with 15 re-asks.
"""

from __future__ import annotations

import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import compass.flips as flips
from compass.screens.ages import AS_OF_AGAIN
from compass.server import AppState
from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world

ROOT = Path(__file__).resolve().parent.parent


def a_flip(item_id: int, *, slow: bool = False) -> flips.Flip:
    return flips.Flip(item_id=item_id, name=f"Thing {item_id}", buy_at=100, sell_at=200, each=70, percent=0.7,
                      could=1, tied_up=100, sold=2, filled=3, slow=slow)


class Walks:
    """flips.find and flips.find_slow as the window calls them, each able to be held."""

    def __init__(self) -> None:
        self.fast_held = threading.Event()
        self.slow_held = threading.Event()
        self.fast_held.set()
        self.slow_held.set()
        self.fast = 0
        self.slow = 0
        self.fast_ids: list[list[int]] = []

    def find(self, **kw):                            # noqa: ANN003, ANN201
        self.fast += 1
        self.fast_held.wait(10)
        return [a_flip(1000 + self.fast)], {"passed": 1, "priced": 10}

    def find_slow(self, **kw):                       # noqa: ANN003, ANN201
        self.slow += 1
        self.fast_ids.append(list(kw.get("fast_ids") or []))
        self.slow_held.wait(10)
        return [a_flip(2000 + self.slow, slow=True)], {"slow": 1, "with_gain": 1, "priced": 10}


def wait_until(test, seconds: float = 10.0):  # noqa: ANN001, ANN201
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if test():
            return True
        time.sleep(0.02)
    raise AssertionError("not within the time")


class KeptApartTests(unittest.TestCase):
    def setUp(self) -> None:
        root = temp_root()
        build_world(root)
        self.app = AppState(make_settings(root))
        self.app.load()
        self.addCleanup(self.app._stop.set)
        self.walks = Walks()
        self.key = ["sweep 1"]
        for one in (mock.patch.object(flips, "find", self.walks.find),
                    mock.patch.object(flips, "find_slow", self.walks.find_slow),
                    mock.patch.object(AppState, "flips_key", lambda app: self.key[0])):
            one.start()
            self.addCleanup(one.stop)

    def box(self) -> dict:
        import datetime as _dt

        return self.app.flips_box(None, _dt.datetime.now(tz=_dt.timezone.utc))

    def slow(self) -> dict:
        import datetime as _dt

        return self.app.slow_box(_dt.datetime.now(tz=_dt.timezone.utc))

    def running(self) -> bool:
        return bool(getattr(self.app, "_flips_running", False))

    def test_the_fast_list_is_ready_while_the_walk_still_runs(self) -> None:
        self.walks.slow_held.clear()
        self.assertTrue(self.box()["working"], "nothing worked out yet: working")
        wait_until(lambda: getattr(self.app, "_flips_fast", None) is not None)
        box = self.box()
        self.assertFalse(box["working"], "the fast list is in: the flips box waits for nothing more")
        self.assertEqual(["Thing 1001"], [row["item"] for row in box["rows"]])
        self.assertTrue(self.slow()["working"], "the slow box has its own word until its walk is done")
        self.walks.slow_held.set()
        wait_until(lambda: not self.running())
        self.assertFalse(self.slow()["working"])
        self.assertEqual([[1001]], self.walks.fast_ids, "the walk leaves out what the fast list holds")

    def test_a_sweep_landing_starts_both_behind_the_screen(self) -> None:
        self.box()
        wait_until(lambda: not self.running())
        self.key[0] = "sweep 2"
        self.app.flips_are_stale()                   # what the prices' reload now does
        wait_until(lambda: not self.running())
        self.assertEqual((2, 2), (self.walks.fast, self.walks.slow), "no visit asked, and both are in")
        box, slow = self.box(), self.slow()
        self.assertEqual((False, False), (box["working"], slow["working"]))
        self.assertEqual((None, None), (box.get("again"), slow.get("again")),
                         "both stored for this sweep: the page asks nothing again")
        self.assertEqual(["Thing 1002"], [row["item"] for row in box["rows"]])

    def test_during_a_rebuild_the_kept_lists_are_served_with_their_time(self) -> None:
        self.box()
        wait_until(lambda: not self.running())
        self.walks.fast_held.clear()
        self.key[0] = "sweep 2"
        self.app.flips_are_stale()
        started = time.monotonic()
        box, slow = self.box(), self.slow()
        self.assertLess(time.monotonic() - started, 1.0, "the page does not block")
        self.walks.fast_held.set()
        wait_until(lambda: not self.running())
        for one in (box, slow):
            self.assertFalse(one["working"])
            self.assertTrue(one["again"])
            said = one["subline"].rsplit(" · ", 1)[-1]
            self.assertRegex(said, r"^as of \d\d:\d\d, being worked out again$")
            self.assertEqual(AS_OF_AGAIN.format(clock=said[6:11]), said)
        self.assertEqual(["Thing 1001"], [row["item"] for row in box["rows"]], "the kept rows")

    def test_sweeps_landing_during_a_walk_make_exactly_one_more(self) -> None:
        self.walks.fast_held.clear()
        self.box()
        for key in ("sweep 2", "sweep 3", "sweep 4"):
            self.key[0] = key
            self.app.flips_are_stale()
        self.walks.fast_held.set()
        wait_until(lambda: not self.running())
        self.assertEqual(2, self.walks.fast, "the walk running, and one more for the newest sweep")
        self.assertEqual("sweep 4", self.app._flips_fast[0])
        self.assertEqual("sweep 4", self.app._flips_slow[0])

    def test_the_prices_sweep_starts_the_walk_and_the_books_sweep_folds_into_it(self) -> None:
        """One walk per sweep pair (block 26, section 4): the prices sweep starts it; the
        book sweep of the same mark is read by that walk, and starts none of its own."""
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        body = source[source.index("    def _reload_prices"):source.index("    def _reload_books")]
        self.assertIn("self.flips_are_stale()", body)
        body = source[source.index("    def _reload_books"):source.index("    def _reload_exchange")]
        self.assertNotIn("self.flips_are_stale()", body)


class ThePageTests(unittest.TestCase):
    def test_the_page_asks_again_only_while_a_list_is_being_worked_out(self) -> None:
        page = (ROOT / "compass" / "web" / "market.js").read_text(encoding="utf-8")
        load = page[page.index("  function load() {"):page.index("  // Safe to sell is what he holds")]
        self.assertIn("return b.working || b.again;", load)
        slow = page[page.index("  function slowBoxFor(stamp) {"):page.index("  function render(data) {")]
        self.assertIn("if (box.again && state.open) askAgainSoon();", slow)
        self.assertIn("if (held && held.box && !held.box.again) return held.box;", slow)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
