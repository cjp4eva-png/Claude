"""A thing bought from a vendor for a currency reads "bought", never a drop (block 22,
section 1; list item 120; his decision of 25 September).

The currency's own row has said "bought Bag of Obsidian for 4,998 Karma" since block 19;
the thing's row had no rule and read "dropped" - 129 rows of the combined archive, 128
of them heard live since 8 September, and a priced one could sound.  Both rows now read
one shape: a currency or coin left in the second a thing arrived, and no thing left.

Never a key of the wallet (the game describes eleven currencies as "Used to open" or
"Used to loot" a chest in the world): on 17 September a Bandit Skeleton Key opened a
chest in the Silverwastes in the second its things arrived, and they are its drops.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from types import SimpleNamespace

from compass.alerts import Alerts, Rule
from compass.drops import (KIND_DROP, KIND_FOLDED, KIND_PURCHASE, Makers, classify_all, key_currencies,
                           paid_words, vendor_purchase)
from compass.graph.model import Item
from compass.screens import settings as settings_screen

from tests.compass_support import make_settings, temp_root
from tests.test_alerts_sound_at_once import a_ledger_read, a_read
from tests.test_drops_what_it_is import an_event

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

AT = "2026-09-10T05:02:33.6988413+00:00"
SPOOL, BAG, INFUSION, ENRICHMENT, AXE, LEATHER, AMBRITE, SAND = 19790, 67259, 37138, 39332, 46760, 19729, 66993, 66999
COIN, KARMA, RELIC, LAUREL = 1, 2, 7, 3
TYPES = {SPOOL: "CraftingMaterial", BAG: "Container", INFUSION: "UpgradeComponent", ENRICHMENT: "UpgradeComponent",
         AXE: "Weapon", LEATHER: "CraftingMaterial", AMBRITE: "CraftingMaterial", SAND: "CraftingMaterial"}


def a_row(thing: int, quantity: int, name: str, *, kind: str = "item", at: str = AT, price: int | None = None):  # noqa: ANN201
    return an_event(id=0, dedup_key=f"drflive:aa:{at}:{'c' if kind == 'currency' else 'i'}:{thing}", occurred_at=at,
                    character="El Chavo Del Ochö", entity_kind=kind, entity_id=thing, quantity=quantity, name=name,
                    unit_price_copper=price, tradable=price is not None)


def judged(rows: list) -> dict:
    return {(e.entity_id, e.quantity): v for e, v in classify_all(rows, item_types=TYPES)}


class ABoughtThingReadsBoughtTests(unittest.TestCase):
    def test_an_item_bought_for_karma_reads_bought_and_is_no_drop(self) -> None:
        # 10 September 01:02:33 his time: a Bag of Obsidian for 4,998 karma.
        said = judged([a_row(BAG, 1, "Bag of Obsidian"), a_row(KARMA, -4998, "Karma", kind="currency")])
        verdict = said[(BAG, 1)]
        self.assertEqual((KIND_PURCHASE, "bought for 4,998 Karma"), (verdict.kind, verdict.says))
        self.assertFalse(verdict.is_drop)
        self.assertFalse(verdict.sounds)

    def test_for_coin_the_money_in_coins(self) -> None:
        # 16 September 20:19:11 his time: 1,000 Spools of Gossamer Thread for 64,000 coin.
        said = judged([a_row(SPOOL, 1000, "Spool of Gossamer Thread", price=77),
                       a_row(COIN, -64000, "Coin", kind="currency")])
        self.assertEqual((KIND_PURCHASE, "bought for 6g 40s 00c"), (said[(SPOOL, 1000)].kind, said[(SPOOL, 1000)].says))
        self.assertNotIn("Coin", said[(SPOOL, 1000)].says)

    def test_for_a_currency_of_the_wallet_its_own_name(self) -> None:
        said = judged([a_row(INFUSION, 1, "+5 Simple Infusion"), a_row(RELIC, -25, "Fractal Relic", kind="currency")])
        self.assertEqual("bought for 25 Fractal Relic", said[(INFUSION, 1)].says)

    def test_two_currencies_paid_both_named(self) -> None:
        # 18 September 05:56:56 his time: 50 gold and 300,000 karma for one thing.
        said = judged([a_row(ENRICHMENT, 1, "Karmic Enrichment"), a_row(COIN, -500000, "Coin", kind="currency"),
                       a_row(KARMA, -300000, "Karma", kind="currency")])
        self.assertEqual("bought for 50g 00s 00c and 300,000 Karma", said[(ENRICHMENT, 1)].says)

    def test_a_coin_fee_with_an_item_leaving_stays_a_fee(self) -> None:
        # A copper-fed salvage: the axe left, 3 copper paid, leather arrived.
        said = judged([a_row(AXE, -1, "Axe"), a_row(COIN, -3, "Coin", kind="currency"),
                       a_row(LEATHER, 2, "Thin Leather Section")])
        self.assertEqual(KIND_FOLDED, said[(COIN, -3)].kind)
        self.assertEqual(KIND_DROP, said[(LEATHER, 2)].kind)
        self.assertNotIn("bought", said[(LEATHER, 2)].says)

    def test_a_currency_arriving_beside_an_item_stays_a_drop(self) -> None:
        # A chest giving karma and a thing: only a currency that LEFT buys anything.
        said = judged([a_row(BAG, 1, "Bag of Obsidian"), a_row(KARMA, 1500, "Karma", kind="currency")])
        self.assertEqual((KIND_DROP, "dropped"), (said[(BAG, 1)].kind, said[(BAG, 1)].says))

    def test_the_currency_row_unchanged(self) -> None:
        said = judged([a_row(BAG, 1, "Bag of Obsidian"), a_row(KARMA, -4998, "Karma", kind="currency")])
        self.assertEqual((KIND_PURCHASE, "bought Bag of Obsidian for 4,998 Karma"),
                         (said[(KARMA, -4998)].kind, said[(KARMA, -4998)].says))

    def test_a_chest_opened_with_a_key_of_the_wallet_is_no_purchase(self) -> None:
        # 17 September 00:25:08 his time: a lost bandit chest in the Silverwastes, opened
        # with a Bandit Skeleton Key.  What came out of it is a drop, judged as any.
        at = "2026-09-17T04:25:08.1000000+00:00"
        rows = [a_row(40, -1, "Bandit Skeleton Key", kind="currency", at=at),
                a_row(AMBRITE, 5, "Lump of Raw Ambrite", at=at), a_row(SAND, 3, "Pile of Silky Sand", at=at),
                a_row(45, 1, "Bandit Crest", kind="currency", at=at)]
        said = {(e.entity_id, e.quantity): v
                for e, v in classify_all(rows, item_types=TYPES, recipes=Makers(keys=[40]))}
        self.assertEqual((KIND_DROP, "dropped"), (said[(AMBRITE, 5)].kind, said[(AMBRITE, 5)].says))
        self.assertEqual("spent 1 Bandit Skeleton Key", said[(40, -1)].says)

    def test_the_keys_are_read_off_the_game_s_own_words(self) -> None:
        root = temp_root()
        folder = root / "api-currencies"
        folder.mkdir(parents=True)
        rows = [{"id": 2, "name": "Karma", "description": "Earned through participation in events."},
                {"id": 40, "name": "Bandit Skeleton Key",
                 "description": "Used to open lost bandit chests in the Silverwastes."},
                {"id": 51, "name": "Cache Key", "description": "Used to loot cache chests around Drizzlewood Coast."},
                {"id": 54, "name": "Blue Prophet Crystal",
                 "description": "Crystalline formations of dragon magic.\nUsed to open the weekly strike rewards chest."},
                {"id": 62, "name": "Unusual Coin", "description": "Acquired by opening hidden chests."}]
        (folder / "currencies.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        self.assertEqual({40, 51, 54}, set(key_currencies(root)))

    def test_both_rows_read_one_shape(self) -> None:
        rows = [a_row(BAG, 1, "Bag of Obsidian"), a_row(KARMA, -4998, "Karma", kind="currency")]
        from_the_thing, from_the_currency = vendor_purchase(rows[0], rows), vendor_purchase(rows[1], rows)
        self.assertEqual(from_the_thing, from_the_currency)
        self.assertEqual("4,998 Karma", paid_words(from_the_thing[0]))


class NeverSoundsTests(unittest.TestCase):
    def test_a_priced_purchase_heard_at_once_is_silent_with_its_reason(self) -> None:
        from compass.server import AppState

        app = AppState(make_settings(temp_root()))
        items = {SPOOL: Item(id=SPOOL, name="Spool of Gossamer Thread", type="CraftingMaterial", rarity="Fine",
                             level=0, vendor_value=0, flags=frozenset(), icon="https://render/19790.png")}
        app.graph = SimpleNamespace(reference=SimpleNamespace(items=items, currencies={1: "Coin"}, currency_icons={},
                                                              recipes_by_output={}),
                                    market=SimpleNamespace(prices={SPOOL: SimpleNamespace(buy_price=77, sell_price=90)}),
                                    tradable=lambda item: (True, "tradable"))
        a_read(app, {})                               # he held none: a drop would be confirmed at once
        a_ledger_read(app, seconds_from_now=-60)
        Alerts([Rule(1, True, 100, sound="levelup.wav")], path=Alerts.file(app.settings.storage.state_directory)).save()
        sounds = Alerts.sounds_dir(app.settings.storage.state_directory)
        sounds.mkdir(parents=True, exist_ok=True)
        (sounds / "levelup.wav").write_bytes(b"RIFF")
        now = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        line = {"kind": "drop", "key": "drflive:replay:spool", "at": now, "character": "Octavio Mesa",
                "items": [[SPOOL, 1000]], "currencies": [[COIN, -64000]], "container": None,
                "machine": "CHINO-DESKTOP", "seen_by": ["CHINO-DESKTOP"]}
        fired = {one.item_id: one for one in app.heard_at_once(line)}
        self.assertIsNone(fired[SPOOL].rule)
        self.assertEqual("not a drop: bought for 6g 40s 00c", fired[SPOOL].silent_because)
        # The log keeps it with its reason; the Settings box shows only the alerts
        # that sounded, so it is not there (block 24, section 6).
        log = [{"at": now, "item_id": SPOOL, "quantity": 1000, "name": "Spool of Gossamer Thread",
                "silent_because": fired[SPOOL].silent_because}]
        self.assertEqual([], settings_screen.what_the_alerts_did(log)["rows"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
