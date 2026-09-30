"""The Diminishing returns line's missing date, and the phone's minutes rounded down (block 36, section 4; the check
of cef1e4f, Findings 13 and 13-bis; his 53 and 54).

On a store whose kill counts came only from the saved-logs import the characters table's line read "... or has killed
anything since : how its last run ended ..." - the date was the add-on's first day, and there was none.  It is now the
earliest kill count on record, whichever source gave it (the add-on's first day when it has one, else the first kill
the imported logs hold); with no kill count at all the line has no date to give and says no "since".  And the phone
rounded its minutes to the nearest ("5 minutes ago" at 4 min 30 s) where the windows round down since block 35: the
phone's "minutes ago" and "minutes old" go through the same floor now (``words.whole_minutes``).
"""

from __future__ import annotations

import datetime as dt
import unittest
from types import SimpleNamespace

from compass.karma.study import Study, day_hhmm
from compass.mcp import live, tools
from compass.mcp.door import answered_from
from compass.screens import returns
from compass.words import minutes_ago, whole_minutes

from tests.test_one_kill_is_singular import a_world
from tests.test_the_study_rules import T0

UTC = dt.timezone.utc
IMPORTED = dt.datetime(2026, 9, 23, 22, 4, 37, tzinfo=UTC).timestamp()


def a_study(*, addon_first: float | None, log_kills: dict) -> Study:
    """A study whose kill counts are only these: the add-on's first moment, the imported saved logs' kills."""
    study = Study.__new__(Study)
    study.karma = SimpleNamespace(addon_first=addon_first, log_kills=log_kills)
    return study


class TheLinesDate(unittest.TestCase):
    def test_with_an_add_on_day_the_add_ons_first_day(self) -> None:
        study = a_world(2).study()
        self.assertIsNotNone(study.addon_since)
        self.assertEqual(study.addon_since, study.kill_counts_since)
        said = returns.table(study, T0 + 1700)["subline"]
        self.assertEqual(returns.TABLE_SUBLINE.format(KR="{KR}", since=day_hhmm(study.addon_since)), said)
        self.assertNotIn("since :", said)

    def test_with_imported_logs_only_the_first_kill_they_hold(self) -> None:
        study = a_study(addon_first=None, log_kills={"Don Rámón": [(IMPORTED + 3600, 1, "x")],
                                                     "El Chavo Del Ochö": [(IMPORTED, 2, "y")]})
        self.assertEqual(dt.datetime.fromtimestamp(IMPORTED).replace(second=0).timestamp(), study.kill_counts_since)
        table = returns.table(SimpleNamespace(table_rows=lambda now: [], kill_counts_since=study.kill_counts_since),
                              IMPORTED + 7200)
        self.assertEqual("Every character that has had {KR}drop, or has killed anything since "
                         f"{day_hhmm(study.kill_counts_since)}: how its last run ended and what it has done since.",
                         table["subline"])
        self.assertNotIn("since :", table["subline"])

    def test_the_add_on_day_wins_over_the_logs(self) -> None:
        addon = dt.datetime(2026, 9, 27, 17, 41, 12, tzinfo=UTC).timestamp()
        study = a_study(addon_first=addon, log_kills={"Don Rámón": [(IMPORTED, 1, "x")]})
        self.assertEqual(study.addon_since, study.kill_counts_since)

    def test_with_neither_no_since_and_never_an_empty_date(self) -> None:
        study = a_study(addon_first=None, log_kills={})
        self.assertIsNone(study.kill_counts_since)
        table = returns.table(SimpleNamespace(table_rows=lambda now: [], kill_counts_since=None), IMPORTED)
        self.assertEqual("Every character that has had {KR}drop: how its last run ended and what it has done since.",
                         table["subline"])
        self.assertEqual(returns.TABLE_SUBLINE_NO_KILLS, table["subline"])


class ThePhonesMinutes(unittest.TestCase):
    def test_minutes_ago_at_4_min_30_s(self) -> None:
        self.assertEqual("4 minutes ago", tools._seconds_words(270))
        self.assertEqual("4 min ago", minutes_ago(4.5), "the window's words at the same moment")
        self.assertEqual("4 minutes ago", tools._seconds_words(299.9))
        self.assertEqual("5 minutes ago", tools._seconds_words(300))
        self.assertEqual("1 minute ago", tools._seconds_words(60))

    def test_minutes_old_at_4_min_30_s(self) -> None:
        self.assertEqual("4 minutes old", live.age_words(4.5))
        self.assertEqual("4 minutes old", live.age_words(4.99))
        self.assertEqual("5 minutes old", live.age_words(5.0))
        self.assertEqual("a minute old", live.age_words(1.99))
        self.assertEqual("2 minutes old", live.age_words(2.0))

    def test_the_doors_record_words_too(self) -> None:
        said = answered_from({"read": {"from": [{"from": "record", "age_minutes": 4.5}]}})
        self.assertEqual("Compass's record, 4 minutes old", said)

    def test_one_floor(self) -> None:
        self.assertEqual([0, 4, 4, 5, 89], [whole_minutes(m) for m in (-1, 4.0, 4.99, 5.0, 89.99)])


if __name__ == "__main__":
    unittest.main()
