"""The alert judges what ONE item is worth, never a stack, for every item (block
24, section 2; list item 130, his choice of 25 September 15:3x: "it should work
for any item that runs into this same issue").

On CHINO-DESKTOP alert 3 (1g) sounded at 14:24:13 on 25 September for one message
of the game holding six Globs of Ectoplasm at 17s 06c each - 1g 02s 36c together,
two pieces salvaged in one breath.  One Glob never reaches 1g.  Every comparison
of a drop against a threshold, or of one drop against another in a burst, now
uses the unit of the one pricing (droprecord.drop_price); what is written down
keeps how many came and what the row is worth.  Each case runs through both
judges: the day's (``evaluate``) and the one at the moment a drop is heard - a
window hearing each row as a message of the game, judged as it lands in today's
kept day (``AppState.heard_at_once``; block 31, section 6b: the copy of the burst
rule the window no longer ran, ``alerts.at_once``, is gone, and this is the path
that runs).
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass.alerts import LOUDER, UNDER, Alerts, Rule, evaluate, one_item
from compass.blackbox import Event
from compass.graph.model import Item
from tests.test_drop_alerts import a_drop

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

ECTO, DUST, RIPPER = 19721, 24277, 36779
NAMES = {ECTO: "Glob of Ectoplasm", DUST: "Pile of Crystalline Dust", RIPPER: "Apothecary's Krait Ripper"}


def his_rules() -> Alerts:
    """His five as they stood on 25 September: alert 3 on at 1g, alert 1 at 3g,
    alert 2 at 10g, 4 and 5 off."""
    return Alerts([Rule(1, True, 30000, sound="levelup.wav"), Rule(2, True, 100000, sound="rune.wav"),
                   Rule(3, True, 10000, sound="jewel.wav"), Rule(4), Rule(5)])


def a_row(item: int, name: str, quantity: int, unit: int, *, at: str = "2026-09-25T18:24:13.4878129+00:00",
          key: str = "") -> Event:
    return Event(id=0, dedup_key=key or f"drflive:30d1b0ece7b941ac910358a611d75774:888:i:{item}:{quantity}",
                 occurred_at=at, character="Supply Side Jesùs", entity_kind="item", entity_id=item,
                 quantity=quantity, name=name, rarity="Exotic", map_name="Mistlock Sanctuary", tradable=True,
                 unit_price_copper=unit, price_basis="what buyers pay")


def heard(rows: list[Event]) -> dict:
    """The same rows heard by a window, one message each, a second apart and in the order
    given, each priced at its unit; what today's kept day decided for each row at the end."""
    from compass.server import AppState
    from tests.compass_support import make_settings, temp_root
    from tests.test_alerts_sound_at_once import a_ledger_read, a_line, a_read
    from tests.test_the_drop_record import message

    # One item has one price at a time on the live path: a row of the same item at another
    # unit (the one glob at 1g beside six at 17s) is heard as an item of its own.
    live: list[int] = []
    units: dict[int, int] = {}
    for n, row in enumerate(rows):
        cid = row.entity_id if units.get(row.entity_id, row.unit_price_copper) == row.unit_price_copper \
            else row.entity_id * 100 + n
        units[cid] = row.unit_price_copper
        live.append(cid)
    items = {cid: Item(id=cid, name=NAMES.get(cid, NAMES.get(cid // 100, "")), type="CraftingMaterial",
                       rarity="Exotic", level=0, vendor_value=0, flags=frozenset(), icon="") for cid in units}
    app = AppState(make_settings(temp_root()))
    app.graph = SimpleNamespace(
        reference=SimpleNamespace(items=items, currencies={1: "Coin"}, currency_icons={}),
        market=SimpleNamespace(prices={cid: SimpleNamespace(buy_price=unit) for cid, unit in units.items()}),
        tradable=lambda item: (True, "tradable"))
    a_read(app, {})                                          # he held none of them
    a_ledger_read(app)
    Alerts(his_rules().rules, path=Alerts.file(app.settings.storage.state_directory)).save()
    sounds = Alerts.sounds_dir(app.settings.storage.state_directory)
    sounds.mkdir(parents=True, exist_ok=True)
    for name in ("levelup.wav", "rune.wav", "jewel.wav"):
        (sounds / name).write_bytes(b"RIFF")
    start = _dt.datetime.now(tz=_dt.timezone.utc) - _dt.timedelta(seconds=30)
    for n, row in enumerate(rows):
        at = start + _dt.timedelta(seconds=n)
        stamp = at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond:06d}0Z"
        app.heard_at_once(a_line(message(stamp, {live[n]: row.quantity}), ordinal=n + 1))
    back = {cid: rows[n].entity_id for n, cid in enumerate(live)}
    return {(back.get(f.item_id, f.item_id), f.quantity): f for f in app.judge_today()}


def both(rows: list[Event]) -> dict[str, list]:
    """What each judge does with the same rows, in the order they are given."""
    pairs = [(row, a_drop()) for row in rows]
    by_key = lambda fired: {(f.item_id, f.quantity): f for f in fired}  # noqa: E731
    day = by_key(evaluate(pairs, his_rules(), have_sound=lambda rule: True))
    now = heard(rows)
    return {"evaluate": [day[(r.entity_id, r.quantity)] for r in rows],
            "heard at once": [now[(r.entity_id, r.quantity)] for r in rows]}


class OneItemNeverAStackTests(unittest.TestCase):

    def test_six_globs_at_17s_06c_are_silent_under_every_threshold(self) -> None:
        six = a_row(ECTO, "Glob of Ectoplasm", 6, 1706)
        self.assertEqual(10236, six.worth, "1g 02s 36c together")
        for judge, fired in both([six]).items():
            with self.subTest(judge=judge):
                self.assertEqual((None, UNDER), (fired[0].rule, fired[0].silent_because))
                self.assertEqual((6, 10236), (fired[0].quantity, fired[0].worth), "the log row still reads +6, 1g 02s 36c")
                self.assertEqual((6, 10236), (fired[0].to_dict()["quantity"], fired[0].to_dict()["worth"]))

    def test_one_glob_at_1g_00s_05c_sounds_alert_3(self) -> None:
        for judge, fired in both([a_row(ECTO, "Glob of Ectoplasm", 1, 10005)]).items():
            with self.subTest(judge=judge):
                self.assertEqual((3, "jewel.wav"), (fired[0].rule, fired[0].sound))

    def test_200_piles_of_crystalline_dust_at_1c_are_silent(self) -> None:
        for judge, fired in both([a_row(DUST, "Pile of Crystalline Dust", 200, 1)]).items():
            with self.subTest(judge=judge):
                self.assertEqual((None, UNDER, 200), (fired[0].rule, fired[0].silent_because, fired[0].worth))

    def test_two_krait_rippers_at_10g_41s_each_sound_alert_2(self) -> None:
        """Each one clears 10g, so the highest threshold cleared is alert 2's - one
        item's worth, the same answer the pair's 20g 82s gave."""
        for judge, fired in both([a_row(RIPPER, "Apothecary's Krait Ripper", 2, 104100)]).items():
            with self.subTest(judge=judge):
                self.assertEqual((2, 208200), (fired[0].rule, fired[0].worth))

    def test_in_a_burst_one_glob_sounds_and_the_six_are_under_never_beside_a_louder_one(self) -> None:
        one = a_row(ECTO, "Glob of Ectoplasm", 1, 10005, at="2026-09-25T18:24:13.1038136+00:00")
        six = a_row(ECTO, "Glob of Ectoplasm", 6, 1706)
        for judge, fired in both([one, six]).items():
            with self.subTest(judge=judge):
                self.assertEqual(3, fired[0].rule)
                self.assertEqual((None, UNDER), (fired[1].rule, fired[1].silent_because))
                self.assertNotEqual(LOUDER, fired[1].silent_because)

    def test_the_louder_of_a_burst_is_the_dearer_item_not_the_bigger_stack(self) -> None:
        """Ten things at 1g 50s each (15g together) beside one at 3g 20s: by one
        item the single one is louder, so it is the one that sounds."""
        ten = a_row(ECTO, "Glob of Ectoplasm", 10, 15000, at="2026-09-25T18:24:13.1038136+00:00")
        one = a_row(RIPPER, "Apothecary's Krait Ripper", 1, 32000)
        for judge, fired in both([ten, one]).items():
            with self.subTest(judge=judge):
                sounded = [f for f in fired if f.sounded]
                self.assertEqual([(RIPPER, 1)], [(f.item_id, f.rule) for f in sounded])

    def test_one_item_is_the_unit(self) -> None:
        self.assertEqual(1706, one_item(a_row(ECTO, "Glob of Ectoplasm", 6, 1706)))
        self.assertIsNone(one_item(Event(id=0, dedup_key="k", occurred_at="2026-09-25T18:24:13+00:00")))


class OneJudgeTests(unittest.TestCase):
    """Both of the window's judges go through the one _judge - the day's (``evaluate``)
    and today's kept day, which judges a drop as it lands; there is no rule for
    Ectoplasm alone."""

    def test_no_item_is_named_in_the_alerts(self) -> None:
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent / "compass"
        said = (root / "alerts.py").read_text(encoding="utf-8")
        self.assertNotIn("19721", said)
        self.assertEqual(1, said.count("_judge(event, verdict, alerts, have_sound=have_sound)"))
        kept = (root / "keptday.py").read_text(encoding="utf-8")
        self.assertEqual(2, kept.count("_judge(entry.event, entry.verdict, "))
        self.assertIn("groups = bursts(ranked)", kept)


if __name__ == "__main__":
    unittest.main()
