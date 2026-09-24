"""A box of lasting things is answered through what is in it (block 17, section 1).

On 23 September 261 gem store rows read "used up, nothing to own", and 76 of
them give lasting things - Braham's Heavy Armor Skin (six armour skins), mini
three-packs, backpack sets, the homestead packs - because the rule took the
API's Container type as used up.  Now a box is asked what is in it, of every
place that lists it (the store's own list, the API's item, the wiki's "Contains
item" facts, gw2.app's page), and answered through its parts the way the
catalogue's bundles are; a box nobody lists reads the NOT KNOWN box; a random
dye kit or a random mount licence is used up (his rule of 23 Sep 19:2x); and
one item has one row.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import everywhere as E, yours as Y
from compass.gemstore import Sources, Thing, one_per_thing
from compass.unlocks import UnlockIndex
from tests.compass_support import temp_root

ITEMS = [
    {"id": 43157, "name": "Braham's Heavy Armor Skin", "type": "Container", "details": {"type": "Default"},
     "description": "Contains a single-use armor skin for heavy helm and legs."},
    {"id": 43167, "name": "Braham's Warhelm Skin", "type": "Consumable",
     "details": {"type": "Transmutation", "skins": [1051]}, "description": "Double-click to apply this look."},
    {"id": 43169, "name": "Braham's Legplate Skin", "type": "Consumable",
     "details": {"type": "Transmutation", "skins": [1060]}, "description": "Double-click to apply this look."},
    {"id": 43935, "name": "Deathly Dye Kit", "type": "Container", "details": {"type": "Default"},
     "description": "Double-click to get a dye. Dyes can be unlocked for unlimited use on your account."},
    {"id": 20600, "name": "Acid Dye", "type": "Consumable", "details": {"type": "Dye", "color_id": 1}},
    {"id": 97910, "name": "Outfit Voucher", "type": "Container", "details": {"type": "Default"},
     "description": "Choose one outfit."},
    {"id": 94872, "name": "Dye Kit Sampler", "type": "Container", "details": {"type": "Default"},
     "description": "Double-click to gain one of each of 30 different dye kits."},
    {"id": 20794, "name": "Loot Bag", "type": "Container", "details": {"type": "Default"},
     "description": "This box gives one random item. Double-click to open."},
    {"id": 85279, "name": "Desert Explorer Kit", "type": "Container", "details": {"type": "Default"},
     "description": "Contains a kit."},
    {"id": 84335, "name": "Treasure Hunting Kit", "type": "Gizmo", "details": {"type": "Default"},
     "description": "Dig."},
    {"id": 80967, "name": "Golden Black Lion Chest Key", "type": "Container", "details": {"type": "OpenUI"},
     "description": "Unlocks a Black Lion Chest with a guaranteed uncommon or better item."},
    {"id": 78599, "name": "Mount Adoption License", "type": "Consumable",
     "details": {"type": "MountRandomUnlock"}, "description": "Gain a random mount skin you do not own."},
    {"id": 44884, "name": "Basic Ore Node Pack", "type": "Consumable", "details": {"type": "Generic"},
     "description": "Double-click to create copper, silver, and gold mining nodes in your home instance."},
    {"id": 42968, "name": "Captain's Airship Pass (2 weeks)", "type": "Gizmo", "details": {"type": "Default"},
     "description": "Grants access to the Havoc's Heir. Expires two weeks after first use."},
    {"id": 67393, "name": "Candy Corn Gobbler", "type": "Gizmo", "details": {"type": "Default", "vendor_ids": [2206]},
     "description": "Double-click to trade candy corn for a random Halloween transformation or boost."},
    {"id": 43992, "name": "Black Lion Claim Ticket", "type": "Gizmo", "details": {"type": "Default", "vendor_ids": [963]},
     "description": "Double-click to exchange for items, or take this ticket to a Black Lion Weapons Specialist."},
    {"id": 70000, "name": "Plush Moto Backpack Cover", "type": "Container", "details": {"type": "Default"},
     "description": "Double-click to unpack."},
    {"id": 70001, "name": "Plush Moto Backpack Cover Skin", "type": "Consumable",
     "details": {"type": "Transmutation", "skins": [2000]}},
]


def fact(key: str, prop: str, value: str, **extra) -> dict:
    return {"key": key, "property": prop, "value": value, "group": "acquisition", "extra": extra}


FACTS = [
    fact("Braham's Warhelm Skin", "Contains item", "Braham's Warhelm Skin",
         **{"Contained in": ["Braham's Heavy Armor Skin"], "Has contained item chance": ["Guaranteed"]}),
    fact("Braham's Legplate Skin", "Contains item", "Braham's Legplate Skin",
         **{"Contained in": ["Braham's Heavy Armor Skin"], "Has contained item chance": ["Guaranteed"]}),
    fact("Braham's Warhelm Skin", "Has game id", "43167"),
    fact("Braham's Legplate Skin", "Has game id", "43169"),
    fact("Acid Dye", "Contains item", "Acid Dye",
         **{"Contained in": ["Deathly Dye Kit"], "Has contained item chance": ["Chance"]}),
    fact("Crystal Outfit", "Contains item", "Crystal Outfit",
         **{"Contained in": ["Outfit Voucher"], "Has contained item chance": ["Choice"]}),
    fact("Trade Contract", "Contains item", "Trade Contract",
         **{"Contained in": ["Desert Explorer Kit"], "Has contained item chance": ["Guaranteed"]}),
    fact("Treasure Hunting Kit", "Contains item", "Treasure Hunting Kit",
         **{"Contained in": ["Desert Explorer Kit"], "Has contained item chance": ["Guaranteed"]}),
]


def a_reference() -> Path:
    root = temp_root()
    (root / "api-items").mkdir()
    (root / "api-items" / "items.jsonl").write_text("".join(json.dumps(i) + "\n" for i in ITEMS), encoding="utf-8")
    (root / "wiki-requirements").mkdir()
    (root / "wiki-requirements" / "requirements.jsonl").write_text(
        "".join(json.dumps(f) + "\n" for f in FACTS), encoding="utf-8")
    (root / "api-currencies").mkdir()
    (root / "api-currencies" / "currencies.jsonl").write_text(json.dumps({"id": 1, "name": "Trade Contract"}) + "\n",
                                                               encoding="utf-8")
    return root


class Gw2App:
    """gw2.app's page for the one box only it lists: the Plush Moto Backpack Cover."""

    def page(self, item_id: int) -> dict:
        if item_id != 70000:
            return {}
        return {"data": {"usedIn": [{"containeritem": {
            "container": {"item_id": 70000}, "output_item_id": 70001, "chance_kind": "Guaranteed",
            "output_item": {"name": "Plush Moto Backpack Cover Skin"}}}]}}


def sources_for(root: Path, *, gw2app=None) -> Sources:
    by_id = {int(i["id"]): i for i in ITEMS}
    by_name: dict = {}
    for i in ITEMS:
        by_name.setdefault(i["name"], []).append(i)
    return Sources(reference_dir=root, items_by_id=by_id, items_by_name=by_name, unlocks=UnlockIndex(),
                   gw2app=gw2app)


def a_thing(item_id: int, *, key: str = "", code: int | None = None, flags=()) -> Thing:
    item = next(i for i in ITEMS if i["id"] == item_id)
    entry = {"name": item["name"], "id": code if code is not None else item_id, "flags": list(flags)}
    return Thing(key=key or item["name"], name=item["name"], guid=key or item["name"], entry=entry, item=dict(item))


HIS = SimpleNamespace(skins={1051}, skins_read=True, unlocks={}, holdings_at="2026-09-23T12:00:00Z",
                      owned_anywhere=lambda item_id: 1 if item_id == 67393 else 0)


class WhatIsInABoxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = a_reference()
        self.look = sources_for(self.root, gw2app=Gw2App()).boxes()

    def test_the_wiki_lists_the_parts_and_they_join_by_the_wikis_own_game_id(self) -> None:
        box = self.look.of(43157, ["Braham's Heavy Armor Skin"])
        self.assertEqual("the wiki's facts", box.listed_by)
        self.assertEqual([("Braham's Warhelm Skin", 43167), ("Braham's Legplate Skin", 43169)],
                         [(p.name, p.item_id) for p in box.parts])
        self.assertTrue(box.whole)
        self.assertEqual(("the store's own list", "the game's API", "the wiki's facts"), box.asked)

    def test_the_stores_own_list_is_asked_first(self) -> None:
        box = self.look.of(43157, ["Braham's Heavy Armor Skin"], catalogue=[("Braham's Warhelm Skin", 43167)])
        self.assertEqual(("the store's own list", [43167]), (box.listed_by, [p.item_id for p in box.parts]))

    def test_gw2app_answers_where_nothing_before_it_lists_the_box(self) -> None:
        box = self.look.of(70000, ["Plush Moto Backpack Cover"])
        self.assertEqual(("gw2.app", [70001]), (box.listed_by, [p.item_id for p in box.parts]))

    def test_a_box_nobody_lists_is_not_known_only_after_every_place_was_asked(self) -> None:
        box = self.look.of(94872, ["Dye Kit Sampler"])
        self.assertEqual((), box.parts)
        self.assertEqual(E.BOX_CONTENT_SOURCES, box.asked)
        self.assertEqual("not known: no source lists what is in this box", box.unknown)
        with self.assertRaises(ValueError):
            E.box_contents_unknown(["the store's own list", "the wiki's facts"])

    def test_one_at_random_and_one_of_his_choosing(self) -> None:
        self.assertTrue(self.look.of(43935, ["Deathly Dye Kit"]).random)
        self.assertTrue(self.look.of(97910, ["Outfit Voucher"]).choice)

    def test_a_currency_in_a_box_is_named_as_one(self) -> None:
        parts = self.look.of(85279, ["Desert Explorer Kit"]).parts
        self.assertEqual([("Trade Contract", None, True), ("Treasure Hunting Kit", 84335, False)],
                         [(p.name, p.item_id, p.currency) for p in parts])


class ABoxOnTheGemStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sources = sources_for(a_reference(), gw2app=Gw2App())

    def said(self, item_id: int, **kw) -> Y.Yours:
        return Y.yours_of(a_thing(item_id, **kw), HIS, self.sources, {}, {})

    def test_a_box_of_skins_reads_what_a_bundle_reads_and_names_who_listed_the_parts(self) -> None:
        self.assertEqual(Y.Yours("1 of 2 unlocked", False, "api", "the game's API · what is in it: the wiki's facts"),
                         self.said(43157))

    def test_gw2apps_list_answers_a_box_too(self) -> None:
        self.assertEqual(("not unlocked", "the game's API · what is in it: gw2.app"),
                         (self.said(70000).words, self.said(70000).source))

    def test_a_random_dye_kit_is_used_up_whatever_its_description_says(self) -> None:
        self.assertEqual("used up, nothing to own", self.said(43935).words)
        self.assertEqual(Y.CONSUMED, Y.what_it_is(a_thing(43935), self.sources)[0],
                         "unlock words in a box's description alone no longer make it an unlock")

    def test_a_random_mount_licence_is_used_up(self) -> None:
        self.assertEqual("used up, nothing to own", self.said(78599).words)

    def test_a_voucher_one_of_his_choosing_is_used_up(self) -> None:
        self.assertEqual("used up, nothing to own", self.said(97910).words)

    def test_a_box_nobody_lists_reads_the_not_known_box_with_his_words(self) -> None:
        said = self.said(94872)
        self.assertEqual(("not known: no source lists what is in this box", "not_known"), (said.words, said.state))
        self.assertEqual("no source: asked the store's own list, the game's API, the wiki's facts, gw2.app", said.source)

    def test_a_box_that_says_it_gives_one_at_random_is_used_up_even_unlisted(self) -> None:
        self.assertEqual("used up, nothing to own", self.said(20794).words)
        self.assertEqual("used up, nothing to own", self.said(20794, flags=["random"]).words)

    def test_a_currency_part_is_spent_and_the_rest_is_answered(self) -> None:
        self.assertEqual("used up, nothing to own", self.said(85279).words)

    def test_a_key_the_api_files_as_a_box_is_used_up(self) -> None:
        self.assertEqual("used up, nothing to own", self.said(80967).words)

    def test_home_instance_words_make_an_unlock_and_a_pass_that_expires_does_not(self) -> None:
        self.assertEqual((Y.UNLOCK, "its description"), Y.what_it_is(a_thing(44884), self.sources))
        self.assertEqual("not known: the game's API does not list this unlock", self.said(44884).words)
        self.assertEqual((Y.CONSUMED, "it runs out"), Y.what_it_is(a_thing(42968), self.sources))

    def test_a_gobbler_is_kept_and_a_claim_ticket_is_spent(self) -> None:
        self.assertEqual((Y.DURABLE, "a gizmo that takes things in trade"), Y.what_it_is(a_thing(67393), self.sources))
        self.assertEqual("you own it", self.said(67393).words)
        self.assertEqual(Y.CONSUMED, Y.what_it_is(a_thing(43992), self.sources)[0])

    def test_black_box_is_asked_about_the_unlocks_inside_a_box(self) -> None:
        ids = Y.unlock_ids([a_thing(43157)], self.sources)
        self.assertEqual({43167, 43169}, ids)


class OneRowPerItemTests(unittest.TestCase):
    def test_listings_whose_codes_the_api_does_not_know_fold_into_the_items_row(self) -> None:
        # Week 1 Black Lion Stolen Goods: three listings, codes 100988, 100990 and
        # 101006 that the API does not know, each joined by name to item 101016.
        item = {"id": 101016, "name": "Week 1 Black Lion Stolen Goods", "type": "Consumable"}
        found = [Thing(key=k, name=item["name"], guid=k, entry={"name": item["name"], "id": code, "flags": ["hidden"]},
                       item=dict(item), page="Week 1 Black Lion Stolen Goods ({})".format(k))
                 for k, code in (("a", 100988), ("b", 100990), ("c", 101006))]
        rows = one_per_thing(found)
        self.assertEqual(1, len(rows))
        self.assertEqual(["a", "b", "c"], [one.key for one in rows[0].every])

    def test_two_different_items_of_one_name_stay_two_rows(self) -> None:
        one = Thing(key="x", name="Scythe", guid="x", entry={"name": "Scythe", "id": 44876},
                    item={"id": 44876, "name": "Scythe"}, page="Scythe")
        two = Thing(key="y", name="Scythe", guid="y", entry={"name": "Scythe", "id": 48934},
                    item={"id": 48934, "name": "Scythe"}, page="Scythe")
        self.assertEqual(2, len(one_per_thing([one, two])))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
