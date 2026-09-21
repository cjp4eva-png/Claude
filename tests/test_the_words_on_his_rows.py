"""The words on his real rows (block 12, section 6).

All quoted from his own plans on 20 September: a sentence that ended in a colon
(6a), a row whose numbers did not add up in its own words (6b), raw wiki
sentences and markup on rows (6c), "no time on record" where the schedule has a
time and where there is none (6d), a row his wallet buys in full still carrying
the meta's clock (6e), Coin written as a count (6f), and three small ones (6g).
"""

from __future__ import annotations

import datetime as _dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import schedule
from compass.everywhere import Everywhere, Way
from compass.metatimes import Window
from compass.projects import plan as P
from compass.projects.plan import Comparison, Line, PlanBuilder
from compass.screens.command import NO_TIMER, appointments

NOW = _dt.datetime(2026, 9, 21, 5, 0, tzinfo=_dt.timezone.utc)


def _step(**said) -> SimpleNamespace:
    base = {"kind": "craft", "note": "", "where": None, "crafter": None, "children": ()}
    base.update(said)
    return SimpleNamespace(**base)


class ASentenceNeverEndsInAColonTests(unittest.TestCase):
    """6a: "...; uses up 1 you hold; obtaining the other 1:"."""

    def test_the_rest_made_by_the_rows_below_says_so(self) -> None:
        step = _step(crafter="Babyrasta (Weaponsmith 500)", children=(object(),),
                     note="you have 1 (bank 1); uses up 1 of yours, worth about 66c if vendored; "
                          "obtaining the other 1: ; Babyrasta (Weaponsmith 500) can do it; "
                          "recipe must be learned (it is)")
        said, _ = P._where_and_who(step)
        self.assertEqual("Babyrasta, Weaponsmith 500, any crafting station; you have 1; uses up 1 you hold; "
                         "the other 1 is made here from the rows below", said)

    def test_a_bare_mystic_forge_says_where_the_rest_comes_from(self) -> None:
        self.assertEqual("the other 10 from the Mystic Forge, the recipe above",
                         P._the_rest_in_words("obtaining the other 10: Mystic Forge", _step(kind="forge")))

    def test_whole_words_after_the_colon_are_kept(self) -> None:
        said = "obtaining the other 3: bought up the sell listings, lowest 19s 02c each"
        self.assertEqual(said, P._the_rest_in_words(said, _step(kind="tp_buy")))

    def test_the_engines_own_count_after_the_colon_is_not_a_way(self) -> None:
        self.assertEqual("the other 440 from the same vendor",
                         P._the_rest_in_words("obtaining the other 440: buy 44x from the vendor",
                                              _step(kind="vendor_buy")))

    def test_the_count_is_still_the_rows_own_after_the_columns_pass(self) -> None:
        self.assertEqual("the other 4 is made here from the rows below",
                         P._counts_from_the_columns("the other 1 is made here from the rows below", 6, 2))


def _builder(*, where: str = "", purse_for: dict | None = None) -> PlanBuilder:
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.speaks_for = {}
    builder._bought_now = {}
    builder._currency_ids = {}
    return builder


class TheWalletsSentenceAddsUpTests(unittest.TestCase):
    """6b and 6f."""

    def hydrocatalytic(self) -> tuple[PlanBuilder, Line]:
        builder = _builder()
        line = Line(state="READY", kind="buy", step="Hydrocatalytic Reagent", need=500, have=60, item_id=95813,
                    how="Abram, District Promenade; Ministers; uses up 60 you hold; "
                        "obtaining the other 440: buy 44x from the vendor")
        builder.speaks_for[(95813, "Hydrocatalytic Reagent")] = _step(
            kind="vendor_buy", where="Abram, District Promenade (and 43 other vendors); "
                                     "waypoint Ministers Waypoint [&BP4EAAA=] (per gw2.app)")
        return builder, line

    def test_what_he_holds_buys_and_misses_add_up_to_the_need(self) -> None:
        builder, line = self.hydrocatalytic()
        way = SimpleNamespace(words="Abram, District Promenade, Royal Terrace", place="", waypoint="[&BP4EAAA=]")
        builder._say_the_wallet_buys(line, 313, 50, SimpleNamespace(name="Research Note"), way, 15679)
        self.assertEqual("uses up 60 you hold, buy 313 now from Abram, District Promenade, Royal Terrace, with "
                         "15,650 of your 15,679 Research Note, and the other 127 need 6,321 more Research Note",
                         line.how)
        # 60 held + 313 now + 127 missing = 500; 127 x 50 = 6,350, less the 29 left after buying.
        self.assertEqual(500, 60 + 313 + 127)
        self.assertEqual(6_350 - (15_679 - 15_650), 6_321)
        self.assertEqual(313, builder._bought_now[id(line)])

    def test_the_columns_pass_leaves_the_wallets_own_count_alone(self) -> None:
        said = "buy 313 now, with 15,650 of your 15,679 Research Note, and the other 127 need 6,321 more Research Note"
        self.assertEqual(said, P._counts_from_the_columns(said, 500, 60))

    def test_a_reservation_on_the_line_is_kept(self) -> None:
        builder, line = self.hydrocatalytic()
        line.how += "; reserved: 20 to Conflux"
        way = SimpleNamespace(words="Abram, District Promenade", place="", waypoint="")
        builder._say_the_wallet_buys(line, 313, 50, SimpleNamespace(name="Research Note"), way, 15679)
        self.assertTrue(line.how.endswith("; reserved: 20 to Conflux"), line.how)
        self.assertNotIn("Ministers", line.how)

    def test_coin_is_money_not_a_count(self) -> None:
        builder = _builder()
        line = Line(state="READY", kind="buy", step="Icy Runestone", need=100, have=4, item_id=19676, how="")
        way = SimpleNamespace(words="Rojan the Penitent, Earthshake Basin", place="", waypoint="")
        builder._say_the_wallet_buys(line, 96, 10_000, SimpleNamespace(name="Coin"), way, 87_713_495)
        self.assertEqual("buy all 96 now from Rojan the Penitent, Earthshake Basin, with 96g of your "
                         "8,771g 34s 95c", line.how)
        self.assertEqual("96 now: 96g", line.get)

    def test_money_without_the_noughts_nobody_says(self) -> None:
        self.assertEqual(["96g", "8,771g 34s 95c", "1g 05s", "5s", "50c", "1g 00s 05c"],
                         [P._coin(c) for c in (960_000, 87_713_495, 10_500, 500, 50, 10_005)])


class NoWikiMarkupOnARowTests(unittest.TestCase):
    """6c."""

    def test_brackets_bold_templates_and_tags(self) -> None:
        cases = {
            "Bring your [[Raven Egg]] to [[the Artesian Waters]].": "Bring your Raven Egg to the Artesian Waters.",
            "Lay the [[Phantom Residue|phantom residue]] to rest at [[Grenth's Door|Statue of Grenth]].":
                "Lay the phantom residue to rest at Statue of Grenth.",
            "'''Note:''' a {{item icon|Gift of Battle}} and {{some template|x}}here.":
                "Note: a Gift of Battle and here.",
            "Spend at the Tomb. <c=@Flavor>These markers were used long ago.</c>": "Spend at the Tomb.",
            "one<br>two": "onetwo",
            "plain words stay as they are": "plain words stay as they are",
        }
        for raw, plain in cases.items():
            self.assertEqual(plain, P._no_markup(raw), raw)

    def test_a_locked_collection_says_what_unlocks_it_and_puts_the_wiki_behind_the_i(self) -> None:
        builder = PlanBuilder.__new__(PlanBuilder)
        builder.graph = SimpleNamespace(account=SimpleNamespace(area_observed=lambda area: True, achievements={}))
        builder._everywhere = SimpleNamespace(what_unlocks=lambda name: (
            "Notes. Actually, you need to craft [[Unbound]] and then talk to [[Kelvei]]"))
        builder.acquisition_text = {}
        line = Line(state="READY", kind="collect", step="Ad Infinitum I", need=1, have=0)
        said = builder._not_unlocked({"id": 1, "name": "Ad Infinitum I", "flags": ["RequiresUnlock"]}, line)
        # Block 13, section 1a: WHAT unlocks it on the row, never a blanket.
        self.assertEqual("craft Unbound and then talk to Kelvei", said)
        self.assertEqual("Actually, you need to craft Unbound and then talk to Kelvei", line.explain)

    def test_an_open_collection_says_nothing_and_an_unknown_one_says_so(self) -> None:
        builder = PlanBuilder.__new__(PlanBuilder)
        builder.graph = SimpleNamespace(account=SimpleNamespace(area_observed=lambda area: True,
                                                                achievements={7: {}}))
        builder._everywhere = SimpleNamespace(what_unlocks=lambda name: "")
        builder.acquisition_text = {}
        self.assertEqual("", builder._not_unlocked({"id": 7, "name": "x", "flags": ["RequiresUnlock"]}))
        self.assertEqual(P.NOT_KNOWN_UNLOCK,
                         builder._not_unlocked({"id": 8, "name": "y", "flags": ["RequiresUnlock"]}))


def _schedule_on_disk(root: Path) -> None:
    (root / "estreya").mkdir(parents=True)
    events = [{"name": "Night and the Enemy", "offset": "01:30", "repeat": "02:00", "duration": 25,
               "mapIds": [1052], "location": "Verdant Brink"},
              {"name": "Advancing on the Blighting Towers", "offset": "01:30", "repeat": "02:00", "duration": 35,
               "mapIds": [1041], "location": "Dragon's Stand", "waypoint": "[&BBAIAAA=]"}]
    cycle = [{"name": "Day", "offset": "00:30", "repeat": "02:00", "duration": 70}]
    data = {"eventCategories": [{"name": "Verdant Brink", "events": events[:1]},
                                {"name": "Dragon's Stand", "events": events[1:]},
                                {"name": "Day-Night Cycle", "events": cycle}]}
    (root / "estreya" / "events.json").write_text(json.dumps(data), encoding="utf-8")


class AMetaTheScheduleKnowsGetsItsTimeTests(unittest.TestCase):
    """6d."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        _schedule_on_disk(Path(folder.name))
        self.everywhere = Everywhere(reference_dir=folder.name)
        self.everywhere._gw2app = SimpleNamespace(feed=lambda name: None)
        self.everywhere._map_names = {1052: "Verdant Brink", 1041: "Dragon's Stand"}

    def test_by_its_own_name(self) -> None:
        window = self.everywhere.meta_window("Night and the Enemy", NOW)
        self.assertEqual(_dt.datetime(2026, 9, 21, 5, 30, tzinfo=_dt.timezone.utc), window.starts)

    def test_by_its_map_where_the_wikis_name_differs(self) -> None:
        window = self.everywhere.meta_window("Dragon's Stand (meta event)", NOW, map_name="Dragon's Stand")
        self.assertEqual("Advancing on the Blighting Towers", window.meta)
        self.assertEqual("[&BBAIAAA=]", window.waypoint)

    def test_a_meta_on_no_schedule_has_no_window(self) -> None:
        self.assertIsNone(self.everywhere.meta_window("The Road to Heitor", NOW, map_name="Inner Nayos"))

    def test_the_worlds_day_is_never_an_appointment(self) -> None:
        events = self.everywhere.schedule()
        self.assertIsNone(schedule.named_in("salvage 1 Reclaimed Torch; 1 a day from the chest", events))
        self.assertIsNone(schedule.named_in(
            "salvage; the other way: 1 a day from the Verdant Brink meta chest · Night and the Enemy", events))
        self.assertEqual("Night and the Enemy",
                         schedule.named_in("Earn it; Night and the Enemy, in Verdant Brink", events)[0])

    def test_a_meta_starting_this_minute_says_starting_now(self) -> None:
        window = Window(meta="x", map="y", starts=NOW + _dt.timedelta(seconds=40), minutes=10)
        self.assertEqual("starting now", window.how_long_until(NOW))
        self.assertEqual("in 5 m", Window(meta="x", map="y", starts=NOW + _dt.timedelta(minutes=5),
                                          minutes=10).how_long_until(NOW))


def _plan_with(*lines: Line) -> tuple[SimpleNamespace, dict]:
    project = SimpleNamespace(name="Obsidian Light Pants", priority="Low", done_at="", active=True)
    plan = SimpleNamespace(lines=list(lines), project=project)
    store = SimpleNamespace(active=[project], projects=[project])
    return store, {project.name: plan}


class AppointmentsSayWhatIsTrueTests(unittest.TestCase):
    """6d and 6e, on the Command Center."""

    def test_no_timer_says_players_start_it(self) -> None:
        line = Line(state="WAITING", kind="buy", step="Clot of Congealed Screams", need=5, have=0,
                    meta="The Road to Heitor", meta_no_timer=True)
        store, plans = _plan_with(line)
        needed = appointments(store, plans, SimpleNamespace(pins=[]), {}, NOW)["needed"]
        self.assertEqual([("The Road to Heitor", NO_TIMER)], [(r["what"], r["when"]) for r in needed])

    def test_a_row_his_wallet_buys_in_full_asks_for_no_appointment(self) -> None:
        line = Line(state="READY", kind="buy", step="Case of Captured Lightning", need=5, have=0,
                    meta="Unlocking the Wizard's Tower", meta_at=(NOW + _dt.timedelta(hours=1)).isoformat())
        store, plans = _plan_with(line)
        self.assertEqual([], appointments(store, plans, SimpleNamespace(pins=[]), {}, NOW)["needed"])


class TheMetasClockOnlyWhereTheRowWaitsTests(unittest.TestCase):
    """6e: the clock, START NOW and "why now" only where the row waits for the meta."""

    def build(self, line: Line, bought: int | None = None) -> Line:
        builder = PlanBuilder.__new__(PlanBuilder)
        builder.now = NOW
        builder._bought_now = {} if bought is None else {id(line): bought}
        builder.graph = SimpleNamespace(account=SimpleNamespace(mapchests=[]))
        facts = SimpleNamespace(meta="The Defense of Amnytas", map="Amnytas", on_a_timer=True,
                                starts="", advance="")
        window = Window(meta="Defense of Amnytas", map="Amnytas", starts=NOW + _dt.timedelta(minutes=20),
                        minutes=25, waypoint="[&BDQOAAA=]")
        chest = Way(kind=P.OPEN, words="open it", source="test", place="Amnytas: Hero's Choice Chest")
        builder._everywhere = SimpleNamespace(
            ways=lambda item_id, name: [chest], chest_named=lambda chest: "amnytas_heros_choice_chest",
            meta_of=lambda slug: facts, meta_window=lambda meta, now, map_name="": window,
            currency_named=lambda name: {})
        plan = SimpleNamespace(lines=[line])
        builder._the_chest_and_its_meta(plan)
        return line

    def test_a_row_bought_in_full_keeps_no_clock(self) -> None:
        line = self.build(Line(state="READY", kind="buy", step="Case of Captured Lightning", need=5, have=0,
                               item_id=1, time="instant", how="buy all 5 now from Astral Ward Protector"))
        self.assertEqual("", line.start_now_at)
        self.assertIn("the other way: 1 a day from the Amnytas meta chest", line.how)

    def test_a_row_that_waits_for_the_chest_keeps_it_and_its_days(self) -> None:
        line = self.build(Line(state="WAITING", kind="buy", step="Pouch of Stardust", need=5, have=0,
                               item_id=2, time="instant", how="buy 1 now from Astral Ward Mage"), bought=1)
        self.assertEqual(f"{(NOW + _dt.timedelta(minutes=20)).astimezone():%H:%M}", line.start_now_at)
        self.assertEqual("4 d", line.time)


class ThreeSmallOnesTests(unittest.TestCase):
    """6g."""

    def test_making_it_costs_no_more_gold_in_words(self) -> None:
        said = Comparison(making_gold=0, making_unpriced=3, only_making=True).text()
        self.assertEqual("Making it costs no more gold: what is left is paid in currencies and play.  "
                         "It cannot be bought outright.", said)
        self.assertNotIn("0c", said)

    def test_a_priced_making_still_reads_as_before(self) -> None:
        self.assertEqual("Making it: about 38g 67s 39c.  It cannot be bought outright.",
                         Comparison(making_gold=386_739, making_unpriced=1, only_making=True).text())


if __name__ == "__main__":
    unittest.main()
