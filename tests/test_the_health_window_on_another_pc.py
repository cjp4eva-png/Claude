"""(Step 6, block 1, section 3) The health window on another PC, and the first PC seeing it.

On a viewer the health window shows its own window's row, DEDICATED-PC's programs
as they were published (never another machine's pid read as this one's: audit B
finding 29), and a line for reading from the NAS; it writes the one file a viewer
writes under the mirror, so DEDICATED-PC's health window shows a row per other PC.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health, nas
from compass.processes import MACHINE_NAME_ENV, machine_name

from tests.test_the_viewer import AMirror


def _hm(stamp: _dt.datetime) -> str:
    return stamp.astimezone().strftime("%H:%M")


class TheViewersPageTests(AMirror):
    def setUp(self) -> None:
        super().setUp()
        health._LAST.clear()
        health._LAST_GOOD.clear()
        health._PEER_WRITTEN.clear()
        self.now = _dt.datetime.now(tz=_dt.timezone.utc)
        self.published_state = self.mirror / "state"
        for rel, stamp_key in ((("market", "market-health.json"), "checked_at"), (("gw2app", "health.json"), "written_at"),
                               (("refresh", "health.json"), "written_at")):
            path = self.published_state.joinpath(*rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({stamp_key: (self.now - _dt.timedelta(minutes=1)).isoformat(), "jobs": {},
                                        "started_at": (self.now - _dt.timedelta(hours=2)).isoformat()}),
                            encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {MACHINE_NAME_ENV: "CHINO-DESKTOP"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        super().tearDown()

    def page(self) -> dict:
        with mock.patch.object(health, "look_at", side_effect=AssertionError("another machine's pid is never looked at")), \
             mock.patch.object(health, "nas_backups", lambda *a, **k: ({}, "")), \
             mock.patch.object(health, "task_info", lambda name: {}):
            return health._build(self.settings, self.now)

    def test_its_own_window_dedicated_pc_s_programs_as_published_and_no_door(self) -> None:
        page = self.page()
        names = [row["name"] for row in page["programs"]]
        self.assertEqual(["Compass window on CHINO-DESKTOP", "Market recorder on DEDICATED-PC",
                          "gw2.app puller on DEDICATED-PC", "Refresh job on DEDICATED-PC"], names)
        published = _hm(self.now - _dt.timedelta(minutes=1))
        for row in page["programs"][1:]:
            self.assertEqual(f"published {published}", row["notes"][0], row)
        reading = {c["key"]: c for c in page["data"]}["reading"]
        self.assertEqual((f"Reading from the NAS: published {published} by DEDICATED-PC", False),
                         (reading["value"], reading["problem"]))
        self.assertNotIn("published", {c["key"] for c in page["data"]})

    def test_dedicated_pc_silent_for_fifteen_minutes_is_red(self) -> None:
        old = self.now - _dt.timedelta(minutes=16)
        for rel in (("market", "market-health.json"), ("gw2app", "health.json"), ("refresh", "health.json")):
            path = self.published_state.joinpath(*rel)
            said = json.loads(path.read_text(encoding="utf-8"))
            said["checked_at" if "market" in rel else "written_at"] = old.isoformat()
            path.write_text(json.dumps(said), encoding="utf-8")
        reading = {c["key"]: c for c in self.page()["data"]}["reading"]
        self.assertEqual((f"DEDICATED-PC has not published since {_hm(old)}", True), (reading["value"], reading["problem"]))

    def test_a_nas_that_does_not_answer_is_red_within_five_seconds(self) -> None:
        self.page()                                               # a page built while it answered
        real = nas.look

        def a_share_that_hangs(path, what=None, *, seconds=None):  # noqa: ANN001
            return real(path, lambda p: time.sleep(3), seconds=0.3)

        with mock.patch.object(nas, "is_remote", return_value=True), \
             mock.patch.object(nas, "look", side_effect=a_share_that_hangs):
            started = time.monotonic()
            page = self.page()
            self.assertLess(time.monotonic() - started, 5.0)
        reading = {c["key"]: c for c in page["data"]}["reading"]
        self.assertTrue(reading["problem"])
        self.assertTrue(reading["value"].startswith("the NAS is not answering since "), reading["value"])
        self.assertIn("showing what was published at", reading["value"])

    def test_it_writes_its_peer_file_once_a_minute_and_dedicated_pc_shows_the_row(self) -> None:
        self.page()
        peer = self.mirror / "peers" / "CHINO-DESKTOP" / "health.json"
        said = json.loads(peer.read_text(encoding="utf-8"))
        self.assertEqual("CHINO-DESKTOP", said["machine"])
        before = peer.stat().st_mtime_ns
        self.page()
        self.assertEqual(before, peer.stat().st_mtime_ns, "once a minute, not every page")
        self.env.stop()
        try:
            with mock.patch.dict(os.environ, {MACHINE_NAME_ENV: "DEDICATED-PC"}):
                rows = {r.key: r for r in health._peer_rows(self.producer, self.now)}
                row = rows["peer-CHINO-DESKTOP"]
                self.assertEqual(("CHINO-DESKTOP window", "alive"), (row.name, row.chip.word))
                self.assertEqual(f"alive, read the mirror at {_hm(self.now)}", row.saying)
                later = self.now + _dt.timedelta(minutes=10)
                row = {r.key: r for r in health._peer_rows(self.producer, later)}["peer-CHINO-DESKTOP"]
                self.assertEqual(("not heard from", f"not heard from since {_hm(self.now)}"), (row.chip.word, row.saying))
                self.assertFalse(row.problem, "a PC switched off is not a fault")
        finally:
            self.env.start()

    def test_the_viewer_writes_nothing_else_under_the_mirror(self) -> None:
        from tests.test_the_viewer import listing

        before = listing(self.mirror)
        self.page()
        after = listing(self.mirror)
        self.assertEqual(["peers/CHINO-DESKTOP/health.json"], sorted(set(after) - set(before)))
        self.assertEqual({k: v for k, v in before.items()}, {k: after[k] for k in before})


class TheMachineNameTests(unittest.TestCase):
    def test_a_second_window_on_the_same_pc_can_carry_its_own_name(self) -> None:
        with mock.patch.dict(os.environ, {MACHINE_NAME_ENV: "SCRATCH-VIEWER"}):
            self.assertEqual("SCRATCH-VIEWER", machine_name())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
