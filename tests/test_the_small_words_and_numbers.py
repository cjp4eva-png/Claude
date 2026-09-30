"""The small words and numbers (block 35, section 7; the check of 5583e8a, Findings 9, 10/11 and 13; his 25).

(a) The Diminishing returns tab with no kill count on any record answered 500 ("timestamp out of range for
platform time_t") and drew two empty boxes, from an install to the first kill counted: now one sentence.
(b) The six maps drawn on the wiki's picture without a measured fit said on their card that the picture was the
tile service's: now a line of their own.
(c) "last seen 5 min ago" from 4 min 30 s while the heading turned at 5 min: the minutes round down, everywhere.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.everywhere import NO_KILL_COUNTED_YET, SENTENCES
from compass.screens import returns as screen

from tests.test_the_study_rules import SANDSWEPT, T0, AWorld, a_farming_evening

ROOT = Path(__file__).resolve().parent.parent


class NoKillCountedYet(unittest.TestCase):
    def a_world_with_no_kill_count(self) -> AWorld:
        world = AWorld()
        world.be("Ana", SANDSWEPT, T0, T0 + 600)
        world.drop("Ana", T0 + 60)                     # a Karmic Retribution on record, and no kill anywhere
        world.write()
        for day in world.master.glob("*.jsonl"):
            day.unlink()                               # no add-on day file, no saved-log import
        return world

    def test_one_sentence_no_table_no_empty_box(self) -> None:
        world = self.a_world_with_no_kill_count()
        from compass.karma import sources
        from compass.karma.study import Study

        study = Study(sources.Positions(world.state), sources.Karma(world.master, machine="DEDICATED-PC"),
                      sources.Drops([world.state / "drops" / "drops.jsonl"], None), sources.Reference(world.reference))
        study.refresh()
        self.assertFalse(study.kills_counted())
        said = screen.page(study, T0 + 3600)
        self.assertEqual(NO_KILL_COUNTED_YET, said["empty"])
        self.assertEqual("No kill has been counted yet, so there is no run to show.", said["empty"])
        self.assertIsNone(said["table"])
        self.assertEqual((None, None), (said["by_map"], said["by_creature"]))
        self.assertEqual({"state": "empty", "head": True, "live": False}, said["top"])
        self.assertIn(NO_KILL_COUNTED_YET, SENTENCES)
        # ...and the table's own rows never meet a date out of range, whoever asks them.
        self.assertEqual("", next(r for r in study.table_rows(T0 + 3600))["first_kill_count_on_record"])

    def test_with_a_kill_count_the_tab_is_as_it_was(self) -> None:
        study = a_farming_evening().study()
        self.assertTrue(study.kills_counted())
        said = screen.page(study, T0 + 3600)
        self.assertNotIn("empty", said)
        self.assertTrue(said["table"]["rows"])

    def test_the_page_draws_the_sentence_and_hides_the_table(self) -> None:
        page = (ROOT / "compass" / "web" / "returns.js").read_text(encoding="utf-8")
        at = page.index("function render(d) {")
        part = page[at:page.index("drawTop(d.top);", at)]
        self.assertIn('$("dr-table").hidden = !!d.empty;', part)
        self.assertIn('body.appendChild(el("div", "dr-line notknown", words(d.empty)));', part)
        self.assertIn("return;", part, "no top panel, no table, no folds drawn")


class TheSixMapsCard(unittest.TestCase):
    def test_their_line_says_the_picture_is_the_wikis(self) -> None:
        from compass.screens import map as map_screen

        self.assertEqual("switches by itself when you change map · the picture is the wiki's map, placed as the "
                         "wiki drew it.", map_screen.THIS_MAP_SOURCE_WIKI_UNFITTED)
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        at = server.index("if found.id in without:")
        part = server[at:server.index("return payload", at)]
        self.assertIn('if payload["picture"].get("url"):', part)
        self.assertIn("screen.THIS_MAP_SOURCE_WIKI_UNFITTED", part)
        garden = server[server.index("ground = without.ground(found.id)"):at]
        self.assertIn("screen.THIS_MAP_SOURCE_WIKI}", garden, "the garden keeps its fitted line")


class TheMinutesRoundDown(unittest.TestCase):
    def test_the_card_at_4_59_and_at_5_00(self) -> None:
        from compass.maps.position import ago_words

        self.assertEqual("4 min ago", ago_words(4 * 60 + 59))
        self.assertEqual("5 min ago", ago_words(5 * 60))
        self.assertEqual("4 min ago", ago_words(4 * 60 + 30), "rounded to the nearest it said 5 at 4:30")
        self.assertEqual("1 min ago", ago_words(60))
        self.assertEqual("59 s ago", ago_words(59))

    def test_the_same_rounding_everywhere_the_shape_is_used(self) -> None:
        from compass import cli, health, server
        from compass.screens.ages import age_words
        from compass.words import minutes_ago

        now = _dt.datetime(2026, 9, 30, 12, 0, tzinfo=_dt.timezone.utc)
        stamp = (now - _dt.timedelta(minutes=4, seconds=59)).isoformat()
        for said in (age_words(4.99), cli._age_words(4.99), server._age_text(4.99), health.ago(stamp, now),
                     minutes_ago(4.99)):
            self.assertEqual("4 min ago", said)
        self.assertEqual("5 min ago", minutes_ago(5.0))
        import re

        for path in (ROOT / "compass").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertEqual([], re.findall(r'f"\{minutes:\.0f\} min ago"', text), str(path))


if __name__ == "__main__":
    unittest.main()
