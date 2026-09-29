"""Block 29, section 2: judging one drop costs the same whatever the day's size - and
gives exactly what the whole day built at the same moment gives (THE CENTRAL TRUTH of the
block: equivalence).

A made day of every kind of message his days hold - a box opened, a kill, a salvage with a
kit and one with a salvage-o-matic's fee, a coin payment and the thing it bought, a vendor
purchase for karma, coin and karma alone, things he held and things he did not, a burst of
valuable drops - is heard one message at a time, each judged the moment it lands.  Then the
same window builds the day whole.  The two are compared row for row: kind, words, worth, the
alert and its reason, the order.  0 differ.
"""

from __future__ import annotations

import datetime as _dt
import time
import unittest
from types import SimpleNamespace

from compass import drf, droprecord
from compass.alerts import Alerts, Rule
from compass.graph.model import Item
from compass.keptday import Inputs, KeptDay
from compass.screens import drops as screen
from compass.server import AppState
from tests.compass_support import make_settings, temp_root
from tests.test_alerts_sound_at_once import a_ledger_read, a_read
from tests.test_the_drop_record import message

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc
BOX, KIT, BOOTS, ECTO, DUST, MOTE, INFUSION, TONIC, QUARTZ, ORE, BAG = (
    88145, 23045, 36711, 19721, 24277, 109239, 84882, 103474, 43773, 19700, 46731)
COIN, KARMA = 1, 2
NAMES = {BOX: ("Zephyrite Supply Box", "Container", 0), KIT: ("Master's Salvage Kit", "Tool", 0),
         BOOTS: ("Berserker's Boots", "Armor", 120), ECTO: ("Glob of Ectoplasm", "CraftingMaterial", 1706),
         DUST: ("Pile of Crystalline Dust", "CraftingMaterial", 2104),
         MOTE: ("Mote of Seer Transcendence", "Trophy", 110326773),
         INFUSION: ("Festive Confetti Infusion", "UpgradeComponent", 190000000),
         TONIC: ("Bog Queen Combat Tonic", "Consumable", 42100022), QUARTZ: ("Quartz Crystal", "CraftingMaterial", 34),
         ORE: ("Gold Ore", "CraftingMaterial", 80), BAG: ("Large Crafting Bag", "Container", 0)}


def a_graph() -> SimpleNamespace:
    items = {i: Item(id=i, name=n, type=t, rarity="Exotic", level=80, vendor_value=5, flags=frozenset(),
                     icon=f"https://render/{i}.png") for i, (n, t, _) in NAMES.items()}
    prices = {i: SimpleNamespace(buy_price=p or None, sell_price=(p * 11 // 10) or None)
              for i, (_, _, p) in NAMES.items()}
    reference = SimpleNamespace(items=items, currencies={COIN: "Coin", KARMA: "Karma"}, currency_icons={},
                                recipes_by_output={})
    return SimpleNamespace(reference=reference, market=SimpleNamespace(prices=prices),
                           tradable=lambda item: (item.type != "Container", "tradable"))


def stamp(at: _dt.datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond:06d}0Z"


def a_day(start: _dt.datetime, many: int, *, every: float = 0.35) -> list[tuple[_dt.datetime, dict, dict]]:
    """``many`` messages from ``start``, every ``every`` seconds: the kinds his days hold, over
    and over, with a burst of valuable drops in the middle."""
    kinds = [
        lambda n: ({BOX: -1, ECTO: 1 + n % 3, QUARTZ: 2, ORE: 1}, {COIN: 12}),     # a box opened
        lambda n: ({DUST: 1 + n % 2}, {}),                                          # a kill, a thing he holds
        lambda n: ({KIT: -1, BOOTS: -1, ECTO: 1, DUST: 2}, {}),                    # salvaged with a kit
        lambda n: ({BOOTS: -1, ECTO: 2}, {COIN: -60}),                              # a salvage-o-matic's fee
        lambda n: ({}, {COIN: -170600}),                                           # a coin payment ...
        lambda n: ({ECTO: 100}, {}),                                                # ... and what it bought
        lambda n: ({BAG: 1}, {KARMA: -4998}),                                       # bought for karma
        lambda n: ({}, {COIN: 12345}),                                              # coin alone
        lambda n: ({QUARTZ: 5}, {KARMA: 100}),                                      # a thing he did not hold
    ]
    out = []
    at = start
    for n in range(many):
        items, curr = kinds[n % len(kinds)](n)
        if n == many // 2:
            items, curr = {MOTE: 1}, {}                                             # a burst ...
        elif n == many // 2 + 1:
            items, curr = {TONIC: 1}, {}
        elif n == many // 2 + 2:
            items, curr = {INFUSION: 1, BOX: -1}, {}                                # ... the loudest last
        elif n == many // 2 + 3:
            items, curr = {MOTE: 1}, {}
        out.append((at, items, curr))
        at += _dt.timedelta(seconds=every)
    return out


def a_line(at: _dt.datetime, items: dict, curr: dict, ordinal: int, machine: str = "CHINO-DESKTOP") -> dict:
    hearing = drf.Hearing(machine=machine, connection="made", ordinal=ordinal, arrived_at=at)
    return droprecord.Builder(machine=machine).build(drf.parse(message(stamp(at), items, curr,
                                                                       character="Supply Side Jesuz")), hearing)


def a_window(held: dict | None = None, *, reads_ago: tuple[float, ...] = (180.0,)) -> AppState:
    app = AppState(make_settings(temp_root()))
    app.graph = a_graph()
    for minutes in reads_ago:
        a_read(app, held if held is not None else {DUST: 40, ECTO: 300, MOTE: 1}, minutes_ago=minutes)
    a_ledger_read(app, seconds_from_now=-7200)
    Alerts([Rule(1, True, 30000, sound="levelup.wav"), Rule(2, True, 100000, sound="rune.wav"),
            Rule(3, True, 10000, sound="jewel.wav")], path=Alerts.file(app.settings.storage.state_directory)).save()
    sounds = Alerts.sounds_dir(app.settings.storage.state_directory)
    sounds.mkdir(parents=True, exist_ok=True)
    for name in ("levelup.wav", "rune.wav", "jewel.wav"):
        (sounds / name).write_bytes(b"RIFF")
    return app


def the_day(app: AppState) -> list[tuple]:
    """Every row of today as the tab shows it and every alert as decided, in order."""
    said = app.today_kept()
    rows = [(r["key"], r["name"], r["kind"], r["from"], r["waiting"], r["not_a_drop"], r["worth"], r["worth_text"],
             r["basis"], r["quantity"], r["who"]) for r in said["rows"]]
    fired = [(f.at, f.item_id, f.rule, f.sound, f.silent_because, f.worth, f.map_name) for f in app.judge_today()]
    return rows + [("counted", said["counted"], said["folded"])] + fired


def differences(one: list, two: list) -> list[str]:
    out = [f"{n}: {a} | {b}" for n, (a, b) in enumerate(zip(one, two)) if a != b]
    if len(one) != len(two):
        out.append(f"lengths {len(one)} and {len(two)}")
    return out


class AtOnceEqualsTheWholeDayTests(unittest.TestCase):
    def check(self, app: AppState, lines: list[dict]) -> tuple[list, list]:
        for line in lines:
            app._write_the_alerts_log(app.heard_at_once(line))
        heard = the_day(app)
        app._build_today()                        # the same moment, the day built whole
        whole = the_day(app)
        return heard, whole

    def test_a_made_day_heard_drop_by_drop_is_the_day_built_whole(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 90))]
        heard, whole = self.check(app, lines)
        self.assertEqual([], differences(heard, whole))
        kinds = {row[2] for row in heard if isinstance(row[2], str)}
        self.assertTrue({"drop", "used", "coin", "currency", "purchase"} <= kinds, kinds)
        self.assertTrue(any(row[2] == "drop" and row[4] for row in heard), "some wait for a read")
        self.assertTrue(any(row[2] == "drop" and not row[4] for row in heard), "some are drops at once")
        self.assertTrue(any(len(row) == 7 and row[2] is not None for row in heard), "some sounded")
        self.assertTrue(any(len(row) == 7 and row[4] == "a louder one was already sounding for this burst"
                            for row in heard), "and the burst's rule decided the rest")

    def test_with_a_read_in_the_middle_of_the_day(self) -> None:
        app = a_window(reads_ago=(180.0, 12.0))
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 90, every=10.0))]
        heard, whole = self.check(app, lines)
        self.assertEqual([], differences(heard, whole))

    def test_the_other_pcs_hearing_folds_the_same_way(self) -> None:
        """Both PCs heard each message; the other's line lands a moment later - the drop is
        folded with it (its key the first hearing's, its map the best one's), as the whole
        day folds the two."""
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=20)
        lines = []
        for n, (at, items, curr) in enumerate(a_day(start, 30)):
            mine = a_line(at + _dt.timedelta(milliseconds=40), items, curr, n + 1)
            theirs = a_line(at + _dt.timedelta(milliseconds=10 if n % 2 else 70), items, curr, n + 1,
                            machine="DEDICATED-PC")
            theirs["key"] = f"drflive:other:{n + 1}"
            theirs["map_id"], theirs["map_name"] = 1206, "Mistlock Sanctuary"
            lines += [mine, theirs]
        heard, whole = self.check(app, lines)
        self.assertEqual([], differences(heard, whole))
        self.assertTrue(any("Mistlock Sanctuary" in str(row[10]) for row in heard[:30]))


class OneDropCostsTheSameTests(unittest.TestCase):
    """One landing on a made day of 1,000 rows and of 100,000: the same time within a
    factor of 2."""

    def a_kept_day(self, rows: int) -> tuple[KeptDay, AppState]:
        app = a_window()
        self.addCleanup(app._stop.set)
        day = app.today_kept()["day"]
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(hours=3)
        made = []
        from compass.drops import Verdict

        for n in range(rows):
            at = start + _dt.timedelta(milliseconds=97 * n)
            item = (DUST, ECTO, QUARTZ, ORE)[n % 4]
            made.append(droprecord.to_events({"key": f"drflive:day:{n}", "at": droprecord.stamp7(stamp(at)),
                                              "character": "Supply Side Jesuz", "items": [[item, 1]],
                                              "currencies": [], "seen_by": ["CHINO-DESKTOP"]}, app.graph)[0])
        judged = [(event, Verdict("drop", says="dropped", confirmed=False, waiting="seen in game, not yet confirmed"))
                  for event in reversed(made)]
        inputs = app._day_inputs(day, app.trades_asked_at())
        kept = KeptDay.built_from(day, judged, inputs, row_of=lambda e, v: {"kind": v.kind, "name": e.name,
                                                                           "worth": e.worth},
                                  counted=rows)
        kept.row_of = screen.row_of
        with app._today_done:
            app._today = kept
        return kept, app

    def one_landing(self, rows: int) -> float:
        kept, app = self.a_kept_day(rows)
        now = _dt.datetime.now(tz=UTC)
        took = []
        for n in range(30):
            line = a_line(now + _dt.timedelta(milliseconds=n), {BOX: -1, ECTO: 2, DUST: 1}, {COIN: 20}, 900000 + n)
            started = time.perf_counter()
            app.heard_at_once(line)
            took.append(time.perf_counter() - started)
        took.sort()
        return took[len(took) // 2]

    def test_a_hundred_times_the_day_is_not_twice_the_cost(self) -> None:
        small = self.one_landing(1000)
        big = self.one_landing(100000)
        print(f"[one landing] 1,000 rows: {small * 1000:.2f} ms; 100,000 rows: {big * 1000:.2f} ms")
        self.assertLess(big, 2 * small + 0.002)


class NothingIsReadFromTheDiskPerDropTests(unittest.TestCase):
    """His rules read once for 1,000 landings and again after they are written; the holdings
    folders listed once for 1,000 landings (at the day's build, never per drop); the alerts'
    log opened once."""

    def test_a_thousand_landings(self) -> None:
        from unittest import mock

        import compass.alerts as alerts_module
        import compass.drops as drops_module

        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=40)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 1000, every=0.5))]
        loads, listed = [], []
        real_load, real_newest = alerts_module.Alerts.load, drops_module._newest_in
        real_over = drops_module.Holdings.over.__func__

        def load(cls, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            loads.append(1)
            return real_load(*a, **kw)

        def over(cls, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
            listed.append(1)
            return real_over(cls, *a, **kw)

        with mock.patch.object(alerts_module.Alerts, "load", classmethod(load)), \
                mock.patch.object(drops_module.Holdings, "over", classmethod(over)), \
                mock.patch.object(drops_module, "_newest_in", lambda root: listed.append(1) or real_newest(root)):
            for line in lines:
                app._write_the_alerts_log(app.heard_at_once(line))
            self.assertEqual(1, len(loads), "his rules read once for 1,000 drops")
            self.assertEqual(1, len(listed), "the holdings read once, at the day's build")
            Alerts([Rule(1, True, 1, sound="levelup.wav")], path=Alerts.file(app.settings.storage.state_directory)).save()
            app._write_the_alerts_log(app.heard_at_once(a_line(_dt.datetime.now(tz=UTC), {DUST: 1}, {}, 5000)))
            self.assertEqual(2, len(loads), "and again once they are written")
        self.assertEqual(1, app._alerts_log().opened, "the alerts' log opened once")
        self.assertTrue(app.judge_today())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
