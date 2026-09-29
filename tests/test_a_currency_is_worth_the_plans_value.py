"""Block 33, section 3: a wallet currency on the Drops tab is worth what the plans say that
many are worth, on today's rows too (THE list item 174; the check of block 32, Findings 6
and 10).

Block 32 took the smallest rung's rate times the quantity, which is the plans' value only
inside that rung: on his four real days 51 currency rows went past it and read 0.02 to
8.92 times the plans' value - Karma +50,000 read 109g 35s 16c where the plans say 17g 72s
27c.  And today's rows were priced once, when built or when they landed, and kept the old
value after a rate moved while past days showed the new one.

The fixture ladders are written ASCENDING like his real file (78 of 79 ladders ascend, and
``value_of`` walks the rungs in file order): Karma (1000, 987, 21586) (10000, 9870,
200000) - capacity 9,870; Festival Token (1000, 1000, 123456) (10000, 9000, 900000) -
capacity 9,000.  The expected numbers come from the same fixture through ``value_of``, and
the named ones are Karma 1 -> 22, 260 -> 5,686, 987 -> 21,586, 5,000 -> 102,187, 9,870 ->
200,000, 9,871 -> None, -4,998 -> -102,146; Festival Token 27 -> 3,333, 9,001 -> None.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from compass import everywhere
from compass.alerts import Alerts
from compass.blackbox import Event
from compass.contracts import golden
from compass.drops import KIND_CURRENCY, KIND_DROP, KIND_SPENT, Verdict
from compass.graph.currencies import CurrencyRate, CurrencyRates, Rung
from compass.screens import drops as screen
from compass.server import AppState
from tests.page_files import WEB
from tests.test_a_days_recorded_count_is_one_number import DAY, at
from tests.test_alerts_sound_at_once import a_line, a_window, now_stamp
from tests.test_the_drop_record import message

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

ROOT = Path(__file__).resolve().parent.parent
KARMA, FESTIVAL_TOKEN, LEAGUE_TICKET = 2, 50, 30
BEYOND = "more than the plans can spend today"


def karma(top: int = 200000, priced_from: str = "2026-09-15T18:49:57") -> CurrencyRate:
    """The Karma ladder, its 10,000 rung worth ``top`` copper."""
    return CurrencyRate(KARMA, "Karma", "derived", [Rung(1000, 987, 21586, ("k",)), Rung(10000, 9870, top, ("k",))],
                        priced_from=priced_from)


def rates(top: int = 200000, priced_from: str = "2026-09-15T18:49:57") -> CurrencyRates:
    return CurrencyRates({
        1: CurrencyRate(1, "Coin", "coin", [Rung(1000, 1000, 1000, ("gold is gold",))]),
        KARMA: karma(top, priced_from),
        FESTIVAL_TOKEN: CurrencyRate(FESTIVAL_TOKEN, "Festival Token", "derived",
                                     [Rung(1000, 1000, 123456, ("a",)), Rung(10000, 9000, 900000, ("b",))]),
        LEAGUE_TICKET: CurrencyRate(LEAGUE_TICKET, "PvP League Ticket", "unknown", [], waiting=["no route"]),
    })


def a_row(entity: int, quantity: int, name: str, kind: str = "currency") -> Event:
    return Event(id=0, dedup_key=f"k:{entity}:{quantity}", occurred_at=at(DAY, "10:00:00"),
                 character="Supply Side Jesuz", entity_kind=kind, entity_id=entity, quantity=quantity, name=name)


def a_karma_row(quantity: int) -> dict:
    verdict = Verdict(KIND_SPENT, says=f"spent {-quantity:,} Karma") if quantity < 0 else Verdict(KIND_CURRENCY, says="")
    return screen.row_of(a_row(KARMA, quantity, "Karma"), verdict, screen.currency_values(rates()))


class TheLadderTests(unittest.TestCase):
    def test_a_quantity_inside_the_first_rung_is_the_first_rungs_rate_times_it(self) -> None:
        row = a_karma_row(500)
        self.assertEqual(int(round(500 * 21586 / 987)), row["worth"])
        self.assertEqual(screen.currency_values(rates()).worth(KARMA, 500), row["worth"])
        self.assertEqual(("", screen.BASIS_BUY_ORDER), (row["worth_text"], row["basis"]))

    def test_a_quantity_past_the_first_rung_reads_the_ladder_up_never_the_smallest_rung_times_it(self) -> None:
        row = a_karma_row(5000)
        self.assertEqual(102187, row["worth"])
        self.assertEqual(karma().value_of(5000), row["worth"])
        self.assertNotEqual(int(round(5000 * 21586 / 987)), row["worth"], "109,352 was block 32's answer")
        for quantity, expected in ((1, 22), (260, 5686), (987, 21586), (9870, 200000)):
            self.assertEqual(expected, a_karma_row(quantity)["worth"], quantity)
            self.assertEqual(karma().value_of(quantity), expected)

    def test_a_quantity_past_the_capacity_is_more_than_the_plans_can_spend_today(self) -> None:
        self.assertIsNone(karma().value_of(9871))
        row = a_karma_row(9871)
        self.assertIsNone(row["worth"])
        self.assertEqual(BEYOND, row["worth_text"])
        self.assertEqual(everywhere.BEYOND_THE_PLANS, row["worth_text"])
        self.assertEqual(screen.BASIS_BEYOND, row["basis"])
        self.assertFalse(screen.matches(row, at_least=1), "a thing nobody priced is not worth nothing")
        self.assertTrue(screen.matches(row))
        token = screen.row_of(a_row(FESTIVAL_TOKEN, 9001, "Festival Token"), Verdict(KIND_CURRENCY, says=""),
                              screen.currency_values(rates()))
        self.assertEqual((None, BEYOND, screen.BASIS_BEYOND), (token["worth"], token["worth_text"], token["basis"]))

    def test_a_spent_quantity_is_the_same_value_below_nought(self) -> None:
        self.assertEqual(-102187, a_karma_row(-5000)["worth"])
        self.assertEqual(-102146, a_karma_row(-4998)["worth"])
        self.assertEqual(-karma().value_of(4998), a_karma_row(-4998)["worth"])
        spent = a_karma_row(-9871)
        self.assertEqual((None, BEYOND, screen.BASIS_BEYOND), (spent["worth"], spent["worth_text"], spent["basis"]))

    def test_a_currency_with_no_figure_keeps_a_wallet_currency(self) -> None:
        values = screen.currency_values(rates())
        self.assertFalse(values.beyond(LEAGUE_TICKET, 2))
        self.assertIsNone(values.worth(LEAGUE_TICKET, 2))
        for given in (values, None):
            row = screen.row_of(a_row(LEAGUE_TICKET, 2, "PvP League Ticket"), Verdict(KIND_CURRENCY, says=""), given)
            self.assertEqual((None, "a wallet currency", screen.BASIS_NOT_PRICED),
                             (row["worth"], row["worth_text"], row["basis"]))
        # Nothing to read the ladders from: no figure, never beyond.
        none = screen.row_of(a_row(KARMA, 9871, "Karma"), Verdict(KIND_CURRENCY, says=""))
        self.assertEqual((None, "a wallet currency", screen.BASIS_NOT_PRICED),
                         (none["worth"], none["worth_text"], none["basis"]))

    def test_coin_and_items_are_as_they_were(self) -> None:
        values = screen.currency_values(rates())
        coin = screen.row_of(a_row(1, 125, "Coin"), Verdict(KIND_CURRENCY, says=""), values)
        self.assertEqual((125, "", screen.BASIS_BUY_ORDER), (coin["worth"], coin["worth_text"], coin["basis"]))
        spent = screen.row_of(a_row(1, -487, "Coin"), Verdict(KIND_SPENT, says=""), values)
        self.assertEqual(-487, spent["worth"])
        item = a_row(19721, 1, "Glob of Ectoplasm", kind="item")
        self.assertEqual(screen.row_of(item, Verdict(KIND_DROP, says="")),
                         screen.row_of(item, Verdict(KIND_DROP, says=""), values))


class TheValuesTests(unittest.TestCase):
    def test_the_values_hold_every_known_ladder_and_no_coin_and_no_unknown(self) -> None:
        values = screen.currency_values(rates())
        self.assertEqual({KARMA, FESTIVAL_TOKEN}, set(values.rates))
        self.assertEqual(123456, values.worth(FESTIVAL_TOKEN, 1000), "the 1,000 rung whole")
        self.assertEqual(3333, values.worth(FESTIVAL_TOKEN, 27))
        self.assertEqual((), screen.currency_values(None).mark)
        self.assertEqual({}, screen.currency_values(None).rates)

    def test_the_mark_moves_with_any_rung_of_any_currency_and_not_otherwise(self) -> None:
        same = screen.currency_values(rates()).mark
        self.assertEqual(same, screen.currency_values(rates()).mark)
        self.assertNotEqual(same, screen.currency_values(rates(top=200001)).mark,
                            "the 10,000 rung's value one copper up, the 1,000 rung unchanged")
        self.assertEqual(same, screen.currency_values(rates(priced_from="2026-09-28T10:31:00")).mark,
                         "priced_from alone moves nothing")
        worked = rates()
        worked.rates[KARMA].worked_at, worked.rates[KARMA].spent_prices = "2026-09-28T10:31:00", {19721: [1, 2]}
        self.assertEqual(same, screen.currency_values(worked).mark)
        gained = rates()
        gained.rates[LEAGUE_TICKET] = CurrencyRate(LEAGUE_TICKET, "PvP League Ticket", "derived",
                                                   [Rung(1000, 40, 25306, ("t",))])
        self.assertNotEqual(same, screen.currency_values(gained).mark, "a currency gaining a figure")
        self.assertEqual({KARMA, FESTIVAL_TOKEN}, {cid for cid, _ in same}, "Coin is never in it")
        self.assertEqual(((1000, 987, 21586), (10000, 9870, 200000)), dict(same)[KARMA])


def a_window_with_the_rates(rules=None) -> AppState:  # noqa: ANN001
    app = a_window(rules)
    app.graph.reference.currencies = {1: "Coin", KARMA: "Karma", FESTIVAL_TOKEN: "Festival Token"}
    app.graph.currency_rates = rates()
    return app


def the_karma_entry(kept) -> object:  # noqa: ANN001
    return next(entry for entry in kept.asc if entry.base.entity_kind == "currency" and entry.base.entity_id == KARMA)


def the_coin_entry(kept) -> object:  # noqa: ANN001
    return next(entry for entry in kept.asc if entry.base.is_coin)


def log_lines(app: AppState) -> int:
    path = Alerts.log_file(app.settings.storage.state_directory)
    return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0


class TodaysRowsTests(unittest.TestCase):
    """Block 33, section 3b: today's kept rows carry the mark of the values and are priced
    again when a value moves - their verdicts and alerts untouched."""

    def a_day_with_karma(self) -> tuple[AppState, object]:
        app = a_window_with_the_rates()
        self.addCleanup(app._stop.set)
        app.heard_at_once(a_line(message(now_stamp(-2), {}, {KARMA: 5000}), ordinal=1))
        app.heard_at_once(a_line(message(now_stamp(-1), {}, {1: 125}), ordinal=2))
        kept = app.kept_today()
        self.assertEqual(102187, the_karma_entry(kept).said("worth"))
        self.assertEqual(125, the_coin_entry(kept).said("worth"))
        self.assertEqual(screen.currency_values(rates()).mark, kept.marks["currency_values"])
        return app, kept

    def test_todays_rows_are_priced_again_when_a_value_moves_and_their_verdicts_and_alerts_are_not(self) -> None:
        app, kept = self.a_day_with_karma()
        entry, coin = the_karma_entry(kept), the_coin_entry(kept)
        before = (kept.seq, app._today_seq, app._heard_seq, kept.built, entry.verdict,
                  (entry.rule, entry.sound, entry.why), kept.fired(entry), coin.seq, log_lines(app), kept.rows)
        app.graph.currency_rates.rates[KARMA] = karma(top=300000)
        with self.assertLogs(app.log, level="INFO") as said:
            self.assertEqual(1, app.reprice_today_if_the_values_moved(), "the Karma row, not the Coin row")
        self.assertEqual(["today's wallet-currency rows are worth the plans' new values: 1 row priced again"],
                         [record.getMessage() for record in said.records], "one INFO line, in words")
        self.assertEqual(karma(top=300000).value_of(5000), entry.said("worth"))
        self.assertEqual(147363, entry.said("worth"))
        self.assertGreater(kept.seq, before[0])
        self.assertEqual(before[1] + 1, app._today_seq)
        self.assertGreater(app._heard_seq, before[2])
        self.assertEqual(before[3], kept.built, "a re-price is not a judging")
        self.assertEqual(before[4], entry.verdict)
        self.assertEqual(before[5], (entry.rule, entry.sound, entry.why))
        self.assertEqual(before[6], kept.fired(entry))
        self.assertEqual(before[7], coin.seq, "the Coin row is not touched")
        self.assertEqual(before[8], log_lines(app), "the alerts log has nothing new")
        self.assertEqual(before[9], kept.rows)
        self.assertEqual(screen.currency_values(app.graph.currency_rates).mark, kept.marks["currency_values"])
        after = (kept.seq, app._today_seq, app._heard_seq)
        with self.assertNoLogs(app.log, level="INFO"):
            self.assertEqual(0, app.reprice_today_if_the_values_moved(), "nothing moved since")
        self.assertEqual(after, (kept.seq, app._today_seq, app._heard_seq))

    def test_the_refresh_prices_them_again(self) -> None:
        app, kept = self.a_day_with_karma()
        entry = the_karma_entry(kept)
        app.graph.currency_rates.rates[KARMA] = karma(top=300000)
        app.check_today()
        self.assertEqual(147363, entry.said("worth"))
        self.assertIs(kept, app.kept_today(), "the same kept day, not a day judged again")

    def test_a_row_beyond_the_plans_gets_the_box_and_back(self) -> None:
        app, kept = self.a_day_with_karma()
        entry = the_karma_entry(kept)
        app.graph.currency_rates.rates[KARMA] = CurrencyRate(KARMA, "Karma", "derived", [Rung(1000, 987, 21586, ("k",))])
        self.assertEqual(1, app.reprice_today_if_the_values_moved())
        self.assertEqual((None, BEYOND, screen.BASIS_BEYOND),
                         (entry.said("worth"), entry.said("worth_text"), entry.said("basis")))
        app.graph.currency_rates.rates[KARMA] = karma()
        self.assertEqual(1, app.reprice_today_if_the_values_moved())
        self.assertEqual((102187, "", screen.BASIS_BUY_ORDER),
                         (entry.said("worth"), entry.said("worth_text"), entry.said("basis")))

    def test_the_since_answer_carries_the_repriced_rows_by_key(self) -> None:
        app, kept = self.a_day_with_karma()
        entry = the_karma_entry(kept)
        seq = kept.seq
        app.graph.currency_rates.rates[KARMA] = karma(top=300000)
        app.reprice_today_if_the_values_moved()
        said = app.drops_since(day=kept.day, after="", have=True, changed=seq, built=kept.built)
        self.assertEqual([entry.base.dedup_key], [row["key"] for row in said["rows"]])
        self.assertEqual(147363, said["rows"][0]["worth"])
        self.assertGreaterEqual(said["seq"], kept.seq)
        self.assertEqual([], said["gone"])
        floored = app.drops_since(day=kept.day, after="", have=True, changed=seq, built=kept.built, at_least=147364)
        self.assertEqual([], floored["rows"])
        self.assertEqual([entry.base.dedup_key], floored["gone"])

    def test_a_builds_mark_is_never_newer_than_the_values_its_rows_were_worth_by(self) -> None:
        # The values move while today is built whole (the plan-pricing thread, the exchange
        # follower): the rows are worth by the values pinned before them, and the mark is
        # THEIRS - so the next check finds the mark old and prices the rows again.  With
        # the values kept for 0 s, a build that read them row by row would have priced the
        # rows after the move by the new values and marked the day by them, and the first
        # row would have kept the old value for ever.
        app = a_window_with_the_rates()
        self.addCleanup(app._stop.set)
        app.heard_at_once(a_line(message(now_stamp(-3), {}, {KARMA: 5000}), ordinal=1))
        app.heard_at_once(a_line(message(now_stamp(-2), {}, {KARMA: 987}), ordinal=2))
        old, new = screen.currency_values(rates()).mark, screen.currency_values(rates(top=300000)).mark
        real = screen.row_of

        def moving(event, verdict, values=None):  # noqa: ANN001, ANN202 - the ladder moves under the first row
            app.graph.currency_rates.rates[KARMA] = karma(top=300000)
            return real(event, verdict, values)

        with mock.patch.object(AppState, "CURRENCY_VALUES_SECONDS", 0.0), mock.patch.object(screen, "row_of", moving):
            app._build_today()
        kept = app.kept_today()
        rows = [entry for entry in kept.asc if entry.base.entity_kind == "currency"]
        self.assertEqual(2, len(rows))
        self.assertEqual(old, kept.marks["currency_values"], "the mark of the values the rows were worth by")
        self.assertEqual({102187, 21586}, {entry.said("worth") for entry in rows}, "worth by the pinned values")
        self.assertEqual(1, app.reprice_today_if_the_values_moved(), "the 5,000 row moves; 987 is inside the first rung")
        self.assertEqual(new, kept.marks["currency_values"])
        self.assertEqual({147363, 21586}, {entry.said("worth") for entry in rows})


class APastDayTests(unittest.TestCase):
    def test_a_past_days_rows_are_assembled_again_when_a_value_moves(self) -> None:
        values_a, values_b = screen.currency_values(rates()), screen.currency_values(rates(top=300000))
        feed = [(DAY, [(a_row(KARMA, 5000, "Karma"), Verdict(KIND_CURRENCY, says=""))])]
        held: dict = {}

        def worth(values, mark) -> int:  # noqa: ANN001
            built = screen.build(feed, since=DAY, until=DAY, assembled=held, built_from={DAY: ("x", mark)},
                                 values=values)
            return built["days"][0]["rows"][0]["worth"]

        self.assertEqual(102187, worth(values_a, values_a.mark))
        self.assertEqual(147363, worth(values_b, values_b.mark))
        self.assertEqual(102187, worth(values_a, values_a.mark))
        same = screen.currency_values(rates(priced_from="2026-09-28T10:31:00"))
        self.assertEqual(values_a.mark, same.mark)
        with mock.patch.object(screen, "row_of", wraps=screen.row_of) as made:
            self.assertEqual(102187, worth(same, same.mark))
        self.assertEqual(0, made.call_count, "an unrelated field changed: the assembled rows are reused")


class TheWindowAndThePageTests(unittest.TestCase):
    def test_the_window_keys_past_days_by_the_ladders_mark(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn("values_mark = values.mark", source)
        self.assertNotIn("hash(tuple(sorted(values.items())))", source)
        self.assertNotIn("else {}", source[source.index("def currency_values"):source.index("def drops_row_of")])
        for method in ("def check_today", "def drops_screen", "def _follow_the_exchange", "def _run_plan_pricing"):
            start = source.index(method)
            body = source[start:source.index("\n    def ", start + 1)]
            self.assertIn("self.reprice_today_if_the_values_moved(", body, method)
        build = source[source.index("def _build_today"):source.index("def check_today")]
        self.assertLess(build.index("values = self.currency_values(fresh=True)"), build.index("KeptDay.built_from("),
                        "the values pinned before the rows")
        self.assertIn('"currency_values": values.mark', build)
        self.assertIn("kept.row_of = self.drops_row_of", build)

    def test_the_page_draws_the_not_known_box_in_place_of_the_coins(self) -> None:
        source = (WEB / "drops.js").read_text(encoding="utf-8")
        body = source[source.index("  function worthCell(d, r) {"):source.index("  function open() {")]
        box = body.index('r.basis === "beyond the plans"')
        self.assertLess(box, body.index("window.compassMoney.coins(r.worth"), "the box, before the coins call")
        self.assertIn('el("span", "notknown", r.worth_text)', body)
        self.assertNotIn("title", body[box:body.index("return worth;", box)], "no hover words: the block gives none")
        self.assertIn(".notknown{", (WEB / "app.css").read_text(encoding="utf-8"))

    def test_the_words_are_the_blocks(self) -> None:
        self.assertEqual("more than the plans can spend today", everywhere.BEYOND_THE_PLANS)
        self.assertEqual("beyond the plans", screen.BASIS_BEYOND)
        self.assertIs(everywhere.BEYOND_THE_PLANS, screen.BEYOND_THE_PLANS)
        for word in golden._DEVELOPER_TEXT:
            self.assertNotIn(word, everywhere.BEYOND_THE_PLANS)
        self.assertNotIn(everywhere.BEYOND_THE_PLANS, everywhere.SENTENCES, "not the walker's 'no known way' family")


if __name__ == "__main__":
    unittest.main()
