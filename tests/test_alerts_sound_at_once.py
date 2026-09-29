"""The alerts and the live feed sound and show on the PC he plays on, at once
(block 17, section 6).

The window judges its OWN hearing the moment a data message lands: the drop
line is built in memory, the verdict taken on it, and the band - with the
sound's name - is ready in the same tick, no NAS round trip and no wait on the
raw file or the record's write.  One sound per burst, a louder one interrupts,
every silence written down with its reason exactly as before.  The window on
DEDICATED-PC does the same from the recorder's own hearing, following the
record file the recorder writes there.
"""

from __future__ import annotations

import datetime as _dt
import json
import statistics
import sys
import threading
import time
import unittest
from types import SimpleNamespace

from compass import drf, droprecord
from compass.alerts import LOUDER, NOT_YET, Alerts, Rule, read_log
from compass.graph.model import Item
from compass.server import AppState
from tests.compass_support import make_settings, temp_root
from tests.test_the_drop_record import message

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc
DAGGER, DUST, BOX = 49424, 24277, 88145


def a_graph() -> SimpleNamespace:
    items = {DAGGER: Item(id=DAGGER, name="Viper's Abomination Dagger", type="Weapon", rarity="Legendary", level=80,
                          vendor_value=0, flags=frozenset(), icon="https://render/dagger.png"),
             DUST: Item(id=DUST, name="Pile of Crystalline Dust", type="CraftingMaterial", rarity="Rare", level=0,
                        vendor_value=8, flags=frozenset(), icon="https://render/dust.png"),
             BOX: Item(id=BOX, name="Zephyrite Supply Box", type="Container", rarity="Basic", level=0,
                       vendor_value=0, flags=frozenset({"AccountBound"}), icon="https://render/box.png")}
    prices = {DAGGER: SimpleNamespace(buy_price=83452000), DUST: SimpleNamespace(buy_price=2104)}
    reference = SimpleNamespace(items=items, currencies={1: "Coin"}, currency_icons={})
    market = SimpleNamespace(prices=prices)
    return SimpleNamespace(reference=reference, market=market,
                           tradable=lambda item: (not item.bound, "tradable" if not item.bound else "bound"))


def a_read(app: AppState, held: dict, *, minutes_ago: float = 5.0) -> None:
    """The recorder's newest holdings read, in its own snapshot shape."""
    import gzip
    from pathlib import Path

    at = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=minutes_ago)
    folder = Path(app.settings.storage.directory) / "market" / "holdings" / at.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / f"{at:%H%M%S}-aaaaaaaa.jsonl.gz", "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"kind": "holdings", "started_at": at.isoformat()}}) + chr(10))
        for item_id, count in held.items():
            out.write(json.dumps({"item_id": item_id, "count": count, "location": "materials"}) + chr(10))
        out.write(json.dumps({"_compass_end": {"records": len(held), "problems": []}}) + chr(10))


def a_ledger_read(app: AppState, *, seconds_from_now: float = 60.0) -> None:
    """The recorder's read of his trades, as its health file says it (block 19,
    section 5d): a thing that arrived before it is no pickup nobody knew of."""
    from pathlib import Path

    at = _dt.datetime.now(tz=UTC) + _dt.timedelta(seconds=seconds_from_now)
    path = Path(app.settings.storage.state_directory) / "market" / "market-health.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"jobs": {"transactions": {"last": {"started_at": at.isoformat(), "error": None}}}}),
                    encoding="utf-8")


def a_window(rules=None, *, ledger_read: bool = True) -> AppState:  # noqa: ANN001
    root = temp_root()
    app = AppState(make_settings(root))
    app.graph = a_graph()
    a_read(app, {DUST: 5})                   # he held dust already, and no dagger
    if ledger_read:
        # Since block 19 (section 5d) nothing sounds before the ledger has been
        # asked: these tests of the sound's mechanics judge a line the trades
        # were read after.  The wait itself has its own test below.
        a_ledger_read(app)
    Alerts(rules or [Rule(1, True, 1000000, sound="bell.wav"), Rule(2, True, 5000000, sound="gong.wav")],
           path=Alerts.file(app.settings.storage.state_directory)).save()
    sounds = Alerts.sounds_dir(app.settings.storage.state_directory)
    sounds.mkdir(parents=True, exist_ok=True)
    for name in ("bell.wav", "gong.wav"):
        (sounds / name).write_bytes(b"RIFF")
    return app


def a_line(frame: bytes, ordinal: int = 1) -> dict:
    hearing = drf.Hearing(machine="CHINO-DESKTOP", connection="w", ordinal=ordinal,
                          arrived_at=_dt.datetime.now(tz=UTC))
    return droprecord.Builder(machine="CHINO-DESKTOP").build(drf.parse(frame), hearing)


def now_stamp(seconds: float = 0.0) -> str:
    at = _dt.datetime.now(tz=UTC) + _dt.timedelta(seconds=seconds)
    return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond:06d}0Z"


class NothingWaitsForTheLedgerTests(unittest.TestCase):
    """Block 20, section 1 (his "I absolutely cannot accept that" of 24 September;
    block 19's section 5d made it wait): a drop heard before the trades were read
    sounds the moment it lands, and a purchase Compass can tell at that moment -
    the coin it paid a moment before - never sounds."""

    def test_heard_before_the_trades_were_read_it_sounds_at_once(self) -> None:
        app = a_window(ledger_read=False)
        a_ledger_read(app, seconds_from_now=-60)
        fired = app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        self.assertEqual([(2, "gong.wav")], [(one.rule, one.sound) for one in fired if one.sounded])

    def test_the_coin_a_purchase_paid_a_moment_before_keeps_it_silent(self) -> None:
        app = a_window(ledger_read=False)
        a_ledger_read(app, seconds_from_now=-60)
        app.graph.market.prices[DAGGER] = SimpleNamespace(buy_price=83452000, sell_price=90000000)
        app.heard_at_once(a_line(message(now_stamp(-20), {}, {1: -90000000}), ordinal=1))
        fired = app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1}), ordinal=2))
        self.assertEqual([], [one for one in fired if one.sounded])
        self.assertEqual(["not a drop: bought 1 on the trading post · 9,000g 00s 00c each · 9,000g 00s 00c paid"],
                         [one.silent_because for one in fired])

    def test_a_coin_two_minutes_before_is_not_its_price(self) -> None:
        app = a_window(ledger_read=False)
        a_ledger_read(app, seconds_from_now=-60)
        app.graph.market.prices[DAGGER] = SimpleNamespace(buy_price=83452000, sell_price=90000000)
        app.heard_at_once(a_line(message(now_stamp(-120), {}, {1: -90000000}), ordinal=1))
        fired = app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1}), ordinal=2))
        self.assertEqual([2], [one.rule for one in fired if one.sounded])

    def test_a_box_opened_sounds_at_once_even_with_a_coin_of_its_price_just_before(self) -> None:
        # Something left the bags in its message: never a pickup (block 20, 1a).
        app = a_window(ledger_read=False)
        a_ledger_read(app, seconds_from_now=-60)
        app.graph.market.prices[DAGGER] = SimpleNamespace(buy_price=83452000, sell_price=90000000)
        app.heard_at_once(a_line(message(now_stamp(-20), {}, {1: -90000000}), ordinal=1))
        fired = app.heard_at_once(a_line(message(now_stamp(), {BOX: -1, DAGGER: 1}), ordinal=2))
        self.assertEqual([2], [one.rule for one in fired if one.sounded])


class AboveAThresholdTests(unittest.TestCase):
    def test_the_rules_verdict_and_the_sounds_name_in_the_same_tick(self) -> None:
        app = a_window()
        fired = app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        sounded = [one for one in fired if one.sounded]
        self.assertEqual([(2, "gong.wav", "Viper's Abomination Dagger")],
                         [(one.rule, one.sound, one.name) for one in sounded])
        band = app.heard_since(0, wait=0)
        self.assertTrue(band["landed"])
        self.assertEqual(("Alert 2", "gong.wav", "Viper's Abomination Dagger", 83452000),
                         (band["band"]["label"], band["band"]["sound"], band["band"]["name"], band["band"]["worth"]))

    def test_milliseconds_from_a_frames_arrival_to_the_verdict(self) -> None:
        app = a_window()
        took = []
        for n in range(60):
            frame = message(now_stamp(n * 0.001), {DAGGER: 1, DUST: 3})
            started = time.perf_counter()
            line = droprecord.Builder(machine="CHINO-DESKTOP").build(
                drf.parse(frame), drf.Hearing(machine="CHINO-DESKTOP", connection="t", ordinal=n + 1,
                                              arrived_at=_dt.datetime.now(tz=UTC)))
            app.heard_at_once(line)
            took.append((time.perf_counter() - started) * 1000.0)
        took.sort()
        print(f"[verdict timing] {len(took)} frames: median {statistics.median(took):.2f} ms, "
              f"95th {took[int(len(took) * 0.95)]:.2f} ms, most {took[-1]:.2f} ms", file=sys.stderr)
        self.assertLess(statistics.median(took), 100.0)

    def test_a_held_open_question_wakes_the_moment_a_drop_is_heard(self) -> None:
        app = a_window()
        said = {}

        def ask() -> None:
            said.update(app.heard_since(0, wait=10))

        waiting = threading.Thread(target=ask)
        waiting.start()
        time.sleep(0.2)
        started = time.monotonic()
        app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        waiting.join(5)
        self.assertTrue(said.get("landed"))
        self.assertLess(time.monotonic() - started, 2.0)

    def test_the_drops_tab_shows_the_heard_row_at_once(self) -> None:
        app = a_window()
        app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        from compass.blackbox import today

        fresh = app.drops_since(day=today(), after="2000-01-01T00:00:00+00:00")
        self.assertEqual(["Viper's Abomination Dagger"], [row["name"] for row in fresh["rows"]])
        self.assertEqual(83452000, fresh["rows"][0]["worth"], "priced by what buyers pay")


class OneSoundPerBurstAtOnceTests(unittest.TestCase):
    # Block 31, section 6b: these ran on alerts.at_once, a second copy of the burst rule the
    # window no longer called (today's kept day judges every landing).  The first now runs
    # on the window's own path; the second ("every silence keeps its reason": a drop not
    # yet confirmed waits and says so) is the third's truth on that path, so it went.
    def test_the_first_sounds_a_quieter_one_is_silent_and_a_louder_one_interrupts(self) -> None:
        app = a_window()
        extra = {70001: ("Thing worth 500g", 50000000), 70002: ("Thing worth 200g", 20000000),
                 70003: ("Thing worth 9,000g", 900000000)}
        for cid, (name, worth) in extra.items():
            app.graph.reference.items[cid] = Item(id=cid, name=name, type="Trophy", rarity="Exotic", level=0,
                                                  vendor_value=0, flags=frozenset(), icon="")
            app.graph.market.prices[cid] = SimpleNamespace(buy_price=worth)
        first = app.heard_at_once(a_line(message(now_stamp(-3), {70001: 1}), ordinal=1))
        quieter = app.heard_at_once(a_line(message(now_stamp(-2), {70002: 1}), ordinal=2))
        louder = app.heard_at_once(a_line(message(now_stamp(-1), {70003: 1}), ordinal=3))
        self.assertTrue(first[0].sounded)
        self.assertEqual(LOUDER, quieter[0].silent_because)
        self.assertTrue(louder[0].sounded, "a louder one interrupts")

    def test_a_thing_he_already_held_waits_for_the_next_read_and_says_so(self) -> None:
        app = a_window()
        fired = app.heard_at_once(a_line(message(now_stamp(), {DUST: 3})))
        self.assertEqual(1, len(fired))
        self.assertEqual((False, NOT_YET), (fired[0].sounded, fired[0].silent_because))


class TheLogTests(unittest.TestCase):
    def test_every_evaluation_is_written_down_after_the_band(self) -> None:
        app = a_window()
        line = a_line(message(now_stamp(), {DAGGER: 1, DUST: 1}))
        fired = app.heard_at_once(line)
        app._write_the_alerts_log(fired)
        logged = read_log(app.settings.storage.state_directory)
        self.assertEqual(2, len(logged))
        self.assertEqual({"gong.wav", ""}, {row["sound"] for row in logged},
                         "the dagger sounded; the dust, already held, waits and says why")


class DedicatedPcFollowsTheRecorderTests(unittest.TestCase):
    def test_a_line_the_recorder_writes_is_heard_by_the_window_there(self) -> None:
        app = a_window()
        app.follow_the_record()
        time.sleep(0.4)
        writer = droprecord.Writer(app.settings, machine="DEDICATED-PC")
        writer.put(a_line(message(now_stamp(), {DAGGER: 1})))
        writer.stop()
        said = app.heard_since(0, wait=5)
        app._stop.set()
        self.assertTrue(said["landed"])
        self.assertEqual("Viper's Abomination Dagger", said["band"]["name"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
