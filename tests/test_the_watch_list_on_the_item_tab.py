"""The watches, part two: the list lives on the Item tab (block 34, section 5; item 177; his "A it is" of
29 September and "yes and yes"; the watches picture, sheets A1, A2 and E).

The Item tab rested blank until an item was searched; his watch list was a box on the Market screen.
Now the list is the Item tab's resting content, under the search bar (A1); with an item opened it folds
to one line under the Item screen, the product's own fold, opening in place (A2); the Market tab has no
watch box and Worth flipping now stands at its top (E); the Item screen's note says the list is on this
tab, and the Command Center's watch part opens the Item tab resting on the list.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import conditions as c
from compass.screens import watches as screen

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"


class TheListInThePicturesWords(unittest.TestCase):
    def test_the_panel(self) -> None:
        said = screen.list_payload([])
        self.assertEqual("Your watch list", said["title"])
        self.assertEqual("what you asked to be told about · met or not yet, from the latest prices · "
                         "edit them on the Settings tab", said["subline"])
        self.assertEqual(["item", "condition", "now", "since"], [c["label"] for c in said["columns"]][:4])

    def test_the_fold_line(self) -> None:
        one = screen.list_payload([{"id": "b62714c0e654", "met": False, "on": True, "added_at": "x"}])
        self.assertEqual(("Your watch list:", "1 watch, 0 met", "show", "hide"),
                         (one["fold_title"], one["count_words"], one["show"], one["hide"]))

    def test_his_watch_of_19_september_reads_as_the_sheet(self) -> None:
        watch = c.Watch(item_id=19721, name="Glob of Ectoplasm", kind=c.DEPTH, price=3563, units=681,
                        added_at="2026-09-19T11:04:53+00:00", id="b62714c0e654")
        row = screen.list_row(watch, c.decide(watch, book=None))
        self.assertEqual("someone will buy at 35s 63c or more, 681 of them at once", row["condition"])
        self.assertEqual("since 19 Sep, when you set it", row["since"])
        self.assertEqual("NOT YET", row["now"])
        self.assertEqual("sounds: off", row["sound_line"])


class TheItemTabRestsOnTheList(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (WEB / "index.html").read_text(encoding="utf-8")

    def test_the_resting_tab_holds_the_list_under_the_search(self) -> None:
        at = self.html.index('<section id="welcome" hidden>')
        rest = self.html[at:self.html.index("</section>", at)]
        self.assertIn("Search any item above to open its screen.", rest)
        self.assertIn('id="item-watch"', rest)
        self.assertLess(rest.index("Search any item above"), rest.index('id="item-watch"'))

    def test_an_opened_item_carries_the_fold_at_its_foot(self) -> None:
        item = self.html[self.html.index('<section id="item" hidden>'):self.html.index('<section id="projects"')]
        self.assertIn('id="item-watch-fold"', item)
        self.assertGreater(item.index('id="item-watch-fold"'), item.index('data-tab="getmore"'))

    def test_the_item_screens_note(self) -> None:
        self.assertIn('<span class="muted" id="check-note">tell me when the market does something · '
                      'your watch list is on this tab</span>', self.html)
        self.assertNotIn("on the Market screen</span>", self.html)

    def test_the_page_draws_both_and_uses_the_products_fold(self) -> None:
        page = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertIn('fetch("/api/watches"', page)
        self.assertIn('window.compassFold.html({ key: "watch", title: data.fold_title', page)
        self.assertIn("window.compassFold.watch(panel,", page)
        self.assertIn('if ((name === "welcome" || name === "item") && !list.lights) showList();', page)
        self.assertIn('host.appendChild(el("div", "wsound muted", row.sound_line));', page)

    def test_check_now_and_remove_keep_their_routes(self) -> None:
        page = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertIn('fetch("/api/check-now"', page)
        self.assertIn('fetch("/api/watch/remove"', page)
        self.assertIn("var box = { columns: data.columns, remove_asks: data.remove_asks, reload: loadList };", page)


class TheServerAndThePhone(unittest.TestCase):
    def test_the_route_and_its_stamp(self) -> None:
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn('elif path == "/api/watches":', server)
        self.assertIn('self._json(state.stamped("watches", lambda: state.watch_list_screen()))', server)
        at = server.index('"watches": "|".join((')
        stamp = server[at:at + 300]
        for part in ("prices", "listings", "watch_at", 'mtime(state / "market" / "watch.json")', "checked"):
            self.assertIn(part, stamp)
        from compass.server import AppState

        self.assertIn("watches", AppState.TABS)

    def test_the_market_payload_has_no_watch_key(self) -> None:
        from compass.screens import market

        built = market.build(prices_at="", book_at="")
        self.assertEqual(["flips"], [b["key"] for b in built["boxes"]])
        self.assertNotIn("watch", built)

    def test_the_command_centers_watch_part_opens_the_item_tab(self) -> None:
        from compass.screens import command

        parts = command.quiet_line(met=1)["parts"]
        self.assertEqual("item:watch-list", parts[0]["opens"])
        page = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertIn('} else if (opens === "item:watch-list" && window.compassMarket) {', page)
        self.assertIn("window.compassMarket.openWatchList();", page)

    def test_the_phone_reads_the_list_where_it_lives(self) -> None:
        from compass.mcp.tools import Questions

        rows = [{"item": "Glob of Ectoplasm", "item_id": 19721,
                 "condition": "someone will buy at 35s 63c or more, 681 of them at once", "now": "NOT YET",
                 "since": "since 19 Sep, when you set it", "decides": "buy orders take 0 above that price",
                 "read": "4 min ago", "met": False, "on": True}]
        state = SimpleNamespace(
            market_screen=lambda: {"boxes": [{"key": "flips", "rows": [], "empty": "Nothing passes."}],
                                   "prices_at": "", "prices_read": "not recorded", "book_at": "",
                                   "book_read": "not recorded"},
            watch_list_screen=lambda: screen.list_payload(rows))
        world = SimpleNamespace(state=state)
        questions = Questions.__new__(Questions)
        questions.world = world
        questions._not_loaded = lambda: None
        said = questions.market_now(5)
        self.assertIn("Your watch list has 1 item, 0 met", said["spoken"])
        self.assertEqual("someone will buy at 35s 63c or more, 681 of them at once",
                         said["rows"][0]["condition"])


if __name__ == "__main__":
    unittest.main()
