"""(C12.4) The position feed, under abuse.

Audit B, 16 September, on scratch ports: a packet whose map id was "Lion's Arch"
ended the listener thread for good; NaN made latest.json a file no JSON reader
takes; any machine could replace his position; a held port was said once, left
the row green and was never tried again; a stale "could not write" sentence
stayed after writes recovered; ages read "34563 s ago"; a cut latest.json read
"no position received yet".
"""

from __future__ import annotations

import datetime as _dt
import json
import socket
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health
from compass.maps import maps_on_disk
from compass.maps import position as feed
from compass.maps.places import map_named
from compass.processes import Running
from compass.screens import map as screen

from tests.compass_support import temp_root
from tests.test_map_places import BAVA, a_folder
from tests.test_the_position_feed import NOW, a_packet


def raw(payload: object) -> bytes:
    return json.dumps(payload).encode("utf-8")


class WhatArrivesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.clock = {"now": NOW}
        self.ear = feed.Listener(self.state, now=lambda: self.clock["now"])

    def latest_is_json(self) -> dict:
        return json.loads(feed.path_of(self.state).read_text(encoding="utf-8"))

    def test_the_audit_s_packets_one_by_one(self) -> None:
        self.assertIsNotNone(self.ear.take(raw(a_packet())))
        for bad in (b"{not json", raw(a_packet(map_id="Lion's Arch")), raw([a_packet()]),
                    b'{"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574, "x": NaN, "z": 1.0}',
                    b'{"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574, "x": 1.0, "z": Infinity}',
                    raw({k: v for k, v in a_packet().items() if k != "machine"}),
                    raw({k: v for k, v in a_packet().items() if k != "character"}),
                    raw({k: v for k, v in a_packet().items() if k != "map_id"})):
            self.assertIsNone(self.ear.take(bad), bad)
            self.assertEqual("Babyrasta", self.latest_is_json()["position"]["character"])
        self.assertEqual(8, self.ear.dropped)
        self.assertEqual(f"dropped 8 unreadable packets since {NOW.astimezone():%H:%M}", self.ear.dropped_words())
        kept = self.ear.take(raw(a_packet(map_id=999999)))
        self.assertEqual(999999, kept.map_id, "a map the reference does not know is kept")
        other = self.ear.take(raw(a_packet(machine="SOMEONE-ELSES-PC", character="Stranger")))
        self.assertEqual("SOMEONE-ELSES-PC", self.latest_is_json()["position"]["machine"],
                         "the machine's name travels with the position")
        self.assertEqual("Stranger", other.character)
        for line in feed.day_path(self.state, NOW).read_text(encoding="utf-8").splitlines():
            json.loads(line)

    def test_the_thread_outlives_anything_one_packet_does(self) -> None:
        ear = feed.Listener(self.state, port=0)
        calls = {"n": 0}

        def once() -> None:
            calls["n"] += 1
            if calls["n"] < 3:
                raise ValueError("invalid literal for int() with base 10: \"Lion's Arch\"")
            ear._stop.set()

        ear._sock = object()                            # type: ignore[assignment]
        ear.once = once                                 # type: ignore[method-assign]
        ear._run()
        self.assertEqual(3, calls["n"], "it went on reading after the error")

    def test_a_write_that_fails_is_said_and_the_next_one_that_works_takes_it_away(self) -> None:
        with mock.patch.object(feed, "keep_position", side_effect=PermissionError(5, "Access is denied")):
            self.assertIsNone(self.ear.take(raw(a_packet())))
        self.assertTrue(self.ear.problem.startswith("could not write the position down"), self.ear.problem)
        self.assertIsNotNone(self.ear.take(raw(a_packet())))
        self.assertIsNone(self.ear.problem)

    def test_a_cut_latest_json_names_the_last_good_packet(self) -> None:
        self.ear.take(raw(a_packet()))
        path = feed.path_of(self.state)
        path.write_text(path.read_text(encoding="utf-8")[:40], encoding="utf-8")
        position, problem = feed.read_latest_said(self.state)
        self.assertEqual("Babyrasta", position.character)
        self.assertEqual(f"the position file was unreadable; last good {NOW.astimezone():%H:%M}", problem)
        clause = feed.health_clause(position, "Bava Nisos", NOW, problem=problem)
        self.assertNotIn("none yet", clause)
        self.assertIn(problem, clause)
        maps_on_disk.cache_clear()
        found = map_named(a_folder(BAVA), "Bava Nisos")
        card = screen.position_card(None, found, NOW, problem=problem)
        self.assertEqual(problem, card["line"])
        self.assertNotEqual("no position received yet", card["line"])


class TheAgesTests(unittest.TestCase):
    def test_minutes_and_hours_never_seconds_above_a_minute(self) -> None:
        self.assertEqual("12 s ago", feed.ago_words(12))
        # The minutes round down (block 35, section 7c): 4 min 33 s is "4 min ago", never "5".
        self.assertEqual("4 min ago", feed.ago_words(273))
        self.assertEqual("10 h ago", feed.ago_words(34563))
        arrived = (NOW - _dt.timedelta(seconds=34563)).isoformat()
        where = feed.Position.from_payload(a_packet(), arrived_at=arrived)
        self.assertEqual("position: Babyrasta on Mistlock Sanctuary, from CHINO-DESKTOP, 10 h ago",
                         feed.health_clause(where, "Mistlock Sanctuary", NOW))
        stale = feed.Position.from_payload(a_packet(), arrived_at=(NOW - _dt.timedelta(seconds=90)).isoformat())
        maps_on_disk.cache_clear()
        found = map_named(a_folder(BAVA), "Bava Nisos")
        self.assertEqual("Babyrasta on Bava Nisos, from CHINO-DESKTOP · last seen 1 min ago",
                         screen.position_card(stale, found, NOW)["line"])


@unittest.skipUnless(sys.platform == "win32", "an exclusive hold on a port is how Windows refuses it")
class AHeldPortTests(unittest.TestCase):
    def test_red_while_held_and_listening_within_a_retry_of_its_release(self) -> None:
        held = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        held.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        held.bind(("", 0))
        port = held.getsockname()[1]
        ear = feed.Listener(temp_root() / "state", port=port, retry_seconds=0.2)
        try:
            self.assertFalse(ear.start())
            self.assertTrue(ear.port_held)
            self.assertTrue(ear.problem.startswith(f"position feed: port {port} is held by another program since "),
                            ear.problem)
            held.close()
            deadline = time.monotonic() + 5
            while ear.port_held and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(ear.port_held)
            self.assertIsNone(ear.problem)
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sender.sendto(raw(a_packet()), ("127.0.0.1", port))
            sender.close()
            deadline = time.monotonic() + 5
            while not ear.kept and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual(1, ear.kept, "a packet is heard after the port is freed")
        finally:
            ear.stop()
            held.close()

    def test_the_health_window_row_is_red_with_the_sentence(self) -> None:
        root = temp_root()
        from tests.compass_support import make_settings

        settings = make_settings(root)
        folder = Path(settings.storage.state_directory) / "market"
        folder.mkdir(parents=True)
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        said = "position feed: port 41326 is held by another program since 11:05"
        (folder / "market-health.json").write_text(json.dumps({
            "checked_at": now.isoformat(), "jobs": {"prices": {"interval_minutes": 5, "last": {}}},
            "position": {"clause": "position feed: none yet", "problem": said, "port_held": True}}),
            encoding="utf-8")
        (folder / "recorder.pid").write_text("TEST pid=1 run\n", encoding="utf-8")
        with mock.patch.object(health, "look_at", return_value=Running(1, now, 60.0)):
            row = health._recorder_row(settings, now).to_dict()
        self.assertEqual(("feed port held", "bad"), (row["chip"], row["tone"]))
        self.assertEqual(said, row["saying"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
