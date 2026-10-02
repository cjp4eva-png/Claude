"""The gw2.app puller: order of work, the envelope, caching, backoff, resume, missing items."""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest

from gw2api.testing import FakeTransport, Stub

from compass.gw2app import FEEDS, Gw2AppPuller, Task
from compass.http import HttpClient

from tests.compass_support import make_settings, temp_root
from tests.test_reference_web import ManualClock


def puller_for(root, transport, *, priority=(), tradable=(), everything=(), rate=10.0):  # type: ignore[no-untyped-def]
    settings = make_settings(root)
    clock = ManualClock()
    http = HttpClient(transport=transport, clock=clock, throttle_seconds=0.0, max_attempts=1)
    puller = Gw2AppPuller(settings, http=http, clock=clock, item_ids=lambda: everything,
                          tradable_ids=lambda: tradable, priority_ids=lambda: priority)
    return puller, clock


class StopWhenItSettles(ManualClock):
    """A clock that ends the run the moment the puller settles into its wait.

    The puller's idle wait is an hour, written in sixty-second slices; this lets
    one slice pass and then stops it, which is the same path a real hour takes.
    """

    def __init__(self, stop: threading.Event) -> None:
        super().__init__()
        self.stop = stop

    def wait(self, seconds: float, event: threading.Event | None = None) -> bool:
        if seconds >= 60.0:
            self.stop.set()
        return super().wait(seconds, event)


def prices_body(item_id: int, points: int = 3) -> dict:  # type: ignore[type-arg]
    return {"from": 1, "to": 2, "item_id": item_id, "resolution": "daily",
            "prices": [{"item_id": item_id, "date": 1388534400 + 86400 * i, "buy_price": 100 + i, "buy_count": 10,
                        "sell_price": 120 + i, "sell_count": 20} for i in range(points)]}


class PullerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.transport = FakeTransport(default=Stub(body={"ok": True}))
        for name, (path, _) in FEEDS.items():
            self.transport.handle(path.split("?")[0], lambda c, name=name: Stub(body={"feed": name}))
        self.transport.handle("/prices?", lambda c: Stub(body=prices_body(int(c.url.split("/items/")[1].split("/")[0]))))
        self.transport.handle("/items/", lambda c: Stub(body={"item": {"id": int(c.url.split("/items/")[1].split("?")[0])},
                                                              "acquisitionMethods": [], "usedIn": []}))

    def test_held_items_then_tradable_then_the_rest_a_page_each(self) -> None:
        """No feed is pulled since block 40 (section 5; THE list item 178): the game's own data answers each of
        them.  No price history since block 41 (section 3; his 162): an item's price over time is Compass's own
        history store and the recorder's series.  The pages and their re-read at a game update stay."""
        self.assertEqual({}, FEEDS)
        puller, clock = puller_for(self.root, self.transport, priority=[5], tradable=[5, 7], everything=[3, 5, 7])
        done = []
        while True:
            task = puller.step()
            if task is None:
                break
            done.append((task.kind, task.key))
        self.assertEqual([("item", "5"), ("item", "7"), ("item", "3")],
                         done, "no feed first: the queue starts with what he holds, a page each")
        self.assertEqual([], [call.url for call in self.transport.calls_to("gw2.app") if "/items/" not in call.url],
                         "not one request to anything but the item pages")
        self.assertEqual([], [call.url for call in self.transport.calls_to("gw2.app") if "/prices" in call.url],
                         "and not one for a price history, though gw2.app would answer it")
        page = json.loads(puller.item_path(7).read_text(encoding="utf-8"))
        self.assertEqual(("gw2app", "curated"), (page["source"], page["confidence"]))
        self.assertTrue(page["request_id"] and page["fetched_at"])
        self.assertFalse((puller.root / "prices").exists() or (puller.root / "hourly").exists(),
                         "no price file written")
        health = puller.health_payload()
        self.assertEqual({"items": 3}, health["cached"], "the item pages alone are counted")
        self.assertEqual(0, health["errors"])

    def test_nothing_cached_is_fetched_twice_and_a_restart_resumes(self) -> None:
        puller, clock = puller_for(self.root, self.transport, tradable=[5], everything=[5])
        while puller.step() is not None:
            pass
        first = puller.progress.requests
        again, _ = puller_for(self.root, self.transport, tradable=[5], everything=[5])
        self.assertIsNone(again.step(), "everything is cached: nothing to do")
        self.assertEqual(first, len(self.transport.calls_to("gw2.app")))

    def test_a_429_backs_off_at_once_and_keeps_the_task(self) -> None:
        self.transport.queue("/items/9?", [Stub(status=429, body="slow down")])
        puller, clock = puller_for(self.root, self.transport, tradable=[9], everything=[9])
        for _ in FEEDS:
            puller.step()
        self.assertIsNone(puller.step(), "the 429 is not a result")
        self.assertGreater(puller._in_backoff(), 0)
        self.assertEqual(1, puller.progress.errors)
        self.assertIsNone(puller.step(), "still backing off")
        clock.advance(31)
        task = puller.step()
        self.assertEqual(("item", "9"), (task.kind, task.key), "the same task, retried after the backoff")
        self.assertTrue(puller.item_path(9).is_file())

    def test_a_404_is_recorded_as_missing_and_skipped(self) -> None:
        self.transport.queue("/items/11?", [Stub(status=404, body="no such item")])
        puller, _ = puller_for(self.root, self.transport, everything=[11])
        for _ in FEEDS:
            puller.step()
        task = puller.step()
        self.assertEqual("item", task.kind)
        self.assertEqual({"item": [11]}, puller.progress.missing)
        self.assertFalse(puller.item_path(11).is_file())
        self.assertIsNone(puller.step())

    def test_when_everything_is_cached_it_says_when_it_will_look_again(self) -> None:
        # "Checking again within the hour" is not a time a person can hold you
        # to; the health file carries the clock time, and the window reads it.
        settings = make_settings(self.root)
        stop = threading.Event()
        clock = StopWhenItSettles(stop)
        http = HttpClient(transport=self.transport, clock=clock, throttle_seconds=0.0, max_attempts=1)
        puller = Gw2AppPuller(settings, http=http, clock=clock, item_ids=lambda: ())
        while puller.step() is not None:
            pass
        self.assertIsNone(puller.health_payload()["next_check_at"],
                          "it says nothing about a next check while there is work left")
        idle_at = clock.now()
        puller.run(stop)
        health = json.loads((puller.state_dir / "health.json").read_text(encoding="utf-8"))
        self.assertEqual((idle_at + _dt.timedelta(hours=1)).isoformat(), health["next_check_at"])

    def test_an_id_gw2app_does_not_have_is_written_down_once(self) -> None:
        # It was appended once per run, and the health window reads the line off
        # the length of the list: 101 real ones had become 808 entries.
        for _ in range(3):
            # A fresh puller each time, as a restart is: the done-list is rebuilt
            # from the cache, so the 404 is asked for again and appended again.
            self.transport.queue("/items/11?", [Stub(status=404, body="no such item")])
            puller, _ = puller_for(self.root, self.transport, everything=[11])
            while puller.step() is not None:
                pass
        self.assertEqual({"item": [11]}, puller.progress.missing)
        self.assertEqual({"item": 1}, puller.health_payload()["missing"])

    def test_a_file_that_already_repeats_them_is_cleaned_when_it_is_read(self) -> None:
        puller, _ = puller_for(self.root, self.transport, everything=[])
        puller.progress.missing = {"item": [11, 11, 12, 11, 12]}
        puller._save_progress()
        again, _ = puller_for(self.root, self.transport, everything=[])
        self.assertEqual({"item": [11, 12]}, again.progress.missing,
                         "each one once, in the order it was first seen")
        self.assertEqual({"item": 2}, again.health_payload()["missing"])

    def test_run_stops_on_the_event(self) -> None:
        puller, clock = puller_for(self.root, self.transport, everything=[])
        stop = threading.Event()
        stop.set()
        puller.run(stop)
        self.assertTrue((puller.state_dir / "health.json").is_file())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
