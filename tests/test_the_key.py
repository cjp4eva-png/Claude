"""(C12.5) The key.

Audit B, 16 September, against a stand-in that answered exactly as the API does:
a made-up key (401 "Invalid access token") made the account job try sixteen
areas five times each, and the prices sweep due at 09:43:42 started at 09:46:53;
the key line said "suspect" for thirty-three minutes; a valid-looking wrong key
(400 "invalid key") read "API key healthy"; and the health cell and the checklist
said "read just now" over a read that got nothing, or no read at all.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from typing import Any
from unittest import mock

from gw2api.testing import Stub

from compass import health
from compass.account import AccountState
from compass.processes import Running
from compass.screens import command as command_screen

from tests.test_market import MarketBase

ACCOUNT_PATHS = ("/v2/account", "/v2/characters", "/v2/tokeninfo", "/v2/commerce/transactions")


class Rejecting:
    """The API refusing the key on every call that needs one, until told otherwise."""

    def __init__(self, transport: Any, status: int = 401, text: str = "Invalid access token") -> None:
        self.transport = transport
        self.real = transport.request
        self.status, self.text = status, text
        self.on = True
        transport.request = self                        # type: ignore[method-assign]

    def __call__(self, method: str, url: str, **kw: Any) -> Any:
        if self.on and any(path in url for path in ACCOUNT_PATHS):
            self.transport.calls.append(__import__("gw2api.testing", fromlist=["RecordedCall"]).RecordedCall(
                method, url, kw.get("headers") or {}, url, {}))
            return Stub(status=self.status, body={"text": self.text}).to_response(url)
        return self.real(method, url, **kw)


class TheAccountJobNeverHoldsThePricesBackTests(MarketBase):
    def test_a_rejected_key_costs_one_try_per_area_and_the_sweep_keeps_its_time(self) -> None:
        recorder = self.recorder()
        Rejecting(self.transport)
        started = self.clock.monotonic()
        runs = recorder.run_once()
        names = [r.name for r in runs]
        self.assertIn("account", names)
        self.assertIn("prices", names)
        account = next(r for r in runs if r.name == "account")
        prices = next(r for r in runs if r.name == "prices")
        self.assertIsNotNone(account.error, "a read that got nothing is a failed read")
        waited = (_dt.datetime.fromisoformat(prices.started_at)
                  - _dt.datetime.fromisoformat(account.started_at)).total_seconds()
        self.assertLess(waited, 5.0, f"the prices sweep waited {waited:.0f} s behind the account job")
        self.assertLess(self.clock.monotonic() - started, 10.0, "no backoff ladder behind a rejected key")
        recipes = [c for c in self.transport.calls if "account/recipes" in c.url]
        self.assertEqual(1, len(recipes), "one try per area")


class TheKeyLineTests(MarketBase):
    def words(self, recorder: Any) -> str:
        return recorder.health_payload()["api_key_words"]

    def test_a_made_up_key_is_suspect_for_one_cycle_and_then_rejected(self) -> None:
        recorder = self.recorder()
        rejecting = Rejecting(self.transport)
        recorder.run_once()
        said = self.words(recorder)
        self.assertRegex(said, r"^API key suspect since \d\d:\d\d \(the API said: invalid access token\)$")
        self.clock.advance(seconds=31 * 60)
        recorder.run_once()
        said = self.words(recorder)
        self.assertRegex(said, r"^API key rejected since \d\d:\d\d \(the API said: invalid access token\)$")
        # The API starts accepting it again, without a restart.
        rejecting.on = False
        self.clock.advance(seconds=31 * 60)
        recorder.run_once()
        self.assertEqual("API key healthy", self.words(recorder))

    def test_a_valid_looking_wrong_key_is_rejected_at_once(self) -> None:
        recorder = self.recorder()
        Rejecting(self.transport, status=400, text="invalid key")
        recorder.run_once()
        self.assertRegex(self.words(recorder), r"^API key rejected since \d\d:\d\d \(the API said: invalid key\)$")

    def test_no_key_says_so(self) -> None:
        from tests.support import make_client

        self.client, _, self.clock = make_client(api_key=None, transport=self.transport, build_id=None)
        recorder = self.recorder()
        self.assertEqual("no API key set", self.words(recorder))


class TheReadWordsTests(MarketBase):
    def cell(self, recorder: Any) -> dict:
        recorder.write_health()
        now = recorder.clock.now()
        return {c.key: c.to_dict() for c in health._data_cells(self.settings, now)}["account"]

    def test_a_failed_read_never_reads_just_now(self) -> None:
        recorder = self.recorder()
        Rejecting(self.transport)
        recorder.run_once()
        cell = self.cell(recorder)
        self.assertNotEqual("just now", cell["value"])
        self.assertIn("account read failed at ", cell["detail"])
        self.assertTrue(cell["problem"])
        account = AccountState.load(self.settings.storage.directory)
        self.assertTrue(account.account_failed.startswith("account read failed at "), account.account_failed)
        subline = command_screen.checklist(account, None, __import__("compass.projects", fromlist=["ProjectStore"])
                                           .ProjectStore(), {}, now=recorder.clock.now())["subline"]
        self.assertNotIn("read just now", subline)
        self.assertIn("account read failed at ", subline)

    def test_a_read_skipped_for_want_of_a_key_says_no_key(self) -> None:
        from tests.support import make_client

        self.client, _, self.clock = make_client(api_key=None, transport=self.transport, build_id=None)
        recorder = self.recorder()
        recorder.run_once()
        cell = self.cell(recorder)
        self.assertEqual("never", cell["value"])
        self.assertTrue(cell["detail"].startswith("no key; not read"), cell["detail"])
        account = AccountState()
        account.not_read_for_want_of_a_key = True        # type: ignore[attr-defined]
        subline = command_screen.checklist(account, None, __import__("compass.projects", fromlist=["ProjectStore"])
                                           .ProjectStore(), {}, now=recorder.clock.now())["subline"]
        self.assertTrue(subline.endswith("no key; not read"), subline)

    def test_a_good_read_after_a_failed_one_heals_both(self) -> None:
        recorder = self.recorder()
        rejecting = Rejecting(self.transport)
        recorder.run_once()
        rejecting.on = False
        self.clock.advance(seconds=31 * 60)
        recorder.run_once()
        cell = self.cell(recorder)
        self.assertEqual("just now", cell["value"])
        self.assertNotIn("failed", cell["detail"])
        self.assertEqual("", AccountState.load(self.settings.storage.directory).account_failed)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
