"""(phone 1, section 2) The broad look-ups: anything about his account.

His words, 27 September: "IT ALSO CANNOT BE LIMITED TO JUST THOSE FEW QUESTIONS
YOU HAVE ON THE LIST".  A few broad look-ups, each able to reach a whole part of
the account; every answer starts with one sentence fit to be heard, then the
rows, and says where it came from and how old it is.  These pin the rules on a
small store; the truths on his real data are tools/phone_truths.py six and
coverage, quoted in the report.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.graph.model import Item
from compass.mcp import words
from compass.mcp.live import GameServers, Reading
from compass.mcp.lookups import AREA_WORDS, LookUps, area_of, said_from
from compass.mcp.names import Names, plain_key
from compass.mcp.tools import Questions

from tests.compass_support import temp_root
from tests.test_phone_1_live_layer import NOW, a_store, area, write_record


def item(item_id: int, name: str, kind: str = "Trophy") -> Item:
    return Item(id=item_id, name=name, type=kind, rarity="Exotic", level=0, vendor_value=0, flags=frozenset())


def reference_with(root: Path) -> Path:
    """A reference folder holding the few lists these tests name."""
    ref = root / "reference"
    lists = {
        ("api-mount-types", "mounts-types.jsonl"): [{"id": "raptor", "name": "Raptor"},
                                                    {"id": "skyscale", "name": "Skyscale"},
                                                    {"id": "griffon", "name": "Griffon"}],
        ("api-achievements", "achievements.jsonl"): [{"id": 8936, "name": "On the Sly", "requirement": "Catch up."},
                                                     {"id": 3736, "name": "Open Skies: Sunspear Sanctuary",
                                                      "bits": [{}, {}, {}]}],
        ("api-masteries", "masteries.jsonl"): [{"id": 16, "name": "Griffon Mount", "region": "Desert",
                                                "levels": [{"name": "Soaring Rescue", "point_cost": 3, "exp_cost": 5},
                                                           {"name": "Aerial Prowess", "point_cost": 4, "exp_cost": 6}]}],
        ("api-maps", "maps.jsonl"): [{"id": 1288, "name": "Domain of Kourna"}],
    }
    for (folder, file), rows in lists.items():
        (ref / folder).mkdir(parents=True, exist_ok=True)
        with (ref / folder / file).open("w", encoding="utf-8") as handle:
            handle.write(json.dumps({"_compass": {"endpoint": folder}}) + "\n")
            for row in rows:
                handle.write(json.dumps(row) + "\n")
    return ref


class FakeState:
    """Just enough of the window's data for the look-ups: the items, the currencies, the ledger."""

    def __init__(self) -> None:
        items = {19721: item(19721, "Glob of Ectoplasm"), 24: item(24, "Vial of Weak Blood")}
        reference = SimpleNamespace(items=items, currencies={1: "Coin", 2: "Karma", 34: "Trade Contract"},
                                    recipes_by_ingredient={})
        market = SimpleNamespace(prices={}, prices_at="", book=lambda item_id: None, exchange=None)
        self.graph = SimpleNamespace(reference=reference, market=market, account=None,
                                     tradable=lambda it: (True, ""))
        ledger = SimpleNamespace(transactions=lambda item_id: [], listed=lambda item_id: 0,
                                 in_delivery=lambda item_id: 0, since_text=lambda: "recorded since 2026-09-10",
                                 history={})
        self.ledger = ledger
        self.series = SimpleNamespace(read=lambda item_id: [])
        self.loaded = True

    def snapshot(self):
        return self.graph, self.ledger

    def reservations(self):
        return None

    def everywhere(self, graph):
        return SimpleNamespace(ways=lambda item_id, name: [])


def a_look(root: Path) -> LookUps:
    archive = a_store(root)
    servers = GameServers(key=None, archive_directory=archive, mode="recorded", now=lambda: NOW)
    world = SimpleNamespace(state=FakeState(), his=SimpleNamespace(reference=SimpleNamespace(directory="")),
                            loaded=True, error="", wait_ready=lambda seconds: True,
                            settings=SimpleNamespace(storage=SimpleNamespace(state_directory=str(root / "state"))))
    questions = Questions(world, servers=servers)
    look = LookUps(world, servers, names=Names(reference_with(root)), questions=questions)
    questions._look = look
    return look


class TheAreas(unittest.TestCase):
    def test_what_he_says_names_an_area(self):
        self.assertEqual(area_of("gold"), "wallet")
        self.assertEqual(area_of("Material Storage"), "materials")
        self.assertEqual(area_of("equipment"), "gear")
        self.assertEqual(area_of("Wizard's Vault"), "wizard's vault")
        self.assertEqual(area_of("mount skins"), "mount skins")
        self.assertEqual(area_of("nothing like any area"), "")

    def test_every_area_is_one_the_account_look_up_answers(self):
        look = a_look(temp_root())
        for area_name in AREA_WORDS:
            if area_name in ("gem store",):
                continue                       # the gem store tab is built by the window, not by these stand-ins
            with self.subTest(area=area_name):
                said = look.account(area_name)
                self.assertTrue(said["spoken"], area_name)
                self.assertEqual(words.problems(said["spoken"]), [], said["spoken"])


class WhereItCameFrom(unittest.TestCase):
    def reading(self, source, **more):
        return Reading(address="account/wallet", template="account/wallet", value=[], source=source,
                       at=NOW.isoformat(), age_minutes=more.pop("age", 0.0), **more)

    def test_the_servers_say_so(self):
        self.assertTrue(said_from([self.reading("servers")]).startswith("From the game's servers at "))

    def test_a_record_says_its_age_and_why(self):
        said = said_from([self.reading("record", age=26.0, why_not_live="the game's servers answered 503")])
        self.assertIn("From Compass's record of", said)
        self.assertIn("26 minutes old", said)
        self.assertIn("because the game's servers answered 503", said)

    def test_a_mix_names_the_part_from_the_record(self):
        mixed = said_from([self.reading("servers"),
                           Reading(address="account/bank", template="account/bank", value=[], source="record",
                                   at=NOW.isoformat(), age_minutes=9.0)])
        self.assertIn("except the bank from Compass's record", mixed)


class TheWallet(unittest.TestCase):
    def setUp(self):
        self.look = a_look(temp_root())

    def test_gold_is_said_as_gold_silver_and_copper(self):
        said = self.look.account("wallet")
        self.assertTrue(said["spoken"].startswith("You have 7,859 gold, 32 silver and 89 copper."), said["spoken"])
        self.assertIn("From Compass's record of", said["spoken"])

    def test_a_currency_by_its_name(self):
        said = self.look.account("wallet", filter="karma")
        self.assertTrue(said["spoken"].startswith("You have 388,738 Karma."), said["spoken"])

    def test_a_currency_he_has_none_of_is_said_in_place(self):
        said = self.look.account("wallet", filter="Trade Contract")
        self.assertTrue(said["spoken"].startswith("Your wallet holds no Trade Contract"), said["spoken"])

    def test_a_currency_the_game_does_not_have(self):
        said = self.look.account("wallet", filter="Zhaitan Bucks")
        self.assertIn("no currency called Zhaitan Bucks", said["spoken"])


class OneItemWhole(unittest.TestCase):
    def setUp(self):
        self.look = a_look(temp_root())

    def test_every_place_he_holds_it_and_the_sum(self):
        places, readings = self.look.holdings_now(19721)
        counted = {p["place"]: p["count"] for p in places}
        self.assertEqual(counted["material storage"], 250)
        self.assertEqual(counted["Remamis"], 3)
        self.assertEqual(counted["bank"], 0)
        said = self.look.item("Glob of Ectoplasm")
        self.assertTrue(said["spoken"].startswith("You hold 253 Glob of Ectoplasm."), said["spoken"])
        self.assertEqual(said["held"], 253)

    def test_an_item_asked_by_its_id(self):
        found, problem = self.look.item_named("19721")
        self.assertIsNone(problem)
        self.assertEqual(found.name, "Glob of Ectoplasm")


class TheAverages(unittest.TestCase):
    def test_a_period_compass_has_not_recorded_whole_is_said_as_partial(self):
        from compass.series import Point

        look = a_look(temp_root())
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        points = [Point(now - _dt.timedelta(days=d), 1700 + d, 1800 + d, 1, 1) for d in range(10, -1, -1)]

        def read(item_id, since=None):  # the series' own rule: the value in force when a window opens
            before = [p for p in points if since is not None and p.at < since]
            return ([before[-1]] if before else []) + [p for p in points if since is None or p.at >= since]

        # No history store beside it: the record alone (block 41, section 4 reads the one reading of it).
        look.world.state.series = SimpleNamespace(read=read, root=temp_root() / "series")
        if hasattr(look.world.state, "history_reading"):
            look.world.state.history_reading = lambda: (None, ("daily", "hourly", "minute"), None)
        found = {a["over"]: a for a in look.averages(19721)}
        self.assertTrue(found["a day"]["whole"])
        self.assertTrue(found["a week"]["whole"])
        self.assertFalse(found["a month"]["whole"])
        self.assertIn("since ", found["a month"]["covers"])
        self.assertIn(", 10 days", found["a month"]["covers"])
        self.assertEqual("Compass's record", found["a month"]["source"])
        said = LookUps.average_words(list(found.values()))
        self.assertIn("over the last week", said)
        self.assertNotIn("over the last month", said)          # never a partial month said as a month


class FindAnything(unittest.TestCase):
    def test_names_that_repeat_come_back_one_row_per_id(self):
        look = a_look(temp_root())
        said = look.find("griffon")
        kinds = {(r["kind"], r["id"]) for r in said["rows"]}
        self.assertIn(("mount", "griffon"), kinds)
        self.assertIn(("mastery", 16), kinds)

    def test_nothing_found_is_said(self):
        said = a_look(temp_root()).find("Zzyzx")
        self.assertIn("Nothing in the game's lists is called Zzyzx", said["spoken"])


class WordsFitToHear(unittest.TestCase):
    def test_a_sentence_that_breaks_a_rule_is_left_out_not_the_whole_answer(self):
        said = words.fit(["You hold 3 things", "a, b, c, d and e", "From Compass's record of 19:05"])
        self.assertEqual(said, "You hold 3 things. From Compass's record of 19:05.")

    def test_a_chapter_is_said_as_a_chapter(self):
        self.assertEqual(words.chapter_words("9. The Departing"), "chapter 9, The Departing")
        self.assertEqual(words.sentences(f"He is in {words.chapter_words('9. The Departing')}."),
                         ["He is in chapter 9, The Departing."])

    def test_exact_coin(self):
        self.assertEqual(words.exact_gold(78593289), "7,859 gold, 32 silver and 89 copper")
        self.assertEqual(words.exact_gold(0), "no coin at all")

    def test_a_name_with_an_accent_is_found_without_it(self):
        self.assertEqual(plain_key("Ñengo"), "nengo")
        self.assertEqual(plain_key("Supply Side Jesùs"), "supply side jesus")


class ACharacterBySpokenName(unittest.TestCase):
    def test_accents_and_case_do_not_matter(self):
        root = temp_root()
        look = a_look(root)
        name, choices, _ = look.character_named("nengo")
        self.assertEqual(name, "Ñengo")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
