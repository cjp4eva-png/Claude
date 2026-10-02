"""(block 41, section 4; THE list item 185) ONE reading of an item's price over time, for every reader.

The facts of 1 October: the Item tab's chart read the recorder's series AND gw2.app's daily page, and not the history
store; Ectoplasm's gw2.app page ended on 10 September, so the chart had no gw2.app day at 7d and shorter and 9 days
at 30d; the phone's averages called a 9-day early-September average "over the last month"; the CLI item screen read
the same page.  Now the three call compass.history.over_time, which joins the recorder's series (wherever it
reaches) with the history store (before it: minute lines for a window of two days or less, hourly for ninety days or
less, daily for the rest; DataWars2's line on a day both sources hold), says which source answers which part and the
period each really covers, and says an empty window in place.  Nothing reads reference/gw2app/prices.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.everywhere import NO_PRICE_BEFORE, NO_PRICES_BETWEEN, NO_PRICES_YET
from compass.history import over_time
from compass.history.over_time import covers_words, empty_words, held_from, mean, price_over_time
from compass.series import Point

from tests.compass_support import temp_root

UTC = _dt.timezone.utc
NOW = _dt.datetime(2026, 10, 2, 7, 0, tzinfo=UTC)
#: The recorder began on 10 September at 06:19 (UTC): a point every six hours from then.
BEGAN = _dt.datetime(2026, 9, 10, 6, 19, tzinfo=UTC)
ITEM = 19721


class Recorded:
    """The recorder's series as compass.series.SeriesStore reads it: the value in force kept when a window opens."""

    def __init__(self, root: Path, points: list[Point]) -> None:
        self.root = root
        self.points = sorted(points, key=lambda p: p.at)
        self.asked: list[_dt.datetime | None] = []

    def read(self, item_id: int, since: _dt.datetime | None = None) -> list[Point]:
        self.asked.append(since)
        if int(item_id) != ITEM:
            return []
        if since is None:
            return list(self.points)
        before = [p for p in self.points if p.at < since]
        return ([before[-1]] if before else []) + [p for p in self.points if p.at >= since]


def the_recorder(root: Path) -> Recorded:
    points, at, n = [], BEGAN, 0
    while at <= NOW:
        points.append(Point(at, 1800 + n % 7, 1900 + n % 11, 700000, 1700000))
        at += _dt.timedelta(hours=6)
        n += 1
    return Recorded(root / "state" / "market" / "series", points)


def write(root: Path, kind: str, lines: list[dict]) -> None:
    path = root / kind / f"{ITEM}.jsonl.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        for line in sorted(lines, key=lambda l: (l["at"], l["source"])):
            handle.write(json.dumps(line) + "\n")


def line(at: str, source: str, buy: int, sell: int) -> dict:
    return {"at": at, "source": source, "buy": buy, "sell": sell, "buy_qty": 600000, "sell_qty": 1600000,
            "sold": None, "bought": None, "a field of the source's own": 1}


def days(first: _dt.date, last: _dt.date) -> list[str]:
    out, day = [], first
    while day <= last:
        out.append(day.isoformat())
        day += _dt.timedelta(days=1)
    return out


def the_store(root: Path) -> Path:
    """A history store for one item: DataWars2's days from 12 October 2012 (with a gap from 2 December 2025 to
    31 August 2026), GW2EI's days 28 July to 23 September (one of them, 15 August, a day DataWars2 lacks), GW2EI's
    hours 28 July 18:00 to 23 September 06:00 and its minutes for 10 August."""
    store = root / "state" / "market" / "history"
    dw2 = (days(_dt.date(2012, 10, 12), _dt.date(2012, 10, 20)) + days(_dt.date(2025, 9, 1), _dt.date(2025, 12, 1))
           + [d for d in days(_dt.date(2026, 9, 1), _dt.date(2026, 9, 30))])
    gw2ei = days(_dt.date(2026, 7, 28), _dt.date(2026, 9, 23))
    daily = [line(d, "datawars2", 1400 + i % 50, 1500 + i % 50) for i, d in enumerate(dw2)]
    daily += [line(d, "gw2ei", 2800, 2900) for d in gw2ei if d not in set(dw2) or d == "2026-09-05"]
    write(store, "daily", daily)
    hours, at = [], _dt.datetime(2026, 7, 28, 18, 0, tzinfo=UTC)
    while at <= _dt.datetime(2026, 9, 23, 6, 0, tzinfo=UTC):
        hours.append(line(at.strftime("%Y-%m-%dT%H:%M:%SZ"), "gw2ei", 2000, 2100))
        at += _dt.timedelta(hours=1)
    write(store, "hourly", hours)
    minutes, at = [], _dt.datetime(2026, 8, 10, 0, 0, tzinfo=UTC)
    while at < _dt.datetime(2026, 8, 11, 0, 0, tzinfo=UTC):
        minutes.append(line(at.strftime("%Y-%m-%dT%H:%M:00Z"), "gw2ei", 2050, 2150))
        at += _dt.timedelta(minutes=10)
    write(store, "minute", minutes)
    return store


class TheOneRuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.series = the_recorder(self.root)
        self.store = the_store(self.root)

    def reading(self, since, until=None):  # noqa: ANN001, ANN202
        return price_over_time(ITEM, series=self.series, history_root=self.store, since=since, until=until, now=NOW)

    def test_where_the_recorder_reaches_it_answers_alone_and_the_store_is_not_opened(self) -> None:
        with mock.patch.object(over_time, "read", side_effect=AssertionError("the store was opened")):
            for span in (_dt.timedelta(hours=1), _dt.timedelta(days=1), _dt.timedelta(days=7)):
                with self.subTest(span=span):
                    reading = self.reading(NOW - span)
                    self.assertEqual([], reading.store)
                    self.assertEqual(["recorder"], [part.kind for part in reading.parts])
                    self.assertTrue(covers_words(reading).startswith("your recorder: "))

    def test_thirty_days_are_the_store_s_hours_then_the_recorder_the_whole_thirty(self) -> None:
        since = NOW - _dt.timedelta(days=30)
        reading = self.reading(since)
        self.assertEqual({"hourly"}, {p["kind"] for p in reading.store}, "no daily figure where the hours stand")
        self.assertEqual(_dt.datetime(2026, 9, 2, 7, 0, tzinfo=UTC), reading.store[0]["t"],
                         "the hour that holds the window's start")
        self.assertEqual(_dt.datetime(2026, 9, 10, 6, 0, tzinfo=UTC), reading.store[-1]["t"])
        self.assertEqual(BEGAN, reading.recorder[0]["t"])
        self.assertEqual(since, held_from(reading), "the whole thirty days")
        self.assertEqual(["hourly", "recorder"], [part.kind for part in reading.parts])
        self.assertEqual(("GW2EI",), reading.parts[0].sources)
        self.assertIn("the history store: 192 hourly figures (GW2EI), ", covers_words(reading))

    def test_a_year_is_the_store_s_days_datawars2_first_then_the_recorder(self) -> None:
        reading = self.reading(NOW - _dt.timedelta(days=365))
        self.assertEqual({"daily"}, {p["kind"] for p in reading.store})
        by_day = {p["t"].date().isoformat(): p for p in reading.store}
        self.assertEqual("DataWars2", by_day["2026-09-05"]["source"], "on a day both hold, DataWars2's line")
        self.assertNotEqual(2900, by_day["2026-09-05"]["sell"], "never GW2EI's figure for it")
        self.assertEqual(("GW2EI", 2900), (by_day["2026-08-15"]["source"], by_day["2026-08-15"]["sell"]),
                         "and GW2EI's on a day only it holds")
        self.assertEqual("2026-09-10", reading.store[-1]["t"].date().isoformat(),
                         "the day the recorder began stands for its hours before 06:19, and no day after it")
        self.assertEqual(("DataWars2", "GW2EI"), reading.parts[0].sources)
        self.assertEqual("from the history store's daily figure (GW2EI)", by_day["2026-08-15"]["from"])

    def test_all_reaches_back_to_its_first_day(self) -> None:
        reading = self.reading(None)
        self.assertEqual(_dt.datetime(2012, 10, 12, tzinfo=UTC), reading.points[0]["t"])
        self.assertTrue(covers_words(reading).startswith("the history store: "))
        self.assertIn("12 Oct 2012", covers_words(reading))

    def test_a_day_in_august_is_answered_by_the_minute(self) -> None:
        reading = self.reading(_dt.datetime(2026, 8, 10, 2, 0, tzinfo=UTC), _dt.datetime(2026, 8, 10, 22, 0, tzinfo=UTC))
        self.assertEqual({"minute"}, {p["kind"] for p in reading.store})
        self.assertEqual([], reading.recorder)

    def test_an_empty_window_says_so_in_place(self) -> None:
        before = self.reading(_dt.datetime(2011, 1, 1, tzinfo=UTC), _dt.datetime(2011, 6, 1, tzinfo=UTC))
        self.assertEqual(NO_PRICE_BEFORE.format(day="2012-10-12"), empty_words(before))
        self.assertEqual("no price recorded before 2012-10-12", empty_words(before))
        gap = self.reading(_dt.datetime(2026, 1, 1, tzinfo=UTC), _dt.datetime(2026, 1, 5, tzinfo=UTC))
        self.assertEqual(NO_PRICES_BETWEEN.format(since="2026-01-01", until="2026-01-05"), empty_words(gap))
        nothing = price_over_time(46744, series=self.series, history_root=self.store, since=NOW - _dt.timedelta(days=30),
                                  now=NOW)
        self.assertEqual("Compass has no prices of it yet", empty_words(nothing))
        self.assertEqual(NO_PRICES_YET, empty_words(price_over_time(46744, series=self.series, history_root=None,
                                                                    since=None, now=NOW)))
        self.assertEqual("", empty_words(self.reading(NOW - _dt.timedelta(days=1))))

    def test_the_mean_is_weighted_by_time(self) -> None:
        series = Recorded(self.root, [Point(NOW - _dt.timedelta(hours=1), 190, 200, 1, 1)])
        reading = price_over_time(ITEM, series=series, history_root=None, since=NOW - _dt.timedelta(hours=25), now=NOW)
        reading.store = [{"t": NOW - _dt.timedelta(hours=26), "buy": 90, "sell": 100, "wanted": 1, "listed": 1,
                          "kind": "daily", "source": "DataWars2", "from": ""}]
        self.assertAlmostEqual((100 * 24 + 200 * 1) / 25, mean(reading, "sell"))


class TheReadersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.series = the_recorder(self.root)
        self.store = the_store(self.root)

    def test_the_chart_draws_the_recorder_solid_and_the_store_dashed(self) -> None:
        from compass.server import history_payload

        said = history_payload(self.series, self.store, ITEM, since=NOW - _dt.timedelta(days=30), until=None, now=NOW)
        self.assertEqual(192, len(said["store"]))
        self.assertTrue(all(p["from"] == "from the history store's hourly figure (GW2EI)" for p in said["store"]))
        self.assertEqual(said["recorder"][0]["t"], BEGAN.isoformat())
        self.assertEqual("", said["nothing"])
        self.assertIn("your recorder: ", said["covers"])
        self.assertNotIn("daily", said, "gw2.app's daily line is gone")
        empty = history_payload(self.series, self.store, 46744, since=None, until=None, now=NOW)
        self.assertEqual(([], [], "Compass has no prices of it yet"), (empty["recorder"], empty["store"], empty["nothing"]))

    def test_the_cli_item_screen_reads_every_window_from_it(self) -> None:
        from compass.screens.item import history_lines

        lines = history_lines(self.series, self.store, ITEM, NOW)
        self.assertEqual(["1 h", "6 h", "24 h", "7 d", "30 d", "1 y", "all time"], [l.label for l in lines])
        self.assertIn("192 hourly figures (GW2EI)", lines[4].covers)
        self.assertIn("12 Oct 2012", lines[6].covers)
        nothing = history_lines(self.series, self.store, 46744, NOW)
        self.assertEqual({"Compass has no prices of it yet"}, {l.nothing for l in nothing})

    def test_the_phone_s_month_covers_thirty_days(self) -> None:
        from compass.mcp.lookups import LookUps

        look = LookUps.__new__(LookUps)
        look.world = SimpleNamespace(state=SimpleNamespace(series=self.series))
        with mock.patch("compass.mcp.lookups._now", return_value=NOW):
            found = {a["over"]: a for a in look.averages(ITEM)}
        month = found["a month"]
        self.assertTrue(month["whole"])
        self.assertEqual("the last month, 2 September to 2 October", month["covers"])
        self.assertEqual("the history store's hourly figures (GW2EI) and Compass's record", month["source"])
        self.assertTrue(found["a year"]["whole"])
        self.assertIn("the history store's daily figures (DataWars2 and GW2EI)", found["a year"]["source"])
        said = LookUps.average_words(list(found.values()))
        self.assertIn("over the last month", said)
        self.assertNotIn("gw2.app", said)


    def test_the_phone_reads_the_store_where_his_settings_keep_it(self) -> None:
        """The question server's world works on a copy of his state that leaves the history store out (6.28 GB): the
        truth of section 4 heard the phone's month say "since 10 September, 22 days" on the copy's own reading."""
        from compass.mcp.lookups import LookUps
        from tests.compass_support import make_settings

        his = make_settings(self.root)                         # his state: <root>/state, the store in it
        copy = the_recorder(temp_root())                       # the copy: the series, no history store beside it
        look = LookUps.__new__(LookUps)
        look.world = SimpleNamespace(his=his, state=SimpleNamespace(series=copy))
        self.assertEqual(self.store, look.history_reading()[0])
        with mock.patch("compass.mcp.lookups._now", return_value=NOW):
            month = {a["over"]: a for a in look.averages(ITEM)}["a month"]
        self.assertTrue(month["whole"])
        self.assertEqual("the history store's hourly figures (GW2EI) and Compass's record", month["source"])


class NothingReadsGw2AppsPricePagesTests(unittest.TestCase):
    def test_no_code_reads_them(self) -> None:
        import compass

        root = Path(compass.__file__).resolve().parent
        readers = []
        pattern = re.compile(r'"gw2app"\s*/\s*"prices"|"gw2app",\s*"prices"|gw2app/prices|gw2app\\\\prices|'
                             r"gw2app_ranges|daily_means")
        for path in list(root.rglob("*.py")) + list(root.rglob("*.js")):
            for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = text.split("#", 1)[0] if path.suffix == ".py" else text.split("//", 1)[0]
                if pattern.search(code):
                    readers.append(f"{path.relative_to(root)}:{number}")
        self.assertEqual([], readers)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
