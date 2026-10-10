"""The key and the token on the Settings screen, and the window reads the account
itself (block 18, section 5; his words: "Add the box in the window settings, dont
need a picture just make it following the layout", "Two rows one for each token
is fine").

Nothing here reaches the real API or DRF: the key check and the account reads go
to this file's own scratch API on 127.0.0.1, with made-up keys.  The settings
files written are scratch ones under the test folder.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import logging
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from gw2api.settings import load_settings

from compass import keyrows, own_reads
from compass.drops import NOT_IN_THE_READS, NOT_YET, Holdings, classify

from tests.compass_support import paths_inside, temp_root
from tests.test_drops_what_it_is import an_event

#: Made-up keys: the scratch API takes GOOD, gives NOPERM too few permissions,
#: and refuses everything else.  None of them is anybody's key.
GOOD = "5CRA7C40-0000-4000-8000-000000000000SCRATCHKEY-0000-4000-8000-00000000G00D"
NOPERM = "5CRA7C40-0000-4000-8000-000000000000SCRATCHKEY-0000-4000-8000-0000N0PERMS"
WRONG = "5CRA7C40-0000-4000-8000-000000000000SCRATCHKEY-0000-4000-8000-00000WR0NG0"
TOKEN = "scratch-drf-token-0000-not-anybodys"


class ScratchApi(BaseHTTPRequestHandler):
    """A stand-in for the API on this PC: tokeninfo, the characters, the three
    holdings areas and the wallet, for one made-up account."""

    asked: list[str] = []
    held = 5

    def log_message(self, *args) -> None:  # noqa: ANN002 - quiet
        return

    def answer(self, status: int, body) -> None:  # noqa: ANN001
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        path = parsed.path
        type(self).asked.append(path)
        if path == "/v2/build":                      # the client's own look at the game build
            return self.answer(200, {"id": 207318})
        key = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if key not in (GOOD, NOPERM):
            return self.answer(401, {"text": "Invalid access token"})
        if path == "/v2/tokeninfo":
            permissions = ["account", "inventories", "characters", "wallet"] if key == GOOD else ["account"]
            return self.answer(200, {"id": "SCRATCH", "name": "scratch", "permissions": permissions})
        if path == "/v2/characters":
            if "ids" in query:
                return self.answer(200, [{"name": "Scratch One", "level": 80, "profession": "Warrior",
                                          "bags": [{"id": 8932, "size": 20, "inventory": [
                                              {"id": 100, "count": type(self).held}]}],
                                          "equipment": []}])
            return self.answer(200, ["Scratch One"])
        if path == "/v2/account/materials":
            return self.answer(200, [{"id": 19721, "category": 5, "count": 250}])
        if path in ("/v2/account/bank", "/v2/account/inventory"):
            return self.answer(200, [])
        if path == "/v2/account/wallet":
            return self.answer(200, [{"id": 1, "value": 5000}])
        if path == "/v2/commerce/transactions/history/buys":
            return self.answer(200, [{"id": 8315451818, "item_id": 46281, "price": 3255, "quantity": 7,
                                      "created": "2026-09-24T17:23:03+00:00", "purchased": "2026-09-24T18:32:09+00:00"}])
        if path.startswith("/v2/commerce/transactions/"):
            return self.answer(200, [])
        if path == "/v2/commerce/delivery":
            return self.answer(200, {"coins": 0, "items": [{"id": 46281, "count": 7}]})
        return self.answer(404, {"text": "no such endpoint"})


class Base(unittest.TestCase):
    def setUp(self) -> None:
        ScratchApi.asked = []
        ScratchApi.held = 5
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), ScratchApi)
        threading.Thread(target=self.api.serve_forever, daemon=True).start()
        self.addCleanup(self.api.server_close)
        self.addCleanup(self.api.shutdown)
        self.root = temp_root()
        self.config = self.write_config()
        self.settings = load_settings(str(self.config))

    def write_config(self, **extra) -> Path:  # noqa: ANN003
        raw = paths_inside(self.root)
        raw.update({"api_key": None, "drf": {"token": None},
                    "api": {"base_url": f"http://127.0.0.1:{self.api.server_address[1]}"},
                    # A refused key is retried as the live API's flaky refusals are;
                    # here quickly, so the suite does not wait out the real backoff.
                    "retry": {"first_delay_seconds": 0.05, "max_delay_seconds": 0.1, "jitter": False}})
        raw.update(extra)
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        path = self.root / "config" / "config.local.json"
        path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
        return path


class TheWordsTests(unittest.TestCase):
    def test_the_panel_letter_for_letter(self) -> None:
        self.assertEqual("Your API key and your DRF token", keyrows.TITLE)
        # Block 54 (question 399): every read of the window's own, the Refresh press and the ten-minute reads too.
        self.assertEqual(
            "with the key this window reads your account itself: when you press Refresh on the Projects screen; "
            "right after a drop, so a drop is confirmed within a minute; every five minutes while the game runs "
            "here; and every ten minutes while the newest read from DEDICATED-PC is older than that or the NAS "
            "cannot be reached · the recorder on DEDICATED-PC stays the only one that writes the archive · the "
            "token lets this PC hear your drops the moment they land · both are kept in this PC's "
            "config.local.json and nowhere else", keyrows.SUBLINE)
        said = keyrows.panel(key=None, token=None, runs_recorder=False, drf=None)
        self.assertEqual(keyrows.SUBLINE, said["subline"])
        self.assertEqual([("key", "API key", "paste your key here", "not set · this window sees your account only "
                           "through DEDICATED-PC, every 10 minutes"),
                          ("token", "DRF token", "paste your token here",
                           "not set · not listening for drops on this PC")],
                         [(r["which"], r["label"], r["placeholder"], r["state"]) for r in said["rows"]])
        self.assertEqual("save", said["save"])

    def test_the_keys_state_on_a_viewer_and_on_the_pc_that_records(self) -> None:
        self.assertEqual("set, ends in …G00D · read by this window at once",
                         keyrows.key_state(GOOD, runs_recorder=False))
        self.assertEqual("set, ends in …G00D · read by this window at once, and by the recorder on this PC "
                         "at its next start", keyrows.key_state(GOOD, runs_recorder=True))

    def test_the_tokens_state_names_nothing_of_it(self) -> None:
        self.assertEqual("set · listening", keyrows.token_state(TOKEN, {"state": "listening"}))
        self.assertEqual("set · not listening: ConnectionRefusedError",
                         keyrows.token_state(TOKEN, {"state": "unreachable", "reason": "ConnectionRefusedError"}))
        for said in (keyrows.token_state(TOKEN, {"state": "listening"}),
                     keyrows.token_state(TOKEN, None)):
            self.assertNotIn("scratch-drf", said)


class TheWriterTests(Base):
    def lines(self) -> list[str]:
        return self.config.read_text(encoding="utf-8").splitlines()

    def test_the_key_lands_and_every_other_line_stays_byte_for_byte(self) -> None:
        raw = self.config.read_bytes()
        before = raw.splitlines()
        keyrows.write_value(self.settings.config_path, "key", GOOD, now=_dt.datetime(2026, 9, 24, 10, 0, 0))
        after = self.config.read_bytes().splitlines()
        self.assertEqual(len(before), len(after))
        changed = [n for n, (a, b) in enumerate(zip(before, after)) if a != b]
        self.assertEqual(1, len(changed), "one line, the key's")
        self.assertEqual(f'  "api_key": "{GOOD}",'.encode(), after[changed[0]])
        kept = self.config.with_name("config.local.json.before-20260924-100000")
        self.assertEqual(raw, kept.read_bytes(), "the file before, beside it")
        self.assertEqual(GOOD, load_settings(str(self.config)).api_key)

    def test_two_copies_are_kept_the_oldest_removed(self) -> None:
        for minute in range(3):
            keyrows.write_value(self.config, "key", GOOD if minute % 2 else "", now=_dt.datetime(2026, 9, 24, 10, minute))
        kept = sorted(p.name for p in self.config.parent.glob("config.local.json.before-*"))
        self.assertEqual(["config.local.json.before-20260924-100100", "config.local.json.before-20260924-100200"], kept)

    def test_an_empty_save_removes_it(self) -> None:
        keyrows.write_value(self.config, "key", GOOD)
        keyrows.write_value(self.config, "key", "   ")
        self.assertIsNone(json.loads(self.config.read_text(encoding="utf-8"))["api_key"])
        self.assertIsNone(load_settings(str(self.config)).api_key)

    def test_the_token_goes_into_its_group_made_when_missing(self) -> None:
        keyrows.write_value(self.config, "token", TOKEN)
        self.assertEqual(TOKEN, json.loads(self.config.read_text(encoding="utf-8"))["drf"]["token"])
        raw = json.loads(self.config.read_text(encoding="utf-8"))
        del raw["drf"]
        self.config.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
        keyrows.write_value(self.config, "token", TOKEN)
        self.assertEqual(TOKEN, keyrows.read_value(self.config, "token"))

    def test_the_way_the_file_was_written_is_kept(self) -> None:
        raw = json.loads(self.config.read_text(encoding="utf-8"))
        text = json.dumps(raw, indent=4).replace("\n", "\r\n") + "\r\n"
        self.config.write_bytes(text.encode("utf-8"))
        keyrows.write_value(self.config, "key", GOOD)
        after = self.config.read_bytes()
        self.assertIn(b"\r\n", after)
        self.assertEqual(text.count("\r\n"), after.count(b"\r\n"))
        self.assertIn(f'    "api_key": "{GOOD}",'.encode(), after)

    def test_a_file_that_does_not_parse_is_refused_and_left_alone(self) -> None:
        self.config.write_text('{"api_key": null,, oops', encoding="utf-8")
        before = self.config.read_bytes()
        with self.assertRaises(keyrows.Refused) as said:
            keyrows.write_value(self.config, "key", GOOD)
        self.assertTrue(str(said.exception).startswith("config.local.json could not be read: "), said.exception)
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual([], list(self.config.parent.glob("*.before-*")))

    def test_never_the_template_nor_a_file_outside_the_test_folder_nor_none(self) -> None:
        template = self.root / "config" / "config.viewer.json"
        template.write_text("{}", encoding="utf-8")
        for path, words in ((template, "is a template"), (None, "read no config.local.json")):
            with self.subTest(path=path), self.assertRaises(keyrows.Refused) as said:
                keyrows.write_value(path, "key", GOOD)
            self.assertIn(words, str(said.exception))
        with mock.patch.dict("os.environ", {"COMPASS_PATHS_ONLY_UNDER": str(self.root / "elsewhere")}):
            with self.assertRaises(keyrows.Refused):
                keyrows.write_value(self.config, "key", GOOD)
        self.assertIsNone(json.loads(self.config.read_text(encoding="utf-8"))["api_key"])


class TheKeyIsCheckedFirstTests(Base):
    def test_a_wrong_key_answers_with_the_apis_own_words(self) -> None:
        self.assertEqual("the API says: Invalid access token", keyrows.check_key(self.settings, WRONG))
        self.assertIn("/v2/tokeninfo", ScratchApi.asked)

    def test_a_key_without_the_permissions(self) -> None:
        said = keyrows.check_key(self.settings, NOPERM)
        self.assertTrue(said.startswith("the API says: this key carries account, without "), said)
        self.assertIn("inventories", said)

    def test_a_good_key(self) -> None:
        self.assertEqual("", keyrows.check_key(self.settings, GOOD))

    def test_the_check_has_the_windows_small_budget(self) -> None:
        client = keyrows.small_client(self.settings, GOOD)
        self.assertEqual((20, 1.0), (client.config.rate_limit.capacity, client.config.rate_limit.refill_per_second))


class ThroughTheRouteTests(Base):
    """In by the door the page uses, on a served scratch window."""

    def setUp(self) -> None:
        super().setUp()
        from compass.server import AppState, make_server

        self.heard = []
        handler = logging.Handler()
        handler.emit = lambda record: self.heard.append(record.getMessage())  # type: ignore[method-assign]
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        self.state = AppState(self.settings)
        server = make_server(self.settings, self.state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        self.said: list[str] = []

    def post(self, path: str, body: dict, *, headers: dict | None = None) -> dict:
        from tests.compass_support import page_headers

        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                         headers=headers or page_headers(self.state, self.port), method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                text = answer.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8")
        self.said.append(text)
        return json.loads(text)

    def keys(self) -> dict:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/settings", timeout=30) as answer:
            text = answer.read().decode("utf-8")
        self.said.append(text)
        return {row["which"]: row for row in json.loads(text)["keys"]["rows"]}

    def test_a_wrong_key_writes_nothing(self) -> None:
        before = self.config.read_bytes()
        said = self.post("/api/key", {"value": WRONG})
        self.assertEqual((False, "the API says: Invalid access token"), (said["ok"], said["problem"]))
        self.assertEqual(before, self.config.read_bytes())

    def test_a_good_key_lands_and_the_window_takes_it_at_once(self) -> None:
        self.assertFalse(self.state.client().has_key)
        said = self.post("/api/key", {"value": GOOD})
        self.assertTrue(said["ok"], said)
        self.assertEqual(GOOD, json.loads(self.config.read_text(encoding="utf-8"))["api_key"])
        self.assertEqual(GOOD, self.state.settings.api_key, "reloaded without a restart")
        self.assertTrue(self.state.client().has_key)
        self.assertEqual("set, ends in …G00D · read by this window at once, and by the recorder on this PC at "
                         "its next start", self.keys()["key"]["state"])
        self.post("/api/key", {"value": ""})
        self.assertIsNone(self.state.settings.api_key)
        self.assertTrue(self.keys()["key"]["state"].startswith("not set · "))

    def test_the_token_lands_and_the_listener_is_told_at_once(self) -> None:
        told = []
        self.state.drf = mock.Mock(status=lambda: {"state": "listening"}, token_changed=lambda: told.append(1))
        said = self.post("/api/token", {"value": TOKEN})
        self.assertTrue(said["ok"], said)
        self.assertEqual([1], told, "no wait for the thirty seconds")
        self.assertEqual(TOKEN, json.loads(self.config.read_text(encoding="utf-8"))["drf"]["token"])
        self.assertEqual("set · listening", self.keys()["token"]["state"])

    def test_neither_value_is_in_an_answer_the_page_or_a_log_line(self) -> None:
        self.state.drf = mock.Mock(status=lambda: {"state": "listening"}, token_changed=lambda: None)
        self.post("/api/key", {"value": WRONG})
        self.post("/api/key", {"value": GOOD})
        self.post("/api/token", {"value": TOKEN})
        self.keys()
        for secret in (GOOD, WRONG, TOKEN, GOOD[-12:], TOKEN[-12:]):
            self.assertFalse(any(secret in text for text in self.said), secret)
            self.assertFalse(any(secret in line for line in self.heard), secret)

    def test_a_page_from_elsewhere_is_refused(self) -> None:
        before = self.config.read_bytes()
        said = self.post("/api/key", {"value": GOOD}, headers={"Content-Type": "application/json",
                                                                "Origin": "http://somewhere.example"})
        self.assertFalse(said["ok"])
        said = self.post("/api/token", {"value": TOKEN}, headers={"Content-Type": "text/plain"})
        self.assertFalse(said["ok"])
        self.assertEqual(before, self.config.read_bytes())


class TheListenerTakesTheTokenAtOnceTests(unittest.TestCase):
    def test_a_saved_token_is_taken_without_the_thirty_seconds(self) -> None:
        import time

        from compass import drf

        tokens: list[str | None] = [None]
        asked: list[float] = []

        def connect(url, stopped):  # noqa: ANN001, ANN202
            asked.append(time.monotonic())
            raise OSError("a scratch address nobody answers")

        listener = drf.Listener(state_dir=temp_root() / "state", machine="CHINO-DESKTOP",
                                token=lambda: tokens[0], url="ws://127.0.0.1:9/ws", connect=connect)
        listener.start()
        self.addCleanup(listener.stop)
        deadline = time.monotonic() + 5
        while listener.reason != drf.NO_TOKEN and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(drf.NO_TOKEN, listener.reason)
        tokens[0] = TOKEN
        saved = time.monotonic()
        listener.token_changed()
        while not asked and time.monotonic() < saved + 5:
            time.sleep(0.05)
        self.assertTrue(asked, "it connected")
        self.assertLess(asked[0] - saved, 2.0, "at once, not within thirty seconds")


class TheWindowsOwnReadsTests(Base):
    T0 = _dt.datetime(2026, 9, 24, 14, 0, tzinfo=_dt.timezone.utc)

    def reads(self, *, key: str | None = GOOD, game: bool = True) -> own_reads.OwnReads:
        self.now = self.T0
        self.game = game
        return own_reads.OwnReads(self.settings, "CHINO-DESKTOP", key=lambda: key, game_running=lambda: self.game,
                                  now=lambda: self.now)

    def at(self, minutes: float) -> _dt.datetime:
        self.now = self.T0 + _dt.timedelta(minutes=minutes)
        return self.now

    def test_every_five_minutes_while_the_game_runs_and_one_a_minute_after_a_drop(self) -> None:
        reads = self.reads()
        taken = []
        for minute in (0, 1, 1.5, 2, 2.5, 3.5, 4, 5, 6.5, 7):
            if minute == 1:
                reads.heard_a_drop(self.at(1))
            if minute == 2.5:
                reads.heard_a_drop(self.at(2.5))
            said = reads.tick(self.at(minute))
            if said:
                taken.append((minute, said["why"]))
        self.assertEqual([(0, "every five minutes"), (2, "a minute after a drop"),
                          (7, "every five minutes")], taken,
                         "the second drop's extra read would be within five minutes of the first: it waits")

    def test_none_without_a_key_or_with_the_game_closed(self) -> None:
        self.assertIsNone(self.reads(key=None).tick(self.T0))
        self.assertIsNone(self.reads(game=False).tick(self.T0))
        self.assertEqual([], ScratchApi.asked)

    def test_the_files_go_under_this_pcs_own_state_and_nothing_under_the_copy(self) -> None:
        archive = Path(self.settings.storage.directory)
        (archive / "market" / "holdings").mkdir(parents=True)
        before = sorted((str(p), p.stat().st_mtime_ns) for p in archive.rglob("*"))
        said = self.reads().tick(self.T0)
        self.assertTrue(said["ok"], said)
        root = Path(self.settings.storage.state_directory) / "own-reads" / "CHINO-DESKTOP"
        self.assertEqual(1, len(list((root / "holdings" / "2026-09-24").glob("*.jsonl.gz"))))
        self.assertEqual(1, len(list((root / "account" / "2026-09-24").glob("*.jsonl.gz"))))
        # ...and his trades, so a pickup settles within a minute here (block 19, section 5d).
        trades = list((root / "transactions" / "2026-09-24").glob("*.jsonl.gz"))
        self.assertEqual(1, len(trades))
        from compass.drops import TradingPost

        post = TradingPost.over(Path(self.settings.storage.directory), ["2026-09-24"], own=root)
        self.assertEqual([(46281, 7, 3255)], [(f.item_id, f.quantity, f.price) for f in post.buys])
        self.assertTrue(json.loads((root / "last-read.json").read_text())["trades"])
        self.assertEqual({"at", "ok", "reason", "why", "trades"}, set(json.loads((root / "last-read.json").read_text())))
        self.assertEqual(before, sorted((str(p), p.stat().st_mtime_ns) for p in archive.rglob("*")))
        self.assertTrue(own_reads.words(own_reads.read_last(root)).startswith(
            " · this PC reads your account itself, last at "))

    def test_a_read_that_fails_says_the_apis_words(self) -> None:
        said = self.reads(key=WRONG).tick(self.T0)
        self.assertEqual((False, "Invalid access token"), (said["ok"], said["reason"]))
        clause = own_reads.words(said)
        self.assertTrue(clause.startswith(" · the account could not be read at "), clause)
        self.assertTrue(clause.endswith(": Invalid access token"), clause)

    def test_its_old_days_go_through_the_diets_guard(self) -> None:
        reads = self.reads()
        root = reads.root
        for kind in ("holdings", "account"):
            for day in ("2026-09-01", "2026-09-20"):
                folder = root / kind / day
                folder.mkdir(parents=True)
                (folder / "000000-x.jsonl.gz").write_bytes(b"x")
        self.assertEqual(["holdings/2026-09-01", "account/2026-09-01"], reads.clear_old_days(self.T0))
        self.assertTrue((root / "holdings" / "2026-09-20").is_dir())

    def test_the_reads_are_refused_under_the_archive_it_reads(self) -> None:
        raw = paths_inside(self.root)
        raw["storage"]["state_directory"] = str(Path(raw["storage"]["directory"]) / "state")
        raw.update({"api_key": None, "api": {"base_url": f"http://127.0.0.1:{self.api.server_address[1]}"}})
        self.config.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        self.settings = load_settings(str(self.config))
        said = self.reads().tick(self.T0)
        self.assertFalse(said["ok"])
        self.assertIn("inside the archive this PC reads", said["reason"])
        self.assertEqual([], ScratchApi.asked)


def a_read(folder: Path, when: _dt.datetime, count: int, name: str) -> None:
    day = folder / when.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    with gzip.open(day / f"{when:%H%M%S}-{name}.jsonl.gz", "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"started_at": when.isoformat()}}) + "\n")
        out.write(json.dumps({"item_id": 100, "count": count, "location": "bank"}) + "\n")
        out.write(json.dumps({"_compass_end": {"complete": True, "records": 1}}) + "\n")


class TheJudgeReadsBothRoadsTests(unittest.TestCase):
    AT = _dt.datetime.fromisoformat("2026-09-14T06:00:00+00:00")

    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive" / "market" / "holdings"
        self.own = self.root / "state" / "own-reads" / "CHINO-DESKTOP"

    def judged(self):  # noqa: ANN201
        holdings = Holdings.over(self.root / "archive", ["2026-09-14"], own=self.own)
        return classify(an_event(), holdings=holdings)

    def test_an_own_read_alone_confirms_it(self) -> None:
        a_read(self.archive, self.AT - _dt.timedelta(minutes=4), 12, "rec")
        a_read(self.own / "holdings", self.AT + _dt.timedelta(minutes=1), 13, "own")
        said = self.judged()
        self.assertTrue(said.confirmed, said)
        newest = Holdings.newest(self.root / "archive", own=self.own)
        self.assertEqual(13, newest.before(100, self.AT + _dt.timedelta(minutes=2)),
                         "the newest read of either road, by time")

    def test_two_reads_younger_than_five_minutes_never_give_up(self) -> None:
        a_read(self.archive, self.AT - _dt.timedelta(minutes=4), 12, "rec")
        a_read(self.own / "holdings", self.AT + _dt.timedelta(minutes=1), 12, "own1")
        a_read(self.own / "holdings", self.AT + _dt.timedelta(minutes=4, seconds=59), 12, "own2")
        self.assertEqual(NOT_YET, self.judged().waiting)

    def test_two_reads_five_minutes_old_do(self) -> None:
        a_read(self.archive, self.AT - _dt.timedelta(minutes=4), 12, "rec")
        a_read(self.own / "holdings", self.AT + _dt.timedelta(minutes=1), 12, "own1")
        a_read(self.own / "holdings", self.AT + _dt.timedelta(minutes=5), 12, "own2")
        a_read(self.archive, self.AT + _dt.timedelta(minutes=6), 12, "rec2")
        self.assertEqual(NOT_IN_THE_READS.format(when=an_event().local_time()), self.judged().waiting)

    def test_the_roads_are_merged_by_time_whatever_the_names(self) -> None:
        a_read(self.own / "holdings", self.AT - _dt.timedelta(minutes=9), 12, "zzzz")
        a_read(self.archive, self.AT - _dt.timedelta(minutes=2), 11, "aaaa")
        holdings = Holdings.over(self.root / "archive", ["2026-09-14"], own=self.own)
        self.assertEqual(11, holdings.before(100, self.AT), "the later read, not the later name")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
