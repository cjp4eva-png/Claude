"""The gem store's "yours?" in four honest states (block 16, section 1; list item 103).

The "/Popcorn" Emote Tome's emote is unknown to the game's API, so the row was
blank; Black Box's archive saw the tome arrive on Octavio Mesa at 23:15:29 on 9
September and go five seconds later.  Now a row reads the API's answer, or
what Black Box saw, or the NOT KNOWN box for an unlock nobody can answer, or
"used up, nothing to own" - never a blank.
"""

from __future__ import annotations

import datetime as _dt
import sqlite3
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import blackbox, yours as Y
from compass.gemstore import Thing
from compass.screens import gemstore as S
from tests.compass_support import temp_root
from tests.test_blackbox_reader import SCHEMA

UTC = _dt.timezone.utc
TOME_ID = 109895


def a_thing(name: str, item: dict | None = None, *, contents: dict | None = None, schedule: list | None = None,
            description: str = "") -> Thing:
    entry = {"name": name, "id": int((item or {}).get("id") or 0)}
    if contents:
        entry["contents"] = dict(contents)
    thing = Thing(key=name, name=name, guid=name, entry=entry, item=item, schedule=list(schedule or []))
    if description:
        thing.history = {"description": description}
    return thing


def an_item(item_id: int, kind: str, detail: str = "", description: str = "", **details) -> dict:
    found = {"id": item_id, "type": kind, "description": description, "details": dict(details)}
    if detail:
        found["details"]["type"] = detail
    return found


TOME = a_thing('"/Popcorn" Emote Tome', an_item(TOME_ID, "Consumable", "Generic",
                                                "Consuming this tome will give you access to a new emote!"))
BOOSTER = a_thing("Experience Booster", an_item(19997, "Consumable", "Halloween", "Double-click to gain 50% more."))
KEY = a_thing("Black Lion Chest Key", an_item(19980, "Gizmo", "ContainerKey",
                                              "This key will unlock one Black Lion Chest containing random items."))
SICKLE = a_thing("Jack-in-the-Box Scythe", an_item(48934, "Gathering", "Foraging", "Unlimited use."))
SALVAGER = a_thing("Copper-Fed Salvage-o-Matic", an_item(44602, "Tool", "Salvage", "Double-click to salvage.", charges=1))
TOOL_PACK = a_thing("Gathering Tool 3 Pack", an_item(78000, "Container", "Default", "Three unlimited tools."))
LICENCE = a_thing("Mount Adoption License", an_item(78599, "Consumable", "MountRandomUnlock", "Gain a random skin."))
STORY = a_thing("Path of Fire—Deluxe Upgrade")
DYE_KIT = a_thing("Jade Dye Kit", an_item(80000, "Container", "Default", "Contains one random dye."),
                  schedule=[{"category": "C-DYE"}])
SOURCES = SimpleNamespace(categories={"C-DYE": "Dye"})


class WhatAThingIsTests(unittest.TestCase):
    def test_the_three_tests_and_the_tome(self) -> None:
        self.assertEqual(Y.UNLOCK, Y.what_it_is(TOME, SOURCES)[0])
        self.assertEqual((Y.UNLOCK, "the store's category Dye"), Y.what_it_is(DYE_KIT, SOURCES))
        self.assertEqual(Y.UNLOCK, Y.what_it_is(LICENCE, SOURCES)[0])
        self.assertEqual((Y.UNLOCK, "story and expansions"), Y.what_it_is(STORY, SOURCES))

    def test_used_up_things(self) -> None:
        self.assertEqual(Y.CONSUMED, Y.what_it_is(BOOSTER, SOURCES)[0])
        self.assertEqual((Y.CONSUMED, "a key"), Y.what_it_is(KEY, SOURCES), "a key that unlocks a chest is no unlock")
        self.assertEqual(Y.CONSUMED, Y.what_it_is(TOOL_PACK, SOURCES)[0], "a container is opened and gone")

    def test_durable_things(self) -> None:
        self.assertEqual(Y.DURABLE, Y.what_it_is(SICKLE, SOURCES)[0])
        self.assertEqual(Y.DURABLE, Y.what_it_is(SALVAGER, SOURCES)[0])


def an_archive(root: Path, rows: list[tuple]) -> Path:
    path = root / "archive.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
    for n, (item_id, at, quantity, key, classed) in enumerate(rows, start=1):
        conn.execute("INSERT INTO events VALUES (" + ",".join("?" * 20) + ")",
                     (n, key, 1, "CHINO-DESKTOP", at, "", "Octavio Mesa", 0, "item", item_id, quantity, 1206,
                      "drf-live", None, None, None, None, 0.0, 0.0, 0.0))
        if classed:
            conn.execute("INSERT INTO event_class VALUES (?, ?, 'test', NULL, '')", (key, classed))
    conn.commit()
    conn.close()
    return path


class WhatBlackBoxSawTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = an_archive(temp_root(), [
            (TOME_ID, "2026-09-10T03:15:29.4409832+00:00", 1, "k1", ""),
            (TOME_ID, "2026-09-10T03:15:34.9331298+00:00", -1, "k2", ""),
            (80000, "2026-09-18T20:00:00+00:00", 1, "k3", ""),
            (80001, "2026-09-18T20:00:00+00:00", 1, "k4", ""),
            (80001, "2026-09-18T20:01:00+00:00", -1, "k5", "move"),
        ])
        self.seen = Y.seen_in_archive(blackbox.Archive(self.path), [TOME_ID, 80000, 80001, 5])

    def test_a_gain_then_a_loss_is_used_on_the_day_of_the_loss(self) -> None:
        self.assertEqual(Y.Seen(True, _dt.datetime(2026, 9, 10, 3, 15, 34, 933129, tzinfo=UTC)), self.seen[TOME_ID])

    def test_a_gain_alone_is_waiting_in_his_bags_and_a_move_is_no_use(self) -> None:
        self.assertFalse(self.seen[80000].used)
        self.assertFalse(self.seen[80001].used, "it only changed place")
        self.assertNotIn(5, self.seen)

    def test_both_copies_are_asked_and_joined(self) -> None:
        live = an_archive(temp_root(), [(TOME_ID, "2026-09-10T03:15:29.4409832+00:00", 1, "k1", "")])
        both = blackbox.Both(blackbox.Archive(live), blackbox.Archive(self.path))
        self.assertTrue(Y.seen_in_archive(both, [TOME_ID])[TOME_ID].used)


class TheFourStatesTests(unittest.TestCase):
    def test_the_tome_reads_yours_used_and_says_black_box_saw_it(self) -> None:
        loss = _dt.datetime(2026, 9, 10, 3, 15, 34, tzinfo=UTC)
        day = f"{loss.astimezone().day} {loss.astimezone():%b}"
        said = Y.yours_of(TOME, None, SimpleNamespace(unlocks=None, categories={}), {},
                          {TOME_ID: Y.Seen(True, loss)}, now=loss)
        self.assertEqual(Y.Yours(f"yours, used {day}", True, "blackbox", f"Black Box saw it on {day}"), said)

    def test_an_unused_tome_is_in_his_bags(self) -> None:
        said = Y.yours_of(TOME, None, SimpleNamespace(unlocks=None, categories={}), {},
                          {TOME_ID: Y.Seen(False, _dt.datetime(2026, 9, 10, tzinfo=UTC))})
        self.assertEqual(("in your bags, not used yet", False), (said.words, said.owned))

    def test_an_unlock_nobody_can_answer_is_not_known(self) -> None:
        said = Y.yours_of(TOME, None, SimpleNamespace(unlocks=None, categories={}), {}, {})
        self.assertEqual(Y.Yours("not known: the game's API does not list this unlock", None, "not_known",
                                 "no source"), said)

    def test_a_thing_used_up_says_so(self) -> None:
        said = Y.yours_of(BOOSTER, None, SimpleNamespace(unlocks=None, categories={}), {}, {})
        self.assertEqual(Y.Yours("used up, nothing to own", None, "used_up", "no source"), said)

    def test_a_durable_thing_is_answered_from_what_he_holds(self) -> None:
        holds = SimpleNamespace(holdings_at="2026-09-23T12:00:00Z", owned_anywhere=lambda item_id: 1)
        said = Y.yours_of(SICKLE, holds, SimpleNamespace(unlocks=None, categories={}), {}, {})
        self.assertEqual(Y.Yours("you own it", True, "holdings", "the game's API"), said)
        none = SimpleNamespace(holdings_at="2026-09-23T12:00:00Z", owned_anywhere=lambda item_id: 0)
        self.assertEqual("not unlocked", Y.yours_of(SICKLE, none, SimpleNamespace(unlocks=None, categories={}),
                                                    {}, {}).words)

    def test_a_bundle_of_used_up_things_is_used_up(self) -> None:
        bundle = a_thing("Booster Bundle", None, contents={"Experience Booster": 3})
        said = Y.yours_of(bundle, None, SimpleNamespace(unlocks=None, categories={}),
                          {"Experience Booster": BOOSTER}, {})
        self.assertEqual("used up, nothing to own", said.words)

    def test_the_row_carries_the_state_and_the_source(self) -> None:
        state = SimpleNamespace(until=None, sale_until=None, in_store=True, on_sale=False, regular=None,
                                price_now=100, key="k", name="n", rarity="", icon="", item_id=1, fold="always",
                                kind="store item", chat_link="", apart="", per=1, ends=None, back_from=None,
                                rotation_from=None, rotation_running=False, last_seen=None, no_price="")
        now = _dt.datetime(2026, 9, 23, 12, tzinfo=UTC)
        row = S.row(state, yours=Y.Yours("used up, nothing to own", None, "used_up", "no source"), now=now)
        self.assertEqual(("used up, nothing to own", "used_up", "no source"),
                         (row["yours"], row["yours_state"], row["yours_from"]))
        self.assertNotIn("owned", row, "nothing to own is neither his nor not his")


class TheArchiveIsAskedOncePerBuildTests(unittest.TestCase):
    def test_a_second_build_with_the_same_archive_asks_nothing(self) -> None:
        from compass.server import AppState

        root = temp_root()
        path = an_archive(root, [(TOME_ID, "2026-09-10T03:15:29+00:00", 1, "k1", "")])
        asked = []

        class Counting:
            def item_events(self, ids):
                asked.append(len(list(ids)))
                return blackbox.Archive(path).item_events([TOME_ID])

        app = SimpleNamespace(settings=SimpleNamespace(drops=SimpleNamespace(archive_path=str(path),
                                                                          live_archive_path="")),
                              lock=threading.RLock(), log=SimpleNamespace(warning=lambda *a, **k: None),
                              reader=lambda: SimpleNamespace(archive=Counting()))
        view = {"things": {"t": TOME}, "sources": SimpleNamespace(categories={})}
        first = AppState._black_box_seen(app, view)
        second = AppState._black_box_seen(app, view)
        self.assertEqual(1, len(asked))
        self.assertEqual(first, second)
        self.assertIn(TOME_ID, first[1])


class ThePageTests(unittest.TestCase):
    def test_the_not_known_box_the_muted_words_and_the_hover(self) -> None:
        page = (Path(__file__).resolve().parents[1] / "compass" / "web" / "gemstore.js").read_text(encoding="utf-8")
        self.assertIn('if (r.yours_state === "not_known") yours = \'<span class="gsnotknown">\'', page)
        self.assertIn('else if (r.yours_state === "used_up") yours = \'<span class="muted">\'', page)
        self.assertIn("' title=\"' + esc(r.yours_from) + '\"'", page)
        self.assertIn('r.yours_state !== "used_up"', page, "a thing used up is not 'not unlocked yet'")
        css = (Path(__file__).resolve().parents[1] / "compass" / "web" / "app.css").read_text(encoding="utf-8")
        self.assertIn(".gsnotknown{", css)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
