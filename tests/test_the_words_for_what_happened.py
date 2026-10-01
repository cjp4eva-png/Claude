"""Salvaged, crafted, forged, made from; a salvage result is a drop; nothing out of a box
is forged (block 20, section 2; list items 113 and 115).

His decision of 24 September: "there is a chance of getting a very rare item when you
salvage ... 400 and something gold, which I got" - a salvage result is a drop, judged
by the alerts like any; a forge or a craft is not.  The block-19 rule called every
one-out-of-two-or-more-in message "forged"; the two recipe lists Compass holds say
which it was, and where neither does it says only "made from".
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass.alerts import Alerts, Rule
from compass.drops import (KIND_CRAFTED, KIND_DROP, KIND_FOLDED, KIND_FORGED, KIND_MADE, KIND_USED, Makers,
                           classify_all)
from compass.graph.model import Item
from compass.screens import drops as screen

from tests.compass_support import make_settings, temp_root
from tests.test_alerts_sound_at_once import a_ledger_read, a_read
from tests.test_drops_what_it_is import an_event

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

AT = "2026-09-17T01:00:23.2700000+00:00"
MARK, KIT, EXCELLENCE, MATRIX = 39273, 73481, 72946, 73248
CHEST, KEY, PRIMER, STATUETTE, CUCKOO, CRAFTING_BAG = 20316, 36708, 67641, 20349, 76797, 46731
SUN, WIND, LEATHER, SCRAP = 76100, 76101, 19729, 19697
REAGENT, ECTO, INGOT, MITHRILLIUM = 46744, 19721, 19684, 46741
CRYSTAL, MYSTIC_COIN, OBSIDIAN, SCALE = 20799, 19976, 19925, 24289
TYPES = {MARK: "Trinket", KIT: "Tool", EXCELLENCE: "Consumable", MATRIX: "CraftingMaterial",
         CHEST: "Container", KEY: "Gizmo", PRIMER: "Consumable", STATUETTE: "Trophy", CUCKOO: "MiniPet",
         CRAFTING_BAG: "Container", SUN: "Armor", WIND: "Armor", LEATHER: "CraftingMaterial",
         SCRAP: "CraftingMaterial", REAGENT: "CraftingMaterial", ECTO: "CraftingMaterial",
         INGOT: "CraftingMaterial", MITHRILLIUM: "CraftingMaterial", CRYSTAL: "CraftingMaterial",
         MYSTIC_COIN: "CraftingMaterial", OBSIDIAN: "CraftingMaterial", SCALE: "CraftingMaterial"}
MAKERS = Makers(crafting={MITHRILLIUM: [("recipe 9163 (Artificer, Huntsman)", 1, {REAGENT: 1, ECTO: 1, INGOT: 3})]},
                forge={frozenset({CRYSTAL, MYSTIC_COIN, OBSIDIAN, ECTO}): [
                    ("10 Mystic Clovers or other materials (random) (forge recipe 1967502)",
                     {CRYSTAL: 10, MYSTIC_COIN: 10, OBSIDIAN: 10, ECTO: 10})]})


def a_row(item: int, quantity: int, name: str, *, kind: str = "item", at: str = AT):  # noqa: ANN201
    return an_event(id=0, dedup_key=f"drflive:aa:{at}:{'c' if kind == 'currency' else 'i'}:{item}", occurred_at=at,
                    character="Supply Side Jesus", entity_kind=kind, entity_id=item, quantity=quantity, name=name,
                    unit_price_copper=100, tradable=True)


def judged(rows: list, makers: Makers | None = MAKERS) -> dict:
    return {(e.entity_id, e.quantity): v for e, v in classify_all(rows, item_types=TYPES, recipes=makers)}


def the_excellence(at: str = AT) -> list:
    """16 September 21:00:23 his time, one message."""
    return [a_row(MARK, -1, "Mark of the Tethyos Houses", at=at), a_row(KIT, -1, "Ascended Salvage Kit", at=at),
            a_row(EXCELLENCE, 1, "Salvaged Excellence", at=at), a_row(MATRIX, 2, "Stabilizing Matrix", at=at)]


class OpenedTests(unittest.TestCase):
    def test_a_black_lion_chest_whose_things_carry_no_box_name(self) -> None:
        # 16 September 18:52:03 his time: the chest and its key left, four things arrived.
        rows = [a_row(KEY, -1, "Black Lion Chest Key"), a_row(CHEST, -1, "Black Lion Chest"),
                a_row(PRIMER, 1, "Utility Primer"), a_row(STATUETTE, 1, "Black Lion Statuette"),
                a_row(CUCKOO, 1, "Mini Blue Cuckoo Hatchling"), a_row(CRAFTING_BAG, 2, "Large Crafting Bag")]
        said = judged(rows)
        for thing in ((PRIMER, 1), (STATUETTE, 1), (CUCKOO, 1), (CRAFTING_BAG, 2)):
            self.assertEqual((KIND_DROP, "opened: Black Lion Chest"), (said[thing].kind, said[thing].says))
        # The chest's own row with the chest's own verb (block 39, section 2): it is opened.
        self.assertEqual("opened: it gave Utility Primer, Black Lion Statuette and 2 more", said[(CHEST, -1)].says)

    def test_one_thing_out_of_a_box_while_something_else_left_is_never_forged(self) -> None:
        # Item 115: a box gave one thing in the second something else left.
        rows = [a_row(CHEST, -1, "Black Lion Chest"), a_row(SCRAP, -1, "Bronze Ingot"),
                a_row(LEATHER, 1, "Thin Leather Section")]
        said = judged(rows, None)
        self.assertEqual((KIND_DROP, "opened: Black Lion Chest"), (said[(LEATHER, 1)].kind, said[(LEATHER, 1)].says))


class SalvagedTests(unittest.TestCase):
    def test_a_salvage_kit_used_up_the_result_is_a_drop(self) -> None:
        said = judged(the_excellence())
        for thing in ((EXCELLENCE, 1), (MATRIX, 2)):
            self.assertEqual((KIND_DROP, "salvaged from Mark of the Tethyos Houses"),
                             (said[thing].kind, said[thing].says))
        self.assertEqual((KIND_USED, "salvaged: it gave Salvaged Excellence, 2 Stabilizing Matrix"),
                         (said[(MARK, -1)].kind, said[(MARK, -1)].says))
        self.assertEqual("used: it salvaged Mark of the Tethyos Houses", said[(KIT, -1)].says)

    def test_a_salvage_o_matic_s_fee_folds_under_the_salvage(self) -> None:
        # 11 August 23:57: two Zephyrite gloves, 120 copper (60 a piece), materials.
        at = "2026-08-12T03:57:01.8510000+00:00"
        rows = [a_row(SUN, -1, "Sun-Touched Zephyrite Gloves", at=at),
                a_row(WIND, -1, "Wind-Touched Zephyrite Gloves", at=at),
                a_row(1, -120, "Coin", kind="currency", at=at), a_row(LEATHER, 3, "Thick Leather Section", at=at)]
        said = judged(rows)
        self.assertEqual((KIND_DROP, "salvaged from Sun-Touched Zephyrite Gloves, Wind-Touched Zephyrite Gloves"),
                         (said[(LEATHER, 3)].kind, said[(LEATHER, 3)].says))
        self.assertEqual((KIND_FOLDED, "salvage fee"), (said[(1, -120)].kind, said[(1, -120)].says))
        self.assertEqual("salvaged: it gave 3 Thick Leather Section", said[(SUN, -1)].says)

    def test_coin_that_is_no_fee_a_piece_makes_no_salvage(self) -> None:
        at = "2026-08-12T03:57:01.8510000+00:00"
        rows = [a_row(SUN, -1, "Sun-Touched Zephyrite Gloves", at=at),
                a_row(WIND, -1, "Wind-Touched Zephyrite Gloves", at=at),
                a_row(1, -121, "Coin", kind="currency", at=at), a_row(LEATHER, 3, "Thick Leather Section", at=at)]
        said = judged(rows, None)
        self.assertEqual(KIND_MADE, said[(LEATHER, 3)].kind)
        self.assertNotEqual(KIND_FOLDED, said[(1, -121)].kind)


class CraftedForgedMadeTests(unittest.TestCase):
    def test_crafted_by_its_recipe_twice(self) -> None:
        rows = [a_row(REAGENT, -2, "Thermocatalytic Reagent"), a_row(ECTO, -2, "Glob of Ectoplasm"),
                a_row(INGOT, -6, "Mithril Ingot"), a_row(MITHRILLIUM, 2, "Lump of Mithrillium")]
        said = judged(rows)
        self.assertEqual((KIND_CRAFTED, "crafted from Thermocatalytic Reagent, Glob of Ectoplasm, Mithril Ingot",
                          "not a drop · crafted"),
                         (said[(MITHRILLIUM, 2)].kind, said[(MITHRILLIUM, 2)].says, said[(MITHRILLIUM, 2)].waiting))
        self.assertEqual("used: it went into Lump of Mithrillium", said[(INGOT, -6)].says)

    def test_forged_whatever_came_out(self) -> None:
        # 17 September 22:34:24: the forge's own outcome, 37 Armored Scale.
        rows = [a_row(CRYSTAL, -10, "Mystic Crystal"), a_row(MYSTIC_COIN, -10, "Mystic Coin"),
                a_row(OBSIDIAN, -10, "Obsidian Shard"), a_row(ECTO, -10, "Glob of Ectoplasm"),
                a_row(SCALE, 37, "Armored Scale")]
        said = judged(rows)
        self.assertEqual((KIND_FORGED, "forged from Mystic Crystal, Mystic Coin, Obsidian Shard, Glob of Ectoplasm"),
                         (said[(SCALE, 37)].kind, said[(SCALE, 37)].says))
        self.assertEqual("used: it went into the Mystic Forge", said[(ECTO, -10)].says)

    def test_made_from_when_neither_list_holds_it(self) -> None:
        rows = [a_row(REAGENT, -1, "Thermocatalytic Reagent"), a_row(ECTO, -5, "Glob of Ectoplasm"),
                a_row(MITHRILLIUM, 1, "Lump of Mithrillium")]
        said = judged(rows)
        self.assertEqual((KIND_MADE, "made from Thermocatalytic Reagent, Glob of Ectoplasm", "not a drop · made"),
                         (said[(MITHRILLIUM, 1)].kind, said[(MITHRILLIUM, 1)].says, said[(MITHRILLIUM, 1)].waiting))
        self.assertEqual("used: it went into Lump of Mithrillium", said[(REAGENT, -1)].says)

    def test_the_count_line_a_salvage_counts_a_craft_does_not(self) -> None:
        later = "2026-09-17T02:00:00+00:00"
        craft = [a_row(REAGENT, -1, "Thermocatalytic Reagent", at=later), a_row(ECTO, -1, "Glob of Ectoplasm", at=later),
                 a_row(INGOT, -3, "Mithril Ingot", at=later), a_row(MITHRILLIUM, 1, "Lump of Mithrillium", at=later)]
        verdicts = classify_all([*the_excellence(), *craft], item_types=TYPES, recipes=MAKERS)
        built = screen.build([("2026-09-16", verdicts)], since="2026-09-16", until="2026-09-16")
        self.assertEqual(2, built["days"][0]["drops"], "the Salvaged Excellence and the Stabilizing Matrix")


class TheSalvagedExcellenceSoundsTests(unittest.TestCase):
    def test_alert_1_at_once(self) -> None:
        from compass.server import AppState

        app = AppState(make_settings(temp_root()))
        items = {i: Item(id=i, name=n, type=t, rarity="Exotic", level=80, vendor_value=0, flags=frozenset(),
                         icon=f"https://render/{i}.png")
                 for i, n, t in ((MARK, "Mark of the Tethyos Houses", "Trinket"), (KIT, "Ascended Salvage Kit", "Tool"),
                                 (EXCELLENCE, "Salvaged Excellence", "Consumable"),
                                 (MATRIX, "Stabilizing Matrix", "CraftingMaterial"))}
        prices = {EXCELLENCE: SimpleNamespace(buy_price=3729999, sell_price=4239999),
                  MATRIX: SimpleNamespace(buy_price=2610, sell_price=2800)}
        app.graph = SimpleNamespace(reference=SimpleNamespace(items=items, currencies={1: "Coin"}, currency_icons={},
                                                              recipes_by_output={}),
                                    market=SimpleNamespace(prices=prices), tradable=lambda item: (True, "tradable"))
        a_read(app, {MATRIX: 40})                      # he held Stabilizing Matrix already
        a_ledger_read(app, seconds_from_now=-60)
        Alerts([Rule(1, True, 10000, sound="levelup.wav")],
               path=Alerts.file(app.settings.storage.state_directory)).save()
        sounds = Alerts.sounds_dir(app.settings.storage.state_directory)
        sounds.mkdir(parents=True, exist_ok=True)
        (sounds / "levelup.wav").write_bytes(b"RIFF")
        now = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        line = {"kind": "drop", "key": "drflive:replay:1", "at": now, "character": "Supply Side Jesus",
                "items": [[MARK, -1], [KIT, -1], [EXCELLENCE, 1], [MATRIX, 2]], "currencies": [], "container": None,
                "machine": "CHINO-DESKTOP", "seen_by": ["CHINO-DESKTOP"]}
        fired = {one.item_id: one for one in app.heard_at_once(line)}
        self.assertEqual((1, "levelup.wav"), (fired[EXCELLENCE].rule, fired[EXCELLENCE].sound))
        self.assertIsNone(fired[MATRIX].rule, "a drop, silent: he held it before, the read confirms it later")
        # Its rows are the kept day's, judged the moment it landed (block 29, section 2).
        says = {e.entity_id: v.says for e, v in app.today_kept()["verdicts"]}
        self.assertEqual("salvaged from Mark of the Tethyos Houses", says[EXCELLENCE])


class TheTwoWordsOfBlock21Tests(unittest.TestCase):
    """Block 21, section 2: "bought" in the sentence of a pickup told before its fills
    are on record, and the key that opened a Black Lion Chest."""

    def test_the_key_reads_used_it_opened_the_chest(self) -> None:
        # 16 September 18:52:03 his time: it read "left your bags; the feed does not say where it went".
        rows = [a_row(KEY, -1, "Black Lion Chest Key"), a_row(CHEST, -1, "Black Lion Chest"),
                a_row(PRIMER, 1, "Utility Primer"), a_row(STATUETTE, 1, "Black Lion Statuette"),
                a_row(CUCKOO, 1, "Mini Blue Cuckoo Hatchling"), a_row(CRAFTING_BAG, 2, "Large Crafting Bag")]
        said = judged(rows)
        self.assertEqual((KIND_USED, "used: it opened Black Lion Chest"), (said[(KEY, -1)].kind, said[(KEY, -1)].says))
        self.assertEqual("opened: it gave Utility Primer, Black Lion Statuette and 2 more", said[(CHEST, -1)].says)

    def test_other_things_that_left_beside_a_box_opened_nothing(self) -> None:
        # 11 August 16:54:13 his time: -248 Quartz Crystal and -2 Zephyrite Supply Box, +1
        # Thin Leather Section and 5,000 coin.  The quartz opened nothing: no key's words.
        quartz = 43773
        rows = [a_row(LEATHER, 1, "Thin Leather Section"), a_row(quartz, -248, "Quartz Crystal"),
                a_row(CHEST, -2, "Zephyrite Supply Box"), a_row(1, 5000, "Coin", kind="currency")]
        said = judged(rows)
        self.assertEqual((KIND_DROP, "opened: Zephyrite Supply Box"), (said[(LEATHER, 1)].kind, said[(LEATHER, 1)].says))
        self.assertEqual("sold to a vendor for 5,000 copper", said[(quartz, -248)].says)

    def test_a_salvage_kit_keeps_its_words(self) -> None:
        said = judged(the_excellence())
        self.assertEqual("used: it salvaged Mark of the Tethyos Houses", said[(KIT, -1)].says)

    def test_a_thing_that_left_alone_keeps_the_fallback(self) -> None:
        said = judged([a_row(KEY, -1, "Black Lion Chest Key")])
        self.assertEqual("left your bags; the feed does not say where it went", said[(KEY, -1)].says)

    def test_bought_before_the_fills_are_on_record(self) -> None:
        from compass.drops import KIND_PURCHASE, TradingPost

        coin = an_event(id=0, dedup_key="drflive:ab:1:c:1", occurred_at="2026-09-24T18:32:53+00:00",
                        entity_kind="currency", entity_id=1, quantity=-19285, name="Coin")
        shell = an_event(id=0, dedup_key="drflive:ab:2:i:15394", occurred_at="2026-09-24T18:32:55+00:00",
                         entity_id=15394, quantity=7, name="Valkyrie Krait Shell", unit_price_copper=2440, tradable=True)
        post = TradingPost(asked_at=_dt.datetime.fromisoformat("2026-09-24T18:28:06+00:00"),
                           prices={15394: SimpleNamespace(sell_price=2755, buy_price=2440)})
        verdict = dict((e.dedup_key, v) for e, v in classify_all([coin, shell], trading_post=post))[shell.dedup_key]
        self.assertEqual((KIND_PURCHASE, "bought 7 on the trading post · 27s 55c each · 1g 92s 85c paid"),
                         (verdict.kind, verdict.says))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
