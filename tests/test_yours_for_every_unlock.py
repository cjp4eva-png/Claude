""""Yours?" for every kind of unlock (block 13, section 4).

The old box answered for skins only, by looking the ITEM's name up among SKIN
names, and said "cannot tell" on every one of its 79 rows.  One function on the
account's side now answers for skins, outfits, gliders, minis, mail carriers,
finishers, novelties, emotes, jade bot skins and the mount skins that join by
name, and a bundle through what is in it; where nothing can tell, nothing.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import gemstore as G
from compass import unlocks as U
from compass.account import AccountState

from tests.compass_support import temp_root
from tests.gemstore_fixture import FIXED_DAY, a_store


def _list(root: Path, folder: str, filename: str, rows: list[dict]) -> None:
    (root / folder).mkdir(parents=True, exist_ok=True)
    (root / folder / filename).write_text(
        "\n".join([json.dumps({"_compass": {"endpoint": folder}})] + [json.dumps(r) for r in rows]) + "\n",
        encoding="utf-8")


def a_reference() -> Path:
    root = temp_root() / "reference"
    _list(root, "api-outfits", "outfits.jsonl", [{"id": 3, "name": "Witch's Outfit", "unlock_items": [500]}])
    _list(root, "api-gliders", "gliders.jsonl", [{"id": 15, "name": "Abaddon's Glider", "unlock_items": [501]}])
    _list(root, "api-mailcarriers", "mailcarriers.jsonl", [{"id": 16, "name": "Ghostly", "unlock_items": [502]}])
    _list(root, "api-finishers", "finishers.jsonl", [{"id": 10, "name": "Llama", "unlock_items": [503, 513]}])
    _list(root, "api-novelties", "novelties.jsonl", [{"id": 9, "name": "Kite", "unlock_item": [504]}])
    _list(root, "api-emotes", "emotes.jsonl", [{"id": "Bless", "unlock_items": [505]}])
    _list(root, "api-jadebots", "jadebots.jsonl", [{"id": 3, "name": "Cuddly Cat", "unlock_item": 506}])
    _list(root, "api-minis", "minis.jsonl", [{"id": 7, "name": "Mini Angry Chest", "item_id": 507}])
    _list(root, "api-mount-types", "mounts-types.jsonl", [{"id": "raptor", "name": "Raptor"},
                                                         {"id": "griffon", "name": "Griffon"}])
    _list(root, "api-mount-skins", "mounts-skins.jsonl", [
        {"id": 1, "name": "Spooky Griffon", "mount": "griffon"},
        {"id": 2, "name": "Resplendent Avialan", "mount": "raptor"},
        {"id": 3, "name": "Resplendent Avialan", "mount": "griffon"},
        {"id": 4, "name": "Warclaw Exact Skin", "mount": "warclaw"}])
    _list(root, "api-skiffs", "skiffs.jsonl", [{"id": 410, "name": "Fishing Skiff"}])
    return root


def an_account(**lists) -> AccountState:
    account = AccountState()
    rows = [{"kind": kind, "value": value} for kind, value in lists.items()]
    account._account_values(rows)
    return account


class EveryKindTests(unittest.TestCase):
    def setUp(self) -> None:
        self.index = U.UnlockIndex.load(a_reference())

    def answer(self, item: dict, **lists) -> str:
        found = U.owns(item, an_account(**lists), self.index)
        return found.words if found else ""

    def test_a_skin_by_its_own_list_of_skins(self) -> None:
        glasses = {"id": 1, "name": "Wide-Rim Glasses Skin", "details": {"skins": [11, 12, 13, 14]}}
        self.assertEqual("3 of 4 unlocked", self.answer(glasses, skins=[11, 12, 13]))
        self.assertEqual("you own it", self.answer(glasses, skins=[11, 12, 13, 14]))
        self.assertEqual("not unlocked", self.answer(glasses, skins=[99]))

    def test_each_unlock_list_turned_round(self) -> None:
        cases = {
            500: ("outfits", [3]), 501: ("gliders", [15]), 502: ("mailcarriers", [16]),
            503: ("finishers", [{"id": 10, "permanent": True}]), 504: ("novelties", [9]),
            505: ("emotes", ["Bless"]), 506: ("jadebots", [3]), 507: ("minis", [7]),
        }
        for item_id, (kind, owned) in cases.items():
            with self.subTest(kind=kind):
                item = {"id": item_id, "name": f"item {item_id}"}
                self.assertEqual("you own it", self.answer(item, **{kind: owned}))
                self.assertEqual("not unlocked", self.answer(item, **{kind: []}))
                found = U.owns(item, an_account(**{kind: owned}), self.index)
                self.assertEqual(kind, found.kind)
                self.assertIn(f"item {item_id}", found.joined_by)

    def test_a_finisher_with_uses_left_is_not_owned(self) -> None:
        self.assertEqual("not unlocked", self.answer({"id": 513, "name": "Limited-Use Llama Finisher"},
                                                     finishers=[{"id": 10, "permanent": False, "quantity": 5}]))

    def test_mount_skins_by_name_and_never_a_guess(self) -> None:
        spooky = {"id": 600, "name": "Spooky Griffon Skin", "details": {"unlock_type": "Ms"}}
        self.assertEqual("you own it", self.answer(spooky, mount_skins=[1]))
        raptor = {"id": 601, "name": "Resplendent Avialan Raptor Skin", "details": {"unlock_type": "Ms"}}
        found = U.owns(raptor, an_account(mount_skins=[2]), self.index)
        self.assertEqual(((2,), "you own it"), (found.ids, found.words), "the raptor's, not the griffon's")
        exact = {"id": 602, "name": "Warclaw Exact Skin", "details": {"unlock_type": "Ms"}}
        self.assertEqual("not unlocked", self.answer(exact, mount_skins=[]))
        unknown = {"id": 603, "name": "Nobody's Beetle Skin", "details": {"unlock_type": "Ms"}}
        self.assertIsNone(U.owns(unknown, an_account(mount_skins=[1, 2, 3]), self.index))

    def test_a_thing_nothing_can_tell_and_a_list_never_read_are_nothing(self) -> None:
        self.assertIsNone(U.owns({"id": 999, "name": "Black Lion Chest Key", "type": "Gizmo"},
                                 an_account(skins=[1]), self.index))
        self.assertIsNone(U.owns({"id": 500, "name": "Witch's Outfit"}, AccountState(), self.index),
                          "outfits never read: nothing, not 'not unlocked'")

    def test_the_account_keeps_every_unlock_list(self) -> None:
        account = an_account(outfits=[3, 10], emotes=["Bless"], finishers=[{"id": 1, "permanent": True},
                                                                           {"id": 2, "permanent": False}])
        self.assertEqual({3, 10}, account.unlocks["outfits"])
        self.assertEqual({"Bless"}, account.unlocks["emotes"])
        self.assertEqual({1}, account.unlocks["finishers"])
        self.assertNotIn("gliders", account.unlocks, "a list never read is not an empty list")


class TheStoreAsksItTests(unittest.TestCase):
    def test_a_bundle_with_one_part_owned_and_one_not(self) -> None:
        sources = G.load(a_store())
        found = G.things(sources)
        by_guid = {thing.guid: thing for thing in found if thing.guid}
        flower = next(thing for thing in found if thing.name == "Flower Fashion Package")
        parts = [by_guid[g] for g in flower.entry["contents"]]
        skins = [int(s) for s in (parts[0].item or {}).get("details", {}).get("skins", [])]
        self.assertTrue(skins, "the first part is a skin item")
        answer = G.yours_of(flower, an_account(skins=skins), sources, by_guid)
        self.assertEqual("1 of 2 unlocked", answer.words)

    def test_the_store_never_says_cannot_tell(self) -> None:
        self.assertFalse(hasattr(G, "CANNOT_TELL"))
        self.assertFalse(hasattr(G, "skins_by_name"), "the skin-name lookup is gone")
        sources = G.load(a_store())
        found = G.things(sources)
        by_guid = {thing.guid: thing for thing in found if thing.guid}
        account = an_account(skins=[1], outfits=[], gliders=[], minis=[], mailcarriers=[], finishers=[],
                             novelties=[], emotes=[], jadebots=[], mount_skins=[], skiffs=[])
        words = [G.yours_of(thing, account, sources, by_guid) for thing in found]
        said = {answer.words for answer in words if answer is not None}
        self.assertNotIn("cannot tell", said)
        self.assertTrue(said <= {"you own it", "not unlocked"} | {w for w in said if " of " in w})


if __name__ == "__main__":
    unittest.main()
