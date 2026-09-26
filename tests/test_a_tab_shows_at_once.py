"""A tab shows at once as he left it (block 15, section 4a; list item 94).

His words of 21 September: "why does every tab in compass refresh on me
switching to them?  its freaking annoying".  One light read, /api/stamps, says
per tab whether the data it rests on moved since the tab was drawn; the tab is
drawn again only then, keeping his place.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.server import AppState
from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"


def an_app(root: Path, **over) -> SimpleNamespace:
    """What ``stamps`` reads: settings, the graph's stamps, the fold, the position."""
    import threading

    state = root / "state"
    for folder in ("projects", "command-center", "market", "trails", "alerts", "ledger", "maps"):
        (state / folder).mkdir(parents=True, exist_ok=True)
    said = dict(
        settings=SimpleNamespace(storage=SimpleNamespace(state_directory=str(state)),
                                 drops=SimpleNamespace(archive_path=str(root / "archive.db")),
                                 viewer=None),
        graph=SimpleNamespace(market=SimpleNamespace(prices_at="2026-09-23T13:04:58+00:00",
                                                     listings_at="2026-09-23T12:30:51+00:00",
                                                     transactions_at="2026-09-23T13:00:00+00:00"),
                              account=SimpleNamespace(holdings_at="2026-09-23T13:02:00+00:00",
                                                      account_at="2026-09-23T13:02:00+00:00")),
        moves=SimpleNamespace(folded=lambda: {"newest": "2026-09-23T12:30:51+00:00"}),
        position=lambda: SimpleNamespace(map_id=1206),
        lock=threading.RLock(), log=SimpleNamespace(debug=lambda *a, **k: None),
        _plans_built=3, _checked_version=0, _chosen=None,
        quiet_line=lambda looked=True: {"since": "15:47", "looked": looked},
        stamps=AppState.stamps, stamped=AppState.stamped)
    said.update(over)
    app = SimpleNamespace(**said)
    app.stamps = lambda **kw: AppState.stamps(app, **kw)
    app.map_stamp = lambda position=None, now=None: AppState.map_stamp(app, position, now)
    app.stamped = lambda name, payload: AppState.stamped(app, name, payload)
    return app


class TheStampsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.app = an_app(self.root)

    def test_every_tab_has_a_stamp_and_the_read_is_quick(self) -> None:
        said = self.app.stamps()
        self.assertEqual(set(AppState.TABS), set(said["stamps"]))
        self.assertTrue(all(said["stamps"][name] for name in AppState.TABS))
        self.assertLess(said["ms"], 50.0, said["ms"])
        self.assertNotIn("quiet", said, "the quiet line only when the Command Center is the tab showing")

    def test_a_tab_moves_only_with_what_it_rests_on(self) -> None:
        before = self.app.stamps()["stamps"]
        (self.root / "state" / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
        after = self.app.stamps()["stamps"]
        self.assertNotEqual(before["projects"], after["projects"])
        self.assertNotEqual(before["command"], after["command"])
        for name in ("market", "gemstore", "drops", "settings", "map"):
            self.assertEqual(before[name], after[name], name)

    def test_a_star_moves_the_gem_store_and_the_command_center(self) -> None:
        before = self.app.stamps()["stamps"]
        (self.root / "state" / "market" / "gemstore-stars.json").write_text("{}", encoding="utf-8")
        after = self.app.stamps()["stamps"]
        self.assertNotEqual(before["gemstore"], after["gemstore"])
        self.assertNotEqual(before["command"], after["command"])
        self.assertEqual(before["projects"], after["projects"])

    def test_a_trail_moves_the_map_and_a_drop_moves_the_drops_tab(self) -> None:
        before = self.app.stamps()["stamps"]
        (self.root / "state" / "trails" / "trails.json").write_text("{}", encoding="utf-8")
        (self.root / "archive.db").write_bytes(b"x")
        after = self.app.stamps()["stamps"]
        self.assertNotEqual(before["map"], after["map"])
        self.assertNotEqual(before["drops"], after["drops"])
        self.assertEqual(before["settings"], after["settings"])

    def test_a_sweep_moves_the_market_and_a_check_now_does_too(self) -> None:
        before = self.app.stamps()["stamps"]
        self.app.graph.market.prices_at = "2026-09-23T13:09:58+00:00"
        after = self.app.stamps()["stamps"]
        self.assertNotEqual(before["market"], after["market"])
        self.app._checked_version = 1
        self.assertNotEqual(after["market"], self.app.stamps()["stamps"]["market"])

    def test_the_command_center_showing_writes_the_mark_and_hands_the_line_back(self) -> None:
        said = self.app.stamps(showing="command")
        self.assertEqual({"since": "15:47", "looked": True}, said["quiet"])
        self.assertNotIn("quiet", self.app.stamps(showing="market"))

    def test_a_payload_carries_the_stamp_it_was_built_under(self) -> None:
        payload = self.app.stamped("market", {"title": "Market"})
        self.assertEqual(self.app.stamps()["stamps"]["market"], payload["stamp"])
        self.assertNotIn("stamp", self.app.stamped("market", {"error": "loading"}))

    def test_the_stamp_is_read_before_the_payload_is_built(self) -> None:
        # A trail deleted while the map window's read was being built (23
        # September): the body predates the change, so the stamp must too, and
        # the next read then moves and the page redraws once more.
        def build() -> dict:
            (self.root / "state" / "trails" / "trails.json").write_text('{"trails": []}', encoding="utf-8")
            return {"title": "Map"}

        payload = self.app.stamped("map", build)
        self.assertIn("stamp", payload)
        self.assertNotEqual(self.app.stamps()["stamps"]["map"], payload["stamp"],
                            "the change during the build shows as a moved stamp on the next read")


class EveryTabGoesThroughTheOneReadTests(unittest.TestCase):
    """Source: every tab's open goes through compassStamps.whenMoved, every tab's
    route is stamped, and nothing asks for the whole screen on a click any more."""

    def test_every_tab_asks_whether_it_moved_before_it_redraws(self) -> None:
        for name, module in (("command", "command.js"), ("market", "market.js"), ("gemstore", "gemstore.js"),
                             ("projects", "projects.js"), ("drops", "drops.js"), ("settings", "alerts.js")):
            source = (WEB / module).read_text(encoding="utf-8")
            self.assertIn(f'window.compassStamps.whenMoved("{name}"', source, module)
            self.assertIn("state.stamp = ", source, module)

    def test_the_one_read_keeps_his_place_and_is_in_the_shared_script(self) -> None:
        source = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("window.compassStamps = { whenMoved: whenMoved };", source)
        self.assertIn('api("/api/stamps?showing="', source)
        self.assertIn("scrollOf[showing] = window.scrollY", source)

    def test_every_tabs_route_is_stamped(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        for name in ("settings", "drops", "map", "gemstore", "projects", "command", "market"):
            self.assertIn(f'state.stamped("{name}",', source, name)
        self.assertIn('elif path == "/api/stamps":', source)

    def test_the_drops_tab_appends_what_landed_instead_of_reading_the_day_again(self) -> None:
        source = (WEB / "drops.js").read_text(encoding="utf-8")
        self.assertIn("function appendWhatLanded()", source)
        self.assertIn("return appendWhatLanded();", source)
        self.assertIn("if (!was || was.since !== d.since || was.until !== d.until || was.which !== d.which) state.shownOf = {};",
                      source, "the folds stay when the same day is read again")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
