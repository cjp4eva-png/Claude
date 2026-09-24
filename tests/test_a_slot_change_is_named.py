"""A slot change is named, both ways (block 19, section 2; list item 106, his
"agreed" of 24 September 14:3x).

On 24 September at 14:26:22 his Queen Bee Infusion came +1 and at 14:26:53 went -1:
he took it out of his boots and put it back.  The +1 waited "seen in game, not yet
confirmed" and would have ended "not in the API's reads"; the -1 read "left your
bags; the feed does not say where it went".  The account's own gear reads say
which piece it sat in, and now both rows say so.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.alerts import Alerts, Rule, evaluate
from compass.drops import (KIND_TAKEN_OUT, NOT_IN_THE_READS, NOT_YET, Holdings, classify, classify_all,
                           piece_words)
from compass.screens import drops as screen

from tests.compass_support import temp_root
from tests.test_drops_what_it_is import an_event
from tests.test_the_drops_tab_joins_new_and_old import a_snapshot

DAY = "2026-09-24"
QUEEN, RING = 81818, 80002


def at(hh: int, mm: int, ss: int = 0) -> str:
    return f"{DAY}T{hh:02d}:{mm:02d}:{ss:02d}+00:00"


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "archive"

    def bags(self, when: str, held: dict[int, int]) -> None:
        a_snapshot(self.root / "market" / "holdings" / DAY, when,
                   [{"item_id": i, "count": c, "location": "bank"} for i, c in held.items()], "holdings")

    def gear(self, when: str, socketed: dict[int, str] | None = None, worn: dict[int, str] | None = None) -> None:
        rows = [{"kind": "socketed", "item_id": i, "count": 1, "character": "Supply Side Jesùs", "slot": slot,
                 "location": "Equipped", "what": "infusion", "in_item": 47934} for i, slot in (socketed or {}).items()]
        rows += [{"kind": "equipped", "item_id": i, "count": 1, "character": "Supply Side Jesùs", "slot": slot,
                  "location": "Equipped"} for i, slot in (worn or {}).items()]
        a_snapshot(self.root / "market" / "account" / DAY, when, rows, "account")

    def holdings(self) -> Holdings:
        return Holdings.over(self.root, [DAY])

    def row(self, n: int, item: int, quantity: int, when: str, name: str = "Queen Bee Infusion"):  # noqa: ANN201
        return an_event(id=n, dedup_key=f"drflive:ecf8:{n}:i:{item}", occurred_at=when,
                        character="Supply Side Jesùs", entity_id=item, quantity=quantity, name=name,
                        unit_price_copper=15000101, tradable=True)


class OutAndBackInTests(Base):
    """His real case: out of the boots at 18:26:22Z and back in at 18:26:53Z,
    both between the gear reads of 18:23:05 and 18:33:05."""

    def setUp(self) -> None:
        super().setUp()
        for when in (at(18, 23, 5), at(18, 33, 5)):
            self.bags(when, {19721: 250})
            self.gear(when, socketed={QUEEN: "Boots"})
        self.out = self.row(1, QUEEN, 1, at(18, 26, 22))
        self.back = self.row(2, QUEEN, -1, at(18, 26, 53))

    def test_both_rows_name_the_boots(self) -> None:
        judged = dict((e.id, v) for e, v in classify_all([self.out, self.back], holdings=self.holdings()))
        self.assertEqual((KIND_TAKEN_OUT, "taken out of your boots", "not a drop · taken out of your boots"),
                         (judged[1].kind, judged[1].says, judged[1].waiting))
        self.assertEqual("put into your boots", judged[2].says)
        self.assertFalse(judged[1].is_drop, "never counted as a drop")
        self.assertFalse(judged[1].sounds, "never sounds")

    def test_as_compass_s_own_record_gives_them_every_id_is_0(self) -> None:
        import dataclasses

        out, back = dataclasses.replace(self.out, id=0), dataclasses.replace(self.back, id=0)
        judged = [v for _, v in classify_all([out, back], holdings=self.holdings())]
        self.assertEqual(["taken out of your boots", "put into your boots"], [v.says for v in judged])

    def test_the_row_has_no_worth_and_says_it_is_not_a_drop(self) -> None:
        verdict = classify(self.out, siblings=[self.out, self.back], holdings=self.holdings())
        row = screen.row_of(self.out, verdict)
        self.assertEqual((None, "not a drop", "not a drop · taken out of your boots", "taken out of your boots"),
                         (row["worth"], row["worth_text"], row["not_a_drop"], row["from"]))

    def test_no_alert_for_either(self) -> None:
        fired = evaluate(classify_all([self.out, self.back], holdings=self.holdings()),
                         Alerts([Rule(1, on=True, threshold=0, sound="x.wav")]), have_sound=lambda rule: True)
        self.assertEqual([None, None], [one.rule for one in fired])
        self.assertEqual("not a drop: taken out of your boots", fired[0].silent_because)

    def test_until_the_gear_read_after_it_the_row_waits_as_today(self) -> None:
        root = temp_root() / "archive"
        self.root = root
        self.bags(at(18, 23, 5), {19721: 250})
        self.gear(at(18, 23, 5), socketed={QUEEN: "Boots"})
        verdict = classify(self.out, siblings=[self.out, self.back], holdings=self.holdings())
        self.assertEqual(NOT_YET, verdict.waiting)
        self.assertEqual("left your bags; the feed does not say where it went",
                         classify(self.back, siblings=[self.out, self.back], holdings=self.holdings()).says)


class ARingOffAndBackOnTests(Base):
    def test_a_worn_ring_taken_off_then_put_back_on(self) -> None:
        self.bags(at(10, 0), {})
        self.gear(at(10, 0), worn={RING: "Ring1"})
        off = self.row(1, RING, 1, at(10, 3), name="Mistborn Band")
        self.bags(at(10, 10), {RING: 1})
        self.gear(at(10, 10))
        on = self.row(2, RING, -1, at(10, 14), name="Mistborn Band")
        self.bags(at(10, 20), {})
        self.gear(at(10, 20), worn={RING: "Ring2"})
        judged = dict((e.id, v) for e, v in classify_all([off, on], holdings=self.holdings()))
        self.assertEqual("not a drop · taken out of your gear", judged[1].waiting,
                         "a ring worn in its own slot sits in no piece: the read names none")
        self.assertEqual("put into your gear", judged[2].says)

    def test_the_words_for_the_pieces(self) -> None:
        self.assertEqual(["boots", "ring", "aquatic helm", "weapon", "accessory", "gear"],
                         [piece_words(s) for s in ("Boots", "Ring1", "HelmAquatic", "WeaponA1", "Accessory2", "")])


class NothingElseChangesTests(Base):
    def test_a_thing_nobody_wore_is_confirmed_as_before_with_no_gear_read(self) -> None:
        self.bags(at(10, 0), {})
        new = self.row(1, QUEEN, 1, at(10, 5))
        verdict = classify(new, holdings=self.holdings())
        self.assertTrue(verdict.confirmed)
        self.assertTrue(verdict.is_drop)

    def test_the_reads_never_coming_ends_as_today(self) -> None:
        self.bags(at(10, 0), {})
        self.gear(at(10, 0), socketed={QUEEN: "Boots"})
        for minute in (10, 20):
            self.bags(at(10, minute), {})
        drop = self.row(1, QUEEN, 1, at(10, 5))
        self.assertEqual(NOT_IN_THE_READS.format(when=drop.local_time()),
                         classify(drop, holdings=self.holdings()).waiting,
                         "no gear read after it: nothing names a piece, and it ends as it does today")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
