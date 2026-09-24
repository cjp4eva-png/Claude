"""The two small ones (block 18, section 7; his decisions of 24 September 06:16):
the characters question that updates itself, and a gear swap that reads "swapped".

His words: "We need to make sure this just updates automatically. I make
characters all the time and I even delete some. So we can't hard code this." and
"It should just say swapped".
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from gw2api.testing import Stub

from compass.account import AccountState
from compass.archive import iter_snapshot
from compass.contracts import golden
from compass.drops import KIND_SWAPPED, SWAPPED, SWAPPED_VERDICT, classify, classify_all
from compass.screens import drops as screen

from tests.test_drops_what_it_is import an_event
from tests.test_market import MarketBase

NAMES = [f"Character {n:02d}" for n in range(1, 28)] + ["None Gro"]


class TheNamesAreKeptTests(MarketBase):
    def setUp(self) -> None:
        super().setUp()
        self.transport.handle("/v2/characters?v=", lambda c: Stub(body=NAMES), instead=True)
        self.transport.handle("/v2/characters?ids=", instead=True, handler=lambda c: Stub(body=[
            {"name": name, "profession": "Warrior", "race": "Norn", "level": 80, "crafting": [], "bags": []}
            for name in NAMES]))

    def read(self) -> AccountState:
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["holdings"])
        self.assertTrue(run.ok, run.error)
        return AccountState.load(self.settings.storage.directory)

    def test_the_characters_area_row_carries_the_names_and_the_count(self) -> None:
        self.read()
        account = sorted((self.root / "archive" / "market" / "account").rglob("*.jsonl.gz"))[-1]
        _, rows, _ = iter_snapshot(account)
        area = next(r for r in rows if r.get("kind") == "area" and r.get("area") == "characters")
        self.assertEqual((NAMES, 28), (area["names"], area["count"]))

    def test_a_scratch_read_with_28_names_and_28_rows_passes(self) -> None:
        account = self.read()
        self.assertEqual((True, "28 of 28 characters read by name"), golden._characters_readable({"account": account}))


class TheQuestionsWordsTests(unittest.TestCase):
    def ask(self, names_read) -> tuple[bool, str]:  # noqa: ANN001
        account = SimpleNamespace(characters=[object()], names_read=names_read)
        return golden._characters_readable({"account": account})

    def test_three_names_and_two_rows_fail_with_the_count(self) -> None:
        said = self.ask({"names": ["Babyrasta", "Don Ramon", "None Gro"], "rows": ["Babyrasta", "Don Ramon"]})
        self.assertEqual((False, "2 of 3 characters read by name"), said)

    def test_a_read_from_before_this_block_fails_until_the_next(self) -> None:
        self.assertEqual((False, "this read carries no names list; the next read will"),
                         self.ask({"names": None, "rows": ["Babyrasta"]}))
        self.assertEqual((False, "this read carries no names list; the next read will"), self.ask(None))

    def test_never_a_written_number(self) -> None:
        import inspect

        self.assertNotIn("27", inspect.getsource(golden._characters_readable))


BOOTS, SNEAK, DUST = 80252, 80557, 24277
TYPES = {BOOTS: "Armor", SNEAK: "Armor", DUST: "CraftingMaterial", 88888: "Armor"}


def a_row(n: int, item: int, quantity: int, *, name: str, source: int | None = None,
          source_name: str = "", at: str = "2026-09-17T14:02:11+00:00", hearing: str = "drflive:aa:7",
          character: str = "Babyrasta"):  # noqa: ANN201
    return an_event(id=n, dedup_key=f"{hearing}:i:{item}", occurred_at=at, character=character,
                    entity_id=item, quantity=quantity, name=name, source_entity_id=source, source_name=source_name)


class SwappedTests(unittest.TestCase):
    def test_one_piece_down_one_piece_up_is_a_swap(self) -> None:
        off = a_row(1, BOOTS, -1, name="Nika's Boots")
        on = a_row(2, SNEAK, 1, name="Sneakthief Boots", source=BOOTS, source_name="Nika's Boots")
        said = classify(on, siblings=[off, on], item_types=TYPES)
        self.assertEqual((KIND_SWAPPED, "swapped"), (said.kind, said.says))
        self.assertEqual(SWAPPED, "swapped")
        self.assertFalse(said.is_drop, "never counts")
        self.assertFalse(said.sounds, "never sounds")
        row = screen.row_of(on, said)
        self.assertEqual(("swapped", "not a drop · swapped"), (row["from"], row["not_a_drop"]))
        self.assertEqual("not a drop · swapped", SWAPPED_VERDICT)

    def test_a_salvage_is_still_a_salvage(self) -> None:
        gone = a_row(1, BOOTS, -1, name="Nika's Boots")
        dust = a_row(2, DUST, 3, name="Pile of Crystalline Dust", source=BOOTS, source_name="Nika's Boots")
        said = classify(dust, siblings=[gone, dust], item_types=TYPES)
        self.assertNotEqual(KIND_SWAPPED, said.kind)
        self.assertEqual("salvaged: Nika's Boots", said.says)

    def test_not_exactly_one_each_way_is_not_a_swap(self) -> None:
        off = a_row(1, BOOTS, -1, name="Nika's Boots")
        on = a_row(2, SNEAK, 1, name="Sneakthief Boots", source=BOOTS, source_name="Nika's Boots")
        more = a_row(3, 88888, 1, name="Another Piece", source=BOOTS, source_name="Nika's Boots")
        self.assertNotEqual(KIND_SWAPPED, classify(on, siblings=[off, on, more], item_types=TYPES).kind)

    def test_another_second_another_hearing_or_another_character_is_not_one_message(self) -> None:
        on = a_row(2, SNEAK, 1, name="Sneakthief Boots", source=BOOTS, source_name="Nika's Boots")
        for off in (a_row(1, BOOTS, -1, name="Nika's Boots", at="2026-09-17T14:02:12+00:00"),
                    a_row(1, BOOTS, -1, name="Nika's Boots", hearing="drflive:aa:8"),
                    a_row(1, BOOTS, -1, name="Nika's Boots", character="Don Ramon")):
            with self.subTest(off=off.dedup_key):
                self.assertNotEqual(KIND_SWAPPED, classify(on, siblings=[off, on], item_types=TYPES).kind)

    def test_the_whole_feed_classifies_it_and_the_row_going_down_is_untouched(self) -> None:
        off = a_row(1, BOOTS, -1, name="Nika's Boots")
        on = a_row(2, SNEAK, 1, name="Sneakthief Boots", source=BOOTS, source_name="Nika's Boots")
        judged = dict((e.id, v) for e, v in classify_all([off, on], item_types=TYPES))
        self.assertEqual(KIND_SWAPPED, judged[2].kind)
        self.assertNotEqual(KIND_SWAPPED, judged[1].kind)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
