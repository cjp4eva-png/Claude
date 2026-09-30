"""The watches, part one (block 34, section 4; item 177; the watches picture, sheets C and D).

His words of 28 September, about the one watch he set on 19 September: "it made me set the wrong
option. I wanted to know when they drop below a certain price".  The form opened on the depth kind,
pre-filled with what he held and his break-even; the four kinds were named in the program's words.

Now: the four kinds in the picture's words wherever a watch is shown or chosen; the form opens with
no kind chosen ("choose one"), the "at most" boxes empty; a met watch sounds like a drop alert on
the PC he plays on, once as it turns met; the Settings tab gets a Watches section under the drop
alerts; and the Drop alerts subline loses its stale end.
"""

from __future__ import annotations

import json
import re
import threading
import unittest
from pathlib import Path
from unittest import mock

from compass import conditions as c
from compass.screens import settings as settings_screen
from compass.screens import watches as screen

from tests.compass_support import make_settings, temp_root

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"
ECTO = 19721
READ = "2026-09-29T10:00:00+00:00"
FOUR = ["someone will buy at ... or more", "someone sells at ... or less",
        "buyers pay ... percent more than I paid", "... of them can be sold at ... or more, at once"]
GAME_PID = 4242


def an_open_session(settings):  # noqa: ANN001, ANN201
    """The window's own game session, opened by one second of a made game's block on this PC (block 36, section 2):
    the record and the switch that says whether the game's process is still there."""
    import datetime as dt

    from compass.maps import mumble, own
    from compass.maps.sender import packet_of
    from tests.test_the_playing_pc_keeps_its_own_track import a_game_block

    alive = [True]
    record = own.OwnRecord(settings, "B36-PLAYING-PC", process_alive=lambda pid: alive[0])
    block = mumble.Block(a_game_block(tick=5, character="Made Player"))
    record.packet(packet_of(block, "B36-PLAYING-PC", dt.datetime.now(tz=dt.timezone.utc)), block)
    assert record.open and record.pid == GAME_PID, (record.open, record.pid)
    return record, alive


class Tier:
    def __init__(self, unit_price: int, quantity: int) -> None:
        self.unit_price, self.quantity = unit_price, quantity


class Book:
    def __init__(self, *buys: tuple[int, int]) -> None:
        self.buys = tuple(Tier(p, q) for p, q in buys)
        self.observed_at = READ


class Price:
    def __init__(self, buy: int | None = None, sell: int | None = None) -> None:
        self.buy_price, self.sell_price, self.observed_at = buy, sell, READ


class TheFourKindsInThePicturesWords(unittest.TestCase):
    def test_the_menu_says_the_four_wordings_in_the_pictures_order(self) -> None:
        self.assertEqual(FOUR, [c.KIND_WORDS[k] for k in c.MENU_ORDER])
        self.assertEqual(FOUR, [k["label"] for k in screen.form_words()["kinds"]])
        self.assertEqual(set(c.KINDS), set(c.MENU_ORDER))

    def test_a_saved_watch_reads_in_those_words_with_its_numbers(self) -> None:
        self.assertEqual("someone sells at 30s 00c or less",
                         c.Watch(item_id=ECTO, kind=c.AT_MOST, price=3000).words())
        # His one watch of 19 September, as the check read it from his store.
        self.assertEqual("someone will buy at 35s 63c or more, 681 of them at once",
                         c.Watch(item_id=ECTO, kind=c.DEPTH, price=3563, units=681,
                                 price_from=c.YOUR_BREAK_EVEN).words())

    def test_the_forms_heading_labels_and_buttons(self) -> None:
        said = screen.form_words()
        self.assertEqual("Watch · {item}", said["heading"])
        self.assertEqual("choose one", said["choose"])
        self.assertEqual(("at least", "at most", "percent", "how many"),
                         (said["at_least"], said["at_most"], said["percent"], said["how_many"]))
        self.assertEqual(("Watch it", "Cancel", "when"), (said["save"], said["cancel"], said["when"]))

    def test_the_page_says_no_kind_of_its_own(self) -> None:
        """The words come down with the item's payload: the page carries none of them, old or new."""
        page = (WEB / "market.js").read_text(encoding="utf-8")
        for words in FOUR + ["buy orders at or above", "listings at or below", "above my average cost plus",
                             "enough buy orders to sell", "how many to sell", "per cent above"]:
            self.assertNotIn(words, page)
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn('payload["watch_form"] = form_words()', server)
        self.assertIn("payload.watch_form", page)


class TheFormOpensWithNothingChosen(unittest.TestCase):
    """Sheet D1: the "when" menu open under "choose one", no boxes and no "Watch it" until a kind is
    picked, only Cancel; sheet D2: "someone sells at ... or less" opens its "at most" boxes EMPTY."""

    def setUp(self) -> None:
        page = (WEB / "market.js").read_text(encoding="utf-8")
        at = page.index("function watchForm(")
        self.form = page[at:page.index("function cell(", at)]

    def test_no_kind_is_chosen_when_it_opens(self) -> None:
        self.assertIn("var chosen = { kind: null,", self.form)
        self.assertIn("if (!chosen.kind && kinds.length) face.click();", self.form,
                      "the menu comes first, open")

    def test_only_cancel_until_a_kind_is_picked(self) -> None:
        self.assertIn("buttons.appendChild(cancel);", self.form)
        self.assertNotIn("buttons.appendChild(save);", self.form, "Watch it comes with the boxes")
        self.assertIn("if (!save.parentNode) buttons.insertBefore(save, cancel);", self.form)
        self.assertIn("if (save.parentNode) buttons.removeChild(save);", self.form)

    def test_the_at_most_boxes_open_empty(self) -> None:
        self.assertIn("priceBox = priceBoxes(words.at_most, typed ? chosen.price : null, \"\");", self.form)
        self.assertNotIn("copper: chosen.price, label: label", self.form,
                         "the boxes open with what each kind asks for, never the last kind's pre-fill")

    def test_the_fourth_keeps_what_he_holds_and_his_break_even(self) -> None:
        self.assertIn("unitsBox = box(words.how_many, chosen.units,", self.form)
        self.assertIn("var chosen = { kind: null, price: null, units: defaults.units || null, margin: 10 };",
                      self.form)
        self.assertIn("priceBox = priceBoxes(words.at_least, filled(), filledNote());", self.form)


class AWatchIsOnOrOffAndHasASound(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.list = c.WatchList(self.root)
        self.watch = self.list.add(c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000))

    def test_a_row_from_before_is_on_with_no_sound(self) -> None:
        old = c.Watch.read({"item_id": ECTO, "kind": c.DEPTH, "price": 3563, "units": 681, "id": "b62714c0e654"})
        self.assertTrue(old.on)
        self.assertEqual("", old.sound)

    def test_off_keeps_the_row_and_on_comes_back(self) -> None:
        self.list.switch(self.watch.id, False)
        again = c.WatchList(self.root)
        self.assertEqual([False], [w.on for w in again.watches])
        again.switch(self.watch.id, True)
        self.assertEqual([True], [w.on for w in c.WatchList(self.root).watches])
        self.assertEqual(["switched on", "switched off", "added"], [r["what"] for r in c.read_log(self.root)])

    def test_a_sound_is_kept_with_the_row(self) -> None:
        self.list.set_sound(self.watch.id, "ding.wav")
        self.assertEqual(["ding.wav"], [w.sound for w in c.WatchList(self.root).watches])

    def test_the_recorder_does_not_check_a_watch_that_is_off(self) -> None:
        from compass.alerts import KIND_WATCH, read_log
        from compass.market import MarketRecorder
        from compass.watchlist import Watchlist

        settings = make_settings(self.root)
        watches = c.WatchList(settings.storage.state_directory)
        made = watches.add(c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000))
        watches.switch(made.id, False)
        client = mock.Mock(requests_made=0, has_key=True,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300,
                                                               "rate_limit_hits": 0}))
        recorder = MarketRecorder(client, settings, watchlist=Watchlist(settings.market.watchlist_file))
        recorder._watched_rows["prices"] = {ECTO: {"id": ECTO, "buys": {"unit_price": 2000, "quantity": 5},
                                                   "sells": {"unit_price": 2500, "quantity": 5},
                                                   "observed_at": READ}}
        recorder._check_his_conditions("prices")
        self.assertEqual([], read_log(settings.storage.state_directory, kind=KIND_WATCH))
        watches.switch(made.id, True)
        recorder._check_his_conditions("prices")
        self.assertEqual(1, len(read_log(settings.storage.state_directory, kind=KIND_WATCH)),
                         "on again, and met: written down for the quiet line as before")


class AMetWatchSoundsOnceAsItTurns(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()

    def test_it_sounds_once_and_not_again_while_it_stays_met(self) -> None:
        said = c.Sounded(self.root)
        self.assertEqual(["w1"], said.turned_met({"w1": True}, keep=["w1"]))
        self.assertEqual([], said.turned_met({"w1": True}, keep=["w1"]))
        self.assertEqual([], c.Sounded(self.root).turned_met({"w1": True}, keep=["w1"]),
                         "a window started again does not sound a watch met all along")

    def test_again_only_after_it_has_turned_not_met(self) -> None:
        said = c.Sounded(self.root)
        said.turned_met({"w1": True}, keep=["w1"])
        self.assertEqual([], said.turned_met({"w1": False}, keep=["w1"]))
        self.assertEqual(["w1"], said.turned_met({"w1": True}, keep=["w1"]))

    def test_a_reading_that_says_nothing_leaves_it_alone(self) -> None:
        said = c.Sounded(self.root)
        said.turned_met({"w1": True}, keep=["w1"])
        self.assertEqual([], said.turned_met({}, keep=["w1"]))
        self.assertEqual({"w1": True}, c.Sounded(self.root).met)

    def test_its_note_is_this_pcs_own_and_never_his(self) -> None:
        from compass.published_parts import OWNER_FILES, OWNER_FOLDERS

        c.Sounded(self.root).turned_met({"w1": True}, keep=["w1"])
        self.assertTrue((self.root / "market" / c.SOUNDED).is_file())
        self.assertNotIn("market", OWNER_FOLDERS)
        self.assertNotIn(("market", c.SOUNDED), OWNER_FILES)

    def a_window(self, watches: list[c.Watch], price: Price, *, game_here: bool = True,
                 root: Path | None = None) -> object:
        from compass.server import AppState

        settings = make_settings(root or self.root)
        mine = c.WatchList(settings.storage.state_directory)
        for w in watches:
            mine.add(w)

        class Market:
            prices_at = READ
            prices = {ECTO: price}

            def ensure_books(self, ids):
                return None

            def book(self, item_id):
                return None

        class Graph:
            market = Market()

        state = AppState.__new__(AppState)
        state.lock = threading.RLock()
        state.log = mock.Mock()
        state.settings = settings
        state.graph, state.ledger = Graph(), object()
        # The game running on this PC or not (block 36, section 2): the window's own game session, opened
        # by a made game's block here; DEDICATED-PC's shape has none.
        state._own = an_open_session(settings)[0] if game_here else None
        return state

    def test_the_window_hands_the_page_its_sound_once(self) -> None:
        state = self.a_window([c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000,
                                       sound="ding.wav")], Price(buy=2000, sell=2500))
        first = state.watch_sound()
        self.assertEqual("ding.wav", first["sound"])
        self.assertEqual("someone sells at 30s 00c or less", first["condition"])
        self.assertIsNone(state.watch_sound(), "the next minute: not again")
        logged = [call.args for call in state.log.info.call_args_list if call.args and call.args[0] == "watch met %s"]
        self.assertEqual(1, len(logged))
        self.assertIn("sound=ding.wav", logged[0][1])

    def test_only_where_the_game_runs_and_each_quiet_line_counts_its_own(self) -> None:
        """Block 35, section 5 (the check of 5583e8a, Findings 6 and 7): two windows at once - the PC he plays on,
        the game running there, and DEDICATED-PC's, the game elsewhere - one sound, on the PC he plays on; each
        window writes the turn in its own note, and its quiet line counts it."""
        watch = c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000, sound="ding.wav")
        playing_root, dedicated_root = temp_root(), temp_root()
        playing = self.a_window([watch], Price(buy=2000, sell=2500), game_here=True, root=playing_root)
        dedicated = self.a_window([watch], Price(buy=2000, sell=2500), game_here=False, root=dedicated_root)
        self.assertEqual("ding.wav", playing.watch_sound()["sound"])
        self.assertIsNone(dedicated.watch_sound(), "DEDICATED-PC's window: the game runs elsewhere")
        said = [call.args[1] for call in dedicated.log.info.call_args_list if call.args and call.args[0] == "watch met %s"]
        self.assertEqual(1, len(said))
        self.assertIn("heard_here=no", said[0])
        self.assertNotIn("sound=", said[0])
        for state in (playing, dedicated):
            self.assertEqual(1, c.Sounded(state.settings.storage.state_directory).turned_since(""))
            self.assertEqual(1, c.Sounded(state.settings.storage.state_directory).turned_since(
                "2026-09-29T00:00:00+00:00"))
        self.assertIsNone(playing.watch_sound(), "the same watch still met: nothing more")
        self.assertEqual(1, c.Sounded(playing.settings.storage.state_directory).turned_since(""))

    def test_one_look_is_one_count_the_pages_second_ask_gets_the_same(self) -> None:
        """Block 35, section 5, a follow-up: the stamps' answer marked the look and the page's own ask a moment later
        counted from it - "1 watch condition met" was never drawn."""
        import time as _time

        from compass import server

        state = self.a_window([c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000,
                                       sound="ding.wav")], Price(buy=2000, sell=2500))
        state.waiting_for_him = False
        state.store_view = mock.Mock(side_effect=RuntimeError("no gem store on this made window"))
        state.watch_sound()
        first = state.quiet_line(looked=True)                      # the stamps' answer: the look is marked
        second = state.quiet_line(looked=True)                     # the page's own ask right after it
        self.assertEqual("1 watch condition met", first["parts"][0]["words"])
        self.assertEqual(first, second)
        later = _time.monotonic() + state.ONE_LOOK_SECONDS + 1
        with mock.patch.object(server.time, "monotonic", return_value=later):
            third = state.quiet_line(looked=True)                  # the next look: counted from the one before
        self.assertEqual("nothing on your watch list", third["parts"][0]["words"])

    def test_the_quiet_line_counts_this_windows_own_turns(self) -> None:
        import datetime as dt

        said = c.Sounded(self.root)
        said.turned_met({"w1": True}, keep=["w1", "w2"], now=dt.datetime(2026, 9, 30, 1, 0, tzinfo=dt.timezone.utc))
        said.turned_met({"w2": True}, keep=["w1", "w2"], now=dt.datetime(2026, 9, 30, 2, 0, tzinfo=dt.timezone.utc))
        again = c.Sounded(self.root)
        self.assertEqual(2, again.turned_since(""))
        self.assertEqual(1, again.turned_since("2026-09-30T01:30:00+00:00"))
        self.assertEqual(0, again.turned_since("2026-09-30T02:00:00+00:00"))
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        body = server[server.index("    def quiet_line(self, *, looked"):]
        body = body[:body.index("    def he_is_here")]
        self.assertIn("Sounded(self.settings.storage.state_directory).turned_since(since)", body)
        self.assertNotIn("read_log(", body, "the recorder's count never travelled to the PC he plays on")

    def test_a_watch_that_is_off_or_has_no_sound_plays_nothing(self) -> None:
        state = self.a_window([c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000,
                                       sound="ding.wav", on=False),
                               c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_LEAST, price=1000)],
                              Price(buy=2000, sell=2500))
        self.assertIsNone(state.watch_sound())

    def test_the_band_carries_it_and_the_page_plays_it_with_the_alerts_player(self) -> None:
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn('self._json({"band": state.band(), "watch_sound": state.watch_sound()})', server)
        page = (WEB / "alerts.js").read_text(encoding="utf-8")
        self.assertIn("renderBand(r.band); watchSound(r.watch_sound);", page)
        at = page.index("function watchSound(")
        self.assertIn("if (!w || !w.sound || state.watchPlayed === w.key) return;", page[at:at + 300])
        self.assertIn("play(w.sound);", page[at:at + 300])
        self.assertEqual(1, page.count("new Audio("), "one player for the alerts and the watches")


class TheSettingsTabsWatchesSection(unittest.TestCase):
    def test_the_section_in_the_pictures_words(self) -> None:
        class Item:
            name, icon, rarity = "Glob of Ectoplasm", "https://example.invalid/ecto.png", "Exotic"

        watches = [c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.DEPTH, price=3563, units=681,
                           id="b62714c0e654"),
                   c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000, id="x2",
                           sound="ding.wav", on=False),
                   c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_LEAST, price=3600, id="x3",
                           sound="gone.wav")]
        said = screen.settings_section(watches, items={ECTO: Item()}, sounds={"ding.wav": True, "gone.wav": False})
        self.assertEqual("Watches", said["title"])
        self.assertEqual("one row per watch · a met watch sounds like a drop alert · as many as you like",
                         said["subline"])
        self.assertEqual("add another watch", said["add"])
        self.assertEqual(["someone will buy at 35s 63c or more, 681 of them at once",
                          "someone sells at 30s 00c or less", "someone will buy at 36s 00c or more"],
                         [r["words"] for r in said["rows"]])
        self.assertEqual(["sounds: off", "ding.wav", "gone.wav · the file is missing"],
                         [r["sound_text"] for r in said["rows"]])
        self.assertEqual([True, False, True], [r["on"] for r in said["rows"]])
        self.assertEqual(("https://example.invalid/ecto.png", "exotic"),
                         (said["rows"][0]["icon"], said["rows"][0]["rarity"]))
        self.assertEqual("", said["empty"])
        self.assertTrue(screen.settings_section([])["empty"], "never a blank")

    def test_no_cap_on_the_number_of_watches(self) -> None:
        many = [c.Watch(item_id=ECTO + n, name=f"thing {n}", kind=c.AT_MOST, price=100 + n, id=f"w{n}")
                for n in range(60)]
        self.assertEqual(60, len(screen.settings_section(many)["rows"]))

    def test_it_stands_right_under_the_drop_alerts_and_grows(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('id="set-alerts"'), html.index('id="set-watches"'))
        self.assertLess(html.index('id="set-watches"'), html.index('id="set-silence"'))
        css = (WEB / "app.css").read_text(encoding="utf-8")
        for selector in ("#set-watches", "#set-watch-rows"):
            self.assertNotIn(selector + "{", css.replace(" {", "{"), "no box of its own: the page grows")

    def test_the_rows_are_built_like_the_alert_rows(self) -> None:
        page = (WEB / "alerts.js").read_text(encoding="utf-8")
        at = page.index("function watchRow(")
        row = page[at:page.index("function askToRemove(", at)]
        self.assertIn('el("div", "alertrow watchset")', row)
        self.assertIn("window.compassIcon.before(item, one);", row)
        self.assertIn('pick.accept = ".wav,audio/wav";', row)
        self.assertIn('"/api/alert-sound?watch="', row, "the alert rows' own import")
        self.assertIn('post("/api/watch/on"', row)

    def test_add_another_watch_searches_with_the_top_bars_own_control(self) -> None:
        page = (WEB / "alerts.js").read_text(encoding="utf-8")
        self.assertIn("window.compassItemSearch.attach(box, results,", page)
        self.assertIn("window.compassMarket.openFormForItem(payload, host,", page)
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("itemSearch(searchBox, results, function (id) { open(id); });", app)
        self.assertIn("window.compassItemSearch = { attach: itemSearch };", app)

    def test_the_drop_alerts_subline_says_where_the_sound_plays(self) -> None:
        self.assertEqual("five rules, each on or off on its own, each with its own threshold and its own "
                         "sound · they are five separate alerts, not tiers: the numbers are labels · "
                         "the sound plays on the computer you play on", settings_screen.ALERTS_SUB)
        for path in (ROOT / "compass").rglob("*.py"):
            self.assertNotIn("Black Box keeps", path.read_text(encoding="utf-8"), path.name)


class AWatchsSoundIsImportedLikeAnAlerts(unittest.TestCase):
    def test_the_file_lands_in_the_alerts_sounds_folder_and_names_the_watch(self) -> None:
        from compass.alerts import Alerts
        from compass.server import AppState

        root = temp_root()
        settings = make_settings(root)
        made = c.WatchList(settings.storage.state_directory).add(
            c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.AT_MOST, price=3000))
        state = AppState.__new__(AppState)
        state.lock = threading.RLock()
        state.log = mock.Mock()
        state.settings = settings
        said = state.import_sound(0, "ding.wav", b"RIFF....WAVE", watch=made.id)
        self.assertEqual({"ok": True, "sound": "ding.wav"}, said)
        self.assertTrue((Alerts.sounds_dir(settings.storage.state_directory) / "ding.wav").is_file())
        self.assertEqual(["ding.wav"], [w.sound for w in c.WatchList(settings.storage.state_directory).watches])
        with self.assertRaises(ValueError):
            state.import_sound(0, "ding.mp3", b"x", watch=made.id)
        with self.assertRaises(ValueError):
            state.import_sound(0, "ding.wav", b"RIFF", watch="not-there")


if __name__ == "__main__":
    unittest.main()
