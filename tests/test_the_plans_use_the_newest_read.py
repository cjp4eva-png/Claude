"""The plans use the newest read from any PC (block 53, section 3).

A viewer's plans were built from the holdings DEDICATED-PC's recorder reads every ten minutes and publishes, which the
viewer copies about every minute (AccountState.load(settings.storage.directory): the archive alone); a PC's own reads
(the drops' own reads since block 18, the Refresh control's since section 2) went into state/own-reads/<PC>, which no
plan read.  Now a window builds its plans from the NEWEST holdings read it can see - its own PC's or the published one,
whichever is later by its read time - one list in time order, carried forward and filled in as a recorder read is, and
the Projects screen's account line says which and when: "your account as read on CHINO-DESKTOP at 22:41" / "as read on
DEDICATED-PC at 22:30, published 22:31".
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.account import AccountState, snapshot_time

from tests.compass_support import temp_root
from tests.every_pc_support import T0, a_snapshot, a_viewer_window, hhmm, holdings, named

UTC = _dt.timezone.utc


class TheNewestReadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive"
        self.own = self.root / "state" / "own-reads" / "CHINO-DESKTOP"

    def test_its_own_read_newer_than_the_published_one_is_what_the_plans_use(self) -> None:
        a_snapshot(self.archive / "market" / "holdings", T0, holdings(12), name="rec")
        a_snapshot(self.own / "holdings", T0 + _dt.timedelta(minutes=11), holdings(13) +
                   [{"item_id": 200, "count": 1, "location": "bank"}], name="own", machine="CHINO-DESKTOP")
        account = AccountState.load(self.archive, own=self.own)
        self.assertEqual(13, account.owned(100))
        self.assertEqual(1, account.owned(200), "a holding only in its own read shows")
        self.assertTrue(account.holdings_own)
        self.assertEqual("CHINO-DESKTOP", account.holdings_read_on)
        self.assertEqual((T0 + _dt.timedelta(minutes=11)).isoformat(), account.holdings_at)

    def test_the_published_one_newer_is_what_the_plans_use(self) -> None:
        a_snapshot(self.own / "holdings", T0, holdings(13) + [{"item_id": 200, "count": 1, "location": "bank"}],
                   name="own", machine="CHINO-DESKTOP")
        a_snapshot(self.archive / "market" / "holdings", T0 + _dt.timedelta(minutes=1), holdings(12), name="rec")
        account = AccountState.load(self.archive, own=self.own)
        self.assertEqual(12, account.owned(100))
        self.assertEqual(0, account.owned(200))
        self.assertFalse(account.holdings_own)
        self.assertEqual("", account.holdings_read_on, "the recorder's read does not name itself")

    def test_across_days_by_the_read_time(self) -> None:
        a_snapshot(self.archive / "market" / "holdings", _dt.datetime(2026, 10, 7, 23, 59, tzinfo=UTC), holdings(12),
                   name="rec")
        a_snapshot(self.own / "holdings", _dt.datetime(2026, 10, 8, 0, 5, tzinfo=UTC), holdings(14), name="own",
                   machine="CHINO-DESKTOP")
        self.assertEqual(14, AccountState.load(self.archive, own=self.own).owned(100))

    def test_what_its_own_read_does_not_ask_is_carried_from_the_published_reads(self) -> None:
        a_snapshot(self.archive / "market" / "account", T0, [
            {"kind": "area", "area": "skins", "observed": True}, {"kind": "skins", "value": [7, 8]},
            {"kind": "area", "area": "wallet", "observed": True}, {"kind": "wallet", "value": [{"id": 1, "value": 10}]}],
            name="rec")
        a_snapshot(self.own / "account", T0 + _dt.timedelta(minutes=12), [
            {"kind": "area", "area": "wallet", "observed": True}, {"kind": "wallet", "value": [{"id": 1, "value": 99}]}],
            name="own", machine="CHINO-DESKTOP")
        account = AccountState.load(self.archive, own=self.own)
        self.assertEqual(99, account.wallet[1], "the wallet of its own, newer read")
        self.assertEqual({7, 8}, account.skins, "the skins of the published read, which its own does not ask")

    def test_no_own_reads_is_the_archive_alone(self) -> None:
        a_snapshot(self.archive / "market" / "holdings", T0, holdings(12), name="rec")
        self.assertEqual(12, AccountState.load(self.archive).owned(100))
        self.assertEqual(12, AccountState.load(self.archive, own=self.own).owned(100), "no folder: nothing more")

    def test_a_snapshots_time_from_its_name(self) -> None:
        path = a_snapshot(self.archive / "market" / "holdings", T0, holdings(1), name="rec")
        self.assertEqual(T0, snapshot_time(path))
        self.assertIsNone(snapshot_time(Path("x/not-a-day/abc.jsonl.gz")))


class TheWindowTests(unittest.TestCase):
    """A window on a PC that only views: the newest of its own read and the published one, and the line."""

    def setUp(self) -> None:
        named(self)
        self.app = a_viewer_window(self, temp_root(), key=None)
        self.archive = Path(self.app.settings.storage.directory)
        self.own = Path(self.app.settings.storage.state_directory) / "own-reads" / "CHINO-DESKTOP"
        self.now = _dt.datetime.now(tz=UTC).replace(microsecond=0)

    def publish(self, at: _dt.datetime, count: int) -> None:
        from compass.publish import PUBLISHED_FILENAME

        a_snapshot(self.archive / "market" / "holdings", at, holdings(count), name="rec")
        (Path(self.app.settings.storage.published_directory) / PUBLISHED_FILENAME).write_text(json.dumps({
            "written_at": (at + _dt.timedelta(minutes=1)).isoformat(),
            "parts": {"archive": {"machine": "DEDICATED-PC",
                                  "published_at": (at + _dt.timedelta(minutes=1)).isoformat()}}}), encoding="utf-8")

    def test_the_published_read_older_than_its_own_the_plans_from_its_own(self) -> None:
        self.publish(self.now - _dt.timedelta(minutes=20), 2)
        a_snapshot(self.own / "holdings", self.now - _dt.timedelta(minutes=4),
                   holdings(7) + [{"item_id": 200, "count": 1, "location": "bank"}], name="own",
                   machine="CHINO-DESKTOP")
        self.app._take_the_account()
        self.assertEqual((7, 1), (self.app.graph.account.owned(100), self.app.graph.account.owned(200)))
        line = self.app.account_read(self.now)["line"]
        self.assertTrue(line.startswith(f"your account as read on CHINO-DESKTOP at "
                                        f"{hhmm(self.now - _dt.timedelta(minutes=4))}"), line)
        self.assertNotIn("published", line)

    def test_the_published_read_newer_the_plans_from_it(self) -> None:
        a_snapshot(self.own / "holdings", self.now - _dt.timedelta(minutes=9), holdings(7), name="own",
                   machine="CHINO-DESKTOP")
        self.publish(self.now - _dt.timedelta(minutes=3), 3)
        self.app._take_the_account()
        self.assertEqual(3, self.app.graph.account.owned(100))
        line = self.app.account_read(self.now)["line"]
        read = self.now - _dt.timedelta(minutes=3)
        self.assertTrue(line.startswith(f"your account as read on DEDICATED-PC at {hhmm(read)}, published "
                                        f"{hhmm(read + _dt.timedelta(minutes=1))}"), line)

    def test_an_own_read_landing_is_taken_at_once(self) -> None:
        self.publish(self.now - _dt.timedelta(minutes=20), 2)
        self.app._take_the_account()
        self.assertEqual(2, self.app.graph.account.owned(100))
        a_snapshot(self.own / "holdings", self.now, holdings(9), name="own", machine="CHINO-DESKTOP")
        self.app._own_read_landed()
        self.assertEqual(9, self.app.graph.account.owned(100))


if __name__ == "__main__":
    unittest.main()
