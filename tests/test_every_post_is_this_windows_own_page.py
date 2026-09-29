"""Block 26, section 8: the four small things.

(a) A day with only trade rows heads itself through recorded_on, the one sum of block 25.
(b) Every POST route of the window is behind one guard: this window's own origin AND the
    page's own token - a page in any browser on this PC served from another local port
    passed the old test (the block-18 check's finding 5).
(c) The stills tool names the Projects still for the first plan the store holds.
"""

from __future__ import annotations

import inspect
import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from compass.screens import drops as screen
from tests.compass_support import make_settings, page_headers, rows_of, temp_root
from tests.test_drops_tab import Named, a_purchase, a_sale

ROOT = Path(__file__).resolve().parent.parent


def the_routes() -> list[str]:
    """Every path do_POST answers, read from do_POST itself - so a route added later is
    held to the guard by this test without anyone listing it."""
    from compass.server import CompassHandler

    source = inspect.getsource(CompassHandler.do_POST)
    found: list[str] = []
    for literal in re.findall(r'"(/api/[a-z0-9/_-]*)"', source):
        path = literal if not literal.endswith("/") else literal + "x"   # "/api/command/" -> a path under it
        if path not in found:
            found.append(path)
    return found


class TheTradeOnlyDayIsCountedOneWayTests(unittest.TestCase):
    def test_three_trade_rows_head_three_recorded_through_recorded_on(self) -> None:
        day = "2026-09-14"
        trades = [screen.trade_row(a_sale(when=f"{day}T09:3{n}:00+00:00"), Named("Mystic Coin")) for n in range(2)]
        trades.append(screen.trade_row(a_purchase(when=f"{day}T08:00:00+00:00"), Named("Glob of Ectoplasm")))
        said = screen.build([], since=day, until=day, trades=trades)
        self.assertEqual(3, len(rows_of(said)))
        (only,) = said["days"]
        self.assertEqual(3, only["recorded"])
        self.assertEqual(screen.recorded_on(None, (), trades), only["recorded"])
        self.assertIn("3 recorded", only["heading"])

    def test_there_is_no_second_way_left(self) -> None:
        source = (ROOT / "compass" / "screens" / "drops.py").read_text(encoding="utf-8")
        self.assertNotIn('"recorded": len(rows)', source)


class Served(unittest.TestCase):
    def setUp(self) -> None:
        from compass.server import AppState, make_server

        self.settings = make_settings(temp_root())
        self.state = AppState(self.settings)
        server = make_server(self.settings, self.state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def post(self, path: str, headers: dict, body: bytes = b"{}") -> tuple[int, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body,
                                         headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status, json.loads(answer.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))


class EveryPostRouteIsBehindTheOneGuardTests(Served):
    def test_the_routes_are_all_found(self) -> None:
        routes = the_routes()
        for path in ("/api/alert-sound", "/api/key", "/api/token", "/api/logon", "/api/alerts/dismiss",
                     "/api/ledger", "/api/holdback", "/api/map/pin", "/api/recorder/start"):
            self.assertIn(path, routes)
        self.assertGreaterEqual(len(routes), 25, routes)

    def test_another_origin_is_refused_on_every_route(self) -> None:
        from compass.server import FROM_THIS_WINDOW_ONLY

        mine = page_headers(self.state, self.port)
        elsewhere = dict(mine, Origin="http://127.0.0.1:9999")
        for path in the_routes():
            status, said = self.post(path, elsewhere)
            self.assertEqual(403, status, path)
            self.assertEqual({"ok": False, "problem": FROM_THIS_WINDOW_ONLY}, said, path)

    def test_no_token_or_a_wrong_one_is_refused_on_every_route(self) -> None:
        mine = page_headers(self.state, self.port)
        without = {k: v for k, v in mine.items() if k != "X-Compass-Token"}
        wrong = dict(mine, **{"X-Compass-Token": "a-guess"})
        nowhere = {k: v for k, v in mine.items() if k != "Origin"}
        for path in the_routes():
            for case, headers in (("no token", without), ("a wrong token", wrong), ("no origin", nowhere)):
                self.assertEqual(403, self.post(path, headers)[0], f"{path}: {case}")

    def test_the_token_in_a_query_counts_only_for_the_sound_file(self) -> None:
        mine = page_headers(self.state, self.port)
        without = {k: v for k, v in mine.items() if k != "X-Compass-Token"}
        token = self.state.page_token
        self.assertEqual(403, self.post(f"/api/holdback?token={token}", without)[0])
        with mock.patch.object(self.state, "import_sound", return_value={"ok": True}):
            self.assertEqual((200, {"ok": True}),
                             self.post(f"/api/alert-sound?number=1&name=a.wav&token={token}", without, b"RIFF"))

    def test_the_token_is_new_for_every_window_and_the_page_is_given_it(self) -> None:
        from compass.server import AppState

        self.assertGreaterEqual(len(self.state.page_token), 24)
        self.assertNotEqual(self.state.page_token, AppState(self.settings).page_token)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/status", timeout=30) as answer:
            self.assertEqual(self.state.page_token, json.loads(answer.read().decode("utf-8"))["page_token"])

    def test_the_pages_own_passes_on_every_route(self) -> None:
        """Every route's own work stood in for, so nothing is registered or read from the
        internet: what is held here is that the guard lets the page's own through."""
        from compass.server import CompassHandler

        ok = {"ok": True}
        stood_in = ("import_sound", "read_account_now", "follow_him", "set_map_pin", "check_now", "star",
                    "watch_add", "watch_remove", "watch_switch", "trails_post", "command_post", "set_alert", "dismiss_band",
                    "he_is_here", "set_logon", "save_key", "save_token", "answer_forge_question",
                    "record_recipe", "decide_recipe", "set_holdback", "reload_ledger")
        patches = [mock.patch.object(self.state, name, return_value=ok) for name in stood_in]
        patches.append(mock.patch.object(CompassHandler, "_projects_post", return_value=ok))
        recorder = mock.Mock(stop_recording=mock.Mock(return_value=ok), start_recording=mock.Mock(return_value=ok))
        self.state.recorder_program = recorder
        self.state.flash_the_taskbar = lambda: True
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        mine = page_headers(self.state, self.port)
        bodies = {"/api/ledger": {"item_id": 1, "kind": "arrived", "quantity": 1},
                  "/api/holdback": {"item_id": 1, "units": 1}}
        for path in the_routes():
            status, said = self.post(path, mine, json.dumps(bodies.get(path, {})).encode())
            self.assertEqual(200, status, (path, said))
            self.assertTrue(said.get("ok"), (path, said))
        # And from "localhost", the same window's other name.
        status, _ = self.post("/api/here", dict(mine, Origin=f"http://localhost:{self.port}"))
        self.assertEqual(200, status)

    def test_every_page_of_the_window_carries_the_token_script_first(self) -> None:
        web = ROOT / "compass" / "web"
        index = (web / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script type="compass/page" src="/static/([a-z]+\.js)"', index)
        self.assertEqual("token.js", scripts[0])
        for page in ("map.html", "health.html"):
            text = (web / page).read_text(encoding="utf-8")
            self.assertEqual("token.js", re.findall(r'<script src="/static/([a-z]+\.js)"', text)[0], page)
        wrapper = (web / "token.js").read_text(encoding="utf-8")
        self.assertIn('headers["X-Compass-Token"] = said;', wrapper)
        self.assertIn('if (method === "GET" || method === "HEAD") return realFetch(url, options);', wrapper)
        sound = (web / "alerts.js").read_text(encoding="utf-8")
        self.assertIn('"&token=" + encodeURIComponent(token)', sound)


class TheStillsAreNamedForThePlansTheStoreHoldsTests(unittest.TestCase):
    def setUp(self) -> None:
        sys.path.insert(0, str(ROOT / "tools"))
        self.addCleanup(sys.path.remove, str(ROOT / "tools"))
        import take_the_stills

        self.tool = take_the_stills

    def names(self, plans: list[str]) -> list[str]:
        with mock.patch.object(self.tool, "the_plans", return_value=plans):
            return [shot[0] for shot in self.tool.the_shots("http://127.0.0.1:1")]

    def test_his_one_plan_names_the_still(self) -> None:
        names = self.names(["Obsidian Light Pants"])
        self.assertIn("2-projects-obsidian-light-pants.png", names)
        self.assertFalse(any("conflux" in name for name in names))
        self.assertEqual(1, sum(1 for name in names if "-projects-" in name))

    def test_no_fixed_plan_name_is_left(self) -> None:
        fixed = [shot[0] for shot in self.tool.SHOTS if shot is not self.tool.PROJECTS]
        self.assertFalse(any("projects" in name for name in fixed), fixed)
        self.assertNotIn("/Obsidian/i", (ROOT / "tools" / "take_the_stills.py").read_text(encoding="utf-8"))

    def test_no_plan_is_the_projects_screens_own_sentence_and_two_are_two(self) -> None:
        # With no plan the Projects still is the screen's own sentence (block 27, section 6).
        self.assertEqual(["2-projects-none.png"], [n for n in self.names([]) if "-projects-" in n])
        self.assertEqual(["2-projects-a-plan.png", "3-projects-another.png"],
                         [n for n in self.names(["A Plan", "Another"]) if "-projects-" in n])


if __name__ == "__main__":
    unittest.main()
