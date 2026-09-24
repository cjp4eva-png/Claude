"""The five drop alerts, and the reason one stayed silent.

Five rules, not five tiers.  The number beside one is a label: alert 3 is the
third rule he wrote and nothing more.  And silence always has a reason, because
an alert that can go quiet without saying why is one he stops trusting.
"""

from __future__ import annotations

import json
import unittest

from compass.alerts import (Alerts, HOW_MANY, LOUDER, NOT_A_DROP, NOT_TRADABLE, NOT_YET,
                            NO_PRICE, NO_SOUND, OFF, Rule, UNDER, evaluate, read_log, write_log)
from compass.blackbox import (Event, KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE,
                              KIND_USED)
from compass.drops import MOVED, Verdict
from compass.screens import settings as screen

from tests.compass_support import temp_root


def an_event(second: int = 0, worth: int | None = 100000, **kw) -> Event:
    base = dict(id=second or 1, dedup_key=f"k{second}",
                occurred_at=f"2026-09-14T06:00:{second:02d}+00:00",
                character="Babyrasta", entity_kind="item", entity_id=100 + second,
                quantity=1, name=f"Thing {second}", rarity="Exotic",
                map_name="Bastion of the Penitent", unit_price_copper=worth)
    base.update(kw)
    return Event(**base)


def a_drop(**kw) -> Verdict:
    return Verdict(KIND_DROP, says="dropped", confirmed=kw.pop("confirmed", True), **kw)


class TheyAreFiveRulesNotFiveTiersTests(unittest.TestCase):
    def test_there_are_five_of_them_whatever_the_file_says(self) -> None:
        self.assertEqual(5, HOW_MANY)
        self.assertEqual([1, 2, 3, 4, 5], [r.number for r in Alerts().rules])

    def test_a_new_set_is_all_off_with_no_sound(self) -> None:
        for rule in Alerts().rules:
            self.assertFalse(rule.on)
            self.assertEqual(0, rule.threshold)
            self.assertEqual("", rule.sound)

    def test_the_one_that_sounds_is_the_highest_threshold_it_clears(self) -> None:
        """Highest is about the numbers he typed, and says nothing about which
        alert matters more: alert 1 wins here, because its number is bigger."""
        alerts = Alerts([Rule(1, True, 500000), Rule(3, True, 10000)])
        rule, why = alerts.which(834520)
        self.assertEqual(1, rule.number)
        self.assertEqual("", why)
        rule, why = alerts.which(20000)
        self.assertEqual(3, rule.number, "only the smaller threshold is cleared")

    def test_he_can_set_one_without_touching_the_others(self) -> None:
        root = temp_root()
        alerts = Alerts(path=Alerts.file(root / "state"))
        alerts.set(2, on=True, threshold=50000)
        again = Alerts.load(root / "state")
        self.assertTrue(again.rule(2).on)
        self.assertEqual(50000, again.rule(2).threshold)
        self.assertFalse(again.rule(1).on)
        self.assertFalse(again.rule(3).on)

    def test_there_is_no_sixth(self) -> None:
        with self.assertRaises(ValueError):
            Alerts().rule(6)


class SilenceHasAReasonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.alerts = Alerts([Rule(1, True, 10000)])

    def reason(self, event, verdict, **kw) -> str:
        return evaluate([(event, verdict)], self.alerts, **kw)[0].silent_because

    def test_every_rule_off(self) -> None:
        self.assertEqual(OFF, self.reason(an_event(), a_drop(), **{}) if False else
                         evaluate([(an_event(), a_drop())], Alerts())[0].silent_because)

    def test_under_every_threshold(self) -> None:
        self.assertEqual(UNDER, self.reason(an_event(worth=100), a_drop()))

    def test_nothing_priced_it(self) -> None:
        self.assertEqual(NO_PRICE, self.reason(an_event(worth=None), a_drop()))

    def test_it_cannot_be_sold(self) -> None:
        said = self.reason(an_event(worth=None, tradable=False), a_drop())
        self.assertEqual(NOT_TRADABLE, said)

    def test_a_move_never_sounds_and_says_it_was_a_move(self) -> None:
        moved = an_event(classed="move")
        said = self.reason(moved, Verdict(KIND_MOVE, says=MOVED, confirmed=False))
        self.assertEqual(NOT_A_DROP.format(why=MOVED), said)

    def test_a_currency_says_it_is_a_currency_rather_than_going_in_a_circle(self) -> None:
        """"Not a drop: it is not a drop" told him nothing, and it was what
        Astral Acclaim, Volatile Magic and Unbound Magic all read."""
        acclaim = an_event(name="Astral Acclaim", entity_kind="currency", entity_id=63,
                           worth=None)
        said = self.reason(acclaim, Verdict(KIND_CURRENCY, says="", confirmed=False))
        self.assertEqual(NOT_A_DROP.format(why="a wallet currency"), said)
        self.assertNotIn("it is not a drop", said)

    def test_coin_says_it_is_coin(self) -> None:
        coin = an_event(name="Coin", entity_kind="currency", entity_id=1, worth=None)
        said = self.reason(coin, Verdict(KIND_COIN, says="", confirmed=False))
        self.assertEqual(NOT_A_DROP.format(why="it is coin"), said)

    def test_an_item_that_is_not_a_drop_still_says_what_it_is(self) -> None:
        said = self.reason(an_event(), Verdict(KIND_USED, says="", confirmed=False))
        self.assertEqual(NOT_A_DROP.format(why="it is not an item that can drop"), said)

    def test_no_reason_anywhere_is_circular(self) -> None:
        for kind, event in ((KIND_CURRENCY, an_event(entity_kind="currency", entity_id=63)),
                            (KIND_COIN, an_event(entity_kind="currency", entity_id=1)),
                            (KIND_USED, an_event())):
            said = self.reason(event, Verdict(kind, says="", confirmed=False))
            self.assertNotIn("it is not a drop", said, kind)

    def test_a_thing_he_already_owns_does_not_sound_before_the_read(self) -> None:
        """The one the owner cares about most: an infusion he already has must
        not sound the moment the feed sees it."""
        waiting = Verdict(KIND_DROP, says="dropped", confirmed=False,
                          waiting="seen in game, not yet confirmed")
        self.assertEqual(NOT_YET, self.reason(an_event(), waiting))

    def test_a_missing_sound_file_is_said_rather_than_played_silently(self) -> None:
        self.alerts.set(1, sound="ding.wav")
        said = self.reason(an_event(), a_drop(), have_sound=lambda rule: False)
        self.assertEqual(NO_SOUND, said)

    def test_every_evaluation_is_written_down_silent_ones_included(self) -> None:
        root = temp_root()
        fired = evaluate([(an_event(1, 834520), a_drop()),
                          (an_event(2, 100), a_drop())], self.alerts)
        write_log(root / "state", fired)
        rows = read_log(root / "state")
        self.assertEqual(2, len(rows))
        self.assertEqual({1, None}, {r["rule"] for r in rows})
        quiet = next(r for r in rows if r["rule"] is None)
        self.assertEqual(UNDER, quiet["silent_because"])

    def test_the_log_is_only_ever_appended_to(self) -> None:
        root = temp_root()
        write_log(root / "state", evaluate([(an_event(1), a_drop())], self.alerts))
        write_log(root / "state", evaluate([(an_event(2), a_drop())], self.alerts))
        lines = Alerts.log_file(root / "state").read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(lines))


class OneSoundPerBurstTests(unittest.TestCase):
    def setUp(self) -> None:
        self.alerts = Alerts([Rule(1, True, 1000)])

    def test_sixteen_things_out_of_one_chest_are_one_sound(self) -> None:
        feed = [(an_event(n, 10000 * n), a_drop()) for n in range(1, 6)]
        fired = evaluate(feed, self.alerts)
        self.assertEqual(1, sum(1 for f in fired if f.sounded))

    def test_the_one_that_sounds_is_the_most_valuable_of_the_burst(self) -> None:
        feed = [(an_event(1, 10000), a_drop()), (an_event(2, 900000), a_drop()),
                (an_event(3, 20000), a_drop())]
        fired = evaluate(feed, self.alerts)
        sounded = [f for f in fired if f.sounded]
        self.assertEqual(1, len(sounded))
        self.assertEqual(900000, sounded[0].worth)

    def test_the_rest_of_the_burst_say_a_louder_one_was_playing(self) -> None:
        feed = [(an_event(1, 900000), a_drop()), (an_event(2, 10000), a_drop())]
        quiet = [f for f in evaluate(feed, self.alerts) if not f.sounded]
        self.assertEqual([LOUDER], [f.silent_because for f in quiet])

    def test_a_drop_a_minute_later_is_its_own_burst(self) -> None:
        later = an_event(worth=900000)
        later = Event(**{**later.__dict__, "id": 9, "dedup_key": "k9",
                         "occurred_at": "2026-09-14T06:05:00+00:00"})
        fired = evaluate([(an_event(1, 900000), a_drop()), (later, a_drop())], self.alerts)
        self.assertEqual(2, sum(1 for f in fired if f.sounded))


class TheBandTests(unittest.TestCase):
    def test_nothing_sounded_is_no_band(self) -> None:
        fired = evaluate([(an_event(worth=10), a_drop())], Alerts([Rule(1, True, 100000)]))
        self.assertIsNone(screen.band(fired))

    def test_the_band_says_which_alert_what_dropped_and_where(self) -> None:
        alerts = Alerts([Rule(2, True, 10000)])
        said = screen.band(evaluate([(an_event(1, 834520, name="Viper's Abomination Dagger"),
                                      a_drop())], alerts))
        self.assertEqual("Alert 2", said["label"])
        self.assertEqual("Viper's Abomination Dagger", said["name"])
        self.assertEqual(834520, said["worth"])
        self.assertEqual("Babyrasta · Bastion of the Penitent", said["who"])
        self.assertEqual("dismiss", said["dismiss"])
        self.assertEqual("", said["more"], "one alert has nothing to fold")

    def test_the_days_other_alerts_fold_behind_it(self) -> None:
        alerts = Alerts([Rule(1, True, 1000)])
        first = an_event(1, 900000)
        second = Event(**{**an_event(2, 800000).__dict__,
                          "occurred_at": "2026-09-14T06:30:00+00:00"})
        said = screen.band(evaluate([(first, a_drop()), (second, a_drop())], alerts))
        self.assertEqual("1 more today", said["more"])
        self.assertEqual(1, len(said["others"]))


class WhatTheSettingsSectionSaysTests(unittest.TestCase):
    def test_it_says_where_the_sound_will_play_until_compass_moves(self) -> None:
        said = screen.build(Alerts())
        self.assertIn("the sound plays here on DEDICATED-PC", said["alerts"]["subline"])
        self.assertIn("Black Box keeps sounding its own alerts where you are",
                      said["alerts"]["subline"])

    def test_it_says_they_are_not_tiers(self) -> None:
        self.assertIn("not tiers", screen.build(Alerts())["alerts"]["subline"])

    def test_a_sound_file_that_has_gone_missing_is_flagged(self) -> None:
        alerts = Alerts([Rule(1, True, 100, "ding.wav")])
        said = screen.build(alerts, sounds={"ding.wav": False})
        self.assertTrue(said["alerts"]["rules"][0]["sound_missing"])

    def test_the_log_is_shown_with_the_reasons(self) -> None:
        said = screen.build(Alerts(), log=[{"at": "2026-09-14T06:00:00+00:00", "name": "A Thing",
                                            "worth": 100, "rule": None,
                                            "silent_because": UNDER}])
        # Since block 19 (section 6) a silent one is folded under the ones that
        # sounded, with its reason, for "show".
        self.assertEqual([], said["silence"]["rows"])
        row = said["silence"]["silent"][0]
        from gw2api.clock import drop_clock

        # His own clock, off the row's UTC stamp (block 15, section 1b).
        # To the second, on his clock (block 16, section 2).
        self.assertEqual(drop_clock("2026-09-14T06:00:00+00:00"), row["at"])
        self.assertEqual(UNDER, row["said"])
        self.assertFalse(row["sounded"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
