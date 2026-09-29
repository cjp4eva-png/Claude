"""Block 25, section 1: today is never built before the data it is judged by (list item 139).

The check of block 24 (its Finding 4, the same at 81e0752): a window asked /api/drops in
its first 11 to 12 s - before its item data was in - built today with 14 of 6,408 rows
named (the rest "item 67966"), 96 with a worth and 3,978 drops where the whole data says
3,933 (45 crafted Cured Thick Leather Squares read "dropped"), and KEPT it: it answered
the same 252 s later.  His decision: "Yes" - the build waits for the reference.  Before
it, every ask answers the plans' own waiting words and nothing is kept; the band judges
nothing; a drop heard is written to the record at once and judged when the load lands.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from compass.alerts import Alerts
from compass.blackbox import today
from compass.server import BEING_WORKED_OUT
from tests.compass_support import rows_of
from tests.test_alerts_sound_at_once import DAGGER, a_line, a_window, message, now_stamp

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

ROOT = Path(__file__).resolve().parent.parent


def not_loaded():  # noqa: ANN201
    """A window whose load has not landed yet: everything but the reference."""
    app = a_window()
    graph, app.graph = app.graph, None
    return app, graph


def log_lines(app) -> list[dict]:  # noqa: ANN001
    path = Alerts.log_file(app.settings.storage.state_directory)
    if not path.is_file():
        return []
    return [json.loads(raw) for raw in path.read_text(encoding="utf-8").splitlines() if raw.strip()]


def the_load_lands(app, graph) -> None:  # noqa: ANN001
    """The window's own load, with the test's world as what it reads."""
    with mock.patch("compass.server.build_graph", return_value=graph):
        app.load()


class NothingIsBuiltBeforeTheReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app, self.graph = not_loaded()
        self.addCleanup(self.app._stop.set)

    def test_the_drops_tab_answers_the_waiting_words_and_keeps_nothing(self) -> None:
        said = self.app.drops_screen()
        self.assertTrue(said["working"])
        self.assertEqual(BEING_WORKED_OUT, said["none"])
        self.assertEqual(BEING_WORKED_OUT, said["count"], "never '0 shown today' for a day not read")
        self.assertEqual("", said["empty"], "never 'Nothing recorded' for a day not read")
        self.assertEqual([], rows_of(said))
        self.assertEqual(0, said["today_judged"])
        # ...with the controls as ever, so the tab is whole around the words.
        self.assertEqual(["all", "drops", "sales and purchases", "coins and currencies"],
                         [f["key"] for f in said["filters"]])
        self.assertEqual(today(), said["today"])
        self.assertIsNone(self.app._today, "nothing kept")

    def test_a_past_day_is_neither_read_nor_kept(self) -> None:
        said = self.app._day_verdicts("2026-09-17")
        self.assertTrue(said.get("waiting"))
        self.assertEqual({}, getattr(self.app, "_drops_days", {}))
        ticked = self.app.drops_screen(since="2026-09-17", until="2026-09-17", dates_set=True)
        self.assertTrue(ticked["working"])
        self.assertEqual(("2026-09-17", "2026-09-17"), (ticked["since"], ticked["until"]))

    def test_the_poll_and_where_you_got_it_wait_too(self) -> None:
        since = self.app.drops_since(day=today(), after="")
        self.assertEqual(([], True, BEING_WORKED_OUT), (since["rows"], since["working"], since["none"]))
        where = self.app.where_you_got_it(DAGGER)
        self.assertEqual((True, BEING_WORKED_OUT, []), (where["working"], where["none"], where["rows"]))

    def test_the_band_judges_nothing_and_writes_nothing(self) -> None:
        self.assertEqual([], self.app.judge_today())
        self.assertIsNone(self.app.band())
        self.assertEqual([], log_lines(self.app))
        self.assertIsNone(getattr(self.app, "_judged", None), "no judgement kept for the day either")

    def test_a_drop_heard_before_the_load_is_judged_when_it_lands(self) -> None:
        fired = self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        self.assertEqual([], fired, "not judged nameless")
        self.assertEqual([], self.app.heard_today(), "not in today's rows nameless either")
        self.assertEqual([], log_lines(self.app))
        self.assertEqual(1, len(self.app._heard_waiting))
        the_load_lands(self.app, self.graph)
        self.assertEqual([], self.app._heard_waiting)
        self.assertEqual([(2, "gong.wav")], [(one.rule, one.sound) for one in self.app._heard_sounded],
                         "judged and sounded the moment the data was in")
        self.assertEqual(["Viper's Abomination Dagger"], [row["name"] for row in rows_of(self.app.drops_screen())])
        self.assertEqual([DAGGER], [row["item_id"] for row in log_lines(self.app)])

    def test_after_the_load_the_first_ask_builds_the_day_whole(self) -> None:
        self.app.graph = self.graph
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1})))
        waiting = dict(self.app.drops_screen())
        self.assertNotIn("working", waiting)
        self.assertEqual(["Viper's Abomination Dagger"], [row["name"] for row in rows_of(waiting)])
        self.assertIsNotNone(self.app._today)
        self.assertTrue(self.app.judge_today(), "the day's first judgement, once the data is in")


class ThePageAsksAgainTests(unittest.TestCase):
    def test_the_drops_page_asks_again_while_the_day_is_being_worked_out(self) -> None:
        source = (ROOT / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        self.assertIn("if (d.working) askAgainSoon();", source)
        # Asked again, never calling off a question already on its way (block 27, section 1).
        self.assertIn("if (state.open && state.data && state.data.working) askAgain();", source)

    def test_coming_back_to_the_tab_asks_again_whatever_the_stamp(self) -> None:
        """Found by the section's served-window truth: the page shows "Loading your data"
        every second while the window loads, so a press on Drops is taken back at once;
        once the load lands the page opens the tab by its address, and the stamp - read
        before the load, unchanged - kept the waiting words on it for good."""
        source = (ROOT / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        opening = source.split("function open()", 1)[1].split("\n  }\n", 1)[0]
        self.assertIn('var drawn = state.data && !state.data.working ? state.stamp : "";', opening)
        self.assertIn('whenMoved("drops", drawn,', opening)
        showing = source.split("function shown(name)", 1)[1].split("\n  }\n", 1)[0]
        self.assertIn("if (state.data && state.data.working) askAgainSoon();", showing)


class OneRuleInOnePlaceTests(unittest.TestCase):
    def test_every_builder_of_a_day_asks_the_one_question(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        for name in ("def today_kept", "def _build_today", "def _day_verdicts", "def drops_screen",
                     "def where_you_got_it", "def heard_at_once"):
            body = source.split(name, 1)[1].split("\n    def ", 1)[0]
            self.assertIn("self.reference_in()", body, name)
        self.assertEqual(1, source.count("def reference_in("))


if __name__ == "__main__":
    unittest.main()
