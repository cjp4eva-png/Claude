"""A holding is never nought because one read failed (block 14, section 2; list item 77).

His recorder's log, 21 September: account/materials was read at 01:52:05; at
02:02:42 the API answered "ErrTimeout" as an HTTP 400; the next read, 02:12:07,
was fine.  For those ten minutes his plan rows said "material storage not
recorded since 01:52" AND counted his material storage as nothing: holdings fell
to 0 on several rows.  ``_load_holdings`` folded only the newest snapshot, and a
failed area has no rows in it.

Now (a) a holdings area whose newest read FAILED takes its rows from the newest
snapshot in which it was read, and the words say so: "material storage as of
01:52 (the read at 02:02 failed)"; and (b) the API's own time-out, a 400 with the
text ErrTimeout, is retried like a 5xx - a 400 without it is still the caller's
fault.
"""

from __future__ import annotations

import datetime as _dt
import json
import random
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from gw2api import BadRequestError, Config, GW2Client, InMemoryGapStore, ManualClock, RetryConfig
from gw2api.retry import BackoffPolicy, Outcome, classify
from gw2api.testing import Stub
from gw2api.transport import UrllibTransport

from compass.account import AccountState
from compass.archive import SnapshotWriter
from compass.holdings import area_row

from tests.compass_support import temp_root
from tests.support import make_client, price_body

#: Three reads ten minutes apart, as on 21 September: read, failed, read.
READ_1 = _dt.datetime(2026, 9, 21, 5, 52, 5, tzinfo=_dt.timezone.utc)      # 01:52 EDT
FAILED = _dt.datetime(2026, 9, 21, 6, 2, 42, tzinfo=_dt.timezone.utc)      # 02:02 EDT
READ_2 = _dt.datetime(2026, 9, 21, 6, 12, 7, tzinfo=_dt.timezone.utc)      # 02:12 EDT

ECTO, CLOVER = 19721, 19675


def a_snapshot(root: Path, when: _dt.datetime, *, run: str, materials: dict[int, int] | None,
               bank: dict[int, int] | None = None, bags: dict[str, dict[int, int]] | None = None,
               characters_read: bool = True) -> None:
    """One holdings snapshot.  ``materials`` None: the material storage read failed."""
    writer = SnapshotWriter.start(root / "archive" / "market", "holdings", run * 32, when)
    writer.write_header({"kind": "holdings", "started_at": when.isoformat()})
    rows: list[dict[str, Any]] = []
    for item_id, count in (materials or {}).items():
        rows.append({"item_id": item_id, "count": count, "location": "materials"})
    rows.append(area_row("materials", materials is not None,
                         None if materials is not None else "bad request - fix the caller, do not retry: ErrTimeout"))
    for item_id, count in (bank or {}).items():
        rows.append({"item_id": item_id, "count": count, "location": "bank"})
    rows.append(area_row("bank", True))
    rows.append(area_row("shared", True))
    if characters_read:
        rows.append(area_row("characters", True))
        for name, held in (bags or {}).items():
            for item_id, count in held.items():
                rows.append({"item_id": item_id, "count": count, "location": "character", "character": name})
            rows.append(area_row(f"character:{name}", True))
    else:
        rows.append(area_row("characters", False, "ErrTimeout"))
    writer.write_rows(rows)
    writer.finish({"records": len(rows), "problems": [] if materials is not None else ["material storage: ErrTimeout"]})


def clock(stamp: _dt.datetime) -> str:
    return f"{stamp.astimezone():%H:%M}"


class AFailedMaterialsReadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        a_snapshot(self.root, READ_1, run="a", materials={ECTO: 250, CLOVER: 40}, bank={ECTO: 6})

    def test_the_failed_read_newest_keeps_the_first_reads_count_and_says_so(self) -> None:
        a_snapshot(self.root, FAILED, run="b", materials=None, bank={ECTO: 6})
        state = AccountState.load(self.root / "archive")
        self.assertEqual(256, state.owned(ECTO), "material storage was counted as nothing")
        self.assertEqual(40, state.owned(CLOVER))
        self.assertEqual({"materials": 250, "bank": 6}, state.holdings[ECTO].by_location)
        said = state.holdings_note(ECTO)
        self.assertEqual(f"you have 256 (materials 250, bank 6); material storage as of {clock(READ_1)} "
                         f"(the read at {clock(FAILED)} failed)", said)
        self.assertEqual(f"material storage as of {clock(READ_1)} (the read at {clock(FAILED)} failed)",
                         state.not_recorded("materials", "material storage"))
        self.said = said                                           # for the report

    def test_with_the_third_read_newest_its_own_count_stands(self) -> None:
        a_snapshot(self.root, FAILED, run="b", materials=None, bank={ECTO: 6})
        a_snapshot(self.root, READ_2, run="c", materials={ECTO: 244, CLOVER: 41}, bank={ECTO: 6})
        state = AccountState.load(self.root / "archive")
        self.assertEqual(250, state.owned(ECTO))
        self.assertEqual(41, state.owned(CLOVER))
        self.assertEqual("you have 250 (materials 244, bank 6)", state.holdings_note(ECTO))
        self.assertEqual({}, state.carried)

    def test_a_count_is_never_lowered_by_a_failed_read_even_to_a_thing_only_there(self) -> None:
        a_snapshot(self.root, FAILED, run="b", materials=None)
        state = AccountState.load(self.root / "archive")
        self.assertEqual(40, state.owned(CLOVER))

    def test_an_area_never_read_stays_as_it_is_today(self) -> None:
        root = temp_root()
        a_snapshot(root, FAILED, run="b", materials=None, bank={ECTO: 6})
        state = AccountState.load(root / "archive")
        self.assertEqual(6, state.owned(ECTO))
        self.assertEqual({}, state.carried)
        self.assertEqual("you have 6 (bank 6); material storage never recorded", state.holdings_note(ECTO))


class AFailedCharactersReadTests(unittest.TestCase):
    def test_every_characters_bags_are_the_last_reads_when_the_whole_read_failed(self) -> None:
        root = temp_root()
        a_snapshot(root, READ_1, run="a", materials={ECTO: 250},
                   bags={"Babyrasta": {ECTO: 3}, "Anfissureal": {CLOVER: 2}})
        a_snapshot(root, FAILED, run="b", materials={ECTO: 250}, characters_read=False)
        state = AccountState.load(root / "archive")
        self.assertEqual(253, state.owned(ECTO))
        self.assertEqual(2, state.owned(CLOVER))
        self.assertIn(f"character bags as of {clock(READ_1)} (the read at {clock(FAILED)} failed)",
                      state.holdings_note(ECTO))

    def test_one_character_the_read_refused_says_the_same_words(self) -> None:
        root = temp_root()
        a_snapshot(root, READ_1, run="a", materials={ECTO: 250}, bags={"Babyrasta": {ECTO: 3}})
        writer = SnapshotWriter.start(root / "archive" / "market", "holdings", "b" * 32, FAILED)
        writer.write_header({"kind": "holdings", "started_at": FAILED.isoformat()})
        rows = [{"item_id": ECTO, "count": 250, "location": "materials"}, area_row("materials", True),
                area_row("bank", True), area_row("shared", True), area_row("characters", True),
                area_row("character:Babyrasta", False, "did not come back")]
        writer.write_rows(rows)
        writer.finish({"records": len(rows), "problems": []})
        state = AccountState.load(root / "archive")
        self.assertEqual(253, state.owned(ECTO))
        self.assertIn(f"bags of Babyrasta as of {clock(READ_1)} (the read at {clock(FAILED)} failed)",
                      state.holdings_note(ECTO))


class TheApisOwnTimeOutIsItsFaultTests(unittest.TestCase):
    """A 400 with the text ErrTimeout is retried like a 5xx; a plain 400 is not."""

    def test_classified_as_a_retry_and_a_plain_400_still_as_the_callers_fault(self) -> None:
        self.assertEqual(Outcome.RETRY, classify(status=400, body={"text": "ErrTimeout"}).outcome)
        self.assertEqual(Outcome.RETRY, classify(status=400, body=b'{"text":"ErrTimeout"}').outcome)
        self.assertEqual(Outcome.FATAL, classify(status=400, body={"text": "invalid id list"}).outcome)
        self.assertEqual(Outcome.FATAL, classify(status=400).outcome)

    def test_it_lands_on_the_second_try(self) -> None:
        client, transport, _ = make_client()
        transport.queue("commerce/prices", [Stub(status=400, body={"text": "ErrTimeout"}),
                                            Stub(status=200, body=price_body([1]))])
        result = client.get_ids("commerce/prices", [1])
        self.assertEqual(1, len(result.records))
        self.assertEqual(2, len(transport.calls_to("commerce/prices")))
        self.assertEqual([], client.gaps.open_gaps("commerce/prices"))


class _TestServer(BaseHTTPRequestHandler):
    """A local stand-in for the API: each path answers from its own queue."""

    answers: dict[str, list[tuple[int, Any]]] = {}
    asked: list[str] = []

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        path = self.path.split("?", 1)[0]
        type(self).asked.append(path)
        queue = type(self).answers.get(path) or [(404, {"text": "no such endpoint"})]
        status, body = queue.pop(0) if len(queue) > 1 else queue[0]
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args: Any) -> None:  # noqa: D401 - quiet
        pass


class OnATestServerTests(unittest.TestCase):
    """The real transport against a local server, as the recorder meets the API."""

    def setUp(self) -> None:
        _TestServer.asked = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _TestServer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        config = Config(base_url=base, retry=RetryConfig(max_attempts=5, jitter=False))
        self.client = GW2Client(api_key=None, config=config, transport=UrllibTransport(), clock=ManualClock(),
                                gap_store=InMemoryGapStore(), backoff=BackoffPolicy(config.retry, rng=random.Random(1)))

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def answer(self, *answers: tuple[int, Any]) -> None:
        _TestServer.answers = {"/v2/build": [(200, {"id": 170000})],
                               "/v2/commerce/prices": list(answers)}

    def test_an_errtimeout_is_retried_and_lands_on_the_second_try(self) -> None:
        self.answer((400, {"text": "ErrTimeout"}), (200, price_body([1])))
        result = self.client.get_ids("commerce/prices", [1])
        self.assertEqual(1, len(result.records))
        self.assertEqual(2, _TestServer.asked.count("/v2/commerce/prices"))

    def test_a_plain_400_is_not_retried(self) -> None:
        self.answer((400, {"text": "invalid id list"}), (200, price_body([1])))
        with self.assertRaises(BadRequestError):
            self.client.fetch("commerce/prices", ids=[1])
        self.assertEqual(1, _TestServer.asked.count("/v2/commerce/prices"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
