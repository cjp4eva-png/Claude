"""(Block 11, section 11) Wherever Compass names an item, its picture stands first.

The owner: "they need to have their ICONS WITH RARITY BORDER LIKE IN THE DROP
TAB", and, asked where: "Wherever we name an item".

The Drops tab had the control - the picture in a small square bordered in the
rarity's colour - and no other screen did.  It is one shared piece now, and the
Drops tab uses that one: moved, not copied, so the screens cannot drift apart.

These tests hold the half that lives on this side of the wire: every payload
that names an item carries the picture and the rarity for the control to draw,
a wallet currency carries its own picture and no rarity, and a thing the game
gives no picture for carries none at all.  The other half - that every drawn
name really has one in front of it - is counted in the window itself.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.graph import Graph
from compass.graph.loaders import ReferenceData
from compass.projects import PlanBuilder, Project
from compass.projects.plan import Line
from compass.screens import command as command_screen
from compass.screens.projects import _line_row
from compass.server import _step_node, look_of

from tests.compass_support import temp_root
from tests.test_projects_plan import ITEMS, build_world, write_jsonl

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"

#: The pictures the game gives, in the shape the item data carries them.
PICTURES = {1: "https://render.guildwars2.com/file/CLOVER/1.png",
            2: "https://render.guildwars2.com/file/ORB/2.png",
            3: "https://render.guildwars2.com/file/CRYSTAL/3.png",
            5: "https://render.guildwars2.com/file/AURORA/5.png",
            6: "https://render.guildwars2.com/file/VISION/6.png"}
KARMA, KARMA_PICTURE = 2, "https://render.guildwars2.com/file/KARMA/155026.png"


def a_world_with_pictures(root: Path):
    """The plan test world, with the pictures the game really carries."""
    _, market = build_world(root)
    write_jsonl(root / "reference" / "api-items" / "items.jsonl", "items",
                [dict(item, icon=PICTURES.get(item["id"], "")) for item in ITEMS])
    write_jsonl(root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                [{"id": 1, "name": "Coin", "order": 1},
                 {"id": KARMA, "name": "Karma", "order": 2, "icon": KARMA_PICTURE},
                 {"id": 23, "name": "Spirit Shard", "order": 3}])
    return ReferenceData.load(root / "reference"), market


class OneSharedControlTests(unittest.TestCase):
    """It is one piece of code, and every screen that names an item uses it."""

    def test_the_control_is_its_own_file(self) -> None:
        said = (WEB / "icon.js").read_text(encoding="utf-8")
        self.assertIn("window.compassIcon", said)
        self.assertIn("gicon", said)
        # A thing with no picture draws nothing: never an empty square.
        self.assertIn("if (!look.icon) return null;", said)

    def test_the_drops_tab_uses_the_shared_one_and_nobody_keeps_a_copy(self) -> None:
        self.assertIn("window.compassIcon.make", (WEB / "drops.js").read_text(encoding="utf-8"))
        for name in sorted(p.name for p in WEB.glob("*.js")):
            said = (WEB / name).read_text(encoding="utf-8")
            self.assertNotIn("d-icon", said, f"{name} still carries the Drops tab's own icon")

    def test_every_screen_that_names_an_item_draws_it(self) -> None:
        for name in ("projects.js", "command.js", "app.js", "market.js", "alerts.js", "drops.js"):
            said = (WEB / name).read_text(encoding="utf-8")
            self.assertIn("compassIcon", said, f"{name} names items and draws no icon")

    def test_the_page_loads_it_before_the_screens(self) -> None:
        page = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script type="compass/page" src="/static/icon.js"></script>', page)
        self.assertLess(page.index("/static/icon.js"), page.index("/static/app.js"))


class WhatThePayloadsCarryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = a_world_with_pictures(self.root)
        self.graph = Graph(self.ref, self.market, None)

    def test_an_item_gives_its_picture_and_its_rarity(self) -> None:
        self.assertEqual({"icon": PICTURES[1], "rarity": "Legendary", "currency": False},
                         look_of(self.graph, 1))

    def test_a_wallet_currency_gives_its_picture_and_no_rarity(self) -> None:
        # No rarity means no border: the Drops tab has always drawn currencies
        # that way, and the shared control keeps doing it.
        self.assertEqual({"icon": KARMA_PICTURE, "rarity": "", "currency": True, "currency_id": KARMA},
                         look_of(self.graph, None, "Karma"))

    def test_a_thing_with_no_picture_gives_none(self) -> None:
        self.assertEqual({"icon": "", "rarity": "", "currency": False},
                         look_of(self.graph, None, "Spirit Shard"))
        self.assertEqual({"icon": "", "rarity": "", "currency": False},
                         look_of(self.graph, 99999))

    def test_every_leg_of_a_recipe_carries_its_picture(self) -> None:
        result = self.graph.cost(self.ref.items[5], 1)      # Aurora: clovers, an orb, a gift
        node = _step_node(result.steps[0], self.graph)
        self.assertEqual(PICTURES[5], node["icon"])
        self.assertEqual("Legendary", node["rarity"])
        named = [c for c in node["children"] if c["item_id"]]
        self.assertTrue(named, "a recipe has legs")
        for child in named:
            self.assertEqual(PICTURES.get(child["item_id"], ""), child["icon"], child["name"])

    def test_a_leg_asked_for_without_a_world_carries_nothing(self) -> None:
        # The old shape still works: a caller with no world hands over no
        # pictures rather than failing.
        node = _step_node(self.graph.cost(self.ref.items[5], 1).steps[0])
        self.assertNotIn("icon", node)


class WhatTheRowsCarryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = a_world_with_pictures(self.root)
        self.graph = Graph(self.ref, self.market, None)
        self.plan = PlanBuilder(graph=self.graph).build(Project(name="Aurora", item_id=5))

    def test_every_plan_row_that_names_an_item_knows_its_picture(self) -> None:
        named = [l for l in self.plan.lines if l.item_id]
        self.assertTrue(named)
        for line in named:
            self.assertEqual(PICTURES.get(line.item_id, ""), line.icon, line.step)
            self.assertEqual(self.ref.items[line.item_id].rarity, line.rarity, line.step)

    def test_the_screen_hands_the_picture_to_the_control(self) -> None:
        line = next(l for l in self.plan.lines if l.item_id == 1)
        row = _line_row(line)
        self.assertEqual(PICTURES[1], row["icon"])
        self.assertEqual("Legendary", row["rarity"])
        self.assertEqual(1, row["item_id"])

    def test_a_row_naming_a_wallet_currency_carries_the_wallets_picture(self) -> None:
        plan = type(self.plan)(project=Project(name="x"))
        plan.lines = [Line(state="READY", kind="earn", step="Karma", need=35000, have=0)]
        PlanBuilder(graph=self.graph)._the_pictures(plan)
        self.assertEqual(KARMA_PICTURE, plan.lines[0].icon)
        self.assertEqual("", plan.lines[0].rarity, "a currency has no rarity, so no border")
        # And which currency it is, so the row is countable: it carries no item
        # id, and a count made of item ids alone would skip it.
        self.assertEqual(KARMA, plan.lines[0].currency_id)

    def test_do_next_and_the_strip_of_what_is_shut_carry_it(self) -> None:
        from compass.projects.model import ProjectStore

        store = ProjectStore([Project(name="Aurora", item_id=5)])
        actions = command_screen.actions_for(store, {"Aurora": self.plan})
        one = next(a for a in actions if a.lines and len(a.lines) == 1 and a.lines[0].item_id)
        said = one.to_dict()
        self.assertEqual(PICTURES.get(one.lines[0].item_id, ""), said["icon"], said["what"])
        self.assertEqual(one.lines[0].item_id, said["item_id"])
        for behind in said["behind"]:
            if behind["item_id"]:
                self.assertEqual(PICTURES.get(behind["item_id"], ""), behind["icon"], behind["step"])

    def test_a_folded_trip_names_no_one_thing_so_it_carries_no_picture(self) -> None:
        from compass.projects.model import ProjectStore

        store = ProjectStore([Project(name="Aurora", item_id=5)])
        actions = command_screen.actions_for(store, {"Aurora": self.plan})
        for action in actions:
            if len(action.lines) > 1:
                self.assertEqual("", action.icon, action.what)
                self.assertIsNone(action.item_id)

    def test_the_shut_strip_names_the_step_it_shows(self) -> None:
        from compass.projects.model import ProjectStore

        shut = Line(state="BLOCKED", kind="buy", step="Mystic Clover", need=1, have=0, item_id=1,
                    unblock="not unlocked yet: loot a victory chest")
        shut.icon, shut.rarity = PICTURES[1], "Legendary"
        plan = type(self.plan)(project=Project(name="Aurora", item_id=5))
        plan.lines = [shut]
        store = ProjectStore([Project(name="Aurora", item_id=5)])
        said = command_screen.what_is_shut(store, {"Aurora": plan})
        self.assertEqual(PICTURES[1], said["rows"][0]["icon"])
        self.assertEqual("Legendary", said["rows"][0]["rarity"])
        self.assertEqual(1, said["rows"][0]["item_id"])


class TheWalletsPicturesAreLoadedTests(unittest.TestCase):
    def test_the_currency_list_gives_up_its_pictures(self) -> None:
        root = temp_root()
        ref, _ = a_world_with_pictures(root)
        self.assertEqual(KARMA_PICTURE, ref.currency_icons[KARMA])
        self.assertNotIn(23, ref.currency_icons, "a currency the list gives no picture for has none")

    def test_the_real_list_on_this_pc_carries_them(self) -> None:
        # His own reference data, not a fixture: the wallet's pictures are on
        # disk and Compass reads them.
        path = Path.home() / "GW2Compass" / "reference" / "api-currencies" / "currencies.jsonl"
        if not path.is_file():
            self.skipTest("this PC has no currency list pulled yet")
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()
                if l.strip() and '"id"' in l]
        withpictures = [r for r in rows if r.get("id") is not None and r.get("icon")]
        self.assertTrue(withpictures, "the game gives every currency a picture")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
