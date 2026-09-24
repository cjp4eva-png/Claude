"""The health window's drop cards (block 17, section 9; his yes of 23 September
20:5x).

The drop live feed section's three cards, in his order: "Listening to DRF" -
WORKING since when, the day's messages and the last one's time, or NOT
LISTENING with exactly "no DRF token in config.local.json", or UNREACHABLE
"since 20:12, trying again"; "Last drop" - the newest drop of Compass's own
record, which PCs heard it and the day's count of events; "The old archive" -
Black Box's count of drops and its last day, measured off the file, read-only.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import unittest
from unittest import mock

from compass import droprecord, health
from compass.everywhere import NO_DRF_PART, NO_DROP_HEARD

from tests.test_health_window import NOW, HealthBase, stamp


def clock(at: _dt.datetime, seconds: bool = False) -> str:
    return at.astimezone().strftime("%H:%M:%S" if seconds else "%H:%M")


SINCE = NOW - _dt.timedelta(minutes=28)
LAST = NOW - _dt.timedelta(minutes=3, seconds=17)


def listening(**over) -> dict:
    part = {"state": "listening", "reason": "", "since": SINCE.isoformat(), "messages_today": 1208,
            "last_message_at": LAST.isoformat(), "raw_path": "C:/state/drf/raw/DEDICATED-PC/2026-09-12.log",
            "machine": "DEDICATED-PC", "connections": 1, "problem": ""}
    part.update(over)
    return part


def a_line(at: _dt.datetime, machine: str, items: list, *, n: int) -> dict:
    at7 = at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond:06d}0+00:00"
    return {"kind": "drop", "key": f"drflive:{machine}:{n}", "drop_key": droprecord.drop_key("Babyrasta", at7, items, []),
            "at": at7, "character": "Babyrasta", "magic_find": 427, "items": items, "currencies": [],
            "container": None, "possibly_repeated": False, "map_id": None, "map_name": None, "position": None,
            "where_from": None, "seen_by": [machine], "machine": machine, "heard_at": at.isoformat()}


class CardTests(HealthBase):
    def cards(self) -> list[dict]:
        return self.picture()["drops"]

    def card(self, key: str) -> dict:
        return self.row(self.picture(), key)

    def write_record(self, lines: list[dict]) -> None:
        path = droprecord.record_path(self.settings.storage.state_directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as out:
            for line in lines:
                out.write(json.dumps(line) + "\n")


class TheThreeCardsTests(CardTests):
    def test_three_cards_in_his_order(self) -> None:
        self.write_recorder(drf=listening())
        self.assertEqual(["Listening to DRF", "Last drop", "The old archive"], [c["name"] for c in self.cards()])

    def test_black_boxs_two_jobs_are_no_longer_drawn(self) -> None:
        names = [c["name"] for c in self.cards()]
        self.assertNotIn("Backed up to the NAS", names)
        self.assertNotIn("Combined from every PC", names)


class ListeningTests(CardTests):
    def test_working(self) -> None:
        self.write_recorder(drf=listening())
        card = self.card("drf")
        self.assertEqual(("Listening to DRF", "working", False), (card["name"], card["chip"], card["problem"]))
        self.assertEqual(f"since {clock(SINCE)} · 1,208 messages today, the last at {clock(LAST, True)}",
                         card["saying"])
        self.assertEqual(["every message kept as it arrived in C:/state/drf/raw/DEDICATED-PC/2026-09-12.log"],
                         card["notes"])

    def test_not_listening_without_a_token(self) -> None:
        self.write_recorder(drf=listening(state="not listening", reason="no DRF token in config.local.json",
                                          messages_today=0, last_message_at=None))
        card = self.card("drf")
        self.assertEqual(("not listening", "no DRF token in config.local.json", True),
                         (card["chip"], card["saying"], card["problem"]))

    def test_unreachable(self) -> None:
        down = NOW - _dt.timedelta(minutes=39)
        self.write_recorder(drf=listening(state="unreachable", reason="ConnectionRefusedError", since=down.isoformat()))
        card = self.card("drf")
        self.assertEqual(("unreachable", f"since {clock(down)}, trying again", True),
                         (card["chip"], card["saying"], card["problem"]))

    def test_listening_with_nothing_yet_today(self) -> None:
        self.write_recorder(drf=listening(messages_today=0, last_message_at=None))
        self.assertEqual(f"since {clock(SINCE)} · no messages today", self.card("drf")["saying"])

    def test_one_message_is_one_message(self) -> None:
        self.write_recorder(drf=listening(messages_today=1))
        self.assertIn("· 1 message today,", self.card("drf")["saying"])

    def test_a_recorder_from_before_block_17_cannot_say(self) -> None:
        self.write_recorder(drf=None)
        card = self.card("drf")
        self.assertEqual(("cannot say", NO_DRF_PART, True), (card["chip"], card["saying"], card["problem"]))


class LastDropTests(CardTests):
    def setUp(self) -> None:
        super().setUp()
        self.write_recorder(drf=listening())

    def test_seen_by_both_pcs(self) -> None:
        at = LAST - _dt.timedelta(seconds=2)
        earlier = at - _dt.timedelta(minutes=5)
        self.write_record([a_line(earlier, "DEDICATED-PC", [[24277, 3], [24295, 1]], n=1),
                           a_line(at, "CHINO-DESKTOP", [[49424, 1]], n=1),
                           a_line(at, "DEDICATED-PC", [[49424, 1]], n=2)])
        card = self.card("lastdrop")
        # Three events today: the dust and the vial of one drop, the dagger of the other.
        self.assertEqual(f"{clock(at, True)} on CHINO-DESKTOP, seen by both PCs · 3 today", card["saying"])
        self.assertEqual("ok", card["chip"])

    def test_heard_by_the_recorder_alone(self) -> None:
        at = LAST - _dt.timedelta(seconds=2)
        self.write_record([a_line(at, "DEDICATED-PC", [[49424, 1]], n=1)])
        self.assertEqual(f"{clock(at, True)}, seen by DEDICATED-PC · 1 today", self.card("lastdrop")["saying"])

    def test_no_record_yet_is_not_known(self) -> None:
        card = self.card("lastdrop")
        self.assertEqual(("not known", NO_DROP_HEARD, False), (card["chip"], card["saying"], card["problem"]))

    def test_yesterdays_drop_says_yesterday_and_today_counts_nothing(self) -> None:
        at = NOW.astimezone().replace(hour=12, minute=0, second=5, microsecond=0) - _dt.timedelta(days=1)
        self.write_record([a_line(at.astimezone(_dt.timezone.utc), "CHINO-DESKTOP", [[49424, 1]], n=1)])
        self.assertEqual("yesterday 12:00:05 on CHINO-DESKTOP, seen by CHINO-DESKTOP · 0 today",
                         self.card("lastdrop")["saying"])

    def test_a_long_record_is_read_from_its_end(self) -> None:
        """Weeks of lines before today: the card reads back to the day's start,
        not the whole file."""
        old = NOW - _dt.timedelta(days=3)
        lines = [a_line(old + _dt.timedelta(seconds=n), "DEDICATED-PC", [[24277, 1]], n=n) for n in range(5000)]
        at = LAST - _dt.timedelta(seconds=2)
        lines.append(a_line(at, "DEDICATED-PC", [[49424, 1]], n=9999))
        self.write_record(lines)
        read = health._record_today(droprecord.record_path(self.settings.storage.state_directory), NOW)
        self.assertLess(len(read), 400)
        self.assertEqual(f"{clock(at, True)}, seen by DEDICATED-PC · 1 today", self.card("lastdrop")["saying"])


class TheOldArchiveTests(CardTests):
    def test_its_count_and_last_day_off_the_file(self) -> None:
        self.write_archive({"CHINO-DESKTOP": stamp(23, 12), "DEDICATED-PC": stamp(9, 1, day=10)}, fresh=True,
                           drops={"CHINO-DESKTOP": 1000, "DEDICATED-PC": 557})
        with sqlite3.connect(self.archive) as conn:
            count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        card = self.card("oldarchive")
        self.assertEqual(1557, count)
        self.assertEqual(f"Black Box's 1,557 drops up to {health.day_and_month(stamp(23, 12))}, read-only on this PC",
                         card["saying"])
        self.assertEqual(("The old archive", "ok"), (card["name"], card["chip"]))

    def test_on_the_nas_it_says_so(self) -> None:
        with mock.patch("compass.nas.is_remote", return_value=True):
            self.assertTrue(self.card("oldarchive")["saying"].endswith("read-only on the NAS"))

    def test_an_archive_that_is_not_there_cannot_say(self) -> None:
        self.archive.unlink()
        card = self.card("oldarchive")
        self.assertEqual(("cannot say", True), (card["chip"], card["problem"]))
        self.assertIn(str(self.archive), card["saying"])


if __name__ == "__main__":
    unittest.main()
