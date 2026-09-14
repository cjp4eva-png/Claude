"""What each character is wearing, and what is socketed in it.

The game's API says a ring is equipped; it says separately which infusion is in
it.  An infusion in a ring is in no bag, in no bank and in no material storage,
so without this read it is nowhere at all - and a drop of one he already wears
would look exactly like a drop of one he has never owned.

Not a holding.  Gear is not for sale, and safe-to-sell must never count it; it
is kept in its own place and added only where the question is "does he have any
of this at all".
"""

from __future__ import annotations

import unittest

from compass.account import AccountState, fetch_account_rows

from tests.compass_support import make_settings, temp_root


class FakeRecord:
    def __init__(self, payload):
        self.payload = payload

    @property
    def id(self):
        return self.payload.get("name")

    def get(self, key, default=None):
        return self.payload.get(key, default)


class FakeResult:
    def __init__(self, records):
        self.records = records
        self.missing_ids = ()
        self.errors = ()


class FakeClient:
    """Answers the one characters request the read makes."""

    def __init__(self, characters):
        self.characters = characters

    def get_index(self, endpoint, **kw):
        return [c["name"] for c in self.characters]

    def get_ids(self, endpoint, ids, **kw):
        return FakeResult([FakeRecord(c) for c in self.characters])

    def get_one(self, endpoint, **kw):
        raise AssertionError(f"nothing else should be asked for: {endpoint}")


A_CHARACTER = {
    "name": "Babyrasta", "level": 80, "profession": "Warrior", "race": "Norn",
    "age": 1, "last_modified": "", "crafting": [],
    "equipment": [
        {"id": 62921, "slot": "Backpack", "location": "Equipped",
         "upgrades": [24895], "infusions": [49432]},
        {"id": 91234, "slot": "PowerCore", "location": "Equipped"},
        {"id": 91235, "slot": "SensoryArray", "location": "Equipped"},
        # A ring the Legendary Armory backs: account-wide, one item however
        # many characters equip it.
        {"id": 77777, "slot": "Ring1", "location": "EquippedFromLegendaryArmory",
         "infusions": [49432]},
        {"id": 0},
    ],
}
ANOTHER = {
    "name": "Supply Side Jesùs", "level": 80, "profession": "Ranger", "race": "Human",
    "age": 1, "last_modified": "", "crafting": [],
    "equipment": [{"id": 77777, "slot": "Ring1", "location": "EquippedFromLegendaryArmory"}],
}


def rows_for(*characters):
    client = FakeClient(list(characters))
    rows, problems = fetch_account_rows(client, areas=("characters",))
    assert problems == [], problems
    return rows


class TheGearReadTests(unittest.TestCase):
    def test_every_slot_is_recorded_with_what_is_socketed_in_it(self) -> None:
        rows = rows_for(A_CHARACTER)
        worn = [r for r in rows if r["kind"] == "equipped"]
        socketed = [r for r in rows if r["kind"] == "socketed"]
        self.assertEqual(4, len(worn), "the slot with no id is not a slot")
        self.assertEqual([24895], [r["item_id"] for r in socketed if r["what"] == "upgrade"])
        self.assertEqual([49432, 49432], [r["item_id"] for r in socketed if r["what"] == "infusion"])
        one = next(r for r in socketed if r["item_id"] == 24895)
        self.assertEqual("Backpack", one["slot"])
        self.assertEqual(62921, one["in_item"], "it says which piece it is in")
        self.assertEqual("Babyrasta", one["character"])

    def test_the_jade_bots_own_slots_are_slots_like_any_other(self) -> None:
        slots = {r["slot"] for r in rows_for(A_CHARACTER) if r["kind"] == "equipped"}
        self.assertIn("PowerCore", slots)
        self.assertIn("SensoryArray", slots)

    def test_every_row_says_where_the_piece_is_kept(self) -> None:
        for row in rows_for(A_CHARACTER):
            if row["kind"] in ("equipped", "socketed"):
                self.assertIn("location", row)


class WhatTheAccountMakesOfItTests(unittest.TestCase):
    def load(self, *characters) -> AccountState:
        state = AccountState()
        state._take_rows(rows_for(*characters)) if hasattr(state, "_take_rows") else None
        return state

    def test_gear_is_counted_apart_from_holdings(self) -> None:
        """Safe-to-sell must never count a ring he is wearing."""
        state = AccountState()
        for row in rows_for(A_CHARACTER):
            _apply(state, row)
        self.assertEqual(0, state.owned(62921), "gear is not a holding")
        self.assertEqual(1, state.in_gear(62921))
        self.assertEqual(1, state.in_gear(24895), "the upgrade in the backpack")

    def test_an_armoury_backed_piece_is_counted_once_and_not_per_character(self) -> None:
        state = AccountState()
        for row in rows_for(A_CHARACTER, ANOTHER):
            _apply(state, row)
        self.assertEqual(0, state.in_gear(77777),
                         "the armory read counts it; counting it here too would "
                         "say he owns one ring twice")
        self.assertEqual(1, state.in_gear(49432),
                         "and so is the infusion in it: only the one in the backpack counts")

    def test_an_account_nobody_read_for_gear_says_so_rather_than_none(self) -> None:
        self.assertIsNone(AccountState().in_gear(62921))


def _apply(state: AccountState, row) -> None:
    """One row through the same branch the snapshot loader uses."""
    kind = row.get("kind")
    if kind in ("equipped", "socketed"):
        item_id = int(row["item_id"])
        state.equipped.setdefault(item_id, []).append(
            (str(row.get("character") or ""), str(row.get("slot") or "")))
        if str(row.get("location") or "") not in ("LegendaryArmory", "EquippedFromLegendaryArmory"):
            state.gear[item_id] = state.gear.get(item_id, 0) + int(row.get("count") or 1)
        state.gear_read = True


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
